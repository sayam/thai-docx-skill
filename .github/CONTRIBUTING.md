# Contributing to thai-docx-skill

Thank you for helping. This page is for changing the skill; to use it, read the
[user guide](https://github.com/sayam/thai-docx-skill/blob/main/docs/guide/en.md)
([ภาษาไทย](https://github.com/sayam/thai-docx-skill/blob/main/docs/guide/th.md)). Everyone who
takes part follows the [code of conduct](https://github.com/sayam/thai-docx-skill/blob/main/CODE_OF_CONDUCT.md); how decisions are made is in
[GOVERNANCE.md](https://github.com/sayam/thai-docx-skill/blob/main/GOVERNANCE.md).

**Read [`docs/rules.md`](https://github.com/sayam/thai-docx-skill/blob/main/docs/rules.md) first.**
It holds the rules a change is decided by — what this skill answers for, what leaves it, what it
must never introduce, and the compatibility contract the five office applications are held to.
Against a rule means the change is not made, and the reason is written down. The Thai in that file
is the rule; the English below it is a translation for reference. A decision record says how a rule
was applied; it does not overrule one.

## Ask first, in an issue

Open an [issue](https://github.com/sayam/thai-docx-skill/issues) before a large change, and
always for a Word file that renders wrong: attach a synthetic Markdown file that shows it,
the flags, the application and its version. Never attach a real person's document. A
security problem goes to private reporting instead (`.github/SECURITY.md`).

## Set up

```sh
python3 tools/gates_doctor.py                                   # the gates
python3 -m venv .venv && . .venv/bin/activate                   # the tools stay out of the system Python
python3 -m pip install --require-hashes -r requirements/dev.txt
(cd tests/js && npm ci --ignore-scripts)                        # the CommonMark reference and ESLint
python3 -m pytest -q tests                                      # the suite
python3 -m ruff check skills/thai-docx/scripts tools tests      # the Python lint
tests/js/node_modules/.bin/eslint --config tests/js/eslint.config.cjs js   # the JavaScript lint
python3 -m coverage run -m pytest -q tests && python3 -W error -m coverage combine -q && python3 -m coverage report
python3 tools/run_mutants.py                                    # every mutant in tools/mutants.yaml killed
```

The hashes in `requirements/dev.txt` are those of the Linux x86_64 wheels CI installs; on macOS,
Windows or Linux on ARM, pip refuses them. Work in a Linux x86_64 container or virtual machine
there — the skill itself runs anywhere, only the development tools are pinned this way.

The gates come from [verifiable-gates](https://github.com/sayam/verifiable-gates). The doctor
also refuses a `tools/` file that differs from what was installed (`tools/installed.json`).

CI runs `scans`, `commits`, `tests` (at least 97% coverage, branches included), `lint` (the
coding standards below), `deps` (the dependencies below), `pr-description` (a description
credits nobody who did not sign) and `tests-newest` (the suite on the newest Python and Node the
skill promises) on every pull request; `main` takes a change only when all seven pass and CodeQL raises no alert of medium severity or higher
(below, "Static analysis"), and a contributor's pull request also needs a code owner's approval (`.github/CODEOWNERS`,
`docs/adr/0018`).

## Coding standards

- **Python** follows [PEP 8](https://peps.python.org/pep-0008/) as ruff checks it: pycodestyle's
  errors and warnings (`E`, `W`) with lines of at most 150 characters — where the code already
  stood — plus pyflakes (`F`) and bugbear (`B`). `ruff.toml` holds the settings.
- **JavaScript** in `js/` follows ESLint's recommended rules (`@eslint/js`). Each part is linted
  with the names the other parts give it in the bundle (`tests/js/eslint.config.cjs`). An exception
  is an `eslint-disable-next-line` comment on that line, with its reason. The generated
  `scripts/thai_docx.js` is not linted.
- The `lint` job runs both on every pull request, and fails on any finding.

## Dependencies

- **At run time: none.** The skill uses the Python standard library, or one JavaScript file that
  needs only `TextEncoder` and `TextDecoder` (`docs/adr/0008`). A change that adds a run-time
  dependency is a change of design and needs a decision record first.
- **For development** (tests, lint, coverage, the CommonMark reference): a tool is taken only if it
  has an OSI-approved licence compatible with MIT and is actively maintained.
- **How they are obtained:** Python tools only through `requirements/dev.txt` with
  `--require-hashes` (its header says how to refresh a hash); npm packages only through
  `tests/js/package-lock.json` with `npm ci --ignore-scripts`; GitHub Actions only pinned by commit
  SHA, and container images only by digest, with the version in a comment. The gates
  `ci-tools-hash-pinned` and `actions-sha-pinned` refuse anything else.
- **How they are updated:** by hand, in a pull request of its own that names the new version and
  its hash. No bot opens update pull requests; Dependabot alerts are on and are read.
- **How they are checked:** the `deps` job checks every push and pull request against the OSV
  database for known vulnerabilities and malicious packages, and a finding fails it. `deps` is
  required before merge.
- **Thresholds:** a known vulnerability in a dependency is fixed in the times `SECURITY.md` sets
  for its severity: critical within 7 days, high within 14, medium within 30, low within 90, and
  never after the disclosure date. A licence finding is fixed by removing the dependency.
- **No release** is made while a finding is open: the release workflow runs the same check on
  the tag.

## Static analysis

CodeQL's security-extended queries run on every pull request and push to `main` and weekly
(`.github/workflows/codeql.yml`). A pull request with an open alert of **medium security severity
or higher** cannot merge. Lower alerts are triaged within 30 days. An alert is dismissed only with
a written reason why it is not exploitable here; the reason stays on the alert.

## Where things are

- `skills/thai-docx/` — the skill itself; the only part that ships
- `js/` — the sources of `scripts/thai_docx.js`; `python3 tools/bundle_js.py` builds it
- `tests/` — the suite; `gates.yaml` names the gate each test file holds
- `docs/rules.md` — the rules a change is decided by, in Thai, with an English translation
- `docs/guide/` — the user guides, in Thai and English
- `docs/adr/` — the decision records; `docs/adr/README.md` is their index
- `docs/evidence/` — what each gate was seen to catch
- `docs/handoff/` — the diagnosis this skill started from, kept verbatim
- `docs/templates/decision.md` — the shape of a new record
- `SOURCES.md` — the sources the records cite, by id
- `tools/` — verifiable-gates 0.10.0 (Apache-2.0), plus this project's
  `bundle_js.py`, `gen_settings_docs.py`, `lint_commit_authors.py`, `lint_pr_body.py`, `measure_xml_names.py`, `oracle_set.py`, `package_skill.py`,
  `render_libreoffice.py` and `run_mutants.py`, and `mutants.yaml`, the mutants it runs

Only `skills/thai-docx/`, the README, the licence, the changelog, `PROMPT.md` and `PROMPT.th.md` reach a user;
the rest is marked `export-ignore` (`docs/adr/0018`).

## What a pull request carries

- **Both implementations.** Every behaviour exists in Python (`skills/thai-docx/scripts/thai_docx/`)
  and JavaScript (`js/`, bundled by `python3 tools/bundle_js.py`) with the same bytes out
  (`docs/adr/0008`). The parity tests in `tests/test_js_parity.py` hold them together; add a
  case for what you change, with the value where the two runtimes' types differ (a whole
  float, a path not in normal form).
- **A test that fails without the change.** Plant the defect your change prevents and watch
  the test go red before you call it held — then write that defect down as a row of
  `tools/mutants.yaml` (the file, the text to find there once, the text to put in its place, the
  test, and the ledger row or gate it holds), so it is planted and goes red again on every pull
  request and at the tag (`docs/adr/0042`). `python3 tools/run_mutants.py` runs the list,
  `--only ID` the row you are writing; the workflows run it in eight parts, `--part N/8`.
- **A fixed finding is a row, and a `Fixed` line names its test.** Add the finding to
  `tests/regressions.yaml` with its class and its test, and name the test in the changelog's
  `### Fixed` line as `tests/<file>.py::<test>` — a fault is closed by what holds it closed, not
  by the change (ADR 0041).
- **Goldens change only on purpose.** `tests/golden/` is byte for byte what the build gives.
  A refactor leaves them alone; a change that alters them rebuilds them, says which parts
  changed and why, and asks for the files to be opened in Word 365 for Windows, the reference
  application.
- **Settings through the registry.** A new setting is one entry in `settings.py` and
  `js/45-settings.js` (`docs/adr/0028`); run `python3 tools/gen_settings_docs.py` to
  regenerate `references/settings.md`.
- **SKILL.md stays small.** It must stay within 12,000 bytes; move tables into
  `skills/thai-docx/references/` rather than raise the ceiling, and link every reference.
- **A record for a decision.** A change of design is an ADR in `docs/adr/`, numbered next
  without gaps (below, "Add a decision"); a record is restated by a new one, never
  edited into something else.
- **Evidence for a new gate.** A gate in `gates.yaml` shows its planted defects red: in a file in
  `docs/evidence/` it names as `proved_by`, or in a test of its own that plants them and fails
  without the fix.
- **SPDX lines on a new source file.** A new file in `js/`, the Python package, `tests/` or this
  project's tools starts with SPDX comment lines: `SPDX-FileCopyrightText: <year> <your name>`
  — you keep the copyright of what you write; add your own line to a file you change substantially —
  then `SPDX-License-Identifier: MIT` (`tests/test_licensing.py`).
- **Synthetic content only** in fixtures, evidence and examples — no real people, documents or
  institutions.

## How a pull request is reviewed

Every pull request is reviewed by a code owner before it merges; the maintainer's own pull
requests are reviewed against the same list by the maintainer and by the required checks
(`scans`, `commits`, `tests`, `lint`, `deps`, `pr-description`, `tests-newest`) and CodeQL's alerts ("Static analysis" above). A
review looks at:

1. **The claim.** The description says what changes for a user and why; a design change links
   its ADR.
2. **The test that went red.** A new or changed test fails without the change — the pull request
   says how that was seen, and a row of `tools/mutants.yaml` shows it again — and passes with it.
3. **Both implementations.** Python and `js/` change together; the bundle is regenerated; parity
   holds.
4. **The goldens.** Unchanged, or changed on purpose with the parts named and a request to open the
   files in Word 365 for Windows.
5. **The limits of ADR 0040.** No network, subprocess, `eval`, environment read or new write path;
   input from a user, an agent or a file is checked against an allowlist before use. A change that
   moves a boundary updates `docs/assurance-case.md`.
6. **What the agent reads.** SKILL.md and `references/` stay true (the tests say so) and SKILL.md
   stays within 12,000 bytes; wording an agent follows is changed only with a note of how it was
   tried on an agent.
7. **Documentation.** The user guides, the settings reference and the CHANGELOG say what changed.
8. **Dependencies and workflows.** New CI tools are pinned by hash and actions by commit SHA;
   workflow permissions stay least-privilege.

A reviewer approves, asks for changes with the item number, or explains why the change is declined.
Nothing merges with a failing required check.

## Add a decision

1. Copy `docs/templates/decision.md` to `docs/adr/NNNN-short-slug.md`, taking the next number —
   no gaps, no repeats.
2. Add its row to `docs/adr/README.md`. The doctor is red until you do.
3. Give every outside source it leans on a row in `SOURCES.md` and cite it by id, as `[S1]`.
4. A record that replaces an older one says `Supersedes: NNNN`, and the older one gets
   `Superseded by: NNNN` — the doctor reads both sides. A record that changes part of an older one
   says `Amends: NNNN (what)`, and the older one gets `Amended by: NNNN (what)` — the tests read
   both sides (`tests/test_adr_amendments.py`).
5. An accepted record is never rewritten. When a sentence of it stops being true of the code, it
   keeps its words and gains a dated line beneath them, `> **Later (YYYY-MM-DD):** what holds now`.

## Before a release

`python3 tools/oracle_set.py OUT_DIR` writes the documents to open in the five office
applications — each variant once for every application it is opened in (`sample-auto` in Word 365
for Windows only, ADR 0036), named `<variant>-<application>.docx`, byte for
byte the goldens — and `CHECKLIST.md` to tick (`docs/adr/0012`). Its `read` column says whether
the page as drawn shows an item (`page`: a PDF the application exports shows it too) or only the
application open does (`open`: typing, editing, updating fields, proofing marks, the status bar);
`python3 tools/render_libreoffice.py OUT_DIR --match '*-libreoffice_writer.docx'` exports what
LibreOffice draws, with complex text read as Thai. Word 365 for Windows is the
reference. `python3 tools/package_skill.py --tag vX.Y.Z` must pass — it refuses the tag until
`docs/evidence/*-what-vX.Y.Z-was-read-in.md`, the record of that version, names every golden's sha256
on the line that names its file, so a change of bytes may reach `main` before the reading, never a
release — and until the commands of the README and of the install and command-line guides name
that release only: the archive, its attestation bundle, the tag and the pin. The README's Status
opens with that version and links its reading record first, and the changelog's heading and
`CITATION.cff` name one day; what is wrong is said line by line.
Tag with `git tag -s vX.Y.Z`, annotated and signed with the key in `.github/allowed_signers`:
`release.yml` builds nothing from a lightweight tag or one signed with a key the file or @sayam's
account does not hold, and a pushed `v*` tag cannot be moved or deleted (SECURITY.md, *The tag*).
Publishing the release runs `release.yml` on the tag. To run it again for a tag that exists, run
it on the tag itself — `gh workflow run release.yml --ref vX.Y.Z -f tag=vX.Y.Z` — since the
attestation names the ref the run started on and a run from a branch is refused.

## Commits

Conventional Commits, a subject of at most 72 characters, signed off with `git commit -s`
(DCO 1.1), and no assistant trailers such as `Co-Authored-By` (`docs/adr/0013`). Check a
branch with `python3 tools/lint_commits.py --range main..HEAD`. Pull requests are merged by
rebase, so each commit should stand on its own.

**No line of a commit message credits a tool for the change.** What is refused is the line's
shape, not a list of tools: a trailer whose key is a credit (`Co-authored-by:`, `Generated-by:`,
`Assisted-by:`, `AI-Assistant:`, any `*-Session:`), a line that opens with a credit verb and
`with`, `by`, `using` or `via` before a name ("Generated with …", "Created by …", "สร้างด้วย …"),
also with words before the verb or between it and its name ("Lovingly hand-crafted together with …",
"Written with the help of …", "สร้างโดยใช้ …"), or a link alone on its line to a session, with an id after the path word. Check a branch with
`python3 tools/lint_credit_lines.py --range main..HEAD`.

**A commit is written under an address that signed it.** The address in its author field is the
address of one of its `Signed-off-by:` lines, read from the message's last paragraph: the author
a history shows is a person who certified the change. Every sign-off is by the author or the
committer; a line from anybody else is named. The committer is not otherwise held to this, and
neither is a merge commit. A commit made under
another address is put right, by the person who wrote it, with
`git commit --amend --reset-author -s`. Check a branch with
`python3 tools/lint_commit_authors.py --range main..HEAD`.

**A pull request's description is held to the same rule.** It credits nobody who did not sign: no
line opens with a credit trailer, with an assistant's "Generated with …" footer under any name,
or with a link to its session. Turn the footer off in the tool that writes it, or delete
it before you open the pull request. Saying what the rule refuses is fine — a mention inside a
sentence, or quoted in backticks, opens no line. The `pr-description` check runs when a pull
request is opened or pushed to, and again each time its description is edited, which is how a
refused one is fixed. Check yours with `python3 tools/lint_pr_body.py --file description.md`.

## License

By contributing you agree that your contribution is licensed under the MIT License of this
repository (`LICENSE`); files under `tools/` keep the licenses `tools/LICENSE` names.
