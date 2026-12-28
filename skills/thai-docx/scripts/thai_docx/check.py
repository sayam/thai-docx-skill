# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""`thai_docx check FILE.docx` — report, by number, every cause in ADR 0004 the file
still carries, plus the two things ADR 0023 and 0040 make the checker refuse.

Findings, each with a `code`:

    1        compatibilityMode is not declared exactly once as 15
    2        a run whose text is complex script (Thai, and ooxml.COMPLEX_SCRIPT's others) lacks <w:cs/> (ADR 0039: a run whose
             text is not complex script must not be asked to carry it, and a file built
             with --force-cs-whole-doc carries it everywhere, which is not a finding)
    3        <w:noProof/> appears somewhere
    4        two adjacent runs carry identical formatting (a word may be split)
    5        a complex-script twin is missing (cs font, szCs, bCs, iCs), or a bullet
             level uses the Symbol font
    order    a property stands where the schema (ECMA-376 5th edition, 2016) does not allow it:
             in a paragraph's properties, a section's, a table's, a row's, a cell's, a style, a
             numbering level, the settings; in a run's or a paragraph mark's, which may come in
             any order, only a <w:rPrChange> that is not last
    invisible  a character a reader cannot see is in the text: a zero-width one, any other format
               character, a noncharacter
    doctype  an XML part declares a DOCTYPE — refused before parsing (ADR 0040 §9)
    size     the package would decompress past the cap — refused (ADR 0040 §9)
    package  not a WordprocessingML package, or a Strict one (ISO/IEC 29500 Strict), which
             names every element in another namespace and would read as an empty document

The parts are found as Word finds them: the main document by the package's relationship, and
its headers, footers, notes, comments, styles, numbering and settings by the document's — a
part is not known by its file name (a first-page header may be `headerFirst.xml`). A switch
such as `<w:cs w:val="0"/>` is read as the off it says. Deleted text is text.

Warnings never fail the check; today there are two, both `font`: a complex-script
font the checker does not know to carry Thai glyphs (ADR 0020), and a font's name in
any of w:ascii, w:hAnsi, w:eastAsia and w:cs that begins or ends with a space, which
the build never writes.

