# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""Repair a .docx this skill did not write: the attributes that break Thai, never the text
(ADR 0037).

    thai_docx repair IN.docx OUT.docx

This version repairs these findings, and reports every other one:

    1      compatibilityMode is not exactly one 15 — set it, or drop the ones that are not 15
    2      a Thai run without <w:cs/> — mark it; take the mark off a run that is not Thai, and
           out of the styles and docDefaults it would inherit from; cut a run holding both
           scripts where the script changes (ADR 0039)
    3      <w:noProof/> switches Thai proofing, and Thai line breaking, off — remove it
    5      a missing complex-script twin — write it, in a run, a style, a paragraph mark or a
           numbering level; give a Symbol bullet the document's font
    order  properties out of the schema's order — put them back, in every property list the
           checker reads

Everything else in the package comes through byte for byte, including the compressed bytes of
every part this did not rewrite (`package.repack`). The text of the output must equal the text
of the input, character for character, or nothing is written.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import unicodedata

from . import check as check_mod
from . import ooxml
from . import package
from . import settings as st
from .ooxml import is_complex, is_thai
from .fidelity import paragraphs
from .writer import attr, script_runs

USAGE = ('usage: thai_docx repair IN.docx OUT.docx [--font "TH Sarabun New"] [--thai-language]'
         " [--force-cs-whole-doc]")

# A part is edited as bytes, not re-serialised from a tree: a tree would rewrite prefixes,
# attribute order and empty-element spelling across the whole part, and ADR 0037 allows only
# the attributes named.
#
# Every start tag is read the one way XML writes it: a quoted value may hold `>` or `/`, in
# either quote, and a tag that ends `/>` is empty. Read any other way, a `>` inside a value
# ended the tag in the middle of it and the part was written back broken.
ATTRS = rb"""(?:\s(?:[^<>"'/]|/(?!>)|"[^"]*"|'[^']*')*)?"""


def opening(name: bytes) -> re.Pattern:
    """`<name …>` or `<name …/>`; group 1 is the `/` of an empty element."""
    return re.compile(rb"<" + name + ATTRS + rb"(/?)>")


