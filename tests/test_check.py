# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The checker, proved in both directions: a clean package passes, and each planted
violation is reported under its own code (ADR 0004, 0023, 0040; gate
`docx-checker-proven-two-way`).
"""

from __future__ import annotations

import io
import json
import pathlib
import re
import subprocess
import sys

import pytest

from docx_fixture import BOLD_PROPS, REVISION, RUN_PROPS, good, pack, replaced, run, text_box
from thai_docx import check as check_mod
from thai_docx.check import check

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "thai-docx" / "scripts" / "thai_docx"
FIXTURES = ROOT / "tests" / "fixtures"


def codes(report) -> set[str]:
    return {f["code"] for f in report.findings}


def written(tmp_path, parts) -> pathlib.Path:
    path = tmp_path / "doc.docx"
    path.write_bytes(pack(parts))
    return path


def test_clean_package_passes(tmp_path):
    report = check(written(tmp_path, good()))
    assert report.findings == []
    assert report.warnings == []
    assert report.counts == {"runs": 5, "paragraphs": 3, "tables": 0, "thai_language_runs": 5}


def test_cause_1_compat_mode_missing(tmp_path):
    parts = replaced(good(), "word/settings.xml", 'w:val="15"', 'w:val="14"')
    assert codes(check(written(tmp_path, parts))) == {"1"}


def test_cause_1_compat_mode_declared_twice(tmp_path):
    line = '<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>'
    parts = replaced(good(), "word/settings.xml", line, line.replace("15", "14") + line)
    assert codes(check(written(tmp_path, parts))) == {"1"}


def test_cause_1_no_settings_part(tmp_path):
    parts = good()
    del parts["word/settings.xml"]
    assert codes(check(written(tmp_path, parts))) == {"1"}


def test_cause_2_run_without_cs_element(tmp_path):
    parts = replaced(good(), "word/document.xml", "<w:cs/>", "")
    assert codes(check(written(tmp_path, parts))) == {"2"}


def test_a_language_that_is_not_thai_is_counted_not_a_finding(tmp_path):
    """ADR 0038: the complex-script *language* is `--thai-language`'s to write, so its absence is
    no longer a defect in a file. What the checker does is count the runs that carry it, which is
    what tells a reader whether this document proofs as Thai on a machine that is not set to it."""
    whole = check(written(tmp_path, good())).counts["thai_language_runs"]
    assert whole == 5, "the fixture's runs all carry it"
    for swap in (' w:bidi="ar-SA"', ""):
        parts = replaced(good(), "word/document.xml", ' w:bidi="th-TH"', swap, count=-1)
        report = check(written(tmp_path, parts))
        assert codes(report) == set(), swap
        assert report.counts.get("thai_language_runs", 0) == 0, swap


def test_cause_2_font_attribute_alone_is_not_enough(tmp_path):
    parts = replaced(
        good(), "word/document.xml", "<w:cs/>", '<w:rFonts w:cs="TH Sarabun New"/>'
    )
    report = check(written(tmp_path, parts))
    assert "2" in codes(report)


def test_cause_3_noproof_anywhere(tmp_path):
    parts = replaced(good(), "word/styles.xml", "<w:b/><w:bCs/>", "<w:b/><w:bCs/><w:noProof/>")
    assert codes(check(written(tmp_path, parts))) == {"3"}


def test_cause_4_adjacent_runs_with_same_formatting(tmp_path):
    parts = replaced(good(), "word/document.xml", run("รายการ"), run("ราย") + run("การ"))
    assert codes(check(written(tmp_path, parts))) == {"4"}


def test_cause_4_real_difference_is_not_a_split(tmp_path):
    a = run("ราย", '<w:rFonts w:cs="TH Sarabun New"/>' + RUN_PROPS)
    b = run("การ", RUN_PROPS)
    parts = replaced(good(), "word/document.xml", run("รายการ"), a + b)
    assert "4" not in codes(check(written(tmp_path, parts)))


def test_cause_4_rsid_attributes_do_not_hide_a_split(tmp_path):
    # Word stamps runs with revision ids; two runs that differ only there are
    # the same formatting, and a Thai word split between them is still cause 4.
    a = run("ราย", '<w:rFonts w:cs="TH Sarabun New" w:rsidRPr="00A1"/>' + RUN_PROPS)
    b = run("การ", '<w:rFonts w:cs="TH Sarabun New" w:rsidRPr="00B2"/>' + RUN_PROPS)
    parts = replaced(good(), "word/document.xml", run("รายการ"), a + b)
    assert codes(check(written(tmp_path, parts))) == {"4"}


def test_cause_4_runs_around_a_hyperlink_are_not_adjacent(tmp_path):
    link = '<w:hyperlink r:id="rId9">' + run("ลิงก์") + "</w:hyperlink>"
    parts = replaced(good(), "word/document.xml", run("รายการ"), run("ก่อน ") + link + run(" หลัง"))
    assert "4" not in codes(check(written(tmp_path, parts)))


def test_font_warning_only_where_a_run_holds_thai(tmp_path):
    symbol = '<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Arial"/>' + RUN_PROPS
    parts = replaced(good(), "word/document.xml", run("รายการ"), run("□ ", symbol) + run("รายการ"))
    assert check(written(tmp_path, parts)).warnings == []
    parts = replaced(good(), "word/document.xml", run("รายการ"), run("□ รายการ", symbol))
    assert [x["code"] for x in check(written(tmp_path, parts)).warnings] == ["font"]


def test_cause_5_latin_font_without_cs_font(tmp_path):
    parts = replaced(good(), "word/styles.xml", ' w:cs="TH Sarabun New"', "")
    assert codes(check(written(tmp_path, parts))) == {"5"}


@pytest.mark.parametrize("latin,twin", [("sz", "szCs"), ("b", "bCs"), ("i", "iCs")])
def test_cause_5_twin_missing(tmp_path, latin, twin):
    parts = good()
    if latin == "i":
        parts = replaced(parts, "word/document.xml", BOLD_PROPS, "<w:i/><w:iCs/>" + RUN_PROPS)
    part = "word/document.xml" if latin != "sz" else "word/styles.xml"
    parts = replaced(parts, part, f"<w:{twin}", "<w:vanish", count=1)
    report = check(written(tmp_path, parts))
    assert "5" in codes(report)
    assert any(twin in f["message"] for f in report.findings)


def test_cause_5_symbol_bullet(tmp_path):
    parts = replaced(
        good(), "word/numbering.xml",
        '<w:rFonts w:ascii="TH Sarabun New" w:hAnsi="TH Sarabun New" w:cs="TH Sarabun New"/>',
        '<w:rFonts w:ascii="Symbol" w:hAnsi="Symbol" w:cs="Symbol"/>',
    )
    assert codes(check(written(tmp_path, parts))) == {"5"}


def test_a_runs_properties_come_in_any_order(tmp_path):
    """ECMA-376 5th edition (2016) makes them a choice, and Word 365 for Windows uses every one
    in any order (0.3.2): only w:rPrChange has a place, after them."""
    parts = replaced(good(), "word/document.xml", "<w:b/><w:bCs/><w:cs/>", "<w:cs/><w:b/><w:bCs/>")
    assert codes(check(written(tmp_path, parts))) == set()


def test_order_in_run_properties(tmp_path):
    parts = replaced(good(), "word/document.xml", "<w:b/><w:bCs/><w:cs/>",
                     f"<w:b/>{REVISION}<w:bCs/><w:cs/>")
    assert codes(check(written(tmp_path, parts))) == {"order"}


def test_order_in_settings(tmp_path):
    parts = replaced(
        good(), "word/settings.xml", "</w:compat>", "</w:compat><w:hideSpellingErrors/>"
    )
    assert codes(check(written(tmp_path, parts))) == {"order"}


def test_order_in_paragraph_properties(tmp_path):
    parts = replaced(
        good(), "word/styles.xml", "<w:keepNext/><w:outlineLvl w:val=\"0\"/>",
        "<w:outlineLvl w:val=\"0\"/><w:keepNext/>",
    )
    assert codes(check(written(tmp_path, parts))) == {"order"}


@pytest.mark.parametrize("ch", ["​", "‌", "‍", "⁠", "﻿"])
def test_invisible_character_in_text(tmp_path, ch):
    parts = replaced(good(), "word/document.xml", "ข้อความทดสอบ", f"ข้อความ{ch}ทดสอบ")
    assert codes(check(written(tmp_path, parts))) == {"invisible"}


def test_unknown_thai_font_is_a_warning_not_a_finding(tmp_path):
    parts = replaced(good(), "word/styles.xml", 'w:cs="TH Sarabun New"', 'w:cs="Papyrus"')
    report = check(written(tmp_path, parts))
    assert report.ok
    assert [x["code"] for x in report.warnings] == ["font"]


def test_doctype_is_refused_before_parsing(tmp_path):
    parts = replaced(
        good(), "word/settings.xml", "<w:settings",
        '<!DOCTYPE x [<!ENTITY e "e">]><w:settings',
    )
    report = check(written(tmp_path, parts))
    assert codes(report) == {"doctype"}
    assert report.counts == {}, "nothing was parsed after the refusal"


def test_oversized_package_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(check_mod, "MAX_TOTAL", 100)
    assert codes(check(written(tmp_path, good()))) == {"size"}


def test_not_a_docx(tmp_path):
    parts = good()
    del parts["word/document.xml"]
    assert codes(check(written(tmp_path, parts))) == {"package"}
    plain = tmp_path / "x.docx"
    plain.write_bytes(b"not a zip")
    assert codes(check(plain)) == {"package"}


def test_a_path_that_cannot_be_read_is_not_a_damaged_document(tmp_path):
    """A name typed wrong and a Word file that will not open are different problems, and
    only one of them is about the document. `build` has always said which; `check` now does."""
    missing = check(tmp_path / "no-such.docx")
    assert missing.findings == [] and "No such file" in missing.error
    a_directory = check(tmp_path)
    assert a_directory.findings == [] and "Is a directory" in a_directory.error
    # a file that opens and is not a zip is still a finding about the document
    (tmp_path / "x.docx").write_bytes(b"not a zip")
    assert codes(check(tmp_path / "x.docx")) == {"package"}
    assert check(tmp_path / "x.docx").as_dict().get("error") is None


def test_a_comment_is_text_the_reader_sees(tmp_path):
    """Word draws a comment beside the page and its spelling checker reads it, so a Thai run
    in word/comments.xml needs the same marks as one in the body (ADR 0004)."""
    parts = good()
    parts["word/comments.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:comment w:id="1" w:author="a" w:date="2026-01-01T00:00:00Z" w:initials="a">'
        '<w:p><w:r><w:rPr/><w:t>ภาษาไทยในความเห็น</w:t></w:r></w:p></w:comment></w:comments>'
    )
    report = check(written(tmp_path, parts))
    assert codes(report) == {"2"}
    assert [f["part"] for f in report.findings] == ["word/comments.xml"]
    # a comment whose run carries the marks is clean, and its paragraph is counted
    parts["word/comments.xml"] = parts["word/comments.xml"].replace(
        "<w:rPr/>", "<w:rPr>" + RUN_PROPS + "</w:rPr>")
    clean = check(written(tmp_path, parts))
    assert not clean.findings and clean.counts["paragraphs"] == check(written(tmp_path, good())).counts["paragraphs"] + 1


def test_footnotes_are_checked_too(tmp_path):
    parts = good()
    parts["word/footnotes.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:id="1"><w:p><w:r><w:t>เชิงอรรถ</w:t></w:r></w:p></w:footnote></w:footnotes>'
    )
    report = check(written(tmp_path, parts))
    assert codes(report) == {"2"}
    assert report.counts["footnotes"] == 1


# --- which way the numbers are made (ADR 0037) ---

# every character check.WRITTEN_SPACE names; a carriage return reaches a part's text only as a reference
SPACES = [" ", "\t", "\n", "&#13;", "\u00a0", "\u1680", *map(chr, range(0x2000, 0x200B)), "\u2028", "\u2029", "\u202f", "\u205f", "\u3000"]


def numbering(tmp_path, heading: str = "หัวข้อทดสอบ", paragraph: str = "") -> dict:
    """What `check` reads of the fixture's numbers, under this heading and with this paragraph after it."""
    parts = replaced(good(), "word/document.xml", "หัวข้อทดสอบ", heading)
    parts = replaced(parts, "word/document.xml", "<w:sectPr>", "<w:p>" + paragraph + "</w:p><w:sectPr>")
    report = check(written(tmp_path, parts))
    assert report.error is None and "package" not in codes(report), report.findings
    return report.numbering


