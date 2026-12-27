# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""What the review of 0.2.0 found an agent or a reader would be misled by, held line by line.

Each case is a sentence that sent a model the wrong way, or a reader to a command that does not
run where they are: a change that dropped the settings of the last build, an exit code read as
a defect, an example that asked for a table of contents nobody wanted, two sentences on the
grill argument that pointed opposite ways, a path with no `<skill>/` in front, a Thai word no
twelve-year-old reads. Whether a model now does better is measured by the model-equivalence
runs, not here; this holds that the words are there to read.
"""

from __future__ import annotations

import pathlib
import re
import shutil
import zipfile

from test_what_a_command_takes import PY, one
from thai_docx import writer as wr

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills" / "thai-docx"
SKILL_MD = (SKILL / "SKILL.md").read_text(encoding="utf-8")
REF = {p.stem: p.read_text(encoding="utf-8") for p in (SKILL / "references").glob("*.md")}
GUIDE = {lang: {p.stem: p.read_text(encoding="utf-8") for p in (ROOT / "docs" / "guide" / lang).glob("*.md")} for lang in ("en", "th")}


def section(text: str, heading: str) -> str:
    return text.split("\n## " + heading, 1)[1].split("\n## ", 1)[0]


def test_a_change_keeps_the_flags_of_the_last_build():
    assert "every flag of the last build plus the flags for what they now ask" in section(SKILL_MD, "Settings")


def test_exit_1_is_read_as_the_command_that_gave_it():
    assert "these are `build`'s" in SKILL_MD
    check = section(SKILL_MD, "Check an existing .docx")
    assert "`check` exits 1 when the user's file has findings" in check and "not a defect" in check
    assert "not a defect in this skill" in " ".join(REF["check"].split())


def test_a_file_the_user_gave_is_changed_only_as_they_say():
    assert "In a file the user gave you, tell them the line" in SKILL_MD


def test_a_document_this_skill_did_not_build_is_never_rewritten_with_code():
    assert "Never rewrite the file with document code" in section(SKILL_MD, "Check an existing .docx")


def test_the_grill_argument_is_passed_whole():
    grill = section(SKILL_MD, "Grill mode")
    assert "is not the user's word" not in grill and "the argument you were invoked with included" in grill
    assert re.search(r"grill --said '[^']+'", grill), "single quotes, so the shell changes nothing"
    assert "`=`" in REF["interview"] and "9b=my-thesis" in REF["interview"]


def test_the_markdown_is_shown_with_the_build_and_nothing_is_asked():
    assert "in the same reply" in SKILL_MD and "ask or keep it plain" not in REF["specs"]
    assert "do not ask" in REF["specs"]


def test_every_command_names_both_runtimes_and_the_skill_directory():
    """A line of an `sh` block is run as it is written: on every page the skill carries it starts
    with a runtime and the script's place in `<skill>`, and SKILL.md says once that the other
    runtime stands in for it. Only a line that had the path was looked at, and nine of profiles.md
    had none. They are a synopsis, so they are fenced as text, under what `thai_docx` stands for."""
    assert "`node <skill>/scripts/thai_docx.js` in place of `python3 <skill>/scripts/thai_docx`" in SKILL_MD
    command = re.compile(r"(?:python3 <skill>/scripts/thai_docx|node <skill>/scripts/thai_docx\.js) [a-z]+ ")
    pages = {"SKILL.md": SKILL_MD, "examples/README.md": (SKILL / "examples" / "README.md").read_text(encoding="utf-8"), **REF}
    for name, text in pages.items():
        for block in re.findall(r"```sh\n(.*?)```", text, re.S):
            for line in block.splitlines():
                assert not line.strip() or command.match(line.strip()), (name, line)
    assert ("`thai_docx` here stands for `python3 <skill>/scripts/thai_docx`, or `node <skill>/scripts/thai_docx.js`"
            in " ".join(REF["profiles"].split()))


def test_the_profile_commands_run_with_their_names_filled_in(tmp_path):
    """A synopsis is not run as it stands, so each line of the one in profiles.md is run here as the
    page says to read it: what is in capitals filled in, what is in `[ ]` given."""
    synopsis = re.search(r"```text\n(thai_docx profile list.*?)```", REF["profiles"], re.S).group(1)
    filled = {"NAME|PATH": "mine", "[--name NAME]": "--name theirs", "[--project]": "--project", "[flags]": "--size 15",
              "[OUT.json]": "mine.json", "FILE.json": "mine.json", "OTHER": "thesis", "NAME": "mine", "IN.md": "in.md", "OUT.docx": "out.docx"}
    (tmp_path / "in.md").write_text("ก\n", encoding="utf-8")
    one(PY, ["profile", "save", "mine"], tmp_path)  # for `show`, which the page gives before `save`
    for line in synopsis.splitlines():
        said = line.split("#")[0]
        for words, given in filled.items():
            said = said.replace(words, given)
        code, result = one(PY, said.split()[1:], tmp_path)
        assert code == 0 and result["ok"], (line, result)


def test_the_no_shell_example_asks_for_nothing_nobody_asked_for():
    snippet = re.search(r"```js\n(.*?)```", REF["sandbox"], re.S).group(1)
    assert 'buildDocument(markdown, [],' in snippet and '["--toc"]' not in snippet


def test_page_numbers_mean_the_same_on_every_page():
    assert "| page numbers | `--page-numbers` (top right)" in REF["chapters"]


def test_the_check_page_says_what_its_warnings_are():
    assert "`warnings` never fail the check" in REF["check"]


def test_every_command_that_replaces_a_file_is_said_to(tmp_path):
    """`build`, `repair` and `profile export` put their file in place of one already at the path
    they write, and the answer has no word of it (ADR 0040 §3). Only `build`'s was declared. The
    commands are run here, so the pages say what happens: an answer that came to say so, or a
    command that came to refuse, would leave them wrong."""
    (tmp_path / "in.md").write_text("ก\n", encoding="utf-8")
    shutil.copy(ROOT / "tests" / "fixtures" / "legacy-python-docx-default.docx", tmp_path / "in.docx")
    for args, out in ((["build", "in.md", "a.docx"], "a.docx"), (["repair", "in.docx", "b.docx"], "b.docx"),
                      (["profile", "export", "thesis"], "thesis.json"), (["profile", "export", "thesis", "c.json"], "c.json")):
        (tmp_path / out).write_bytes(b"the file that was there")
        code, result = one(PY, args, tmp_path)
        assert code == 0 and (tmp_path / out).read_bytes() != b"the file that was there", (args, result)
        assert "replaced" not in result and not any("replace" in w["message"] for w in result.get("warnings", [])), result
    ref = {name: " ".join(text.split()) for name, text in REF.items()}  # as it reads, whatever the line breaks
    assert "**`build` overwrites the output path without asking**" in ref["limits"]
    assert "**`repair` and `profile export` overwrite the path they write too, without asking**" in ref["limits"]
    assert "None of the three says in its answer that a file was replaced." in ref["limits"]
    # and where each is read about, with what keeps the old file
    assert "OUT takes the place of any other file already there, without asking and with no word of it in the answer" in ref["repair"]
    assert "in place of a file already there — at the path typed, or `./NAME.json` when none is" in ref["profiles"]
    for lang, careful, export in (
            ("en", "**Careful:** `%s` replaces `%s` if it already exists, without asking.", "`profile export` replaces a file"),
            ("th", "**ระวัง:** `%s` เขียนทับ `%s` ที่มีอยู่แล้วโดยไม่ถาม", "`profile export` เขียนทับไฟล์")):
        page = " ".join(GUIDE[lang]["command-line"].split())
        for said in (careful % ("build", "report.docx"), careful % ("repair", "theirs-fixed.docx"), export):
            assert said in page, (lang, said)


def test_the_way_back_from_a_profile_that_hides_another_is_said(tmp_path):
    """The agent passes on the warning that a profile now hides another of its name, and the page
    it does so from said nothing of how the user has the other back. There is no command for it:
    a profile is a file. What the page says is done here first."""
    def show(name: str) -> dict:
        return one(PY, ["profile", "show", name], tmp_path)[1]

    saved = one(PY, ["profile", "save", "thesis", "--size", "15"], tmp_path)[1]
    assert saved["shadows"] == "skill" and show("thesis")["where"] == "home"
    one(PY, ["profile", "save", "mine", "--from", "thesis"], tmp_path)
    pathlib.Path(saved["path"]).unlink()
    assert show("thesis")["where"] == "skill" and show("mine")["settings"] == {"size": 15}
    said = " ".join(section(REF["profiles"], "What to tell the user").split())
    assert ('no command removes a profile: it is the file at `"path"`, theirs to delete, and once it is gone the name finds'
            " the other again") in said
    assert "`profile save NEW --from NAME` first keeps these settings under another name" in said


def reads(markdown: str) -> list[str]:
    """The text of each paragraph the build writes for `markdown`."""
    from thai_docx import markdown as md
    return md.plain_text(md.parse(markdown).blocks)


def test_wrapping_a_thai_line_at_a_space_is_not_called_safe():
    """Both pages an agent reads before it writes Markdown said that wrapping a long Thai line is
    safe. A line break between two Thai characters joins them (ADR 0023, ADR 0043), so a line
    wrapped at a space loses the space: a name ran into its surname, and ๑๒ and ๑๕ became ๑๒๑๕.
    The pages say so, the guides too, and each pair they show is what the build reads."""
    for page in ("markdown", "specs"):
        text = " ".join(REF[page].split())
        assert "Markdown is safe" not in text and "one paragraph on one line is always right" in text.lower(), page
        pairs = re.findall(r"`([^`]+)` and `([^`]+)`(?: on two lines)? are `([^`]+)`", text)
        assert ("นายสมชาย", "ใจดี", "นายสมชายใจดี") in pairs, page
        for first, second, read in pairs:
            assert reads(first + "\n" + second) == reads(first + " \n" + second) == [read], (page, first)
            assert reads(first + " " + second) == [first + " " + second], (page, first)
    assert "Do not break it at a space" in " ".join(GUIDE["en"]["scenarios"].split())
    assert "อย่าขึ้นบรรทัดใหม่ตรงที่เว้นวรรค" in GUIDE["th"]["scenarios"]


def test_the_examples_to_copy_lose_no_space_at_the_end_of_a_line():
    """The example of every construct in specs.md and the thesis beside the profile were wrapped at
    spaces themselves, and lost the ones they were wrapped at: the cover said
    สาขาวิชาตัวอย่างมหาวิทยาลัยตัวอย่าง, and two sentences ran together."""
    constructs = re.search(r"^````markdown\n(.*?)^````$", REF["specs"], re.S | re.M).group(1)
    thesis = (SKILL / "examples" / "thesis.md").read_text(encoding="utf-8")
    for example, kept in ((constructs, "ขีดเส้นใต้ สูตร"), (thesis, "สาขาวิชาตัวอย่าง มหาวิทยาลัยตัวอย่าง"),
                          (thesis, "ชื่อรูป และสารบัญ"), (thesis, "อย่างไทย เอกสาร")):
        assert any(kept in paragraph for paragraph in reads(example)), kept


def test_a_reference_in_a_footnotes_own_text_is_said_to_stop_the_build():
    """GitHub shows one, and a .docx has no place for it, so each page that says what a footnote is
    or what stops the build says so."""
    for page, times in (("markdown", 1), ("specs", 2), ("limits", 1)):
        assert " ".join(REF[page].split()).count("in a footnote's own text") == times, page


def test_what_text_typed_elsewhere_may_turn_into_is_said_and_is_so():
    """The paragraph for whoever makes Markdown from a report typed elsewhere left out what such a
    report holds most: dashes under a title, a paragraph set in by spaces, a note that opens with an
    asterisk. Each became another block with no warning, and `1)` came out as `1.`. Every shape the
    page names is read here, and is what the page says."""
    from thai_docx import markdown as md
    page = " ".join(REF["markdown"].split("**Markdown made from text that already exists**", 1)[1].split("\n\n", 1)[0].split())
    for said, text, blocks in (
            ("a paragraph that opens with `1.` or `1)` and a space is a list, written `1.` either way", "1) ก\n2) ข", [("list", ["1.\tก", "2.\tข"])]),
            ("`#`, `>`, `-`, `+` or `*` at the start of a line opens a heading, a quotation or a list", "* ก\n\n# ข\n\n> ค",
             [("list", ["ก"]), ("heading", ["ข"]), ("quote", ["ค"])]),
            ("a line of `---` or `===` just under a line of text makes that line a heading", "ก\n---\n\nข\n====",
             [("heading", ["ก"]), ("heading", ["ข"])]),
            ("four spaces or a tab before a paragraph, after a blank line, make it code", "ก\n\n    ข\n\nค\n\n\tง\n\nจ\n    ฉ",
             [("paragraph", ["ก"]), ("code", ["ข"]), ("paragraph", ["ค"]), ("code", ["ง"]), ("paragraph", ["จฉ"])]),
            ("A backslash before the character (`1\\.`, `\\*`, `\\<`) keeps it text", "1\\. ก\n\n\\* ข\n\nค \\<ง>",
             [("paragraph", ["1. ก"]), ("paragraph", ["* ข"]), ("paragraph", ["ค <ง>"])])):
        assert said in page, said
        assert [(b["t"], md.plain_text([b], numbers_are_text=True)) for b in md.parse(text).blocks] == blocks, text


def test_a_line_numbered_in_thai_is_said_to_be_text():
    """A line that opens with `๑.` is no list item (ADR 0015: a marker's digits are ASCII), and the
    line under it joins it, as two Thai characters do. Thai text typed elsewhere is numbered so, and
    no page said it was one paragraph, or what to write to have a list."""
    from thai_docx import markdown as md
    said = " ".join(REF["markdown"].split("- **Numbered lists**", 1)[1].split("\n- **", 1)[0].split())
    assert "A line that opens with `๑.` or `ก.` is text" in said and "write `1.` and `2.`, or put a blank line between them" in said
    assert "`" + reads("๑. ยื่นคำขอ\n๒. รอผล")[0] + "`" in said, "the page shows what the build reads"
    assert reads("ก. ยื่นคำขอ\nข. รอผล") == ["ก. ยื่นคำขอข. รอผล"] and reads("๑. ยื่นคำขอ\n\n๒. รอผล") == ["๑. ยื่นคำขอ", "๒. รอผล"]
    listed = md.parse("1. ยื่นคำขอ\n2. รอผล").blocks
    assert [block["t"] for block in listed] == ["list"]
    assert md.plain_text(listed, numbers_are_text=True, thai_digits=True) == ["๑.\tยื่นคำขอ", "๒.\tรอผล"]
    assert "`๑.` is text, not a list" in REF["specs"]


def test_bold_that_ends_in_punctuation_is_shown_in_the_form_that_closes():
    """`**หมายเหตุ:**ข้อความ` keeps its asterisks, as CommonMark reads it: marks with punctuation inside
    them and a letter outside neither open nor close, and Thai puts no space there to part the two.
    The page shows the form that is bold beside the one that is not, and each is read as it says."""
    from thai_docx import markdown as md
    kept, written = re.search(r"`([^`]+)` keeps its asterisks, so write `([^`]+)`", " ".join(REF["markdown"].split())).groups()
    assert reads(kept) == [kept] and kept.count("**") == 2
    assert reads(written) == [kept.replace("**", "")]
    bold = [n["s"] for n in md.parse(written).blocks[0]["inlines"] if n.get("b")]
    assert bold == ["หมายเหตุ"]
    assert reads("ราคา**฿100**บาท") == ["ราคา**฿100**บาท"], "nor does it open"


def test_a_picture_whose_name_holds_a_space_is_shown_as_it_is_written(tmp_path):
    """A screenshot's own name holds spaces. Written bare it is text to CommonMark, so the document
    showed `![alt](my picture.png)` and no picture, and with `%20` the build looked for a file of
    that very name; in angle brackets it is the picture. No page said it."""
    from thai_docx import build as b

    def pictures(markdown: str) -> int | None:
        (tmp_path / "in.md").write_text(markdown, encoding="utf-8")
        return b.build(tmp_path / "in.md", tmp_path / "out.docx", dict(b.DEFAULTS), []).get("counts", {}).get("images")

    pages = {"markdown": REF["markdown"], "specs": REF["specs"], "en": GUIDE["en"]["scenarios"], "th": GUIDE["th"]["scenarios"]}
    for page, text in pages.items():
        shown = re.findall(r"`(!\[[^\]]*\]\(<([^>]+)>\))`", " ".join(text.split()))
        assert len(shown) == 1, page
        written, name = shown[0]
        (tmp_path / name).write_bytes((ROOT / "tests" / "fixtures" / "pixel.png").read_bytes())
        assert " " in name and pictures(written) == 1, (page, written)
        assert pictures(written.replace(f"<{name}>", name)) == 0, "a bare space makes it text"
        assert pictures(written.replace(f"<{name}>", name.replace(" ", "%20"))) is None, "%20 names no file there is"
    assert "`%20` is not decoded" in " ".join(REF["markdown"].split())


# each function that asks the runtime's own Unicode tables, and what references/limits.md calls what it decides
ASKED_OF_THE_RUNTIME = {
    "scan_delims": "whether `*`, `_` or `~~` opens or closes",
    "parse_math": "whether `$…$` is math",
    "_split_urls": "whether a bare `http(s)://` address begins",
    "normalize_label": "how the label of a link or a footnote is case-folded",
    "nfc_thai": "the NFC normalisation",
    "check_name": "a profile's name",
    "_carried": "a path after `from`",
    "_plain": "a file name in `\"share\"`",
    "_with_invisibles_joined": "which characters `repair` takes for format characters",
}


def test_no_page_promises_a_column_the_width_of_its_word():
    """The settings page said that under `--table-widths auto` a column is "never narrower than a
    column's longest word", and the limits page that it holds one. Where the page has too little
    for every column's word no build can give it, and the width is an estimate besides. Each page
    says what a column asks for, and of which words, and that the build says where the page has
    too little (E-10, outside review, 2026-12-25)."""
    pages = {name: " ".join(text.split()) for name, text in REF.items()}
    guides = [text for pages_of in GUIDE.values() for text in pages_of.values()]
    assert not [text for text in [*pages.values(), *guides] if re.search(r"never narrower than (?:a column's|its) longest word", text)]
    assert "a column asks for the width of its longest word, as [tables.md](tables.md) counts one," in pages["settings"]
    assert "the build says where the page has too little for all" in pages["settings"]
    asks = {"tables": "at most eight letters of a Thai word, or sixteen characters of a date, an address or a code",
            "limits": "asks for the width of at most eight letters of a Thai word, or sixteen characters of a date, an address or a code"}
    for name, words in asks.items():
        assert words in pages[name] and "can still be broken with nothing said" in pages[name], name
        assert re.search(r"in TH Sarabun New, and in Consolas for (?:code|`` `code` ``), with a tenth to spare", pages[name]), name
    assert (wr.UNBROKEN_THAI, wr.UNBROKEN_OTHER) == (8, 16)


def _repaired(tmp_path, change, *flags) -> tuple[dict, str]:
    """What `repair` answers of a sound file changed so, and the body it wrote."""
    from docx_fixture import good, pack
    from thai_docx import repair

    parts = good()
    parts["word/document.xml"] = change(parts["word/document.xml"])
    (tmp_path / "in.docx").write_bytes(pack(parts))
    result = repair.repair(str(tmp_path / "in.docx"), str(tmp_path / "out.docx"), **dict.fromkeys(flags, True))
    with zipfile.ZipFile(tmp_path / "out.docx") as made:
        return result, made.read("word/document.xml").decode("utf-8")


def test_no_page_promises_that_a_repair_leaves_three_findings_at_most(tmp_path):
    """SKILL.md and check.md said that `repair` writes "every finding gone but" three. A part that holds
    a comment is left as it came, so Thai with no mark stayed in a file an agent was told is mended
    (outside review of 0.3.6). The pages say where to read what is left."""
    result, _ = _repaired(tmp_path, lambda x: x.replace("<w:body>", "<w:body><!-- note -->", 1).replace("<w:cs/>", "", 1))
    assert [f["code"] for f in result["remaining"]] == ["2"] and "left" in [w["code"] for w in result["warnings"]], result
    skill = " ".join((SKILL / "SKILL.md").read_text(encoding="utf-8").split())
    pages = {"SKILL.md": skill, "check.md": " ".join(REF["check"].split())}
    assert not [name for name, text in pages.items() if "every finding gone" in text]
    assert "lists the rest in `remaining`: tell the user each, and never that all is fixed while it holds one" in skill
    assert "every finding of a part it could not edit, which a `left` warning names" in pages["check.md"]


def test_the_repair_page_says_what_the_thai_language_does_beside_another_script(tmp_path):
    """`repair --thai-language` leaves Thai and Lao side by side in one run, and writes th-TH over the
    language the run named; the build cuts them (outside review of 0.3.6). The maintainer keeps it as
    a limit of the flag: 0.3.6 is the last version with the command."""
    from docx_fixture import run

    for text, languages in (("ไทยລາວ", ["th-TH"]), ("ไทย مرحبا", ["th-TH"]), ("ไทย Word ລາວ", ["th-TH", "lo-LA", "lo-LA"]), ("ລາວ", ["lo-LA"])):
        marked = run(text, '<w:lang w:bidi="lo-LA"/>')
        result, body = _repaired(tmp_path, lambda x, marked=marked: re.sub("<w:p>.*?</w:p>", "<w:p>" + marked + "</w:p>", x, count=1, flags=re.S),
                                 "thai_language")
        assert re.findall('w:bidi="([^"]*)"', re.search("<w:p>.*?</w:p>", body, re.S).group(0)) == languages, (text, result)
    assert ("a run in which Thai stands beside another complex script, Lao or Arabic, with no Latin letter between is not cut there and"
            " says `th-TH` whole, over the language it named") in " ".join(REF["repair"].split())


def test_a_picture_in_a_table_is_said_not_to_be_counted(tmp_path):
    """`--table-widths auto` measures text. A column whose cells hold pictures is as wide as its
    header asks, and each picture is drawn to fit it: one of two inches came out at two thirds of
    an inch, and no page said so (B-12 and F1-13, outside review, 2026-12-25)."""
    from thai_docx import build as b

    shutil.copy(SKILL / "examples" / "figure.png", tmp_path / "figure.png")  # 200 pixels, 3000 twips
    (tmp_path / "in.md").write_text("| รูป | คำอธิบาย |\n|---|---|\n| ![แผนภาพ](figure.png) | "
                                    + "ข้อความที่อธิบายรูปและยาวกว่าหัวของช่องแรกหลายเท่า " * 3 + "|\n", encoding="utf-8")
    drawn = {}
    for widths in ("equal", "auto"):
        assert b.build(tmp_path / "in.md", tmp_path / "out.docx", dict(b.DEFAULTS, table_widths=widths), [])["warnings"] == []
        with zipfile.ZipFile(tmp_path / "out.docx") as made:
            drawn[widths] = int(re.search(r'<wp:extent cx="(\d+)"', made.read("word/document.xml").decode()).group(1)) // 635
    assert drawn["equal"] == 3000 and drawn["auto"] < 1100, drawn
    assert ("A picture is not counted: its column is as wide as the text in it asks, and the picture is drawn to fit, so keep"
            " `equal` for a table of pictures.") in " ".join(REF["tables"].split())


def test_limits_names_everything_the_unicode_version_of_the_runtime_decides():
    """ADR 0040: limits.md names what depends on the Unicode version of the runtime. It named three
    of nine: a letter newer than Python's tables was a profile's name to Node alone, and nothing said
    so. A function that begins to ask the tables fails here until the page names what it decides, and
    the JavaScript asks in as many places as the Python."""
    section = " ".join(REF["limits"].split("\n## 11.", 1)[1].split())
    asks = re.compile(r"unicodedata\.\w+\(|\bis_unicode_\w+\(|\.lower\(\)\.upper\(\)")
    found = {name for source in (SKILL / "scripts" / "thai_docx").glob("*.py")
             for name, body in re.findall(r"^ *def (\w+)(.*?)(?=^ *def |\Z)", source.read_text(encoding="utf-8"), re.S | re.M)
             if asks.search(body) and not name.startswith("is_unicode_")}
    assert found == set(ASKED_OF_THE_RUNTIME)
    assert [said for said in ASKED_OF_THE_RUNTIME.values() if said not in section] == []
    for module, script in (("markdown", "40-markdown"), ("repair", "54-repair"), ("profiles", "55-profiles"), ("grill", "56-grill")):
        python = (SKILL / "scripts" / "thai_docx" / (module + ".py")).read_text(encoding="utf-8")
        javascript = (ROOT / "js" / (script + ".js")).read_text(encoding="utf-8")
        assert len(re.findall(r"unicodedata\.\w+\(|\.lower\(\)\.upper\(\)", python)) == len(
            re.findall(r"\\p\{.*|\.normalize\(|\.toLowerCase\(\)\.toUpperCase\(\)", javascript)), module


def test_a_message_too_long_for_one_argument_is_a_declared_limit():
    """`grill` is given the user's message as one argument, and the system bounds one. Past that the
    command does not start, so nothing the script would say reaches the agent, and no page said so.
    The number is held here where it is the system's. The page does not say to cut the message: one
    an agent cuts itself can lose the phrase in silence (V3-E-01)."""
    import errno
    import json
    import os
    import subprocess
    import sys

    import pytest
    limit = re.search(r"^- \*\*A message longer than one argument.*?(?=^- |\Z)", REF["limits"].split("\n## 11.", 1)[1], re.S | re.M).group(0)
    assert "never reaches `grill`" in limit and "shorter than 131,072 bytes, about 43,000 Thai characters" in " ".join(limit.split())
    assert not re.search(r"\b(?:cut|split|shorten|summar)", limit)
    if sys.platform != "linux" or os.sysconf("SC_PAGE_SIZE") != 4096:
        pytest.skip("the number is Linux's: 32 pages, of 4 KB")
    grill = [sys.executable, str(SKILL / "scripts" / "thai_docx"), "grill", "--said"]
    longest = "thai-docx grill " + "ก" * 43_685
    assert len(longest.encode("utf-8")) == 131_071
    assert json.loads(subprocess.run([*grill, longest], capture_output=True, check=True).stdout)["mode"] == "grill"
    with pytest.raises(OSError) as refused:
        subprocess.run([*grill, longest + "."], capture_output=True)
    assert refused.value.errno == errno.E2BIG


def test_every_relative_link_the_skill_carries_reaches_a_file():
    for text, base in [(SKILL_MD, SKILL)] + [(t, SKILL / "references") for t in REF.values()]:
        text = re.sub(r"^(`{3,}).*?^\1", "", text, flags=re.S | re.M)  # an example's own links are the example's
        text = re.sub(r"(`+)(?!`).+?(?<!`)\1(?!`)", "", text)  # and a code span's, of any number of backticks
        for target in re.findall(r"\]\(((?!https?:|#|mailto:)[^)#\s]+)", text):
            assert (base / target).exists(), target


def test_every_link_from_one_page_of_the_repository_to_another_reaches_a_file():
    """The records, the decisions and the pages at the root link to each other by the hundred, and a
    test read only the skill's links and those between the guides. A record quoted a line of SKILL.md
    as Markdown, so the link in it led from docs/evidence/ to a page that is not there. A link to this
    repository on GitHub is read as the file it names."""
    on_github = "https://github.com/sayam/thai-docx-skill/blob/main/"
    pages = [*ROOT.glob("*.md"), *(ROOT / ".github").rglob("*.md"), *(ROOT / "docs").rglob("*.md"), *SKILL.rglob("*.md")]
    read, broken = 0, []
    for page in pages:
        text = re.sub(r"^ *(`{3,}|~{3,}).*?^ *\1", "", page.read_text(encoding="utf-8"), flags=re.S | re.M)
        text = re.sub(r"(`+)(?!`).+?(?<!`)\1(?!`)", "", text)
        for target in re.findall(r"\]\(((?:" + re.escape(on_github) + r")?(?!https?:|#|mailto:)[^)#\s]+)", text):
            read += 1
            if not (ROOT / target.removeprefix(on_github) if target.startswith(on_github) else page.parent / target).exists():
                broken.append((page.relative_to(ROOT).as_posix(), target))
    assert len(pages) > 150 and read > 400, "the pages, or their links, were not found"
    assert broken == []


def test_the_command_line_guide_serves_windows_too():
    for lang in ("en", "th"):
        page = GUIDE[lang]["command-line"]
        assert "Expand-Archive thai-docx-" in page and "%USERPROFILE%" in page, lang


def test_the_thai_guides_use_one_word_for_a_flag():
    pages = "\n".join(GUIDE["th"].values()) + (ROOT / "docs" / "guide" / "th.md").read_text(encoding="utf-8")
    assert "ธง" not in pages
    assert "| ตัวเลือก (flag) |" in pages and "| อักษรซับซ้อน (complex script) |" in pages


def test_the_phrase_is_described_as_the_script_reads_it():
    assert "with the hyphen" not in GUIDE["en"]["scenarios"] and "(มีขีดกลาง)" not in GUIDE["th"]["scenarios"]


def test_the_english_prompt_page_carries_the_trouble_table():
    prompt = (ROOT / "PROMPT.md").read_text(encoding="utf-8")
    assert "not *Source code*" in prompt
    above = prompt.split("\n---\n", 1)[0]
    assert len(re.findall(r"^\| [^|-][^|]* \| [^|]+ \|$", above, re.M)) == 8  # the header and seven rows
