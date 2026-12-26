# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""repair reads a part as XML is written, and answers for the file it writes (ADR 0037, 0039).

repair edits bytes, not a tree, so that nothing it was not asked to change is changed. That is
only safe while every pattern reads a tag the way XML writes one: a `>` inside a quoted value, a
value in single quotes, an empty `<w:r/>`, a run holding a tab, a prefix other than `w`, a
comment or a CDATA section, a picture whose bytes happen to spell a tag. And a cut run must say
`xml:space="preserve"`, or the space at the cut is not text any more. Each case below broke one
implementation or both in the review of 0.2.0; each runs through both command lines.

Then the guards: text compared in every part a reader sees, not only the body; a fault the
checker finds in the output that the input did not have writes nothing, and is this version's
fault (exit 1); and a repair that would change one character writes nothing — shown on planted
repairs, since a correct repair never reaches them.
"""

from __future__ import annotations

import io
import re
import subprocess
import time
import zipfile
from xml.etree import ElementTree as ET

import pytest

from docx_fixture import REVISION, RUN_PROPS, good, pack, replaced, run
from test_what_a_command_takes import JS, PY, UNMEASURED, _node, both  # noqa: F401  the fixture runs here too
from thai_docx import repair as rp
from thai_docx.check import check

W_URI = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W = "{" + W_URI + "}"
BARE = '<w:r><w:t xml:space="preserve">ข้อความไทย</w:t></w:r>'  # finding 2: Thai without <w:cs/>


def body(tmp_path, runs: str, name: str = "in.docx", parts: dict | None = None):
    """A package whose first paragraph holds `runs`."""
    parts = parts or good()
    xml = parts["word/document.xml"]
    parts["word/document.xml"] = re.sub(r"<w:p>.*?</w:p>", lambda _m: "<w:p>" + runs + "</w:p>", xml, count=1, flags=re.S)
    (tmp_path / name).write_bytes(pack(parts))
    return tmp_path / name


def part(path, name: str) -> str:
    with zipfile.ZipFile(path) as z:
        return z.read(name).decode("utf-8")


def texts(path) -> list[str]:
    """Each w:t's text and each tab, paragraph by paragraph, across the body — read here, not by
    the code under test; a w:t without xml:space loses the space at its ends, as Word reads it."""
    root = ET.fromstring(part(path, "word/document.xml"))
    out = []
    for p in root.iter(W + "p"):
        pieces = []
        for el in p.iter():
            if el.tag == W + "t":
                keep = el.get("{http://www.w3.org/XML/1998/namespace}space") == "preserve"
                pieces.append((el.text or "") if keep else (el.text or "").strip(" \t\n\r"))
            elif el.tag == W + "tab":
                pieces.append("\t")
        out.append("".join(pieces))
    return out


# --- the text survives the cut -----------------------------------------------------------------


def test_a_cut_run_keeps_the_space_at_the_cut(tmp_path):
    """Word writes xml:space only where it needs it, so `ไทย English ไทย` comes without it. Cut
    at the script, `ไทย ` and `English ` end in a space that only xml:space keeps."""
    src = body(tmp_path, "<w:r><w:t>ไทย English ไทย</w:t></w:r>")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("split") == 1, result
    for tag, text in re.findall(r"(<w:t(?:\s[^>]*)?>)([^<]*)</w:t>", part(tmp_path / "out.docx", "word/document.xml")):
        if text != text.strip():
            assert 'xml:space="preserve"' in tag, (tag, text)
    assert texts(tmp_path / "out.docx") == texts(src)


def test_a_run_with_a_tab_is_marked_whole_not_cut_through_its_markup(tmp_path):
    src = body(tmp_path, "<w:r><w:t>ไทย</w:t><w:tab/><w:t>English</w:t></w:r>")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("2") == 1 and "split" not in result["repaired"], result
    assert texts(tmp_path / "out.docx") == texts(src) and "<w:tab/>" in part(tmp_path / "out.docx", "word/document.xml")


def test_an_invisible_character_inside_a_thai_word_is_not_a_place_to_cut(tmp_path):
    """The word stays one run: the character has no script of its own to be cut out for."""
    word = '<w:r><w:rPr><w:cs/></w:rPr><w:t xml:space="preserve">รายงาน\u200dการประชุม</w:t></w:r>'
    body(tmp_path, word)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert "split" not in result.get("repaired", {}), result
    assert word in part(tmp_path / "out.docx", "word/document.xml")
    assert [f["code"] for f in result["remaining"]] == ["invisible"]


# the spaces XML lets a file hold, and U+0085, a control character: what each stands between is one
# piece where both sides are Thai, and it goes with the letter before it where they are not
SPACES = [" ", "\t", "\n", "\r", "\u0085", "\u00a0", "\u1680", *map(chr, range(0x2000, 0x200B)), "\u2028", "\u2029", "\u202f", "\u205f",
          "\u3000"]


def test_a_space_goes_with_the_letter_before_it_and_both_name_the_same_spaces(tmp_path):
    """Which character is a space was `str.isspace()` to the Python and `\\s` to the JavaScript, and
    only the first takes U+0085 — what a `…` of old Thai text becomes when it is decoded from the
    wrong table. The JavaScript called it a Latin letter: a Thai word holding one was cut in three
    and the file written, where the Python said there was nothing to cut. One list is named in both
    now, and cuts where the Python cut (outside review, 2026-12-25)."""
    held = [before + space + after for space in SPACES for before, after in (("ภาษา", "ไทย"), ("Word", "ไทย"), ("ไทย", "Word"))]
    body(tmp_path, "</w:p><w:p>".join(run(text) for text in held))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"]["split"] == 2 * len(SPACES), result
    runs = re.findall(r'<w:r>(?:<w:rPr>(.*?)</w:rPr>)?<w:t xml:space="preserve">([^<]*)</w:t></w:r>',
                      part(tmp_path / "out.docx", "word/document.xml"))
    written = [(text, "<w:cs/>" in marks) for marks, text in runs][:5 * len(SPACES)]
    assert written == [piece for space in SPACES for piece in (
        ("ภาษา" + space + "ไทย", True), ("Word" + space, False), ("ไทย", True), ("ไทย" + space, True), ("Word", False))]


# --- a tag is read as XML writes it ------------------------------------------------------------


def test_a_greater_than_inside_an_attribute_is_not_the_end_of_the_tag(tmp_path):
    body(tmp_path, '<w:r w:rsidR="a>b"><w:t xml:space="preserve" w:x="c>d">ข้อความ</w:t></w:r>')
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("2") == 1, result
    assert check(str(tmp_path / "out.docx")).ok
    assert 'w:rsidR="a>b"' in part(tmp_path / "out.docx", "word/document.xml")


def test_an_empty_run_is_passed_over(tmp_path):
    body(tmp_path, "<w:r /><w:r/>" + BARE)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("2") == 1, result


@pytest.mark.parametrize("held", ["", " \t\r\n", "\u00a0", "\u3000", "\ufeff", "\u2003", "\u1680", "\u2028", "\u202f", "\u0085", "x"])
def test_an_element_is_empty_only_of_the_whitespace_xml_names(tmp_path, held):
    """`<w:noProof>` and the compatibility setting are read closed by `/>`, or by an end tag
    with nothing before it but whitespace. `\\s` in a JavaScript pattern is also the no-break
    space, U+3000, U+FEFF and every other Unicode space, which `\\s` in the Python's patterns,
    read on bytes, is not: JavaScript took out a `<w:noProof>` holding one and set a
    `<w:compatSetting>` holding one, and wrote the file, where Python left both and said the
    findings were still there. An element holding any character but XML's whitespace is not an
    empty one, in both (outside review, 2026-12-25)."""
    mode = '<w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="1'
    parts = replaced(good(), "word/document.xml", "<w:rPr>", "<w:rPr><w:noProof>" + held + "</w:noProof>")
    parts = replaced(parts, "word/settings.xml", mode + '5"/>', mode + '4">' + held + "</w:compatSetting>")
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    if held.strip(" \t\r\n"):
        assert code == 1 and result["repaired"] == {"unmarked": 1} and [f["code"] for f in result["remaining"]] == ["3", "1"], result
        assert "<w:noProof>" + held + "</w:noProof>" in part(tmp_path / "out.docx", "word/document.xml")
        assert 'w:val="14">' + held + "</w:compatSetting>" in part(tmp_path / "out.docx", "word/settings.xml")
    else:
        assert code == 0 and result["repaired"] == {"1": 1, "3": 1, "unmarked": 1} and result["remaining"] == [], result
        assert "noProof" not in part(tmp_path / "out.docx", "word/document.xml")
        assert 'w:val="15">' + held + "</w:compatSetting>" in part(tmp_path / "out.docx", "word/settings.xml")


def test_a_single_quoted_size_gets_its_twin_with_the_same_value(tmp_path):
    body(tmp_path, "<w:r><w:rPr><w:sz w:val='40'/><w:cs/></w:rPr><w:t xml:space=\"preserve\">ไทย</w:t></w:r>")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("5") == 1, result
    assert "<w:szCs w:val='40'/>" in part(tmp_path / "out.docx", "word/document.xml")


@pytest.mark.parametrize("name, declared", [
    ("word/document.xml", ('xmlns:w="' + W_URI + '"', "xmlns:x=\"" + W_URI + "\"")),                  # under x:
    ("word/styles.xml", ('xmlns:w="' + W_URI + '"', 'xmlns:x="' + W_URI + '" xmlns:w="urn:other"')),  # w: elsewhere
])
def test_a_part_under_another_prefix_is_refused_not_half_repaired(tmp_path, name, declared):
    parts = good()
    was, now = declared
    xml = parts[name].replace(was, now, 1)
    if "urn:other" not in now:
        xml = re.sub(r"<(/?)w:", r"<\1x:", xml).replace(" w:", " x:")
    parts[name] = xml
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 2 and "under a prefix other than w:" in result["error"], result
    assert not (tmp_path / "out.docx").exists()


def test_a_main_document_whose_w_is_not_wordprocessingml_is_refused_by_the_check(tmp_path):
    # its root is then no w:document at all: the checker refuses it before repair reads a prefix
    parts = replaced(good(), "word/document.xml", 'xmlns:w="' + W_URI + '"', 'xmlns:w="urn:other"')
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 2 and result["error"] == "in.docx: the main document is not a WordprocessingML document", result
    assert not (tmp_path / "out.docx").exists()


def test_a_part_holding_a_comment_or_cdata_is_left_as_it_came(tmp_path):
    """What reads like a tag and is not: the part is not edited around it, and says so."""
    parts = good()
    parts["word/header1.xml"] = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:hdr xmlns:w="' + W_URI + '">'
        "<w:p><w:r><w:rPr><w:noProof/><w:cs/></w:rPr><w:t><![CDATA[ก<ข ]]></w:t></w:r></w:p><!-- <w:r> --></w:hdr>")
    parts["word/document.xml"] = parts["word/document.xml"].replace("<w:rPr>", "<w:rPr><w:noProof/>", 1)
    (tmp_path / "in.docx").write_bytes(pack(parts))
    header = part(tmp_path / "in.docx", "word/header1.xml")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"], result
    assert part(tmp_path / "out.docx", "word/header1.xml") == header
    assert "<w:noProof/>" not in part(tmp_path / "out.docx", "word/document.xml")
    assert any(w["code"] == "left" and w["message"].startswith("word/header1.xml") for w in result["warnings"])
    assert [(f["code"], f["part"]) for f in result["remaining"]] == [("3", "word/header1.xml")]


LEFT = " holds a comment, a CDATA section or a processing instruction; it is left as it came, and its findings with it"
NOT_REPAIRED = "nothing here is a repair this version makes; the findings say what is wrong"


@pytest.mark.parametrize("runs", ["<!-- a tool wrote this -->" + BARE, "<?a-tool wrote this?>" + BARE,
                                  BARE.replace("ข้อความไทย", "<![CDATA[ข้อความไทย]]>")],
                         ids=["comment", "processing instruction", "CDATA"])
def test_a_part_left_as_it_came_is_named_when_nothing_is_repaired(tmp_path, runs):
    """A part left for what it holds is named by a `left` warning (references/repair.md) — unless
    nothing else in the file was repaired: that answer dropped the warning, and said "nothing here
    is a repair this version makes" of code 2, which it is. The answer is the same line from both."""
    sound = replaced(good(), "word/styles.xml", '<w:szCs w:val="32"/><w:cs/>', '<w:szCs w:val="32"/>')  # nothing else to repair
    body(tmp_path, runs, parts=sound)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 2 and result["repaired"] == {} and not (tmp_path / "out.docx").exists(), result
    assert [(f["code"], f["part"]) for f in result["remaining"]] == [("2", "word/document.xml")]
    assert result.get("warnings") == [{"code": "left", "message": "word/document.xml" + LEFT}], result
    assert result["error"] != NOT_REPAIRED and "the warnings name" in result["error"], result
    lines = [subprocess.run(cli + ["repair", "in.docx", "out.docx"], cwd=tmp_path, capture_output=True, timeout=30).stdout for cli in (PY, JS)]
    assert lines[0] == lines[1], lines
    # the same run in a part that holds nothing but markup is repaired: what stopped it is what is said
    body(tmp_path, BARE, parts=sound)
    assert both(["repair", "in.docx", "out.docx"], tmp_path)[1]["repaired"] == {"2": 1}