def test_a_written_number_is_parted_from_its_words_by_a_space_both_implementations_name(tmp_path):
    """`\\s` is each engine's own: Python's takes U+0085 and JavaScript's U+FEFF, so a heading
    `บทที่<U+0085>๑` was a written number to one implementation and none to the other, and
    `บทที่<U+FEFF>๑` the other way round. What parts a label from its number, and a number from
    its words, is one list both write out — XML's whitespace and the Unicode spaces and
    separators, the spaces the build writes and takes — and not a control character, nor a
    character no reader sees (outside review, 2026-12-25)."""
    assert len(SPACES) == 22 and numbering(tmp_path)["kind"] == "none"
    for space in SPACES:
        found = numbering(tmp_path, "บทที่" + space + "๑ บทนำ", run("รูปที่" + space + "๑ แผนผัง"))
        assert (found["kind"], found["written"]) == ("written", {"headings": 1, "captions": 1, "lists": 0}), repr(space)
        assert numbering(tmp_path, "๑.๒" + space + "ความเป็นมา")["written"]["headings"] == 1, repr(space)
    for other in ("\u0085", "\ufeff", "\u200b", "\u180e", "-"):
        assert numbering(tmp_path, "บทที่" + other + "๑ บทนำ", run("รูปที่" + other + "๑ แผนผัง"))["kind"] == "none", repr(other)
        assert numbering(tmp_path, "๑.๒" + other + "ความเป็นมา")["kind"] == "none", repr(other)


