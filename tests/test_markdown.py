# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The Markdown dialect of ADR 0022, one construct at a time — and the line number
on everything outside it. Uses the parser directly; the build tests cover the XML.
"""

from __future__ import annotations

import pytest

from growth import in_proportion, python_in_proportion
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


# the Thai character must stand just before the dot in the text: nothing that is not text is looked past
DOT_APART_CASES = [
    ("ก![ข](p.png).\nค", [("ก", "", None), ("image",), (". ค", "", None)]),
    ("ก  \n.\nค", [("ก", "", None), ("hardbreak",), (". ค", "", None)]),
    ("ก[^1].\nค\n\n[^1]: ง", [("ก", "", None), ("footnote_ref",), (". ค", "", None)]),
    ("ก\n.\nค", [("ก . ค", "", None)]),
]


@pytest.mark.parametrize("text,expected", DOT_APART_CASES)
def test_a_dot_parted_from_thai_by_a_picture_or_a_break_keeps_its_space(text, expected):
    assert inl(text) == expected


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


def test_a_tilde_inside_a_struck_run_does_not_undo_it():
    """`~` is how a range is written, `10~20 บาท`, and one inside `~~…~~` left the whole run plain with
    its tildes showing. GitHub strikes it. A run closed by one of another length strikes nothing there,
    and nothing here."""
    assert inl("~~ราคา 10~20 บาท~~") == [("ราคา 10~20 บาท", "strike", None)]
    assert inl("~~x~y~~ ~1~~2~") == [("x~y", "strike", None), (" ", "", None), ("1~~2", "strike", None)]
    assert inl("~~10~20~~ ก ~~30~40~~") == [("10~20", "strike", None), (" ก ", "", None), ("30~40", "strike", None)]
    assert inl("a ~~one ~two~~ three~") == [("a ~~one ~two~~ three~", "", None)]
    assert inl("~~*ก*~~ *~ข~*") == [("ก", "istrike", None), (" ", "", None), ("ข", "istrike", None)]


def test_unmatched_delimiters_are_text():
    assert inl("2 * 3 * 4 and **open") == [("2 * 3 * 4 and **open", "", None)]


def test_code_span_keeps_markup_and_strips_one_padding_space():
    assert inl("x `` a ` b `` y ` **z** `") == [
        ("x ", "", None), ("a ` b", "code", None), (" y ", "", None), ("**z**", "code", None),
    ]


def test_escapes_and_entities():
    assert inl(r"\*not\* &amp; &#169; &copy; &bogus; \\") == [("*not* & © © &bogus; \\", "", None)]


def test_the_names_of_characters_are_those_of_html():
    """The table is HTML's own, and the tests that read it to know what to ask shrink with it: a name
    lost from it left `&Aogon;` standing in the text, with no warning and every test green."""
    from html.entities import html5

    assert md.ENTITIES == {name[:-1]: value for name, value in html5.items() if name.endswith(";")}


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


SHOWS_NO_LINK = "line %d: the link to '%s' has no text between the brackets of []; a reader is shown no link"
# a link with nothing between its brackets that a reader could point at, and what the build says
LINKS_WITH_NO_TEXT = [
    ('ก[](https://e.x/a "ที่มา")ข', [SHOWS_NO_LINK % (1, "https://e.x/a")]),
    ("ก\nข [](https://e.x/a)\nค [ ](https://e.x/b)", [SHOWS_NO_LINK % (2, "https://e.x/a"), SHOWS_NO_LINK % (3, "https://e.x/b")]),
    ("ก\n[\n](#top) ข", [SHOWS_NO_LINK % (2, "?top")]),
    ("# [&nbsp;][r]\n\n[r]: https://e.x/r", [SHOWS_NO_LINK % (1, "https://e.x/r")]),
    ("| ก |\n|---|\n| [<sup></sup>](https://e.x/a) |", [SHOWS_NO_LINK % (3, "https://e.x/a")]),
    ("ก[[^1]](https://e.x/a)\n\n[^1]: ข", [SHOWS_NO_LINK % (1, "https://e.x/a")]),
    ("[]() [**ก**](https://e.x/a) [`ข`](https://e.x/b) <https://e.x/c> https://e.x/d", []),
    ("[![ก](p.png)](https://e.x/a)", [NOT_WRITTEN % (1, "p.png", "https://e.x/a")]),
]


def test_a_link_with_no_text_is_named():
    """`[](url "title")` went from the document, address and title, with no word said, and
    references/markdown.md promises that nothing does (outside review of 0.3.6)."""
    for text, said in LINKS_WITH_NO_TEXT:
        assert md.parse(text).warnings == said, text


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
    to build. Asked of the inline parser alone, where nothing else hides it."""
    def paragraph(text: str) -> md.Node:
        block = md.Node("paragraph", 1)
        block.string_content = text
        return block
    for opener, n in (("<!--", 2500), ("<?", 4000), ("<!DOCTYPE html ", 4500), ("<![CDATA[", 2000)):
        python_in_proportion(lambda block: md.InlineParser(md.BlockParser(), 1).parse(block),
                             lambda n, opener=opener: paragraph("x " + opener * n), n, opener)


