# Profiles: settings a user keeps, shares and uses again

Read this when the user asks to save settings, to use saved settings, or to take someone
else's (SKILL.md, Profiles). A profile holds settings and nothing else; it can hold nothing
a flag could not.

## The commands

`thai_docx` here stands for `python3 <skill>/scripts/thai_docx`, or `node <skill>/scripts/thai_docx.js`.
Fill in what is in capitals; what is in `[ ]` can be left out.

```text
thai_docx profile list                       # every profile found, and which one wins
thai_docx profile show NAME                  # its settings, and the settings a build resolves
thai_docx profile save NAME [flags]          # the flags as a profile of the user's own
thai_docx profile save NAME --from OTHER [flags]   # start from another profile
thai_docx profile save NAME --from OTHER --default toc,size   # …with those settings back to their defaults
thai_docx profile save NAME [flags] --project      # for this project, not the user
thai_docx profile export NAME [OUT.json]     # the file to send to someone
thai_docx profile import FILE.json [--name NAME] [--project]
thai_docx build IN.md OUT.docx --profile NAME|PATH [flags]
```

Each prints one JSON line beginning `"ok"`. `save`, `show` and `import` add the `"path"` written
or read, the `"settings"` and the `"sha256"` — the same profile gives the same sha256 in both
runtimes — and `"replaced"`, with a `"warnings"` line, when the file took the place of one;
`"shadows"`, with a `"warnings"` line, when it now hides a profile of that name further down the
search (`"skill"` or `"home"`).
`list` gives `"profiles"` — at most 100 rows of each place, by name, and `"omitted"` with the count
of each place that had more; a file whose stem is not a name is listed with an `"error"` and not
read, and a title is shown as a name from a file is (letters, digits, spaces and `-_./()[]+&,`,
others `?`, at most 64 characters). `export` gives the `"path"` written and `"share"`.

A build with `--profile` says nothing of a setting the profile gave that the document had no use
for — "changed nothing" and "reached no" are said of a flag typed after the profile only, as the
user asked for it. A profile's `font` longer than the 31 characters Word reads, or beginning or
ending with a space, is said either way: the build writes it without a space at either end and cut
to those 31, and names, under `--font`, the name given and the name it wrote.

## What to tell the user

- **Saving:** say the name, where it was written, and that `--profile NAME` uses it. When
  `"replaced"` is true (`save` or `import`), pass on its warning: it replaced the profile of that
  name. When `"shadows"` is there, pass that one on too: `--profile NAME` and `grill from NAME`
  now take this profile where they took the other. When the user wants the other back, no command
  removes a profile: it is the file at `"path"`, theirs to delete, and once it is gone the name finds
  the other again. `profile save NEW --from NAME` first keeps these settings under another name.
- **Sharing:** `profile export` writes one JSON file, in place of a file already there — at the
  path typed, or `./NAME.json` when none is — and the answer does not say so: give a new name to keep
  the old one. The user sends it by any means; the other person runs `profile import FILE.json`.
  `"share"` in the output is that sentence.
- **Building:** a build that used a profile reports it under `"profile"`; say the name, and
  read the settings from `"settings"` as always.
- **No home directory** (a chat app's container): the saved file is at the `"path"` printed
  — give it to the user to keep, and say to attach it next time. Where the system names no home at
  all, that path is in the working folder, and `"where"` is `"project"`.

## The rules

- **Where a name is found**, first wins: a path (it has `/` or `\`, or ends `.json`), then
  `./.thai-docx/profiles/`, then `~/.thai-docx/profiles/`, then the skill's own.
- **The skill ships one profile, `thesis`** — the most a document asks for, with more than the
  interview asks about. It is an example to copy and change, not a format anyone must follow; say so
  when offering it. `profile save NAME --from thesis` starts a user's own from it, and
  `examples/README.md` says which parts of a document a profile holds and which belong to the
  Markdown itself.
- **`save` and `import` write** to `~/.thai-docx/profiles/` — with `--project`, or where the system
  names no home, to `./.thai-docx/profiles/`. Nowhere else; a name is a name, never a path:
  letters — Thai among them, with its marks — digits, `-` and `_`, 1 to 64 of them, never starting
  with `-`. A file is written whole or not at all: a save that fails leaves the profile that was
  there as it was.
  It is written as `NAME.json.partial` first, so `save`, `import` and `export` refuse to make a
  profile from the file that stands there (exit 2): give the new one another name. A profile saved
  over itself, `save NAME --from NAME`, keeps the title, description, version, source and maintainer
  written in its file; saved under another name, or in the other of those two folders, the new one
  has none of them.
  When `.thai-docx` or its `profiles` folder is a link, nothing is written (exit 2): tell the user
  the path the error names.
- **A profile file is read only up to 64 KiB**, and only when it is a regular file; a larger one is
  refused with "larger than 64 KiB; a profile is settings". It must be UTF-8 JSON whose values have
  the types the settings take; `"schema"` is the integer 1.
- **Precedence:** the defaults, then the profile, then the flags typed after it. A flag can
  only add to a profile; `--default SETTING[,SETTING]` after `--profile` or `--from` takes
  settings out of it first, back to their defaults. A setting that needs another goes out with
  it: `thesis` holds `page_number_on_first`, which needs `page_numbers`, so that profile without
  page numbers is `--default page_numbers,page_number_on_first` — `page_numbers` alone is refused
  with "--no-page-number-first needs --page-numbers".
- **A profile is refused** when it holds a key or a value the build would refuse, naming the
  file and the key. The message is the flag's own, so fix the setting it names.
- **Settings** are the build's own names (`size`, `align`, `page_numbers`, `margins`, …);
  `profile save` writes only what differs from the defaults.
