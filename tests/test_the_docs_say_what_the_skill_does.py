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

from test_what_a_command_takes import PY, one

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


def test_every_relative_link_the_skill_carries_reaches_a_file():
    for text, base in [(SKILL_MD, SKILL)] + [(t, SKILL / "references") for t in REF.values()]:
        text = re.sub(r"^(`{3,}).*?^\1", "", text, flags=re.S | re.M)  # an example's own links are the example's
        text = re.sub(r"(`+)(?!`).+?(?<!`)\1(?!`)", "", text)  # and a code span's, of any number of backticks
        for target in re.findall(r"\]\(((?!https?:|#|mailto:)[^)#\s]+)", text):
            assert (base / target).exists(), target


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