def test_seq_is_a_fields_name_unless_an_ascii_letter_a_digit_or_an_underscore_joins_it(tmp_path):
    """`\\b` is each engine's own too: Python's counts the letters and digits of every script as
    part of a word, so a caption whose field read `SEQ๑ Table` was counted by the application to
    JavaScript and written as text to Python. A field's name is ASCII: only an ASCII letter, a
    digit or `_` beside `SEQ` makes it another name (outside review, 2026-12-25)."""
    def counted(instr: str, simple: bool = True) -> int:
        field = ('<w:fldSimple w:instr="' + instr + '">' + run("1") + "</w:fldSimple>" if simple else
                 '<w:r><w:instrText xml:space="preserve">' + instr + "</w:instrText></w:r>" + run("1"))
        return numbering(tmp_path, paragraph=run("Table ") + field + run(" ผล"))["automatic"]["captions"]

    for instr in (" SEQ Table \\* ARABIC ", "SEQ", " SEQ๑ Table ", "ตารางSEQ Table", "ที่SEQ\u00a0Table", "&quot;SEQ&quot;", " seq SEQ"):
        assert counted(instr) == 1, instr
    assert counted(" SEQ ตารางที่ \\* ThaiArabic ", simple=False) == 1 and counted("ตารางที่SEQ๑", simple=False) == 1
    for instr in (" SEQUENCE Table ", " MYSEQ Table ", " SEQ_1 Table ", " _SEQ Table ", " SEQ1 Table ", " 1SEQ Table ", " seq Table ",
                  " STYLEREF 1 \\s "):
        assert counted(instr) == 0, instr
    assert counted(" SEQA Table ", simple=False) == 0


