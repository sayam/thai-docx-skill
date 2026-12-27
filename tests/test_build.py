# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""`thai_docx build`: faithful to the Markdown (ADR 0023), the same bytes every
run (ADR 0008), and never a file that fails its own checker (ADR 0007).
"""

from __future__ import annotations

import hashlib
import io
import json
import pathlib
import re
import shutil
import struct
import subprocess
import sys
import zipfile
import zlib
from xml.etree import ElementTree as ET

import pytest

from growth import in_proportion
from thai_docx import build as b
from thai_docx import fidelity as fi
from thai_docx import layout as lo
from thai_docx import markdown as md
from thai_docx import ooxml
from thai_docx import writer as wr
from thai_docx.check import check

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "skills" / "thai-docx" / "scripts" / "thai_docx"
FIXTURES = ROOT / "tests" / "fixtures"
GOLDEN = ROOT / "tests" / "golden"
ALL_FLAGS = ["--toc", "--page-numbers", "--hide-spelling-errors", "--align", "thai", "--paper", "letter", "--size", "15", "--margins", "1,1,1,1"]
sys.path.insert(0, str(ROOT / "tools"))
import oracle_set  # noqa: E402  the release oracle's variants (ADR 0012) are goldens too
GOLDENS = [("sample-default", FIXTURES / "sample.md", []), ("sample-all-flags", FIXTURES / "sample.md", ALL_FLAGS)] + [
    (golden, source, flags) for source, flags, golden, *_ in oracle_set.VARIANTS.values() if golden != "sample-default"
]


def run_cli(*args) -> tuple[int, dict]:
    done = subprocess.run([sys.executable, str(SCRIPT), "build", *map(str, args)], capture_output=True, text=True)
    assert done.stderr == "", done.stderr
    return done.returncode, json.loads(done.stdout)


def _png(w: int, h: int) -> bytes:
    """A PNG of the given size in pixels: what the build measures a picture by."""
    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\x00" + b"\xff\x00\x00" * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


# a table and a picture, each with its caption
CAPTIONED = "Table: ผล\n\n| ก |\n|---|\n| 1 |\n\n![ผัง](p.png)\n\nFigure: ภาพ\n"


def undefined_styles(package: bytes) -> set[str]:
    """The styles a paragraph, a run or another style names, in any part, that styles.xml does not define."""
    with zipfile.ZipFile(io.BytesIO(package)) as zf:
        parts = [zf.read(name).decode() for name in zf.namelist() if name.endswith(".xml")]
    named = {style for part in parts for style in re.findall(r'<w:(?:pStyle|rStyle|tblStyle|basedOn|next|link) w:val="([^"]*)"/>', part)}
    return named - {style for part in parts for style in re.findall(r'<w:style [^>]*w:styleId="([^"]*)"', part)}


def build(tmp_path, text: str, **opts) -> tuple[dict, pathlib.Path]:
    """The document these flags make of `text`; whatever a test asks of it, it names no style it does not define."""
    src = tmp_path / "in.md"
    src.write_text(text, encoding="utf-8")
    out = tmp_path / "out.docx"
    o = dict(b.DEFAULTS)
    o.update(opts)
    result = b.build(src, out, o, [])
    assert not result["ok"] or undefined_styles(out.read_bytes()) == set(), text
    return result, out


# --- goldens: the same bytes, every run, every machine (ADR 0008) ---


@pytest.mark.parametrize("name,source,flags", GOLDENS)
def test_sample_matches_golden_bytes(tmp_path, name, source, flags):
    out = tmp_path / f"{name}.docx"
    code, result = run_cli(source, out, *flags)
    assert code == 0 and result["ok"], result
    golden = (GOLDEN / f"{name}.docx").read_bytes()
    assert out.read_bytes() == golden, (
        "output differs from the committed golden — a deliberate change regenerates the golden and says so in the commit"
    )
    assert result["sha256"] == hashlib.sha256(golden).hexdigest()


def test_zip_entries_are_stored_with_fixed_metadata():
    with zipfile.ZipFile(GOLDEN / "sample-default.docx") as zf:
        names = [i.filename for i in zf.infolist()]
        assert names[0] == "[Content_Types].xml"
        for info in zf.infolist():
            assert info.compress_type == zipfile.ZIP_STORED
            assert info.date_time == (1980, 1, 1, 0, 0, 0)
            assert info.create_system == 0


def test_docprops_carry_only_front_matter(tmp_path):
    _, out = build(tmp_path, "---\ntitle: ชื่อ\nauthor: ผู้เขียน\n---\n\nก")
    core = zipfile.ZipFile(out).read("docProps/core.xml").decode()
    assert "<dc:title>ชื่อ</dc:title><dc:creator>ผู้เขียน</dc:creator>" in core
    assert "created" not in core and "modified" not in core
    _, out = build(tmp_path, "ก")
    assert zipfile.ZipFile(out).read("docProps/core.xml").decode().endswith("></cp:coreProperties>")


# --- fidelity (ADR 0023) ---


def test_sample_text_round_trips_paragraph_for_paragraph():
    doc = md.parse((FIXTURES / "sample.md").read_text(encoding="utf-8"))
    with zipfile.ZipFile(GOLDEN / "sample-default.docx") as zf:
        parts = {n: zf.read(n) for n in zf.namelist()}
    assert fi.docx_text(parts, len(doc.footnote_order)) == fi.expected_text(doc)
    assert "□ งานที่ยังไม่ทำ" in fi.docx_text(parts, 1)


def test_a_writer_that_drops_a_character_is_refused(tmp_path, monkeypatch):
    original = wr.Writer.text_run

    def lossy(self, node, *rest):
        node = dict(node, s=node["s"][:-1]) if node["s"].endswith("ข") else node
        return original(self, node, *rest)

    monkeypatch.setattr(wr.Writer, "text_run", lossy)
    result, out = build(tmp_path, "กข")
    assert not result["ok"] and [f["code"] for f in result["findings"]] == ["fidelity"]
    assert "กข" not in json.dumps(result, ensure_ascii=False), "a finding never quotes the document"
    assert not out.exists(), "nothing is written when the check fails"


def test_a_writer_that_breaks_a_cause_is_refused(tmp_path, monkeypatch):
    """The build checks its own package before it writes it: a run of Thai that lost <w:cs/> is
    cause 2's own symptom and finding 2, and no file is written (ADR 0039)."""
    monkeypatch.setattr(wr, "CS", "")
    monkeypatch.setattr(wr, "CS_THAI", '<w:lang w:bidi="th-TH"/>')
    result, out = build(tmp_path, "ก")
    assert not result["ok"] and {f["code"] for f in result["findings"]} == {"2"}
    assert not out.exists()


def test_empty_heading_is_still_a_paragraph_with_text(tmp_path):
    result, out = build(tmp_path, "#\n\nก")
    assert result["ok"]
    assert '<w:t xml:space="preserve"></w:t>' in zipfile.ZipFile(out).read("word/document.xml").decode()


def test_special_characters_are_escaped(tmp_path):
    result, out = build(tmp_path, 'a & b < c > "d" [e](https://x.example/?a=1&b=2)')
    assert result["ok"]
    doc = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert "a &amp; b &lt; c &gt; \"d\" " in doc
    assert 'Target="https://x.example/?a=1&amp;b=2"' in zipfile.ZipFile(out).read("word/_rels/document.xml.rels").decode()


# --- images and the script limits (ADR 0040, 0022) ---