Role: decider — exit 0 when there are no findings, 1 when there are, 2 when the
file could not be examined at all. The output is one JSON line, and never carries
the document's text (ADR 0040 §8).
"""

from __future__ import annotations

import json
import pathlib
import re
from xml.etree import ElementTree as ET

from . import package
from .ooxml import (
    HOLDS_COMPLEX,
    HOLDS_THAI,
    LVL_ORDER,
    PPR_ORDER,
    RPR_ORDER,
    SECTPR_ORDER,
    SETTINGS_ORDER,
    STYLE_ORDER,
    TBLPR_ORDER,
    TCPR_ORDER,
    THAI_FONTS,
    TRPR_ORDER,
    is_on,
    local,
    rank,
    unseen_in,
    w,
)

MAX_PART = 32 * 1024 * 1024
MAX_TOTAL = 64 * 1024 * 1024
# elements in all the XML read, counted on the bytes (a "<" not followed by "/", "!" or "?"), the
# same count in both implementations: the byte caps held 13 million empty elements in 100 KB of
# zip, which Node ran out of memory building (the review of 0.3.0, D-04)
MAX_ELEMENTS = 3_000_000
ELEMENT = re.compile(rb"<(?=[^/!?])")
COMPAT_URI = "http://schemas.microsoft.com/office/word"
# the names Word gives the parts that hold text: read by name as well as by relationship, so a
# part no relationship reaches is not skipped for that
TEXT_PARTS = re.compile(r"word/(document|comments|footnotes|endnotes|header[0-9]*|footer[0-9]*)\.xml")  # fullmatch
RELATIONSHIPS = ("http://schemas.openxmlformats.org/officeDocument/2006/relationships/",
                 "http://purl.oclc.org/ooxml/officeDocument/relationships/")
TEXT_KINDS = ("header", "footer", "footnotes", "endnotes", "comments")
STRICT_W = "http://purl.oclc.org/ooxml/wordprocessingml/main"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
RPR_RANK, PPR_RANK, SETTINGS_RANK = rank(RPR_ORDER), rank(PPR_ORDER), rank(SETTINGS_ORDER)
LVL_RANK, STYLE_RANK = rank(LVL_ORDER), rank(STYLE_ORDER)
# the property lists a table and a section hold, wherever they stand — a body, a paragraph, a style
STRUCTURE = (("sectPr", rank(SECTPR_ORDER)), ("tblPr", rank(TBLPR_ORDER)), ("trPr", rank(TRPR_ORDER)),
             ("tcPr", rank(TCPR_ORDER)))
DOCTYPE = re.compile(rb"<!DOCTYPE", re.IGNORECASE)
DECLARED_ENCODING = re.compile("\ufeff?<\\?xml[^>]*?[ \\t\\r\\n]encoding[ \\t\\r\\n]*=[ \\t\\r\\n]*[\"']([^\"']*)[\"']")
# an XML declaration of a version that is not 1 and a number after a dot: expat refuses it since 2.8.5 (ADR 0044)
OTHER_VERSION = re.compile("\ufeff?<\\?xml[ \\t\\r\\n]+version[ \\t\\r\\n]*=[ \\t\\r\\n]*[\"'](?!1\\.[0-9]+[\"'])")


# How much of one code the JSON lists: the rest are counted (the review of 0.3.0, D-11). A file
# of 37 KB held 300,000 findings, and printed a line of 35 MB for an agent to read.
LISTED = 20
# How many values of one setting a message shows, the rest counted: a settings part may declare a
# setting any number of times, and LISTED counts findings, not what one of them holds
VALUES_SHOWN = 3
# What a name taken from the file may show: a font's or a part's name, and nothing that reads
# as an instruction to whoever reads the JSON (the review of 0.3.0, D-10). Anything else is `?`.
QUOTED_MAX = 64
# a font's name is shorter: Windows and Word take 31 characters of it (LF_FACESIZE, 32 with its
# end), so a longer one names no font Word uses, and a sentence planted there is cut before it
# says much (the reviews of 0.3.1)
FONT_MAX = 31
# every space the input takes (the others are refused by forbidden_char): a font's name neither
# begins nor ends with one
FONT_SPACES = " \t\n                 　"
_PLAIN = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_./()[]+&,")


def quoted(value: str, most: int = QUOTED_MAX) -> str:
    """A name from the file as the JSON shows it: letters and digits (ASCII or Thai), spaces and
    `-_./()[]+&,` — each other character `?` — and at most `most` characters. No more of it is read
    than tells that it is longer: a picture pasted into the Markdown is an address of megabytes."""
    shown = "".join(c if c in _PLAIN or "\u0e00" <= c <= "\u0e7f" else "?" for c in value[:most + 1])
    return shown if len(shown) <= most else shown[:most - 1] + "…"


def quoted_path(path: str) -> str:
    """The path of a file as quoted() shows a name, but cut at its head: in a long path the name
    of the file itself, which is what a reader looks for, stands last."""
    return quoted(path) if len(path) <= QUOTED_MAX else "…" + quoted(path[1 - QUOTED_MAX:])


def spaces_named(spaces: str) -> str:
    """The spaces other than U+0020 among `spaces`, by code: quoted() shows such a space as `?`,
    so a name said to begin or end with a space would not be seen to."""
    codes = list(dict.fromkeys("U+%04X" % ord(c) for c in spaces if c != " "))
    return " (" + ", ".join(codes) + ")" if codes else ""


def listed(items: list[dict], kind=lambda item: item["code"]) -> tuple[list[dict], list[dict]]:
    """At most LISTED items of each kind — of each code, where `kind` says nothing finer — in
    order, and how many of each code were left out."""
    seen: dict[str, int] = {}
    kept: list[dict] = []
    omitted: dict[str, int] = {}
    for item in items:
        of = kind(item)
        seen[of] = seen.get(of, 0) + 1
        if seen[of] <= LISTED:
            kept.append(item)
        else:
            omitted[item["code"]] = omitted.get(item["code"], 0) + 1
    return kept, [{"code": code, "count": n} for code, n in omitted.items()]


class Report:
    def __init__(self, path: str):
        self.path = path
        self.error: str | None = None  # the path could not be read at all: not about the document
        self.findings: list[dict] = []
        self.warnings: list[dict] = []
        self._warned: set = set()
        self.counts: dict[str, int] = {}
        self.numbering: dict | None = None  # which way the document's numbers are made (ADR 0037)

    def find(self, code: str, part: str, message: str, **where) -> None:
        self.findings.append({"code": code, "part": quoted(part), "message": message, **where})

    def warn(self, code: str, part: str, message: str, **where) -> None:
        entry = {"code": code, "part": quoted(part), "message": message, **where}
        key = json.dumps(entry, sort_keys=True, ensure_ascii=False)
        if key not in self._warned:  # one font named by three styles is one warning; kept in a set,
            self._warned.add(key)    # as a search of every warning before it took 101 s (D-06)
            self.warnings.append(entry)

    @property
    def ok(self) -> bool:
        return self.error is None and not self.findings

    def as_dict(self) -> dict:
        if self.error is not None:
            return {"ok": False, "file": self.path, "error": self.error}
        findings, findings_omitted = listed(self.findings)
        warnings, warnings_omitted = listed(self.warnings)
        return {
            "ok": self.ok,
            "file": self.path,
            "counts": self.counts,
            "findings": findings,
            **({"findings_omitted": findings_omitted} if findings_omitted else {}),
            "warnings": warnings,
            **({"warnings_omitted": warnings_omitted} if warnings_omitted else {}),
            **({"numbering": self.numbering} if self.numbering is not None else {}),
        }


def is_markup(name: str) -> bool:
    """An entry read as XML: named `.xml` or `.rels`, in any case, as OPC matches part names."""
    return _ascii_lower(name).endswith((".xml", ".rels"))


def _read_parts(data: bytes, report: Report) -> tuple[dict[str, bytes], list[str]] | None:
    """The package's XML parts and the names of all its entries, or None with a finding —
    read by the rules of ADR 0017, which js/10-zip.js follows too. Only stored and deflated
    entries are read, and every read is bounded by the declared sizes. Every entry is read, so
    one that cannot be is found here and not by `repair` copying it (the review of 0.3.0, D-08);
    only the XML is kept."""
    if len(data) > package.MAX_FILE:
        report.find("size", "", "package file is larger than " + str(package.MAX_FILE) + " bytes; refused")
        return None
    try:
        infos = package.entries(data)
    except package.PackageError:
        report.find("package", "", "not a zip package")
        return None
    seen = set()
    for info in infos:
        if info.name in seen:
            report.find("package", info.name, "entry name appears more than once")
            return None
        seen.add(info.name)
    total = sum(i.file_size for i in infos)
    if total > MAX_TOTAL or any(i.file_size > MAX_PART for i in infos):
        report.find("size", "", "package would decompress to " + str(total) + " bytes; refused")
        return None
    # every entry, not only the parts read: repair copies the others as they are, and one
    # encrypted or compressed some other way was written back under flags that said otherwise
    for info in infos:
        if info.method not in (0, 8) or info.flags & 0x1:
            report.find("package", info.name, "entry uses encryption or a compression method other than stored or deflate")
            return None
    parts = {}
    for info in infos:
        try:
            part = package.read(data, info)
        except package.PackageError:
            report.find("package", info.name, "entry cannot be read (corrupt data or checksum)")
            return None
        if not is_markup(info.name):
            continue
        if DOCTYPE.search(part):
            report.find("doctype", info.name, "XML part declares a DOCTYPE; refused")
            return None
        parts[info.name] = part
    elements = sum(len(ELEMENT.findall(part)) for part in parts.values())
    if elements > MAX_ELEMENTS:
        report.find("size", "", "the XML holds " + str(elements) + " elements, more than " + str(MAX_ELEMENTS) + "; refused")
        return None
    return parts, [i.name for i in infos]


class _Tree(ET.TreeBuilder):
    """A part's tree, and beside it the names no tree keeps: a declared prefix, an instruction's target."""

    def __init__(self) -> None:
        super().__init__()
        self.names: set[str] = set()

    def start_ns(self, prefix: str, uri: str) -> None:
        self.names.add(prefix)

    def pi(self, target: str, text: str | None = None) -> None:
        self.names.add(target)


NAME: list[re.Pattern[str]] = []  # the pattern of a name, read from the table when a part first asks for it


def _is_name(name: str) -> bool:
    """Whether the table both implementations hold takes `name`: XML 1.0's before the fifth edition,
    whatever the expat that reads here takes (ADR 0044). In ASCII every edition is the same."""
    if name.isascii():
        return True
    if not NAME:
        table = json.loads((pathlib.Path(__file__).resolve().parents[2] / "assets" / "xml-names.json").read_text(encoding="utf-8"))
        start, char = ("[" + "".join(re.escape(chr(a)) + "-" + re.escape(chr(b)) for a, b in table[key]) + "]" for key in ("start", "char"))
        NAME.append(re.compile(start + char + "*"))
    return NAME[0].fullmatch(name) is not None


def parsed(data: bytes) -> ET.Element:
    """A part's XML, read as the UTF-8 that `_parse` found it to be. Given the bytes, the parser goes
    by the name the declaration gives, and it knows no encoding `utf8`, as some programs spell it.
    What one expat takes and another refuses is refused here: a name, a declaration's version (ADR 0044)."""
    text = data.decode("utf-8")
    tree = _Tree()
    parser = ET.XMLParser(target=tree)
    parser.feed(text)
    root = parser.close()
    for el in root.iter():
        tree.names.add(el.tag)
        tree.names.update(el.attrib)
    if OTHER_VERSION.match(text) or not all(_is_name(name.rpartition("}")[2]) for name in tree.names):
        raise ET.ParseError("a name or a version that not every expat takes")
    return root