def test_a_number_in_a_text_box_is_counted_once_and_is_not_its_paragraphs_own(tmp_path):
    """Word keeps a text box inside the paragraph that draws it, and keeps it twice: a drawing and,
    for an application that does not know it, a VML one. Each paragraph was read with all that
    stood inside it, so one caption in a text box was counted three times, and a heading that drew
    a box before its number was read as the box's words and not counted (outside review,
    2026-12-25). A paragraph's text is its own, and one of the two copies is read."""
    def inside(paragraph: str, around: str = "") -> dict:
        return numbering(tmp_path, paragraph=text_box("<w:p>" + paragraph + "</w:p>") + around)

    counted = run("รูปที่ ") + '<w:fldSimple w:instr=" SEQ Figure \\* ARABIC ">' + run("1") + "</w:fldSimple>"
    item = '<w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="9"/></w:numPr></w:pPr>' + run("รายการ")
    for kind, what, paragraph in (("automatic", "captions", counted), ("written", "captions", run("รูปที่ 1 แผนผัง")),
                                  ("automatic", "lists", item), ("written", "lists", run("1. รายการ"))):
        for around in ("", run("ข้อความรอบกล่อง")):
            found = inside(paragraph, around)
            assert found["kind"] == kind and found[kind] == {"headings": 0, "captions": 0, "lists": 0, what: 1}, (what, around, found)
    # the paragraph that draws the box is read by its own words, whatever the box says before them
    note = "<w:p>" + run("หมายเหตุ") + "</w:p>"
    assert inside(run("หมายเหตุ"), run("ตารางที่ 1 ผล"))["written"] == {"headings": 0, "captions": 1, "lists": 0}
    parts = replaced(good(), "word/document.xml", run("หัวข้อทดสอบ"), text_box(note) + run("บทที่ 1 บทนำ"))
    assert check(written(tmp_path, parts)).numbering["written"] == {"headings": 1, "captions": 0, "lists": 0}


