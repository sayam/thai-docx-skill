# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The rules are one text, and the project's live pages cite records that still stand.

`docs/rules.md` holds the rules a change is decided by: the Thai is the rule, in the
maintainer's words, and the English below it is a translation marked as such. Its last
table is the trace — which decision record applied each rule, and what was seen — so every
link on the page must reach a file, and the pages that decide (GOVERNANCE.md,
`.github/CONTRIBUTING.md`, `docs/architecture.md`) must send a reader there.

A record is a trace of a rule in use, never a rule of its own, so a page that states a rule
**now** cites the record in force. Citing a record the index marks superseded sends the
reader to a rule that no longer holds — the drift of 2026-09-18, found by a reviewer and
written down in `docs/evidence/2026-09-18-records-point-at-the-record-in-force.md` and in
ROADMAP.md as a check worth having. A line may name a superseded record when it names its
successor too ("ADR 0029, restating 0026"): that is history, stated as history.

Which record is in force is read from the index, `docs/adr/README.md`, by these tests and by a
reader, so each row of it is held to the head of the record it names.

What is not read: `docs/adr/` (a record cites what was in force when it was written),
`docs/evidence/` and `docs/handoff/` (what was seen on a day), CHANGELOG.md (what a release
carried), and `tools/` (verifiable-gates, installed, with a numbering of its own).
"""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
RULES = ROOT / "docs" / "rules.md"
INDEX = ROOT / "docs" / "adr" / "README.md"

# | 0023 | [title](0023-….md) | 2026-09-16 | accepted |
ROW = re.compile(r"^\|\s*(?P<number>\d{4})\s*\|\s*\[(?P<title>[^\]]+)\]\((?P<file>[^)]+)\)"
                 r"\s*\|\s*(?P<day>[\d-]+)\s*\|\s*(?P<status>[^|]+?)\s*\|$", re.M)
# "ADR 0023", "ADRs 0012, 0018", "ADR-0004", "adr/0040-…md", "docs/adr/0040"
CITED = re.compile(r"\bADRs?[\s-]+(\d{4}(?:\s*,\s*\d{4})*)|adr/(\d{4})")
SUPERSEDED_BY = re.compile(r"superseded by (\d{4})")
# every rule of docs/rules.md, as its trace table names it
RULES_IN_ORDER = ["0", "1", "2.1", "2.2", "2.3", "3", "4", "5", "6"]


def records() -> dict[str, str]:
    """Each record's number and the status the index gives it."""
    found = {m["number"]: m["status"] for m in ROW.finditer(INDEX.read_text(encoding="utf-8"))}
    assert len(found) > 30, "the ADR index parsed to almost nothing; the row pattern no longer matches"
    return found


def unlike_the_record(adr: pathlib.Path) -> list[str]:
    """Each row of the index in a folder of records that says something else than the head of its
    record does — its title, the day it was decided, its status and what superseded it — and each
    record in no row."""
    rows = {m["file"]: m for m in ROW.finditer((adr / "README.md").read_text(encoding="utf-8"))}
    out = []
    for path in sorted(adr.glob("[0-9]*.md")):
        head = path.read_text(encoding="utf-8").split("\n## ", 1)[0]
        fields = dict(re.findall(r"^- (Status|Decided|Superseded by): *(.*?) *$", head, re.M))
        by = re.search(r"\d{4}", fields.get("Superseded by", ""))
        record = (head.split("\n", 1)[0], fields.get("Decided"), fields.get("Status", "") + (" by " + by.group(0) if by else ""))
        row = rows.get(path.name)
        index = (f"# {row['number']} — {row['title']}", row["day"], row["status"]) if row else ("no row",) * 3
        out += [f"{path.name}: the index says {said}, the record {holds}" for said, holds in zip(index, record, strict=True) if said != holds]
    return out


def live_pages() -> list[pathlib.Path]:
    """The pages and sources that state a rule now — what a reader is sent to today."""
    skill = ROOT / "skills" / "thai-docx"
    groups = [
        sorted(p for p in ROOT.glob("*.md") if p.name != "CHANGELOG.md"),
        sorted((ROOT / ".github").glob("*.md")),
        sorted((ROOT / ".github" / "workflows").glob("*.y*ml")),
        sorted(ROOT.glob("docs/*.md")),
        sorted((ROOT / "docs" / "guide").rglob("*.md")),
        sorted((ROOT / "docs" / "templates").glob("*.md")),
        sorted(skill.rglob("*.md")),
        sorted((skill / "scripts" / "thai_docx").glob("*.py")),
        [skill / "scripts" / "thai_docx.js"],
        sorted(ROOT.glob("js/*.js")),
        sorted((ROOT / "tests").glob("*.py")),
        sorted((ROOT / "tests" / "js").glob("*.cjs")),
        [ROOT / "gates.yaml"],
    ]
    assert all(groups), "a group of live pages came back empty; the globs no longer match the tree"
    return [p for group in groups for p in group]