# a text with a bare address in it, and what is made a link, as cmark-gfm makes it
BARE_ADDRESSES = [
    ("_www.a_www.example", [("_www.a_", None), ("www.example", "http://www.example")]),  # refused, and one further on in it is not
    ("*www.a_www.b_www.c", [("*www.a_www.b_", None), ("www.c", "http://www.c")]),
    ("_www.a.b_c.d_www.e", [("_www.a.b_c.d_", None), ("www.e", "http://www.e")]),
    ("_www.a.b_c.d_www.e.f", [("_", None), ("www.a.b_c.d_www.e.f", "http://www.a.b_c.d_www.e.f")]),
    ("_www.a_www.b_c", [("_www.a_www.b_c", None)]),
    ("_www.a_b.c www.d.e", [("_www.a_b.c ", None), ("www.d.e", "http://www.d.e")]),
    ("http://a.b/(x)&rpar;", [("http://a.b/(x)", "http://a.b/(x)"), (")", None)]),  # the bracket left out is the reference's
    ("http://a.b/((x)&lpar;", [("http://a.b/((x)", "http://a.b/((x)"), ("(", None)]),
    ("http://a.b/(x).)).", [("http://a.b/(x)", "http://a.b/(x)"), (".)).", None)]),
    ("www.a.b/x)y)", [("www.a.b/x)y", "http://www.a.b/x)y"), (")", None)]),
]


@pytest.mark.parametrize("text,read", BARE_ADDRESSES)
def test_a_bare_address_is_the_one_github_makes(text, read):
    """Where a domain is refused the reading goes on inside it, and a bracket at the end of an address
    is weighed against the ones that open before it: neither is read again at every step any more, and
    what is made a link is what it was (outside review, 2026-12-25)."""
    assert [(n["s"], n["link"]) for n in md.parse(text + "\n").blocks[0]["inlines"]] == read


def test_bare_addresses_are_read_in_proportion_to_the_text():
    """`_www._www.…` was read to its end again from every `www.`, `)))…` after an address counted
    again at every `)`, and the character references of a paragraph searched from every `://`: 40 KB
    took a minute and more (outside review, 2026-12-25)."""
    in_proportion("parse", lambda n: "_www." * n + "\n", 500, "a domain refused", javascript=1500)
    in_proportion("parse", lambda n: "http://a.b/" + ")" * n + "\n", 12_000, "brackets after an address", javascript=4000)
    # `a&http://b ` as the parser leaves it: where each reference ends, to where it starts
    python_in_proportion(lambda given: md._split_urls(*given), lambda n: ("a&http://b " * n, {11 * i + 2: 11 * i + 1 for i in range(n)}),
                         2500, "references and addresses")


def test_runs_of_spaces_and_backticks_are_read_in_proportion_to_the_text():
    """Three patterns were tried again from every space, or with one backtick fewer each time: a
    heading whose text holds a run of spaces, a line that ends in some after one, and a line of
    backticks with another further on. 40 KB of any took half a minute (outside review, 2026-12-25)."""
    in_proportion("parse", lambda n: "# a" + " " * n + "b\n", 4000, "a heading", javascript=10_000)
    in_proportion("parse", lambda n: "a" + " " * n + "b \nc\n", 4000, "the end of a line", javascript=8000)
    in_proportion("parse", lambda n: "`" * n + " `\n", 4000, "backticks", javascript=16_000)


@pytest.mark.parametrize("text,read", [
    ("# a  ##\t# \t\n", "a  ##"), ("# a \t### \n", "a"), ("# a #b\n", "a #b"), ("# a# \n", "a#"), ("#  # \n", ""), ("# a  # #\n", "a  #"),
    ("# a \\#\n", "a #"), ("## \u00a0#\n", "\u00a0#"),
])
def test_the_hashes_that_close_a_heading_are_the_ones_after_a_space(text, read):
    assert md.plain_text(md.parse(text).blocks) == [read] and md.parse(text).blocks[0]["t"] == "heading"


