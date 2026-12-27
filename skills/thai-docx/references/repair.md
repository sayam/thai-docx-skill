# Repairing a .docx someone else's program wrote

Read this when the user has a Word file with findings and does not have its content to
rebuild from (SKILL.md, Check an existing .docx).

```sh
python3 <skill>/scripts/thai_docx repair IN.docx OUT.docx
```

A new file is written; the one given is never touched — an OUT that is IN, by its path, a
symbolic link or a hard link, is refused before anything is read, and so is one whose `.partial` is
IN: the name OUT is written under first. Tell the user both paths.
`--font NAME` takes what the build's `--font` takes, written after IN and OUT (not `--font=NAME`).
OUT takes the place of any other file already there, without asking and with no word of it in the
answer: give a name that is not taken.

## What this version repairs

| code | what it does |
|---|---|
| `1` | sets a declared compatibility mode to 15 and drops a second one; a file that declares none is left so, and `1` stays in `remaining` — when that is its only finding, nothing is written and the answer is an `error` (exit 2) |
| `2` | marks a run `<w:cs/>` where its text is complex script (deleted text too; a `<w:cs w:val="0"/>` there becomes `<w:cs/>`) and takes the mark off where it is not — off the document defaults and the styles too, or a run would only inherit it again (a mark that carries an attribute of another program's stays and says `w:val="0"`, and so does a list of properties that carries one); cuts a run that holds both scripts where the script changes. A run that carries a field, a picture, a tab, a break or a numeric character reference is never cut. Where taking the mark off a run, or cutting a marked one, would leave it the same as the run beside it — finding `4` — it keeps the mark and stays whole. `--force-cs-whole-doc` marks every run instead and cuts nothing — in a file it repairs for a `2` or a `5`; a file with neither is repaired as if the flag were not there, and one with no finding at all is answered `clean` and left as it is (rebuild it with the flag instead). `--thai-language` also writes `<w:lang w:bidi="th-TH"/>` on the marked runs, and a `thai-language` warning says into how many run properties; a run in which Thai stands beside another complex script, Lao or Arabic, with no Latin letter between is not cut there and says `th-TH` whole, over the language it named, so leave the flag off for such a file — see [limits.md](limits.md) §3 and §10 |
| `3` | removes `<w:noProof/>`, wherever in the package it is; one that says `w:val="0"` already switches proofing on, and stays, and so does one on a run whose text holds no complex script (code, as the build writes it) and one in what a tracked change says the formatting was |
| `5` | writes the missing twin of `w:sz`, `w:b` and `w:i` — in a run, a style, a paragraph mark or a numbering level; adds a complex-script font to an `w:rFonts` that names only a Latin one; gives a Symbol bullet a font with Thai in it |
| `order` | puts a paragraph's, a section's, a table's, a row's, a cell's, a style's, a numbering level's and the settings' properties back in the order the schema fixes; in a run's or a paragraph mark's it moves only `w:rPrChange` to the end, and leaves the rest in the order they came |

Findings `4` (a word split across two runs) and `invisible` are **reported and left**, in
`remaining`. Two runs side by side that differed only by what it repaired — a mark or a twin one
of them lacked, a `<w:noProof/>` it had — are the same afterwards, and finding `4` where `check` gave
none: a `split-word` warning says how many. A run cut between two invisible characters is an
`invisible` for each run that holds one. A file whose only findings are those is not written at all, unless a run whose text is not complex script carries the mark: that is no finding to `check`, but `repair` takes it off (`unmarked`) and writes the file — so a file `check` passes can come back rewritten, a file built with `--force-cs-whole-doc` among them. An invisible character
inside a word is never a place to cut a run.

A run is cut only in its plain shape: its properties, then one `w:t` holding text. Each piece
that has a space at the cut says `xml:space="preserve"`, or the space would stop being text. A
run whose `w:t` has a space at either end and does not say `preserve` is marked whole, not cut:
an application drops that space, and a cut would bring it back.

A part holding an XML comment, a CDATA section or a processing instruction — Word writes none —
is left as it came, with a `left` warning, and its findings stay in `remaining`. A document
written under a prefix other than `w:` is refused; a declaration is read in a tag, so the same
words in the text, in a page about Word's XML, are text.

**The font.** A run whose `w:rFonts` names a Latin font and no complex-script one is given one,
and so is a Symbol bullet: what `--font` says — without a space at either end and cut to the 31
characters Word reads, as the build writes it, which the `font` warning then says — else the
complex-script font the document already
uses most — counting only fonts known to carry Thai, named by `w:cs` on a `w:rFonts` tag in either
quote, not the same words in the text — else this skill's own default. When one was
written, the choice comes back in `warnings` as `font`; read it out to the user. A second `font` warning is the checker's, on the file as written: a complex-script font there that is not known to carry Thai glyphs, or a font's name there that begins or ends with a space — read that out too, as it says. A run with no
`w:rFonts` is given none.

**The file is about the size it was.** The parts this rewrites are compressed again, by a
deflate this project wrote so that both implementations produce the same bytes; a python-docx
file of 36,810 bytes comes back as 39,422. A part is stored instead when compressing would not
make it smaller.

## What it never does

- **It changes no character of the text.** The output's text is compared with the input's, and
  a difference of one character writes nothing.
- **It leaves every part it did not rewrite as it was** — its bytes, still compressed, with its
  dates. The notes a ZIP can carry beside the parts are not kept: the archive's comment, and an
  entry's comment and extra field. None of them is part of the document.
- It does not merge runs (code `4`) or remove invisible characters. Beyond the table above it
  does not touch fonts, styles, layout, tracked changes or document properties.
- A part where an element stands more than 100 deep in elements of its own name — which Word
  never writes — is refused (exit 2): the repair edits it level by level.
- A file it cannot read — damaged, not a Word file, past the size caps — is refused, as `check`
  refuses it; and so is a package of more than 65,535 entries, which `check` reads, and a file that
  would pass a size cap once repaired, as a run cut in two is longer: divide it (exit 2).

## What comes back

```json
{"ok": true, "file": "out.docx",
 "repaired": {"1": 1},
 "remaining": [{"code": "2", "part": "word/document.xml", "message": "…"}],
 "warnings": [{"code": "layout", "message": "compatibility mode 15 reflows the document: page breaks can move — say so before the file is sent to anyone"}], "sha256": "…", "bytes": 24680}
```

When it sets compatibility mode 15 (`repaired` holds `1`), `warnings` opens with `layout`: the
document reflows and page breaks can move — say so before the file is sent to anyone.

`remaining` and `warnings` list at most 20 of each code, and count the rest in
`remaining_omitted` and `warnings_omitted`, as `check` does (`references/check.md`).

`repaired` counts by code, plus `unmarked`: complex-script marks taken off runs and styles whose
text is not complex script; and `split`: runs cut where the script changes.

Exit 0: repaired, and no finding remains — or nothing needed repairing, when `"ok": true` comes
with a `clean` warning, no `file`, and nothing written. Exit 1: repaired, and findings remain —
`4`, `invisible`, or one this version cannot reach — read them out by code from
[check.md](check.md); or an `error` that says the repair made a file its own checker faults, which
is a defect in this skill (nothing was written; do not retry). Exit 2: nothing was written, and
`error` says why.

## What to tell the user

- **Setting compatibility mode 15 reflows the document.** Page breaks can move. Say this
  before they send the file to anyone; it is the point of the setting, not a mistake.
- **Rebuilding is still better when they have the content.** A file built from Markdown has
  none of the seven findings; a repaired one has the ones this version cannot reach.
- **What `remaining` lists is still wrong with the file.** Say each by its code, and name the part a
  `left` warning gives; do not say that the file is repaired while it holds one.
- Give them the new path where the answer has a `file`, and say the original is unchanged.
