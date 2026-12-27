# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The body of word/document.xml: paragraphs, runs, tables, images, captions and fields,
as layout() arranged the document (ADR 0023, 0021, 0027).

`Package` in parts.py adds the package's other parts to this class.
"""

from __future__ import annotations

import re
import struct

from . import markdown as md
from .check import quoted_path
from .ooxml import PUNCTUATION, THAI_MARKS, is_complex, is_thai, joins
from .layout import (CAPTION_STYLE, SECTION_MARK, Held, caption_text, chapter_title, has_thai, heading_styles, image_only, layout,
                     list_entries, list_field, number_text)
from .settings import FONT_SPACES, MIN_CAPTION_TWIPS, MIN_TEXT_TWIPS, BuildError, half_up, page_size

def _bold_only(node: dict) -> bool:
    """A text inline whose run properties are the ones a caption's label carries: bold, nothing
    else — so the label, the number and the words after them belong in one run."""
    return bool(node.get("b")) and not (node.get("i") or node.get("strike") or node.get("code")
                                        or node.get("u") or node.get("sup") or node.get("sub") or node.get("link"))


def _formatted(node: dict) -> bool:
    """A text inline that carries any formatting of its own, so a number joined to it would
    take that formatting rather than the heading style's."""
    return bool(node.get("b") or node.get("i") or node.get("strike") or node.get("code")
                or node.get("u") or node.get("sup") or node.get("sub") or node.get("link"))


CODE_FONT = "Consolas"
# Styles whose own definition fixes the alignment — parts.py writes a <w:jc> into each of them but
# TOCHeading, which takes that of the Heading1 it is based on.
# A paragraph in one of these takes its style's alignment, so latin_jc must leave it alone; held
# by test_the_styles_that_fix_alignment_are_the_ones_named.
STYLE_FIXES_ALIGNMENT = frozenset({"Heading" + str(n) for n in range(1, 7)} | {"CodeBlock", "TOCHeading"})
_PSTYLE = re.compile(r'<w:pStyle w:val="([^"]+)"/>')
# The box a task list draws, and the font that has it. Not ☐/☑ in Segoe UI Symbol: those
# characters live only in symbol fonts, and the one Windows has is on no other machine, so the
# box vanished everywhere else (ADR 0033). A white and a black square are in every ordinary
# text font, and Arial is on Windows and macOS and is what fontconfig gives for Arial on Linux.
SYMBOL_FONT = "Arial"
BOX, BOX_CHECKED = "□ ", "■ "
NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"
XML = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"  # the theme, and a picture's own namespace
EMU_PER_PX = 9525  # at 96 dpi
EMU_PER_TWIP = 635
EMU_PER_MM = 36000
# The most pixels a side this writes: a PNG may declare two thousand million, and an extent
# from that is past what the format can hold, or rounds to nothing once it is made to fit.
MAX_SIDE_PX = 20000
# In an appendix's heading, for the numId of the appendices' list, which is known once every ordered
# list has one: the package puts it in. Like SECTION_MARK, a character the input cannot hold.
APPENDIX_MARK = "\x01"
# A run says it is complex script where its text is complex script, and says nothing where it is
# not (ADR 0039, amending cause 2 of ADR 0004). Omission is how it says nothing: no style and no
# document default carries the element either, so there is nothing to inherit. Whether the text
# also says *which* complex-script language it is in is --thai-language's to decide (ADR 0038);
# `w:bidi="th-TH"` reaches no run that holds no complex script, so it goes on the marked runs.
# No run carries `w:lang` otherwise: docDefaults declares the Latin and East Asian languages once.
CS = "<w:cs/>"
CS_THAI = '<w:cs/><w:lang w:bidi="th-TH"/>'
# The characters with no script of their own, which go with the letter before them: every space
# the input takes (FONT_SPACES), and two more that a file given to repair may hold — the carriage
# return, and U+0085, a control character, where a `…` of old Thai text was decoded from the wrong
# table. Written out, because `isspace` here and `\s` in JavaScript are each language's own list,
# and U+0085 is in the first alone.
SPACES = frozenset(FONT_SPACES + "\r\u0085")


def _script(ch: str) -> str:
    """`C` complex script, `L` not, `N` a space — it takes the script of the letter before it —
    and `P` punctuation, which is Thai only between Thai.

    Thai is the complex script this skill writes. Arabic digits are not complex script, which is
    measured, not assumed: Word cuts `120 ` out of a Thai sentence and leaves it unmarked; and a
    comma between Thai and Latin starts the Latin run (2026-09-22, what Word writes when a person
    types). Punctuation with Thai on both sides — `พ.ศ`, `๑.๑`, the brackets and quotes of a Thai
    phrase — is not a Latin run cut into a Thai word (B-05, ADR 0039, Later).
    """
    if is_complex(ch):
        return "C"
    if ch in SPACES:
        return "N"
    return "P" if ch in PUNCTUATION else "L"


def script_runs(text: str, before: str = "", after: str = "", thai: bool = False) -> list[tuple[bool, str]]:
    """`text` cut where the script changes, as Word cuts it (ADR 0039).

    `before` and `after` are the scripts (`C` or `L`) of the nearest letters outside `text` in
    its paragraph, so a mark in a text node of its own — after a bold word or a link — reads the
    letters beside it (the review of 0.3.0, B-04). With `thai`, a complex-script stretch is cut
    again where Thai meets another complex script, so the Thai language is written on Thai
    alone (B-09).

    A neutral character takes the script of the strong character before it. One that opens the
    text has none before it, so it takes the first strong character instead, and text that is
    neutral throughout is not complex script — neither case was measured in Word, and neither is
    visible while a run's Latin and complex-script fonts and sizes are the same. An empty string
    is one piece, so an empty paragraph still carries a run for fidelity to read.
    """
    if not text:
        return [(False, "")]
    # a joiner between two letters of Persian or Devanagari is part of the word it joins (B-D1)
    marks = ["C" if joins(text, i) else _script(ch) for i, ch in enumerate(text)]
    # punctuation takes Thai where the nearest letter on each side that has one is Thai
    left, right, last = [""] * len(marks), [""] * len(marks), before
    for i, m in enumerate(marks):
        left[i] = last
        last = m if m in "CL" else last
    last = after
    for i in range(len(marks) - 1, -1, -1):
        right[i] = last
        last = marks[i] if marks[i] in "CL" else last
    marks = [("C" if {left[i], right[i]} - {""} == {"C"} else "L") if m == "P" else m for i, m in enumerate(marks)]
    first = next((m for m in marks if m != "N"), "L")
    out: list[str] = []
    prev = ""
    for m in marks:
        if m == "N":
            out.append(prev or first)
        else:
            out.append(m)
            prev = m
    if thai:
        # Thai (`T`) and every other complex script (`O`) apart; what is neither takes the one
        # before it, or the first after it
        kinds = ["T" if is_thai(ch) else "O" if is_complex(ch) else "" for ch in text]
        first_kind = next((k for k, o in zip(kinds, out, strict=True) if k and o == "C"), "T")
        prev_kind = ""
        for i, o in enumerate(out):
            if o != "C":
                prev_kind = ""
                continue
            # kept once found: every character between here and that letter takes it too
            prev_kind = kinds[i] or prev_kind or next((kinds[j] for j in range(i, len(text)) if kinds[j] and out[j] == "C"), first_kind)
            out[i] = "C" + prev_kind
    pieces, start = [], 0
    for i in range(1, len(text) + 1):
        if i == len(text) or out[i] != out[start]:
            pieces.append((out[start].startswith("C"), text[start:i]))
            start = i
    return pieces


