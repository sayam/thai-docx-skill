# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The Markdown dialect of ADR 0022, one construct at a time — and the line number
on everything outside it. Uses the parser directly; the build tests cover the XML.
"""

from __future__ import annotations

import time

import pytest

from thai_docx import markdown as md


def inl(text: str) -> list[tuple]:
    """(text, flags, link) triples of the first paragraph of `text`."""
    doc = md.parse(text)
    return [
        (n["s"], "".join(f for f in md.FLAGS if n.get(f)), n.get("link"))
        if n["t"] == "text" else (n["t"],)
        for n in doc.blocks[0]["inlines"]
    ]


def types(text: str) -> list[str]:
    return [b["t"] for b in md.parse(text).blocks]


# --- the soft-break rule (ADR 0023 transformation 1) ---


def test_soft_break_between_thai_characters_adds_nothing():
    assert inl("สวัสดี\nชาวโลก") == [("สวัสดีชาวโลก", "", None)]


@pytest.mark.parametrize("text,expected", [
    ("hello\nworld", "hello world"),
    ("สวัสดี\nworld", "สวัสดี world"),
    ("hello\nชาวโลก", "hello ชาวโลก"),
    ("สวัสดี,\nชาวโลก", "สวัสดี, ชาวโลก"),
])
def test_other_soft_breaks_are_one_space(text, expected):
    assert inl(text) == [(expected, "", None)]


# ADR 0043 amends transformation 1: a `.` closing a Thai character is Thai to the break after it
DOT_CASES = [
    ("พ.\nศ. 2569", "พ.ศ. 2569"),
    ("ปี พ.ศ.\n๒๕๖๙", "ปี พ.ศ.๒๕๖๙"),  # Thai digits are Thai characters
    ("**พ**.\nศ.", None),  # the dot and the letter before it are in different runs
    ("ครับ.\nต่อไป", "ครับ.ต่อไป"),
    ("พ.ศ.\n2569", "พ.ศ. 2569"),  # a Latin digit after it is not Thai
    ("Mr.\nสมชาย", "Mr. สมชาย"),  # nor a Latin letter before the dot
    ("สวัสดี,\nชาวโลก", "สวัสดี, ชาวโลก"),  # a comma keeps its space
    ("ก..\nข", "ก.. ข"),  # nor a dot before the dot
]


@pytest.mark.parametrize("text,expected", [c for c in DOT_CASES if c[1]])
def test_a_soft_break_after_a_dot_closing_thai_adds_nothing_before_thai(text, expected):
    assert inl(text) == [(expected, "", None)]


def test_a_dot_closing_thai_in_another_run_still_joins():
    assert "".join(n[0] for n in inl("**พ**.\nศ.") if len(n) == 3) == "พ.ศ."


@pytest.mark.parametrize("text", ["ก  \nข", "ก\\\nข", "ก<br>ข", "ก<br/>ข"])
def test_hard_breaks(text):
    assert inl(text) == [("ก", "", None), ("hardbreak",), ("ข", "", None)]


# --- inlines ---


def test_emphasis_and_strong():
    assert inl("a **b** *c* ***d*** _e_ __f__") == [
        ("a ", "", None), ("b", "b", None), (" ", "", None), ("c", "i", None), (" ", "", None),
        ("d", "bi", None), (" ", "", None), ("e", "i", None), (" ", "", None), ("f", "b", None),
    ]


def test_intraword_underscore_is_literal_but_star_is_not():
    assert inl("snake_case_name") == [("snake_case_name", "", None)]
    assert inl("foo_bar_ and _baz_") == [("foo_bar_ and ", "", None), ("baz", "i", None)]
    assert inl("a*b*c") == [("a", "", None), ("b", "i", None), ("c", "", None)]


def test_strikethrough_needs_matching_tilde_runs():
    assert inl("~~gone~~ ~keep~~") == [("gone", "strike", None), (" ~keep~~", "", None)]


def test_unmatched_delimiters_are_text():
    assert inl("2 * 3 * 4 and **open") == [("2 * 3 * 4 and **open", "", None)]


def test_code_span_keeps_markup_and_strips_one_padding_space():
    assert inl("x `` a ` b `` y ` **z** `") == [
        ("x ", "", None), ("a ` b", "code", None), (" y ", "", None), ("**z**", "code", None),
    ]


def test_escapes_and_entities():
    assert (inl(r"\*not\* &amp; &#169; &copy; &bogus; \\") == [(r"*not* & © © &bogus; \ ", "", None)][:1]
            or inl(r"\*not\* &amp; &#169; &copy; &bogus; \\")[0][0].startswith("*not* & © © &bogus;"))


def test_links_inline_reference_collapsed_shortcut():
    text = "[a](https://x.example/ \"t\") [b][ref] [ref][] [ref] [none]\n\n[ref]: https://r.example/"
    assert inl(text) == [
        ("a", "", "https://x.example/"), (" ", "", None), ("b", "", "https://r.example/"), (" ", "", None),
        ("ref", "", "https://r.example/"), (" ", "", None), ("ref", "", "https://r.example/"), (" [none]", "", None),
    ]


def test_link_text_keeps_its_own_formatting():
    assert inl("[**b** i](u)") == [("b", "b", "u"), (" i", "", "u")]


# links to one address in one paragraph, heading or cell, and the title each piece of text carries
LINKS_TO_ONE_ADDRESS = [
    ('[ก](/u "หนึ่ง") กับ [ข](/u "สอง") กับ [ค](/u)', [("ก", "หนึ่ง"), (" กับ ", None), ("ข", "สอง"), (" กับ ", None), ("ค", None)]),
    ('[ค](/u) กับ [ก](/u "หนึ่ง")', [("ค", None), (" กับ ", None), ("ก", "หนึ่ง")]),
    # with nothing between them: two links of one title are one text, any other two are two
    ('[ง](/u)[จ](/u "สาม")[ฉ](/u "สาม")[ช](/u)', [("ง", None), ("จฉ", "สาม"), ("ช", None)]),
    ('[**ก** ข\nค](/u "หนึ่ง") [ง](/u)', [("ก", "หนึ่ง"), (" ขค", "หนึ่ง"), (" ", None), ("ง", None)]),
    ('# [ก](/u "หนึ่ง") [ข](/u)', [("ก", "หนึ่ง"), (" ", None), ("ข", None)]),
    ('| [ก](/u "หนึ่ง") [ข](/u "สอง") |\n|---|', [("ก", "หนึ่ง"), (" ", None), ("ข", "สอง")]),
    ('[ก][a] [ข][b] [ค][c]\n\n[a]: /u "หนึ่ง"\n[b]: /u "สอง"\n[c]: /u', [("ก", "หนึ่ง"), (" ", None), ("ข", "สอง"), (" ", None), ("ค", None)]),
]


def titles_of(block: dict) -> list[tuple]:
    inlines = block["rows"][0][0] if block["t"] == "table" else block["inlines"]
    return [(n["s"], n.get("title")) for n in inlines]


def test_links_to_one_address_each_keep_their_own_title():
    """Titles were kept by address, one to a paragraph, and read back once it was all walked: of
    three links to one page the first two both took the second's title, the first's was in the
    document nowhere, and the third, which had none, took it too."""
    for text, expected in LINKS_TO_ONE_ADDRESS:
        assert titles_of(md.parse(text).blocks[0]) == expected, text


def test_autolinks_and_bare_urls():
    assert inl("<https://a.example/> <me@b.example> www.c.example/p, https://d.example/x.") == [
        ("https://a.example/", "", "https://a.example/"), (" ", "", None),
        ("me@b.example", "", "mailto:me@b.example"), (" ", "", None),
        ("www.c.example/p", "", "http://www.c.example/p"), (", ", "", None),
        ("https://d.example/x", "", "https://d.example/x"), (".", "", None),
    ]


def test_image_alt_is_plain_text():
    doc = md.parse("![a **b**](p.png)")
    assert doc.blocks[0]["inlines"] == [{"t": "image", "src": "p.png", "alt": "a b", "line": 1}]


NOT_WRITTEN = "line %d: the link on the image '%s' is not written, only the picture; it led to '%s'"
# a link wrapped round a picture, and what the build says of each: nothing where there is no
# picture inside the link, or no address to lose
LINKS_ON_PICTURES = [
    ("ก\n\n[![ป้าย](p.png)](https://e.x/pic) และ [คำ](https://e.x/words)", [NOT_WRITTEN % (3, "p.png", "https://e.x/pic")]),
    ("[![ก](p.png) คำ **![ข](q.png)**](https://e.x/two)",
     [NOT_WRITTEN % (1, "p.png", "https://e.x/two"), NOT_WRITTEN % (1, "q.png", "https://e.x/two")]),
    ("# [![ก](p.png)][r]\n\n[r]: https://e.x/r", [NOT_WRITTEN % (1, "p.png", "https://e.x/r")]),
    ("| ก |\n|---|\n| [![ก](p.png)](#top) |", [NOT_WRITTEN % (3, "p.png", "?top")]),
    ("![ก](p.png) [คำ](https://e.x/words) [![ข](q.png)]()", []),
    # both names as a message shows what a file wrote: the end of a long path, the start of a long address
    ("[![ก](<" + "ภาคผนวก/" * 9 + "ผัง ๒.png>)](https://e.x/" + "a" * 100 + ")",
     [NOT_WRITTEN % (1, "…" + ("ภาคผนวก/" * 9 + "ผัง ๒.png")[-63:], "https://e.x/" + "a" * 51 + "…")]),
    ("[![ก](<图 #1.png>)](<run `rm` | sh>) [![ข](q.png)](MAILTO:a@e.x)",
     [NOT_WRITTEN % (1, "? ?1.png", "run ?rm? ? sh"), NOT_WRITTEN % (1, "q.png", "MAILTO:a?e.x")]),
]


def test_a_link_wrapped_round_a_picture_is_named_where_it_is_not_written():
    """A picture is written with no link, so the address of `[![alt](p.png)](url)` — a badge, a
    picture to click — was in the document nowhere, and the build said nothing of it. It still
    writes the picture alone, and now says so, with the address."""
    for text, said in LINKS_ON_PICTURES:
        assert md.parse(text).warnings == said, text
    inlines = md.parse(LINKS_ON_PICTURES[1][0]).blocks[0]["inlines"]
    assert [(n["t"], n.get("src") or n["s"], n.get("link")) for n in inlines] == [
        ("image", "p.png", None), ("text", " คำ ", "https://e.x/two"), ("image", "q.png", None)]


def test_reference_style_image_is_an_image_not_a_bang_and_a_link():
    doc = md.parse("![alt][pic]\n\n[pic]: p.png")
    assert doc.blocks[0]["inlines"] == [{"t": "image", "src": "p.png", "alt": "alt", "line": 1}]


# where a picture may stand, and the line each one opens on
PICTURES_AT_THEIR_LINES = [
    ("ก\n\n![ก](p.png)", [3]),
    ("ก\n\nข\nค ![ก](p.png)\nง\n![ข](q.png) ![ค](p.png)", [4, 6, 6]),  # in a paragraph of several lines, its own
    ("ก\n\n![คำอธิบาย\nสองบรรทัด](p.png) ![ก\n![ใน](q.png)](p.png)", [3, 4]),
    ("![ก][r]\n![r]\n\n[r]: p.png", [1, 2]),  # where it stands, not where its address does
    ("# ![ก](p.png)\n\nข\n![ข](q.png)\n---", [1, 4]),
    ("| ก | ข |\n|---|---|\n| 1 | ![ก](p.png) |\n| ![ข](q.png) | 2 |", [3, 4]),
    ("- ก\n\n  ข\n  ![ก](p.png)\n\n> ก\n> **![ข](q.png)**\n\n- [ ] ![ค](p.png)", [4, 7, 9]),
    ("ก[^1]\n\n[^1]: ข\n    ![ก](p.png)", [4]),
    ("---\ntitle: ก\n---\n\n[![ก](p.png)](https://e.x/)", [5]),
]


def lines_of_pictures(read: dict) -> list[int | None]:
    """The line of every picture in a tree, as parity.py_ast gives it, footnotes last."""
    found: list[int | None] = []

    def walk(node) -> None:
        if isinstance(node, (list, tuple)):
            for one in node:
                walk(one)
        elif isinstance(node, dict):
            if node.get("t") == "image":
                found.append(node.get("line"))
            for value in node.values():
                walk(value)

    walk([read["blocks"], read["footnotes"]])
    return found


def test_a_picture_carries_the_line_it_opens_on():
    """What refuses a picture is the writer, which reads it from the disk and sees a tree, not the
    Markdown: the line it names is the one the parser left on the picture."""
    for text, lines in PICTURES_AT_THEIR_LINES:
        doc = md.parse(text)
        assert lines_of_pictures({"blocks": doc.blocks, "footnotes": list(doc.footnotes.items())}) == lines, text


def test_allowed_html_inline_tags():
    assert inl("H<sub>2</sub>O x<sup>2</sup> <u>u</u> <kbd>K</kbd>") == [
        ("H", "", None), ("2", "sub", None), ("O x", "", None), ("2", "sup", None), (" ", "", None),
        ("u", "u", None), (" ", "", None), ("K", "code", None),
    ]


def test_inline_comment_is_removed_and_merged():
    assert inl("ก<!-- x -->ข") == [("กข", "", None)]


# an HTML comment, processing instruction, declaration or CDATA section inside a paragraph, and
# what is read: text where nothing closes it, nothing where a comment is closed (None: refused)
HTML_OPENERS = [
    ("x <!-- y", ["x <!-- y"]), ("x <!-- y <!-- z", ["x <!-- y <!-- z"]), ("--> x <!-- y", ["--> x <!-- y"]),
    ("x <!--> y <!---> z <!-- w", ["x  y  z <!-- w"]), ("x <!-- a <!-- b --> c <!-- d", ["x  c <!-- d"]),
    ("x <!-- a\n\ny <!-- b --> c\n\n| <!-- d | <!-- e --> f |\n|---|---|", ["x <!-- a", "y  c", "<!-- d", " f"]),
    ("x <? y <? z", ["x <? y <? z"]), ("x <?> y", ["x <?> y"]), ("x <!a y <!B z", ["x <!a y <!B z"]), ("x <!1> y <!-z> w", ["x <!1> y <!-z> w"]),
    ("x <![CDATA[ y <![CDATA[ z ]] >", ["x <![CDATA[ y <![CDATA[ z ]] >"]),
    ("x <!-- a <? b <!c d <![CDATA[ e", ["x <!-- a <? b <!c d <![CDATA[ e"]),
    ("x <? y ?> z", None), ("x <??>", None), ("x <!a y> z", None), ("x <![CDATA[ y ]]> z", None),
    ("x <!-- a <? b <? c ?>", None), ("x <? a <!-- b <!c d>", None), ("x <!a <![CDATA[ b ]]>", None),
]


@pytest.mark.parametrize("text,read", HTML_OPENERS)
def test_an_html_opener_is_text_where_nothing_closes_it(text, read):
    """What closes an opener is sought once and the answer kept for the rest of its paragraph:
    the reading is the one the pattern alone gave — a comment closed by `-->` is removed, the
    other three closed are refused, and one that nothing closes is the text it is."""
    if read is None:
        with pytest.raises(md.Unsupported, match="HTML declarations, processing instructions and CDATA are not supported"):
            md.parse(text)
    else:
        assert md.plain_text(md.parse(text).blocks) == read


def test_html_openers_that_nothing_closes_are_read_in_a_moment():
    """`<!--`, `<?`, `<!DOCTYPE` or `<![CDATA[` with nothing after it to close it was read on to
    the end of the paragraph, and read on again from every one of them: 80 KB of `<!--` took 47 s
    to build. Held by how the time grows, not by a ceiling, and on the inline parser alone, where
    nothing else hides it: four times the input may take eight times as long, with a quarter
    of a second to spare; read on from every opener it takes sixteen. The time is the
    processor's, which other work on the machine does not make longer."""
    def read(opener: str, n: int) -> float:
        block = md.Node("paragraph", 1)
        block.string_content = "x " + opener * n
        began = time.process_time()
        md.InlineParser(md.BlockParser(), 1).parse(block)
        return time.process_time() - began
    for opener, n in (("<!--", 2500), ("<?", 4000), ("<!DOCTYPE html ", 4500), ("<![CDATA[", 2000)):
        # the smaller input three times, and its best time: one slow turn is not the reading
        small, large = min(read(opener, n) for _ in range(3)), read(opener, 4 * n)
        assert large < 8 * small + 0.25, (opener, n, small, large)