def test_only_a_part_with_findings_is_named_as_left(tmp_path):
    """The words change only where a part with findings was left. A comment in a part with none is
    not the reason nothing was repaired; and every part left is counted, past the twenty listed."""
    body(tmp_path, run("ราย") + run("การ"))
    split = both(["repair", "in.docx", "once.docx"], tmp_path)[1]
    assert [f["code"] for f in split["remaining"]] == ["4"], split
    header = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:hdr xmlns:w="' + W_URI + '"><w:p>%s</w:p>'
              "<!-- a tool wrote this --></w:hdr>")
    with zipfile.ZipFile(tmp_path / "once.docx") as z:
        parts = {name: z.read(name) for name in z.namelist()}
    for headers, inside in ((1, run("ก")), (21, run("ก", "<w:noProof/><w:cs/>"))):  # nothing wrong in it; a finding `3` in each
        held = {"word/header%d.xml" % n: header % inside for n in range(1, headers + 1)}
        (tmp_path / "in.docx").write_bytes(pack({**parts, **held}))
        code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
        assert code == 2 and result["repaired"] == {} and not (tmp_path / "out.docx").exists(), result
        if headers == 1:  # the split word is all there is, and it is never repaired
            assert result["error"] == NOT_REPAIRED and "warnings" not in result, result
            continue
        assert "the warnings name" in result["error"], result
        assert len(result["warnings"]) == 20 and result["warnings_omitted"] == [{"code": "left", "count": 1}], result
        assert {w["message"] for w in result["warnings"]} <= {name + LEFT for name in held}