def test_image_outside_the_markdown_directory_is_refused_unless_allowed(tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    shutil.copy(FIXTURES / "pixel.png", other / "p.png")
    src_dir = tmp_path / "doc"
    src_dir.mkdir()
    src = src_dir / "in.md"
    src.write_text("![alt](../elsewhere/p.png)", encoding="utf-8")
    out = tmp_path / "out.docx"
    result = b.build(src, out, dict(b.DEFAULTS), [])
    assert "outside" in result["error"] and not out.exists()
    result = b.build(src, out, dict(b.DEFAULTS), [other])
    assert result["ok"] and result["counts"]["images"] == 1


def test_remote_and_non_image_files_are_refused(tmp_path):
    (tmp_path / "fake.png").write_bytes(b"GIF89a not really")
    assert "remote" in build(tmp_path, "![a](https://x.example/p.png)")[0]["error"]
    assert "not a PNG or JPEG" in build(tmp_path, "![a](fake.png)")[0]["error"]
    assert "No such file" in build(tmp_path, "![a](missing.png)")[0]["error"]


def test_an_image_that_stops_partway_is_refused(tmp_path):
    """A PNG's signature and IHDR say nothing about whether the pixels arrived: a download
    or a copy that stopped has both, and Word shows a blank frame or nothing at all."""
    whole = (FIXTURES / "pixel.png").read_bytes()
    (tmp_path / "cut.png").write_bytes(whole[:24])          # signature and IHDR, no pixels
    (tmp_path / "half.png").write_bytes(whole[:len(whole) - 12])  # pixels, no end
    # the JPEG of test_jpeg_dimensions_are_read_from_sof, without its end-of-image marker
    (tmp_path / "cut.jpg").write_bytes(
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
        + b"\xff\xc0\x00\x11\x08\x00\x20\x00\x40\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01")
    for name in ("cut.png", "half.png", "cut.jpg"):
        result = build(tmp_path, "![a](" + name + ")")[0]
        assert "stops partway" in result.get("error", ""), (name, result)
    # the whole file still builds
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    assert build(tmp_path, "![a](p.png)")[0]["ok"]


def _png_of(size: int) -> bytes:
    """A valid PNG with a very large chunk of its own before IEND."""
    whole = (FIXTURES / "pixel.png").read_bytes()
    return whole[:-12] + b"\x00" * size + whole[-12:]


def test_the_cells_a_document_can_hold_are_counted_by_the_least_a_cell_takes():
    """`MAX_CELLS` refuses a table before it is read, so it must refuse no table that would fit: it is
    the most cells of the least size in 32 MiB. No flag writes a cell in less, and no column a build
    draws has a width of fewer digits than one of a thousand columns."""
    from thai_docx.check import MAX_PART

    text = "|" + "a|" * 1008 + "\n|" + "-|" * 1008 + "\nx\n"
    sizes = []
    for args in ([], ["--table-widths", "auto"], ["--table-size", "10"], ["--align", "thai"], ["--force-cs-whole-doc"]):
        opts = b.parse_args([*args, "in.md", "out.docx"])[0]
        with zipfile.ZipFile(io.BytesIO(b.build_text(text, opts, None)[1])) as z:
            sizes.append([len(cell) for cell in re.findall(rb"<w:tc>.*?</w:tc>", z.read("word/document.xml"))])
    least = min(map(min, sizes))
    assert [len(cells) for cells in sizes] == [2016] * 5
    assert md.MAX_CELLS * least <= MAX_PART < (md.MAX_CELLS + 1) * least, least
    javascript = (ROOT / "js" / "40-markdown.js").read_text(encoding="utf-8")
    assert re.findall(r"\bconst MAX_CELLS = ([0-9]+);", javascript) == [str(md.MAX_CELLS)]


def test_what_stands_before_the_first_thai_letter_is_given_its_script_once():
    """Under `--thai-language` each character before the first letter takes the script of that letter,
    and each looked for it again: 8,000 spaces at the head of a line of code took three seconds, and
    four times as many sixteen times as long (outside review, 2026-12-25)."""
    in_proportion("build --thai-language", lambda n: "```\n" + " " * n + "ก\n```\n", 2500, "spaces before Thai", javascript=16_000)
    # and what each takes is what it took: the letter's that comes next, or the first letter's of the text
    for text, thai in (("  ก x ข", [(True, "  ก "), (False, "x "), (True, "ข")]), ("(ກ) (ก)", [(True, "(ກ) ("), (True, "ก)")]),
                       ("..", [(False, "..")]), ("«ก» ກ ก", [(True, "«ก» "), (True, "ກ "), (True, "ก")])):
        assert wr.script_runs(text, thai=True) == thai, (text, wr.script_runs(text, thai=True))


def test_an_image_too_large_to_carry_is_the_users_problem_not_a_defect(tmp_path):
    """exit 1 tells the agent the skill is broken and not to retry (SKILL.md). Pictures
    that together are more than the package may hold are the user's input, so it is an
    error: exit 2."""
    for name in ("a.png", "b.png", "c.png"):
        (tmp_path / name).write_bytes(_png_of(22 * 1024 * 1024))
    src = tmp_path / "in.md"
    src.write_text("ภาพใหญ่ ![a](a.png) ![b](b.png) ![c](c.png)", encoding="utf-8")
    out = tmp_path / "out.docx"
    result = b.build(src, out, dict(b.DEFAULTS), [])
    assert "error" in result and not result.get("findings"), result
    # named at the picture that crosses the package's size, before the rest are read (D-15)
    assert result["error"] == "image 'c.png': the pictures add up to more than 64 MiB, more than a .docx holds", result
    assert not out.exists()
    assert b.main([str(src), str(out)]) == 2


def test_one_picture_past_its_cap_is_refused_before_it_is_read_whole(tmp_path):
    """A picture is read to one byte past 32 MiB and no further."""
    (tmp_path / "big.png").write_bytes(_png_of(33 * 1024 * 1024))
    src = tmp_path / "in.md"
    src.write_text("ภาพใหญ่ ![a](big.png)", encoding="utf-8")
    result = b.build(src, tmp_path / "out.docx", dict(b.DEFAULTS), [])
    assert result["error"] == "image 'big.png': larger than 32 MiB" and not (tmp_path / "out.docx").exists()


def test_the_build_names_what_it_did_not_write(tmp_path):
    """Four things a document can lose without a word being changed: a picture no reader can
    see, an outline with a level missing, a link definition nobody used, and a caption written
    in Thai where the prefix has to be English. None refuses the build; each is said."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")

    def only(text, **kw):
        return [w["message"] for w in build(tmp_path, text, **kw)[0]["warnings"]]

    assert "has no text between the brackets" in only("ไทย\n\n![](p.png)")[0]
    assert only("ไทย\n\n![ผังงาน](p.png)") == []
    assert "a heading of level 3 follows one of level 1" in only("# หนึ่ง\n\n### สาม\n\nย่อ")[0]
    assert only("# หนึ่ง\n\n## สอง\n\n### สาม\n\nย่อ") == []
    assert "the link definition [unused] is never used" in only("ไทย\n\n[unused]: https://x.example")[0]
    assert only("ไทย [ที่นี่][u]\n\n[u]: https://x.example") == []
    said = only("ตาราง: ผลการสำรวจ\n\n| ก | ข |\n|---|---|\n| 1 | 2 |")
    assert "a caption is written 'Table:' in English" in said[0], said
    # the same words away from a table stay ordinary text, with nothing said
    assert only("ตาราง: ผลการสำรวจ\n\nย่อหน้า") == []


def test_image_is_scaled_to_the_text_width(tmp_path):
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    _, out = build(tmp_path, "![a](p.png)", margins=(1, 3.5, 1, 3.5))
    doc = zipfile.ZipFile(out).read("word/document.xml").decode()
    text_width_emu = (b.PAPER["a4"][0] - 2 * int(3.5 * 1440)) * wr.EMU_PER_TWIP  # narrower than 200 px
    cx, cy = text_width_emu, 50 * wr.EMU_PER_PX * text_width_emu // (200 * wr.EMU_PER_PX)
    assert f'cx="{cx}" cy="{cy}"' in doc


def test_jpeg_dimensions_are_read_from_sof():
    jpeg = (b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            + b"\xff\xc0\x00\x11\x08\x00\x20\x00\x40\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01" + b"\xff\xd9")
    assert wr._image_size(jpeg) == ("jpeg", 64, 32)


def test_unreferenced_footnote_is_refused(tmp_path):
    result, _ = build(tmp_path, "ก\n\n[^x]: never used")
    assert "never referenced" in result["error"]


# --- settings (ADR 0029) ---


def test_defaults_are_announced_and_flags_change_the_package(tmp_path):
    result, out = build(tmp_path, "ก")
    assert result["settings"] == {
        "font": "TH Sarabun New", "size_pt": 16, "paper": "a4", "landscape": False,
        "margins_in": {"top": 1.0, "right": 1.0, "bottom": 1.0, "left": 1.5},
        "first_line_indent_in": 0.0, "line_spacing": 1.0, "align": "left", "toc": False, "heading_numbers": False, "page_numbers": False,
        "page_number_on_first": True, "header": None, "footer": None, "thai_language": False,
        "force_cs_whole_doc": False,
        "thai_digits": False, "auto_numbering": False,
        "hide_spelling_errors": False,
        "repeat_table_header": True, "table_widths": "equal", "table_size_pt": None,
        "chapter_label": "บทที่", "table_label": "ตารางที่", "figure_label": "รูปที่", "caption_hanging_indent_in": 0.0,
        "center_images": False, "caption_matches_object": False,
        "front_page_numbers": "thai-letters", "appendix_label": "ภาคผนวก", "appendix_numbers": "thai-letters",
        "chapter_title_on_new_line": False,
    }
    settings = zipfile.ZipFile(out).read("word/settings.xml").decode()
    assert "hideSpellingErrors" not in settings and "updateFields" not in settings

    result, out = build(tmp_path, "ก", font="Sarabun", size=14, hide_spelling_errors=True, toc=True, page_numbers="top-right", align="thai")
    # "ก" has no heading, so the table of contents --toc writes is empty, and the build says so (B-13)
    assert result["ok"] and [w["message"] for w in result["warnings"]] == [
        "--toc has no heading to list: the document has none, so the table of contents is empty"]
    with zipfile.ZipFile(out) as zf:
        settings, styles, doc = (zf.read(f"word/{n}.xml").decode() for n in ("settings", "styles", "document"))
        assert "<w:hideSpellingErrors/><w:hideGrammaticalErrors/>" in settings and '<w:updateFields w:val="true"/>' in settings
        assert 'w:cs="Sarabun"' in styles and '<w:sz w:val="28"/><w:szCs w:val="28"/>' in styles and 'thaiDistribute' in styles
        assert "TOC \\o" in doc and "headerReference" in doc and " PAGE " in zf.read("word/header1.xml").decode()


def test_table_header_row_repeats_unless_turned_off(tmp_path):
    table = "| ก | ข |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |\n"
    for flags, repeats in (([], 1), (["--no-repeat-table-header"], 0)):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, table, **opts)
        doc = zipfile.ZipFile(out).read("word/document.xml").decode()
        assert result["ok"] and result["settings"]["repeat_table_header"] == bool(repeats)
        assert doc.count("<w:tblHeader/>") == repeats and doc.count("<w:tr>") == 3
        # text clear of the borders, and rows no taller than their text
        assert doc.count(wr.CELL_MARGINS) == 1 and doc.count('<w:pPr><w:spacing w:after="0"/></w:pPr>') == 6
    with pytest.raises(b.BuildError, match="takes no value"):
        b.parse_args(["--no-repeat-table-header=yes", "in.md", "out.docx"])


def test_first_line_indent_reaches_body_paragraphs_only(tmp_path):
    text = (
        "# หัวเรื่อง\n\nย่อหน้าแรก\n\n## รอง\n\nย่อหน้าสอง[^1]\n\n> คำพูด\n\n- รายการ\n\n  ต่อในรายการ\n\n"
        "| ก |\n|---|\n| ข |\n\n    โค้ด\n\nย่อหน้าสาม\n\n[^1]: เชิงอรรถ\n\n    ย่อหน้าที่สองของเชิงอรรถ\n"
    )
    result, out = build(tmp_path, text, indent=0.5)
    assert result["ok"] and result["settings"]["first_line_indent_in"] == 0.5
    with zipfile.ZipFile(out) as zf:
        doc, notes = zf.read("word/document.xml").decode(), zf.read("word/footnotes.xml").decode()
    indented = [p for p in doc.split("<w:p>") if 'w:firstLine="720"' in p]
    assert len(indented) == 3 and all(p.startswith('<w:pPr><w:ind w:firstLine="720"/></w:pPr>') for p in indented)
    assert "firstLine" not in notes
    for other in ("หัวเรื่อง", "รอง", "คำพูด", "รายการ", "ต่อในรายการ", ">ข<", "โค้ด"):
        assert not any(other in p for p in indented), other
    # no indent writes no w:ind at all, so the goldens keep their bytes
    result, out = build(tmp_path, text)
    assert "firstLine" not in zipfile.ZipFile(out).read("word/document.xml").decode()


def test_indent_flag_takes_inches_and_leaves_room_for_text():
    opts, _, _ = b.parse_args(["--indent", "1", "in.md", "out.docx"])
    assert opts["indent"] == 1.0
    for bad, message in ((["--indent", "-1"], "non-negative"), (["--indent", "abc"], "non-negative"), (["--indent", "6"], "less than one inch")):
        with pytest.raises(b.BuildError, match=message):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_table_size_sets_the_cell_text_size_through_a_style(tmp_path):
    text = "ย่อหน้า\n\n| ก | ข |\n|---|--:|\n| 1 | 2 |\n"
    for flags, size in (([], None), (["--table-size", "14"], 14), (["--table-size=12.5"], 12.5)):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        with zipfile.ZipFile(out) as zf:
            doc, styles = zf.read("word/document.xml").decode(), zf.read("word/styles.xml").decode()
        assert result["ok"] and result["findings"] == [] and result["settings"]["table_size_pt"] == size
        if size is None:
            assert "TableText" not in styles and "TableText" not in doc
            continue
        half = str(int(size * 2))
        assert (f'<w:style w:type="paragraph" w:styleId="TableText"><w:name w:val="Table Text"/><w:basedOn w:val="Normal"/><w:qFormat/>'
                f'<w:rPr><w:sz w:val="{half}"/><w:szCs w:val="{half}"/></w:rPr></w:style>') in styles
        assert doc.count('<w:pPr><w:pStyle w:val="TableText"/><w:spacing w:after="0"/>') == 4, "every cell, and only cells"
        assert '<w:pPr><w:pStyle w:val="TableText"/><w:spacing w:after="0"/><w:jc w:val="right"/></w:pPr>' in doc
    for bad in (["--table-size", "0"], ["--table-size", "14pt"], ["--table-size", "401"]):
        with pytest.raises(b.BuildError, match="--table-size takes a number of points from 1 to 400"):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_table_widths_auto_follows_the_longest_text_in_each_column(tmp_path):
    # marks above and below take no width; the <br> splits a cell into lines measured apart
    table = "| ลำดับ | รายการ | หมายเหตุ |\n|---:|---|---|\n| 1 | ปากกาลูกลื่นสีน้ำเงิน | ab<br>c |\n| 12 | x | y |\n"
    width = b.PAPER["a4"][0] - 1440 - 2160
    for flags, expected in (
        ([], [width // 3] * 3),
        (["--table-widths", "auto"], None),
    ):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, table, **opts)
        doc = zipfile.ZipFile(out).read("word/document.xml").decode()
        grid = [int(x) for x in re.findall(r'<w:gridCol w:w="(\d+)"/>', doc)]
        assert result["ok"] and result["settings"]["table_widths"] == opts["table_widths"]
        if expected is None:
            need = [4, 15, 7]  # ลำดับ less its ั; ปากกาลูกลื่นสีน้ำเงิน less 6 marks; หมายเหตุ less its ุ
            # the widest word of each column at 16 pt (32 half-points), by the class advances of
            # writer.advance_milli and a tenth over, plus the two cell margins: ลำดับ is ล ำ ด บ,
            # 406+308+406+406 thousandths of an em → 537 twips; ปากกาลูกลื่นสีน้ำเงิน asks its first
            # eight letters, ป า ก ก า ล ก ล, 6 consonants and 2 vowel letters → 1074; หมายเหตุ 5
            # consonants and 2 vowel letters → 931
            hold = [537 + 216, 1074 + 216, 931 + 216]
            floor = width // 12
            base = [max(floor, h) for h in hold]
            expected = [base[i] + (width - sum(base)) * k // sum(need) for i, k in enumerate(need)]
            expected[-1] += width - sum(expected)
            assert sum(grid) == width and grid[1] > grid[2] > grid[0] >= hold[0] > floor
        assert grid == expected
        cells = [int(x) for x in re.findall(r'<w:tcW w:w="(\d+)" w:type="dxa"/>', doc)]
        assert cells == expected * 3, "every cell takes its column's width"
    with pytest.raises(b.BuildError, match="takes equal or auto"):
        b.parse_args(["--table-widths", "fit", "in.md", "out.docx"])


def test_an_auto_column_is_never_narrower_than_its_longest_word(tmp_path):
    """A user's reports drew "ลำ/ดับ", "2026-12-/10" and an id one letter a line: `auto` gave a
    column a quarter of an equal share and the rest by its text's length, so a column of short
    words beside a column of sentences was narrower than its own words. Under `auto` a column
    now holds its longest word (writer.widest_word); `equal` keeps the widths the flag promises
    and says which column is short of its word (outside review, 2026-12-10)."""
    width = b.PAPER["a4"][0] - 1440 - 2160
    # 7 columns: an equal share is 1186 twips; 2026-12-10 asks 1374 (eight digits and two hyphens
    # at 16 pt, plus the margins) and ผู้รับผิดชอบ 1359 (eight consonants); the others less
    table = "| ลำดับ | วันที่ | ก | ข | ค | ง | จ |\n|---|---|---|---|---|---|---|\n| 1 | 2026-12-10 | ผู้รับผิดชอบ | x | y | z | w |\n"
    result, out = build(tmp_path, table, **dict(b.DEFAULTS, table_widths="auto"))
    grid = [int(x) for x in re.findall(r'<w:gridCol w:w="(\d+)"/>', zipfile.ZipFile(out).read("word/document.xml").decode())]
    assert result["ok"] and sum(grid) == width and grid[1] >= 1374 and grid[2] >= 1359 and grid[0] >= 753, grid
    assert result["warnings"] == [], result["warnings"]
    result, out = build(tmp_path, table)
    grid = [int(x) for x in re.findall(r'<w:gridCol w:w="(\d+)"/>', zipfile.ZipFile(out).read("word/document.xml").decode())]
    assert grid == [width // 7] * 7, "equal widths are the flag's promise"
    assert [w["message"] for w in result["warnings"]] == [
        "line 1: column 2 of the table may be narrower than its longest word, 10 characters long, which an application"
        " then breaks inside the word; --table-widths auto shares the page by what each column needs; a smaller"
        " --table-size, --landscape or fewer columns help where that is not enough"], result["warnings"]
    # every column asking more than the text width holds: the asks above the floor are cut in
    # proportion, every column keeps its floor, and the build names the column shortest of its word
    full = "| " + " | ".join(["ผู้รับผิดชอบ"] * 7) + " |\n|---|---|---|---|---|---|---|\n| " + " | ".join(["สำนักงานอธิการบดี"] * 7) + " |\n"
    result, out = build(tmp_path, full, **dict(b.DEFAULTS, table_widths="auto"))
    grid = [int(x) for x in re.findall(r'<w:gridCol w:w="(\d+)"/>', zipfile.ZipFile(out).read("word/document.xml").decode())]
    # equal asks share equally, and the last column takes the rounding
    assert result["ok"] and sum(grid) == width and min(grid) >= width // 28 and max(grid) - min(grid) < 7, grid
    assert [w["message"] for w in result["warnings"]] == [
        # the header's ผู้รับผิดชอบ, eight letters, asks more than the first eight of สำนักงานอธิการบดี
        "line 1: the table's 7 columns may not all hold their longest word at this width; column 1, whose longest"
        " word is 12 characters long, falls shortest of it, and an application then breaks inside the word; a smaller"
        " --table-size, --landscape or fewer columns help"], result["warnings"]
    # a Thai run of more than eight letters is a phrase an application breaks by dictionary: it
    # asks for eight; a run of other characters — a date, an address — asks for up to sixteen
    # — seen under equal widths, where a fifth of the text width (1661 twips) holds eight ก
    # (1359) but not sixteen digits (2255), and forty of either would have asked for far more
    for long_word, warns in (("ก" * 40, False), ("1" * 40, True)):
        result, out = build(tmp_path, "| ก | ข | ค | ง | จ |\n|---|---|---|---|---|\n| " + long_word + " | x | y | z | w |\n")
        assert result["ok"] and bool(result["warnings"]) == warns, (long_word[:3], result["warnings"])


# A word, and the width `--table-widths auto` counts it by: the class advances of
# writer.advance_milli, in thousandths of an em. tests/test_js_parity.py reads the list too.
WORDS_MEASURED = [
    ("ผู้รับผิดชอบ", 8 * 406),  # eight letters: a mark above or below one is not counted
    ("สำนักงานอธิการบดี", 6 * 406 + 2 * 308),  # fourteen are a phrase, which asks for its first eight, two of them vowels
    ("10/12/2569", 8 * 362 + 2 * 198),
    ("๑๐/๑๒/๒๕๖๙", 8 * 449 + 2 * 198),
    ("๑,๒๓๔,๕๖๗.๘๙", 9 * 449 + 3 * 198),
    ("๐๘๑๒๓๔๕๖๗๘", 10 * 449),
    ("ศธ๐๒๐๑/๑๒๓๔", 2 * 406 + 8 * 449 + 198),  # a number with the letters joined to it
    ("เลขที่DOC-2026-0001", 308 + 3 * 406 + 3 * 401 + 2 * 198 + 7 * 362),  # seventeen: its first sixteen
    ("ค่าเดินทาง฿100", 5 * 406 + 3 * 308 + 500 + 3 * 362),  # eight letters: the sign of the baht is no letter
    ("๑" * 40, 16 * 449),
    ("๑" * 10 + "ก" * 9, 10 * 449),  # what stands beside a phrase asks for a width of its own
    ("ก" * 9 + "๑" * 10, 10 * 449),
    ("\U0001F600" * 3 + "ก" * 9 + "๑" * 10, 10 * 449),  # and behind characters that JavaScript counts as two
]


def _grid(out: pathlib.Path) -> list[int]:
    """The widths, in twips, of the columns of the one table a file holds."""
    with zipfile.ZipFile(out) as made:
        return [int(x) for x in re.findall(r'<w:gridCol w:w="(\d+)"/>', made.read("word/document.xml").decode())]


def _cell(markdown: str) -> list[dict]:
    """The inlines of a table's cell that holds this Markdown."""
    return md.parse("| " + markdown + " |\n|---|\n").blocks[0]["rows"][0][0]


def _asked(milli: int) -> int:
    """The twips a column asks for beside its margins, at 16 pt, for a word of that width: a tenth
    more than it measures."""
    return (milli * 32 * 11 + 500) // 1000


def test_a_number_in_thai_digits_is_no_thai_word(tmp_path):
    """A register in Thai digits drew "๑๐/๑๒/๒๕๖" with its last digit on a line of its own: a word
    that held any Thai character was a Thai word, of which `auto` holds eight letters, and a date,
    an amount and the number of a document have more. Eight is the most of a run of Thai letters; a
    digit in either script, a sign, a Latin letter and a short Thai word joined to them are held
    together, up to sixteen (outside review, 2026-12-25)."""
    for word, milli in WORDS_MEASURED:
        assert wr.widest_word(_cell(word), 32)[0] == _asked(milli), word
    table = ("| ที่ | วันที่ | เลขที่ | จำนวนเงิน | ผู้รับ | หมายเหตุ |\n|---|---|---|---|---|---|\n"
             "| ๑ | ๑๐/๑๒/๒๕๖๙ | ศธ๐๒๐๑/๑๒๓๔ | ๑,๒๓๔,๕๖๗.๘๙ | นายตัวอย่าง | รอเอกสารเพิ่มเติมจากหน่วยงานต้นสังกัดก่อนดำเนินการ |\n")
    result, out = build(tmp_path, table, **dict(b.DEFAULTS, table_widths="auto"))
    grid, measured = _grid(out), dict(WORDS_MEASURED)
    for ci, word in ((1, "๑๐/๑๒/๒๕๖๙"), (2, "ศธ๐๒๐๑/๑๒๓๔"), (3, "๑,๒๓๔,๕๖๗.๘๙")):
        assert grid[ci] - wr.CELL_MARGIN_TWIPS >= _asked(measured[word]), (word, grid)
    assert result["ok"] and result["warnings"] == [], result["warnings"]


# The same for code, which is drawn in Consolas: every character as wide, but Thai, which it has not
CODE_MEASURED = [
    ("`customer_account`", 16 * 550),
    ("`DOC-2026-0001`", 13 * 550),
    ("`รหัส_๒๕๖๙`", 3 * 406 + 550 + 4 * 449),
    ("DOC-`2026`", 3 * 401 + 198 + 4 * 550),
]


def test_a_word_of_code_is_measured_in_the_font_it_is_drawn_in(tmp_path):
    """A table of field names written as code drew "customer_acc" with "ount" under it: a cell was
    measured as TH Sarabun New whatever its words are drawn in, and Consolas, which code is drawn
    in, is more than half as wide again. The same words as plain text ask for what they did
    (outside review, 2026-12-25)."""
    text = "คำอธิบายที่ยาวกว่าชื่อของทั้งสองช่องข้างหน้า และเขียนต่อไปอีกหลายคำจนครบสองบรรทัดของช่อง"
    held = {}
    for mark in ("", "`"):
        row = "| " + mark + "DOC-2026-0001" + mark + " | " + mark + "customer_account" + mark + " | " + text + " |\n"
        result, out = build(tmp_path, "| รหัส | ชื่อ | คำอธิบาย |\n|---|---|---|\n" + row, **dict(b.DEFAULTS, table_widths="auto"))
        assert result["ok"] and result["warnings"] == [], result["warnings"]
        held[mark] = [column - wr.CELL_MARGIN_TWIPS for column in _grid(out)]
    assert held["`"][0] >= _asked(13 * 550) > held[""][0] and held["`"][1] >= _asked(16 * 550) > held[""][1], held
    # and under equal widths the column is named: a quarter of the page holds the name as text and not as code
    for mark, warnings in (("", 0), ("`", 1)):
        result, _ = build(tmp_path, "| ชื่อ | ก | ข | ค |\n|---|---|---|---|\n| " + mark + "customer_account" + mark + " | x | y | z |\n")
        assert len(result["warnings"]) == warnings, (mark, result["warnings"])
    for word, milli in CODE_MEASURED:
        assert wr.widest_word(_cell(word), 32)[0] == _asked(milli), word


# Words as Markdown, and the twips each took on a page at 16 pt: read from the PDF LibreOffice 26.8
# made with TH Sarabun New and Consolas (2026-12-25)
WORDS_DRAWN = [
    ("2026-12-10", 1064), ("10/12/2569", 1097), ("๑๐/๑๒/๒๕๖๙", 1320), ("DOC-2026-0001", 1487), ("customer_account", 1792),
    ("user@example.org", 1757), ("**ลำดับที่**", 647), ("**งบประมาณ**", 1025), ("**ผู้รับผิดชอบ**", 1043), ("`customer_account`", 2810),
]


def test_a_column_asks_for_more_room_than_its_word_measures(tmp_path):
    """Seven columns whose words added up to the width of the page, by the measure, broke four of
    them — `2026-12-` with `10` under it — and the build said nothing. A class is a mean, and a
    word of its wider letters is wider; the header row is bold; and a cell has to give a word a few
    twips more than it is drawn in. A column asks for a tenth more than its word measures (outside
    review, 2026-12-25)."""
    tight = ("| ลำดับที่ | วันที่ | รหัส | งบประมาณ | ผู้รับผิดชอบ | สถานะ | ปี |\n|---|---|---|---|---|---|---|\n"
             "| 1 | 2026-12-10 | DOC-2026-0001 | 1,234,567.89 | นายตัวอย่าง ทดสอบ | ดำเนินการ | 2569 |\n")
    for size, held in ((None, False), (14, True)):
        result, _ = build(tmp_path, tight, **dict(b.DEFAULTS, table_widths="auto", table_size=size))
        assert result["ok"] and (result["warnings"] == []) == held, (size, result["warnings"])
    for word, drawn in WORDS_DRAWN:
        assert wr.widest_word(_cell(word), 32)[0] >= drawn + 4, word  # with less, LibreOffice broke some


# A register of seven columns, as a user writes one: the table the record of 2026-12-12 measured
# (docs/evidence/2026-12-12-model-equivalence-on-the-tables-reference.md). And a code longer than
# the sixteen characters a column holds. tests/test_js_parity.py reads both too.
REGISTER = """| รหัสเอกสาร | วันที่รับ | ผู้ส่ง | หน่วยงาน | เรื่อง | สถานะ | หมายเหตุ |
|---|---|---|---|---|---|---|
| DOC-2026-0001 | 2026-12-08 09:15 | สมชาย ตัวอย่าง | ฝ่ายพัสดุ | ขออนุมัติจัดซื้อเครื่องพิมพ์สำหรับห้องประชุมชั้นสอง | รอพิจารณา | ต้องแนบใบเสนอราคาเพิ่มอีกหนึ่งราย |
| DOC-2026-0002 | 2026-12-09 13:40 | สมหญิง ทดสอบ | ฝ่ายบุคคล | รายงานผลการอบรมการใช้ระบบสารสนเทศประจำไตรมาส | อนุมัติแล้ว | ส่งสำเนาให้ฝ่ายแผนงาน |
| DOC-2026-0003 | 2026-12-10 06:46 | วิชัย สมมุติ | ฝ่ายอาคาร | แจ้งซ่อมเครื่องปรับอากาศห้อง 192.0.2.10 | ดำเนินการ | ช่างเข้าตรวจวันจันทร์ |
"""
LONG_CODE = """| ที่ | ผู้ส่ง | ผู้รับ | เรื่อง | เลขอ้างอิง |
|---|---|---|---|---|
| 1 | สมชาย | สมหญิง | ส่งสำเนาเอกสารให้ฝ่ายแผนงานตามที่ขอมาในเดือนก่อน | A1B2C3D4E5F6G7H8I9J0K1L2 |
"""


def test_a_warning_on_widths_promises_nothing_the_next_build_may_not_give(tmp_path):
    """Under `equal` the build said that `--table-widths auto` "gives the column its width". On the
    register the release's own record measured, `auto` then said that the columns cannot all hold
    their words; on a code of 24 characters it said nothing, and the code broke all the same. The
    warning says what `auto` does and what helps where that is not enough, and both warnings say
    "may": a width is measured by the class of a character, not drawn (outside review, 2026-12-25)."""
    then = ("line 1: the table's 7 columns may not all hold their longest word at this width; column 1, whose longest word is 13"
            " characters long, falls shortest of it, and an application then breaks inside the word; a smaller --table-size,"
            " --landscape or fewer columns help")
    for table, column, length, auto in ((REGISTER, 1, 13, [then]), (LONG_CODE, 5, 24, [])):
        result, _ = build(tmp_path, table)
        assert [w["message"] for w in result["warnings"]] == [
            f"line 1: column {column} of the table may be narrower than its longest word, {length} characters long, which an"
            " application then breaks inside the word; --table-widths auto shares the page by what each column needs; a smaller"
            " --table-size, --landscape or fewer columns help where that is not enough"], result["warnings"]
        result, _ = build(tmp_path, table, **dict(b.DEFAULTS, table_widths="auto"))
        assert [w["message"] for w in result["warnings"]] == auto, result["warnings"]


# Tables whose first column is not the one that matters: seven columns the page has too little for,
# the fifth asking the most; and two columns of seven short of their word, the sixth by more.
# tests/test_js_parity.py reads both too.
OVERFULL = ("| ผู้รับผิดชอบ | ผู้รับผิดชอบ | ผู้รับผิดชอบ | ผู้รับผิดชอบ | 1234567890123456 | ผู้รับผิดชอบ | ผู้รับผิดชอบ |\n"
            "|---|---|---|---|---|---|---|\n| ก | ข | ค | ง | จ | ฉ | ช |\n")
TWO_SHORT = "| ก | 2026-12-10 | ข | ค | ง | 1234567890123456 | จ |\n|---|---|---|---|---|---|---|\n| 1 | 2 | 3 | 4 | 5 | 6 | 7 |\n"


def test_the_column_shortest_of_its_word_is_the_one_named(tmp_path):
    """The two warnings were held on tables whose columns are all alike or whose first is the
    short one, so column 1 was the answer of any reckoning, and a table the page has too little
    for could have been cut into equal shares: six changes to the code passed every test. The column
    named is the one furthest from what it asks, and what each asks above a quarter of an equal
    share is cut in the same proportion (outside review, 2026-12-25)."""
    width = b.PAPER["a4"][0] - 1440 - 2160
    result, out = build(tmp_path, OVERFULL, **dict(b.DEFAULTS, table_widths="auto"))
    need = [8, 8, 8, 8, 16, 8, 8]  # the letters of the longest line, the marks above and below not counted
    asks = [_asked(n * (362 if n == 16 else 406)) + wr.CELL_MARGIN_TWIPS for n in need]
    floor = width // 28
    base = [floor + (ask - floor) * (width - 7 * floor) // (sum(asks) - 7 * floor) for ask in asks]
    expected = [column + (width - sum(base)) * n // sum(need) for column, n in zip(base, need, strict=True)]
    expected[-1] += width - sum(expected)
    assert sum(asks) > width and _grid(out) == expected, _grid(out)
    assert [w["message"].split(", falls shortest")[0] for w in result["warnings"]] == [
        "line 1: the table's 7 columns may not all hold their longest word at this width; column 5, whose longest word is 16"
        " characters long"], result["warnings"]
    result, out = build(tmp_path, TWO_SHORT)
    assert _grid(out) == [width // 7] * 7
    assert [w["message"].split(", which")[0] for w in result["warnings"]] == [
        "line 1: column 6 of the table may be narrower than its longest word, 16 characters long"], result["warnings"]


# A picture with no room where it stands, `p.png` 200 pixels wide: the text, the line of each picture
# that is said to be drawn too small to see, and what else the build says, up to its first comma.
# tests/test_js_parity.py reads them too.
def _picture_table(columns: int, cell: str, rows: int = 1) -> str:
    return "ก\n\n| " + "ก |" * columns + "\n|" + "---|" * columns + "\n" + ("|" + cell * columns + "\n") * rows


NO_ROOM_FOR_A_PICTURE = [
    ("| " + " ![รูป](p.png) |" * 39 + "\n|" + "---|" * 39 + "\n", [1], []),
    (_picture_table(39, " ![รูป](p.png) |", 2), [5, 6], ["line 3: the table's 39 columns may not all hold their longest word at this width"]),
    (_picture_table(31, " ![รูป](p.png) |"), [5], ["line 3: the table's 31 columns may not all hold their longest word at this width"]),
    # ten columns, nine of them with a word too long for the page: the tenth is left its floor
    ("|" + " 1234567890123456 |" * 9 + " |\n|" + "---|" * 10 + "\n|" + " |" * 9 + " ![รูป](p.png) |\n", [3],
     ["line 1: the table's 10 columns may not all hold their longest word at this width"]),
    # a list so deep that its indent is the width of the text
    ("".join("  " * k + "- ก\n" for k in range(12)) + "\n" + "  " * 12 + "![รูป](p.png)\n", [14],
     ["--table-widths changed nothing: the document has no table"]),
    (_picture_table(30, " ![รูป](p.png) |"), [], ["line 3: the table's 30 columns may not all hold their longest word at this width"]),
]


@pytest.mark.parametrize("text,lines,others", NO_ROOM_FOR_A_PICTURE,
                         ids=["39 of pictures", "39 and two rows", "31", "10 and long words", "a deep list", "30 have room"])
def test_a_picture_with_no_room_is_said_to_be_drawn_too_small_to_see(tmp_path, text, lines, others):
    """A picture in a column no wider than its cell's margins was drawn one EMU a side, and what the
    build said was that the column's longest word, 0 characters long, may be broken inside, or
    nothing (outside review of 0.3.6). It says what became of the picture, on the picture's line, and
    names a column's word only where the column has one."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    result, out = build(tmp_path, text, **dict(b.DEFAULTS, table_widths="auto"))
    drawn = [int(cx) for cx in re.findall(r'<wp:extent cx="(\d+)"', zipfile.ZipFile(out).read("word/document.xml").decode())]
    assert (min(drawn) < 36000) == bool(lines), drawn  # a last column may take what the others' rounding left
    said = [w["message"] for w in result["warnings"]]
    assert [m for m in said if "picture" in m] == [
        f"line {line}: a picture has less than a millimetre of room beside its margin or indent, and is drawn too small to see;"
        " give it a wider column, or a place outside the table or the list" for line in lines], said
    assert [m.split(";")[0].split(", ")[0] for m in said if "picture" not in m] == others and "0 characters" not in str(said), said
    assert "0 characters" not in str(build(tmp_path, text)[0]["warnings"])


def test_the_heading_above_the_contents_is_their_title_not_an_entry(tmp_path):
    """A user's contents listed "สารบัญ" as their own first entry: the heading written above
    <!-- toc --> was a Heading1 like any other, so the build's entries and Word's update both
    collected it. It is the contents' title: drawn as Word's own TOC Heading — a level-1 heading
    at the outline level of body text — which the entries and the TOC field leave out (outside
    review, 2026-12-10)."""
    text = "**ปก**\n\n<!-- front -->\n\n# สารบัญ\n\n<!-- toc -->\n\n# คำนำ\n\nก\n\n<!-- chapters -->\n\n# บทนำ\n\nข\n"
    result, out = build(tmp_path, text)
    with zipfile.ZipFile(out) as zf:
        doc, styles = zf.read("word/document.xml").decode(), zf.read("word/styles.xml").decode()
    field = doc[doc.index("TOC "):doc.index("w:fldCharType=\"end\"")]
    entries = re.findall(r"<w:t[^>]*>([^<]*)</w:t>", field)
    assert result["ok"] and "สารบัญ" not in entries and "คำนำ" in entries and "".join(entries).count("บทนำ") == 1, entries
    assert doc.count('<w:pStyle w:val="TOCHeading"/>') == 1 and doc.index('w:val="TOCHeading"') < doc.index("TOC ")
    assert ('<w:style w:type="paragraph" w:styleId="TOCHeading"><w:name w:val="TOC Heading"/><w:basedOn w:val="Heading1"/>'
            '<w:next w:val="Normal"/><w:pPr><w:outlineLvl w:val="9"/></w:pPr></w:style>') in styles
    assert doc.count("<w:sectPr") == 4, "the front page, the preface and the chapter keep their sections"
    # a contents the flag places has no heading above it, and a heading above a list of tables
    # is a Heading1 still: a thesis lists its สารบัญตาราง in its สารบัญ
    result, out = build(tmp_path, "# สารบัญ\n\nก\n", toc=True)
    assert result["ok"] and "TOCHeading" not in zipfile.ZipFile(out).read("word/styles.xml").decode()
    lists = "<!-- front -->\n\n# สารบัญตาราง\n\n<!-- list-of-tables -->\n\n<!-- chapters -->\n\n# บทนำ\n\nTable: ก\n\n| ก |\n|---|\n| 1 |\n"
    result, out = build(tmp_path, lists)
    assert result["ok"] and "TOCHeading" not in zipfile.ZipFile(out).read("word/styles.xml").decode()


# a heading just above <!-- toc -->: the flags, the text, and what the document reads as, whoever counts
CONTENTS_TITLES = [
    # no regions, where --heading-numbers numbers every heading but the title
    (["--heading-numbers"], "# สารบัญ\n\n<!-- toc -->\n\n# บทนำ\n\n## ที่มา\n\n# วิธีการ\n",
     ["สารบัญ", "1. บทนำ", "1.1 ที่มา", "2. วิธีการ", "1. บทนำ", "1.1 ที่มา", "2. วิธีการ"]),
    (["--heading-numbers"], "# บทนำ\n\n## ที่มา\n\n### ย่อย\n\n## สารบัญ\n\n<!-- toc -->\n\n### ย่อยต่อ\n\n## วิธีการ\n",
     ["1. บทนำ", "1.1 ที่มา", "1.1.1 ย่อย", "สารบัญ", "1. บทนำ", "1.1 ที่มา", "1.1.1 ย่อย", "1.1.2 ย่อยต่อ", "1.2 วิธีการ",
      "1.1.2 ย่อยต่อ", "1.2 วิธีการ"]),
    # in the pages before the chapters, at any level: its style is a level-1 heading's at every one
    ([], "<!-- front -->\n\n# สารบัญ\n\n<!-- toc -->\n\n<!-- chapters -->\n\n# บทนำ\n\n# วิธีการ\n",
     ["สารบัญ", "บทที่ 1 บทนำ", "บทที่ 2 วิธีการ", "บทที่ 1 บทนำ", "บทที่ 2 วิธีการ"]),
    ([], "<!-- front -->\n\n## สารบัญ\n\n<!-- toc -->\n\n<!-- chapters -->\n\n# บทนำ\n\n# วิธีการ\n",
     ["สารบัญ", "บทที่ 1 บทนำ", "บทที่ 2 วิธีการ", "บทที่ 1 บทนำ", "บทที่ 2 วิธีการ"]),
    (["--heading-numbers"], "### สารบัญ\n\n<!-- front -->\n\n<!-- toc -->\n\n<!-- chapters -->\n\n# บทนำ\n\n## ที่มา\n",
     ["สารบัญ", "บทที่ 1 บทนำ", "1.1 ที่มา", "บทที่ 1 บทนำ", "1.1 ที่มา"]),
    # in the chapters and the appendices it is a chapter or an appendix, and no title
    ([], "<!-- chapters -->\n\n# บทนำ\n\n<!-- toc -->\n\n# วิธีการ\n",
     ["บทที่ 1 บทนำ", "บทที่ 1 บทนำ", "บทที่ 2 วิธีการ", "บทที่ 2 วิธีการ"]),
    (["--heading-numbers"], "<!-- appendices -->\n\n# แบบสอบถาม\n\n## ตอนที่หนึ่ง\n\n<!-- toc -->\n\n# แบบประเมิน\n",
     ["ภาคผนวก ก แบบสอบถาม", "ก.1 ตอนที่หนึ่ง", "ภาคผนวก ก แบบสอบถาม", "ก.1 ตอนที่หนึ่ง", "ภาคผนวก ข แบบประเมิน", "ภาคผนวก ข แบบประเมิน"]),
]

# a heading just above <!-- toc --> that the headings after it stand under is no title of the contents:
# without it they would be numbered from nought
HEADINGS_ABOVE_THE_CONTENTS = [
    # the document's own title, its sections one level down
    (["--heading-numbers"], "# รายงานประจำปี\n\n<!-- toc -->\n\n## บทนำ\n\n## ผล\n\n### ย่อย\n",
     ["1. รายงานประจำปี", "1. รายงานประจำปี", "1.1 บทนำ", "1.2 ผล", "1.2.1 ย่อย", "1.1 บทนำ", "1.2 ผล", "1.2.1 ย่อย"]),
    # text and a list of tables between them change nothing: it is the next heading that tells
    (["--heading-numbers"], "# รายงาน\n\n<!-- toc -->\n\nย่อหน้า\n\n<!-- list-of-tables -->\n\n## บทนำ\n\n# ภาคสอง\n",
     ["1. รายงาน", "1. รายงาน", "1.1 บทนำ", "2. ภาคสอง", "ย่อหน้า", "1.1 บทนำ", "2. ภาคสอง"]),
    # a level further down, where the headings before it hold none of its own level since the last above it
    (["--heading-numbers"], "# หนึ่ง\n\n## ก\n\n# สอง\n\n## ภาพรวม\n\n<!-- toc -->\n\n### ย่อย\n",
     ["1. หนึ่ง", "1.1 ก", "2. สอง", "2.1 ภาพรวม", "1. หนึ่ง", "1.1 ก", "2. สอง", "2.1 ภาพรวม", "2.1.1 ย่อย", "2.1.1 ย่อย"]),
    # before the chapters nothing is numbered, and it is listed; a region that begins ends the question
    (["--heading-numbers"], "<!-- front -->\n\n# รายงาน\n\n<!-- toc -->\n\n## บทสรุป\n\n<!-- chapters -->\n\n# บทนำ\n\n## ที่มา\n",
     ["รายงาน", "รายงาน", "บทสรุป", "บทที่ 1 บทนำ", "1.1 ที่มา", "บทสรุป", "บทที่ 1 บทนำ", "1.1 ที่มา"]),
]


def test_the_contents_title_takes_no_number_and_moves_none(tmp_path):
    """The heading above <!-- toc --> was known for the contents' title only once every heading had
    its number: under `--heading-numbers` it read "1. สารบัญ" and the document began at "2.". Where
    the application counts, its style is a level-1 heading's, so `## สารบัญ` before the chapters
    was drawn "บทที่ 1" and every chapter one on from its entry. The title takes no number,
    whoever counts; and a chapter that opens with the contents is a chapter, listed as one (outside
    review, 2026-12-25)."""
    for flags, text, reads in CONTENTS_TITLES:
        for counts in ([], ["--auto-numbering"]):
            opts, _, _ = b.parse_args([*flags, *counts, "in.md", "out.docx"])
            result, out = build(tmp_path, text, **opts)
            assert result["ok"] and result["findings"] == [] and result["warnings"] == [], (text, result)
            assert counted(out.read_bytes()) == reads, (counts, text)
    # with no other heading there is nothing to count: --auto-numbering says so, and moves no byte
    for text in ("# สารบัญ\n\n<!-- toc -->\n\nข้อความ\n", "<!-- front -->\n\n## สารบัญ\n\n<!-- toc -->\n\n<!-- chapters -->\n\nข้อความ\n"):
        written = build(tmp_path, text, heading_numbers=True)[1].read_bytes()
        result, out = build(tmp_path, text, heading_numbers=True, auto_numbering=True)
        assert out.read_bytes() == written, text
        assert result["warnings"][0]["message"].startswith("--auto-numbering changed nothing: "), result["warnings"]


def test_a_heading_the_next_ones_stand_under_is_no_title_of_the_contents(tmp_path):
    """`# รายงานประจำปี`, `<!-- toc -->` and then `##` headings is a document's title above its
    contents. It was taken for the contents' own title, so `--heading-numbers` wrote 0.1 and 0.2 and
    the title was in neither the outline nor the contents (review of 0.3.6, B-01)."""
    for flags, text, reads in HEADINGS_ABOVE_THE_CONTENTS:
        for counts in ([], ["--auto-numbering"]):
            opts, _, _ = b.parse_args([*flags, *counts, "in.md", "out.docx"])
            result, out = build(tmp_path, text, **opts)
            assert result["ok"] and result["findings"] == [] and result["warnings"] == [], (text, result)
            assert counted(out.read_bytes()) == reads, (counts, text)
            assert "TOCHeading" not in zipfile.ZipFile(out).read("word/document.xml").decode()


# the contents' title is in no outline: it neither skips a level nor hides that another heading does
LEVELS_AROUND_THE_CONTENTS = [
    ("# ก\n\n### สารบัญ\n\n<!-- toc -->\n\n## ข\n", []),
    ("# ก\n\n#### สารบัญ\n\n<!-- toc -->\n\n### ข\n", ["line 7: a heading of level 3 follows one of level 1"]),
    ("# ก\n\n## ข\n\n## สารบัญ\n\n<!-- toc -->\n\n#### ค\n", ["line 9: a heading of level 4 follows one of level 2"]),
    ("# ก\n\n# สารบัญ\n\n<!-- toc -->\n\n## ข\n", []),
]


def test_the_contents_title_is_no_level_of_the_outline(tmp_path):
    """The warning of a level skipped counted the contents' title, which the outline leaves out: it
    named a title that skips nothing, and passed over the heading after it that does (review of
    0.3.6, B-02)."""
    for text, said in LEVELS_AROUND_THE_CONTENTS:
        warnings = [w["message"] for w in build(tmp_path, text)[0]["warnings"]]
        assert [w.split(";")[0] for w in warnings] == said, text


def test_page_numbers_go_where_the_flag_places_them(tmp_path):
    cases = (
        (["--page-numbers"], "top-right", "header", "hdr", "right"),
        (["--page-numbers", "top-center"], "top-center", "header", "hdr", "center"),
        (["--page-numbers=bottom-center"], "bottom-center", "footer", "ftr", "center"),
    )
    for flags, where, kind, tag, jc in cases:
        opts, positional, _ = b.parse_args(flags + ["in.md", "out.docx"])
        assert opts["page_numbers"] == where and positional == ["in.md", "out.docx"]
        result, out = build(tmp_path, "ก", **opts)
        assert result["ok"] and result["settings"]["page_numbers"] == where
        with zipfile.ZipFile(out) as zf:
            names = zf.namelist()
            part = zf.read(f"word/{kind}1.xml").decode()
            doc, types, rels = (zf.read(n).decode() for n in ("word/document.xml", "[Content_Types].xml", "word/_rels/document.xml.rels"))
        other = {"header": "footer", "footer": "header"}[kind]
        assert f"word/{other}1.xml" not in names and f"{other}Reference" not in doc
        assert part.startswith(wr.XML + f"<w:{tag} ") and part.endswith(f"</w:{tag}>") and f'<w:jc w:val="{jc}"/>' in part and " PAGE " in part
        assert f'<w:{kind}Reference w:type="default"' in doc and f"wordprocessingml.{kind}+xml" in types and f'Target="{kind}1.xml"' in rels
    # a following argument is a position only when it names one
    opts, positional, _ = b.parse_args(["--page-numbers", "in.md", "out.docx"])
    assert opts["page_numbers"] == "top-right" and positional == ["in.md", "out.docx"]
    for bad in (["--page-numbers=bottom"], ["--page-numbers="], ["--page-numbers=Top-Center"]):
        with pytest.raises(b.BuildError, match="top-right, top-center or bottom-center"):
            b.parse_args(bad + ["in.md", "out.docx"])


def _heading_style(styles: str, n: int) -> str:
    return styles.split(f'w:styleId="Heading{n}"', 1)[1].split("</w:style>", 1)[0]


def test_front_matter_heading_styles_become_the_word_heading_styles(tmp_path):
    """ADR 0020: heading-1 … heading-6 carry CSS-like properties into Heading 1–6."""
    text = (
        "---\n"
        "title: รายงาน\n"
        'heading-1: font-family: "TH SarabunPSK"; font-size: 20.5pt; color: #1f4e79; font-weight: normal; font-style: italic; '
        "text-align: center; page-break-before: always\n"
        "heading-2: text-decoration: underline double line-through; margin-left: 1.27cm; text-indent: -0.25in; "
        "margin-top: 18pt; margin-bottom: 0; line-height: 1.5\n"
        "heading-3: text-decoration: wavy underline; text-indent: 0.5in; text-align: thai-distribute\n"
        "---\n\n# บทที่ 1\n\n## ส่วน\n\n### ย่อย\n\n#### ไม่ได้ตั้ง\n"
    )
    # the application counts here, so the style's own paragraph properties carry the list (ADR 0036)
    result, out = build(tmp_path, text, heading_numbers=True, auto_numbering=True)
    styles = zipfile.ZipFile(out).read("word/styles.xml").decode()
    doc = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert result["ok"] and result["findings"] == [] and result["warnings"] == []
    assert "heading-1" not in doc and "SarabunPSK" not in doc, "front matter never enters the body"
    h1, h2, h3 = (_heading_style(styles, n) for n in (1, 2, 3))
    assert ('<w:pPr><w:keepNext/><w:keepLines/><w:pageBreakBefore/><w:numPr><w:ilvl w:val="0"/><w:numId w:val="2"/></w:numPr>'
            '<w:spacing w:before="240" w:after="80"/><w:jc w:val="center"/><w:outlineLvl w:val="0"/></w:pPr>') in h1
    assert ('<w:rPr><w:rFonts w:ascii="TH SarabunPSK" w:hAnsi="TH SarabunPSK" w:cs="TH SarabunPSK" w:eastAsia="TH SarabunPSK"/>'
            '<w:i/><w:iCs/><w:color w:val="1F4E79"/><w:sz w:val="41"/><w:szCs w:val="41"/></w:rPr>') in h1, "normal weight drops the built-in bold"
    assert ('<w:spacing w:before="360" w:after="0" w:line="360" w:lineRule="auto"/><w:ind w:left="720" w:hanging="360"/><w:jc w:val="left"/>') in h2
    assert '<w:rPr><w:b/><w:bCs/><w:strike/><w:sz w:val="36"/><w:szCs w:val="36"/><w:u w:val="double"/></w:rPr>' in h2
    assert '<w:ind w:firstLine="720"/><w:jc w:val="thaiDistribute"/>' in h3 and '<w:u w:val="wave"/></w:rPr>' in h3
    # a level the front matter leaves alone keeps exactly the built-in style
    _, plain = build(tmp_path, "#### ไม่ได้ตั้ง\n", heading_numbers=True, auto_numbering=True)
    assert _heading_style(styles, 4) == _heading_style(zipfile.ZipFile(plain).read("word/styles.xml").decode(), 4)


def test_front_matter_heading_styles_refuse_what_they_do_not_know_and_warn_on_near_misses(tmp_path):
    for front, line, message in (
        ("heading-1: colour: #FF0000", 2, "unknown property 'colour'"),
        ("title: x\nheading-2: color: red", 3, "heading-2: color takes #RRGGBB"),
        ("heading-1: font-size: 20", 2, "takes points"),
        ("heading-1: margin-left: -1in", 2, "not negative"),
        ("heading-1: text-indent: 10.5in", 2, "at most 10in"),
        ("heading-1: bold", 2, "not a property: value pair"),
        ('heading-1: font-family: "TH; Sarabun', 2, "double quote is not closed"),
        ("heading-1: text-decoration: double line-through", 2, "takes none, or underline"),
        ("heading-1: text-decoration: underline underline", 2, "takes none, or underline"),
        ("heading-1: font-weight: Bold", 2, "takes bold or normal"),
    ):
        result, out = build(tmp_path, "---\n" + front + "\n---\n\n# ก\n")
        assert result.get("line") == line and message in result["error"], (front, result)
        assert not out.exists()
    result, _ = build(tmp_path, "---\nheading1: font-size: 20pt\nh2: color: #000000\nheading-7: x\nauthor: ก\n---\n\n# ก\n")
    assert result["ok"] and [w["message"] for w in result["warnings"]] == [
        f"line {n}: front matter key '{k}' is not used; heading styles are heading-1 to heading-6"
        for n, k in ((2, "heading1"), (3, "h2"), (4, "heading-7"))
    ]
    result, _ = build(tmp_path, "---\nheading-1: font-family: Papyrus\n---\n\n# ก\n")
    assert result["ok"] and [w["code"] for w in result["warnings"]] == ["font"], "a font with no Thai glyphs warns, as --font does"


THESIS = """ปก

<!-- front -->

# บทคัดย่อ

ย่อ

# สารบัญ

<!-- toc -->

<!-- list-of-tables -->

<!-- chapters -->

# บทนำ

## ที่มา

Table: สาเหตุ

| ก | ข |
|---|---|
| 1 | 2 |

![ผังงาน](p.png)

Figure: ขั้นตอน

# ทฤษฎี

Table: รูปแบบ

| ก | ข |
|---|---|
| 1 | 2 |

<!-- back -->

# ภาคผนวก ก

Table: ข้อมูล

| ก | ข |
|---|---|
| 1 | 2 |
"""


def _sections(doc: str) -> list[str]:
    return re.findall(r"<w:sectPr>.*?</w:sectPr>", doc)


def test_regions_make_a_section_of_every_chapter_and_page_before_and_after(tmp_path):
    """ADR 0021: the cover, each # in front, chapters and back, each a next-page section;
    front pages count ก ข ค from ก, the chapters from 1 on through the back."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    opts, _, _ = b.parse_args(["--page-numbers", "bottom-center", "--heading-numbers", "in.md", "out.docx"])
    result, out = build(tmp_path, THESIS, **opts)
    with zipfile.ZipFile(out) as zf:
        doc, styles, numbering, settings = (zf.read(f"word/{n}.xml").decode() for n in ("document", "styles", "numbering", "settings"))
        names = zf.namelist()
        parts = {n: zf.read(n) for n in names}
    assert result["ok"] and result["findings"] == [] and result["warnings"] == [], result
    sections = _sections(doc)
    assert len(sections) == 6  # cover, บทคัดย่อ, สารบัญ, บทนำ, ทฤษฎี, ภาคผนวก ก
    assert doc.count("<w:sectPr>") == 6 and doc.endswith(sections[-1] + "</w:body></w:document>")
    numbering_of = [re.search(r"<w:pgNumType[^>]*/>", s).group(0) if "pgNumType" in s else "" for s in sections]
    assert numbering_of == ["", '<w:pgNumType w:fmt="thaiLetters" w:start="1"/>', '<w:pgNumType w:fmt="thaiLetters"/>',
                            '<w:pgNumType w:fmt="decimal" w:start="1"/>', '<w:pgNumType w:fmt="decimal"/>', '<w:pgNumType w:fmt="decimal"/>']
    assert 'r:id="rId3"' in sections[0] and all('<w:footerReference w:type="default" r:id="rId2"/>' in s for s in sections[1:])
    assert "word/footer2.xml" in names and "PAGE" not in zipfile.ZipFile(out).read("word/footer2.xml").decode(), "the cover's footer has no number"
    # a section closes inside its last paragraph, never in an empty paragraph of its own
    assert doc.count("</w:sectPr></w:pPr>") == 5
    assert '<w:p><w:pPr><w:sectPr>' + sections[0][len("<w:sectPr>"):] + '</w:pPr><w:r>' in doc, "the cover closes in its own text"
    # chapters: "บทที่ n" on #, n.n on ##, written as the heading's own text; headings
    # outside the chapters carry no number at all (ADR 0036)
    # regions put the whole document on the build's own numbers, since a caption inside
    # chapters is the one number no application but Word gets right (ADR 0036)
    assert set(re.findall(r'w:numFmt w:val="(\w+)"', numbering)) == {"bullet"}
    said = fi.docx_text(parts, 0)
    assert "บทที่ 1 บทนำ" in said and "บทคัดย่อ" in said and "สารบัญ" in said
    # directives become fields, and Word is asked to fill them in
    # a list of tables collects a caption style, not the SEQ fields a caption stopped carrying
    assert ' TOC \\o "1-3" \\h \\z \\u ' in doc and ' TOC \\h \\z \\t "Table Caption,1" ' in doc
    assert '<w:updateFields w:val="true"/>' in settings and '<w:pStyle w:val="TableCaption"/>' in doc
    assert 'w:styleId="Caption"' in styles and 'w:styleId="TableofFigures"' in styles and 'w:styleId="TOC1"' in styles
    # captions: chapter-number-seq inside the chapters, restarting at every #, plain in the back
    parts = {n: zipfile.ZipFile(out).read(n) for n in names}
    text = fi.docx_text(parts, 0)
    captions = [t for t in text if t.startswith(("ตารางที่", "รูปที่"))]
    assert captions == ["ตารางที่ 1-1 สาเหตุ", "ตารางที่ 2-1 รูปแบบ", "ตารางที่ 1 ข้อมูล",  # the list of tables holds them
                        "ตารางที่ 1-1 สาเหตุ", "รูปที่ 1-1 ขั้นตอน", "ตารางที่ 2-1 รูปแบบ", "ตารางที่ 1 ข้อมูล"]
    # ADR 0027: the lists carry their entries, so an application that never updates a field shows them
        # the entry carries the sub-heading's number too: the build writes it, so it knows it
    # the heading above <!-- toc --> is the contents' title, not an entry (V35-13)
    assert text[4:9] == ["บทคัดย่อ", "บทที่ 1 บทนำ", "1.1 ที่มา", "บทที่ 2 ทฤษฎี", "ภาคผนวก ก"], text[:12]
    assert doc.count('<w:pStyle w:val="TOC1"/>') == 7 and doc.count('<w:pStyle w:val="TOC2"/>') == 1
    assert '<w:fldChar w:fldCharType="separate"/></w:r><w:r><w:rPr>' + wr.CS + '</w:rPr><w:t xml:space="preserve">บทคัดย่อ</w:t>' in doc
    # the number is the build's own text: a STYLEREF gave the chapter's title in LibreOffice
    # and a SEQ gave a Thai letter that never restarted (ADR 0036)
    assert "STYLEREF" not in doc and "SEQ " not in doc
    assert '<w:pPr><w:pStyle w:val="TableCaption"/><w:keepNext/></w:pPr>' in doc, "a table caption stays with its table"
    assert '<w:pPr><w:keepNext/></w:pPr><w:r><w:drawing>' in doc, "an image stays with its caption"
    assert '<w:pPr><w:pStyle w:val="FigureCaption"/><w:jc w:val="center"/><w:sectPr>' in doc, "the figure's caption ends chapter 1"


def test_a_section_never_closes_in_a_paragraph_a_field_holds(tmp_path):
    """A region that ends in a list of contents, tables or figures closes its section in a
    paragraph of its own after the list. Updating a field rewrites every paragraph between its
    begin and its end, and a section break sitting on one of them goes with it — Word on the web
    loses the whole region (evidence 2026-09-20)."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    result, out = build(tmp_path, THESIS)
    assert result["ok"], result
    with zipfile.ZipFile(out) as zf:
        doc = zf.read("word/document.xml").decode()
    depth, inside = 0, 0
    for m in re.finditer(r'<w:fldChar w:fldCharType="(begin|end)"/>|<w:sectPr>', doc):
        if m.group(1) == "begin":
            depth += 1
        elif m.group(1) == "end":
            depth -= 1
        elif depth:
            inside += 1
    assert inside == 0, "a section break inside a field is one Word may take away when it updates it"
    # the สารบัญ region ends in <!-- list-of-tables -->: its break is on an empty paragraph after it
    tables = doc.index(' TOC \\h \\z \\t "Table Caption,1" ')
    closing = doc.index('<w:fldChar w:fldCharType="end"/>', tables)
    after = doc[closing:]
    assert after.index("<w:sectPr>") > after.index("</w:p><w:p><w:pPr>"), "the break comes after the field's last paragraph"
    assert "</w:p><w:p><w:pPr><w:sectPr>" in after, "and it is that paragraph's only property"


APPENDICES = """<!-- front -->

# บทคัดย่อ

<!-- chapters -->

# บทนำ

<!-- back -->

# บรรณานุกรม

<!-- appendices -->

# แบบสอบถาม

## ส่วนที่ 1

Table: ผู้ตอบ

| ก |
|---|
| 1 |

# ข้อมูลดิบ

Table: ชุดที่ 1

| ก |
|---|
| 1 |

<!-- back -->

# ประวัติผู้เขียน
"""


def test_appendices_are_lettered_and_front_pages_take_the_chosen_numbers(tmp_path):
    cases = (
        ([], "thaiLetters", "thaiLetters", "ภาคผนวก", ["ภาคผนวก ก แบบสอบถาม", "ภาคผนวก ข ข้อมูลดิบ"],
         ["ตารางที่ ก-1 ผู้ตอบ", "ตารางที่ ข-1 ชุดที่ 1"]),
        (["--front-page-numbers", "lower-roman", "--appendix-numbers", "upper-letters", "--appendix-label", "Appendix"],
         "lowerRoman", "upperLetter", "Appendix", ["Appendix A แบบสอบถาม", "Appendix B ข้อมูลดิบ"],
         ["ตารางที่ A-1 ผู้ตอบ", "ตารางที่ B-1 ชุดที่ 1"]),
        (["--front-page-numbers=upper-roman", "--appendix-numbers", "upper-roman"], "upperRoman", "upperRoman", "ภาคผนวก",
         ["ภาคผนวก I แบบสอบถาม", "ภาคผนวก II ข้อมูลดิบ"], ["ตารางที่ I-1 ผู้ตอบ", "ตารางที่ II-1 ชุดที่ 1"]),
        (["--front-page-numbers", "decimal", "--appendix-numbers", "decimal", "--thai-digits"], "thaiNumbers", "thaiNumbers", "ภาคผนวก",
         ["ภาคผนวก ๑ แบบสอบถาม", "ภาคผนวก ๒ ข้อมูลดิบ"], ["ตารางที่ ๑-๑ ผู้ตอบ", "ตารางที่ ๒-๑ ชุดที่ 1"]),
    )
    for flags, front, appendix_fmt, label, appendix_headings, captions in cases:
        opts, _, _ = b.parse_args(flags + ["--heading-numbers", "in.md", "out.docx"])
        result, out = build(tmp_path, APPENDICES, **opts)
        with zipfile.ZipFile(out) as zf:
            parts = {n: zf.read(n) for n in zf.namelist()}
        doc, numbering = parts["word/document.xml"].decode(), parts["word/numbering.xml"].decode()
        assert result["ok"] and result["findings"] == [] and result["warnings"] == [], result
        assert re.findall(r"<w:pgNumType[^>]*/>", doc)[0] == f'<w:pgNumType w:fmt="{front}" w:start="1"/>'
        assert len(_sections(doc)) == 6  # บทคัดย่อ, บทนำ, บรรณานุกรม, แบบสอบถาม, ข้อมูลดิบ, ประวัติผู้เขียน
        said = fi.docx_text(parts, 0)
        # every one of these documents has regions, so its numbers are the build's own text
        assert 'abstractNumId="3"' not in numbering and appendix_fmt
        assert [t for t in said if t.startswith(label + " ")] == appendix_headings
        assert "บทคัดย่อ" in said and "บรรณานุกรม" in said and "ประวัติผู้เขียน" in said
        assert [t for t in fi.docx_text(parts, 0) if t.startswith("ตารางที่")] == captions
    assert lo.number_text(27, "upper-letters", False) == "AA" and lo.number_text(3, "thai-letters", False) == "ค"
    assert lo.number_text(14, "upper-roman", False) == "XIV"
    for text, line, message in (
        ("<!-- front -->\n\n# ก\n\n<!-- appendices -->\n\n# ข\n\n<!-- chapters -->\n", 9, "the regions go front, chapters, back, appendices, back"),
        ("<!-- back -->\n\n# ก\n\n<!-- back -->\n", 5, "a second <!-- back --> comes only after <!-- appendices -->"),
        ("<!-- appendices -->\n\n# ก\n\n<!-- back -->\n\n# ข\n\n<!-- back -->\n", 9, "given twice"),
    ):
        result, _ = build(tmp_path, text)
        assert result.get("line") == line and message in result["error"], result
    for bad, message in ((["--front-page-numbers", "thai"], "--front-page-numbers takes thai-letters, lower-roman, upper-roman, decimal"),
                         (["--appendix-numbers", "lower-letters"], "--appendix-numbers takes thai-letters, upper-letters, decimal, upper-roman")):
        with pytest.raises(b.BuildError, match=message):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_comments_and_captions_meant_but_not_taken_are_warned_about_never_dropped_silently(tmp_path):
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    text = (
        "<!-- chapter -->\n\n<!-- Chapters -->\n\n<!-- list of figures -->\n\n<!-- appendix -->\n\n"
        "<!-- todo -->\n\n<!-- note: ตรวจอีกครั้ง -->\n\n"  # ordinary comments stay quiet
        "- รายการ\n\n  <!-- toc -->\n\n"
        "![ผังงาน](p.png)\nFigure: ติดกัน\n\n"
        "| ก | ข |\n|---|---|\n| 1 | 2 |\nTable: ต่อท้าย\n"
    )
    result, out = build(tmp_path, text)
    doc = zipfile.ZipFile(out).read("word/document.xml").decode()
    assert result["ok"] and [w["message"] for w in result["warnings"]] == [
        "line 1: <!-- chapter --> is read as a comment; the comment that works is <!-- chapters -->",
        "line 3: <!-- Chapters --> is read as a comment; the comment that works is <!-- chapters -->",
        "line 5: <!-- list of figures --> is read as a comment; the comment that works is <!-- list-of-figures -->",
        "line 7: <!-- appendix --> is read as a comment; the comment that works is <!-- appendices -->",
        "line 15: <!-- toc --> works only at the top level, not inside a list, quotation or footnote; read as a comment",
        "line 17: 'Figure:' shares a paragraph with the image above it; leave a blank line between them to make a caption",
        "line 20: the table's last row starts with 'Table:'; a caption goes before the table, on its own line",
    ]
    assert len(_sections(doc)) == 1 and "TOC" not in doc and "Caption" not in doc, "warned about, and still read as written"


def test_without_region_comments_captions_count_through_the_document_and_nothing_else_changes(tmp_path):
    text = "Table: หนึ่ง\n\n| ก |\n|---|\n| 1 |\n\n# บท\n\nTable: **สอง** ต่อ\n\n| ก |\n|---|\n| 1 |\n"
    opts, _, _ = b.parse_args(["--thai-digits", "--table-label", "Table", "in.md", "out.docx"])
    result, out = build(tmp_path, text, **opts)
    doc = zipfile.ZipFile(out).read("word/document.xml").decode()
    parts = {n: zipfile.ZipFile(out).read(n) for n in zipfile.ZipFile(out).namelist()}
    assert result["ok"] and result["findings"] == [] and len(_sections(doc)) == 1 and "numId" not in doc
    assert [t for t in fi.docx_text(parts, 0) if t.startswith("Table")] == ["Table ๑ หนึ่ง", "Table ๒ สอง ต่อ"]
    # the number is the build's own text, not a field another application would recompute (ADR 0036)
    assert "SEQ" not in doc and "STYLEREF" not in doc
    # the goldens hold that a document with none of this keeps its bytes


def test_asked_to_count_a_caption_is_the_fields_word_s_own_insert_caption_writes(tmp_path):
    """ADR 0036: with `--auto-numbering` a caption's number is a STYLEREF for the chapter and a
    SEQ that starts again at each one — in Thai digits when those are asked for — with the
    results the build knows written in, so the text reads the same before any field is updated."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    text = ("Table: ก่อนบท\n\n| ก |\n|---|\n| 1 |\n\n<!-- chapters -->\n\n# หนึ่ง\n\n# สอง\n\n"
            "Table: **ตาราง** ในบท\n\n| ก |\n|---|\n| 1 |\n\n![ผัง](p.png)\n\nFigure: `รูป`\n\n"
            "<!-- appendices -->\n\n# ผนวก\n\nTable: ท้าย\n\n| ก |\n|---|\n| 1 |\n\n<!-- list-of-tables -->\n")
    for digits, fmt, captions in (
            ([], "ARABIC", ["ตารางที่ 1 ก่อนบท", "ตารางที่ 2-1 ตาราง ในบท", "รูปที่ 2-1 รูป", "ตารางที่ ก-1 ท้าย"]),
            (["--thai-digits"], "ThaiArabic", ["ตารางที่ ๑ ก่อนบท", "ตารางที่ ๒-๑ ตาราง ในบท", "รูปที่ ๒-๑ รูป", "ตารางที่ ก-๑ ท้าย"])):
        opts, _, allow = b.parse_args([*digits, "--auto-numbering", "--allow-dir", str(tmp_path), "in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        with zipfile.ZipFile(out) as zf:
            doc = zf.read("word/document.xml").decode()
            said = fi.docx_text({n: zf.read(n) for n in zf.namelist()}, 0)
        assert result["ok"] and result["findings"] == [] and result["warnings"] == [], result
        fields = re.findall(r"<w:instrText[^>]*> ((?:SEQ|STYLEREF)[^<]*) </w:instrText>", doc)
        # the counter is named after the label, as Word's own Insert Caption names it
        assert fields == [
            "SEQ ตารางที่ \\* " + fmt + " \\s 1",  # before the chapters: no chapter number, the restart all the same
            "STYLEREF 1 \\s", "SEQ ตารางที่ \\* " + fmt + " \\s 1",
            "STYLEREF 1 \\s", "SEQ รูปที่ \\* " + fmt + " \\s 1",
            "STYLEREF 1 \\s", "SEQ ตารางที่ \\* " + fmt + " \\s 1",
        ]
        # and settings.xml carries the label itself, with the format, chapter number and side
        with zipfile.ZipFile(out) as zf:
            settings = zf.read("word/settings.xml").decode()
        assert ('<w:captions><w:caption w:name="ตารางที่" w:pos="above" w:chapNum="1" w:heading="0" w:noLabel="0" w:numFmt="'
                + ("thaiNumbers" if digits else "decimal") + '" w:sep="hyphen"/>'
                '<w:caption w:name="รูปที่" w:pos="below" w:chapNum="1" w:heading="0" w:noLabel="0" w:numFmt="'
                + ("thaiNumbers" if digits else "decimal") + '" w:sep="hyphen"/></w:captions>') in settings, settings[-400:]
        assert [t for t in said if t.startswith(("ตารางที่", "รูปที่"))][:4] == captions, "the results are written in"
        # where the application counts, the list collects the *counter*, not the caption style:
        # a caption the reader inserts with References -> Insert Caption, or pastes from another,
        # carries the same SEQ and joins the list. Collecting by style never took either of them,
        # however many times the fields were updated (2026-09-23, Word 365 for Windows).
        assert 'TOC \\h \\z \\c "ตารางที่"' in doc and '\\t "Table Caption,1"' not in doc
    # without regions there is no chapter and no restart: the field every application counts alike
    opts, _, _ = b.parse_args(["--auto-numbering", "--table-label", "Table", "in.md", "out.docx"])
    _, out = build(tmp_path, "Table: หนึ่ง\n\n| ก |\n|---|\n| 1 |\n", **opts)
    with zipfile.ZipFile(out) as zf:
        doc, settings = (zf.read(f"word/{n}.xml").decode() for n in ("document", "settings"))
    assert "> SEQ Table \\* ARABIC <" in doc and "STYLEREF" not in doc
    # no regions, so the label carries no chapter number, and only the kind the document holds
    assert '<w:captions><w:caption w:name="Table" w:pos="above" w:chapNum="0"' in settings and "figure" not in settings.lower()
    # where the build writes the numbers there is no label to offer: a caption inserted beside
    # them would count on its own (ADR 0036)
    _, plain = build(tmp_path, "Table: หนึ่ง\n\n| ก |\n|---|\n| 1 |\n")
    assert "captions" not in zipfile.ZipFile(plain).read("word/settings.xml").decode()
    # a caption that opens with something other than text — here a hard break — keeps a space of
    # its own after the number, whoever counts, and the text still matches the Markdown
    for counted in (True, False):
        result, out = build(tmp_path, "Table:\\\nขึ้นบรรทัดใหม่\n\n| ก |\n|---|\n| 1 |\n", auto_numbering=counted)
        doc = zipfile.ZipFile(out).read("word/document.xml").decode()
        assert result["ok"] and result["findings"] == [] and ("SEQ ตารางที่" in doc) is counted
        # the break holds no text, so it is not complex script and carries no properties (ADR 0039)
        assert re.search(r'<w:t xml:space="preserve"> </w:t></w:r><w:r>(?:<w:rPr>(?:(?!</w:rPr>).)*</w:rPr>)?<w:br/>', doc), "a space, then the break"


def test_the_package_carries_a_theme_naming_the_document_s_own_font(tmp_path):
    """A package with no theme leaves Word to resolve `+Body` against its own built-in one, and
    everything Word makes afterwards — a table it inserts, the `Caption` style it creates — comes
    out in that theme's Latin font rather than the document's (ADR 0027: generated matter carries
    what an application would otherwise supply). Nothing in the document refers to it: the styles
    name their fonts outright, so the theme changes no run the build writes."""
    for font in ("TH Sarabun New", "Sarabun"):
        _, out = build(tmp_path, "ข้อความ ปนกับ English\n", font=font)
        with zipfile.ZipFile(out) as zf:
            theme = zf.read("word/theme/theme1.xml").decode()
            types = zf.read("[Content_Types].xml").decode()
            rels = zf.read("word/_rels/document.xml.rels").decode()
            document = zf.read("word/document.xml").decode()
        faces = "".join(f'<a:{tag} typeface="{font}"/>' for tag in ("latin", "ea", "cs"))
        assert "<a:majorFont>" + faces + "</a:majorFont><a:minorFont>" + faces + "</a:minorFont>" in theme
        assert '<Override PartName="/word/theme/theme1.xml" ContentType="application/vnd.openxmlformats-officedocument.theme+xml"/>' in types
        assert wr.REL + 'theme" Target="theme/theme1.xml"' in rels
        # the format asks for a colour scheme and three of each format entry (three fills, three
        # lines each carrying a fill of its own, three effects, three background fills)
        for tag in ("dk1", "lt1", "dk2", "lt2", "accent1", "accent6", "hlink", "folHlink"):
            assert "<a:" + tag + ">" in theme, tag
        for tag, n in (("a:solidFill", 9), ("a:ln ", 3), ("a:effectStyle>", 3)):
            assert theme.count("<" + tag) == n, tag
        # and no run, style or numbering level asks for a theme font
        assert "Theme" not in document


def test_asked_to_count_changes_the_numbering_and_nothing_else(tmp_path):
    """ADR 0036 made the written number the default and left the application's own numbering as
    the path it always was. The two builds of one file differ in the parts that carry numbers and
    in no other: the switch moves who counts, not how the document is laid out."""
    for name in ("pixel.png", "figure.png"):
        if (FIXTURES / name).exists():
            shutil.copy(FIXTURES / name, tmp_path / name)
    text = (FIXTURES / "sample.md").read_text(encoding="utf-8")
    default, counted = (build(tmp_path, text, **opts)[1].read_bytes() for opts in ({}, {"auto_numbering": True}))
    with zipfile.ZipFile(io.BytesIO(default)) as a, zipfile.ZipFile(io.BytesIO(counted)) as b_:
        assert a.namelist() == b_.namelist()
        assert [n for n in a.namelist() if a.read(n) != b_.read(n)] == ["word/document.xml", "word/numbering.xml"]


def test_region_comments_and_captions_refuse_or_warn_with_their_line(tmp_path):
    for text, line, message in (
        ("<!-- chapters -->\n\n# ก\n\n<!-- front -->\n\n# ข\n", 5, "the regions go front, chapters, back"),
        ("<!-- back -->\n\n# ก\n\n<!-- back -->\n", 5, "given twice"),
    ):
        result, _ = build(tmp_path, text)
        assert result.get("line") == line and message in result["error"], result
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    result, _ = build(tmp_path, "Table: ลอย\n\nข้อความ\n\n![ผังงาน](p.png) และข้อความ\n\nFigure: ลอย\n")
    assert result["ok"] and [w["message"] for w in result["warnings"]] == [
        "line 1: 'Table:' makes a caption only in the paragraph just before a table; kept as text",
        "line 7: 'Figure:' makes a caption only in the paragraph just after an image on its own; kept as text",
    ]
    for bad in (["--chapter-label", "บท%"], ["--figure-label", ""], ["--table-label", "x" * 41]):
        with pytest.raises(b.BuildError, match="takes text of 1 to 40 characters on one line, without %"):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_a_number_is_the_build_s_unless_the_application_is_asked_to_count(tmp_path):
    """ADR 0036: who counts is one switch. Without it every number is text, Arabic or Thai, and
    reads the same in every application; with `--auto-numbering` the package numbers the
    document — in `thaiNumbers` when Thai digits are asked for — and Word goes on renumbering."""
    text = "# บทนำ\n\n1. ข้อ\n2. ข้อ\n\n## ที่มา\n\n### ย่อย\n\n# บทที่สอง\n\n3. ต่อ\n"

    def built(*flags):
        opts, _, _ = b.parse_args(["--heading-numbers", *flags, "in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        with zipfile.ZipFile(out) as zf:
            styles, numbering = (zf.read(f"word/{n}.xml").decode() for n in ("styles", "numbering"))
            said = fi.docx_text({n: zf.read(n) for n in zf.namelist()}, 0)
        assert result["ok"] and result["findings"] == []
        return styles, numbering, said

    for digits, fmt in (((), "decimal"), (("--thai-digits",), "thaiNumbers")):
        styles, numbering, said = built("--auto-numbering", *digits)
        assert '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="4"/></w:numPr>' in styles, "Heading 1 takes the list"
        assert set(re.findall(r'w:numFmt w:val="(\w+)"', numbering)) == {"bullet", fmt}
        assert [t for t in said if t.endswith(("บทนำ", "ที่มา", "ข้อ"))] == ["บทนำ", "ข้อ", "ข้อ", "ที่มา"], \
            "the number is the application's, so it is not in the text"

    for digits, headings, items in (
            ((), ["1. บทนำ", "1.1 ที่มา", "1.1.1 ย่อย", "2. บทที่สอง"], ["1.\tข้อ", "2.\tข้อ"]),
            (("--thai-digits",), ["๑. บทนำ", "๑.๑ ที่มา", "๑.๑.๑ ย่อย", "๒. บทที่สอง"], ["๑.\tข้อ", "๒.\tข้อ"])):
        styles, numbering, said = built(*digits)
        assert "numPr" not in styles, "no style carries numbering where the numbers are text"
        assert set(re.findall(r'w:numFmt w:val="(\w+)"', numbering)) == {"bullet"}
        assert [t for t in said if t.endswith(("บทนำ", "ที่มา", "ย่อย", "บทที่สอง"))] == headings
        assert [t for t in said if t.endswith("ข้อ")] == items
    with pytest.raises(b.BuildError, match="takes no value"):
        b.parse_args(["--heading-numbers=1", "in.md", "out.docx"])


def test_an_ordered_list_carries_its_own_numbers(tmp_path):
    """ADR 0036: an ordered list's marker is text and a tab, indented where the numbering part
    put it; a bullet is still drawn by the numbering part, which every reader reads alike."""
    text = "5. ห้า\n6. หก\n\n- จุด\n\n1. หนึ่ง\n   1. ซ้อน\n"
    opts, _, _ = b.parse_args(["--thai-digits", "in.md", "out.docx"])
    result, out = build(tmp_path, text, **opts)
    with zipfile.ZipFile(out) as zf:
        doc = zf.read("word/document.xml").decode()
        parts = {n: zf.read(n) for n in zf.namelist()}
    assert result["ok"] and result["findings"] == []
    said = fi.docx_text(parts, 0)
    assert said == ["๕.\tห้า", "๖.\tหก", "จุด", "๑.\tหนึ่ง", "๑.\tซ้อน"]
    assert doc.count('<w:numId w:val="1"/>') == 1, "only the bullet is numbered by the package"
    assert '<w:ind w:left="720" w:hanging="360"/>' in doc and '<w:ind w:left="1440" w:hanging="360"/>' in doc


def counted(package: bytes) -> list[str]:
    """Each paragraph of the body as an application that counts draws it, its number before its
    text: the list the paragraph names, or else its style, or else the style that one is based on.
    A numId of 0 is no list, and one numbering.xml does not define is shown for what it is."""
    w = ooxml.w
    with zipfile.ZipFile(io.BytesIO(package)) as zf:
        document, styles, numbering = (ET.fromstring(zf.read("word/" + name + ".xml")) for name in ("document", "styles", "numbering"))
    style = {s.get(w("styleId")): s for s in styles.iter(w("style"))}
    levels = {a.get(w("abstractNumId")): list(a.iter(w("lvl"))) for a in numbering.iter(w("abstractNum"))}
    lists = {n.get(w("numId")): n for n in numbering.iter(w("num"))}
    counts = {a: [0] * 9 for a in levels}
    begun, out = set(), []

    def val(at, *path: str) -> str | None:
        found = None if at is None else at.find("/".join(w(name) for name in path))
        return None if found is None else found.get(w("val"))

    for p in document.iter(w("p")):
        at, name = p, val(p, "pPr", "pStyle")
        while val(at, "pPr", "numPr", "numId") is None and name is not None:
            at, name = style[name], val(style[name], "basedOn")
        num, text = val(at, "pPr", "numPr", "numId"), "".join(t.text or "" for t in p.iter(w("t")))
        if num in lists:
            ilvl, defined = int(val(at, "pPr", "numPr", "ilvl")), val(lists[num], "abstractNumId")
            count = counts[defined]
            for over in lists[num].iter(w("lvlOverride")):  # its own start, the first time that level is used
                if over.get(w("ilvl")) == str(ilvl) and (num, ilvl) not in begun:
                    count[ilvl] = int(val(over, "startOverride")) - 1
            begun.add((num, ilvl))
            count[ilvl:] = [count[ilvl] + 1] + [0] * (8 - ilvl)
            drawn = val(levels[defined][ilvl], "lvlText")
            for k in range(ilvl + 1):
                fmt = {"thaiLetters": "thai-letters"}.get(val(levels[defined][k], "numFmt"), "decimal")
                drawn = drawn.replace("%" + str(k + 1), lo.number_text(count[k], fmt, False))
            text = drawn + " " + text
        elif num not in (None, "0"):
            text = "(no list " + num + ") " + text
        if text:
            out.append(text)
    return out


# where an ordered list may stand beside the appendices: the flags, the text, and what is drawn
COUNTED_APPENDICES = [
    # under the appendix's own heading, and under the next one's
    ([], "<!-- chapters -->\n\n# บทนำ\n\n<!-- appendices -->\n\n# แบบสอบถาม\n\n1. หนึ่ง\n2. สอง\n\n# แบบประเมิน\n\n1. สาม\n",
     ["บทที่ 1 บทนำ", "ภาคผนวก ก แบบสอบถาม", "1. หนึ่ง", "2. สอง", "ภาคผนวก ข แบบประเมิน", "1. สาม"]),
    # in a footnote, which is written after the whole body
    ([], "<!-- chapters -->\n\n# บทนำ\n\nข้อความ[^1]\n\n<!-- appendices -->\n\n# แบบสอบถาม\n\n[^1]: หมายเหตุ\n\n    1. หนึ่ง\n",
     ["บทที่ 1 บทนำ", "ข้อความ", "ภาคผนวก ก แบบสอบถาม"]),
    # in the pages after the appendices
    ([], "<!-- chapters -->\n\n# บทนำ\n\n<!-- appendices -->\n\n# แบบสอบถาม\n\n<!-- back -->\n\n# ประวัติผู้เขียน\n\n1. ปริญญาตรี\n",
     ["บทที่ 1 บทนำ", "ภาคผนวก ก แบบสอบถาม", "ประวัติผู้เขียน", "1. ปริญญาตรี"]),
    # with no chapter, so the file defines no list for the chapters
    ([], "<!-- appendices -->\n\n# แบบสอบถาม\n\n1. หนึ่ง\n\n# แบบประเมิน\n",
     ["ภาคผนวก ก แบบสอบถาม", "1. หนึ่ง", "ภาคผนวก ข แบบประเมิน"]),
    # with the headings under it numbered too
    (["--heading-numbers"], "<!-- chapters -->\n\n# บทนำ\n\n<!-- appendices -->\n\n# แบบสอบถาม\n\n## ตอนที่หนึ่ง\n\n4. สี่\n\n## ตอนที่สอง\n",
     ["บทที่ 1 บทนำ", "ภาคผนวก ก แบบสอบถาม", "ก.1 ตอนที่หนึ่ง", "4. สี่", "ก.2 ตอนที่สอง"]),
    # before the appendices, or nowhere, where every heading was right already
    ([], "<!-- chapters -->\n\n# บทนำ\n\n1. หนึ่ง\n\n<!-- appendices -->\n\n# แบบสอบถาม\n",
     ["บทที่ 1 บทนำ", "1. หนึ่ง", "ภาคผนวก ก แบบสอบถาม"]),
    ([], "<!-- chapters -->\n\n# บทนำ\n\n<!-- appendices -->\n\n# แบบสอบถาม\n", ["บทที่ 1 บทนำ", "ภาคผนวก ก แบบสอบถาม"]),
]


def test_a_counted_appendix_is_lettered_wherever_an_ordered_list_stands(tmp_path):
    """With `--auto-numbering` an appendix's heading names its own list, and it was given that
    list's number before the ordered lists after it had taken theirs — in the appendices, in the
    pages after them, in a footnote. The heading then named one of those lists, or the chapters',
    or one the file does not define, and read "1.", "บทที่ 2" or nothing where it is "ภาคผนวก ก"
    (outside review, 2026-12-25)."""
    for flags, text, drawn in COUNTED_APPENDICES:
        opts, _, _ = b.parse_args(["--auto-numbering", *flags, "in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        assert result["ok"] and result["findings"] == [] and result["warnings"] == [], result
        assert counted(out.read_bytes()) == drawn, text
        with zipfile.ZipFile(out) as zf:
            named = {num for part in zf.namelist() if part.endswith(".xml")
                     for num in re.findall(r'<w:numPr>.*?<w:numId w:val="([^"]*)"/>', zf.read(part).decode())}
            defined = set(re.findall(r'<w:num w:numId="([^"]*)">', zf.read("word/numbering.xml").decode()))
        assert named - {"0"} <= defined, (text, named, defined)


def _page_parts(out) -> dict[str, str]:
    with zipfile.ZipFile(out) as zf:
        return {n: zf.read(n).decode() for n in zf.namelist() if re.fullmatch(r"word/(header|footer)\d\.xml", n)}


def test_header_and_footer_text_share_their_place_with_the_page_number(tmp_path):
    def centre(style: str, *pieces: tuple[bool, str]) -> str:
        """The paragraph, with its text as runs — one per stretch of a single script (ADR 0039).

        `ลับ & <ด่วน>` is one: the spaces take the Thai before them, and `&`, `<` and `>` have
        Thai on every side that has a letter, so they are Thai too (B-05) — where a comma between
        Thai and English starts the English run, as Word does.
        """
        runs = "".join("<w:r>" + ("<w:rPr>" + wr.CS + "</w:rPr>" if cs else "")
                       + '<w:t xml:space="preserve">' + text + "</w:t></w:r>" for cs, text in pieces)
        return '<w:pPr><w:pStyle w:val="' + style + '"/><w:jc w:val="center"/></w:pPr>' + runs + "</w:p>"
    # text alone: one part, no number
    opts, _, _ = b.parse_args(["--header", "ลับ & <ด่วน>", "in.md", "out.docx"])
    result, out = build(tmp_path, "ก", **opts)
    parts = _page_parts(out)
    assert result["ok"] and result["findings"] == [] and result["settings"]["header"] == "ลับ & <ด่วน>"
    header = centre("Header", (True, "ลับ &amp; &lt;ด่วน&gt;"))
    assert list(parts) == ["word/header1.xml"] and header in parts["word/header1.xml"]
    assert "PAGE" not in parts["word/header1.xml"]
    # header text, footer text and a footer number: the text comes first, then the number
    opts, _, _ = b.parse_args(["--header", "ลับ", "--footer", "สำนักงาน", "--page-numbers", "bottom-center", "in.md", "out.docx"])
    result, out = build(tmp_path, "ก", **opts)
    parts = _page_parts(out)
    with zipfile.ZipFile(out) as zf:
        doc, styles = zf.read("word/document.xml").decode(), zf.read("word/styles.xml").decode()
    assert result["ok"] and list(parts) == ["word/header1.xml", "word/footer1.xml"]
    footer = parts["word/footer1.xml"]
    assert footer.index(centre("Footer", (True, "สำนักงาน"))) < footer.index(" PAGE ")
    assert '<w:sectPr><w:headerReference w:type="default" r:id="rId1"/><w:footerReference w:type="default" r:id="rId2"/><w:pgSz' in doc
    assert 'w:styleId="Header"' in styles and 'w:styleId="Footer"' in styles
    # a first page without its number keeps the text; the other place gets an empty first part
    opts, _, _ = b.parse_args(["--footer", "สำนักงาน", "--page-numbers", "top-center", "--no-page-number-first", "in.md", "out.docx"])
    result, out = build(tmp_path, "ก", **opts)
    parts = _page_parts(out)
    assert result["ok"] and sorted(parts) == ["word/footer1.xml", "word/footer2.xml", "word/header1.xml", "word/header2.xml"]
    assert " PAGE " in parts["word/header1.xml"]
    assert parts["word/header2.xml"].endswith('<w:p><w:pPr><w:pStyle w:val="Header"/></w:pPr></w:p></w:hdr>')
    assert parts["word/footer1.xml"] == parts["word/footer2.xml"] and centre("Footer", (True, "สำนักงาน")) in parts["word/footer2.xml"]
    for bad in (["--header", ""], ["--footer", "ก\tข"], ["--header", "x" * 201], ["--footer", "a​b"]):
        with pytest.raises(b.BuildError, match="takes text of 1 to 200 characters on one line"):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_first_page_can_go_without_its_number(tmp_path):
    for position, kind, tag in (("top-center", "header", "hdr"), ("bottom-center", "footer", "ftr")):
        opts, _, _ = b.parse_args(["--page-numbers", position, "--no-page-number-first", "in.md", "out.docx"])
        result, out = build(tmp_path, "ก", **opts)
        with zipfile.ZipFile(out) as zf:
            doc, types, rels = (zf.read(n).decode() for n in ("word/document.xml", "[Content_Types].xml", "word/_rels/document.xml.rels"))
            numbered, first = zf.read(f"word/{kind}1.xml").decode(), zf.read(f"word/{kind}2.xml").decode()
        assert result["ok"] and result["findings"] == [] and result["settings"]["page_number_on_first"] is False
        sect = doc[doc.index("<w:sectPr>"):doc.index("</w:sectPr>") + len("</w:sectPr>")]
        assert sect.startswith(f'<w:sectPr><w:{kind}Reference w:type="default" r:id="rId1"/><w:{kind}Reference w:type="first" r:id="rId2"/>')
        assert sect.endswith("<w:titlePg/></w:sectPr>")
        assert f'Id="rId2" Type="{wr.REL}{kind}" Target="{kind}2.xml"' in rels and f'PartName="/word/{kind}2.xml"' in types
        assert " PAGE " in numbered and "PAGE" not in first
        assert first.endswith(f"<w:p><w:pPr><w:pStyle w:val=\"{kind.capitalize()}\"/></w:pPr></w:p></w:{tag}>")
    # without the flag, one part and no title page — the goldens keep their bytes
    opts, _, _ = b.parse_args(["--page-numbers", "in.md", "out.docx"])
    _, out = build(tmp_path, "ก", **opts)
    with zipfile.ZipFile(out) as zf:
        assert "word/header2.xml" not in zf.namelist() and "titlePg" not in zf.read("word/document.xml").decode()
    for bad in (["--no-page-number-first"], ["--no-page-number-first=yes", "--page-numbers"]):
        with pytest.raises(b.BuildError, match="needs --page-numbers|takes no value"):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_landscape_turns_the_paper_and_widens_the_text(tmp_path):
    table = "| ก | ข |\n|---|---|\n| 1 | 2 |\n"
    for flags, (w, h) in (([], (11906, 16838)), (["--landscape"], (16838, 11906)), (["--landscape", "--paper", "letter"], (15840, 12240)),
                              (["--paper", "f14"], (12240, 18720)), (["--landscape", "--paper=f14"], (18720, 12240))):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, table, **opts)
        doc = zipfile.ZipFile(out).read("word/document.xml").decode()
        orient = ' w:orient="landscape"' if opts["landscape"] else ""
        assert result["ok"] and result["settings"]["landscape"] is opts["landscape"]
        assert f'<w:pgSz w:w="{w}" w:h="{h}"{orient}/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="2160"' in doc
        assert f'<w:gridCol w:w="{(w - 1440 - 2160) // 2}"/>' in doc, "tables take the text width of the turned page"
    # the margins that fit a portrait page may not fit a landscape one, and the refusal says so
    b.parse_args(["--margins", "1,1,6.5,1", "in.md", "out.docx"])
    with pytest.raises(b.BuildError, match="less than one inch"):
        b.parse_args(["--landscape", "--margins", "1,1,6.5,1", "in.md", "out.docx"])
    with pytest.raises(b.BuildError, match="takes no value"):
        b.parse_args(["--landscape=yes", "in.md", "out.docx"])


def test_styles_word_applies_itself_carry_the_document_font_and_size(tmp_path):
    """Word applies TOC 1-3 and Header or Footer on its own; a file without them gets Word's
    template definitions, which showed a TOC and a page number in Angsana New 20 pt."""
    font = '<w:rFonts w:ascii="Sarabun" w:hAnsi="Sarabun" w:cs="Sarabun" w:eastAsia="Sarabun"/><w:sz w:val="28"/><w:szCs w:val="28"/>'
    for flags, ids, part in (
        ([], [], None),
        (["--toc", "--page-numbers"], ["TOC1", "TOC2", "TOC3", "Header"], "header1"),
        (["--page-numbers", "bottom-center"], ["Footer"], "footer1"),
    ):
        opts, _, _ = b.parse_args(flags + ["--font", "Sarabun", "--size", "14", "in.md", "out.docx"])
        result, out = build(tmp_path, "# ก\n\nข", **opts)
        with zipfile.ZipFile(out) as zf:
            styles = zf.read("word/styles.xml").decode()
            numbered = zf.read(f"word/{part}.xml").decode() if part else ""
        assert result["ok"] and result["findings"] == []
        for style_id in ("TOC1", "TOC2", "TOC3", "Header", "Footer"):
            written = f'w:styleId="{style_id}"' in styles
            assert written is (style_id in ids), style_id
            if written:
                own = styles.split(f'w:styleId="{style_id}"', 1)[1].split("</w:style>", 1)[0]
                assert font in own, style_id
        if part:
            assert f'<w:pPr><w:pStyle w:val="{ids[-1]}"/><w:jc ' in numbered


# the lists a document may hold and what they collect, with the contents and without
LISTS = ["# สารบัญตาราง\n\n<!-- list-of-tables -->\n\n" + CAPTIONED, "# สารบัญภาพ\n\n<!-- list-of-figures -->\n\n" + CAPTIONED,
         "<!-- list-of-tables -->\n\n<!-- list-of-figures -->\n\n" + CAPTIONED, "<!-- toc -->\n\n# หัวข้อ\n\n<!-- list-of-tables -->\n\n" + CAPTIONED,
         "# สารบัญตาราง\n\n<!-- list-of-tables -->\n\nไม่มีตาราง\n"]


def test_every_style_the_document_names_is_one_it_defines(tmp_path):
    """The entries of a list of tables or figures are in Word's TOC 1, as those of the contents are,
    and TOC 1 to 3 were written only where the document had contents: a list without them named a
    style the file did not define, so an application drew its entries in a look of its own and not
    in the document's font and size, as ADR 0021 has them (outside review, 2026-12-25)."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    for text in LISTS:
        for flags in ([], ["--auto-numbering"], ["--toc"]):
            opts, _, _ = b.parse_args([*flags, "--font", "Sarabun", "--size", "14", "in.md", "out.docx"])
            result, out = build(tmp_path, text, **opts)
            assert result["ok"] and undefined_styles(out.read_bytes()) == set(), (flags, text)
            with zipfile.ZipFile(out) as zf:
                styles = zf.read("word/styles.xml").decode()
            for name in ("TOC1", "TOC2", "TOC3"):
                own = styles.split('w:styleId="' + name + '"')
                assert len(own) == 2 and 'w:cs="Sarabun"' in own[1].split("</w:style>")[0], (name, flags, text)
                assert '<w:szCs w:val="28"/>' in own[1].split("</w:style>")[0], (name, flags, text)
    for golden in sorted(GOLDEN.glob("*.docx")):
        assert undefined_styles(golden.read_bytes()) == set(), golden.name


def test_the_chapter_title_can_start_its_own_line(tmp_path):
    """--chapter-title-on-new-line: the number Word writes keeps the first line, the title
    starts the next, in the chapters and the appendices; the list still holds one line."""
    text = ("<!-- chapters -->\n\n# บทนำ\n\n## ที่มา\n\nเนื้อหา\n\n"
            "<!-- appendices -->\n\n# แบบสอบถาม\n\nเนื้อหา\n\n<!-- toc -->\n")
    result, out = build(tmp_path, text, chapter_title_on_new_line=True)
    kept = out.read_bytes()
    with zipfile.ZipFile(io.BytesIO(kept)) as zf:
        doc = zf.read("word/document.xml").decode()
        parts = {n: zf.read(n) for n in zf.namelist()}
    assert result["ok"] and result["findings"] == [] and result["warnings"] == []
    breaks = "<w:r><w:br/></w:r>"
    assert doc.count(breaks) == 2, "the chapter and the appendix, not the ## heading"
    text_of = fi.docx_text(parts, 0)
    assert "บทที่ 1\nบทนำ" in text_of and "ภาคผนวก ก\nแบบสอบถาม" in text_of and "ที่มา" in text_of
    assert "บทที่ 1 บทนำ" in text_of, "the list entry is still one line"
    assert result["counts"]["headings"] == 3, "a heading moved to its own line is still a heading"
    build(tmp_path, text)  # the same document without the flag
    with zipfile.ZipFile(out) as zf:
        assert breaks not in zf.read("word/document.xml").decode(), "off by default"
    # a document with no regions has no chapter number to move: the flag says so
    alone, _ = build(tmp_path, "# หัวข้อ\n\nเนื้อหา\n", chapter_title_on_new_line=True)
    assert [w["code"] for w in alone["warnings"]] == ["settings"]
    assert "changed nothing" in alone["warnings"][0]["message"]
    assert result["warnings"] == [], "with regions it does change something"


def test_a_heading_over_two_lines_reads_as_one_in_the_list(tmp_path):
    """A chapter heading may hold a line break — "บทที่ 1" above its title, as a thesis
    sets it — and the list of contents still holds one line (ADR 0027)."""
    text = "<!-- chapters -->\n\nบทนำ\\\nเรื่องทั่วไป\n===\n\nเนื้อหา\n\n<!-- toc -->\n"
    result, out = build(tmp_path, text, toc=True)
    with zipfile.ZipFile(out) as zf:
        doc = zf.read("word/document.xml").decode()
        parts = {n: zf.read(n) for n in zf.namelist()}
    assert result["ok"] and result["findings"] == []
    assert "<w:br/>" in doc, "the heading itself keeps the break"
    assert "บทที่ 1 บทนำ เรื่องทั่วไป" in fi.docx_text(parts, 0), "the entry is one line"
    assert "บทที่ 1 บทนำ\nเรื่องทั่วไป" not in doc


def test_an_english_heading_is_aligned_like_its_thai_twin(tmp_path):
    """`heading-1: text-align: center` centres every level-1 heading, and a heading with no Thai
    in it is still a heading. Under --align thai the rule that keeps a Latin paragraph from being
    spread used to write w:jc="left" onto it, which overrides the style: บทคัดย่อ came out centred
    and Abstract beside it did not. Found in WPS Writer, 2026-09-19, and true of every reader."""
    text = ("---\nheading-1: font-size: 20pt; text-align: center\n---\n\n"
            "# บทคัดย่อ\n\nเนื้อหาภาษาไทย\n\n# Abstract\n\nEnglish only, in this paragraph.\n\n"
            "```\nprint(\"latin code\")\n```\n")
    result, out = build(tmp_path, text, align="thai")
    assert result["ok"] and result["findings"] == []
    with zipfile.ZipFile(out) as zf:
        doc = zf.read("word/document.xml").decode()
        styles = zf.read("word/styles.xml").decode()
    heading1 = re.search(r'<w:style [^>]*w:styleId="Heading1">.*?</w:style>', styles, re.S).group(0)
    assert 'w:jc w:val="center"' in heading1, "the style is what the front matter asked for"
    paras = {"".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p)): re.findall(r'w:jc w:val="(\w+)"', p)
             for p in re.findall(r"<w:p>.*?</w:p>", doc, re.S)}
    assert paras["บทคัดย่อ"] == [] and paras["Abstract"] == [], paras
    assert paras['print("latin code")'] == [], "CodeBlock fixes its own alignment too"
    assert paras["English only, in this paragraph."] == ["left"], "an ordinary Latin paragraph still keeps it"


# a contents title with no Thai in it, among headings the front matter centres
ENGLISH_CONTENTS = ("---\nheading-1: text-align: center\n---\n\n<!-- front -->\n\n# Abstract\n\nEnglish only.\n\n# Contents\n\n<!-- toc -->\n\n"
                    "# List of Tables\n\n<!-- list-of-tables -->\n\n<!-- chapters -->\n\n# บทนำ\n\nข้อความ\n")


def headings_of(package: bytes) -> list[tuple[str, str]]:
    """Each level-one heading's style and what its paragraph says beside it, the contents' title among them."""
    with zipfile.ZipFile(io.BytesIO(package)) as zf:
        doc = zf.read("word/document.xml").decode()
    return re.findall(r'<w:pPr><w:pStyle w:val="(Heading1|TOCHeading)"/>(.*?)</w:pPr>', doc)


def test_an_english_contents_title_is_aligned_like_the_headings_beside_it(tmp_path):
    """The contents' title is drawn in a style of its own, based on Heading 1, and latin_jc did not
    know it for a heading's: under --align thai `# Contents` was written w:jc="left" between
    `# Abstract` and `# List of Tables`, which the front matter centres (outside review, 2026-12-25)."""
    result, out = build(tmp_path, ENGLISH_CONTENTS, align="thai")
    assert result["ok"] and result["findings"] == []
    assert headings_of(out.read_bytes()) == [("Heading1", ""), ("TOCHeading", ""), ("Heading1", ""), ("Heading1", "")]


def test_the_styles_that_fix_alignment_are_the_ones_named(tmp_path):
    """writer.STYLE_FIXES_ALIGNMENT is what latin_jc trusts; it has to stay the set of styles
    whose definition carries a w:jc, its own or that of the style it is based on, or a paragraph is
    aligned twice or not at all. Normal's is the document's, which latin_jc is there to set aside."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "p.png")
    text = ("# สารบัญ\n\n<!-- toc -->\n\n<!-- list-of-tables -->\n\n# หัวข้อ\n\nเนื้อหา[^1]\n\n```\ncode\n```\n\n> ข้อความ\n\n- ก\n\n"
            "Table: ผล\n\n| ก |\n|---|\n| 1 |\n\n![ข](p.png)\n\nFigure: ค\n\n[^1]: ง\n")
    result, out = build(tmp_path, text, align="thai", table_size=14, page_numbers="top-right", footer="ท้าย")
    assert result["ok"]
    with zipfile.ZipFile(out) as zf:
        styles = {re.search(r'w:styleId="(\w+)"', st).group(1): st
                  for st in re.findall(r"<w:style .*?</w:style>", zf.read("word/styles.xml").decode(), re.S)}

    def fixes(name: str) -> bool:
        base = re.search(r'<w:basedOn w:val="(\w+)"/>', styles[name])
        return name != "Normal" and ("<w:jc " in styles[name] or base is not None and fixes(base.group(1)))

    assert {"TOCHeading", "TableCaption", "FigureCaption", "TableText", "TOC1", "Header", "Footer"} <= set(styles), "every style there is"
    named = {name for name in styles if fixes(name)}
    assert named == set(wr.STYLE_FIXES_ALIGNMENT), named


def test_thai_distributed_leaves_a_paragraph_without_thai_alone(tmp_path):
    """--align thai fills a line by spreading what is on it, as Thai is set; a paragraph with
    no Thai in it — an English reference, a Latin caption, a list entry — keeps the ordinary
    left alignment, so "(2024a)" does not come out as "( 2 0 2 4 a)" (ADR 0027)."""
    text = ("ข้อความไทยในย่อหน้านี้\n\nBennett, G., & Hall, T. (2024a). Static analysis tools.\n\n"
            "- English list item\n- รายการภาษาไทย\n\nTable: English caption\n\n| a | b |\n|---|---:|\n| 1 | 2 |\n")
    # a Thai label makes every caption Thai; a Latin one leaves a caption, and the entry a
    # list writes for it, with no Thai at all
    latin = "# Introduction\n\n<!-- list-of-tables -->\n\n"
    for flags, source, latin_lines in ((["--align", "thai"], text, 2), (["--align", "thai", "--table-label", "Table", "--toc"], latin + text, 5)):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, source, **opts)
        with zipfile.ZipFile(out) as zf:
            doc = zf.read("word/document.xml").decode()
            styles = zf.read("word/styles.xml").decode()
        assert result["ok"] and result["findings"] == []
        assert 'w:val="thaiDistribute"' in styles, "the document's own alignment is unchanged"
        said = [(re.findall(r'w:jc w:val="(\w+)"', p), "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p)),
                 re.findall(r'<w:pStyle w:val="(\w+)"/>', p))
                for p in re.findall(r"<w:p>.*?</w:p>", doc, re.S)]
        for jc, said_text, style in said:
            # a style that fixes its own alignment is obeyed, not overridden (Heading1-6, CodeBlock)
            if not said_text or (style and style[0] in wr.STYLE_FIXES_ALIGNMENT):
                continue
            has_thai = lo.has_thai(said_text)
            assert (jc == []) is has_thai, (jc, said_text[:40])
            assert len(jc) <= 1, "a paragraph that sets its own alignment keeps it: " + said_text[:40]
        # the reference and a list item — and with Latin labels the caption and an entry for each; the
        # heading takes its style's alignment, not one of its own. A table cell is in a box: justified
        # whatever its script, and the right column keeps its own
        assert sum(1 for jc, t, _ in said if t and jc == ["left"]) == latin_lines, flags
        assert sorted(jc[0] for jc, t, _ in said if t in ("a", "b", "1", "2")) == ["both", "both", "right", "right"], flags
    # left alignment is untouched by the rule
    plain, out2 = build(tmp_path, text)
    with zipfile.ZipFile(out2) as zf:
        assert 'w:jc w:val="left"' not in zf.read("word/document.xml").decode()


def test_thai_distributed_is_for_the_body_and_never_inside_a_box(tmp_path):
    """--align thai spreads a line's letters apart where the line holds less text than its width:
    in a narrow table cell Word 365 for Windows drew "ส ั ญ ล ั ก ษ ณ์" across the cell (thesis
    profile, 2026-09-27). The maintainer's decision: Thai distributed alignment is for the
    paragraphs of the body alone; a paragraph inside a box — a table cell, a caption boxed to its
    picture — is justified at the spaces between words, and a column marked left or centred keeps
    its mark. Without --align thai nothing inside a box is written."""
    shutil.copy(FIXTURES / "pixel.png", tmp_path / "pixel.png")
    text = ("ย่อหน้าภาษาไทยในเนื้อความ\n\n| ก | ข | ค | ง |\n|---|:--|:-:|--:|\n"
            "| สัญลักษณ์รายการแสดงเป็นจุด | ซ้าย | กลาง | ขวา |\n\n![แผนภาพ](pixel.png)\n\nFigure: คำบรรยายรูปภาพ\n")
    for flags, cell, box in ((["--align", "thai", "--caption-matches-object"], ["both", "left", "center", "right"], ["both"]),
                             (["--caption-matches-object"], [None, None, "center", "right"], [])):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        assert result["ok"] and result["findings"] == [], result
        with zipfile.ZipFile(out) as zf:
            doc = zf.read("word/document.xml").decode()
        cells = [re.findall(r'<w:jc w:val="(\w+)"/>', c) for c in re.findall(r"<w:tc>.*?</w:tc>", doc, re.S)]
        assert [jc[0] if jc else None for jc in cells[4:]] == cell, flags
        assert [jc[0] if jc else None for jc in cells[:4]] == cell, "the header row too"
        caption = re.search(r'<w:p><w:pPr><w:pStyle w:val="FigureCaption"/>.*?</w:pPr>', doc).group(0)
        assert "<w:ind " in caption and re.findall(r'<w:jc w:val="(\w+)"/>', caption) == box, flags
        body = re.search(r"<w:p>(?:(?!</w:p>).)*ย่อหน้าภาษาไทยในเนื้อความ", doc).group(0)
        assert "<w:jc " not in body, "the body keeps the document's own alignment"
        assert "thaiDistribute" not in doc


def test_thai_distributed_leaves_a_line_ending_in_a_manual_break_unspread(tmp_path):
    """A hard break in a Thai distributed paragraph: Word spread the line before it letter by
    letter across the page ("ภ า ษ า ไ ท ย", Word for macOS, 2026-09-17). With --align thai
    the document says not to expand a line that ends with SHIFT+RETURN; left alignment has
    nothing to spread and writes nothing."""
    text = "ข้อความภาษาไทยที่ขึ้นบรรทัดใหม่  \nด้วย hard break\n"
    for flags, written in ((["--align", "thai"], True), ([], False)):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        with zipfile.ZipFile(out) as zf:
            settings, doc = zf.read("word/settings.xml").decode(), zf.read("word/document.xml").decode()
        assert result["ok"] and result["findings"] == [] and "<w:br/>" in doc
        assert ("<w:compat><w:doNotExpandShiftReturn/><w:compatSetting " in settings) is written, flags


def test_every_generated_run_names_the_font(tmp_path):
    """A numbering level, and the hyperlink style a rebuilt list writes its entries in, are
    drawn in the application's own default when they name no font: WPS showed "บทที่ ๑" as
    Latin letters, and a table of contents it rebuilt changed font (ADR 0027). A heading's own
    number is drawn as the heading is: Word 365 and Word for macOS showed "บทที่ ๑" at the
    body's 16 pt beside a 20 pt chapter title while every level named the body's size
    (2026-09-17)."""
    opts, _, _ = b.parse_args(["--font", "Sarabun", "--heading-numbers", "--thai-digits", "--toc",
                               "in.md", "out.docx"])
    front = '---\nheading-1: font-family: "TH SarabunPSK"; font-size: 22pt; color: #1F4E79; text-decoration: underline\n---\n\n'
    text = front + "<!-- chapters -->\n\n# บทนำ\n\n## ที่มา\n\n1. หนึ่ง\n\n- จุด\n\n<!-- appendices -->\n\n# แบบสอบถาม\n"
    result, out = build(tmp_path, text, **opts)
    with zipfile.ZipFile(out) as zf:
        numbering, styles = zf.read("word/numbering.xml").decode(), zf.read("word/styles.xml").decode()
    assert result["ok"] and result["findings"] == []
    font = '<w:rFonts w:ascii="Sarabun" w:hAnsi="Sarabun" w:cs="Sarabun"/>'
    # the font, the size, and the complex-script flag: without <w:cs/> WPS draws Thai in the
    # level's Latin font, which is where "บทที่ ๑" came out as Latin letters
    body = "<w:rPr>" + font + '<w:sz w:val="32"/><w:szCs w:val="32"/>' + wr.CS + "</w:rPr>"
    abstract = dict(re.findall(r'<w:abstractNum w:abstractNumId="(\d)">(.*?)</w:abstractNum>', numbering))
    assert sorted(abstract) == ["0"], "the bullet list is all the package numbers now (ADR 0036)"
    assert abstract["0"].count(body + "</w:lvl>") == 9, "a bullet is the body's font and size"
    with zipfile.ZipFile(out) as zf:
        doc = zf.read("word/document.xml").decode()
    # a heading's number is a run of the heading's own paragraph, so it takes the style's look
    # without naming it again: the size, the weight and the colour of the words beside it
    assert '<w:pStyle w:val="Heading1"/></w:pPr><w:r><w:rPr>' + wr.CS + '</w:rPr><w:t xml:space="preserve">บทที่ ๑ บทนำ' in doc
    heading1 = styles.split('w:styleId="Heading1"', 1)[1].split("</w:style>", 1)[0].split("<w:rPr>", 1)[1].split("</w:rPr>", 1)[0]
    psk = '<w:rFonts w:ascii="TH SarabunPSK" w:hAnsi="TH SarabunPSK" w:cs="TH SarabunPSK"'
    assert heading1.startswith(psk + ' w:eastAsia="TH SarabunPSK"/><w:b/><w:bCs/><w:color w:val="1F4E79"/><w:sz w:val="44"/>')
    link = styles.split('w:styleId="Hyperlink"', 1)[1].split("</w:style>", 1)[0]
    assert font in link, "the entries a rebuilt list writes are hyperlink runs"
    normal = styles.split('w:styleId="Normal"', 1)[1].split("</w:style>", 1)[0]
    assert font.replace("/>", ' w:eastAsia="Sarabun"/>') in normal and "<w:sz " in normal, \
        "Normal repeats the defaults for an application that reads styles but not w:docDefaults"


def test_thai_digits_format_the_numbers_word_generates_and_never_the_text(tmp_path):
    text = "# หัวข้อ 1\n\nปี 2567 ข้อ 12[^1]\n\n1. หนึ่ง\n2. สอง\n\n[^1]: หมายเหตุ 3\n"
    for flags, thai in (([], False), (["--thai-digits"], True)):
        opts, _, _ = b.parse_args(flags + ["--page-numbers", "--toc", "in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        assert result["ok"] and result["findings"] == [] and result["settings"]["thai_digits"] is thai
        with zipfile.ZipFile(out) as zf:
            doc, numbering, settings, header = (zf.read(f"word/{n}.xml").decode() for n in ("document", "numbering", "settings", "header1"))
        sect = doc[doc.index("<w:sectPr>"):]
        assert ('<w:pgNumType w:fmt="thaiNumbers"/></w:sectPr>' in sect) is thai, "page numbers, in the header and the table of contents"
        assert ('<w:footnotePr><w:numFmt w:val="thaiNumbers"/></w:footnotePr><w:pgSz' in sect) is thai
        assert ('<w:footnotePr><w:numFmt w:val="thaiNumbers"/><w:footnote w:id="-1"/>' in settings) is thai
        # the ordered list's number is the build's own text, in Thai digits when asked, so the
        # package numbers the bullets and nothing else (ADR 0036)
        assert numbering.count("w:numFmt") == 9 == numbering.count('w:numFmt w:val="bullet"')
        # the page number and the footnote mark are formats only the application can apply
        assert " PAGE " in header and "2567" in doc and "12" in doc, "the text keeps its own digits"
        said = fi.docx_text({n: zipfile.ZipFile(out).read(n) for n in zipfile.ZipFile(out).namelist()}, 1)
        assert [t for t in said if t.endswith(("หนึ่ง", "สอง"))] == (["๑.\tหนึ่ง", "๒.\tสอง"] if thai else ["1.\tหนึ่ง", "2.\tสอง"])
        # asked to count, the application takes the list, in the format the digits name
        counted, out2 = build(tmp_path, text, **{**opts, "auto_numbering": True})
        with zipfile.ZipFile(out2) as zf:
            numbering2 = zf.read("word/numbering.xml").decode()
            said2 = fi.docx_text({n: zf.read(n) for n in zf.namelist()}, 1)
        assert counted["ok"] and counted["findings"] == []
        assert numbering2.count("w:numFmt") == 18 and numbering2.count('w:numFmt w:val="' + ("thaiNumbers" if thai else "decimal") + '"') == 9
        assert [t for t in said2 if t.endswith(("หนึ่ง", "สอง"))] == ["หนึ่ง", "สอง"]
        assert "ปี 2567 ข้อ 12" in said, "a digit the author typed is never translated"
    _, out = build(tmp_path, "ก", thai_digits=True)
    assert "footnotePr" not in zipfile.ZipFile(out).read("word/document.xml").decode(), "no footnotes, no footnote format"


def test_line_spacing_sets_body_spacing_and_leaves_code_and_footnotes_single(tmp_path):
    text = "ก[^1]\n\n```\ncode\n```\n\n[^1]: ข\n"
    for flags, line in (([], "240"), (["--line-spacing", "1.5"], "360"), (["--line-spacing=2"], "480"), (["--line-spacing", "1.15"], "276")):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, text, **opts)
        styles = zipfile.ZipFile(out).read("word/styles.xml").decode()
        assert result["ok"] and result["settings"]["line_spacing"] == opts["line_spacing"]
        assert '<w:pPrDefault><w:pPr><w:spacing w:after="120" w:line="' + line + '" w:lineRule="auto"/>' in styles
        single = 4 if line == "240" else 2  # the defaults and Normal, when single, and always CodeBlock and FootnoteText
        assert styles.count('w:line="240"') == single, "Code Block and footnote text stay single"
    for bad in (["--line-spacing", "0.9"], ["--line-spacing", "3.5"], ["--line-spacing", "1,5"], ["--line-spacing"]):
        with pytest.raises(b.BuildError, match="line-spacing"):
            b.parse_args(bad + ["in.md", "out.docx"])


def test_normal_repeats_the_paragraph_defaults_as_it_repeats_the_run_defaults(tmp_path):
    """An application that reads styles but not w:docDefaults takes a paragraph's spacing and
    alignment from Normal, so Normal carries what w:pPrDefault says, as it already carried the
    font and size of w:rPrDefault (0.3.5 B3)."""
    for flags in ([], ["--align", "thai"], ["--line-spacing", "1.5"], ["--align", "thai", "--line-spacing", "2"]):
        opts, _, _ = b.parse_args(flags + ["in.md", "out.docx"])
        result, out = build(tmp_path, "ก\n", **opts)
        styles = zipfile.ZipFile(out).read("word/styles.xml").decode()
        defaults = styles.split("<w:pPrDefault><w:pPr>", 1)[1].split("</w:pPr>", 1)[0]
        normal = styles.split('w:styleId="Normal"', 1)[1].split("</w:style>", 1)[0]
        assert result["ok"] and ("thaiDistribute" in defaults) is ("thai" in flags)
        assert "<w:qFormat/><w:pPr>" + defaults + "</w:pPr><w:rPr>" in normal, flags


def test_unknown_font_is_a_warning_and_still_builds(tmp_path):
    result, out = build(tmp_path, "ก", font="Papyrus")
    assert result["ok"] and [x["code"] for x in result["warnings"]] == ["font"]


# --- the command as the agent runs it (ADR 0007) ---


def test_cli_exit_codes(tmp_path):
    src = tmp_path / "in.md"
    src.write_text("ก <span>x</span>", encoding="utf-8")
    code, result = run_cli(src, tmp_path / "o.docx")
    assert code == 2 and result["line"] == 1 and "not supported" in result["error"]
    code, result = run_cli(src, tmp_path / "o.docx", "--margins", "1,2")
    assert code == 2 and "four" in result["error"]
    src.write_text("ข้อความทดสอบ", encoding="utf-8")
    code, result = run_cli(src, tmp_path / "o.docx")
    assert code == 0 and result["ok"] and (tmp_path / "o.docx").exists()
    assert "ข้อความทดสอบ" not in json.dumps(result, ensure_ascii=False)
    assert check(tmp_path / "o.docx").ok


def test_a_list_collects_the_counter_where_the_application_counts(tmp_path):
    """Who counts decides how a list of tables or figures finds its entries (ADR 0036).

    The build writes the numbers by default, and a caption whose number is text carries no `SEQ`
    field, so the list can only collect the caption's style. Under `--auto-numbering` every
    caption carries a `SEQ` named after its label -- and so does one the reader adds with
    References -> Insert Caption or pastes from another -- so the list collects that instead and
    gains them when the fields are updated. Collecting by style took neither, measured in Word
    365 for Windows on 2026-09-23.
    """
    text = ("<!-- chapters -->\n\n# หนึ่ง\n\nTable: หนึ่ง\n\n| ก |\n|---|\n| 1 |\n\n"
            "<!-- list-of-tables -->\n\n<!-- list-of-figures -->\n")

    def instructions(*flags):
        opts, _, _ = b.parse_args([*flags, "in.md", "out.docx"])
        _, out = build(tmp_path, text, **opts)
        doc = zipfile.ZipFile(out).read("word/document.xml").decode()
        return [i.strip() for i in re.findall(r"<w:instrText[^>]*>(.*?)</w:instrText>", doc) if "TOC" in i]

    assert instructions() == ['TOC \\h \\z \\t "Table Caption,1"', 'TOC \\h \\z \\t "Figure Caption,1"']
    assert instructions("--auto-numbering") == ['TOC \\h \\z \\c "ตารางที่"', 'TOC \\h \\z \\c "รูปที่"']
    # the counter is the label, so a document that renames its captions renames its lists with them
    assert instructions("--auto-numbering", "--table-label", "Table", "--figure-label", "Figure") == [
        'TOC \\h \\z \\c "Table"', 'TOC \\h \\z \\c "Figure"']


def test_force_cs_marks_every_run_and_leaves_the_defaults_unmarked(tmp_path):
    """B-11: ADR 0039 said `--force-cs-whole-doc` also leaves `<w:cs/>` in docDefaults, as
    v0.1.1 wrote; no build since 0.2.0 has. Every run carries its own, which is what the flag
    promises; the record now says so (its Later line), and this holds the bytes to it."""
    result, out = build(tmp_path, "# หัวข้อ\n\nข้อความ English 2567\n", force_cs_whole_doc=True)
    assert result["ok"], result
    with zipfile.ZipFile(out) as z:
        styles, document = z.read("word/styles.xml").decode(), z.read("word/document.xml").decode()
    defaults = styles[styles.index("<w:docDefaults>"):styles.index("</w:docDefaults>")]
    assert "<w:cs/>" not in defaults
    runs = re.findall(r"<w:r>(.*?)</w:r>", document)
    assert runs and all("<w:cs/>" in r for r in runs if "<w:t" in r)
    adr = " ".join((ROOT / "docs" / "adr" / "0039-complex-script-is-marked-where-it-is.md").read_text(encoding="utf-8").split())
    assert "nothing in `docDefaults`" in adr