@pytest.mark.parametrize("text,line", [("a\n\nb <span>c</span>", 3), ("<div>\nx\n</div>", 1), ("<script>", 1)])
def test_other_html_stops_with_its_line(text, line):
    with pytest.raises(md.Unsupported) as e:
        md.parse(text)
    assert e.value.line == line and "not supported" in e.value.what


def test_math_is_literal_code_with_a_warning_and_currency_is_not():
    doc = md.parse("สูตร $E=mc^2$ ราคา 5 $ ต่อ 3 $ จบ\n\n$$\nx\n$$")
    assert [n.get("s") for n in doc.blocks[0]["inlines"]] == ["สูตร ", "E=mc^2", " ราคา 5 $ ต่อ 3 $ จบ"]
    assert doc.blocks[0]["inlines"][1]["code"]
    assert doc.blocks[1] == {"t": "code", "lines": ["x"], "info": "math", "math": True}
    assert [w.split(":")[0] for w in doc.warnings] == ["line 1", "line 3"]


def test_footnote_reference_and_definition():
    doc = md.parse("a[^n] b\n\n[^n]: note **x**\n    more\n")
    assert doc.blocks[0]["inlines"][1] == {"t": "footnote_ref", "label": "n", "id": 1}
    assert md.plain_text(doc.footnotes["n"]) == ["note x more"]