def letter_script(text: str, last: bool) -> str:
    """The script (`C` or `L`) of the first — or, with `last`, the last — letter in `text`
    that has one, or ""."""
    for ch in (reversed(text) if last else text):
        m = _script(ch)
        if m in "CL":
            return m
    return ""
# Word's own table default; with no table style it would otherwise be 0 and text touches the borders
CELL_MARGINS = '<w:tblCellMar><w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar>'
CELL_MARGIN_TWIPS = 216  # the two margins above, which a cell's text does not reach
# How wide a character is, in thousandths of an em, by the class it belongs to — the mean advance
# of the class in TH Sarabun New (its hmtx and cmap tables, read 2026-12-10): a mark above or
# below the letter advances nothing; a consonant 0.406; a vowel written as a letter, ๆ and ฯ
# 0.308; a Thai digit 0.449; an Arabic digit 0.362; a lower-case letter 0.335; an upper-case one
# 0.401; other ASCII 0.198. A character of another script is taken at half an em.
THAI_VOWEL_LETTERS = frozenset("ฯะาำเแโใไๅๆ")
# Code is drawn in CODE_FONT, which gives every character 1126 of its 2048 units; the document's
# font draws a complex script there too (Writer.run_props).
CODE_ADVANCE = 550
# What a column is asked to hold on one line: a Thai word of up to eight letters that advance, or
# a run of other characters — a date, an address, a code, a Latin word — of up to sixteen. A
# longer Thai run is a phrase, which an application breaks between its words by dictionary; the
# build has none (ADR 0034) and asks for the first eight letters of it. A Thai digit is no letter:
# a date in Thai digits is a run of other characters, and so is a number with a short Thai word
# joined to it (ศธ๐๒๐๑/๑๒๓๔).
UNBROKEN_THAI = 8
UNBROKEN_OTHER = 16
# What a column asks for, in tenths of what its word measures: a tenth over. A class is a mean, and
# a word of its wider letters is wider; bold, which the header row is drawn in, is about five
# hundredths wider; and a cell has to give a word a few twips more than it is drawn in. It is an
# allowance and not a fit: a word of the widest letters, or an address with an @, can be wider still.
ASKED = 11
_WORD = re.compile("[^ \t\n]+")
_THAI_RUN = re.compile("[\u0e01-\u0e3a\u0e40-\u0e4e]+")


def advance_milli(ch: str) -> int:
    o = ord(ch)
    if o in THAI_MARKS:
        return 0
    if 0x0E01 <= o <= 0x0E2E:
        return 406
    if ch in THAI_VOWEL_LETTERS:
        return 308
    if 0x0E50 <= o <= 0x0E59:
        return 449
    if 48 <= o <= 57:
        return 362
    if 97 <= o <= 122:
        return 335
    if 65 <= o <= 90:
        return 401
    if o < 128:
        return 198
    return 500


def widest_word(cell: list[dict], hp: int) -> tuple[int, str]:
    """The width in twips a cell asks for beside its margins, at `hp` half-points: that of its widest
    word — text between spaces or line breaks — and the word itself. A run in it of more than
    UNBROKEN_THAI Thai letters is a phrase and asks for its first ones; what stands before and
    after a phrase asks for a width of its own, its first UNBROKEN_OTHER characters. Only a
    character that advances is counted."""
    text = md.inline_text(cell)
    advances = [CODE_ADVANCE if node.get("code") and not is_complex(c) else advance_milli(c)
                for node in cell for c in md.inline_text([node])]
    widest, word = 0, ""
    for m in _WORD.finditer(text):
        pieces, start = [], m.start()
        for thai in _THAI_RUN.finditer(text, m.start(), m.end()):
            if sum(1 for a in advances[thai.start():thai.end()] if a) > UNBROKEN_THAI:
                pieces += [(start, thai.start(), UNBROKEN_OTHER), (thai.start(), thai.end(), UNBROKEN_THAI)]
                start = thai.end()
        for at, end, cap in [*pieces, (start, m.end(), UNBROKEN_OTHER)]:
            milli = sum([a for a in advances[at:end] if a][:cap])
            if milli > widest:
                widest, word = milli, m.group(0)
    # an em is 10 twips to the half-point
    return (widest * hp * 10 * ASKED + 5000) // 10000, word
def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# What a URI may carry as it is (RFC 3986): the rest — a space, Thai, a quote — is written as
# the percent-encoded bytes of its UTF-8, as Word writes it. A `%` already there stays, so a
# link encoded once is not encoded twice. The text a reader sees is not this; it is unchanged.
URI_AS_IS = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:/?#[]@!$&'()*+,;=%")


def uri(link: str) -> str:
    return "".join(ch if ch in URI_AS_IS else "".join("%%%02X" % b for b in ch.encode("utf-8")) for ch in link)


def attr(s: str) -> str:
    """An attribute value with its double quotes."""
    return '"' + esc(s).replace('"', "&quot;").replace("\t", "&#9;").replace("\n", "&#10;").replace("\r", "&#13;") + '"'


# --- images --------------------------------------------------------------------


def _within(wpx: int, hpx: int) -> tuple[int, int]:
    if wpx > MAX_SIDE_PX or hpx > MAX_SIDE_PX:
        raise BuildError("image is " + str(wpx) + " by " + str(hpx) + " pixels; this skill writes none wider or taller than "
                         + str(MAX_SIDE_PX))
    return wpx, hpx