def test_a_picture_is_left_byte_for_byte_whatever_its_bytes_spell(tmp_path):
    """Only XML parts are edited: a picture that happens to hold `<w:noProof/>` is not one."""
    parts = good()
    parts["word/document.xml"] = parts["word/document.xml"].replace("<w:rPr>", "<w:rPr><w:noProof/>", 1)
    picture = b"\x89PNG\r\n\x1a\n\xff\xfe<w:noProof/>\x00\x01"
    buf = io.BytesIO(pack(parts))
    with zipfile.ZipFile(buf, "a") as z:
        z.writestr("word/media/image1.png", picture)
    (tmp_path / "in.docx").write_bytes(buf.getvalue())
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("3") == 1, result
    with zipfile.ZipFile(tmp_path / "out.docx") as z:
        assert z.read("word/media/image1.png") == picture


def test_putting_properties_in_order_takes_time_in_proportion_to_the_part(tmp_path):
    """Once the whole part was copied at every element put right: twenty seconds for nine
    kilobytes, and far longer for a real document. Four times the runs takes about four times
    as long, measured as a ratio: a fixed 30 seconds for 20,000 runs failed on a slower machine
    at 31 (the reviews of 0.3.1), and a part copied at each element would take sixteen times."""
    took = {}
    for n in (2500, 10000):
        body(tmp_path, f'<w:r><w:rPr>{REVISION}<w:cs/></w:rPr><w:t xml:space="preserve">ไทย</w:t></w:r>' * n)
        (tmp_path / "out.docx").unlink(missing_ok=True)
        began = time.monotonic()
        code, result = both(["repair", "in.docx", "out.docx"], tmp_path, env=UNMEASURED)
        took[n] = time.monotonic() - began
        assert result["ok"] and result["repaired"].get("order") == n, result
    assert took[10000] / took[2500] < 8, took
    # the walk itself, where no start-up or check hides it: a copy of the part at every element
    # put right took this ratio from 3 to 15
    from thai_docx import ooxml
    walked = {}
    for n in (5000, 20000):
        xml = b"<w:body>" + f'<w:r><w:rPr>{REVISION}<w:cs/></w:rPr><w:t>x</w:t></w:r>'.encode() * n + b"</w:body>"
        began = time.perf_counter()
        assert rp.reorder(xml, b"w:rPr", ooxml.RPR_ORDER)[1] == n
        walked[n] = time.perf_counter() - began
    assert walked[20000] / walked[5000] < 8, walked