def test_undefined_footnote_is_text_and_duplicates_stop():
    # GitHub renders an undefined "[^x]" as the text it is; "[^_^]" is a smile, not an error
    assert inl("a[^x] [^_^]") == [("a[^x] [^_^]", "", None)]
    with pytest.raises(md.Unsupported, match="defined twice"):
        md.parse("a[^x]\n\n[^x]: 1\n\n[^x]: 2")
    with pytest.raises(md.Unsupported, match="never referenced") as e:
        md.parse("a\n\n[^x]: never used")
    assert e.value.line == 3


# --- decisions the reference implementations settled (ADR 0015) ---


def test_thai_digits_are_not_list_markers():
    # CommonMark list markers are ASCII digits; "๑." is text and must stay text
    assert md.plain_text(md.parse("๑. ข้อแรก").blocks) == ["๑. ข้อแรก"]
    assert md.parse("๑. ข้อแรก").blocks[0]["t"] == "paragraph"


# a numbered line under a line of text, and whether it opens a list there: only a list that
# starts at 1 may interrupt a paragraph, and 1 is a number, however many zeros are written before it
NUMBERED_UNDER_TEXT = [
    ("a\n1. b", True), ("a\n01. b", True), ("a\n001) b", True), ("a\n000000001. b", True),
    ("a\n2. b", False), ("a\n02. b", False), ("a\n10. b", False), ("a\n0. b", False), ("a\n00) b", False), ("a\n011. b", False),
]