def _image_size(data: bytes) -> tuple[str, int, int]:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        wpx, hpx = struct.unpack(">II", data[16:24])
        if not (wpx and hpx):
            raise BuildError("image has no width or height")
        # a signature and an IHDR say how big the picture is, not that its pixels arrived;
        # a copy or a download that stopped has both, and Word draws a blank frame for it
        if data[-8:-4] != b"IEND":
            raise BuildError("image stops partway: a PNG ends with its IEND chunk and this one does not")
        return "png", *_within(wpx, hpx)
    if data[:3] == b"\xff\xd8\xff":
        i = 2
        while i + 9 <= len(data):
            if data[i] != 0xFF:
                i += 1
                continue
            marker = data[i + 1]
            if marker in (0xD8, 0x01, 0xFF) or 0xD0 <= marker <= 0xD7:
                i += 1 if marker == 0xFF else 2
                continue
            length = (data[i + 2] << 8) | data[i + 3]
            if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                hpx = (data[i + 5] << 8) | data[i + 6]
                wpx = (data[i + 7] << 8) | data[i + 8]
                if not (wpx and hpx):
                    raise BuildError("image has no width or height")
                if data[-2:] != b"\xff\xd9":
                    raise BuildError("image stops partway: a JPEG ends with its end-of-image marker and this one does not")
                return "jpeg", *_within(wpx, hpx)
            if length < 2:
                break
            i += 2 + length
    raise BuildError("image is not a PNG or JPEG file (by its bytes, not its name)")


# --- the writer ----------------------------------------------------------------


