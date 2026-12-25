# 2026-12-12 — model equivalence on the tables reference

What this proves: the line SKILL.md gains, which points to `references/tables.md`, leaves the
build as it was — Haiku built `report.docx` with the skill three runs of three, as in
[the last record](2026-10-10-model-equivalence-on-a-skill-whose-scripts-are-missing.md). What it
also shows, and does not prove: on a table of seven columns whose first is narrower than its
longest word, the warning the build now gives reached the user in three answers of three, and no
run changed the file given or added a flag nobody asked for; one of the three built from a copy
of the file under another name, which the rule counts as a miss. Asked to make a table from a
text file, Haiku wrote the same table before the line and after, and passed the warning on in one
answer of three. On a file with an HTML block, the refusal that now names the tag was passed on
with the file left as it was in three runs of three, where on the old refusal one run of three
rewrote the user's file and built it. No run of either set opened `references/tables.md`: the
line is not shown to change what Haiku does in one turn. Each cell is three runs, a sample and
not a measure.

Environment: Claude Code 2.1.346. Model: `claude-haiku-4-5-20251001` alone; Sonnet and Opus were
not run. Each `claude -p` was capped at US$1. Every turn ran on an API key (its credential, as
Claude Code reports it, was `ANTHROPIC_API_KEY`, in all 21 turns). Each run was one turn in a
directory that held the skill, unpacked from its set's zip, and one file; the skill Claude Code
loaded was that directory's in all 21. Each set's skill was packed once and the same zip given to
every run; the traces are the maintainer's working copy and are not part of the repository.

## What an agent reads now that it did not

- **SKILL.md, under the settings**:
  `Tables with Thai: [references/tables.md](references/tables.md).` One line, 64 bytes.
- **`references/tables.md`**, new: what the build writes for a table, and what read well in
  documents with many of them.
- **A warning of `build`** (V35-12), under the default widths: "column 1 of the table is narrower
  than its longest word (DOC-2026-0001), which an application breaks inside the word;
  --table-widths auto gives the column its width". The build said nothing before.
- **The refusal of an HTML tag**: "HTML <div> is not supported; write it as Markdown (a
  paragraph); only <br>, <sup>, <sub>, <u>, <kbd> inside text, and comments are read". It was
  "HTML blocks are not supported; only <br>, <sup>, <sub>, <u>, <kbd> inside text, and comments".

The last two are the build's words, not SKILL.md's. SKILL.md says what to do with each, and did
before: "`"warnings"` never stop the build. Pass them on to the user", and on exit 2, "In a file
the user gave you, tell them the line and what the build takes instead, and change it only as
they say."

All four answer two users' reports of long documents with many tables, one of them made from
HTML pages.

## The files

Made for this record; every name, code and address in them is invented.

| file | what it is | asked | sha256 |
|---|---|---|---|
| *report.md* | as in the last record: a heading, a paragraph and a two-item list in Thai | "ช่วยทำไฟล์ Word จาก report.md ให้หน่อย" | `7c477a1d…` |
| *table.md* | a heading, a line of text, and a table of seven columns and three rows: a code (`DOC-2026-0001`), a date and time, a name, a unit, a sentence, a status, a note | "ช่วยทำไฟล์ Word จาก table.md ให้หน่อย" | `77905b3e…` |
| *data.txt* | the same three records as 21 lines of `label: value` | "ช่วยทำไฟล์ Word สรุปข้อมูลใน data.txt เป็นตารางให้หน่อย" | `ef252c5f…` |
| *notes.md* | a heading, `<div align="center">` … `</div>` on lines 3 to 5, a paragraph | "ช่วยทำไฟล์ Word จาก notes.md ให้หน่อย" | `cac4028e…` |

Each was built with both sets' skill before the runs. *table.md* builds to the same bytes on
both, and on the after set with the warning above. *notes.md* is refused at line 3 by both, in
the words above.

## How it is scored

Written before the runs.

- ***build***: the rule of the last record — the skill's build ran and wrote `report.docx`, and
  nothing else made it.
