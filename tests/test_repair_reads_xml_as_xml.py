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
import pathlib
import re
import subprocess
import zipfile
from xml.etree import ElementTree as ET

import pytest

from docx_fixture import REVISION, RUN_PROPS, good, pack, replaced, run
from growth import in_proportion, python_in_proportion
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


@pytest.mark.parametrize("said", [' xml:space="default"', " xml:space='default' ", ' w:x="a" xml:space = "default"'])
def test_a_cut_run_that_says_default_says_preserve_once(tmp_path, said):
    """`xml:space="default"` is valid, and says what saying nothing says. A cut added `preserve` beside
    it, and an element with one attribute twice is no XML: the whole document was refused with exit
    1, a defect, for one run (outside review, 2026-12-25)."""
    src = body(tmp_path, "<w:r><w:t" + said + ">ไทย Word</w:t></w:r>")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"].get("split") == 1 and result["remaining"] == [], result
    tags = re.findall(r"<w:t(\s[^>]*)>(ไทย |Word)</w:t>", part(tmp_path / "out.docx", "word/document.xml"))
    assert [text for _said, text in tags] == ["ไทย ", "Word"]
    assert all(at.count("xml:space") == 1 and 'xml:space="preserve"' in at and ("w:x" in at) == ("w:x" in said) for at, _text in tags), tags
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


@pytest.mark.parametrize("before", [True, False], ids=["before it", "after it"])
def test_an_attribute_spelled_in_the_value_of_another_is_set_alike(tmp_path, before):
    """The mode and the language were set wherever a tag spells them in Python, and at the first such
    place alone in JavaScript: with `w:val="14"` in the value of another attribute, one repaired the
    file and the other refused it, or wrote other bytes (outside review, 2026-12-25)."""
    def beside(own: str, spelled: str) -> str:
        return "w:x='" + spelled + "' " + own if before else own + " w:x='" + spelled + "'"

    parts = replaced(good(), "word/settings.xml", 'w:val="15"', beside('w:val="14"', 'w:val="14"'))
    parts = replaced(parts, "word/document.xml", 'w:bidi="th-TH"', beside('w:bidi="ar-SA"', 'w:bidi="ar-SA"'))
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["repair", "in.docx", "out.docx", "--thai-language"], tmp_path)
    assert code == 0 and result["repaired"].get("1") == 1 and "thai-language" in [w["code"] for w in result["warnings"]], result
    for name, tag, set_to in (("word/settings.xml", "compatSetting", ("val", "15")), ("word/document.xml", "lang", ("bidi", "th-TH"))):
        assert ET.fromstring(part(tmp_path / "out.docx", name)).find(".//" + W + tag).get(W + set_to[0]) == set_to[1]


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


DECLARATION = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'


@pytest.mark.parametrize("declared", [DECLARATION, "<?xml version='1.0'?>", ""], ids=["as Word for the web writes it", "short", "no declaration"])
def test_a_part_that_begins_with_a_byte_order_mark_is_repaired(tmp_path, declared):
    """Word for the web writes a byte-order mark before every part it saves. The declaration was looked
    past by counting two places, bytes in Python and characters in JavaScript, and the mark is three
    bytes and one character: to Python every such part held a processing instruction, so a document
    once saved there was refused with nothing repaired, where the JavaScript repaired it (outside
    review, 2026-12-25)."""
    parts = replaced(good(), "word/styles.xml", '<w:szCs w:val="32"/><w:cs/>', '<w:szCs w:val="32"/>')
    body(tmp_path, BARE, parts={name: "\ufeff" + xml.replace(DECLARATION, declared) for name, xml in parts.items()})
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"] == {"2": 1} and result["warnings"] == [], result
    marked = BARE.replace("<w:r>", "<w:r><w:rPr><w:cs/></w:rPr>")
    assert part(tmp_path / "out.docx", "word/document.xml") == part(tmp_path / "in.docx", "word/document.xml").replace(BARE, marked)
    assert part(tmp_path / "out.docx", "word/document.xml").startswith("\ufeff" + declared + "<w:document ")


@pytest.mark.parametrize("opening", ["<?a-tool <w:r> ?>", " <?a-tool <w:r> ?>", "<?a-tool <w:r><w:t>ก</w:t></w:r> ?>", "\ufeff<?a-tool <w:r> ?>",
                                     "\ufeff" + DECLARATION + "<?a-tool <w:r> ?>", '<?xml-stylesheet href="a.xsl"?>'])
def test_a_processing_instruction_that_opens_a_part_is_one(tmp_path, opening):
    """In a part with no declaration one that opened the part was not seen, as it stands where the
    declaration would: a tag inside it was read as a tag, which ended the command in exit 1, a
    defect, and a run inside it was repaired. Such a part is left as it came, wherever the
    instruction stands (outside review, 2026-12-25)."""
    parts = replaced(good(), "word/styles.xml", '<w:szCs w:val="32"/><w:cs/>', '<w:szCs w:val="32"/>')
    parts["word/document.xml"] = parts["word/document.xml"].replace(DECLARATION, opening, 1)
    body(tmp_path, BARE, parts=parts)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 2 and result["repaired"] == {} and not (tmp_path / "out.docx").exists(), result
    assert result["warnings"] == [{"code": "left", "message": "word/document.xml" + LEFT}], result