@pytest.mark.parametrize("text,opens", NUMBERED_UNDER_TEXT)
def test_a_list_numbered_from_one_interrupts_a_paragraph_however_the_one_is_written(text, opens):
    """commonmark.js asks whether the number is 1 (`match[1] == 1`); the port asked whether it is
    written "1", so `01.` or `001)` under a line of text stayed in the paragraph."""
    doc = md.parse(text)
    if opens:
        assert [b["t"] for b in doc.blocks] == ["paragraph", "list"] and doc.blocks[1]["start"] == 1, doc.blocks
        assert md.plain_text(doc.blocks) == ["a", "b"]
    else:
        assert [b["t"] for b in doc.blocks] == ["paragraph"], doc.blocks


def test_non_breaking_space_at_paragraph_edges_is_kept():
    assert md.plain_text(md.parse("\u00a0ก\u00a0").blocks) == ["\u00a0ก\u00a0"]


def test_link_text_keeps_its_spaces():
    assert inl("[ab ](u)") == [("ab ", "", "u")]


@pytest.mark.parametrize("ref", ["&#1;", "&#x80;", "&#10;", "&#xFFFF;"])
def test_character_references_to_controls_stop(ref):
    with pytest.raises(md.Unsupported, match="character reference"):
        md.parse("a " + ref)