# --- the guards, shown on planted repairs --------------------------------------------------------


def test_a_repair_that_changes_a_character_writes_nothing(tmp_path, monkeypatch):
    """No correct repair reaches this guard, so a wrong one is planted: the split drops the last
    character of every piece it writes."""
    src = body(tmp_path, "<w:r><w:t>ไทย English ไทย</w:t></w:r>")
    real = rp._escape
    monkeypatch.setattr(rp, "_escape", lambda text: real(text.decode("utf-8")[:-1].encode("utf-8")))
    result = rp.repair(str(src), str(tmp_path / "out.docx"))
    assert result["error"] == "the repair would have changed the document's text; nothing was written"
    assert not (tmp_path / "out.docx").exists()


def test_the_text_of_a_header_is_compared_too(tmp_path, monkeypatch):
    parts = good()
    parts["word/header1.xml"] = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:hdr xmlns:w="' + W_URI
                                 + '"><w:p>' + BARE + "</w:p></w:hdr>")
    (tmp_path / "in.docx").write_bytes(pack(parts))
    real = rp.fix_text_part

    def dropping(xml, *args, **kwargs):
        out, counts = real(xml, *args, **kwargs)
        return (out.replace("ข้อความไทย".encode(), "ข้อความ".encode()) if b"<w:hdr" in xml else out), counts

    monkeypatch.setattr(rp, "fix_text_part", dropping)
    result = rp.repair(str(tmp_path / "in.docx"), str(tmp_path / "out.docx"))
    assert result["error"] == "the repair would have changed the document's text; nothing was written"