def _parse(parts: dict[str, bytes], report: Report) -> dict[str, ET.Element]:
    trees = {}
    for name, data in parts.items():
        # UTF-8 only — what Word writes, and what both implementations read (ADR 0015). Decided
        # on the bytes: a NUL is valid UTF-8 and never valid XML, and it is what UTF-16 and UCS-4
        # are full of — a part in either, with no byte-order mark, decoded as UTF-8 and went to
        # a parser that read it as UTF-16, past the DOCTYPE refusal, which reads bytes as ASCII
        if b"\x00" in data:
            report.find("package", name, "XML part is not UTF-8")
            continue
        try:
            text = data.decode("utf-8")
            declared = DECLARED_ENCODING.match(text)
            utf8 = data[:2] not in (b"\xff\xfe", b"\xfe\xff") and (declared is None or declared.group(1).lower() in ("utf-8", "utf8"))
        except UnicodeDecodeError:
            utf8 = False
        if not utf8:
            report.find("package", name, "XML part is not UTF-8")
            continue
        try:
            trees[name] = parsed(data)
        except ET.ParseError:
            report.find("package", name, "XML is not well-formed")
    return trees


def _ascii_lower(name: str) -> str:
    # a part name matches in any case (OPC); ASCII only, which both runtimes lower alike
    return "".join(chr(ord(c) + 32) if "A" <= c <= "Z" else c for c in name)


