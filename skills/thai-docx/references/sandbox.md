# No shell: a JavaScript sandbox

Read this when there is no shell to run the command in (SKILL.md, Build a document).

Evaluate `<skill>/scripts/thai_docx.js` as a plain script — it needs no modules, only
`TextEncoder` and `TextDecoder` — and it defines `ThaiDocx`.

```js
const { result, bytes } = ThaiDocx.buildDocument(markdown, [], { "chart.png": pngBytes });
// result is the JSON the command prints; bytes is a Uint8Array .docx, or null when refused
const report = ThaiDocx.checkDocument(docxBytes);
```

The second argument is the flags, e.g. `["--page-numbers"]` — only for what the user asked. Image
keys are the paths exactly as the Markdown writes them. Offer `bytes` to the
user as `report.docx`.

**Only `build` and `check` are here**: no `grill`, no `repair`, no `profile`. When the user asks for one:

- **`thai-docx grill`:** say that its questions need a place where the command runs. Ask none of your
  own: build at once with the defaults and what the user asked for, and say that any setting can be
  changed.
- **A profile to use:** read its JSON — the one the user attached, or `<skill>/profiles/thesis.json` —
  and give each of its `"settings"` as the flag that sets it ([settings.md](settings.md)): the file is
  the same. `--profile` and `--default` are unknown options here, and saving a profile needs the command.
- **A repair:** say that it needs a place where the command runs. `checkDocument` finds what is wrong
  with the file: explain the findings, and if the user has the content, build it anew from Markdown.