# every name in the table that stands for a character the build refuses, or for a line break
REFUSED_BY_NAME = sorted(name for name, value in md.ENTITIES.items()
                         if any(ch == "\n" or md.forbidden_char(ch) for ch in value))
# every place a reference is read, with the line the refusal names: the text, a link's title and
# where it leads, a picture's alternative text, title and file, a link definition's two, and the
# word after a code fence
WHERE_A_REFERENCE_IS_READ = [
    ("ก\n\nข {} ค", 3),
    ('ก\n\n[ข](http://e.x/ "ค {} ง")', 3),
    ("ก\n\n[ข](http://e.x/{})", 3),
    ("ก\n\n[ข](<http://e.x/{}>)", 3),
    ("ก\n\n![ข {} ค](p.png)", 3),
    ('ก\n\n![ข](p.png "ค {} ง")', 3),
    ("ก\n\n![ข](p{}.png)", 3),
    ("ก\n\n[ข][r]\n\n[r]: http://e.x/{}", 5),
    ('ก\n\n[ข][r]\n\n[r]: http://e.x/ "ค {} ง"', 5),
    ("ก\n\n```{}\nข\n```", 3),
]


def test_a_named_reference_to_a_refused_character_stops_as_its_number_does():
    """`&shy;`, `&zwj;`, `&ZeroWidthSpace;` and the rest were written into the document, and
    `&NewLine;` put a raw line feed in it, where `&#xAD;` and `&#10;` stopped the build: the
    refusal is of the character, whichever way the reference names it."""
    assert {"shy", "zwj", "zwnj", "lrm", "rlm", "ZeroWidthSpace", "NoBreak", "NewLine"} <= set(REFUSED_BY_NAME)
    for name in REFUSED_BY_NAME:
        named, numbered = "&" + name + ";", "&#x%X;" % ord(md.ENTITIES[name])
        for text, line in WHERE_A_REFERENCE_IS_READ:
            with pytest.raises(md.Unsupported) as by_number:
                md.parse(text.format(numbered))
            assert by_number.value.line == line and by_number.value.what.startswith("character reference " + numbered + " is "), text
            with pytest.raises(md.Unsupported) as by_name:
                md.parse(text.format(named))
            assert (by_name.value.line, by_name.value.what) == (line, by_number.value.what.replace(numbered, named)), (name, text)
    assert inl("a&Tab;b &nbsp; &bogus;") == [("a\tb \u00a0 &bogus;", "", None)]