def _resolve(source: str, target: str) -> str:
    """A relationship's target as a part name: relative to the folder of `source`, or to the
    package's root when it begins with a slash."""
    path = [] if target.startswith("/") else source.split("/")[:-1]
    for segment in target.split("/"):
        if segment == "..":
            if path:
                path.pop()
        elif segment not in ("", "."):
            path.append(segment)
    return "/".join(path)


def _related(names: dict[str, str], tree_of, source: str) -> list[tuple[str, str]]:
    """(kind, part) for each relationship of `source` ("" for the package's own) to a part the
    package holds. `names` maps each part name, lowered, to the name itself."""
    folder, _, file = source.rpartition("/")
    root = tree_of(names.get(_ascii_lower((folder + "/" if folder else "") + "_rels/" + file + ".rels"), ""))
    out = []
    for rel in [] if root is None else list(root):
        kind = rel.get("Type") or ""
        prefix = next((p for p in RELATIONSHIPS if kind.startswith(p)), None)
        if local(rel.tag) != "Relationship" or rel.get("TargetMode") == "External" or prefix is None:
            continue
        name = names.get(_ascii_lower(_resolve(source, rel.get("Target") or "")))
        if name is not None:
            out.append((kind[len(prefix):], name))
    return out


R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _dangling(name: str, root: ET.Element, lowered: dict[str, str], tree_of) -> str | None:
    """The first relationship id a part refers to that its own relationships do not hold: an id
    belongs to the part that holds it (OPC), and this skill once wrote a footnote's link with the
    document's (the review of 0.3.0, B-02). `lowered` maps each part name, lowered, to the name itself."""
    folder, _, file = name.rpartition("/")
    rels = tree_of(lowered.get(_ascii_lower((folder + "/" if folder else "") + "_rels/" + file + ".rels"), ""))
    held = set() if rels is None else {r.get("Id") for r in rels}
    for el in root.iter():
        for key, value in el.attrib.items():
            if key.startswith(R_NS) and key[len(R_NS):] in ("id", "embed", "link") and value not in held:
                return value
    return None


def part_roles(names: list[str], tree_of) -> dict:
    """Which part is which, as Word finds them: the main document by the package's relationship
    (else `word/document.xml`), then its text parts, styles, numbering and settings by the
    document's (else by the names Word gives them). `names` in package order; `tree_of(name)` is
    that part parsed, or None. The text parts come in package order."""
    lowered = {_ascii_lower(n): n for n in reversed(names)}
    main = next((n for kind, n in _related(lowered, tree_of, "") if kind == "officeDocument"), None)
    if main is None and "word/document.xml" in names:
        main = "word/document.xml"
    roles: dict = {"document": main, "text": [], "footnotes": None, "styles": None, "numbering": None, "settings": None}
    if main is None:
        return roles
    text = {main} | {n for n in names if TEXT_PARTS.fullmatch(n)}
    for kind, name in _related(lowered, tree_of, main):
        if kind in TEXT_KINDS:
            text.add(name)
        if kind in ("footnotes", "styles", "numbering", "settings") and roles[kind] is None:
            roles[kind] = name
    for kind in ("footnotes", "styles", "numbering", "settings"):
        if roles[kind] is None and "word/" + kind + ".xml" in names:
            roles[kind] = "word/" + kind + ".xml"
    roles["text"] = [n for n in names if n in text]
    return roles


def part_roles_of(parts: dict[str, bytes]) -> dict:
    """`part_roles` for a package the checker has already read without a finding that refuses it."""
    def tree_of(name: str):
        if not _ascii_lower(name).endswith(".rels") or name not in parts:
            return None
        try:
            return parsed(parts[name])
        except ET.ParseError:
            return None
    return part_roles(list(parts), tree_of)


def _canonical(el: ET.Element | None) -> tuple:
    """A run's formatting as a comparable value; rsid attributes are noise. Flat — each element
    opens, its children follow, and it closes — and built with a stack of its own, because the
    input sets the depth and neither implementation reads by recursion where it does (ADR 0017).
    A run that stands inside is a run of its own, and is compared as one."""
    if el is None:
        return ()
    out: list = []
    pending: list = [el]
    while pending:
        node = pending.pop()
        if node is None:
            out.append(None)  # the element before it closes here
            continue
        attrs = tuple(sorted((local(k), v) for k, v in node.attrib.items() if not local(k).startswith("rsid")))
        out.append((local(node.tag), attrs))
        pending.append(None)
        pending.extend(child for child in reversed(list(node)) if child.tag != w("r"))
    return tuple(out)


