# 0040 — Bundled scripts run with the agent's rights: the limits, restated with what the review of 0.2.0 found

- Status: accepted
- Decided: 2026-09-26
- Supersedes: 0030
- Amends: [0008](0008-two-zero-dependency-implementations-byte-identical.md) (the two implementations
  give the same bytes on the same Unicode version, not on any)

## Where it came from

Three readings of 0.2.0 on 2026-09-24 — a review of the code, two outside reports checked finding
by finding, and a review run to the project's own quality prompt — found places where a script
read, wrote or accepted more than 0030 allows, or more than 0030 thought to name
([record](../evidence/2026-09-24-three-readings-of-0.2.0.md)):

- `repair` and `build` would write over their own input: the same path, a symlink to it or a hard
  link (R3, R6).
- A FIFO given as an image or a profile hung the build; images and Markdown were read with no cap,
  and JavaScript `repair` read its input whole (D4, D-05).
- A link with any scheme was written into the document as an external target (B8).
- `&`, `<` or `"` in a caption label broke the field that carried it, and `repair --font` was
  written into the XML unescaped (B5, D-02).
- A profile name could hold shell metacharacters and a newline, and `grill` handed it back in a
  command for the agent to run; `--help` was saved as a name (B4, B6).
- A lone surrogate from the command line was a traceback in Python and a silent U+FFFD in
  JavaScript; bytes that are not UTF-8 were a traceback (B2, D-04).
- Five invisible characters were refused, the rest of their kind were not, and the noncharacters
  the parser said it refused were let through (B-03, C-11).
- `--allow-dir /` widened the image limit to the whole machine, and `--allow-dir ''` to the
  working directory (D-16).
- `repair` read comments and CDATA as markup, and wrote a file its own checker then refused (R1, R2).
- Emphasis and link labels are decided by the runtime's Unicode tables, so Python and Node on
  different Unicode versions gave different text for `_เน้น_🫩` (C-01).

The limits of 0030 did not move; what they cover did. They are restated in full.

## Decision

Every script under `skills/thai-docx/scripts/` obeys these limits. Items 1, 2, 6–8 and 10 are 0030's,
unchanged.

1. No network: no sockets, no HTTP clients, no `fetch`.
2. No subprocesses, no `eval` or `exec`, no package installs at run time, no code loaded from
   outside the skill. A profile is data and is never executed.
3. **Writes** only:
   - the output path the command was given, and **never the input it was given** — not the same
     path, not a symlink to it, not a hard link to it — in `build` and in `repair`;
   - on `profile save` and `profile import`, the one profile file that command names, in
     `~/.thai-docx/profiles/` or `./.thai-docx/profiles/`, those directories created if missing,
     only after refusing a name that is a path, and whole or not at all: an existing profile is
     replaced only by a file that was written completely;
   - on `profile export`, the one path the user gave.

   > **Later (2026-09-26):** with no path given, `profile export NAME` writes `./NAME.json` in the
   > working directory, as its usage says; and every profile write, `export` included, first writes
   > `<path>.partial` beside the target and renames it into place, removing it if the write fails.
   > Since 0.2.2 `export` makes no folder: a path whose folder is missing is refused.

   > **Later (2026-09-27, the review of 0.3.0):** every write — `build`, `repair` and each
   > `profile` command — goes through one writer in each implementation: `<path>.partial` is
   > removed if present and created anew (`O_EXCL`, `O_NOFOLLOW`), so a link planted under that
   > name is never written through; the output path is then replaced by it, so a link at the output
   > path is replaced rather than followed, and a write cut short leaves the old file whole. An
   > output path that is a directory, a FIFO, a device or a socket is refused before anything is
   > opened. A new file is created readable by its owner alone (`0600`); a file replaced keeps its
   > permissions.

   > **Later (2026-12-25, before 0.3.5):** `<path>.partial` was removed whatever it was, the
   > command's own input among them: `repair report.docx.partial report.docx` took the file it was
   > given and answered `ok`. No file a command was given is cleared away for its output any more. An
   > output whose `.partial` is that file — the same path, a symlink to it or a hard link to it — is
   > refused, as an output that is the input itself is: by `build` and `repair` before anything is
   > read, by each `profile` command before anything is made. The profile file a build is given is its input
   > as the Markdown is, and so is every picture the Markdown shows: `build a.md pic.png` replaced
   > `pic.png` with the document. A picture is known only once the Markdown is read, so that output
   > is refused there: before the picture is read, and before anything is written. Any other
   > `<path>.partial` is removed as before.

   > **Later (2026-12-25, before 0.3.6):** "those directories created if missing" named the two
   > profile directories and left out what they stand in. Where the home directory the platform names
   > is not there yet — a container's first run — `profile save` and `import` make the home directory
   > too, and the folders above it, and have since 0.1.0: a refusal would lose the user the file. The
   > whole path is in the answer (`"path"`). `export` still makes none.