def test_a_repair_that_breaks_the_package_writes_nothing_and_is_this_versions_fault(tmp_path, monkeypatch, capsys):
    src = body(tmp_path, BARE)
    real = rp.fix_text_part
    monkeypatch.setattr(rp, "fix_text_part", lambda xml, *a, **k: (real(xml, *a, **k)[0] + b"<w:r>", {"2": 1}))
    assert rp.main([str(src), str(tmp_path / "out.docx")]) == 1
    assert capsys.readouterr().out.count(rp.MADE_WORSE) == 1 and not (tmp_path / "out.docx").exists()


def test_a_second_fault_of_a_code_a_part_already_had_is_one_the_repair_made(tmp_path):
    """D-01 (the review of 0.3.4): the guard compared the codes of a part as a set, so a part with
    one code 4 before and two after — a <w:noProof/> taken out made two runs alike — was written,
    exit 1, as if nothing were worse. It counts: one more of a code in a part writes nothing."""
    parts = replaced(good(), "word/document.xml", run("ข้อความทดสอบ "), run("ข้อความ") + run("ทดสอบ "))
    parts = replaced(parts, "word/document.xml", run("รายการ"), run("ราย", "<w:noProof/>" + RUN_PROPS) + run("การ"))
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, before = both(["check", "in.docx"], tmp_path)
    assert sorted(f["code"] for f in before["findings"]) == ["3", "4"], before
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 1 and result["error"] == (rp.MADE_WORSE + " (4 in word/document.xml); nothing was written"), result
    assert not (tmp_path / "out.docx").exists()