def test_invalid_code_points_become_replacement_characters():
    assert inl("&#0; &#xD800; &#x110000;") == [("\ufffd \ufffd \ufffd", "", None)]


def test_tab_character_reference_is_a_tab():
    assert inl("a&#9;b") == [("a\tb", "", None)]


def test_front_matter_needs_key_value_lines_only():
    assert md.parse("---\ntitle: T\n---\nbody").front_matter == {"title": "T"}
    doc = md.parse("---\ntitle: T\nsome text\n---\nmore")
    assert doc.front_matter == {} and md.plain_text(doc.blocks)[:1] == ["title: T some text"]
    doc = md.parse("---\n\nsome text\n---\n\nmore")
    assert doc.front_matter == {}
    assert [b["t"] for b in doc.blocks] == ["break", "heading", "paragraph"]


# the lines a document's front matter opens and closes with, and whether they are its fences: a
# space or a tab at the end of one is seen by nobody; anything else there makes another line
FENCES = [
    ("--- ", "---", True), ("---\t", "---", True), ("---", "--- ", True), ("---", "---\t", True), ("---", "... ", True),
    (" ---", "---", False), ("----", "---", False), ("---\u00a0", "---", False), ("--- #", "---", False),
    ("---", "---\u00a0", False), ("---", "....", False),
]


def fenced(opens: str, closes: str) -> str:
    return opens + "\ntitle: ก\n" + closes + "\n\nข\n"


def test_a_space_or_a_tab_after_a_fence_of_the_front_matter_is_not_part_of_it():
    """A fence was read only with nothing after it, so `--- ` was a rule and the lines under it a
    heading on the first page — `title: …` — with no title in the properties and no warning."""
    for opens, closes, fences in FENCES:
        doc = md.parse(fenced(opens, closes))
        assert doc.front_matter == ({"title": "ก"} if fences else {}), (opens, closes)
        assert (md.plain_text(doc.blocks) == ["ข"]) is fences, (opens, closes)
    # what a fence with a space after it is not: the first of two rules with text between them
    assert types("--- \n\nsome text\n--- \n\nmore") == ["break", "heading", "paragraph"]
    # and the lines after the front matter keep their numbers
    with pytest.raises(md.Unsupported) as e:
        md.parse("--- \ntitle: ก\n---\t\n\nข <span>ค</span>\n")
    assert e.value.line == 5


@pytest.mark.parametrize("text,task", [
    ("- [ ] a", False), ("1) [x] a", True), ("-   [ ] a", False), ("-\t[x] a", True), ("- [ ]  ", False),
    ("> - [ ] a", None), ("- + [ ] a", None), ("-\n  [ ] a", None), ("- [ ]a", None), ("- [ ]", None),
    ("  - [ ] a", False), ("- a\n  - [ ] b", "nested"),
])
def test_task_marker_follows_github(text, task):
    doc = md.parse(text)

    def first_paragraph(blocks):
        for b in blocks:
            if b["t"] == "paragraph":
                return b
            for key in ("blocks",):
                if key in b:
                    found = first_paragraph(b[key])
                    if found:
                        return found
            for item in b.get("items", []):
                found = first_paragraph(item)
                if found:
                    return found
        return None

    if task == "nested":
        inner = doc.blocks[0]["items"][0][1]["items"][0][0]
        assert inner["inlines"][0] == {"t": "task", "checked": False}
        return
    head = first_paragraph(doc.blocks)["inlines"]
    if task is None:
        assert not head or head[0]["t"] != "task"
    else:
        assert head[0] == {"t": "task", "checked": task}


def test_task_marker_leaves_block_syntax_as_text_and_can_head_a_table():
    doc = md.parse("- [ ] > q")
    assert md.plain_text(doc.blocks) == ["□ > q"]
    doc = md.parse("- [x] | a | b |\n  |---|---|")
    item = doc.blocks[0]["items"][0]
    assert item[0]["inlines"] == [{"t": "task", "checked": True}] and item[1]["t"] == "table"