def _check_order(el: ET.Element, ranks: dict[str, int], part: str, report: Report, what: str) -> None:
    last_rank, last_name = -1, ""
    for child in el:
        name = local(child.tag)
        if name not in ranks:  # an extension element: not this schema's concern
            continue
        if ranks[name] < last_rank:
            report.find(
                "order", part, f"in {what}, <w:{name}> must come before <w:{last_name}>"
            )
            return
        last_rank, last_name = ranks[name], name


def _check_structure(root: ET.Element, part: str, report: Report) -> None:
    for tag, ranks in STRUCTURE:
        for el in root.iter(w(tag)):
            _check_order(el, ranks, part, report, "w:" + tag)


def _check_rpr_twins(rpr: ET.Element, part: str, report: Report, what: str, thai: bool = True) -> None:
    """`thai` says whether the text this rPr formats holds Thai; the font warning
    is only worth raising then — a □ in Arial needs no Thai glyphs."""
    fonts = rpr.find(w("rFonts"))
    if fonts is not None:
        # a name the build would not write: a space at either end names no installed font, and
        # is what is wrong with 'Tahoma ', not the Thai it carries (one name is one warning: warn's set)
        for a in ("ascii", "hAnsi", "eastAsia", "cs"):
            name = fonts.get(w(a))
            if name is not None and name != name.strip(FONT_SPACES):
                ends = name[:len(name) - len(name.lstrip(FONT_SPACES))] + name[len(name.rstrip(FONT_SPACES)):]
                report.warn("font", part, "in " + what + ", font '" + quoted(name, FONT_MAX) + "' begins or ends with a space"
                            + spaces_named(ends) + ", which no font's name does, so it may name no font installed")
        latin = any(fonts.get(w(a)) for a in ("ascii", "hAnsi", "asciiTheme", "hAnsiTheme"))
        cs = fonts.get(w("cs")) or fonts.get(w("cstheme"))
        if latin and not cs:
            report.find("5", part, f"in {what}, w:rFonts names a Latin font but no w:cs font")
        elif thai and cs and not fonts.get(w("cstheme")) and cs.strip(FONT_SPACES).lower() not in THAI_FONTS:
            report.warn("font", part, "in " + what + ", complex-script font '" + quoted(cs, FONT_MAX) + "' is not known to carry Thai glyphs")
    for latin, twin in (("sz", "szCs"), ("b", "bCs"), ("i", "iCs")):
        if rpr.find(w(latin)) is not None and rpr.find(w(twin)) is None:
            report.find("5", part, f"in {what}, <w:{latin}> has no <w:{twin}> beside it")


def _check_settings(part: str, root: ET.Element, report: Report) -> None:
    _check_order(root, SETTINGS_RANK, part, report, "w:settings")
    modes = [
        cs.get(w("val"))
        for cs in root.iter(w("compatSetting"))
        if cs.get(w("name")) == "compatibilityMode" and cs.get(w("uri")) == COMPAT_URI
    ]
    if modes != ["15"]:
        # a value from the file, quoted as a name is; one with no w:val says so, not "None"
        shown = ", ".join("no w:val" if m is None else quoted(m) for m in modes[:VALUES_SHOWN])
        more = " and " + str(len(modes) - VALUES_SHOWN) + " more" if len(modes) > VALUES_SHOWN else ""
        report.find("1", part, "compatibilityMode declared as " + (shown or "nothing") + more + "; must be exactly one 15")