def no_complex_script_font() -> dict:
    """good(), with no complex-script font named anywhere, so the font a repair picks is the one
    the case under test puts there."""
    return {k: (re.sub(r' w:cs="[^"]*"', "", v) if isinstance(v, str) else v) for k, v in good().items()}


LATIN_ONLY = '<w:r><w:rPr><w:rFonts w:ascii="Arial"/><w:cs/></w:rPr><w:t xml:space="preserve">ไทย</w:t></w:r>'


@pytest.mark.parametrize("runs, chosen", [
    ("<w:r><w:rPr><w:rFonts w:ascii='Tahoma' w:cs='Tahoma'/><w:cs/></w:rPr><w:t xml:space=\"preserve\">ไทย</w:t></w:r>",
     "'Tahoma' — the complex-script font this document uses most"),
    ('<w:r><w:rPr><w:cs/></w:rPr><w:t xml:space="preserve">ตัวอย่าง &lt;w:rFonts w:cs="Tahoma"/&gt;</w:t></w:r>',
     "'TH Sarabun New' — this skill's default, as the document names none"),
    ('<w:r><w:rPr><w:lang w:cs="Tahoma"/><w:cs/></w:rPr><w:t xml:space="preserve">ไทย</w:t></w:r>',
     "'TH Sarabun New' — this skill's default, as the document names none"),
], ids=["single-quoted-font-counted", "font-typed-as-text-not-counted", "only-w-rFonts-names-a-font"])
def test_the_font_a_document_uses_most_is_read_from_its_tags(tmp_path, runs, chosen):
    """0.3.5 D-03: the count reads `w:cs` on `w:rFonts` start tags, whichever quote holds it, and
    not the same characters typed in the text."""
    body(tmp_path, runs + LATIN_ONLY, parts=no_complex_script_font())
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and [w["message"] for w in result["warnings"] if w["code"] == "font"] == [
        "complex-script font written where a run named none: " + chosen], result


def test_a_declaration_typed_as_text_is_text(tmp_path):
    """0.3.5 D-05: the prefix guard reads declarations in start tags, so a page about Word's XML
    is repaired, and a declaration in a tag under another prefix is still refused."""
    body(tmp_path, '<w:r><w:t xml:space="preserve">ตัวอย่าง xmlns:x="' + W_URI + '"</w:t></w:r>')
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and (tmp_path / "out.docx").exists(), result
    for tag in ("<w:p xmlns:x='" + W_URI + "'>", '<w:p xmlns:w="urn:other">'):
        (tmp_path / "out.docx").unlink(missing_ok=True)
        parts = good()
        parts["word/document.xml"] = parts["word/document.xml"].replace("<w:p>", tag, 1)
        (tmp_path / "in.docx").write_bytes(pack(parts))
        code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
        assert code == 2 and "under a prefix other than w:" in result["error"], (tag, result)
        assert not (tmp_path / "out.docx").exists()