4. **Reads** only regular files — judged on the file once opened, opened without waiting, so a FIFO
   cannot hang the open and nothing changes between the look and the read — each with a ceiling it
   checks by reading one byte past it rather than by asking the size first:
   - Markdown, at most 16 MiB;
   - images, at most 32 MiB each, only from the Markdown file's own directory tree or from a
     directory named with `--allow-dir`, and only when the magic bytes say PNG or JPEG.
     `--allow-dir` refuses the filesystem root and the empty string;
   - profiles, at most 64 KiB, only from the four places of 0024, only JSON, checked against
     0024's shape before anything uses them;
   - a .docx given to `check` or `repair`, within the checker's caps (item 9).

   > **Later (2026-09-27, the review of 0.3.0):** a file is read in pieces to its ceiling or its
   > end, not by the size it reports — a `/proc` file reports 0, and refuses one read the size of
   > the ceiling (D-17). An image path, or a link on the way to one, that begins with two
   > separators is refused as written: on Windows it names a network share, and looking it up
   > reaches that host (D-12). A Markdown file at the filesystem's root allows no picture by where
   > it stands, as `--allow-dir /` is refused (D-17); the pictures together stop at 64 MiB, at the
   > one that crosses it (D-15). `profile export`'s `share` line names the file only when its
   > name is letters, marks, digits and `-_.`, else `FILE.json` (D-16).
5. **Accepts as text** only Unicode scalar values. A lone surrogate, or bytes that are not UTF-8, in
   an argument, a profile or the Markdown is refused with exit 2 and the place it was found — in
   both implementations alike. An argument holding U+FFFD is refused too: Node puts U+FFFD where
   a byte was not UTF-8 and cannot tell it from one typed, so refusing both is the only answer
   the two implementations can give alike. Every format character (category `Cf`) and every noncharacter is
   refused the same way, from one list both implementations read. Newly refused by that: the soft
   hyphen (U+00AD), the bidi marks and controls, and the tag characters that spell the flags of
   England, Scotland and Wales. The zero-width joiner, and with it every emoji sequence built on
   it, was refused before. A byte-order mark at the start of the Markdown is still dropped
   before anything is read.
6. The home directory is found through the platform's own call — `os.path.expanduser("~")`,
   `os.homedir()` — and no other environment variable is read. In JavaScript this adds `os` to the
   modules the file may require (`fs`, `path`, `os`), and `process.env` stays forbidden.

   > **Later (2026-12-25, before 0.3.6):** the platform may have no answer: a container's user whom
   > no file names, with `HOME` not set. `expanduser` then hands back the `~` it was given, and
   > `homedir()` throws; Python made a folder named `~` in the working directory, and JavaScript
   > ended every command that looks for a profile in exit 1, a defect. There is no home place then:
   > a name is looked for in the project and in the skill, and `profile save` and `import` write to
   > `./.thai-docx/profiles/` and say so (`"where": "project"`).
7. Document properties hold only what front matter supplies — no OS user name, no host name, no
   clock. A profile adds nothing to them.
8. Output and logs carry counts, verdicts and settings, never document text.

   > **Later (2026-09-27, the review of 0.3.0):** a name the file supplies — a part's, a font's —
   > is document text an agent reads; it is shown with letters, digits, spaces and `-_./()[]+&,`
   > only, others as `?`, at most 64 characters (D-10). And at most 20 findings and 20 warnings
   > of a code are listed, the rest counted, so a file cannot make its answer megabytes long (D-11).

   > **Later (2026-10-03, the review of 0.3.3):** a file in a profile folder supplies a name too.
   > `profile list` shows a stem that is not a name — one no command takes — as above, with an
   > error, and does not read the file; a title is shown as above; at most 100 rows of each place
   > are listed, in the order of the names' code points, the rest counted and not read.

   > **Later (2026-10-08, the review of 0.3.4):** three more names came from a file whole: an
   > import's id that is not a name, in the error that refuses it; an element `repair` refuses as
   > nested too deep; and a profile file named in bytes that are not UTF-8, which Python could not
   > sort and Node showed as `?`. Each is shown as above, a file name read as UTF-8 reads it
   > (U+FFFD), and every list of names both implementations sort — a folder's files, a package's
   > parts — is in the order of their code points.

   > **Later (2026-12-25, before 0.3.6):** the listing counts findings, and one finding could hold
   > any number of the file's values: a settings part that declares its compatibility mode 20,000
   > times put each of them into the one message, 1.3 MB from a file of 17 KB. A message shows three
   > values of a setting, the rest counted. And `build` did not hold a name to this item at all: a
   > tag, a label, a link's scheme, a heading style's declaration and a picture's path came from the
   > Markdown into its refusals and warnings whole, and a picture pasted as `data:` came with every
   > byte of itself. Each is shown as a name from a .docx is: of a long path the end, where the
   > file's own name stands; of an address the start, its `https:` as it is written. What is shown
   > as `?` is found by the line the message gives. Nor did `build` count: 30,000 link definitions
   > nobody used were an answer of 4.2 MB. It lists twenty warnings of a kind and counts the rest in
   > `warnings_omitted`, as `check` does. All it says of the Markdown is one code, so a kind is what
   > a warning says, whatever line, name or number it says it of: counted by the code, twenty
   > formulas would hide every other warning. The findings of a build its own check stops, one for
   > every run the defect touched, are listed and counted as `check` lists and counts them.
