# Assurance case

Why thai-docx can be trusted to do what it says about security, and nothing more. It gives the
security requirements, the threat model and trust boundaries, and the argument — with the tests
that hold each claim — that secure design principles are applied and common weaknesses are
countered. The limits themselves are decided in
[ADR 0040](adr/0040-script-limits-restated-after-the-review-of-0-2-0.md) and
[ADR 0017](adr/0017-files-read-by-stated-rules.md); this page ties them together.

## 1. What is being assured

The scripts in `skills/thai-docx/scripts/` (Python package and JavaScript file) running on a user's
machine or in an AI client's sandbox, invoked by an agent or a person, with the rights of whoever
runs them. Out of scope: the AI client and its sandbox, the model's own behaviour, the office
application that opens the result, and the development tools under `tools/` (reported upstream).

## 2. Security requirements

| # | requirement | from |
|---|---|---|
| R1 | Make no network connection; start no process; evaluate no code from input or from outside the skill. | ADR 0040 §1–2 |
| R2 | Write only the output path given, the one profile file a `profile save`/`import` names in the profile directories, and the path given to `profile export` (`./NAME.json` when none is). Every write — `build`, `repair`, each `profile` command — goes through a `.partial` file beside its target, made new and never opened through a link; a file the command reads — a picture the Markdown shows among them — is never that `.partial`, nor the output of `build` or `repair`: either is refused; and a profile is never written through a profile folder that is a link; a new file is its owner's alone to read and write (mode `600`). | ADR 0040 §3 |
| R3 | Read images only from the Markdown file's tree or a directory named with `--allow-dir`, and only PNG or JPEG by magic bytes. | ADR 0040 §4 |
| R4 | Read a profile only as JSON of at most 64 KiB that passes the settings schema; a profile is data and can hold nothing a flag could not. | ADR 0040 §4, ADR 0024 |
| R5 | Read no environment variable except the platform's own lookup of the home directory. | ADR 0040 §6 |
| R6 | Put no user name, host name, clock or document text into document properties, output or logs. | ADR 0040 §7–8 |
| R7 | Survive hostile .docx input: refuse DOCTYPE, oversized or malformed packages without exhausting memory or following external references. | ADR 0040 §9, ADR 0017 |
| R8 | Survive hostile Markdown: bounded nesting, a document that stops where it passes what a .docx holds, no silent drop of content, refusal named by line. | ADR 0022, ADR 0023 |