def citations(line: str) -> set[str]:
    """The record numbers a line cites, in any of the ways this project writes them.

    Once a line says ADR at all, every number shaped like a record on it is a citation:
    "ADR 0037, 0023, 0008", "ADR 0029, restating 0026", "superseded by 0040". Record numbers
    open with a zero, so a year or a version is not mistaken for one.
    """
    found: set[str] = set()
    for m in CITED.finditer(line):
        found |= set(re.findall(r"\d{4}", m.group(1))) if m.group(1) else {m.group(2)}
    if found:
        found |= set(re.findall(r"\b0\d{3}\b", line))
    return found


def drift() -> list[str]:
    """Every live citation of a record the index does not mark accepted, as page:line."""
    index, out = records(), []
    for page in live_pages():
        for no, line in enumerate(page.read_text(encoding="utf-8").splitlines(), 1):
            for cited in sorted(citations(line)):
                status = index.get(cited, "is in no row of the index")
                if status.startswith("accepted"):
                    continue
                in_force = SUPERSEDED_BY.search(status)
                if in_force and in_force.group(1) in citations(line):
                    continue  # names the record in force on the same line: history, said as history
                out.append(f"{page.relative_to(ROOT).as_posix()}:{no}: ADR {cited} {status}")
    return out


def test_no_live_page_cites_a_record_that_no_longer_holds():
    """A page stating a rule now points at the record in force (evidence 2026-09-18)."""
    assert drift() == []


def test_a_superseded_record_may_be_named_beside_the_one_that_replaced_it():
    """History said as history passes: the successor is on the line."""
    assert citations("(ADR 0029, restating 0026)") == {"0029", "0026"}
    index = records()
    assert index["0026"].startswith("superseded by 0029") and index["0029"].startswith("accepted")


def test_the_index_says_of_each_record_what_its_own_head_says():
    """The doctor holds the records to each other and each row to a file there is. The status in the
    row it holds to nothing, and that is the one read for which record is in force: with a record
    superseded in its own head and `accepted` here, a page could cite it as a rule and pass."""
    assert unlike_the_record(INDEX.parent) == []


def test_a_row_that_does_not_say_what_its_record_says_is_named(tmp_path):
    rows = ("| 0001 | [An old way](0001-an-old-way.md) | 2026-01-01 | superseded by 0002 |\n"
            "| 0002 | [A new way](0002-a-new-way.md) | 2026-01-02 | accepted |\n")
    old = "# 0001 — An old way\n\n- Status: superseded\n- Decided: 2026-01-01\n- Superseded by: 0002\n\n## Decision\n\n- Status: accepted\n"
    new = "# 0002 — A new way\n\n- Status: accepted\n- Decided: 2026-01-02\n- Supersedes: 0001\n\n## Decision\n"

    def named(index: str = rows, first: str = old, second: str = new) -> list[str]:
        for name, text in (("README.md", index), ("0001-an-old-way.md", first), ("0002-a-new-way.md", second)):
            (tmp_path / name).write_text(text, encoding="utf-8")
        return unlike_the_record(tmp_path)

    assert named() == []
    # the third place a new record is written in, and the one nothing asked for: the old record's row
    assert named(index=rows.replace("superseded by 0002", "accepted")) == [
        "0001-an-old-way.md: the index says accepted, the record superseded by 0002"]
    assert named(index=rows.replace("superseded by 0002", "superseded by 0003")) == [
        "0001-an-old-way.md: the index says superseded by 0003, the record superseded by 0002"]
    assert named(second=new.replace("Status: accepted", "Status: superseded\n- Superseded by: 0003")) == [
        "0002-a-new-way.md: the index says accepted, the record superseded by 0003"]
    assert named(index=rows.replace("2026-01-02", "2026-01-03").replace("A new way", "Another way")) == [
        "0002-a-new-way.md: the index says # 0002 — Another way, the record # 0002 — A new way",
        "0002-a-new-way.md: the index says 2026-01-03, the record 2026-01-02"]
    assert len(named(index=rows.split("\n", 1)[1])) == 3, "a record in no row"


def test_every_link_on_the_rules_page_reaches_a_file():
    """The trace is evidence only if a reader can follow it."""
    links = re.findall(r"\]\((?!http)([^)#]+)", RULES.read_text(encoding="utf-8"))
    assert links, "the rules page has no links; the trace table is gone"
    assert [link for link in links if not (RULES.parent / link).exists()] == []