def test_table_start_yields_to_setext_and_lists():
    assert [b["t"] for b in md.parse("a|b\n---").blocks] == ["heading"]
    assert [b["t"] for b in md.parse("a\n-:").blocks] == ["table"]
    assert [b["t"] for b in md.parse("a\n|---|").blocks] == ["table"]


def test_a_row_of_pipes_ends_a_table():
    doc = md.parse("| a |\n|---|\n| b |\n|\nc")
    assert [b["t"] for b in doc.blocks] == ["table", "paragraph"]


def test_a_failed_delimiter_row_forbids_a_later_table():
    assert [b["t"] for b in md.parse("x|y\n|---|\n| :- |").blocks] == ["paragraph"]
    assert [b["t"] for b in md.parse("x|y\nw\n|---|").blocks] == ["paragraph", "table"]


def test_footnote_reference_is_tried_after_links():
    doc = md.parse("[^1][ref] ![^1](/u) ![^1]\n\n[ref]: /x\n\n[^1]: note")
    nodes = doc.blocks[0]["inlines"]
    assert [(n["t"], n.get("s"), n.get("link")) for n in nodes] == [
        ("text", "^1", "/x"), ("text", " !", None), ("text", "^1", "/u"), ("text", " !", None), ("footnote_ref", None, None)]


def test_soft_breaks_at_paragraph_edges_render_nothing():
    assert md.plain_text(md.parse("ก\n<u>").blocks) == ["ก"]
    assert md.plain_text(md.parse("ก \n</u>\n</u>ข").blocks) == ["ก  ข"], "two soft breaks are not between Thai characters"


def test_link_with_empty_destination_stays_a_link_in_the_tree():
    # the writer makes it plain text: a Word hyperlink needs a target
    assert inl("[a]()") == [("a", "", "")]


def test_extended_autolinks_www_http_and_email():
    assert inl("see www.x.example, <https://y.example> me@z.example.") == [
        ("see ", "", None), ("www.x.example", "", "http://www.x.example"), (", ", "", None),
        ("https://y.example", "", "https://y.example"), (" ", "", None),
        ("me@z.example", "", "mailto:me@z.example"), (".", "", None)]
    assert [n["autolink"] for n in md.parse("www.x.example <https://y.example>").blocks[0]["inlines"] if n["link"]] == [True, False]


def test_a_list_item_holding_only_a_comment_is_not_empty():
    doc = md.parse("3)  <!-- c -->\n\n    [r]\n\n[r]: /u")
    assert doc.blocks[0]["t"] == "list" and doc.blocks[0]["items"][0][0]["t"] == "paragraph"


def test_emoji_is_punctuation_for_emphasis():
    # CommonMark 0.31.2: Unicode punctuation is the P and S categories, by code
    # point — both reference implementations test half a surrogate pair instead
    assert inl("a*😀*b") == [("a*😀*b", "", None)]
    assert inl("😀*a*") == [("😀", "", None), ("a", "i", None)]


def test_indented_code_keeps_tabs_beyond_its_indent():
    assert md.parse("    a\tb").blocks[0]["lines"] == ["a\tb"]


def test_invisible_character_in_input_stops_with_its_line():
    with pytest.raises(md.Unsupported) as e:
        md.parse("ok\n\nก​ข")
    assert e.value.line == 3 and "U+200B" in e.value.what


# --- blocks ---


def test_headings_atx_closing_and_setext():
    doc = md.parse("# One #\n\nTwo\n===\n\nThree\n---\n\n###### Six\n\n####### not")
    assert [(b["level"], md.inline_text(b["inlines"])) for b in doc.blocks[:4]] == [(1, "One"), (1, "Two"), (2, "Three"), (6, "Six")]
    assert doc.blocks[4]["t"] == "paragraph"


def test_thematic_break_versus_setext():
    assert types("a\n---\n\n---\n\n* * *") == ["heading", "break", "break"]


def test_fenced_and_indented_code():
    doc = md.parse("```py x\n  keep\n```\n\n    tab\n    bed\n\n~~~\n```\n~~~")
    assert doc.blocks[0] == {"t": "code", "lines": ["  keep"], "info": "py x", "math": False}
    assert doc.blocks[1]["lines"] == ["tab", "bed"]
    assert doc.blocks[2]["lines"] == ["```"]