def _check_text_part(name: str, root: ET.Element, report: Report, roles: dict) -> None:
    for parent in root.iter():
        if not any(c.tag == w("r") for c in parent):
            continue
        previous: tuple | None = None
        prev_has_text = False
        for run in parent:
            if run.tag != w("r"):
                # a hyperlink, bookmark or field between two runs keeps them apart:
                # only runs with nothing between them can split a word
                previous, prev_has_text = None, False
                continue
            rpr = run.find(w("rPr"))
            # deleted text is text: a reviewer reads it, and rejecting the deletion brings it back
            texts = [t for t in run if t.tag in (w("t"), w("delText"))]
            has_text = bool(texts)
            thai = any(HOLDS_THAI.search(t.text or "") for t in texts)  # the font warning's: Thai glyphs
            complex_text = any(HOLDS_COMPLEX.search(t.text or "") for t in texts)
            if rpr is not None:
                _check_order(rpr, RPR_RANK, name, report, "a run's w:rPr")
                _check_rpr_twins(rpr, name, report, "a run", thai)
            if has_text:
                report.counts["runs"] = report.counts.get("runs", 0) + 1
                cs = None if rpr is None else rpr.find(w("cs"))
                marked = cs is not None and is_on(cs)
                # <w:rtl/> makes a run use its complex-script properties too (ECMA-376 §17.3.2.30):
                # Word writes Arabic and Hebrew that way, with no <w:cs/> (the review of 0.3.0, B-08)
                rtl = None if rpr is None else rpr.find(w("rtl"))
                right_to_left = rtl is not None and is_on(rtl)
                # one direction only: a run that holds no complex script may carry the marker,
                # because --force-cs-whole-doc writes it on every run and that file is ours too
                if complex_text and not marked and not right_to_left:
                    report.find("2", name, "a run whose text is complex script has no <w:cs/> element")
                if marked:
                    lang = rpr.find(w("lang"))
                    if lang is not None and lang.get(w("bidi")) == "th-TH":
                        report.counts["thai_language_runs"] = report.counts.get("thai_language_runs", 0) + 1
                for t in texts:
                    label = unseen_in(t.text or "")
                    if label is not None:
                        report.find("invisible", name, f"text contains {label}")
            shape = _canonical(rpr)
            if has_text and prev_has_text and shape == previous:
                report.find("4", name, "two adjacent runs carry identical formatting; a word may be split across them")
            previous, prev_has_text = shape, has_text
    for p in root.iter(w("p")):
        ppr = p.find(w("pPr"))
        if ppr is not None:
            _check_order(ppr, PPR_RANK, name, report, "a paragraph's w:pPr")
            mark = ppr.find(w("rPr"))
            if mark is not None:
                # the paragraph mark's own properties: no text, so no marker is asked of them
                _check_order(mark, RPR_RANK, name, report, "a paragraph mark's w:rPr")
                _check_rpr_twins(mark, name, report, "a paragraph mark", False)
    _check_structure(root, name, report)
    report.counts["paragraphs"] = report.counts.get("paragraphs", 0) + len(root.findall(f".//{w('p')}"))
    if name == roles["document"]:
        report.counts["tables"] = len(root.findall(f".//{w('tbl')}"))
    if name == roles["footnotes"]:
        report.counts["footnotes"] = len(
            [f for f in root.iter(w("footnote")) if f.get(w("type")) not in ("separator", "continuationSeparator")]
        )


def _history(root: ET.Element) -> set[ET.Element]:
    """What a tracked change says the formatting was: history, not formatting any text has."""
    out: set[ET.Element] = set()
    for change in root.iter():
        # one inside another comes after it, and was read with it
        if change.tag in (w("rPrChange"), w("pPrChange")) and change not in out:
            out.update(el for el in change.iter() if el is not change)
    return out


def _check_styles(name: str, root: ET.Element, report: Report) -> None:
    history = _history(root)
    for style in root.iter(w("style")):
        _check_order(style, STYLE_RANK, name, report, "w:style")
    for rpr in root.iter(w("rPr")):
        _check_order(rpr, RPR_RANK, name, report, "a style's w:rPr")
        if rpr not in history:
            _check_rpr_twins(rpr, name, report, "a style")
    for ppr in root.iter(w("pPr")):
        _check_order(ppr, PPR_RANK, name, report, "a style's w:pPr")
    _check_structure(root, name, report)


def _check_numbering(name: str, root: ET.Element, report: Report) -> None:
    for lvl in root.iter(w("lvl")):
        fmt = lvl.find(w("numFmt"))
        fonts = lvl.find(f"{w('rPr')}/{w('rFonts')}")
        if fmt is not None and fmt.get(w("val")) == "bullet" and fonts is not None:
            if any(v == "Symbol" for v in fonts.attrib.values()):
                report.find("5", name, "a bullet level uses the Symbol font; bullets need a Thai-capable font")
        _check_order(lvl, LVL_RANK, name, report, "w:lvl")
        ppr = lvl.find(w("pPr"))
        if ppr is not None:
            _check_order(ppr, PPR_RANK, name, report, "a numbering level's w:pPr")
        rpr = lvl.find(w("rPr"))
        if rpr is not None:
            _check_order(rpr, RPR_RANK, name, report, "a numbering level's w:rPr")
            # the number or the bullet: its font need not carry Thai, but its twins are asked
            _check_rpr_twins(rpr, name, report, "a numbering level", False)


def _proofless_code(root: ET.Element) -> set[ET.Element]:
    """The `<w:noProof/>` of every run whose text holds no complex script: code, which the build
    writes as no language, and which switches off no Thai line breaking (the review of 0.3.0,
    B-D2). One in a style, a paragraph mark or a run of Thai text is still finding 3."""
    out: set[ET.Element] = set()
    for run in root.iter(w("r")):
        rpr = run.find(w("rPr"))
        if rpr is None:
            continue
        # its own text, the children: a run nested in it, or in a text box it draws, is a run
        # of its own, and reading every run's whole subtree took minutes (the reviews of 0.3.1)
        text = "".join(t.text or "" for t in run if t.tag in (w("t"), w("delText")))
        if not HOLDS_COMPLEX.search(text):
            out.update(rpr.findall(w("noProof")))
    return out