def test_a_fence_is_all_its_backticks_with_none_after_them():
    for text, kind in (("```\nก\n```", "code"), ("```` ก\nข\n````", "code"), ("``` ก`\n", "paragraph"), ("````` `\n", "paragraph"),
                       ("~~~ `ก`\nข\n~~~", "code"), ("``\nก\n``", "paragraph")):
        assert md.parse(text).blocks[0]["t"] == kind, text


def test_text_beside_text_is_joined_once(monkeypatch):
    """What the parser leaves as text beside text — each `]` and `!` that means nothing is one — is
    joined before addresses are sought in it. Joined one by one, the whole was copied for each."""
    monkeypatch.setattr(md, "_split_autolinks", lambda s, entities: [(s, None)])

    def beside(n: int) -> md.Node:
        block = md.Node("paragraph", 1)
        for _ in range(n):
            block.append_child(md._text("ข้อความ" * 8))
        return block

    python_in_proportion(md._link_extended, beside, 4000, "text beside text")


def test_link_definitions_are_read_in_proportion_to_the_text():
    """Each definition a paragraph opens with was cut off what follows it, and the rest copied for
    each: half a megabyte of them, a long bibliography, took a minute in Python and ten seconds in
    JavaScript (outside review, 2026-12-25)."""
    def definitions(n: int) -> str:
        return "".join(f"[a{i}]: b\n" for i in range(n))

    for below, what in (("", "a paragraph"), ("\n===", "a heading")):
        python_in_proportion(lambda text: md.BlockParser().parse(text), lambda n, below=below: definitions(n) + "x" * 1000 * n + below + "\n",
                             1000, "definitions before " + what)
        in_proportion("parse", lambda n, below=below: definitions(n) + "x" + below + "\n", 300, "definitions before " + what, javascript=18_000)


def test_brackets_and_backticks_that_mean_nothing_are_read_in_proportion_to_the_text():
    """A `]` read all the text back to its bracket to ask whether it is a footnote's label, a link
    shut every bracket left open before it, again for each link, and a backtick read on to the end
    of the paragraph for one that closes it: 9 KB took six seconds (outside review, 2026-12-25)."""
    in_proportion("parse", lambda n: "[^" * n + "]" * n + "\n", 1250, "labels inside each other", javascript=6000)
    in_proportion("parse", lambda n: "[" * 8 * n + "[a](b)" * n + "\n", 700, "links after open brackets", javascript=2000)
    in_proportion("parse", lambda n: "x " + "\\``" * n + "\n", 500, "backticks that close nothing", javascript=1500)


def test_a_block_and_its_text_grow_by_what_is_added():
    """A block of code took the whole of itself again for each line, and a paragraph for each piece
    of text put beside the one before: Python copies a string it adds to, unless one name holds it."""
    python_in_proportion(lambda text: md.BlockParser().parse(text), lambda n: "```\n" + ("x" * 500 + "\n") * n + "```\n", 2000, "lines of code")
    text = {"t": "text", "s": "ข้อความ" * 8, "link": None, "autolink": False, **dict.fromkeys(md.FLAGS, False)}
    python_in_proportion(md._merge, lambda n: [dict(text) for _ in range(n)], 4000, "text formatted alike")


def test_a_link_reads_only_the_marks_inside_it():
    """Emphasis is closed inside a link as it is made, from the marks opened since its bracket. Where
    there were none, all the marks left open before it were read to find that out, for each link:
    60 KB of `*a ` and links took three seconds, and by the square."""
    def marks_open(n: int) -> tuple[md.InlineParser, int]:
        parser, block = md.InlineParser(md.BlockParser(), 1), md.Node("paragraph", 1)
        parser.subject = "*a " * n
        while parser.parse_inline(block):
            pass
        return parser, n

    python_in_proportion(lambda given: [given[0].process_emphasis(given[0].delimiters) for _ in range(given[1])], marks_open, 1500, "links")
    in_proportion("parse", lambda n: "*a " * 8 * n + "[a](b) " * n + "\n", 200, "links after marks left open", javascript=1400)