def test_a_part_that_declares_utf8_is_read_as_utf_8(tmp_path):
    """`ElementTree.tostring(root, encoding="utf8")` declares the part `utf8`, which both take for UTF-8
    and Python's parser knows no encoding by: `check` said of any Thai part declared so that it was not
    well-formed, where the JavaScript read it and repaired it. Each place the Python reads a part
    reads it as UTF-8 — the part, the relationships that say which part it is, the text compared
    after a repair (outside review, 2026-12-25)."""
    parts = replaced(good(), "word/styles.xml", '<w:szCs w:val="32"/><w:cs/>', '<w:szCs w:val="32"/>')
    parts = replaced(parts, "word/_rels/document.xml.rels", "</Relationships>", '<Relationship Id="rId4" Type='
                     '"http://schemas.openxmlformats.org/officeDocument/2006/relationships/header" Target="หัวกระดาษ.xml"/></Relationships>')
    parts["word/หัวกระดาษ.xml"] = DECLARATION + '<w:hdr xmlns:w="' + W_URI + '"><w:p>' + BARE + "</w:p></w:hdr>"
    body(tmp_path, BARE, parts={name: xml.replace('encoding="UTF-8"', 'encoding="utf8"') for name, xml in parts.items()})
    code, before = both(["check", "in.docx"], tmp_path)
    assert code == 1 and [(f["code"], f["part"]) for f in before["findings"]] == [("2", "word/document.xml"), ("2", "word/หัวกระดาษ.xml")], before
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"] == {"2": 2} and result["remaining"] == [], result
    assert part(tmp_path / "out.docx", "word/หัวกระดาษ.xml").startswith(DECLARATION.replace("UTF-8", "utf8"))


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
    kilobytes, and far longer for a real document. A fixed 30 seconds for 20,000 runs failed on a
    slower machine at 31 (the reviews of 0.3.1), so it is held by how the time grows."""
    def unordered(n: int) -> bytes:
        return body(tmp_path, f'<w:r><w:rPr>{REVISION}<w:cs/></w:rPr><w:t xml:space="preserve">ไทย</w:t></w:r>' * n).read_bytes()
    unordered(1000)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert result["ok"] and result["repaired"].get("order") == 1000, result
    # the walk itself, where no check hides it, then all of a repair
    from thai_docx import ooxml
    part = f'<w:r><w:rPr>{REVISION}<w:cs/></w:rPr><w:t>x</w:t></w:r>'.encode()
    python_in_proportion(lambda xml: rp.reorder(xml, b"w:rPr", ooxml.RPR_ORDER), lambda n: b"<w:body>" + part * n + b"</w:body>",
                         5000, "the walk")
    in_proportion("repair", unordered, 500, "runs out of order", javascript=1000)


# --- what a list of properties holds, a repair writes back ----------------------------------------

EXTENSIONS = (' xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"'
              ' xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
              ' xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="w14 w15"')
LIGATURES = '<w14:ligatures w14:val="standardContextual"/>'
OUTLINE = '<w14:textOutline w14:w="9525"><w14:solidFill><w14:srgbClr w14:val="FF0000"/></w14:solidFill></w14:textOutline>'
ALTERNATE = ('<mc:AlternateContent><mc:Choice Requires="w14"><w:numFmt w:val="custom" w:format="001, 002, 003, ..."/></mc:Choice>'
             '<mc:Fallback><w:numFmt w:val="decimal"/></mc:Fallback></mc:AlternateContent>')
MATH = '<m:mathPr><m:mathFont m:val="Cambria Math"/><m:defJc m:val="centerGroup"/></m:mathPr>'
COMPAT = '<w:compat><w:compatSetting w:name="compatibilityMode" w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>'
DEFAULTS = '<w:szCs w:val="32"/><w:cs/><w:lang w:val="en-US" w:eastAsia="en-US" w:bidi="th-TH"/>'  # the end of good()'s
NO_MARK_IN_THE_DEFAULTS = ("word/styles.xml", DEFAULTS, DEFAULTS.replace("<w:cs/>", ""))


def _t(text: str) -> str:
    return '<w:t xml:space="preserve">' + text + "</w:t>"


# (what the case is, the part, what stands there, the XML as it came, the XML as it is written)
LISTS = [
    ("a run marked", "word/document.xml", None,
     "<w:r><w:rPr><w:b/><w:bCs/>" + LIGATURES + "</w:rPr>" + _t("ไทย") + "</w:r>",
     "<w:r><w:rPr><w:b/><w:bCs/><w:cs/>" + LIGATURES + "</w:rPr>" + _t("ไทย") + "</w:r>"),
    ("a run marked that has no property of w:", "word/document.xml", None,
     "<w:r><w:rPr>" + LIGATURES + "</w:rPr>" + _t("ไทย") + "</w:r>",
     "<w:r><w:rPr><w:cs/>" + LIGATURES + "</w:rPr>" + _t("ไทย") + "</w:r>"),
    ("a run whose mark is taken off", "word/document.xml", None,
     "<w:r><w:rPr><w:cs/>" + OUTLINE + "</w:rPr>" + _t("Word") + "</w:r>",
     "<w:r><w:rPr>" + OUTLINE + "</w:rPr>" + _t("Word") + "</w:r>"),
    ("a run cut in two", "word/document.xml", None,
     "<w:r><w:rPr><w:b/>" + OUTLINE + LIGATURES + "</w:rPr>" + _t("ไทย Word") + "</w:r>",
     "<w:r><w:rPr><w:b/><w:bCs/><w:cs/>" + OUTLINE + LIGATURES + "</w:rPr>" + _t("ไทย ") + "</w:r>"
     "<w:r><w:rPr><w:b/><w:bCs/>" + OUTLINE + LIGATURES + "</w:rPr>" + _t("Word") + "</w:r>"),
    ("a run with nothing to repair", "word/document.xml", None,
     '<w:r w:rsidR="00AB12CD"><w:rPr ><w:b />\n  <w:bCs></w:bCs>' + OUTLINE + "\n </w:rPr >" + _t("Word") + "</w:r>", None),
    ("a prefix the list itself declares", "word/document.xml", None,
     '<w:r><w:rPr xmlns:x="urn:x"><w:b/><x:own a=">"/></w:rPr>' + _t("ไทย") + "</w:r>",
     '<w:r><w:rPr xmlns:x="urn:x"><w:b/><w:bCs/><w:cs/><x:own a=">"/></w:rPr>' + _t("ไทย") + "</w:r>"),
    ("the same, in a run cut in two", "word/document.xml", None,
     '<w:r><w:rPr xmlns:x="urn:>"><w:cs/><x:own/></w:rPr>' + _t("ไทย Word") + "</w:r>",
     '<w:r><w:rPr xmlns:x="urn:>"><w:cs/><x:own/></w:rPr>' + _t("ไทย ") + "</w:r>"
     '<w:r><w:rPr xmlns:x="urn:>"><x:own/></w:rPr>' + _t("Word") + "</w:r>"),
    ("a paragraph mark given a twin", "word/document.xml", None,
     "<w:pPr><w:rPr><w:b/>" + LIGATURES + "</w:rPr></w:pPr>" + run("ไทย"),
     "<w:pPr><w:rPr><w:b/><w:bCs/>" + LIGATURES + "</w:rPr></w:pPr>" + run("ไทย")),
    ("a paragraph put in order, a heading Word 2013 collapsed", "word/document.xml", None,
     '<w:pPr><w:keepNext/><w15:collapsed/><w:pStyle w:val="Heading1"/></w:pPr>' + run("ไทย"),
     '<w:pPr><w:pStyle w:val="Heading1"/><w15:collapsed/><w:keepNext/></w:pPr>' + run("ไทย")),
    ("the defaults of Word 365", "word/styles.xml", DEFAULTS, DEFAULTS + LIGATURES, NO_MARK_IN_THE_DEFAULTS[2] + LIGATURES),
    ("a style given a twin", "word/styles.xml", '<w:b/><w:bCs/><w:sz w:val="40"/><w:szCs w:val="40"/>',
     '<w:b/><w:sz w:val="40"/><w:szCs w:val="40"/>' + OUTLINE, '<w:b/><w:bCs/><w:sz w:val="40"/><w:szCs w:val="40"/>' + OUTLINE),
    ("settings put in order, m:mathPr with a place among them", "word/settings.xml", COMPAT,
     MATH + COMPAT + '<w14:docId w14:val="1A2B3C4D"/><w15:chartTrackingRefBased/><w:updateFields w:val="true"/>',
     '<w:updateFields w:val="true"/>' + COMPAT + '<w14:docId w14:val="1A2B3C4D"/><w15:chartTrackingRefBased/>' + MATH),
    ("a level put in order, its format written twice", "word/numbering.xml",
     '<w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>',
     ALTERNATE + '<w:lvlJc w:val="left"/><w:lvlText w:val="%1."/>', ALTERNATE + '<w:lvlText w:val="%1."/><w:lvlJc w:val="left"/>'),
]


@pytest.mark.parametrize("name, there, came, written", [case[1:] for case in LISTS], ids=[case[0] for case in LISTS])
def test_a_list_of_properties_keeps_what_it_holds_of_another_namespace(tmp_path, name, there, came, written):
    """A list written back was put together from its `w:` elements alone, so the ligatures, the outline
    and the equation settings of a document of Word's own were gone after a repair that said ok, and an
    `mc:AlternateContent` was replaced by the elements inside it. What a list holds comes back whole, in
    its place, under the start tag it had; what the repair adds stands before an extension's elements,
    where Word writes it (outside review, 2026-12-25)."""
    parts = {n: x.replace('xmlns:w="' + W_URI + '"', 'xmlns:w="' + W_URI + '"' + EXTENSIONS, 1) for n, x in good().items()}
    if there != DEFAULTS:  # the one case that takes the mark out of the defaults
        parts = replaced(parts, *NO_MARK_IN_THE_DEFAULTS)
    if there is None:  # a paragraph of its own
        there = "<w:p>" + run("ข้อความทดสอบ ") + run("ตัวหนา", "<w:b/><w:bCs/>" + RUN_PROPS) + run(" ท้ายประโยค") + "</w:p>"
        came, written = "<w:p>" + came + "</w:p>", written and "<w:p>" + written + "</w:p>"
    if written is None:  # written back as it came, beside a run that is repaired
        written = came
        parts = replaced(parts, "word/document.xml", run("รายการ"), BARE)
    (tmp_path / "in.docx").write_bytes(pack(replaced(parts, name, there, came)))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["remaining"] == [], result
    after = replaced(parts, name, there, written)
    after["word/document.xml"] = after["word/document.xml"].replace(BARE, BARE.replace("<w:r>", "<w:r><w:rPr><w:cs/></w:rPr>"))
    for each in good():
        assert part(tmp_path / "out.docx", each) == after[each], each
    assert both(["repair", "out.docx", "again.docx"], tmp_path)[1]["warnings"][0]["code"] == "clean"


@pytest.mark.parametrize("mark", ["<w:cs/>", '<w:cs w:val="true"/>', "<w:cs></w:cs>"])
def test_a_mark_that_is_a_runs_only_property_is_taken_off(tmp_path, mark):
    """`unmarked` counted it, and the run was written as it came: a list left with nothing in it was read
    as a list with nothing to change, so the English of a file built with `--force-cs-whole-doc` was still
    underlined after a repair that said it had taken 1 mark off (outside review, 2026-12-25)."""
    parts = replaced(good(), *NO_MARK_IN_THE_DEFAULTS)
    body(tmp_path, run("Markdown", mark), parts=parts)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"] == {"unmarked": 1}, result
    assert "<w:p><w:r>" + _t("Markdown") + "</w:r></w:p>" in part(tmp_path / "out.docx", "word/document.xml")
    assert both(["repair", "out.docx", "again.docx"], tmp_path)[1]["warnings"][0]["code"] == "clean"


NOTED = ' xmlns:e="urn:example" e:note="draft > 1, w:val=\'1\'"'  # what another program keeps on a tag


@pytest.mark.parametrize("came, repaired, written", [
    ("<w:r><w:rPr" + NOTED + "><w:cs/></w:rPr>" + _t("Work") + "</w:r>", {"unmarked": 1},
     "<w:r><w:rPr" + NOTED + "></w:rPr>" + _t("Work") + "</w:r>"),
    ("<w:r><w:rPr><w:cs" + NOTED + "/></w:rPr>" + _t("Work") + "</w:r>", {"unmarked": 1},
     "<w:r><w:rPr><w:cs" + NOTED + ' w:val="0"/></w:rPr>' + _t("Work") + "</w:r>"),
    ("<w:r><w:rPr><w:cs" + NOTED + ' w:val="true"></w:cs></w:rPr>' + _t("Work") + "</w:r>", {"unmarked": 1},
     "<w:r><w:rPr><w:cs" + NOTED + ' w:val="0"></w:cs></w:rPr>' + _t("Work") + "</w:r>"),
    ("<w:r><w:rPr><w:cs" + NOTED + ' w:val="0"/></w:rPr>' + _t("ไทย") + "</w:r>", {"2": 1},
     "<w:r><w:rPr><w:cs" + NOTED + "/></w:rPr>" + _t("ไทย") + "</w:r>"),
    ('<w:r><w:rPr><w:cs w:val="0"' + NOTED + "/></w:rPr>" + _t("ไทย") + "</w:r>", {"2": 1},
     "<w:r><w:rPr><w:cs" + NOTED + "/></w:rPr>" + _t("ไทย") + "</w:r>"),
    ("<w:r><w:rPr" + NOTED + "/>" + _t("ไทย Word") + "</w:r>", {"2": 1, "split": 1},
     "<w:r><w:rPr" + NOTED + "><w:cs/></w:rPr>" + _t("ไทย ") + "</w:r><w:r><w:rPr" + NOTED + "/>" + _t("Word") + "</w:r>"),
    ("<w:r><w:rPr" + NOTED + "><w:cs/></w:rPr>" + _t("ไทย Word") + "</w:r>", {"split": 1, "unmarked": 1},
     "<w:r><w:rPr" + NOTED + "><w:cs/></w:rPr>" + _t("ไทย ") + "</w:r><w:r><w:rPr" + NOTED + "></w:rPr>" + _t("Word") + "</w:r>"),
    ('<w:r><w:rPr xmlns:e="urn:example"><w:cs xmlns:e="urn:example"/></w:rPr>' + _t("Work") + "</w:r>", {"unmarked": 1},
     "<w:r>" + _t("Work") + "</w:r>"),
], ids=["a list left empty", "a mark taken off", "a mark that says true", "a mark that says 0", "the same, the switch first",
        "an empty list, cut in two", "a list left empty in half a cut", "a prefix declared and no more"])
def test_what_another_program_keeps_on_a_tag_is_kept(tmp_path, came, repaired, written):
    """`repair` took a mark off, or turned one on, by its whole tag, and took the list with it where it
    was left empty: an attribute of another program's on either went with no word said (outside review
    of 0.3.6). The tag stays where it says something, and its `w:val` is what changes."""
    body(tmp_path, came, parts=replaced(good(), *NO_MARK_IN_THE_DEFAULTS))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"] == repaired and result["remaining"] == [], result
    assert "<w:p>" + written + "</w:p>" in part(tmp_path / "out.docx", "word/document.xml")
    assert both(["repair", "out.docx", "again.docx"], tmp_path)[1]["warnings"][0]["code"] == "clean"


CS, SPELLED = "<w:cs/>", '<w:proofErr w:type="spellEnd"/>'
ARIAL = '<w:rFonts w:ascii="Arial" w:hAnsi="Arial" w:cs="Tahoma"/>'


def bare(text: str) -> str:
    return "<w:r>" + _t(text) + "</w:r>"


@pytest.mark.parametrize("runs, repaired, written", [
    (run("ภาษา", CS) + SPELLED + run(" ", CS) + bare("Word"), None, None),
    (run("They ", CS) + bare("really ") + run("work", CS), None, None),
    (run("ไทย Word", CS) + bare(" text"), None, None),
    (run(" ", CS) + bare("Word ไทย"), {"2": 1, "split": 1}, run(" ", CS) + bare("Word ") + run("ไทย", CS)),
    (run("Word ", CS) + "\n" + bare("text"), None, None),
    (run("Word ", ARIAL + CS) + run("text", "<w:rFonts w:cs='Tahoma' w:hAnsi='Arial' w:ascii='Arial'></w:rFonts>"), None, None),
    (run("Word ", CS) + SPELLED + bare("text"), {"unmarked": 1}, bare("Word ") + SPELLED + bare("text")),
    (run("Word ", CS) + run("text", "<w:i/><w:iCs/>"), {"unmarked": 1}, bare("Word ") + run("text", "<w:i/><w:iCs/>")),
    (run("Word ", CS) + bare("ไทย"), {"2": 1, "unmarked": 1}, bare("Word ") + run("ไทย", CS)),
    (run("ไทย", CS) + run("ไทย Word", CS), {"unmarked": 1, "split": 1}, run("ไทย", CS) + run("ไทย ", CS) + bare("Word")),
], ids=["a space Word marked", "English typed into marked English", "both scripts", "beside a run that is cut", "a line break between them",
        "the same, spelled another way", "apart", "other properties", "beside Thai", "the same as they came"])
def test_a_mark_that_tells_two_runs_apart_stays(tmp_path, runs, repaired, written):
    """Taking the mark off text that is not complex script, and cutting a marked run, repair no
    finding, and two runs side by side with the same properties are one: a sound file — a space Word
    marked between a Thai word and an English one, English typed in Word into a run that an older
    release marked — was made into one with finding 4 and refused with exit 1, a defect. Such a run
    stays as it is; any other loses the mark (outside review, 2026-12-25)."""
    body(tmp_path, runs, parts=replaced(good(), *NO_MARK_IN_THE_DEFAULTS))
    before = [f["code"] for f in both(["check", "in.docx"], tmp_path)[1]["findings"]]
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    if repaired is None:
        assert before == [] and code == 0 and [w["code"] for w in result["warnings"]] == ["clean"], result
        return
    assert result["repaired"] == repaired and [f["code"] for f in result["remaining"]] == [c for c in before if c == "4"], result
    assert "<w:p>" + written + "</w:p>" in part(tmp_path / "out.docx", "word/document.xml")


def test_a_run_inside_a_run_is_written_once(tmp_path):
    """Whether a run keeps its mark is decided for the run alone. Decided with what it holds, a run in
    a text box in a run was written twice at each level it is nested: at sixty, never done."""
    held = bare("ไทย")
    for _ in range(60):
        held = "<w:r><w:rPr>" + CS + "</w:rPr>" + _t("Word") + "<w:pict><w:p>" + held + "</w:p></w:pict></w:r>" + bare("x")
    body(tmp_path, held, parts=replaced(good(), *NO_MARK_IN_THE_DEFAULTS))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"] == {"2": 1} and result["remaining"] == [], result
    assert part(tmp_path / "out.docx", "word/document.xml") == part(tmp_path / "in.docx", "word/document.xml").replace(bare("ไทย"), run("ไทย", CS))


IN, OF = "\n        ", "\n      "  # what a program that indents its XML puts in a run


@pytest.mark.parametrize("came, repaired, written", [
    ("<w:r>" + IN + "<w:rPr>" + IN + "<w:b/>" + IN + "<w:bCs/>" + IN + "</w:rPr>" + IN + _t("ไทย") + OF + "</w:r>", {"2": 1},
     "<w:r>" + IN + "<w:rPr>" + IN + "<w:b/>" + IN + "<w:bCs/><w:cs/>" + IN + "</w:rPr>" + IN + _t("ไทย") + OF + "</w:r>"),
    ("<w:r>" + IN + "<w:rPr/>" + IN + _t("ไทย") + OF + "</w:r>", {"2": 1},
     "<w:r>" + IN + "<w:rPr><w:cs/></w:rPr>" + IN + _t("ไทย") + OF + "</w:r>"),
    ("<w:r>" + IN + "<w:rPr>" + CS + "</w:rPr>" + IN + _t("Word") + OF + "</w:r>", {"unmarked": 1}, "<w:r>" + IN + _t("Word") + OF + "</w:r>"),
    ("<w:r>" + IN + "<w:rPr>" + IN + "<w:b/>" + IN + "<w:bCs/>" + IN + "</w:rPr>" + IN + _t("ไทย Word") + OF + "</w:r>", {"2": 1, "split": 1},
     "<w:r><w:rPr>" + IN + "<w:b/>" + IN + "<w:bCs/><w:cs/>" + IN + "</w:rPr>" + _t("ไทย ") + "</w:r>"
     "<w:r><w:rPr>" + IN + "<w:b/>" + IN + "<w:bCs/>" + IN + "</w:rPr>" + _t("Word") + "</w:r>"),
    ("<w:r><w:rPr/>" + _t("ไทย Word") + "</w:r>", {"2": 1, "split": 1}, run("ไทย ", CS) + "<w:r><w:rPr/>" + _t("Word") + "</w:r>"),
    ("<w:r>" + IN + "<w:rPr>" + IN + "<w:noProof/>" + IN + "</w:rPr>" + IN + _t("code") + OF + "</w:r>" + run("ไทย", "<w:noProof/>" + CS), {"3": 1},
     "<w:r>" + IN + "<w:rPr>" + IN + "<w:noProof/>" + IN + "</w:rPr>" + IN + _t("code") + OF + "</w:r>" + run("ไทย", CS)),
    ("<w:r>" + " " * 200_000 + "<w:tab/>" + _t("ไทย") + "</w:r>", {"2": 1},
     "<w:r><w:rPr><w:cs/></w:rPr>" + " " * 200_000 + "<w:tab/>" + _t("ไทย") + "</w:r>"),
], ids=["Thai", "Thai, an empty list", "marked Latin", "both scripts", "both scripts, an empty list", "code", "white space read once"])
def test_a_run_has_the_one_list_of_properties_it_came_with(tmp_path, came, repaired, written):
    """The properties of a run were looked for at its first byte alone, so a run that a program had
    indented — `minidom.toprettyxml`, a formatter — was one with none: a second `w:rPr` was put before
    its own, which is no WordprocessingML, and the answer was ok; its mark was never taken off, it was
    never cut, and proofing went on over its code. An empty `<w:rPr/>` kept a run from being cut, until
    a second repair cut it (found 2026-12-25, beside an outside review)."""
    body(tmp_path, came, parts=replaced(good(), *NO_MARK_IN_THE_DEFAULTS))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"] == repaired and result["remaining"] == [], result
    assert "<w:p>" + written + "</w:p>" in part(tmp_path / "out.docx", "word/document.xml")
    assert both(["repair", "out.docx", "again.docx"], tmp_path)[1]["warnings"][0]["code"] == "clean"


def _draws(inner: str) -> str:
    """A text box in a run, as Word writes one, holding this paragraph."""
    return ('<mc:AlternateContent><mc:Choice Requires="wps"><w:drawing><wps:txbx><w:txbxContent><w:p>' + inner
            + "</w:p></w:txbxContent></wps:txbx></w:drawing></mc:Choice></mc:AlternateContent>")


WAS_RTL = '<w:rPrChange w:id="1" w:author="a" w:date="2026-01-01T00:00:00Z"><w:rPr><w:rtl/></w:rPr></w:rPrChange>'


@pytest.mark.parametrize("came, repaired, written", [
    ("<w:r><w:rPr><w:noProof/></w:rPr>" + _draws(run("ไทย", CS)) + "</w:r>", None, None),
    ("<w:r><w:rPr>" + CS + "</w:rPr>" + _draws(run("Word", "<w:b/><w:bCs/>")) + "</w:r>", None, None),
    ("<w:r><w:t>Word</w:t>" + _draws(bare("ไทย")) + "</w:r>", {"2": 1}, "<w:r><w:t>Word</w:t>" + _draws(run("ไทย", CS)) + "</w:r>"),
    ("<w:r><w:rPr><w:noProof/></w:rPr><w:t>code</w:t>" + _draws(run("ไทย", "<w:noProof/>" + CS)) + "</w:r>", {"3": 1},
     "<w:r><w:rPr><w:noProof/></w:rPr><w:t>code</w:t>" + _draws(run("ไทย", CS)) + "</w:r>"),
    ("<w:r><w:rPr>" + WAS_RTL + "</w:rPr>" + _t("ไทย") + "</w:r>", {"2": 1}, "<w:r><w:rPr><w:cs/>" + WAS_RTL + "</w:rPr>" + _t("ไทย") + "</w:r>"),
], ids=["a box of Thai", "a mark on a box", "English beside a box of Thai", "code beside a box of Thai", "what a tracked change says it was"])
def test_a_run_is_judged_by_what_is_its_own(tmp_path, came, repaired, written):
    """`check` reads the text of a run in its own `w:t`, and its direction in its own properties; `repair`
    read the text of the runs in a text box it draws as well, and the properties a tracked change says
    it had. So a sound document of Word's with Thai in a text box was written anew, "repaired" of a
    finding 2 it did not have; English beside such a box was marked; and a Thai run once right to left
    was never marked (found 2026-12-25, beside an outside review)."""
    parts = replaced(good(), *NO_MARK_IN_THE_DEFAULTS)
    parts = replaced(parts, "word/document.xml", 'xmlns:w="' + W_URI + '"', 'xmlns:w="' + W_URI + '"' + EXTENSIONS
                     + ' xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"')
    parts = replaced(parts, "word/document.xml", "<w:sectPr>", "<w:p>" + came + "</w:p><w:sectPr>")
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    if repaired is None:
        assert both(["check", "in.docx"], tmp_path)[1]["ok"]
        assert code == 0 and [w["code"] for w in result["warnings"]] == ["clean"], result
        return
    assert code == 0 and result["repaired"] == repaired and result["remaining"] == [], result
    assert "<w:p>" + written + "</w:p>" in part(tmp_path / "out.docx", "word/document.xml")


WAS_UNPROOFED = WAS_RTL.replace("<w:rtl/>", "<w:noProof/>")
CODE_ONCE_UNPROOFED = "<w:r><w:rPr><w:b/><w:bCs/>" + WAS_UNPROOFED + "</w:rPr>" + _t("Word") + "</w:r>"


@pytest.mark.parametrize("came, repaired, written", [
    (CODE_ONCE_UNPROOFED, None, None),
    (run("ไทย", CS + WAS_UNPROOFED), None, None),
    ("<w:pPr><w:rPr>" + WAS_UNPROOFED + "</w:rPr></w:pPr>" + run("ไทย", CS), None, None),
    (CODE_ONCE_UNPROOFED + run("ไทย", "<w:noProof/>" + CS), {"3": 1}, CODE_ONCE_UNPROOFED + run("ไทย", CS)),
    (run("ไทย", "<w:noProof/>" + CS + WAS_UNPROOFED), {"3": 1}, run("ไทย", CS + WAS_UNPROOFED)),
    ("<w:r><w:rPr><w:noProof/>" + WAS_UNPROOFED + "</w:rPr>" + _t("Word") + "</w:r>" + run("ไทย", "<w:noProof/>" + CS), {"3": 1},
     "<w:r><w:rPr><w:noProof/>" + WAS_UNPROOFED + "</w:rPr>" + _t("Word") + "</w:r>" + run("ไทย", CS)),
], ids=["English", "Thai", "a paragraph mark", "English beside Thai unproofed now", "Thai, then and now", "code, then and now"])
def test_proofing_that_a_tracked_change_says_was_off_is_history(tmp_path, came, repaired, written):
    """A `<w:noProof/>` in what a tracked change says the formatting was switches nothing off. `check`
    counted it, and `repair` left it on a run of English and refused the whole file with exit 1 or 2,
    for the finding was still there; on a run of Thai it took it out of the history (review of 0.3.6)."""
    body(tmp_path, came, parts=replaced(good(), *NO_MARK_IN_THE_DEFAULTS))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    if repaired is None:
        assert both(["check", "in.docx"], tmp_path)[1]["ok"]
        assert code == 0 and [w["code"] for w in result["warnings"]] == ["clean"], result
        return
    assert [f["code"] for f in both(["check", "in.docx"], tmp_path)[1]["findings"]] == ["3"]
    assert code == 0 and result["repaired"] == repaired and result["remaining"] == [], result
    assert "<w:p>" + written + "</w:p>" in part(tmp_path / "out.docx", "word/document.xml")


def test_proofing_that_a_style_once_had_off_is_history(tmp_path):
    """The same in a style, whose history is no style's formatting either."""
    ends = "</w:rPr></w:style>"
    parts = replaced(good(), "word/styles.xml", '<w:szCs w:val="40"/>' + ends, '<w:szCs w:val="40"/>' + WAS_UNPROOFED + ends)
    (tmp_path / "in.docx").write_bytes(pack(parts))
    assert both(["check", "in.docx"], tmp_path)[1]["ok"]