9. Before parsing a .docx it did not write, the checker refuses XML carrying a DOCTYPE and caps the
   decompressed size. `repair` never writes a file its checker finds a fault in that the input did
   not have; a part whose finding lies inside a comment or CDATA is left as it came, and the finding
   stays under `remaining` with a warning saying why.

   > **Later (2026-10-08, the review of 0.3.4):** "a fault the input did not have" is counted: one
   > more finding of a code in a part than the input had is one, though the part had that code
   > before. The guard compared the codes of each part as a set (D-01).

   > **Later (2026-12-27, before 0.3.6):** two findings can be the file's own though it had fewer of
   > them. Two runs side by side that differed only by what is repaired — a mark or a twin one of
   > them lacked, a `<w:noProof/>` it had — are the same once it is written, finding `4`: a word
   > split in the file as it came, for no cut leaves two runs alike. It is reported in `remaining`,
   > with a `split-word` warning, and is not a fault the repair made. A run that python-docx adds to
   > a paragraph this skill built is that case, and was refused as a defect. So was a run cut
   > between two characters nobody sees, one `invisible` before and one for each piece after: in a
   > part that had one they are the file's own, for the text is compared character by character. In
   > a part that had none, one is the repair's, and nothing is written.

   > **Later (2026-09-27, the review of 0.3.0):** the caps counted bytes only, and 100 KB of zip
   > held 13 million empty elements under all of them, which ran Node out of memory with no JSON.
   > More than 3,000,000 elements in the XML read — counted on the bytes, the same count in both
   > implementations — is refused as `size` (D-04).

   > **Later (2026-12-25, before 0.3.6):** the same caps hold a document this skill builds, and were
   > met there only once all of it was made: 40 KB of a wide header and one-letter rows asked for 18
   > million cells, and one address of 100,000 characters on a thousand links took 3.4 GB before it
   > was refused. A build now stops where a part of it passes 32 MiB, counted as it is written, and at
   > the table row that passes the 220,752 cells a part can hold, before a cell is read. Neither
   > refuses a document that was built before: only what the part is certain to hold is counted.
10. Fixtures, evidence and any profile shipped in this public repository use synthetic content only.
11. **Writes a value into markup only escaped, at the point it is written.** A value that reaches a
    field instruction — a table or figure label — refuses `"` and `\`, which the field syntax would
    read as its own. A font name given to `repair` is checked and escaped like one given to `build`.
12. **Links** are written only with the scheme `http`, `https` or `mailto`, in any case. A link with
    no scheme (`#top`, `other.docx`) is written as it is today. Any other scheme stops the build with
    exit 2 and the line.
13. **A profile name** is Unicode letters, digits, `-` and `_`, and nothing else. A name that shadows
    a profile the skill ships is saved with a warning naming what it hides.

Decided at the same time, and recorded here so that one record answers the review:

- **Same bytes on the same Unicode version** (amends 0008). `references/limits.md` states that
  output is byte-identical between the implementations when their runtimes share a Unicode
  version, and names the constructs that depend on it. Shipping the tables the parser needs as an
  asset both implementations read — which could move golden bytes — is weighed for 0.3.
- **A numbered list may start at `0`**, in both numbering modes (C-02). No golden starts at `0`, so
  no golden moves.
- **`พ.ศ.` cut into several runs** (B-05) waits for the five-application reading after 0.2.1 is
  tagged; any change is 0.3's, because it moves bytes.
- The guide's examples save profiles as `my-thesis`, not `thesis` (E-02, A-03).
- The three readings of 2026-09-24 are one evidence record, short, naming what was found and
  what was run, not who or what ran it.

Left out on purpose: sandboxing the scripts, as in 0011 and 0030 — that is the client's job; a
setting or variable that moves the profile directories; refusing a relative link or an anchor,
which would stop every hand-made table of contents; and changing the build's bytes in 0.2.1 — a
limit that needs a byte change waits for 0.3 and its own five-application reading.

## Why

0030's reason stands: a limit a person has to remember is a limit that drifts, so each is held by a
test with a planted violation and a clean input, in both implementations. What the review showed is
that a limit written as a list of *places* ("reads images from the tree") leaves out the *kind* of
thing read — a FIFO, a file of any size, the file being written — and a limit written as a list of
*characters* leaves out the rest of their class. So the limits now name the class: regular files
with a ceiling, Unicode scalar values, format characters as a category, schemes by allowlist.
A refusal with exit 2 and a line number is what the parser already does for HTML outside its list
(0022); links and text now answer the same way, so an agent reading the output learns one shape.

## Expires when

A client needs the scripts to write somewhere else, profiles must be fetched from a service rather
than handed over as files, a document needs a link scheme outside the three, or the implementations
carry their own Unicode tables (then 0008's amendment falls away).