def test_the_rules_page_is_thai_first_and_says_the_translation_is_a_translation():
    text = RULES.read_text(encoding="utf-8")
    assert "ฉบับภาษาไทยข้างล่างนี้คือฉบับจริง" in text
    assert "เมื่อสองฉบับต่างกัน ให้ถือตามภาษาไทย" in text
    assert "# Reference translation" in text
    assert "**The Thai above governs.**" in text
    assert text.index("# กฎเหล็ก") < text.index("# Reference translation")


def test_every_rule_has_a_trace_to_a_record_that_stands():
    """Each rule names at least one record, and only records the index marks accepted."""
    text = RULES.read_text(encoding="utf-8")
    table = text[text.index("# ร่องรอย"):text.index("# Reference translation")]
    index = records()
    for rule in RULES_IN_ORDER:
        rows = [row for row in table.splitlines() if row.startswith(f"| {rule} ")]
        assert len(rows) == 1, f"rule {rule} has {len(rows)} rows in the trace table"
        cited = citations(rows[0])
        assert cited, f"rule {rule} names no record"
        assert all(index.get(one, "").startswith("accepted") for one in cited), f"rule {rule} cites a record that does not stand"


def test_the_pages_that_decide_send_the_reader_to_the_rules():
    for page in ("GOVERNANCE.md", ".github/CONTRIBUTING.md", "docs/architecture.md"):
        assert "rules.md" in (ROOT / page).read_text(encoding="utf-8"), f"{page} does not link the rules"


def test_a_dated_measurement_in_the_references_has_a_record_of_that_day():
    """`limits.md` says every line is measured or refused; a measurement is a record, not a word.
    Three steps on editing in Word were written "measured" with no record of them (the review of
    0.2.0, A-02). Every date a reference gives a measurement is the date of a record in
    docs/evidence/, by its name: a date that only appears inside some other record's text is a
    record of something else."""
    days = {p.name[:10] for p in (ROOT / "docs" / "evidence").glob("*.md")}
    for page in sorted((ROOT / "skills" / "thai-docx" / "references").glob("*.md")):
        text = " ".join(page.read_text(encoding="utf-8").split())
        for day in re.findall(r"[Mm]easured[^.]{0,80}?(\d{4}-\d{2}-\d{2})", text):
            assert day in days, (page.name, day)


def test_the_newest_release_record_names_the_bytes_it_read(tmp_path, monkeypatch, capsys):
    """F-13: the goldens are the bytes a release reading opens (ADR 0012), so the
    `what-vX.Y.Z-was-read-in` record of the version tagged names each one's sha256. That was held
    on every pull request, which kept a change of bytes out of `main` until the reading; it is held
    where it matters, at the tag, and the goldens may move between releases."""
    import hashlib
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import package_skill as ps
    (tmp_path / "tests" / "golden").mkdir(parents=True)
    (tmp_path / "docs" / "evidence").mkdir(parents=True)
    read, moved = tmp_path / "tests" / "golden" / "a.docx", tmp_path / "tests" / "golden" / "b.docx"
    read.write_bytes(b"read in five applications")
    moved.write_bytes(b"changed since")
    (tmp_path / "docs" / "evidence" / "2026-01-01-what-v9.9.9-was-read-in.md").write_text(
        "| a.docx | " + hashlib.sha256(read.read_bytes()).hexdigest() + " |\n", encoding="utf-8")
    assert ps.unread_goldens("9.9.9", tmp_path) == ["b.docx"]
    (tmp_path / "docs" / "evidence" / "2026-02-01-what-v9.9.10-was-read-in.md").write_text(
        "a.docx " + hashlib.sha256(read.read_bytes()).hexdigest() + "\nb.docx " + hashlib.sha256(moved.read_bytes()).hexdigest(),
        encoding="utf-8")
    assert ps.unread_goldens("9.9.10", tmp_path) == []
    # each hash beside its own file: two swapped are two goldens not read (the reviews of 0.3.1)
    (tmp_path / "docs" / "evidence" / "2026-03-01-what-v9.9.12-was-read-in.md").write_text(
        "a.docx " + hashlib.sha256(moved.read_bytes()).hexdigest() + "\nb.docx " + hashlib.sha256(read.read_bytes()).hexdigest(),
        encoding="utf-8")
    assert ps.unread_goldens("9.9.12", tmp_path) == ["a.docx", "b.docx"]
    # the record of the version tagged, not the newest file (F-12, the review of 0.3.0): 9.9.9's
    # names only a, whatever a later record says; a version with no record has read nothing
    assert ps.unread_goldens("9.9.9", tmp_path) == ["b.docx"]
    assert ps.unread_goldens("9.9.11", tmp_path) == ["a.docx", "b.docx"]
    monkeypatch.setattr(ps, "unread_goldens", lambda version, root=None: ["b.docx"])
    version = ps.versions()["thai_docx.__version__"]
    assert ps.main(["--tag", "v" + version]) == 1
    assert '"unread_goldens": ["b.docx"]' in capsys.readouterr().out