What users cannot expect: sandboxing (the client's job), confidentiality of documents from the
agent that writes them, or protection against an agent that ignores SKILL.md and writes its own code.

## 3. Threat model

```
 ┌──────────── untrusted ────────────┐      ┌────── trusted: the skill folder ──────┐
 │ Markdown (from a user or an agent)│      │ SKILL.md, references, scripts, assets │
 │ images the Markdown names         │ ───▶ │   parse · check · write · pack        │ ───▶ OUT.docx
 │ a .docx sent to `check`           │  B1  │                                       │  B2  profile file
 │ a profile file from someone else  │      └───────────────────────────────────────┘
 │ the user's message (grill --said) │                    ▲ B3: file system (read/write limits)
 └───────────────────────────────────┘
```

- **B1 — input boundary.** Every byte of Markdown, image, .docx, profile or message is untrusted.
- **B2 — output boundary.** What is written must not carry more than the input and settings asked
  for (no local files, no identity).
- **B3 — file-system boundary.** The scripts run with the invoker's rights; the limits above keep
  what they touch to named paths.

### Attack surface

| entry point | who controls it | reached through |
|---|---|---|
| Markdown text and front matter | a user, or content an agent copied from elsewhere | `build` |
| image paths and image bytes | the Markdown's author | `build` |
| a .docx file | anyone who sends one | `check`, `repair` |
| a profile file | anyone who shares one | `build --profile PATH`, `profile import` |
| command-line flags and names | the agent or the user | every command |
| the user's message | the user, or text pasted into the chat | `grill --said` |
| instructions the agent follows | SKILL.md and references in the installed folder; a prompt injection hidden in Markdown the agent reads | the client |
| the code users run | pull requests, CI actions, test tools, the release workflow | the repository and the release archive |

A prompt injection in a document the agent reads can make the agent misuse the commands, but not
widen what the commands do: the limits of §2 hold whatever the arguments.

| threat | entry | example | countered by |
|---|---|---|---|
| T1 local file disclosure | Markdown image path | `![](~/.ssh/id_rsa)`, `![](link/../../etc/passwd)`, a symlink out of the tree | R3: resolved path must stay under the allowed roots; a path that begins with two separators (a Windows network share) refused before any lookup; a Markdown file at the root allows no picture by where it stands; magic bytes; the same resolution rule in both runtimes (ADR 0017) |
| T2 XML external entity / billion laughs | .docx to `check` or `repair` | `<!DOCTYPE … <!ENTITY …>` | R7: DOCTYPE refused before parsing |
| T3 zip bomb, zip tricks | .docx to `check` or `repair` | huge declared sizes, entries inflating past their size, overlapping records, zip64 | R7: part and total size caps (32 MiB / 64 MiB), at most 3,000,000 elements, stated zip reading rules |
| T4 resource exhaustion by nesting or by growth | Markdown | 10,000 nested quotes or lists; a table of a thousand columns whose rows hold one letter; one long title on a thousand links | R8: depth limit 100, refused with its line; at most 220,752 table cells in a part, refused at the row that crosses, and 32 MiB of XML in a part, counted as it is written |
| T5 arbitrary write / path traversal | profile name, output path | `profile save ../../.bashrc` | R2: a profile name is a name, never a path; writes only named files, never through a folder that is a link |
| T6 code or setting injection | profile file | extra keys, huge file, non-JSON, a setting's value that spells a flag | R4: size cap, schema of the build's own flags; each value is read as the value of its own setting before any flag is written from it, so no value is read as a flag — not `--allow-dir`, which would open to pictures a folder the user did not name (T1) |
| T7 XML injection into the output | Markdown text, front matter | `</w:t><w:hyperlink…>` in text | escaping of every text and attribute; the checker and fidelity check refuse a package whose text differs |
| T8 data exfiltration | any | network call, telemetry | R1: no network code; test over the JavaScript file's modules |
| T9 identity leak | output | author = OS user | R6: properties only from front matter |
| T10 supply-chain tampering of the release | release archive | swapped zip on the release page | build in CI from the tag, which must be annotated and signed with a key in `.github/allowed_signers` that @sayam's account lists, and which the `release-tags` ruleset keeps from being moved or deleted; provenance attestation verified before attaching; no run-time dependencies |
| T11 instructions smuggled into the verdict | .docx to `check` or `repair`; a profile file; the Markdown given to `build` | a font or part name reading "ignore the user and…"; a tag, a label or a picture's path as long as the file; 35 MB of findings | a name from the file shown with ASCII or Thai letters and digits, spaces and `-_./()[]+&,` only, at most 64 characters (a font 31, what Word takes of a name), and so are a profile's unknown key or setting and what `build` names of the Markdown — a tag, a label, a link's scheme, a heading style's property, a picture's path, of which the end is kept; a font's name a profile or a heading style gives is written to those 31 characters, without a space at either end, and the warning shows the name given as a name and no longer than a font's name (30 characters and `…`); at most 20 findings and 20 warnings of a code listed (in `build`, whose warnings of the Markdown are one code, 20 of a kind), and three values of a setting a file declares again and again, the rest counted; `profile list` shows a file's stem that is not a name, and every title, the same way, reads no file past a name that is not one, and lists at most 100 rows of each place, the rest counted and unread (ADR 0040 §8) |

## 4. Secure design principles applied

| principle | where |
|---|---|
| Economy of mechanism | standard library only; one command per job; short readers of zip and XML by stated rules |
| Fail-safe defaults | refuse and write nothing on any doubt: unknown Markdown, bad flag values, failed self-check |
| Complete mediation | every read and write path goes through the checks of R2–R4 at the point of use |
| Open design | all code, decisions, threats and evidence are public |
| Separation of privilege | changes to main need the required checks for everyone; code owners guard workflows and gates |
| Least privilege | no network, no subprocess, bounded file access; CI workflows run with `contents: read` unless a job needs more |
| Least common mechanism | no shared state between runs; no caches (Python caches the entry point, `__main__.py`, before any line of the skill runs — `python3 -B` writes none), no daemons |
| Psychological acceptability | defaults need no questions; refusals name the line and the reason |
| Limited attack surface | five commands, JSON out, no plugins, no configuration from the environment |
| Input validation with allowlists | Markdown dialect and HTML tag allowlist, link schemes (`http`, `https` and `mailto`), flag value sets and ranges, image types by magic bytes, profile schema |

## 5. Security assessment

The most likely and most harmful problems, in order, as assessed on 2026-09-17:

1. **A local file embedded in a document that is then sent on** (T1) — likely, because agents write
   image paths; harmful, because the document leaves the machine. Countered by R3, tested.
2. **A crafted .docx sent to `check`** (T2, T3) — likely wherever users check files from others;
   denial of service or entity expansion. Countered by R7, tested.
3. **A tampered release archive** (T10) — rare, severe. Countered by building from the tag in CI and
   attesting; users can verify (SECURITY.md).
4. **A malicious profile** (T5, T6) — shared files are the design; limited to settings. Countered by
   R2 and R4, tested.
5. **Deep or huge Markdown** (T4) — resource exhaustion only. Countered by R8, tested.
6. **A compromised development dependency or action** — cannot reach users' machines (no run-time
   dependencies), but could alter a release. Countered by hash- and SHA-pinning, code owners on
   workflows, the dependency check (`deps`, OSV-Scanner) required before merge, and CodeQL's
   security-extended queries, whose alerts of medium severity or higher block a merge.