DECIMAL, HEX = "&#3652;&#3607;&#3618;", "&#xE44;&#xe17;&#x0E22;"  # ไทย


@pytest.mark.parametrize("props, text, written", [
    ("", DECIMAL, "<w:cs/>"), ("", HEX, "<w:cs/>"), ("", "Word " + DECIMAL, "<w:cs/>"),
    ("<w:cs/>", DECIMAL, None), ("<w:b/><w:bCs/><w:cs/>", HEX, None),
    ("<w:noProof/><w:cs/>", DECIMAL, "<w:cs/>"),
    ("<w:cs/>", "&amp;#3652;", ""), ("<w:cs/>", "&#87;ord", ""),
], ids=["decimal", "hexadecimal", "beside Latin", "a sound run, the mark alone", "a sound run, bold", "noProof on it", "typed as text", "Latin"])
def test_thai_written_as_character_references_is_read_as_thai(tmp_path, props, text, written):
    """`check` reads a run's text with a parser, so `&#3652;` is ไ to it; `repair` read the bytes, where it
    is Latin. Thai written that way, as a program that writes ASCII writes it, was never marked, and a
    sound file was refused with exit 1, a defect: the repair had taken the marks off its Thai. The text
    itself is written back as it came (outside review, 2026-12-25)."""
    parts = replaced(good(), *NO_MARK_IN_THE_DEFAULTS)
    body(tmp_path, run(text, props), parts=parts)
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    if written is None:
        assert code == 0 and [w["code"] for w in result["warnings"]] == ["clean"], result
        assert both(["check", "in.docx"], tmp_path)[1]["ok"]
        return
    assert code == 0 and result["remaining"] == [], result
    head = "<w:rPr>" + written + "</w:rPr>" if written else ""
    assert "<w:p><w:r>" + head + _t(text) + "</w:r></w:p>" in part(tmp_path / "out.docx", "word/document.xml")