def test_unclosed_fence_runs_to_the_end_as_commonmark_says():
    doc = md.parse("x\n\n```\ncode\nmore")
    assert doc.blocks[1] == {"t": "code", "lines": ["code", "more"], "info": "", "math": False}


def test_nested_lists_ordered_start_and_lazy_lines():
    doc = md.parse("- a\n  continued\n- b\n  - c\n  - d\n\n3) x\n4) y\n   1. z")
    ul, ol = doc.blocks
    assert not ul["ordered"] and ol["ordered"] and ol["start"] == 3
    assert md.plain_text(ul["items"][0]) == ["a continued"]
    assert ul["items"][1][1]["t"] == "list" and md.plain_text(ul["items"][1][1]["items"][1]) == ["d"]
    assert ol["items"][1][1]["items"][0][0]["inlines"][0]["s"] == "z"


def test_task_items():
    doc = md.parse("- [ ] open\n- [x] done\n- [X] DONE\n- [y] not a task")
    first = [i[0]["inlines"][0] for i in doc.blocks[0]["items"]]
    assert first[:3] == [{"t": "task", "checked": False}, {"t": "task", "checked": True}, {"t": "task", "checked": True}]
    assert first[3]["s"] == "[y] not a task"
    assert md.plain_text(doc.blocks[0]["items"][0]) == ["□ open"]


def test_table_alignment_escaped_pipe_and_padding():
    doc = md.parse("| a | b | c |\n|:--|--:|:-:|\n| x \\| y | 1 |\n")
    t = doc.blocks[0]
    assert t["aligns"] == ["left", "right", "center"]
    assert [[md.inline_text(c) for c in r] for r in t["rows"]] == [["a", "b", "c"], ["x | y", "1", ""]]


def test_table_row_with_extra_cells_stops():
    with pytest.raises(md.Unsupported) as e:
        md.parse("| a |\n|---|\n| 1 | 2 |")
    assert e.value.line == 3 and "dropped" in e.value.what


def test_blockquote_with_lazy_continuation_and_nested_block():
    doc = md.parse("> ก\nข\n>\n> - item")
    q = doc.blocks[0]
    assert q["t"] == "quote" and md.plain_text(q["blocks"]) == ["กข", "item"]


def test_front_matter_and_bom():
    doc = md.parse("﻿---\ntitle: T\nauthor: \"A\"\n---\n\nbody")
    assert doc.front_matter == {"title": "T", "author": "A"}
    assert types("---\ntitle: T\n---\n\nbody") == ["paragraph"]


def test_html_comment_block_is_dropped():
    assert types("a\n\n<!-- one\ntwo -->\n\nb") == ["paragraph", "paragraph"]


def test_plain_text_orders_everything_the_docx_must_carry():
    doc = md.parse("# h\n\np  \nq\n\n- [x] t\n\n| a |\n|---|\n| b |\n\n> z\n\n```\nc\n```")
    assert md.plain_text(doc.blocks) == ["h", "p\nq", "■ t", "a", "b", "z", "c"]


def test_nesting_past_the_limit_stops_with_its_line():
    """Blocks, and inline formatting within a block, nested past MAX_DEPTH stop the build
    at the line where the limit is crossed, instead of overflowing the stack later."""
    ok = ">" * (md.MAX_DEPTH - 1) + " ก\n"
    assert md.parse(ok).blocks
    with pytest.raises(md.Unsupported, match="blocks nested more than") as e:
        md.parse("ก\n\n" + "".join("> " * i + "- ก\n" for i in range(md.MAX_DEPTH)))
    assert e.value.line > 2
    with pytest.raises(md.Unsupported, match="inline formatting nested more than") as e:
        md.parse("ก\n\nข\n\n" + "*ก " * md.MAX_DEPTH + "ข" + " ก*" * md.MAX_DEPTH + "\n")
    assert e.value.line == 5


def test_sara_am_written_the_long_way_is_named_and_left_alone():
    # ADR 0034: ํ+า looks exactly like ำ and no normalisation joins them — NFKC goes the
    # other way. The build says so and writes what the author typed, character for character.
    doc = md.parse("การทำงาน\n\nการทํางาน\n")
    assert [n["s"] for n in doc.blocks[0]["inlines"]] == ["การทำงาน"]
    assert [n["s"] for n in doc.blocks[1]["inlines"]] == ["การทํางาน"]
    assert doc.blocks[1]["inlines"][0]["s"] == "การทํางาน"
    assert len(doc.warnings) == 1
    assert doc.warnings[0].startswith("line 3: ํ followed by า")
    assert "ำ" in doc.warnings[0]
    assert md.parse("การทำงาน\n").warnings == []