def check(path) -> Report:
    """`path` is a file path, or a file-like object with the package's bytes."""
    if isinstance(path, (str, pathlib.Path)):
        report = Report(str(path))
        try:
            data = package.read_regular(str(path), package.MAX_FILE)
        except OSError as exc:
            # a name typed wrong is not a damaged document: `error`, as `build` answers it
            report.error = "cannot read " + str(path) + ": " + package.os_error(exc)
            return report
    else:
        report = Report("<bytes>")
        data = path.read(package.MAX_FILE + 1)
    read = _read_parts(data, report)
    if read is None:
        return report
    parts, names = read
    trees = _parse(parts, report)
    roles = part_roles(names, trees.get)
    document = roles["document"]
    if document is None:
        report.find("package", "", "no main document (word/document.xml, or the part _rels/.rels names);"
                                   " not a WordprocessingML package")
        return report
    # a part the document reads is XML by its name, or it is refused: one named otherwise was
    # never read here — its DOCTYPE never refused — and `repair` gave it to the parser (D-01)
    for name in [document, *roles["text"], roles["styles"], roles["numbering"], roles["settings"]]:
        if name is not None and not is_markup(name):
            report.find("package", name, "the document reads " + quoted(name) + " as one of its parts, and that name does not end in .xml; refused")
            return report
    if document not in trees:
        return report  # not UTF-8 or not well-formed, and found so above
    if trees[document].tag != w("document"):
        if trees[document].tag.startswith("{" + STRICT_W + "}"):
            report.find("package", document, "Strict Open XML (ISO/IEC 29500 Strict) is not read: every element"
                                              " would be missed; save it from Word as Word Document (.docx)")
        else:
            report.find("package", document, "the main document is not a WordprocessingML document")
        return report
    named = {n for n in (roles["styles"], roles["numbering"], roles["settings"]) if n} | set(roles["text"])
    for name, root in trees.items():
        if not (name.startswith("word/") or name in named):
            continue
        spared = _proofless_code(root) | _history(root)
        if any(is_on(e) for e in root.iter(w("noProof")) if e not in spared):
            report.find("3", name, "<w:noProof/> switches Thai proofing — and Thai line breaking — off")
    settings = roles["settings"] or "word/settings.xml"
    if settings not in trees:
        report.find("1", settings, "no settings part; compatibilityMode is not declared")
    else:
        _check_settings(settings, trees[settings], report)
    lowered = {_ascii_lower(n): n for n in names}
    for name in roles["text"]:
        if name in trees:
            missing = _dangling(name, trees[name], lowered, trees.get)
            if missing is not None:
                report.find("package", name, "refers to relationship " + quoted(missing) + ", which its own relationships do not hold")
                return report
    for name in roles["text"]:
        if name in trees:
            _check_text_part(name, trees[name], report, roles)
    if roles["styles"] in trees:
        _check_styles(roles["styles"], trees[roles["styles"]], report)
    if roles["numbering"] in trees:
        _check_numbering(roles["numbering"], trees[roles["numbering"]], report)
    report.numbering = numbering_kind(trees[document], trees.get(roles["styles"] or ""), trees.get(roles["numbering"] or ""))
    return report


# The space that parts a written number from its words, and a caption's label from its number: one
# list written out for both implementations, as grill.py's is, because `\s` is each engine's own
# — Python's takes U+0085 and U+001C to U+001F, JavaScript's U+FEFF. XML's whitespace and the
# Unicode spaces and separators (Zs, Zl, Zp): the space the build writes there, every space the
# input takes (FONT_SPACES), and what Word writes when a person types one. A control character
# is not a space, nor is a character no reader sees.
WRITTEN_SPACE = r"[ \t\n\r\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"
WRITTEN_HEADING = re.compile(r"(?:(?:บทที่|ภาคผนวก)" + WRITTEN_SPACE + r"|[0-9๐-๙]+(?:\.[0-9๐-๙]+)*\.?" + WRITTEN_SPACE + ")")
WRITTEN_CAPTION = re.compile("(?:ตารางที่|รูปที่|Table|Figure)" + WRITTEN_SPACE + "*[0-9๐-๙ก-ฮA-Za-z]+(?:[-.][0-9๐-๙]+)?")
WRITTEN_ITEM = re.compile(r"[0-9๐-๙]+[.)](?![0-9๐-๙])")  # "1." "2)" — not "98.3"
# `SEQ` standing as a field's name. A field's name is ASCII, so only an ASCII letter, a digit or
# `_` beside it makes another name; written out because `\b` is each engine's own as well —
# Python's counts the letters and digits of every script as part of a word.
SEQ_FIELD = re.compile("(?<![A-Za-z0-9_])SEQ(?![A-Za-z0-9_])")


def _paragraphs(document: ET.Element):
    """Every paragraph as the elements that are its own, itself the first. What stands inside a
    paragraph it holds — in a text box it draws — is that one's: read whole at each paragraph it
    stands in, a caption in a text box would count for the paragraph around it too, and paragraphs
    nested in each other would take the square of their number. Where one thing is written in two
    ways for two kinds of application, as Word writes every text box (mc:AlternateContent), the
    first is read: an application shows one."""
    paragraph, either = w("p"), MC + "AlternateContent"
    pending: list = [document]
    owners: list = [None]  # beside each element pending, the paragraph it belongs to
    while pending:
        el, own = pending.pop(), owners.pop()
        if el is None:  # everything the paragraph holds has been read
            yield own
            continue
        if el.tag == paragraph:
            own = [el]
            pending.append(None)
            owners.append(own)
        elif own is not None:
            own.append(el)
        inside = el[:1] if el.tag == either else list(el)
        pending.extend(reversed(inside))
        owners.extend([own] * len(inside))