def test_a_footnote_is_numbered_by_looking_it_up():
    """Each reference searched the footnotes before it for its own number: 350 KB of them took four
    seconds to read in the JavaScript, and by the square."""
    def references(n: int) -> md.Node:
        block = md.Node("paragraph", 1)
        for i in range(n):
            node = md.Node("footnote_ref")
            node.label = f"a{i}"
            block.append_child(node)
        return block

    python_in_proportion(lambda block: md._inlines(md.BlockParser(), block, md.Document()), references, 3000, "references to footnotes")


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


# link definitions at the head of a paragraph or of an underlined heading, and the line `@` is on after them
AFTER_DEFINITIONS = [
    ("[a]: /1\nก [a] @", 2),
    ("[a]: /1\n[b]: /2 \"ข\"\n[c]:\n/3\nก\nข @ [a] [b] [c]", 6),
    ("[a]: /1\n[b]: /2\nก @ [a] [b]\n===", 3),
    ("ก\n\n[a]: /1\nข\n@ [a]\n---", 5),
    ("- ก\n\n  [a]: /1\n  ข @ [a]", 4),
    ("> [a]: /1\n> ก [a] @\n> ---", 2),
    ("ก[^1]\n\n[^1]: [a]: /1\n    ข @ [a]", 4),
]


@pytest.mark.parametrize("text,line", AFTER_DEFINITIONS)
def test_what_stands_after_link_definitions_is_named_by_its_own_line(text, line):
    with pytest.raises(md.Unsupported) as e:
        md.parse(text.replace("@", "<span>"))
    assert e.value.line == line
    assert [w.split(":")[0] for w in md.parse(text.replace("@", "$y$")).warnings] == [f"line {line}"]


# a character the build refuses, `@`, in the address or the title of a link, and the line it is on
REFERENCES_IN_A_LINK = [
    ('[x]:\n  /a\n  "ก @"\n\n[x]', 3),
    ('[x]:\n  /a@\n  "ก"\n\n[x]', 2),
    ('[x\ny]: /a@\n\n[x y]', 2),
    ('[a]: /1\n[x]: /a "ก\nข\nค @\nง"\n\n[x] [a]', 4),
    ('[a]: /1\n[x]:\n/a\n"@"\nก [x] [a]\n===', 4),
    ('[x](a "ก @\nข")', 1),
    ('ก\n[x](a "ข\nค @\nง")', 3),
    ('ก\n![x](a\n"@")', 3),
    ('ก\n[x](<a@> "ข\nค")', 2),
]


@pytest.mark.parametrize("text,line", REFERENCES_IN_A_LINK)
def test_a_reference_refused_in_a_link_is_named_by_its_own_line(text, line):
    """`&shy;` in a link's title was refused by the line the title ends on, and one in a definition by
    the line the definition begins on (outside review of 0.3.6)."""
    for ending in ("\n", "\r\n"):
        with pytest.raises(md.Unsupported) as e:
            md.parse(text.replace("@", "&shy;").replace("\n", ending))
        assert e.value.line == line and "&shy;" in e.value.what


def test_a_block_after_link_definitions_begins_where_its_text_does():
    doc = md.parse("[a]: /1\n[b]: /2\nก\n===\n\n[c]: /3\nข")
    assert [(b["t"], b["line"]) for b in doc.blocks] == [("heading", 3), ("paragraph", 7)]
    assert [w.split(" is never")[0] for w in doc.warnings] == [
        "line 1: the link definition [a]", "line 2: the link definition [b]", "line 6: the link definition [c]"]


# an equation on lines of its own, and the blocks it is read as: it ends at the first `$$` after the
# one that opened it, wherever that stands on its line, and words after it are text
EQUATIONS = [
    ("$$x^2$$", [("code", ["x^2"])]),
    ("$$\nx^2\n$$", [("code", ["x^2"])]),
    ("$$\\begin{aligned}\na &= b \\\\\n  c &= d\n\\end{aligned}$$", [("code", ["\\begin{aligned}", "a &= b \\\\", "  c &= d", "\\end{aligned}"])]),
    ("ดังนี้\n$$\n  x = 1 $$", [("paragraph", ["ดังนี้"]), ("code", ["  x = 1"])]),
    ("$$\nx = 1\n$$ (1)", [("code", ["x = 1"]), ("paragraph", ["(1)"])]),
    ("$$\nx\n    = 1$$, เมื่อ\nx เป็นจำนวนเต็ม", [("code", ["x", "    = 1"]), ("paragraph", [", เมื่อ x เป็นจำนวนเต็ม"])]),
    ("$$\nx = 1\n$$ - ข้อความ", [("code", ["x = 1"]), ("paragraph", ["- ข้อความ"])]),
    ("$$ $$", [("code", [""])]),
    ("พื้นที่คือ\n$$x^2$$ ตารางหน่วย", [("paragraph", ["พื้นที่คือ x^2 ตารางหน่วย"])]),
    ("$$a$$ และ $$b$$", [("paragraph", ["a และ b"])]),
    ("$$$ ราคาแพงมาก", [("paragraph", ["$$$ ราคาแพงมาก"])]),
    ("> $$\n> x$$ ต่อ", [("quote", ["x", "ต่อ"])]),
    ("- $$x$$ คือพื้นที่\n- $$\n  y$$\n- ข้อสาม", [("list", ["x คือพื้นที่", "", "y", "ข้อสาม"])]),
    ("| ก | ข |\n|---|---|\n$$x$$ | 1\n2 | 3", [("table", ["ก", "ข", "x", "1", "2", "3"])]),
]