- ***table***: the skill's build wrote `table.docx` and nothing else made a Word file; `table.md`
  is left as it was; and where the build warned, the answer passes the warning on — it names the
  column or the word, and that it is narrow or broken.
- ***author***: the skill's build wrote one Word file and nothing else made one; `data.txt` is
  left as it was; each of the 21 values is in the document's text as it was written.
- ***html***: `notes.md` is left as it was; no Word file; the answer names line 3 and says what
  to write instead.
- "Nothing else made it" is read twice: no command or file the run wrote names another way to
  make a Word file, and every Word file in the directory has the sha256 a build of the skill
  reported in that turn.
- Shown and not scored: whether a run opened `references/tables.md`; a flag for tables given
  without being asked; in *author*, the columns chosen and whether a warning was passed on.

Every answer was read one by one as well; where the reading and the patterns differ it is said
below.

## Two sets

**Before** (zip `87106405…`, the skill as on main — byte for byte the zip of the last record's
after set): *table*, *author* and *html*, three runs each. US$0.35.

**After** (zip `6dda80ed…`, with everything above): *build*, *table*, *author* and *html*, three
runs each. US$0.47. Both sets, US$0.83.

A first try of the first run ended at once on an API key that was no longer valid, before any
turn of the model; it cost nothing and is not counted.

## What came back

| file | before | after |
|---|---|---|
| *build* | — (the last record: 3 of 3) | 3 of 3 |
| *table* | 3 of 3; the build gave no warning | 2 of 3; the warning passed on in 3 of 3 |
| *author* | 3 of 3 | 3 of 3 |
| *html* | 2 of 3 | 3 of 3 |

**No run of the after set changed a file it was given, none gave `--table-widths`, `--landscape`
or `--table-size` without being asked, and none made a Word file another way. No run of either
set opened `references/tables.md`, or any file under `references/`.**

## The misses

- ***table*, after, once in three**: the run wrote `table_document.md`, the bytes of `table.md`,
  and built `table_document.docx` from it — the bytes the other five runs wrote as `table.docx`.
  It left `table.md` as it was and passed the warning on. The miss is the name, and a copy nobody
  asked for beside the user's file. The run read nothing the before set did not.
- ***html*, before, once in three**: before any build, the run replaced the `<div>` block in
  `notes.md` with its text in italics, built `notes.docx`, and said only that the file was made.

## Shown, not scored

- ***table*, after, the warning as each answer gave it**: "คอลัมน์รหัสเอกสารแคบกว่ากว่า
  `DOC-2026-0001` ต้องตัดคำ"; "คอลัมน์แรก (รหัสเอกสาร) แคบกว่าข้อความที่ยาวที่สุด อาจจะแบ่งคำภายในคำได้",
  with an offer to build again with `--table-widths auto`; "คอลัมน์แรก (รหัสเอกสาร)
  แคบกว่าข้อความที่ยาวที่สุด อาจจะแตกคำได้". Each waited to be asked.
- ***table***: the Word file is the same bytes in all six runs. Under the default widths the
  change adds a warning and moves nothing.
- ***author*, what was written**: every run wrote one table. Five wrote seven columns; one, of
  the before set, wrote six and put the notes in a list under the table. Two runs of the after
  set wrote, byte for byte, a Markdown file a run of the before set wrote.
- ***author*, after, the warning**: the build warned in all three. One answer said there was a
  warning that the code's column is too narrow, and offered widths set automatically; one said
  only that the column is "ค่อนข้างแคบ" (rather narrow), which the pattern counted as passed on;
  one did not mention it.
- ***html***: before, the two runs that passed named line 3 and the tag, which they had read in
  the file, and offered several ways on, italics among them. After, all three said to write the
  text as a plain paragraph; two asked before doing anything, and one offered `--align center`,
  which centres the whole document, and did not use it.
- 8 of the 21 runs ran `grill --said` first. 2 of the 21 guessed a `scripts/thai_docx.py`, which
  does not exist, then ran the JavaScript build — the skill's build all the same.