class Writer:
    def __init__(self, doc: md.Document, opts: dict, read_image):
        """`read_image(src)` returns (resolved path, bytes), or raises BuildError."""
        self.doc, self.opts = doc, opts
        self.read_image = read_image
        self.rels: list[tuple[str, str, str, bool]] = []  # id, type, target, external: the document's
        # a relationship id belongs to the part that holds it (OPC): a link or a picture in a
        # footnote named one of the document's, and a picture there broke the part (B-02, B-03)
        self.footnote_rels: list[tuple[str, str, str, bool]] = []
        self.part_rels = self.rels  # the relationships of the part being written
        self.held = {False: Held(), True: Held()}  # what the body holds so far, and what the footnotes do
        self.media: list[tuple[str, bytes]] = []  # part name, bytes
        self.image_media: dict[str, tuple[str, int, int]] = {}  # path: media target, pixels wide, high
        self.image_rid: dict[tuple[bool, str], str] = {}  # (in a footnote, path): its id in that part
        self.caption_pictures = 0  # how many pictures the paragraph before a caption holds
        self.doc_pr = 0
        self.has_ordered_list = False  # whether --auto-numbering has anything to count (ADR 0028)
        self.no_room_lines: set[int] = set()  # the lines whose picture was said to have no room
        self.image_twips = 0  # the width the last image was drawn at, for --caption-matches-object
        self.indent_twips = 0  # what the paragraph being written takes off the line a picture sits on
        self.cs = CS_THAI if opts["thai_language"] else CS
        self.cs_all = opts["force_cs_whole_doc"]  # mark every run, as releases before 0.2.0 did
        self.scripts: set[bool] = set()  # whether a run of each kind was written: a flag's need
        self.table_caption = ""  # the text of the `Table:` caption just written, for its table's tblCaption
        # a style is not a run: it names the Latin language for an application that reads
        # styles but not docDefaults, and never says complex script, which each run says
        self.style_lang = '<w:lang w:val="en-US"' + (' w:bidi="th-TH"' if opts["thai_language"] else "") + "/>"
        self.heading_props, self.style_warnings = heading_styles(doc)
        self.items, self.regions, self.layout_warnings = layout(doc, opts)
        self.nums: list[tuple[int, int, int]] = []  # numId, start, level
        self.has_chapters = "chapters" in self.regions or "appendices" in self.regions  # headings Word numbers by region
        self.counts = {"headings": 0, "paragraphs": 0, "list_items": 0, "tables": 0, "table_rows": 0,
                       "code_blocks": 0, "images": 0, "footnotes": 0, "links": 0}
        pw, ph = page_size(opts)
        top, right, bottom, left = (half_up(m * 1440) for m in opts["margins"])
        self.page = (pw, ph, top, right, bottom, left)
        self.text_width_twips = pw - left - right

    def more(self, what: str, text: str) -> None:
        self.held[self.part_rels is self.footnote_rels].more(what, text)

    def rel(self, kind: str, target: str, external: bool = False) -> str:
        self.more("links", target)
        rid = "rId" + str(len(self.part_rels) + 1)
        self.part_rels.append((rid, kind, target, external))
        return rid

    # -- inlines --

    def marker(self, complex_script: bool, thai: bool = True) -> str:
        """What says a run is complex script, or nothing when its text is not; the Thai language
        only on Thai (B-09)."""
        self.scripts.add(complex_script)
        if not (complex_script or self.cs_all):
            return ""
        return self.cs if thai else CS

    @staticmethod
    def rpr(props: str) -> str:
        """A run's properties, or nothing at all rather than an empty element."""
        return "<w:rPr>" + props + "</w:rPr>" if props else ""

    def runs(self, text: str, props: str = "", before: str = "", after: str = "", proofless: str | None = None) -> str:
        """`text` as runs, one per stretch of a single script (ADR 0039).

        Two stretches that end up with the same run properties are one run again: cause 4 of
        ADR 0004 says contiguous text with the same formatting is one run, and the checker holds
        the build to it. Under --force-cs-whole-doc every stretch carries the same marker, so
        this puts the whole text back into the one run releases before 0.2.0 wrote.

        `proofless`, when given, is the properties of a stretch that holds no complex script:
        code, which no language proofs (B-D2).
        """
        grouped: list[list] = []
        for complex_script, piece in script_runs(text, before, after, self.opts["thai_language"]):
            own = props if proofless is None or complex_script else proofless
            rpr = self.rpr(own + self.marker(complex_script, not complex_script or any(is_thai(c) for c in piece)))
            if grouped and grouped[-1][0] == rpr:
                grouped[-1][1] += piece
            else:
                grouped.append([rpr, piece])
        out = []
        for rpr, piece in grouped:
            body = "<w:tab/>".join('<w:t xml:space="preserve">' + esc(part) + "</w:t>" for part in piece.split("\t"))
            out.append("<w:r>" + rpr + body + "</w:r>")
        return "".join(out)

    def run_props(self, node: dict, bold: bool = False, no_proof: bool = False) -> str:
        p = []
        if node.get("link"):
            p.append('<w:rStyle w:val="Hyperlink"/>')
        if node.get("code"):
            p.append('<w:rFonts w:ascii="' + CODE_FONT + '" w:hAnsi="' + CODE_FONT + '" w:cs=' + attr(self.opts["font"]) + "/>")
        if node.get("b") or bold:
            p.append("<w:b/><w:bCs/>")
        if node.get("i"):
            p.append("<w:i/><w:iCs/>")
        if node.get("strike"):
            p.append("<w:strike/>")
        if no_proof:
            p.append("<w:noProof/>")
        if node.get("u"):
            p.append('<w:u w:val="single"/>')
        if node.get("sup"):
            p.append('<w:vertAlign w:val="superscript"/>')
        elif node.get("sub"):
            p.append('<w:vertAlign w:val="subscript"/>')
        return "".join(p)

    def text_run(self, node: dict, bold: bool = False, context: tuple[str, str] = ("", "")) -> str:
        # code is proofed as no language: a spelling checker underlines every identifier in it,
        # in every application. Only where the text holds no complex script, because proofing
        # off is Thai line breaking off too (ADR 0004, cause 3; the review of 0.3.0, B-D2)
        proofless = self.run_props(node, bold, True) if node.get("code") or node.get("no_proof") else None
        return self.runs(node["s"], self.run_props(node, bold), *context, proofless=proofless)

    def written_alike(self, nodes: list[dict], bold: bool) -> list[dict]:
        """The inlines with texts side by side that are written alike as one text: they are one run,
        or an application may break the word between two (cause 4). The reader cannot know which are:
        a header cell is bold whatever part of it is marked bold, a link with no destination is
        written as the words around it, and a link may stand beside the bare address it leads to."""
        groups: list[list[dict]] = []
        last = None
        for n in nodes:
            how = ((self.run_props(n, bold), n.get("link") or None, n.get("title"), bool(n.get("code") or n.get("no_proof")))
                   if n["t"] == "text" else None)
            if how is not None and how == last:
                groups[-1].append(n)
            else:
                groups.append([n])
            last = how
        return [g[0] if len(g) == 1 else dict(g[0], s="".join(n["s"] for n in g)) for g in groups]

    def inlines(self, nodes: list[dict], bold: bool = False) -> str:
        nodes = self.written_alike(nodes, bold)
        # each text node's nearest letters outside it in the paragraph, through the text nodes
        # beside it: what a mark at its edge reads (B-04)
        context = [("", "")] * len(nodes)
        last = ""
        for k, n in enumerate(nodes):
            if n["t"] != "text":
                last = ""
                continue
            context[k] = (last, "")
            last = letter_script(n["s"], True) or last
        last = ""
        for k in range(len(nodes) - 1, -1, -1):
            n = nodes[k]
            if n["t"] != "text":
                last = ""
                continue
            context[k] = (context[k][0], last)
            last = letter_script(n["s"], False) or last
        out = []
        i = 0
        while i < len(nodes):
            n = nodes[i]
            if n["t"] == "text" and n.get("link"):
                j = i
                # one hyperlink runs as far as the text shares both its address and its title
                while (j < len(nodes) and nodes[j]["t"] == "text" and nodes[j].get("link") == n["link"]
                       and nodes[j].get("title") == n.get("title")):
                    j += 1
                rid = self.rel(REL + "hyperlink", uri(n["link"]), external=True)
                self.counts["links"] += 1
                runs = "".join(self.text_run(nodes[k], bold, context[k]) for k in range(i, j))
                title = n.get("title")  # the link's title, which Word shows as it is pointed at (B-11)
                self.more("titles", title or "")
                out.append('<w:hyperlink r:id="' + rid + '"' + (" w:tooltip=" + attr(title) if title else "")
                           + ' w:history="1">' + runs + "</w:hyperlink>")
                i = j
                continue
            t = n["t"]
            if t == "text":
                out.append(self.text_run(n, bold, context[i]))
            elif t == "hardbreak":
                out.append("<w:r>" + self.rpr(self.marker(False)) + "<w:br/></w:r>")
            elif t == "task":
                mark = BOX_CHECKED if n["checked"] else BOX
                out.append(self.runs(mark, '<w:rFonts w:ascii="' + SYMBOL_FONT + '" w:hAnsi="' + SYMBOL_FONT
                                     + '" w:cs="' + SYMBOL_FONT + '"/>'))
            elif t == "footnote_ref":
                out.append("<w:r>" + self.rpr('<w:rStyle w:val="FootnoteReference"/>' + self.marker(False))
                           + '<w:footnoteReference w:id="' + str(n["id"]) + '"/></w:r>')
            elif t == "image":
                try:
                    out.append(self.image(n))
                except BuildError as exc:  # whatever the reason, refused at its line, as the parser refuses
                    raise md.Unsupported(n["line"], exc.what) from None
            i += 1
        if not out:  # an empty paragraph still carries a run, so fidelity reads it
            out.append(self.runs(""))
        return "".join(out)

    def image(self, node: dict) -> str:
        src = node["src"]
        # a drive letter (`C:\`, `C:/`) is a path, not a URL scheme: it goes to the rules a path
        # goes to, which say whether it is inside the folders a build may read (ADR 0040)
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:", src) and not re.match(r"^[A-Za-z]:[\\/]", src):
            raise BuildError("image '" + md.quoted_address(src) + "': remote images are not supported; only local PNG or JPEG files")
        path, data = self.read_image(src)
        if path not in self.image_media:
            try:
                kind, wpx, hpx = _image_size(data)
            except BuildError as exc:  # which picture, when a document holds several
                raise BuildError("image '" + quoted_path(src) + "'" + exc.what[len("image"):]) from None
            n = len(self.media) + 1
            self.media.append(("word/media/image" + str(n) + "." + kind, data))
            self.image_media[path] = ("media/image" + str(n) + "." + kind, wpx, hpx)
            self.counts["images"] += 1
        target, wpx, hpx = self.image_media[path]
        key = (self.part_rels is self.footnote_rels, path)
        if key not in self.image_rid:
            self.image_rid[key] = self.rel(REL + "image", target)
        rid = self.image_rid[key]
        cx, cy = wpx * EMU_PER_PX, hpx * EMU_PER_PX
        max_cx = (self.text_width_twips - self.indent_twips) * EMU_PER_TWIP
        if cx > max_cx:
            if max_cx < EMU_PER_MM and node["line"] not in self.no_room_lines:
                self.no_room_lines.add(node["line"])  # once a line: a row of a table may hold sixty
                self.layout_warnings.append("line " + str(node["line"]) + ": a picture has less than a millimetre of room beside its"
                                            " margin or indent, and is drawn too small to see; give it a wider column, or a place"
                                            " outside the table or the list")
            cy = cy * max_cx // cx
            cx = max_cx
        # and to the page's height: a picture taller than the text area runs off the page
        _pw, ph, top, _right, bottom, _left = self.page
        max_cy = (ph - top - bottom) * EMU_PER_TWIP
        if cy > max_cy:
            cx = cx * max_cy // cy
            cy = max_cy
        cx, cy = max(cx, 1), max(cy, 1)  # a side of nothing is no picture
        self.image_twips = cx // EMU_PER_TWIP  # what --caption-matches-object measures the caption against
        self.doc_pr += 1
        k = str(self.doc_pr)
        self.more("titles", node.get("title") or "")
        return (
            "<w:r>" + self.rpr(self.marker(False)) + "<w:drawing>"
            '<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="' + str(cx) + '" cy="' + str(cy) + '"/>'
            '<wp:docPr id="' + k + '" name="Picture ' + k + '" descr=' + attr(node["alt"])
            + (" title=" + attr(node["title"]) if node.get("title") else "") + "/>"
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'
            '<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="Picture ' + k + '"/><pic:cNvPicPr/></pic:nvPicPr>'
            '<pic:blipFill><a:blip r:embed="' + rid + '"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
            '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="' + str(cx) + '" cy="' + str(cy)
            + '"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
            "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
        )

    # -- blocks --

    def paragraph(self, inlines: list[dict], style: str | None = None, ppr: str = "", bold: bool = False, lead: str = "") -> str:
        head = ('<w:pStyle w:val="' + style + '"/>' if style else "") + ppr
        self.counts["paragraphs"] += 1
        return "<w:p><w:pPr>" + head + self.latin_jc(head, md.inline_text(inlines)) + "</w:pPr>" + lead + self.inlines(inlines, bold) + "</w:p>"

    def latin_jc(self, head: str, text: str) -> str:
        """Thai distributed fills a line by spreading what is on it, which is how Thai is set
        — it has no spaces between words — and not how English is: a paragraph with no Thai in
        it keeps the ordinary left alignment, so "(2024a)" does not come out as "( 2 0 2 4 a)"
        and a title does not stretch across the page. Alignment only — ADR 0023 stands.

        A paragraph whose style already fixes an alignment is left as it is: an English heading
        under `heading-1: text-align: center` is centred like its Thai twin, and nothing here
        repeats what CodeBlock's own definition says."""
        if self.opts["align"] != "thai" or "<w:jc " in head or not text or has_thai(text):
            return ""
        style = _PSTYLE.search(head)
        if style is not None and style.group(1) in STYLE_FIXES_ALIGNMENT:
            return ""
        return '<w:jc w:val="left"/>'

    def title_break(self, item: dict) -> str:
        """--chapter-title-on-new-line: the number keeps the first line and the heading's own
        text starts the next one."""
        if not self.opts["chapter_title_on_new_line"] or not chapter_title(item):
            return ""
        return "<w:r>" + self.rpr(self.marker(False)) + "<w:br/></w:r>"

    def numbers_are_text(self) -> bool:
        """Whether the build writes this document's numbers itself, instead of asking the
        application for them (ADR 0036). It is one answer for the whole document, never a
        number here and a field there: a document that renumbers its headings but not its
        captions goes wrong silently the first time a reader inserts a chapter.

        The build writes them unless `--auto-numbering` asks otherwise, because a written
        number reads the same in all five applications and a counted one does not — both
        measured on 2026-09-19:

        - **Thai digits.** LibreOffice draws `thaiNumbers` as 1, 2, 3, and does not read a
          `custom` format at all.
        - **Regions.** A caption inside chapters takes its number from `STYLEREF 1 \\s`, which
          LibreOffice answers with the chapter's *title*, and from a `SEQ` whose restart at each
          chapter it ignores.

        With `--auto-numbering` the application counts, whole: headings, ordered lists and
        captions renumber themselves as a reader edits, in Word — and `references/numbering.md`
        says what each of the other four draws."""
        return not self.opts["auto_numbering"]

    def field_runs(self, instr: str, result: str, rpr: str) -> str:
        """A field and the result the build already knows, between `separate` and `end`."""
        return (
            "<w:r>" + self.rpr(rpr + self.marker(False)) + '<w:fldChar w:fldCharType="begin"/></w:r>'
            "<w:r>" + self.rpr(rpr + self.marker(False)) + '<w:instrText xml:space="preserve"> ' + esc(instr) + " </w:instrText></w:r>"
            "<w:r>" + self.rpr(rpr + self.marker(False)) + '<w:fldChar w:fldCharType="separate"/></w:r>'
            + self.runs(result, rpr)
            + "<w:r>" + self.rpr(rpr + self.marker(False)) + '<w:fldChar w:fldCharType="end"/></w:r>'
        )

    def numbered_levels(self) -> set[int]:
        """Heading levels the numbering part numbers: the chapter level whenever there are
        chapters, the rest with --heading-numbers."""
        rest = set(range(2, 7)) if self.opts["heading_numbers"] else set()
        return ({1} | rest) if self.has_chapters else ({1} | rest if self.opts["heading_numbers"] else set())

    def heading_num_id(self) -> int:
        """After every ordered list's numId, which the body and the footnotes have handed out by the
        time styles are written — and not before: a heading of the body carries APPENDIX_MARK."""
        return len(self.nums) + 2

    def numbered_heading(self, item: dict) -> tuple[list[dict], str, str]:
        """A heading's inlines and what goes before them: its number, written into the paragraph
        as text (ADR 0036). The number carries no run properties of its own, so it takes the
        heading style's — the size, weight and colour of the words beside it, which is what ADR
        0027 asked a numbering level to repeat. Where the first word is unformatted the number
        joins its run rather than sitting in one beside it, formatted alike (cause 4)."""
        b, inlines = item["block"], item["block"]["inlines"]
        if not self.numbers_are_text():
            # the numbering part numbers the heading, through its style or its own list
            ppr = ""
            if item.get("toc_heading"):
                # the contents' title takes no number; its style is based on Heading1, whatever level
                # it is written at, so where Heading1 carries the list the paragraph steps out of it
                ppr = '<w:numPr><w:numId w:val="0"/></w:numPr>' if self.heading_numbering() else ""
            elif self.regions and item["region"] != "chapters" and b["level"] in self.numbered_levels():
                # appendices take their own list ("ภาคผนวก ก"); headings in any other region, none
                ppr = ('<w:numPr><w:ilvl w:val="' + str(b["level"] - 1) + '"/><w:numId w:val="' + APPENDIX_MARK + '"/></w:numPr>'
                       if item["region"] == "appendices" and "number" in item else '<w:numPr><w:numId w:val="0"/></w:numPr>')
            return inlines, ppr, self.title_break(item)
        if "number" not in item:
            return inlines, "", ""
        brk = self.title_break(item)
        if not brk and inlines and inlines[0]["t"] == "text" and not _formatted(inlines[0]):
            return [dict(inlines[0], s=item["number"] + " " + inlines[0]["s"])] + inlines[1:], "", ""
        text = item["number"] if brk else item["number"] + " "
        if not inlines and not brk:  # a heading of no words: its number is the whole of it, one run
            return [{"t": "text", "s": text}], "", ""
        return inlines, "", (self.runs(text) + brk)

    def body(self) -> str:
        """The document's own top level, as layout() arranged it: sections apart by
        SECTION_MARK, captions, directives, and headings outside the chapters unnumbered."""
        out = []
        for item in self.items:
            b = item["block"]
            if item.get("new_section"):
                out.append(SECTION_MARK)
            if "caption" in item:
                out.append(self.caption(item["caption"], item.get("keep_next", False), b["line"]))
                if item["caption"]["kind"] == "table":
                    self.table_caption = caption_text(item["caption"])
            elif b["t"] == "directive":
                out.append(self.field(list_field(b["name"], self.opts), entries=list_entries(self.items, b["name"])))
            elif b["t"] == "heading":
                self.counts["headings"] += 1
                inlines, ppr, lead = self.numbered_heading(item)
                style = "TOCHeading" if item.get("toc_heading") else "Heading" + str(b["level"])
                out.append(self.paragraph(inlines, style, ppr, lead=lead))
            else:
                out.append(self.blocks([b], body=True, keep_next=item.get("keep_next", False)))
            self.more("text", out[-1])
        return "".join(out)

    def caption(self, c: dict, keep_next: bool, line: int) -> str:
        """Label and number, bold, then the caption text. Where the document's numbers are the
        build's own (ADR 0036) the number is text. With `--auto-numbering` it is the pair of
        fields Word's own Insert Caption writes — the chapter from a STYLEREF, the count from a
        SEQ named after the label and starting again at each chapter, in Thai digits when those
        are asked for — with the results written in, so an application that never updates fields
        still shows them. `settings.xml` carries the label itself (`captions_xml`)."""
        self.counts["paragraphs"] += 1
        bold = "<w:b/><w:bCs/>"

        def run(text: str, rpr: str) -> str:
            return self.runs(text, rpr)

        # --caption-hanging-indent: the label and number keep the margin and every line after
        # the first is indented, so a caption that runs on reads as one block beside its number
        hang = half_up(self.opts["caption_hanging_indent"] * 1440)
        left, right, boxed = self.caption_box(c, hang, line)
        attrs = ([' w:left="' + str(left + hang) + '"'] if left + hang else []) + ([' w:right="' + str(right) + '"'] if right else [])
        ind = ("<w:ind" + "".join(attrs) + (' w:hanging="' + str(hang) + '"' if hang else "") + "/>") if attrs or hang else ""
        ppr = ('<w:pStyle w:val="' + CAPTION_STYLE[c["kind"]] + '"/>' + ("<w:keepNext/>" if keep_next else "")
               + ind + ('<w:jc w:val="center"/>' if c["kind"] == "figure" and not boxed else "")
               + ('<w:jc w:val="' + self.box_jc(None) + '"/>' if boxed and self.box_jc(None) else ""))
        ppr += self.latin_jc(ppr, caption_text(c))
        rest = c["inlines"]
        if not self.numbers_are_text():
            out = "<w:p><w:pPr>" + ppr + "</w:pPr>" + run(c["label"] + " ", bold)
            if c["chapter"]:
                out += self.field_runs("STYLEREF 1 \\s", c["chapter"], bold) + run("-", bold)
            # the counter is named after the label, which is what Word's own Insert Caption
            # names it: a caption a reader inserts then continues this document's numbering
            # instead of starting a second count beside it
            seq = ("SEQ " + c["label"] + " \\* " + ("ThaiArabic" if self.opts["thai_digits"] else "ARABIC")
                   + (" \\s 1" if c["reset"] else ""))
            out += self.field_runs(seq, c["seq"], bold)
            if rest and rest[0]["t"] == "text":
                out += self.inlines([dict(rest[0], s=" " + rest[0]["s"])] + rest[1:])
            elif rest:
                out += run(" ", "") + self.inlines(rest)
            return out + "</w:p>"
        number = (c["chapter"] + "-" if c["chapter"] else "") + c["seq"]
        head = c["label"] + " " + number
        if rest and rest[0]["t"] == "text" and _bold_only(rest[0]):
            # the caption opens in bold, as the label does: one run, or two formatted alike (cause 4)
            out = "<w:p><w:pPr>" + ppr + "</w:pPr>" + self.inlines([dict(rest[0], s=head + " " + rest[0]["s"])] + rest[1:])
            return out + "</w:p>"
        out = "<w:p><w:pPr>" + ppr + "</w:pPr>" + run(head, bold)
        if rest and rest[0]["t"] == "text":
            # the space joins the first text run: a run of its own would sit beside one formatted alike (cause 4)
            out += self.inlines([dict(rest[0], s=" " + rest[0]["s"])] + rest[1:])
        elif rest:
            out += run(" ", "") + self.inlines(rest)
        return out + "</w:p>"

    def box_jc(self, jc: str | None) -> str | None:
        """The alignment of a paragraph inside a box — a table cell, a caption boxed to its
        picture: the column's own centre or right, and otherwise, under `--align thai`, justified
        at the spaces between words. Thai distributed alignment is for the paragraphs of the body
        alone (the maintainer's decision, 2026-09-27): it spreads a line's letters apart where the
        line holds less text than its width, which a narrow box does on nearly every line. A
        column marked left stays left; without `--align thai` nothing is written."""
        if jc in ("center", "right"):
            return jc
        if self.opts["align"] != "thai":
            return None
        return "left" if jc == "left" else "both"

    def caption_box(self, c: dict, hang: int, line: int) -> tuple[int, int, bool]:
        """The indents that make a caption as wide as the picture it belongs to, in twips
        (`--caption-matches-object`), and whether it is boxed; (0, 0, False) for a caption that fills
        the text width, centred as a figure's caption is. Under more than one picture it fills the
        text width: the box once took the last picture's width (the review of 0.3.0, B-07).

        Only a picture: a table is written at the full width of the text, so its caption already
        ends where it does. The width is the one the image was drawn at — its own, or the text
        width where the picture was wider — and never less than 3 inches, or the text width where
        that is less: under a small picture a caption would otherwise stand a few words to a line.
        Where `--center-images` centres the picture the slack is split, so the box is centred with
        it; otherwise it starts at the margin, where the picture does. The width is the last
        picture written, which is this caption's: a `Figure:` caption is made only where the
        paragraph just before it holds a picture and nothing else (layout.py). A caption in a box
        is not centred: its first line starts at the box's left edge — the picture's, where the picture
        is 3 inches or wider — and under `--align thai` it
        is justified at the spaces between words, never distributed (`box_jc`).

        A box that `hang` leaves less than an inch for the caption's lines gives its caption the
        text width instead, and says so: a box narrower than that stands one character to a
        line, or less than none."""
        if not (self.opts["caption_matches_object"] and c["kind"] == "figure" and self.image_twips) or self.caption_pictures > 1:
            return 0, 0, False
        box = max(min(self.image_twips, self.text_width_twips), min(MIN_CAPTION_TWIPS, self.text_width_twips))
        if box - hang < MIN_TEXT_TWIPS:
            self.layout_warnings.append("line " + str(line) + ": --caption-hanging-indent leaves the caption of this picture"
                                        " less than an inch; the caption takes the width of the text")
            return 0, 0, False
        slack = self.text_width_twips - box
        left = slack // 2 if self.opts["center_images"] else 0
        return left, slack - left, True

    def blocks(self, blocks: list[dict], level: int = 0, quote: bool = False, body: bool = False, keep_next: bool = False) -> str:
        """`body` marks the document's own top level: only its paragraphs take the
        first-line indent — not headings, lists, quotes, tables, code or footnotes."""
        out = []
        first_line = half_up(self.opts["indent"] * 1440) if body else 0
        for b in blocks:
            t = b["t"]
            ind = '<w:ind w:left="' + str(720 * level) + '"/>' if level else ""
            if t == "heading":
                self.counts["headings"] += 1
                out.append(self.paragraph(b["inlines"], "Heading" + str(b["level"])))
            elif t == "paragraph":
                if image_only(b):
                    self.caption_pictures = sum(1 for n in b["inlines"] if n["t"] == "image")
                if self.opts["center_images"] and image_only(b) and body:
                    # at the top level only: a picture in a list or a quotation keeps its place there,
                    # as the warning that says the flag changed nothing reads it (B-05)
                    # a picture on a line of its own is centred, and takes no first-line indent:
                    # an indent would move it off the centre its caption is measured against
                    ppr = ("<w:keepNext/>" if keep_next else "") + '<w:jc w:val="center"/>'
                    out.append(self.paragraph(b["inlines"], None, ppr))
                    continue
                # a picture alone in its paragraph takes no first-line indent, and one that opens a
                # paragraph is drawn no wider than its first line: a picture as wide as the text
                # would otherwise run past the right margin by the indent
                alone = image_only(b)
                ppr = '<w:ind w:firstLine="' + str(first_line) + '"/>' if first_line and not alone else ind
                ppr = ("<w:keepNext/>" if keep_next else "") + ppr
                left = 720 * level if level else (720 if quote else 0)  # Quote's own left, unless a level replaces it
                opens = bool(b["inlines"]) and b["inlines"][0]["t"] == "image" and not alone
                self.indent_twips = left + (720 if quote else 0) + (first_line if opens else 0)
                out.append(self.paragraph(b["inlines"], "Quote" if quote else ("ListParagraph" if level else None), ppr))
                self.indent_twips = 0
            elif t == "code":
                self.counts["code_blocks"] += 1
                for line in b["lines"] or [""]:
                    out.append(self.paragraph([{"t": "text", "s": line, "no_proof": True}], "CodeBlock", ind))
            elif t == "quote":
                out.append(self.blocks(b["blocks"], level, quote=True))
            elif t == "break":
                self.counts["paragraphs"] += 1
                out.append('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="808080"/></w:pBdr></w:pPr></w:p>')
            elif t == "list":
                out.append(self.list(b, level, quote))
            elif t == "table":
                out.append(self.table(b))
        return "".join(out)

    def list(self, b: dict, level: int, quote: bool) -> str:
        """A bullet is drawn by the numbering part, which every application reads the same way.
        An ordered list's number is written as text instead (ADR 0036): its format is one a
        reader may not have — LibreOffice draws thaiNumbers as 1, 2, 3 — and the hanging indent
        and the tab after the marker put it where the numbering put it."""
        ordered, out = b["ordered"], []
        self.has_ordered_list = self.has_ordered_list or ordered
        written = self.numbers_are_text()
        if ordered and not written:
            num_id = len(self.nums) + 2
            self.nums.append((num_id, b["start"], level))
        indent = '<w:ind w:left="' + str(720 * (level + 1)) + '" w:hanging="360"/>'
        for n, item in enumerate(b["items"]):
            self.counts["list_items"] += 1
            if item and item[0]["t"] == "paragraph":
                first, rest = item[0]["inlines"], item[1:]
            else:
                first, rest = [], item  # the marker still shows on an item that opens with no paragraph
            if first and first[0]["t"] == "task":
                ppr, lead = '<w:ind w:left="' + str(720 * (level + 1)) + '"/>', ""
            elif ordered and not written:
                ppr, lead = '<w:numPr><w:ilvl w:val="' + str(min(level, 8)) + '"/><w:numId w:val="' + str(num_id) + '"/></w:numPr>', ""
            elif ordered:
                marker = number_text(b["start"] + n, "decimal", self.opts["thai_digits"]) + "."
                ppr = indent
                lead = (self.runs(marker)
                        + "<w:r>" + self.rpr(self.marker(False)) + "<w:tab/></w:r>")
            else:
                ppr, lead = '<w:numPr><w:ilvl w:val="' + str(min(level, 8)) + '"/><w:numId w:val="1"/></w:numPr>', ""
            out.append(self.paragraph(first, "ListParagraph", ppr, lead=lead))
            out.append(self.blocks(rest, level + 1, quote))
        return "".join(out)

    def column_widths(self, b: dict) -> list[int]:
        """Twips per column, filling the text width. `auto`: each column a quarter of an equal
        share, or the width of its longest word where that is more, and the rest shared by the
        longest line of text the column holds. A column narrower than its longest word is broken
        inside the word by every application (a user's 7-column table drew one letter a line), so
        `auto` asks for the word's width, and warns where the page has too little for all; `equal`,
        whose widths are the flag's promise, warns of a column narrower than its word. Both say
        "may": a width is measured by the class of a character, not drawn."""
        n, width = len(b["aligns"]), self.text_width_twips
        hp = half_up((self.opts["table_size"] if self.opts["table_size"] is not None else self.opts["size"]) * 2)
        need, hold, word = [1] * n, [0] * n, [""] * n
        for row in b["rows"]:
            for ci, cell in enumerate(row):
                text = md.inline_text(cell)
                for line in text.split("\n"):
                    need[ci] = max(need[ci], sum(1 for c in line if ord(c) not in THAI_MARKS))
                twips, token = widest_word(cell, hp)
                if twips + CELL_MARGIN_TWIPS > hold[ci]:
                    hold[ci], word[ci] = twips + CELL_MARGIN_TWIPS, token
        if self.opts["table_widths"] == "equal":
            share = width // n
            short = [ci for ci in range(n) if word[ci] and hold[ci] > share]
            if short:
                ci = max(short, key=lambda ci: hold[ci] - share)
                # how long the word is, never the word: it is the document's text (ADR 0040 §8)
                self.layout_warnings.append("line " + str(b["line"]) + ": column " + str(ci + 1) + " of the table may be narrower than its"
                                            " longest word, " + str(len(word[ci])) + " characters long, which an application then"
                                            " breaks inside the word; --table-widths auto shares the page by what each column needs;"
                                            " a smaller --table-size, --landscape or fewer columns help where that is not enough")
            return [share] * n
        floor = width // (4 * n)
        base = [max(floor, h) for h in hold]
        if sum(base) > width:
            # not every column can hold its longest word: what each asks above the floor is cut
            # in the same proportion, and the build says which column is shortest of it
            room, asked = width - floor * n, sum(base) - floor * n
            base = [floor + (h - floor) * room // asked for h in base]
            # a column with no word asks for its margins: `image` says what became of a picture in it
            worded = [ci for ci in range(n) if word[ci]]
            if worded:
                ci = max(worded, key=lambda ci: hold[ci] - base[ci])
                self.layout_warnings.append("line " + str(b["line"]) + ": the table's " + str(n) + " columns may not all hold their longest"
                                            " word at this width; column " + str(ci + 1) + ", whose longest word is " + str(len(word[ci]))
                                            + " characters long, falls shortest of it, and an application then breaks inside the word;"
                                            " a smaller --table-size, --landscape or fewer columns help")
        spare, total = width - sum(base), sum(need)
        widths = [base[ci] + spare * need[ci] // total for ci in range(n)]
        widths[-1] += width - sum(widths)
        return widths

    def table(self, b: dict) -> str:
        self.counts["tables"] += 1
        # the caption above it, as the table's own name, which a screen reader announces and
        # Word's accessibility check asks for (ECMA-376 §17.4.58; the review of 0.2.0, B-13)
        caption = '<w:tblCaption w:val=' + attr(self.table_caption) + "/>" if self.table_caption else ""
        self.table_caption = ""
        widths = self.column_widths(b)
        grid = "".join('<w:gridCol w:w="' + str(col) + '"/>' for col in widths)
        borders = "".join('<w:' + s + ' w:val="single" w:sz="4" w:space="0" w:color="808080"/>'
                          for s in ("top", "left", "bottom", "right", "insideH", "insideV"))
        rows = []
        for ri, row in enumerate(b["rows"]):
            self.counts["table_rows"] += 1
            cells = []
            for ci, cell in enumerate(row):
                jc = self.box_jc(b["aligns"][ci])
                # no space after: the body's 6 pt would leave every row taller than its text
                ppr = (('<w:pStyle w:val="TableText"/>' if self.opts["table_size"] is not None else "") + '<w:spacing w:after="0"/>'
                       + ('<w:jc w:val="' + jc + '"/>' if jc else ""))
                # a picture in a cell is drawn no wider than the cell, less its margins (B-06)
                self.indent_twips = self.text_width_twips - widths[ci] + 216
                cell_xml = self.paragraph(cell, None, ppr, ri == 0)
                self.indent_twips = 0
                cells.append('<w:tc><w:tcPr><w:tcW w:w="' + str(widths[ci]) + '" w:type="dxa"/></w:tcPr>' + cell_xml
                             + "</w:tc>")
            trpr = "<w:trPr><w:tblHeader/></w:trPr>" if ri == 0 and self.opts["repeat_table_header"] else ""
            rows.append("<w:tr>" + trpr + "".join(cells) + "</w:tr>")
        return (
            '<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>' + borders + "</w:tblBorders>"
            '<w:tblLayout w:type="autofit"/>' + CELL_MARGINS + caption + "</w:tblPr>"
            '<w:tblGrid>' + grid + "</w:tblGrid>" + "".join(rows) + "</w:tbl>"
            "<w:p><w:pPr/></w:p>"
        )

    # -- parts --

    def field(self, instr: str, ppr: str = "", entries: list[tuple[int, str]] | None = None) -> str:
        """A field paragraph, and — for a list of contents, tables or figures — the entries
        it already holds between `separate` and `end`, one paragraph each (ADR 0027).
        The field opens in the first entry and closes in the last, as Word writes it."""

        def char(kind: str) -> str:
            return "<w:r>" + self.rpr(self.marker(False)) + '<w:fldChar w:fldCharType="' + kind + '"/></w:r>'

        instruction = "<w:r>" + self.rpr(self.marker(False)) + '<w:instrText xml:space="preserve"> ' + esc(instr) + " </w:instrText></w:r>"
        if not entries:
            return "<w:p><w:pPr>" + ppr + "</w:pPr>" + char("begin") + instruction + char("separate") + char("end") + "</w:p>"
        self.counts["paragraphs"] += len(entries)
        out = []
        for i, (level, text) in enumerate(entries):
            opening = char("begin") + instruction + char("separate") if i == 0 else ""
            closing = char("end") if i == len(entries) - 1 else ""
            entry_ppr = '<w:pStyle w:val="TOC' + str(min(level, 3)) + '"/>'
            out.append(
                "<w:p><w:pPr>" + entry_ppr + self.latin_jc(entry_ppr, text) + "</w:pPr>" + opening
                + self.runs(text) + closing + "</w:p>"
            )
        return "".join(out)