def test_a_text_is_asked_whole_what_each_of_its_characters_would_answer():
    """`check` asks a text at once whether it holds a complex script, Thai, or a character no reader
    sees, by classes made of the tables the character-by-character questions read. One answer: at
    both ends of every range and beside them, alone and between letters that a joiner joins."""
    import random

    from thai_docx import ooxml

    def named(text: str) -> str | None:  # the first of the five by name, then the first of any other
        seen = [ch for i, ch in enumerate(text) if not ooxml.joins(text, i) and ooxml.unseen(ch) is not None]
        return next((label for ch, label in ooxml.INVISIBLE.items() if ch in seen), ooxml.unseen(seen[0]) if seen else None)

    ranges = [*ooxml.COMPLEX_SCRIPT, *ooxml._DATA["format"], (0x0E00, 0x0E7F), (0xFDD0, 0xFDEF),
              *((plane << 16 | 0xFFFE, plane << 16 | 0xFFFF) for plane in range(17)), *((ord(ch), ord(ch)) for ch in ooxml.INVISIBLE)]
    points = {cp for ends in ranges for end in ends for cp in (end - 1, end, end + 1) if cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF}
    assert len(points) > 150
    for ch in map(chr, sorted(points)):
        assert bool(ooxml.HOLDS_COMPLEX.search("a" + ch)) == ooxml.is_complex(ch), hex(ord(ch))
        assert bool(ooxml.HOLDS_THAI.search("a" + ch)) == ooxml.is_thai(ch), hex(ord(ch))
        for text in (ch, "ก" + ch + "ข", "\u1780" + ch + "\u1781", ch + ch):
            assert ooxml.unseen_in(text) == named(text), ascii(text)
    rng = random.Random(0)
    for _ in range(4000):
        text = "".join(rng.choice("aก\u1780\u1781\u200c\u200d\u200b\u00ad\u202e\u2060\ufeff\ufffe\U0001fffe ") for _ in range(rng.randint(0, 9)))
        assert ooxml.unseen_in(text) == named(text), ascii(text)


# --- red evidence: what generators without this skill produce (ADR 0004, [S2]) ---


def test_legacy_python_docx_default_fails_on_causes_1_2_5():
    report = check(FIXTURES / "legacy-python-docx-default.docx")
    assert codes(report) == {"1", "2", "5"}


def test_legacy_helper_from_handoff_fails_on_1_5_and_order():
    report = check(FIXTURES / "legacy-helper-2026-09-14.docx")
    assert codes(report) == {"1", "5", "order"}
    assert any("declared as 14, 15;" in f["message"] for f in report.findings)


# --- the command as the agent runs it ---