NO_PROOF = re.compile(rb"<w:noProof" + ATTRS + rb"(?:/>|>\s*</w:noProof>)")
# closed by `/>` or by an end tag of its own: the same element (the reviews of 0.3.1)
COMPAT_SETTING = re.compile(rb"<w:compatSetting" + ATTRS + rb"(?:/>|>\s*</w:compatSetting\s*>)")
ATTR = re.compile(rb"""([\w:]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
VALUE = rb"""\s*=\s*(?:"[^"]*"|'[^']*')"""
MODE, URI = b"compatibilityMode", check_mod.COMPAT_URI.encode()
W_URI = ooxml.W.encode()
# What a part says in its tags, and only there: a comment, a CDATA section or a processing
# instruction is not markup, and text cannot hold a tag (its `<` is escaped), so a declaration or a
# font typed in a page about Word's XML is not read as one (the review of 0.3.4, D-03, D-05)
# one pass from the left: what is not markup is stepped over whole, so nothing inside it is read
START_TAG = re.compile(rb"""(<!--.*?-->|<!\[CDATA\[.*?\]\]>|<\?.*?\?>)"""
                       rb"""|<([A-Za-z_][\w.:-]*)((?:\s+[^\s=/>]+\s*=\s*(?:"[^"]*"|'[^']*'))*)\s*/?>""", re.S)
ATTRIBUTE = re.compile(rb"""([^\s=/>]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")


def start_tags(xml: bytes):
    """Each start tag's name and its attributes, as (name, value) in the order written, whichever
    quote holds the value."""
    for m in START_TAG.finditer(xml):
        if m.group(1) is None:
            yield m.group(2), [(a.group(1), a.group(2) if a.group(2) is not None else a.group(3))
                               for a in ATTRIBUTE.finditer(m.group(3))]


def _attrs(tag: bytes) -> dict[bytes, bytes]:
    return {name: a or b for name, a, b in ATTR.findall(tag)}


def _right_to_left(rpr_inner: bytes) -> bool:
    """A run Word writes right to left (`<w:rtl/>` on), which uses its complex-script properties
    already: it is neither marked again nor cut (the review of 0.3.0, B-08)."""
    own = next((raw for name, raw in _children(rpr_inner) if name == b"w:rtl"), None)
    return own is not None and not _off(own)


def _opens(raw: bytes) -> bytes:
    """An element's start tag up to what closes it: a value in it may hold a `>`."""
    return re.match(rb"<[^\s/>]+" + ATTRS, raw).group(0)


def _with_attribute(raw: bytes, attribute: bytes) -> bytes:
    """`raw` with one more attribute in its start tag, however the element closes: `/>`, or an
    end tag of its own, which the schema allows as well (the reviews of 0.3.1: a repair that cut
    the last two characters wrote `<w:rFonts …></w:rFonts w:cs="…"/>`)."""
    at = len(_opens(raw))
    return raw[:at].rstrip() + b" " + attribute + raw[at:]


def _says_more(start: bytes) -> bool:
    """Whether a start tag holds more than a switch and the prefixes it declares: an attribute of
    another program's, which goes where its element goes (outside review of 0.3.6)."""
    return any(name != b"w:val" and not name.startswith(b"xmlns") for name, _double, _single in ATTRIBUTE.findall(start))


def _switched(raw: bytes, on: bool) -> bytes:
    """A switch turned on or off by its `w:val`, and nothing else in its tag touched."""
    said = next((a for a in ATTRIBUTE.finditer(_opens(raw)) if a.group(1) == b"w:val"), None)
    raw = raw if said is None else raw[:said.start()].rstrip(b" \t\r\n") + raw[said.end():]
    return raw if on else _with_attribute(raw, b'w:val="0"')


def _off(tag: bytes) -> bool:
    """A switch that says off (ST_OnOff), as the checker reads it."""
    value = _attrs(tag).get(b"w:val")
    return value is not None and value.decode("utf-8", "replace") in ooxml.OFF


def _proofless_code(xml: bytes) -> list[tuple[int, int]]:
    """Where the run properties of every run whose text holds no complex script are: code, whose
    <w:noProof/> the checker does not report (check._proofless_code says why, B-D2)."""
    spans = []
    for m in RUN_START.finditer(xml):
        if m.group(1):
            continue
        inner_end, _ = _end_of(xml, m.end(), b"w:r")
        inner = xml[m.end():inner_end]
        rpr = RUN_RPR.match(inner)
        if rpr is None or rpr.group(1) or any(is_complex(ch) for ch in _run_text(inner)):
            continue
        body_end, _ = _end_of(inner, rpr.end(), b"w:rPr")
        spans.append((m.end() + rpr.end(), m.end() + body_end))
    return spans


def _history(xml: bytes) -> list[tuple[int, int]]:
    """Where a tracked change says what the formatting was: a <w:noProof/> there switches nothing
    off, and the checker does not report it (check._history)."""
    spans = []
    for name in (b"w:rPrChange", b"w:pPrChange"):
        end = 0
        for m in opening(name).finditer(xml):
            if m.group(1) or m.start() < end:  # empty, or inside the last one and read with it
                continue
            inner_end, end = _end_of(xml, m.end(), name)
            spans.append((m.end(), inner_end))
    return spans


def remove_no_proof(xml: bytes) -> tuple[bytes, int]:
    """Every <w:noProof/> that switches proofing off gone. Removing it leaves the default, which
    is proofing on; one that says `w:val="0"` says that already, and stays, and so does one on
    code (`_proofless_code`) and one in the history (`_history`)."""
    count = at = 0
    spared = sorted(_proofless_code(xml) + _history(xml))

    def drop(m: re.Match) -> bytes:
        nonlocal count, at
        while at < len(spared) and spared[at][1] <= m.start():  # both stand in the order of the part
            at += 1
        if _off(m.group(0)) or at < len(spared) and spared[at][0] <= m.start():
            return m.group(0)
        count += 1
        return b""
    return NO_PROOF.sub(drop, xml), count


def one_compatibility_mode(xml: bytes) -> tuple[bytes, int]:
    """Exactly one compatibilityMode, declared 15: the first is set to 15 and any other is
    dropped. A part that declares none is left alone — writing one means placing an element
    in schema order, which this version does not do."""
    found = [m for m in COMPAT_SETTING.finditer(xml)
             if _attrs(m.group(0)).get(b"w:name") == MODE and _attrs(m.group(0)).get(b"w:uri") == URI]
    if not found:
        return xml, 0
    changed, out, last = 0, bytearray(), 0
    for i, m in enumerate(found):
        out += xml[last:m.start()]
        if i == 0:
            tag = m.group(0)
            if _attrs(tag).get(b"w:val") != b"15":
                tag = re.sub(rb"""(w:val\s*=\s*)(?:"[^"]*"|'[^']*')""", rb'\g<1>"15"', tag)
                if tag == m.group(0):  # no w:val at all: the default is not 15, so say it
                    tag = _with_attribute(tag, b'w:val="15"')
                changed += 1
            out += tag
        else:
            changed += 1  # a second declaration is one more thing that was wrong
        last = m.end()
    out += xml[last:]
    return bytes(out), changed


# --- the marks a Thai run needs, and the twins a Latin property needs ------------------

# any element's tag, whatever its prefix: w14:ligatures, m:mathPr and mc:AlternateContent are children
# as any other is, and what stands inside one of them is not its parent's
TAG = re.compile(rb"<(/?)([^ \t\r\n/>]+)((?:[^<>\"']|\"[^\"]*\"|'[^']*')*?)(/?)>")
RUN_START = opening(b"w:r")
RPR_START = opening(b"w:rPr")
# the properties of a run, which come first in it — after white space, where a program indented its XML
RUN_RPR = re.compile(rb"[ \t\r\n]*" + RPR_START.pattern)
# a run's text: its w:t, and its w:delText — deleted text is text (the checker says why)
T_START = re.compile(rb"<w:(?:t|delText)" + ATTRS + rb">")
CHARACTER = re.compile(rb"&#(?:x([0-9A-Fa-f]+)|([0-9]+));")
PPR_START = opening(b"w:pPr")
# the one run shape a split may touch: properties, if any, then one w:t holding text and
# nothing else — no tab, no break, no second w:t, which a split would read as text
SIMPLE_INNER = re.compile(rb"\A[ \t\r\n]*(?:(<w:rPr" + ATTRS + rb"(?:/>|>.*?</w:rPr>))[ \t\r\n]*)?(<w:t" + ATTRS
                          + rb">)([^<]*)</w:t>[ \t\r\n]*\Z", re.S)
PRESERVE = re.compile(rb"xml:space" + rb"""\s*=\s*["']preserve["']""")
SPACE = re.compile(rb"\sxml:space" + VALUE)
XML_SPACE = " \t\n\r"
LATIN_FONT = (b"w:ascii", b"w:hAnsi", b"w:asciiTheme", b"w:hAnsiTheme")


def _end_of(xml: bytes, after_start: int, name: bytes) -> tuple[int, int]:
    """Where the element that opened just before `after_start` ends: (inner end, element end).
    Depth is counted, because a run can hold a drawing that holds runs of its own."""
    depth = 1
    for m in TAG.finditer(xml, after_start):
        if m.group(2) != name or m.group(4):
            continue
        depth += -1 if m.group(1) else 1
        if depth == 0:
            return m.start(), m.end()
    raise ValueError("<" + name.decode() + "> is never closed")  # the checker parsed it, so this cannot happen


def _children(inner: bytes) -> list[tuple[bytes, bytes]]:
    """What an element holds, in order: each of its own children as (name, the raw bytes of the
    whole child), and the white space between two of them as (b"", its bytes). Joined they are
    `inner`, byte for byte, so a list written back from them holds everything it held."""
    out, pos = [], 0
    while pos < len(inner):
        m = TAG.search(inner, pos)
        start = len(inner) if m is None else m.start()
        if start > pos:
            out.append((b"", inner[pos:start]))
        if m is None:
            break
        pos = m.end() if m.group(4) else _end_of(inner, m.end(), m.group(2))[1]  # <w:x/>, or up to </w:x>
        out.append((m.group(2), inner[start:pos]))
    return out


def _insert(children: list[tuple[bytes, bytes]], name: bytes, element: bytes) -> list[tuple[bytes, bytes]]:
    """`element` among `children`, at the place Word writes it: in the order of ooxml.RPR_NAMES,
    and before the elements of another namespace, which it writes after its own. Nothing already
    there moves: the schema lets a run's properties come in any order."""
    later = {b"w:" + n.encode() for n in ooxml.RPR_NAMES[ooxml.RPR_NAMES.index(name.decode()[2:]) + 1:]}
    at = next((i for i, (there, _raw) in enumerate(children) if there in later), len(children))
    while at and not children[at - 1][0].startswith(b"w:"):
        at -= 1
    return children[:at] + [(name, element)] + children[at:]


def _drop(children: list[tuple[bytes, bytes]], name: bytes) -> list[tuple[bytes, bytes]]:
    """`children` without `name`. Removing the marker is how a run says it is not complex
    script: the element has no "off" spelling that Word writes (ADR 0039)."""
    return [(there, raw) for there, raw in children if there != name]


def _unescape(text: bytes) -> bytes:
    return (text.replace(b"&lt;", b"<").replace(b"&gt;", b">").replace(b"&quot;", b'"')
                .replace(b"&apos;", b"'").replace(b"&amp;", b"&"))


def _escape(text: bytes) -> bytes:
    return text.replace(b"&", b"&amp;").replace(b"<", b"&lt;").replace(b">", b"&gt;")


def fix_rpr(inner: bytes, font: bytes, mark: bool | None,
            thai_language: bool = False) -> tuple[bytes, int, int, int, int]:
    """One w:rPr put right: its new inner XML, then code 2 repairs, code 5 repairs, language
    marks, and markers taken off a run whose text is not complex script.

    `mark` True writes the complex-script marker, False takes it away, None leaves it as it is —
    which is what a style gets when the caller asked for every run to be marked instead.
    """
    children = _children(inner)
    by_name = {name: raw for name, raw in children}
    two = five = marked = unmarked = 0

    for latin, twin in ((b"w:sz", b"w:szCs"), (b"w:b", b"w:bCs"), (b"w:i", b"w:iCs")):
        if latin in by_name and twin not in by_name:
            attrs = re.search(rb"(\sw:val" + VALUE + rb")", by_name[latin])
            children = _insert(children, twin, b"<" + twin + (attrs.group(1) if attrs else b"") + b"/>")
            by_name[twin] = b""
            five += 1

    fonts = by_name.get(b"w:rFonts")
    if fonts is not None:
        has_latin = any(re.search(a + rb"""\s*=\s*["']""", fonts) for a in LATIN_FONT)
        has_cs = re.search(rb"""w:cs(?:theme)?\s*=\s*["']""", fonts)
        if has_latin and not has_cs:
            new = _with_attribute(fonts, b'w:cs="' + font + b'"')
            children = [(n, new if n == b"w:rFonts" else raw) for n, raw in children]
            five += 1

    cs = by_name.get(b"w:cs")
    cs_on = cs is not None and not _off(_opens(cs))
    if mark is False and cs_on:
        children = ([(n, _switched(raw, False) if n == b"w:cs" else raw) for n, raw in children]
                    if _says_more(_opens(cs)) else _drop(children, b"w:cs"))
        unmarked += 1  # not a finding of its own, so it is counted apart from the code 2 repairs
    if mark:
        if cs is None:
            children = _insert(children, b"w:cs", b"<w:cs/>")
            two += 1
        elif not cs_on:  # <w:cs w:val="0"/> says the run is not complex script: say it is
            children = [(n, _switched(raw, True) if n == b"w:cs" else raw) for n, raw in children]
            two += 1
        if thai_language:
            # the Thai complex-script language, only where the caller asked for it (ADR 0038)
            lang = by_name.get(b"w:lang")
            if lang is None:
                children = _insert(children, b"w:lang", b'<w:lang w:bidi="th-TH"/>')
                marked += 1
            elif not re.search(rb"""w:bidi\s*=\s*["']th-TH["']""", lang):
                new = (re.sub(rb"w:bidi" + VALUE, b'w:bidi="th-TH"', lang)
                       if re.search(rb"w:bidi" + VALUE, lang) else _with_attribute(lang, b'w:bidi="th-TH"'))
                children = [(n, new if n == b"w:lang" else raw) for n, raw in children]
                marked += 1

    return b"".join(raw for _n, raw in children), two, five, marked, unmarked


def reorder(xml: bytes, element: bytes, order: list[str]) -> tuple[bytes, int]:
    """Every `element` in the part with its children in the order the schema fixes.

    The elements the schema names are put in that order, **in the places they already
    occupy**; anything it does not name keeps its own place, because the checker skips those
    and moving them would change more than the finding asked for. A permutation is the same
    bytes in a different order, so the part's length never changes and the positions of the
    other elements hold while this walks them. A name is looked up without its prefix, as the
    checker looks it up: `m:mathPr` has a place among the settings.
    """
    rank = ooxml.rank(order)
    start = opening(element)

    def place(child: tuple[bytes, bytes]) -> int | None:
        return rank.get(child[0].rpartition(b":")[2].decode("utf-8"))

    def region(xml: bytes) -> tuple[list[bytes], int]:
        # One walk, written out once: the part was once rebuilt whole at every element put
        # right, which took twenty seconds on a part of nine kilobytes. An element of this
        # name can hold another (w:rPrChange holds a w:rPr), so the inner one is put right
        # first, inside the walk of its own element.
        out, pos, count = [], 0, 0
        for m in start.finditer(xml):
            if m.start() < pos or m.group(1):
                continue
            inner_end, element_end = _end_of(xml, m.end(), element)
            pieces, inside = region(xml[m.end():inner_end])
            count += inside
            inner = b"".join(pieces)
            children = _children(inner)
            known = [(i, c) for i, c in enumerate(children) if place(c) is not None]
            # a stable sort, so two children of one name keep the order they were written in
            ordered = sorted(known, key=lambda pair: place(pair[1]))
            if [c for _i, c in known] != [c for _i, c in ordered]:
                for (slot, _was), (_at, now) in zip(known, ordered, strict=True):
                    children[slot] = now
                inner = b"".join(raw for _n, raw in children)
                count += 1
            out += [xml[pos:m.end()], inner, xml[inner_end:element_end]]
            pos = element_end
        out.append(xml[pos:])
        return out, count

    pieces, count = region(xml)
    return (b"".join(pieces), count) if count else (xml, 0)


def _own_text(inner: bytes) -> list[bytes]:
    """What each w:t and w:delText of a run holds, as it is written. Its own alone, as the checker
    reads it: the text in a box the run draws is that of the runs in the box."""
    out = []
    for name, raw in _children(inner):
        start = T_START.match(raw) if name in (b"w:t", b"w:delText") else None
        if start is not None:  # <w:t/> holds none
            out.append(raw[start.end():raw.rindex(b"</")])
    return out


def _run_text(inner: bytes) -> str:
    """Everything the run's own w:t and w:delText elements hold, as the text reads: a character
    written by its number (`&#3652;`) is that character, as it is to the checker. This is read to
    tell a run's script, and never written back (ADR 0023)."""
    text = b"".join(_own_text(inner))
    text = CHARACTER.sub(lambda m: chr(int(m.group(1), 16) if m.group(1) else int(m.group(2))).encode("utf-8"), text)
    return _unescape(text).decode("utf-8", "replace")


def _with_invisibles_joined(pieces: list[tuple[bool, str]]) -> list[tuple[bool, str]]:
    """A piece of nothing but format characters (U+200B, U+200D, U+00AD …) belongs to the text
    beside it: cut out on its own it would be a run of its own in the middle of a Thai word,
    for no script it has."""
    out: list[tuple[bool, str]] = []
    pending = ""
    for complex_script, piece in pieces:
        if all(unicodedata.category(c) == "Cf" for c in piece):
            if out:
                out[-1] = (out[-1][0], out[-1][1] + piece)
            else:
                pending += piece
            continue
        piece, pending = pending + piece, ""
        if out and out[-1][0] == complex_script:
            out[-1] = (complex_script, out[-1][1] + piece)
        else:
            out.append((complex_script, piece))
    return out or [(False, pending)]


def _split_run(inner: bytes, font: bytes, counts: dict[str, int], thai_language: bool) -> list[tuple[bytes, bytes]] | None:
    """A run whose text holds both scripts, cut where the script changes (ADR 0039): for each run it
    becomes, its w:rPr and what follows it — or None when this run is not one to cut.

    Only the plain shape is cut: run properties, if any, then one w:t and nothing else. A run
    carrying a field, a drawing, a tab or a break is left whole, and so is one whose text holds
    a numeric character reference, because re-escaping that would change the text, which repair
    may never do (ADR 0023).
    """
    m = SIMPLE_INNER.match(inner)
    if m is None or b"&#" in m.group(3):
        return None
    rpr_raw, topen, body = m.group(1), m.group(2), m.group(3)
    text = _unescape(body).decode("utf-8")
    if PRESERVE.search(topen) is None:
        if text != text.strip(XML_SPACE):
            return None  # space an application drops at the ends; cut, it would be kept
        # a space at a cut is inside the text, and only xml:space keeps it there: said once, in
        # place of the `default` the element may say, which is what saying nothing says
        topen = SPACE.sub(b"", topen)
        topen = topen[:-1].rstrip() + b' xml:space="preserve">'
    pieces = _with_invisibles_joined(script_runs(text, thai=thai_language))
    if len(pieces) < 2:
        return None
    # each piece has the list under its own start tag, which may declare a prefix its elements use
    rpr = None if rpr_raw is None else RPR_START.match(rpr_raw)
    if rpr is None:
        rpr_start, rpr_inner = b"<w:rPr>", b""
    elif rpr.group(1):
        rpr_start, rpr_inner = rpr.group(0)[:-2] + b">", b""
    else:
        rpr_start, rpr_inner = rpr.group(0), rpr_raw[rpr.end():-len(b"</w:rPr>")]
    if _right_to_left(rpr_inner):
        return None
    out = []
    for complex_script, piece in pieces:
        # the Thai language on Thai alone (B-09)
        new_body, two, five, marked, unmarked = fix_rpr(rpr_inner, font, complex_script,
                                                        thai_language and any(is_thai(c) for c in piece))
        for key, n in (("2", two), ("5", five), ("thai-language", marked), ("unmarked", unmarked)):
            counts[key] = counts.get(key, 0) + n
        # a list that held nothing stays as it came; one that held the mark alone goes with it, unless
        # its own tag says something
        if new_body or unmarked and _says_more(rpr_start):
            head = rpr_start + new_body + b"</w:rPr>"
        else:
            head = b"" if unmarked or rpr_raw is None else rpr_raw
        out.append((head, topen + _escape(piece.encode("utf-8")) + b"</w:t>"))
    counts["split"] = counts.get("split", 0) + 1
    return out


def _shape(rpr: bytes) -> list[tuple]:
    """A w:rPr as the checker compares two of them (check._canonical): its elements, each with its
    attributes, however their tags are spelled."""
    out: list[tuple] = []
    for m in TAG.finditer(rpr):
        if not m.group(1):
            held = [(a.group(1), a.group(2) if a.group(2) is not None else a.group(3)) for a in ATTRIBUTE.finditer(m.group(3))]
            out.append((m.group(2), *sorted(a for a in held if not a[0].startswith(b"xmlns"))))
        if m.group(1) or m.group(4):
            out.append(())  # the element closes here
    return out


def _alike(one: tuple[bytes, bytes], other: tuple[bytes, bytes]) -> bool:
    """Whether two runs side by side, each given by its w:rPr and what follows it, are finding 4:
    both have text of their own, and the properties of one are the properties of the other."""
    return _shape(one[0]) == _shape(other[0]) and all(
        any(name in (b"w:t", b"w:delText") for name, _raw in _children(rest)) for _rpr, rest in (one, other))


def _parted(inner: bytes) -> tuple[bytes, bytes]:
    """A run as it came: its w:rPr, b"" where it has none, and what follows it."""
    rpr = RUN_RPR.match(inner)
    at = 0 if rpr is None else rpr.end() if rpr.group(1) else _end_of(inner, rpr.end(), b"w:rPr")[1]
    return inner[:at], inner[at:]


def _fix_runs(xml: bytes, font: bytes, counts: dict[str, int], thai_language: bool = False,
              cs_all: bool = False) -> bytes:
    """Every run marked where its text is complex script, every rPr's twins filled in — nested
    runs included, and a run that holds both scripts cut where the script changes.

    A mark on text that is not complex script is no finding; two runs side by side with the same
    properties are. Where taking the mark off a run, or cutting a marked one, would leave it the
    same as the run beside it, the run stays marked and whole."""
    runs: list[tuple[int, int, int, int]] = []  # those of this level: from where to where, and what each holds
    for m in RUN_START.finditer(xml):
        if not m.group(1) and (not runs or m.start() >= runs[-1][3]):  # <w:r/> holds nothing to mark
            runs.append((m.start(), m.end(), *_end_of(xml, m.end(), b"w:r")))
    if not runs:
        return xml

    def written(inner: bytes, as_marked: bool = False) -> tuple[list[tuple[bytes, bytes]], dict[str, int]]:
        made: dict[str, int] = {}
        cut = None if cs_all or as_marked else _split_run(inner, font, made, thai_language)
        return cut or [_fix_run(inner, font, made, thai_language, cs_all, as_marked)], made

    held = [xml[inner_start:inner_end] for _start, inner_start, inner_end, _end in runs]
    now = [written(inner) for inner in held]
    for i in range(1, len(runs)):
        off = next((j for j in (i, i - 1) if now[j][1].get("unmarked")), None)
        if (off is not None and not xml[runs[i - 1][3]:runs[i][0]].strip(XML_SPACE.encode())
                and _alike(now[i - 1][0][-1], now[i][0][0]) and not _alike(_parted(held[i - 1]), _parted(held[i]))):
            kept = written(held[off], as_marked=True)
            one, other = (now[i - 1], kept) if off == i else (kept, now[i])
            if not _alike(one[0][-1], other[0][0]):
                now[off] = kept
    out, pos = [], 0
    for (start, inner_start, inner_end, end), (pieces, made) in zip(runs, now, strict=True):
        out.append(xml[pos:start])
        for rpr, rest in pieces:  # the runs inside it now, once: this one is decided
            out += [xml[start:inner_start], rpr, _fix_runs(rest, font, made, thai_language, cs_all), xml[inner_end:end]]
        pos = end
        for key, n in made.items():
            counts[key] = counts.get(key, 0) + n
    return b"".join(out) + xml[pos:]


def _fix_run(inner: bytes, font: bytes, counts: dict[str, int], thai_language: bool = False,
             cs_all: bool = False, as_marked: bool = False) -> tuple[bytes, bytes]:
    """The w:rPr of a run as it is written, and what follows it in the run, as it came."""
    has_text = bool(_own_text(inner))
    mark = True if cs_all else (has_text and any(is_complex(ch) for ch in _run_text(inner)))
    rpr = RUN_RPR.match(inner)
    start, end = b"<w:rPr>", b"</w:rPr>"
    if rpr is not None and rpr.group(1):           # <w:rPr/>
        start, body, rest_from = rpr.group(0)[:-2] + b">", b"", rpr.end()
    elif rpr is not None:
        body_end, rest_from = _end_of(inner, rpr.end(), b"w:rPr")
        start, body, end = rpr.group(0), inner[rpr.end():body_end], inner[body_end:rest_from]
    elif mark:
        body, rest_from = b"", 0                    # a run that needs the marker and has no rPr gets one
    else:
        return b"", inner                           # nothing of ours here
    if _right_to_left(body) or as_marked and not mark:
        mark = None  # its complex-script properties are in use already (B-08), or the mark is to stay
    thai = thai_language and any(is_thai(c) for c in _run_text(inner))  # the Thai language on Thai alone (B-09)
    new_body, two, five, marked, unmarked = fix_rpr(body, font, mark if has_text else None, thai)
    counts["2"] = counts.get("2", 0) + two
    counts["5"] = counts.get("5", 0) + five
    counts["thai-language"] = counts.get("thai-language", 0) + marked
    counts["unmarked"] = counts.get("unmarked", 0) + unmarked
    if new_body or unmarked and _says_more(start):
        return start + new_body + end, inner[rest_from:]
    # a list that held nothing stays as it came; one that held the mark alone goes with it
    return b"" if unmarked else inner[:rest_from], inner[rest_from:]


def _fix_own_rpr(inner: bytes, font: bytes) -> tuple[bytes, int]:
    """The w:rPr that is a child of this element — a paragraph mark's, a numbering level's —
    given its twins. It formats no run's text, so no marker is written into it or taken out."""
    at = 0
    for name, raw in _children(inner):
        if name != b"w:rPr":
            at += len(raw)
            continue
        start = RPR_START.match(raw)
        if start.group(1):
            return inner, 0
        body_end, _ = _end_of(raw, start.end(), b"w:rPr")
        new_body, _two, five, _marked, _unmarked = fix_rpr(raw[start.end():body_end], font, None)
        return (inner[:at + start.end()] + new_body + inner[at + body_end:], five) if five else (inner, 0)
    return inner, 0


def _fix_marks(xml: bytes, font: bytes, counts: dict[str, int]) -> bytes:
    """Every paragraph mark's properties given their twins; a w:pPr inside a tracked change is
    what the paragraph was, and is left as it was."""
    out, pos = bytearray(), 0
    for m in PPR_START.finditer(xml):
        if m.start() < pos or m.group(1):
            continue
        inner_end, _element_end = _end_of(xml, m.end(), b"w:pPr")
        inner, five = _fix_own_rpr(xml[m.end():inner_end], font)
        counts["5"] = counts.get("5", 0) + five
        out += xml[pos:m.end()] + inner
        pos = inner_end
    return bytes(out) + xml[pos:]


def fix_text_part(xml: bytes, font: bytes, thai_language: bool = False,
                  cs_all: bool = False) -> tuple[bytes, dict[str, int]]:
    counts: dict[str, int] = {}
    xml = _fix_marks(_fix_runs(xml, font, counts, thai_language, cs_all), font, counts)
    return xml, {k: v for k, v in counts.items() if v}


def fix_styles(xml: bytes, font: bytes, cs_all: bool = False) -> tuple[bytes, int, int]:
    """A style's w:rPr needs its twins; it formats no text, so no marker is written into one.

    The marker is taken *out*, though, and that is the half without which the rest does nothing:
    `w:cs` inherits down docDefaults and the styles to a run, so a run that leaves it off is
    only saying "whatever the chain says" (ADR 0039). Asked to mark every run instead, the chain
    is left exactly as it was — each run then says it for itself.
    """
    out, pos, five, unmarked = bytearray(), 0, 0, 0
    for m in RPR_START.finditer(xml):
        if m.start() < pos or m.group(1):
            continue
        inner_end, _element_end = _end_of(xml, m.end(), b"w:rPr")
        new_body, _two, n, _marked, off = fix_rpr(xml[m.end():inner_end], font, None if cs_all else False)
        five += n
        unmarked += off
        out += xml[pos:m.end()] + new_body
        pos = inner_end
    return bytes(out) + xml[pos:], five, unmarked


SYMBOL = re.compile(rb"""(=\s*)(?:"Symbol"|'Symbol')""")


def fix_numbering(xml: bytes, font: bytes) -> tuple[bytes, int]:
    """A bullet level drawn in Symbol has no Thai glyphs; give it the document's font. And every
    level's properties their twins."""
    out, pos, five = bytearray(), 0, 0
    for m in opening(b"w:lvl").finditer(xml):
        if m.start() < pos or m.group(1):
            continue
        inner_end, _element_end = _end_of(xml, m.end(), b"w:lvl")
        level = xml[m.end():inner_end]
        if any(_attrs(f.group(0)).get(b"w:val") == b"bullet" for f in opening(b"w:numFmt").finditer(level)):
            fonts = opening(b"w:rFonts").search(level)  # its start tag, however the element closes
            if fonts is not None and SYMBOL.search(fonts.group(0)):
                put = SYMBOL.sub(lambda m: m.group(1) + b'"' + font + b'"', fonts.group(0))
                level = level[:fonts.start()] + put + level[fonts.end():]
                five += 1
        level, n = _fix_own_rpr(level, font)
        five += n
        out += xml[pos:m.end()] + level
        pos = inner_end
    return bytes(out) + xml[pos:], five


def complex_script_font(parts: dict[str, bytes], asked: str | None) -> tuple[bytes, str, str]:
    """The font a run that names none is given — as written into the attribute, and as its name
    — and why (ADR 0037): what the user asked for, else the complex-script font this document
    already uses most, else the skill's default."""
    if asked:
        # what Word reads of the name, as the build writes it — said where it is written
        kept = st.font_cut(asked)
        why = "the font the command was given" if kept is None else st.font_cut_said("the font the command was given", asked, kept)
        # an attribute value, escaped where it is written and by what escapes the build's — a tab
        # or a line break written as it is comes back from a reader of XML as a space; a font
        # found in the document below is taken from an attribute already
        asked = asked if kept is None else kept
        return attr(asked)[1:-1].encode("utf-8"), asked, why
    counted: dict[bytes, int] = {}
    for name, xml in parts.items():
        # the XML parts only: an image or a font holds no run properties, and reading one as
        # text is how the two implementations came apart (a picture is not valid UTF-8)
        if name.startswith("word/") and name.endswith(".xml"):
            for tag, attributes in start_tags(xml):
                if tag != b"w:rFonts":
                    continue
                for key, found in attributes:
                    # only a font the checker itself would accept: writing one it warns about
                    # would trade a finding for a warning, which is not a repair
                    if key == b"w:cs" and found.decode("utf-8", "replace").lower() in ooxml.THAI_FONTS:
                        counted[found] = counted.get(found, 0) + 1
    if counted:
        best = max(sorted(counted), key=lambda f: counted[f])
        # a name the checker accepts holds nothing an attribute escapes
        return best, best.decode("utf-8"), "the complex-script font this document uses most"
    return st.DEFAULTS["font"].encode("utf-8"), st.DEFAULTS["font"], "this skill's default, as the document names none"


# How deep an element may stand in elements of its own name for `repair` to edit it: its passes
# recurse, one level per level, and Word nests nothing near this (the review of 0.3.0, D-07)
MAX_NESTING = 100
NESTED_TAG = re.compile(rb"""<(/?)([A-Za-z_][\w.:-]*)(?:\s+[^\s=/>]+\s*=\s*(?:"[^"]*"|'[^']*'))*\s*(/?)>""")


def deepest_nesting(xml: bytes) -> tuple[str, int]:
    """The element that stands deepest in elements of its own name, and how deep (itself
    counted): ("", 0) for a part with none. Read with a stack, never by recursion."""
    open_: list[bytes] = []
    depth: dict[bytes, int] = {}
    best, most = b"", 0
    for m in NESTED_TAG.finditer(xml):
        closing, name, empty = m.group(1), m.group(2), m.group(3)
        if closing:
            if open_:
                depth[open_[-1]] -= 1
                open_.pop()
            continue
        n = depth.get(name, 0) + 1
        if n > most:
            best, most = name, n
        if not empty:
            depth[name] = n
            open_.append(name)
    return best.decode("utf-8", "replace"), most


def _is_xml(name: str) -> bool:
    return name.startswith("word/") and check_mod._ascii_lower(name).endswith(".xml")


# the one `<?` that opens no processing instruction, after a byte-order mark or none: Word for the
# web writes one before every part
DECLARATION = re.compile(rb"(?:\xef\xbb\xbf)?<\?xml[ \t\r\n].*?\?>", re.S)


def _holds_what_is_not_markup(xml: bytes) -> bool:
    """A comment, a CDATA section or a processing instruction, wherever it stands: text that
    reads like tags and is not. Word writes none of them; a part that holds one is left as it
    came rather than edited around them."""
    declared = DECLARATION.match(xml)
    return b"<!--" in xml or b"<![CDATA[" in xml or xml.find(b"<?", declared.end() if declared else 0) != -1


def foreign_prefix(parts: dict[str, bytes]) -> str | None:
    """The first part that writes WordprocessingML under a prefix other than `w`, or binds `w`
    to something else: every pattern here spells `w:`, and would read such a part wrongly."""
    for name in sorted(parts):
        if not _is_xml(name):
            continue
        for _tag, attributes in start_tags(parts[name]):
            for key, uri in attributes:
                if key == b"xmlns" or key.startswith(b"xmlns:"):
                    if (uri == W_URI) != (key == b"xmlns:w"):
                        return name
    return None


ORDERS = ((b"w:rPr", ooxml.RPR_ORDER), (b"w:pPr", ooxml.PPR_ORDER), (b"w:settings", ooxml.SETTINGS_ORDER),
          (b"w:sectPr", ooxml.SECTPR_ORDER), (b"w:tblPr", ooxml.TBLPR_ORDER), (b"w:trPr", ooxml.TRPR_ORDER),
          (b"w:tcPr", ooxml.TCPR_ORDER), (b"w:lvl", ooxml.LVL_ORDER), (b"w:style", ooxml.STYLE_ORDER))


def repair_parts(parts: dict[str, bytes], findings: list[dict], font: str | None = None,
                 thai_language: bool = False, cs_all: bool = False):
    """The parts to write anew, how many of each code were repaired, the font chosen, and the
    parts left as they came because they hold what is not markup."""
    # found as the checker finds them: by relationship, not by file name
    roles = check_mod.part_roles_of(parts)
    styles, numbering, settings = roles["styles"], roles["numbering"], roles["settings"]
    mine = set(roles["text"]) | {n for n in (styles, numbering, settings) if n}
    left = sorted(n for n, x in parts.items() if (_is_xml(n) or n in mine) and _holds_what_is_not_markup(x))
    out_of_reach = set(left)  # a set, here and in repair(): a list searched per part is quadratic (D-13)
    whole, parts = parts, {n: x for n, x in parts.items() if (_is_xml(n) or n in mine) and n not in out_of_reach}
    codes = {f["code"] for f in findings}
    replace: dict[str, bytes] = {}
    repaired: dict[str, int] = {}
    if "1" in codes and settings in parts:
        new, n = one_compatibility_mode(parts[settings])
        if n:
            replace[settings] = new
            repaired["1"] = n
    if "3" in codes:
        # the XML parts only (above): a picture's bytes can spell <w:noProof/> by chance
        for name, xml in parts.items():
            new, n = remove_no_proof(replace.get(name, xml))
            if n:
                replace[name] = new
                repaired["3"] = repaired.get("3", 0) + n
    if "order" in codes:
        # runs first, then paragraphs: a w:pPr holds a w:rPr, and moving a whole child keeps
        # the order already put right inside it
        for name, xml in parts.items():
            if name not in mine:
                continue
            out, n = replace.get(name, xml), 0
            for element, table in ORDERS:
                out, some = reorder(out, element, table)
                n += some
            if n:
                replace[name] = out
                repaired["order"] = repaired.get("order", 0) + n
    chosen = None
    # by default there is always something to look at: a run of Latin that carries the marker
    # is not a finding, so nothing in `codes` would ask for this pass, and taking it off is the
    # repair (ADR 0039). Asked to mark every run instead, this is the work it always was.
    if codes & {"2", "5"} or thai_language or not cs_all:
        cs_font, cs_name, why = complex_script_font(whole, font)  # the document's: a part left names its fonts too
        text = set(roles["text"])  # a set: a search of a list per part took 44 s for 60,000 parts (D-13)
        for name, xml in parts.items():
            if name not in text:
                continue
            new, counts = fix_text_part(replace.get(name, xml), cs_font, thai_language, cs_all)
            if counts:
                replace[name] = new
                for code, n in counts.items():
                    repaired[code] = repaired.get(code, 0) + n
        if styles in parts:
            new, n, off = fix_styles(replace.get(styles, parts[styles]), cs_font, cs_all)
            if n or off:
                replace[styles] = new
                if n:
                    repaired["5"] = repaired.get("5", 0) + n
                if off:
                    repaired["unmarked"] = repaired.get("unmarked", 0) + off
        if numbering in parts:
            new, n = fix_numbering(replace.get(numbering, parts[numbering]), cs_font)
            if n:
                replace[numbering] = new
                repaired["5"] = repaired.get("5", 0) + n
        # said only where it was written — into an rFonts that named a Latin font alone, or
        # over a Symbol bullet — not whenever a mark or a twin was
        # the name, not the bytes escaped for the attribute, and shown as check shows a font's name
        written = b'"' + cs_font + b'"'
        if sum(x.count(written) for x in replace.values()) > sum(parts[n].count(written) for n in replace if n in parts):
            chosen = {"code": "font", "message": "complex-script font written where a run named none: '"
                      + check_mod.quoted(cs_name) + "' — " + why}
    return replace, repaired, chosen, left


MADE_WORSE = "the repair made a file its own checker faults"
TOO_LARGE = ("once repaired, the file would be larger than this version reads: 32 MiB of XML in one part, 64 MiB in all, 3,000,000"
             " elements; nothing was written. Divide it into smaller documents")


def package_text(parts: dict[str, bytes]) -> list[str]:
    """The text of every part a reader sees — body, headers, footers, notes, comments — each
    paragraph as fidelity reads it, the parts in name order."""
    out: list[str] = []
    for name in sorted(check_mod.part_roles_of(parts)["text"]):
        paragraphs(check_mod.parsed(parts[name]), out)
    return out


def repair(in_path: str, out_path: str, font: str | None = None, thai_language: bool = False,
           cs_all: bool = False) -> dict:
    result: dict = {"ok": False, "file": out_path}
    if package.same_file(in_path, out_path):
        result["error"] = "the output is the file to repair; repair writes a new file, never over the one given"
        return result
    if package.same_file(in_path, out_path + package.PARTIAL):
        result["error"] = ("the output is first written as " + out_path + package.PARTIAL + ", which is the file to repair;"
                           " repair writes a new file, never over the one given; give the output another name")
        return result
    try:
        data = package.read_regular(in_path, package.MAX_FILE)
    except OSError as exc:
        result["error"] = "cannot read " + in_path + ": " + package.os_error(exc)
        return result

    before = check_mod.check(io.BytesIO(data))
    if before.error is not None:
        result["error"] = before.error
        return result
    refused = [f for f in before.findings if f["code"] in ("package", "doctype", "size")]
    if refused:
        # the same answer `check` gives: a file it cannot read is refused, not repaired
        result["error"] = in_path + ": " + refused[0]["message"]
        return result

    ents = package.entries(data)
    # the parts the checker read, and no other: an entry it did not read as XML is copied as it
    # came, never parsed (the review of 0.3.0, D-01)
    parts = {e.name: package.read(data, e) for e in ents if check_mod.is_markup(e.name)}
    foreign = foreign_prefix(parts)
    if foreign is not None:
        result["error"] = (check_mod.quoted(foreign) + " writes WordprocessingML under a prefix other than w:; this version repairs"
                           " only the prefix Word writes, so nothing was written")
        return result
    for name in sorted(parts):
        if _holds_what_is_not_markup(parts[name]):
            continue  # left as it came, never edited
        tag, depth = deepest_nesting(parts[name])
        if depth > MAX_NESTING:
            result["error"] = (check_mod.quoted(name) + " nests <" + check_mod.quoted(tag) + "> " + str(depth)
                               + " deep in itself; this version repairs to a depth of " + str(MAX_NESTING)
                               + ", so nothing was written")
            return result
    replace, repaired, chosen, left_names = repair_parts(parts, before.findings, font, thai_language, cs_all)
    named = {f.get("part") for f in before.findings}
    left = [{"code": "left", "message": check_mod.quoted(name) + " holds a comment, a CDATA section or a processing instruction;"
             " it is left as it came, and its findings with it"} for name in left_names if check_mod.quoted(name) in named]
    if not replace and not before.findings:
        # a clean file is an answer, not a fault: nothing to repair, so nothing is written
        del result["file"]
        warnings, omitted = check_mod.listed([{
            "code": "clean", "message": "nothing here needs a repair; no file was written, and "
                                        + in_path + " can be used as it is"}] + before.warnings)
        result.update(ok=True, repaired={}, remaining=[], warnings=warnings, **({"warnings_omitted": omitted} if omitted else {}))
        return result
    if not replace:
        result["repaired"] = {}
        result["remaining"], omitted = check_mod.listed(before.findings)
        if omitted:
            result["remaining_omitted"] = omitted
        if left:
            result["warnings"], omitted = check_mod.listed(left)
            if omitted:
                result["warnings_omitted"] = omitted
        # what is wrong in a part left as it came may well be what this version repairs elsewhere
        result["error"] = ("nothing was repaired: each part the warnings name is left as it came" if left
                           else "nothing here is a repair this version makes") + "; the findings say what is wrong"
        return result

    if len(ents) > package.MAX_ENTRIES:
        result["error"] = ("the package holds " + str(len(ents)) + " entries; this version writes " + str(package.MAX_ENTRIES)
                           + " at most, so nothing was written")
        return result
    out = package.repack(data, ents, replace)

    # a repair answers for the file it writes: a fault its own checker finds there that the
    # input did not have is this version's, and nothing is written (exit 1) — counted, as a second
    # fault of a code a part already had is one the input did not have (the review of 0.3.4, D-01)
    after = check_mod.check(io.BytesIO(out))
    # a run cut where the script changes is two, and a mark is one tag more: a part within the caps
    # can pass one once repaired. That is a limit met, not a fault of what was made
    if any(f["code"] == "size" for f in after.findings):
        result["error"] = TOO_LARGE
        return result
    had: dict[tuple, int] = {}
    for f in before.findings:
        had[(f["code"], f.get("part"))] = had.get((f["code"], f.get("part")), 0) + 1
    made = []
    for f in after.findings:
        key = (f["code"], f.get("part"))
        had[key] = had.get(key, 0) - 1
        if had[key] < 0:
            made.append(f)
    # two runs side by side are never the repair's own — a cut leaves none alike — so two it left the
    # same, by a mark or a twin one of them lacked or a w:noProof it had, are a split word the file came with
    alike = [f for f in made if f["code"] == "4"]
    made = [f for f in made if f["code"] != "4"]
    # a run cut between two characters nobody sees is two runs that each hold one: in a part that
    # had one they are the file's, for the text is compared below
    unseen = {f.get("part") for f in before.findings if f["code"] == "invisible"}
    made = [f for f in made if f["code"] != "invisible" or f.get("part") not in unseen]
    if made:
        result["error"] = MADE_WORSE + " (" + made[0]["code"] + " in " + str(made[0].get("part")) + "); nothing was written"
        return result
    # the text is the user's (ADR 0023, 0037): every part a reader sees, not only the body —
    # a difference of one character writes nothing
    if package_text(parts) != package_text({**parts, **replace}):
        result["error"] = "the repair would have changed the document's text; nothing was written"
        return result
    # a finding in a part left as it came is still there by design, not a repair that failed
    left_quoted = {check_mod.quoted(n) for n in left_names}
    still = {f["code"] for f in after.findings if f.get("part") not in left_quoted}
    marked = repaired.pop("thai-language", 0)
    for code in repaired:
        if code in still:
            result["error"] = "finding " + code + " is still there after the repair; nothing was written"
            return result

    try:
        package.write_whole(out_path, out)
    except OSError as exc:
        result["error"] = "cannot write " + out_path + ": " + package.os_error(exc, "cannot be written")
        return result
    # what the user must hear before sending the file on, as a warning the agent passes on: said
    # in repair.md only, Haiku left it out three runs of three (the review of 0.3.0, E-03)
    reflow = [{"code": "layout", "message": "compatibility mode 15 reflows the document: page breaks can move"
               " — say so before the file is sent to anyone"}] if repaired.get("1") else []
    split = [{"code": "split-word", "message": "runs side by side that the repair left the same, " + str(len(alike)) + " in all: a word"
              " split across them was split in the file as it came, and repair joins no runs (finding 4)"}] if alike else []
    warnings = reflow + ([chosen] if chosen else []) + left + split + after.warnings
    if marked:
        warnings = warnings + [{"code": "thai-language", "message":
                                'the Thai complex-script language w:bidi="th-TH" was written into '
                                + str(marked) + " run properties, as --thai-language asked"}]
    # the codes that are numbers first, in order, then the rest as they came: the order JavaScript
    # gives an object's keys, so the two print one line (the review of 0.3.0, C-02)
    repaired = {k: repaired[k] for k in sorted(repaired, key=lambda k: (0, int(k)) if k.isdigit() else (1, 0))}
    remaining, remaining_omitted = check_mod.listed(after.findings)
    warnings, warnings_omitted = check_mod.listed(warnings)
    result.update(ok=True, repaired=repaired, remaining=remaining,
                  **({"remaining_omitted": remaining_omitted} if remaining_omitted else {}), warnings=warnings,
                  **({"warnings_omitted": warnings_omitted} if warnings_omitted else {}),
                  sha256=hashlib.sha256(out).hexdigest(), bytes=len(out))
    return result


def main(argv: list[str]) -> int:
    font, thai_language, cs_all = None, False, False
    if "--thai-language" in argv:
        argv = [a for a in argv if a != "--thai-language"]
        thai_language = True
    if "--force-cs-whole-doc" in argv:
        argv = [a for a in argv if a != "--force-cs-whole-doc"]
        cs_all = True
    if len(argv) == 4 and argv[2] == "--font":
        argv, font = argv[:2], argv[3]
        try:
            font = st.read_value("--font", font)  # read as the build reads it
        except st.BuildError as exc:
            print(json.dumps({"ok": False, "error": exc.what}, ensure_ascii=False))
            return 2
    if len(argv) != 2 or "--help" in argv:
        print(json.dumps({"ok": False, "error": USAGE}))
        return 2
    result = repair(argv[0], argv[1], font, thai_language, cs_all)
    print(json.dumps(result, ensure_ascii=False))
    if result.get("error", "").startswith(MADE_WORSE):
        return 1  # this version's fault, not the file's: SKILL.md reads 1 as do not retry
    if "error" in result:
        return 2
    return 1 if result["remaining"] else 0