def numbering_kind(document: ET.Element, styles: ET.Element | None, numbering: ET.Element | None) -> dict:
    """Which way the document's numbers are made, heading by heading, caption by caption and item
    by item (ADR 0037, what ships first): **automatic**, the application counting — a heading in
    a style tied to a numbering definition, a `SEQ` field in a caption, a list item numbered by
    `w:numPr`; or **written**, the number as text at the head of the paragraph, the build's own
    kind. Both is `mixed`; neither, `none`. It is read, not changed: this is what lets the
    assistant ask which the document should be, before anything renumbers it."""
    heading_styles, caption_styles, counted_styles, listing_styles = set(), set(), set(), set()
    for style in [] if styles is None else styles.iter(w("style")):
        sid, name = style.get(w("styleId")) or "", (style.find(w("name")).get(w("val")) or "").lower() if style.find(w("name")) is not None else ""
        if name.startswith("heading ") or sid.lower().startswith("heading"):
            heading_styles.add(sid)
        if "caption" in name or "caption" in sid.lower():
            caption_styles.add(sid)
        if name.startswith("toc ") or name == "table of figures" or sid.lower().startswith(("toc", "tableoffigures")):
            listing_styles.add(sid)  # the lines a contents or figures field lists, not numbers of their own
        num = style.find(f"{w('pPr')}/{w('numPr')}/{w('numId')}")
        if num is not None and num.get(w("val")) not in (None, "0"):
            counted_styles.add(sid)
    formats: dict[str | None, dict] = {}  # by number, the levels of the definition it names: one table, however many name it
    if numbering is not None:
        abstract = {a.get(w("abstractNumId")): {lvl.get(w("ilvl")): lvl.find(w("numFmt")) for lvl in a.findall(w("lvl"))}
                    for a in numbering.iter(w("abstractNum"))}
        for lvl in numbering.iter(w("lvl")):
            tied = lvl.find(w("pStyle"))
            if tied is not None:
                counted_styles.add(tied.get(w("val")))
        for num in numbering.iter(w("num")):
            ref = num.find(w("abstractNumId"))
            if ref is not None and ref.get(w("val")) in abstract:
                formats[num.get(w("numId"))] = abstract[ref.get(w("val"))]
    found = {"automatic": {"headings": 0, "captions": 0, "lists": 0}, "written": {"headings": 0, "captions": 0, "lists": 0}}
    for own in _paragraphs(document):
        ppr = own[0].find(w("pPr"))
        style_el = None if ppr is None else ppr.find(w("pStyle"))
        style = "" if style_el is None else style_el.get(w("val")) or ""
        num_id = None if ppr is None else ppr.find(f"{w('numPr')}/{w('numId')}")
        ilvl = None if ppr is None else ppr.find(f"{w('numPr')}/{w('ilvl')}")
        own_num = None if num_id is None else num_id.get(w("val"))
        text = "".join(t.text or "" for t in own if t.tag == w("t"))
        fields = " ".join([t.text or "" for t in own if t.tag == w("instrText")] + [f.get(w("instr")) or "" for f in own if f.tag == w("fldSimple")])
        if style in listing_styles:
            continue
        if style in heading_styles:
            if own_num not in (None, "0") or (own_num is None and style in counted_styles):
                found["automatic"]["headings"] += 1
            elif WRITTEN_HEADING.match(text):
                found["written"]["headings"] += 1
        elif SEQ_FIELD.search(fields):
            found["automatic"]["captions"] += 1
        elif style in caption_styles or WRITTEN_CAPTION.match(text):
            if WRITTEN_CAPTION.match(text):
                found["written"]["captions"] += 1
        elif own_num not in (None, "0"):
            fmt = formats.get(own_num, {}).get("0" if ilvl is None else ilvl.get(w("val")) or "0")
            if fmt is None or fmt.get(w("val")) not in ("bullet", "none"):
                found["automatic"]["lists"] += 1
        elif WRITTEN_ITEM.match(text):
            found["written"]["lists"] += 1
    automatic, written = any(found["automatic"].values()), any(found["written"].values())
    kind = "mixed" if automatic and written else "automatic" if automatic else "written" if written else "none"
    return {"kind": kind, **found}


def main(argv: list[str]) -> int:
    if len(argv) != 1 or argv[0] == "--help":
        print(json.dumps({"ok": False, "error": "usage: thai_docx check FILE.docx"}))
        return 2
    report = check(argv[0])
    print(json.dumps(report.as_dict(), ensure_ascii=False))
    if report.error is not None:
        return 2
    if any(f["code"] in ("package", "doctype", "size") for f in report.findings):
        return 2
    return 0 if report.ok else 1