def test_the_records_found_stale_in_0_2_0_say_what_holds_now():
    """Sentences of accepted records no longer true of the code (F-04, F-06, F-12) each carry a
    Later line saying what holds."""
    adr = {p.name[:4]: " ".join(p.read_text(encoding="utf-8").split()) for p in (ROOT / "docs" / "adr").glob("0*.md")}
    for number, later in (("0039", "−4.1%"), ("0039", "the two records meant different things"), ("0012", "since ADR 0033"),
                          ("0017", "the 100-deep cap is what keeps it within the stack"), ("0018", "`PROMPT.th.md`"),
                          ("0031", "`license: MIT (LICENSE.txt)`"), ("0036", "`tools/oracle_set.py` holds the list"),
                          ("0023", "boxes are □ (U+25A1) and ■ (U+25A0) since")):
        assert later in adr[number], (number, later)


def test_every_picture_the_fixtures_carry_says_where_it_came_from():
    """ADR 0040 §10 asks for synthetic content only, which a reader can check only if the
    picture's origin, or what it holds, is written down somewhere. Two thesis pictures had
    neither (F-14)."""
    records = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "docs" / "evidence").glob("*.md"))
    records += (ROOT / "skills" / "thai-docx" / "examples" / "README.md").read_text(encoding="utf-8")
    pictures = [*(ROOT / "tests" / "fixtures").rglob("*.png"), *(ROOT / "tests" / "fixtures").rglob("*.jpg"),
                *(ROOT / "skills" / "thai-docx" / "examples").glob("*.png")]
    assert len(pictures) >= 4
    for picture in pictures:
        assert picture.name in records, picture.relative_to(ROOT)


def test_every_page_that_says_what_a_merge_needs_names_the_checks_it_needs():
    """F-07: the pages said five checks, or three, where the ruleset on `main` requires seven and
    CodeQL's results. Each page that says what a merge needs names the same seven."""
    required = ("scans", "commits", "tests", "lint", "deps", "pr-description", "tests-newest")
    workflows = "".join(p.read_text(encoding="utf-8") for p in (ROOT / ".github" / "workflows").glob("*.y*ml"))
    for check in required:
        assert re.search(r"^  " + re.escape(check) + r":$", workflows, re.M), check  # a job of that name exists
    for page in (".github/CONTRIBUTING.md", "GOVERNANCE.md", "docs/architecture.md", ".github/CODEOWNERS"):
        text = (ROOT / page).read_text(encoding="utf-8")
        assert all("`" + check + "`" in text for check in required), page
        assert "CodeQL" in text, page


def test_what_the_review_found_the_pages_left_out_they_now_say():
    """Pages true in what they said and short of what holds: the allowlists of the assurance case
    left out the link schemes (CUR-07); "complex script" in check.md names the scripts the
    checker reads, which since B-09 are more than Thai (C7); the Unicode version decides NFC too (limits.md §11); and the
    interview starts on its phrase wherever it stands, a sentence that refuses it included (E-22)."""
    import sys
    sys.path.insert(0, str(ROOT / "skills" / "thai-docx" / "scripts"))
    from thai_docx import ooxml
    flat = lambda path: " ".join((ROOT / path).read_text(encoding="utf-8").split())  # noqa: E731
    assert re.search(r"Input validation with allowlists \|[^|]*`http`, `https` and `mailto`", flat("docs/assurance-case.md"))
    assert all(ooxml.is_complex(ch) for ch in "กກកعאक") and not ooxml.is_complex("a")
    assert "Thai, and Lao, Khmer" in flat("skills/thai-docx/references/check.md")
    assert "NFC" in flat("skills/thai-docx/references/limits.md").split("## 11.", 1)[1]
    assert "อย่าใช้ thai-docx grill" in flat("docs/guide/th/troubleshooting.md")
    assert "don't use thai-docx grill" in flat("docs/guide/en/troubleshooting.md")


def test_a_document_that_must_be_accessible_is_sent_to_auto_numbering():
    """B-D3: ADR 0036 weighed five applications and not a screen reader, which is given paragraphs
    where the ready-to-use document writes a list's numbers as text. The limits say which kind a
    document held to an accessibility standard is built as, and ADR 0036 records the tradeoff."""
    flat = lambda path: " ".join((ROOT / path).read_text(encoding="utf-8").split())  # noqa: E731
    section = flat("skills/thai-docx/references/limits.md").split("## 2.", 1)[1].split("## 3.", 1)[0]
    assert "must meet an accessibility standard is built with `--auto-numbering`" in section
    adr = flat("docs/adr/0036-who-counts-is-one-switch.md")
    assert "screen reader" in adr and "NVDA" in adr