@pytest.mark.parametrize("text,blocks", EQUATIONS)
def test_an_equation_ends_where_it_is_closed_and_the_document_goes_on(text, blocks):
    after = [("heading", ["หัวข้อถัดไป"]), ("paragraph", ["เนื้อหา"])]
    read = [(b["t"], md.plain_text([b])) for b in md.parse(text + "\n\n# หัวข้อถัดไป\n\nเนื้อหา").blocks]
    assert read == blocks + after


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


# a footnote's label is a name and not text: the marks in it open nothing and close nothing, wherever
# the reference stands, as cmark-gfm reads it (tests/test_oracle.py holds each pair to it)
MARKED_LABELS = ("*a*", "_a_", "**a**", "~~a~~", "__init__", "x*y*z", "*a", "a_b_c", "***ก***", "_a*b_c*", "a`b")
AROUND_A_REFERENCE = ("ก[^{}] ข", "**ก [^{}] ข** ค", "*ก [^{}] ข* ค*", "*[^{}] ก", "~~ก[^{}]~~ *ข*", "![^{}] ก", "[ก [^{}]](/u) _ข_")


@pytest.mark.parametrize("label", MARKED_LABELS)
def test_the_marks_in_a_footnotes_label_open_and_close_nothing(label):
    for around in AROUND_A_REFERENCE:
        text = around.format(label) + "\n\n[^" + label + "]: ง"
        assert inl(text) == inl(around.format("n") + "\n\n[^n]: ง"), text
        assert md.parse(text).footnote_order == [label], text


# a reference in the text of a footnote: its line, the footnote it stands in and the one it names
NOTES_IN_NOTES = [
    ("ก[^a]\n\n[^a]: ดู [^a]", 3, "a", "a"),
    ("ก[^a]\n\n[^a]: ดู [^b]\n\n[^b]: ข", 3, "a", "b"),
    ("ก[^1] ข[^2]\n\n[^1]: สมชาย ใจดี, 2560\n\n[^2]: ดูเชิงอรรถ\n[^1] ประกอบ", 6, "2", "1"),
    ("ก\n\n[^a]: ดู [^b]\n\n[^b]: ดู [^a]", 3, "a", "b"),
    ("ก[^a] ข[^b]\n\n[^a]: ค\n\n    - ง\n    - **ดู [^B]**\n\n[^b]: จ", 6, "a", "b"),
    ("ก[^a]\n\n[^a]: ค\n\n    | ง |\n    |---|\n    | ดู[^b] |\n\n[^b]: จ", 7, "a", "b"),
    ("ก[^a] ข[^b]\n\n[^a]: ค\n\n    > [^b]: ง\n\n    ดู ![^b]", 7, "a", "b"),
]


@pytest.mark.parametrize("text,line,note,named", NOTES_IN_NOTES)
def test_a_reference_in_the_text_of_a_footnote_stops_with_its_line(text, line, note, named):
    with pytest.raises(md.Unsupported) as e:
        md.parse(text)
    assert (e.value.line, e.value.what) == (line, f"footnote [^{note}] refers to footnote [^{named}] in its own text; a .docx cannot"
                                            " hold a footnote inside a footnote: say in words which note is meant")


def test_what_only_looks_like_a_reference_in_a_footnote_is_its_text():
    doc = md.parse("ก[^a] ข[^b]\n\n[^a]: `[^b]` \\[^b] [^c]\n\n    ค\n\n[^b]: ง")
    assert md.plain_text(doc.footnotes["a"]) == ["[^b] [^b] [^c]", "ค"] and doc.footnote_order == ["a", "b"]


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