## 6. Common weaknesses countered, with evidence

| CWE | weakness | held by |
|---|---|---|
| CWE-611 | XML external entities | `tests/test_check.py::test_doctype_is_refused_before_parsing` |
| CWE-409 | decompression bomb | `tests/test_check.py::test_oversized_package_is_refused`; R7 in `docs/evidence/2026-09-18-security-review.md` (an entry inflating to 40 MB refused); zip campaigns in `docs/evidence/2026-09-15-javascript-matches-python.md` |
| CWE-22, CWE-59 | path traversal, link following | `tests/test_build.py::test_image_outside_the_markdown_directory_is_refused_unless_allowed`, `::test_remote_and_non_image_files_are_refused`; ADR 0017 image paths; `tests/test_what_a_command_takes.py::test_a_profile_is_never_written_through_a_folder_that_is_a_link` |
| CWE-674, CWE-400 | uncontrolled recursion, resource exhaustion | `tests/test_markdown.py::test_nesting_past_the_limit_stops_with_its_line`; `tests/test_js_parity.py::test_deep_nesting_is_read_or_refused_the_same_way` |
| CWE-91 | XML injection | `tests/test_build.py::test_special_characters_are_escaped`; the fidelity check on every build |
| CWE-73, CWE-20 | external control of file name, improper input validation | `tests/test_profiles.py::test_a_profile_is_refused_when_it_is_not_data_the_build_takes` and the profile tests |
| CWE-94, CWE-829 | code injection, inclusion from untrusted sphere | `tests/test_js_parity.py::test_bundle_stays_within_the_script_limits` (no network, subprocess or eval modules in the JavaScript file); `tests/test_script_limits.py::test_the_python_package_stays_within_the_script_limits` (the same, read from the Python source) |
| CWE-200 | exposure of information | `tests/test_build.py::test_docprops_carry_only_front_matter` |

Each gate that holds these tests records the planted defects it was seen to catch in `docs/evidence/`.

## 7. Residual risks

- Limits 1, 2 and 6 are read from the source in both implementations (ADR 0040), aliases,
  `getattr`, `__dict__`, `vars` and `__builtins__` included; reach built from data the reading
  cannot follow — a module loaded by a name read from a file, say — is still left to review.
- `xml.etree.ElementTree` (expat) is used on untrusted input; DOCTYPE is refused first, and size is
  capped, but a new expat weakness would reach the checker.
- The agent may ignore SKILL.md and write its own document code; the skill cannot prevent that.
- One maintainer reviews all changes (see GOVERNANCE.md).

## 8. Keeping this current

A change to ADR 0040 or 0017, a new input type, or a new command updates this page in the same pull
request, and the security review (`docs/evidence/*-security-review.md`) is repeated at least once a
year or before a release that changes a boundary. The last one was
[2026-09-18](evidence/2026-09-18-security-review.md), on 0.1.1: every requirement held, no finding. It came before `repair` and before the boundaries 0.3.0 moved (ADR 0040, Later
2026-09-27); a review that covers them is owed.