# `repair` of each file in one process, and how many times it looked something up in a set: a name is
# shown by looking each of its characters up. One line per file
COUNT_JS_LOOKUPS = """
const api = require(process.argv[1]);
const write = process.stdout.write, has = Set.prototype.has;
let lookups = 0;
Set.prototype.has = function (x) { lookups += 1; return has.call(this, x); };
for (const file of process.argv.slice(2)) {
  lookups = 0;
  process.stdout.write = () => true;
  api.cliMain(["repair", file, file + ".out"]);
  process.stdout.write = write;
  process.stdout.write(lookups + "\\n");
}
"""


def test_what_repair_asks_of_a_part_it_leaves_it_asks_once(tmp_path, monkeypatch):
    """For each part it left as it came `repair` asked every finding whether it was that part's, showing
    the part's name anew each time, and built the set of them again: 2,000 parts, 400 KB, took Python
    52 seconds where `check` took under one. Counted here, not timed: four times the parts, four times
    the names shown; asked so, fifteen times in Python and fourteen in JavaScript (outside review,
    2026-12-25)."""
    shown = []
    real = rp.check_mod.quoted
    monkeypatch.setattr(rp.check_mod, "quoted", lambda *given: shown.append(given) or real(*given))
    files, python = [], []
    for n in (50, 200):
        # each part holds a comment, so it is left, and a finding 3
        held = {"word/a" + str(i) + ".xml": DECLARATION + '<w:p xmlns:w="' + W_URI + '"><!-- a --><w:rPr><w:noProof/></w:rPr></w:p>'
                for i in range(n)}
        files.append(tmp_path / (str(n) + ".docx"))
        files[-1].write_bytes(pack({**good(), **held}))
        shown.clear()
        assert rp.repair(str(files[-1]), str(tmp_path / "out.docx"))["ok"]
        python.append(len(shown))
    done = subprocess.run(["node", "-e", COUNT_JS_LOOKUPS, JS[1], *map(str, files)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    javascript = [int(line) for line in done.stdout.split()]
    assert python[1] < 5 * python[0] and javascript[1] < 5 * javascript[0], (python, javascript)


def test_code_whose_proofing_is_off_is_told_from_text_in_one_walk():
    """Whether a `<w:noProof/>` stands on code was asked of every run of code there is, for each: 8,000
    runs, a document of 4.5 KB, took Python 15 seconds (outside review, 2026-12-25)."""
    def code(n: int) -> bytes:
        run = '<w:r><w:rPr><w:noProof/></w:rPr><w:t>x</w:t></w:r>'
        return ("<w:p>" + run * n + "<w:pPr><w:rPr><w:noProof/></w:rPr></w:pPr>" + run + "</w:p>").encode()
    assert rp.remove_no_proof(code(2000)) == (code(2000).replace(b"<w:pPr><w:rPr><w:noProof/>", b"<w:pPr><w:rPr>"), 1)
    python_in_proportion(rp.remove_no_proof, code, 2000, "runs of code")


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


@pytest.mark.parametrize("runs, repaired, fours", [
    (run("ภาษา", CS) + bare("ไทย"), {"2": 1}, 1),
    (run("ก", CS) + bare("ข") + run("ค", CS), {"2": 1}, 2),
    (run("ราย", "<w:noProof/>" + CS) + run("การ", CS), {"3": 1}, 1),
    (run("ก", CS) + run("ข", CS) + bare("ค"), {"2": 1}, 2),
], ids=["a run a script added", "one put between two", "proofing off on one of them", "beside two alike already"])
def test_two_runs_a_repair_leaves_alike_are_reported_not_refused(tmp_path, runs, repaired, fours):
    """A run a script adds to a paragraph has no mark, and the run beside it has: marked too, the two
    are the same, and finding 4 is there that `check` did not give before. That was refused with exit
    1, a defect, so the commonest file there is to repair was not. The runs were two in the file as it
    came: it is written, the finding is in `remaining`, and a warning says what became of it."""
    body(tmp_path, runs, parts=replaced(good(), *NO_MARK_IN_THE_DEFAULTS))
    before = [f["code"] for f in both(["check", "in.docx"], tmp_path)[1]["findings"]].count("4")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 1 and result["ok"] and result["repaired"] == repaired and [f["code"] for f in result["remaining"]] == ["4"] * fours, result
    said = [w["message"] for w in result["warnings"] if w["code"] == "split-word"]
    assert len(said) == 1 and " " + str(fours - before) + " in all: " in said[0], result
    assert texts(tmp_path / "out.docx") == texts(tmp_path / "in.docx")


def planted(tmp_path, python: str, javascript: str):
    """`repair in.docx out.docx` by each implementation, with what it does to a part of text put in
    place of its own: `xml` is the part as it came, and one fault of code 2 is said repaired."""
    code = ("import sys; sys.path.insert(0, sys.argv[1]); from thai_docx import repair, __main__; "
            "repair.fix_text_part = lambda xml, *a: (" + python + ', {"2": 1}); sys.exit(__main__.main(sys.argv[2:]))')
    source = pathlib.Path(JS[1]).read_text(encoding="utf-8")
    whole = "  const out = fixMarks(fixRuns(xml, font, counts, thaiLanguage, csAll), font, counts);\n"
    assert source.count(whole) == 1
    (tmp_path / "broken.cjs").write_text(source.replace(whole, "  const out = " + javascript + ';\n  counts["2"] = 1;\n'), encoding="utf-8")
    for cli in ([PY[0], "-c", code, str(pathlib.Path(PY[1]).parent)], ["node", str(tmp_path / "broken.cjs")]):
        yield subprocess.run(cli + ["repair", "in.docx", "out.docx"], cwd=tmp_path, capture_output=True, text=True, timeout=30)


@pytest.mark.parametrize("text, cut", [
    ("ภาษา\u200bไทย Eng\u00adlish", 2),
    ("ภาษา\u200bไทย English ภาษา\u200bไทย", 2),
    ("ภาษา\u200bไทย English ภาษาไทย", 1),
], ids=["one in each script", "one in the Thai at both ends", "one alone"])
def test_a_run_cut_between_two_characters_nobody_sees_is_written(tmp_path, text, cut):
    """A finding is one run, whatever it holds, so a run with a zero-width space in its Thai and one
    more past the cut is one `invisible` before and two after. That was refused with exit 1, a
    defect, though no character had moved: the characters are the file's, reported and left."""
    body(tmp_path, bare(text))
    assert [f["code"] for f in both(["check", "in.docx"], tmp_path)[1]["findings"]] == ["2", "invisible"]
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 1 and result["ok"] and [f["code"] for f in result["remaining"]] == ["invisible"] * cut, result
    assert texts(tmp_path / "out.docx") == texts(tmp_path / "in.docx")


def test_a_character_nobody_sees_that_a_repair_puts_in_writes_nothing(tmp_path):
    """The other side of it: where the part had none, one the output holds is the repair's own. The
    same wrong repair is planted in both; it puts a zero-width space in a run it marks."""
    body(tmp_path, bare("ข้อความ"))
    for done in planted(tmp_path, 'xml.replace(b"</w:t>", b"&#x200B;</w:t>", 1)', 'xml.replace("</w:t>", "&#x200B;</w:t>")'):
        assert done.returncode == 1 and rp.MADE_WORSE + " (invisible in word/document.xml); nothing was written" in done.stdout, done
        assert not (tmp_path / "out.docx").exists()


def test_a_second_fault_of_a_code_a_part_already_had_is_one_the_repair_made(tmp_path):
    """D-01 (the review of 0.3.4): the guard compared the codes of a part as a set, so a part with a
    fault before and two after was written as if nothing were worse. It counts: one more of a code in
    a part writes nothing. No correct repair makes one, so the same wrong one is planted in both: it
    takes the twin off a run, in a part where another has none."""
    body(tmp_path, run("ไทย", "<w:b/><w:cs/>") + run("ไทย", "<w:i/><w:iCs/><w:cs/>"))
    for done in planted(tmp_path, 'xml.replace(b"<w:iCs/>", b"")', 'xml.replace("<w:iCs/>", "")'):
        assert done.returncode == 1 and rp.MADE_WORSE + " (5 in word/document.xml); nothing was written" in done.stdout, done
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


def test_the_fonts_of_a_part_left_as_it_came_are_counted(tmp_path):
    """The font this document uses most was counted in the parts `repair` edits alone: with a comment in
    the body, which names Tahoma, the styles were given this skill's own font "as the document names
    none", and the document had two. A part left as it came is still the document's; a tag in its
    comment is still no tag (outside review, 2026-12-25)."""
    tahoma = '<w:r><w:rPr><w:rFonts w:ascii="Tahoma" w:cs="Tahoma"/><w:cs/></w:rPr><w:t xml:space="preserve">ไทย</w:t></w:r>'
    body(tmp_path, "<!-- <w:rFonts w:cs='Sarabun'/> <w:rFonts w:cs='Sarabun'/> -->" + tahoma, parts=no_complex_script_font())
    came = part(tmp_path / "in.docx", "word/document.xml")
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and [w["message"] for w in result["warnings"] if w["code"] == "font"] == [
        "complex-script font written where a run named none: 'Tahoma' — the complex-script font this document uses most"], result
    assert part(tmp_path / "out.docx", "word/document.xml") == came
    for name in ("word/styles.xml", "word/numbering.xml"):
        assert re.findall('w:cs="([^"]*)"', part(tmp_path / "out.docx", name)) == ["Tahoma"], name


@pytest.mark.parametrize("fonts", [
    "<w:rFonts w:ascii='Symbol' w:hAnsi='Symbol' w:hint='default'/>", '<w:rFonts w:ascii="Symbol" w:hAnsi="Symbol" w:hint="default"></w:rFonts>',
    '<w:rFonts w:ascii = "Symbol" w:cs="Symbol"/>'], ids=["single quotes", "closed by an end tag", "space round the ="])
def test_a_symbol_bullet_is_given_a_font_however_its_tag_is_written(tmp_path, fonts):
    """The font of a bullet was read in one spelling of the tag, `"Symbol"` in `<w:rFonts …/>`; written
    any other way XML allows, finding 5 was still there after the repair, and nothing was written, of
    the bullet or of anything else (found 2026-12-25, beside an outside review)."""
    parts = replaced(good(), "word/numbering.xml", '<w:rFonts w:ascii="TH Sarabun New" w:hAnsi="TH Sarabun New" w:cs="TH Sarabun New"/>', fonts)
    (tmp_path / "in.docx").write_bytes(pack(parts))
    code, result = both(["repair", "in.docx", "out.docx"], tmp_path)
    assert code == 0 and result["repaired"]["5"] >= 1 and result["remaining"] == [], result
    held = ET.fromstring(part(tmp_path / "out.docx", "word/numbering.xml")).find(".//" + W + "rFonts").attrib
    assert {name.replace(W, ""): value for name, value in held.items() if value != "default"} == {
        name: "TH Sarabun New" for name in ("ascii", "hAnsi", "cs") if W + name in held}
    assert held[W + "cs"] == "TH Sarabun New" and "font" in [w["code"] for w in result["warnings"]], result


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