def test_cli_exit_codes_and_json_line(tmp_path):
    path = written(tmp_path, good())
    done = subprocess.run([sys.executable, str(SCRIPT), "check", str(path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["ok"] is True and out["findings"] == []
    assert "ข้อความ" not in done.stdout, "the output never carries document text"

    bad = written(tmp_path, replaced(good(), "word/settings.xml", 'w:val="15"', 'w:val="14"'))
    done = subprocess.run([sys.executable, str(SCRIPT), "check", str(bad)], capture_output=True, text=True)
    assert done.returncode == 1
    assert json.loads(done.stdout)["findings"][0]["code"] == "1"

    done = subprocess.run([sys.executable, str(SCRIPT), "check"], capture_output=True, text=True)
    assert done.returncode == 2


@pytest.mark.parametrize("name,root,wrap", [
    ("word/endnotes.xml", "endnotes", '<w:endnote w:id="1">{}</w:endnote>'),
    ("word/header1.xml", "hdr", "{}"),
    ("word/footer1.xml", "ftr", "{}"),
    ("word/footer9.xml", "ftr", "{}"),
])
def test_every_part_the_gate_names_is_checked_in_both(tmp_path, name, root, wrap):
    """The gate says a planted violation is found in the body, comments, footnotes, endnotes,
    headers and footers; endnotes and footers had no test, and taking them from TEXT_PARTS left
    every test passing (the reviews of 0.3.1). A Thai run with no <w:cs/> is finding 2 there,
    in both implementations."""
    from test_what_a_command_takes import both
    parts = good()
    parts[name] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<w:{root} xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        + wrap.format('<w:p><w:r><w:t>ข้อความไทย</w:t></w:r></w:p>') + f"</w:{root}>"
    )
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["check", "in.docx"], tmp_path)
    assert [(f["code"], f["part"]) for f in result["findings"]] == [("2", name)], result


@pytest.mark.parametrize("old, new", [
    ("<w:body>", "<w:body><w:aก/>"),
    ("<w:body>", '<w:body><w:p w:aก="1"/>'),
    ("<w:document ", '<w:document xmlns:aก="urn:x" '),
    ("<w:body>", "<w:body><?aก x?>"),
], ids=["element", "attribute", "prefix", "instruction"])
def test_a_name_is_judged_by_the_table_whatever_expat_takes(monkeypatch, old, new):
    """expat went over to the names of XML 1.0's fifth edition in 2.11.0, so a part named with ฯ was
    read by a Python that carries it and refused by every other and by the JavaScript (ADR 0044). No
    test here can choose the expat it runs on: the table is narrowed instead, to take what this one
    takes and the table does not."""
    package = pack(replaced(good(), "word/document.xml", old, new))
    assert check(io.BytesIO(package)).findings == []
    monkeypatch.setattr(check_mod, "NAME", [re.compile("[a-z]+")])
    assert [f["message"] for f in check(io.BytesIO(package)).findings] == ["XML is not well-formed"]


def test_the_table_holds_the_names_xml_had_before_its_fifth_edition():
    taken = {name: check_mod._is_name(name) for name in ("aก", "ก่", "é", "aฯ", "ฯก", "a๏", "่ก", "a\U00020000", "a\u200d")}
    assert taken == {"aก": True, "ก่": True, "é": True, "aฯ": False, "ฯก": False, "a๏": False, "่ก": False, "a\U00020000": False, "a\u200d": False}


def test_a_declarations_version_is_one_and_a_number():
    """expat refuses any other since 2.8.5, and read it before (ADR 0044). The rule is asked by itself:
    where this expat refuses them, what `check` says of a package does not show who did."""
    refused = {v: check_mod.OTHER_VERSION.match(f'<?xml version="{v}" encoding="UTF-8"?><a/>') is not None
               for v in ("1.0", "1.1", "1.10", "2.0", "1", "1.", "", "1.0a", "1.๐")}
    assert refused == {"1.0": False, "1.1": False, "1.10": False, "2.0": True, "1": True, "1.": True, "": True, "1.0a": True, "1.๐": True}
    assert check_mod.OTHER_VERSION.match("\ufeff<?xml\n version = '2.0'?><a/>") and not check_mod.OTHER_VERSION.match("<a version='2.0'/>")


def test_an_expat_that_refuses_a_name_of_the_table_is_told():
    """The other way round no code could mend: such a name would part the Python from the JavaScript."""
    sys.path.insert(0, str(ROOT / "tools"))
    import measure_xml_names
    assert measure_xml_names.refused({"start": [[0x2D, 0x2D]], "char": [[0x2D, 0x2D], [0x20, 0x21]]}) == [
        "U+002D opening a name", "U+0021 in a name"]


FONTS_WITH_THAI = """
    angsana new, angsanaupc, anuphan, arial unicode ms, athiti, ayuthaya, bai jamjuree, browallia new, browalliaupc,
    chakra petch, charm, charmonman, chonburi, cordia new, cordiaupc, dilleniaupc, eucrosiaupc, fahkwang, freesiaupc,
    garuda, ibm plex sans thai, ibm plex sans thai looped, irisupc, itim, jasmineupc, k2d, kanit, kinnari, kodchasan,
    kodchiangupc, koho, krub, krungthep, laksaman, leelawadee, leelawadee ui, libre sarabun, lilyupc, loma, maitree, mali,
    microsoft sans serif, mitr, niramit, norasi, noto sans thai, noto sans thai looped, noto sans thai ui, noto serif thai,
    pattaya, pridi, prompt, purisa, sarabun, sathu, sawasdee, segoe ui, silom, sriracha, srisakdi, tahoma, taviraj,
    th baijam, th chakra petch, th charm of au, th charmonman, th fah kwang, th k2d july8, th kodchasal, th koho, th krub,
    th mali grade6, th niramit as, th sarabun new, th sarabun psk, th sarabunpsk, th srisakdi, thasadith, thonburi,
    tlwg typist, tlwg typo, tlwgmono, trirong, umpush, waree
"""


def test_the_fonts_known_to_carry_thai_are_these():
    """A name lost from the table warned of a font that carries Thai, `Kanit`, and no test saw it: the
    list is what the maintainer knows, so a change of it is made here as well."""
    from thai_docx import ooxml

    assert ooxml.THAI_FONTS == {name.strip() for name in FONTS_WITH_THAI.replace("\n", " ").split(",")}


@pytest.mark.parametrize("first,last,scripts", [
    (0x0590, 0x08FF, "Hebrew to Arabic Extended-A"), (0x0900, 0x0DFF, "Devanagari to Sinhala"), (0x0E00, 0x0FFF, "Thai, Lao, Tibetan"),
    (0x1000, 0x109F, "Myanmar"), (0x1780, 0x17FF, "Khmer"), (0x19E0, 0x19FF, "Khmer Symbols"), (0xA8E0, 0xA8FF, "Devanagari Extended"),
    (0xA9E0, 0xA9FF, "Myanmar Extended-B"), (0xAA60, 0xAA7F, "Myanmar Extended-A"),
    (0xFB1D, 0xFDFF, "Hebrew and Arabic Presentation Forms-A"), (0xFE70, 0xFEFF, "Arabic Presentation Forms-B")])
def test_each_complex_script_is_marked_from_its_first_character_to_its_last(first, last, scripts):
    """The ends come from Unicode's blocks and not from the table, which the other tests read to know
    what to ask: a range cut to its first character left the rest unmarked with every test green."""
    from thai_docx import ooxml

    assert (first, last) in ooxml.COMPLEX_SCRIPT, scripts
    assert all(ooxml.is_complex(chr(cp)) for cp in range(first, last + 1)), scripts


def test_no_script_is_marked_but_those():
    from thai_docx import ooxml

    assert len(ooxml.COMPLEX_SCRIPT) == 11
    assert not any(ooxml.is_complex(chr(cp)) for cp in (0x058F, 0x10A0, 0x177F, 0x1800, 0x19DF, 0x1A00, 0xA8DF, 0xA900, 0xA9DF, 0xAA00,
                                                        0xAA5F, 0xAA80, 0xFB1C, 0xFE00, 0xFE6F, 0xFF00))
