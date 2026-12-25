# Markdown: what the build reads

Read this before writing the Markdown for a document (SKILL.md, Build a document).

CommonMark, plus GitHub's tables, strikethrough, autolinks, task lists and
footnotes.

- **Blocks:** headings `#` to `######`; paragraphs; fenced or indented code; bullet
  and numbered lists, nested; tables (the header row repeats on every page, and is the row a screen reader reads as the column headers, unless `--no-repeat-table-header`, which takes both away);
  blockquotes; `---`; task items `- [ ]` and `- [x]`; footnotes `[^1]`.
- **Inline:** `*italic*`, `**bold**`, `~~strike~~`, `` `code` ``, links, footnote
  references, images. Bold and italic do not open or close where punctuation stands just inside the
  marks and a letter or digit just outside, as in CommonMark: `**หมายเหตุ:**ข้อความ` keeps its
  asterisks, so write `**หมายเหตุ**:ข้อความ`.
- **Links** lead to `http`, `https` or `mailto`, in any case; a link with no scheme (`#top`,
  `other.docx`) is written as it is. Any other scheme (`javascript:`, `file:`, `ftp:`) stops the
  build with its line number. A link's target is written percent-encoded, as Word writes one; its
  text is not. Parentheses nest in a link's destination 32 deep, as cmark reads them.
- **Bare addresses** become links as GitHub finds them: `www.…` and `http(s)://…`, a Thai
  domain too (`www.ตัวอย่าง.ไทย`); an email; `mailto:…`, the prefix included. `ftp://` and
  `xmpp:` stay text. A footnote's label matches in any case, as a link's does.
- **Numbered lists** start where the first number says, `0.` included. The number is typed in Arabic
  digits; `--thai-digits` writes it in Thai ones. A line that opens with `๑.` or `ก.` is text, and two
  such lines are one paragraph (`๑. ยื่นคำขอ๒. รอผล`): write `1.` and `2.`, or put a blank line between them.
- **Images:** local PNG or JPEG only, in the Markdown file's folder or below it. For
  an image elsewhere, add `--allow-dir <that folder>`. No remote images, no SVG. A file name that
  holds a space goes in angle brackets, `![alt](<my picture.png>)`: with a bare space the whole is
  text, and `%20` is not decoded.
- **HTML:** only `<br>`, `<sup>`, `<sub>`, `<u>`, `<kbd>`, and comments (removed), inside the
  text of a paragraph. Any other tag stops the build with its line number: rewrite it as Markdown.
  One of those five alone on its own line is an HTML block, and stops it too: write it on the
  line with the words around it.
- **Characters a reader cannot see** stop the build with their line: the zero-width five, a soft
  hyphen, a direction mark, any other format character, and noncharacters. U+200C and U+200D
  typed between two letters of a complex script other than Thai are text: Persian and Devanagari
  spell with them.
- **Math:** `$…$` and `$$…$$` stay literal LaTeX in code formatting, with a warning.
- **Front matter:** only flat `key: value` lines between `---` lines at the very top;
  `title` and `author` become the document properties, `heading-1` … `heading-6` style
  the headings ([heading-styles.md](heading-styles.md)), and other keys are ignored — one that looks like a heading key but is not (`h1`, `Heading-1`) with a warning. Any
  other shape (lists, nesting) is read as ordinary Markdown text.

**Markdown made from text that already exists** — an HTML page, a report typed elsewhere — needs
CommonMark's own escapes, and nothing of this skill's: a paragraph that opens with `1.` or `1)`
and a space is a list, written `1.` either way; `#`, `>`, `-`, `+` or `*` at the start of a line opens
a heading, a quotation or a list; a line of `---` or `===` just under a line of text makes that line a
heading, so put a blank line between; four spaces or a tab before a paragraph, after a blank line,
make it code, so take them off; `*`, `_`, `[`, `]`, `<` and `` ` `` inside the text may open
formatting. A backslash before the character (`1\.`, `\*`, `\<`) keeps it text, and `|` inside a
table cell is `\|`. The build reads what CommonMark reads, and changes nothing else of it.

A line break inside a paragraph between two Thai characters joins them with no space, so a line
wrapped at a space between them loses that space: `นายสมชาย` and `ใจดี` on two lines are
`นายสมชายใจดี`, and `๑๒` and `๑๕` are `๑๒๑๕`. A break after a `.` that closes a Thai character, before a
Thai character, joins them too: `พ.` and `ศ.` on two lines are `พ.ศ.`. After a comma the space stays.
Do not wrap Thai at a space; one paragraph on one line is always right.

What the build warns about rather than refuses: an image with nothing between the brackets
of `![]`, a link wrapped round an image (`[![alt](p.png)](url)` — the picture is written, its
link is not, and the warning says where it led), a heading level skipped, a link definition nobody refers to, **ำ written the long way
as `ํ` + `า`**, **a Thai mark with no letter before it** (`นำ้`, a vowel or tone mark at the start
of a word), **a letter with two tone marks**, **a letter with two marks that stand in one place**
(two vowels above it or below it, a tone mark with `์`, `ำ` twice), and a paragraph that opens with `ตาราง:` or `รูป:` where a caption would go — the prefix is `Table:` or `Figure:`,
in English, in every language. Entities (`&nbsp;`, `&amp;`) are resolved by CommonMark, so
`&nbsp;` becomes one non-breaking space in the document, not seven characters.

Apart from the order of marks on one Thai letter (the next paragraph), the text itself is never
altered, only reported: `ํ` + `า` looks exactly like `ำ` and is left as
the two characters it is, because no Unicode normalisation joins them — NFKC takes `ำ` apart into
these two, never the other way. Replace them yourself if you meant `ำ`; a reader's search for `ำ`
will not find the long form.

The Thai in the text is read in Unicode's composed form (NFC) before anything else, as the two
implementations must agree on it. That changes one thing: marks typed in another order on one
letter are put in the canonical one — a tone mark typed before `ุ` or `ู` comes after it. The
letters, and what a reader sees, are the same. Text that is not Thai is left exactly as typed. A
label, a header or a footer given by a flag or a profile is read so too; a font's name is not.

A link's title (`[text](url "title")`) is written as the tip Word shows when the link is pointed
at, and a picture's (`![alt](p.png "title")`) as the picture's title beside its alternative text.

Anything else stops the build and names the line, and so do blocks or formatting nested
more than 100 deep. Nothing is dropped silently.

**Where this reading and GitHub's differ, on purpose.** GitHub drops or bends these; the build
stops and names the line: a comment never closed, or text after a comment on its line; a table
row with more cells than its header — a `|` inside `` `code` `` in a table is written `\|`; a
footnote defined twice or never referenced; a reference to a footnote in a footnote's own text,
since a .docx cannot hold one inside another; `<?…?>`, `<!DOCTYPE …>`, `<![CDATA[…]]>`. A
non-breaking space at the edge of a paragraph is kept, as CommonMark says. In a bare address
GitHub reads the source as written: an entity inside one is written as the character it stands
for, and `*` or `~` inside one may be read as formatting instead. A link's label may hold 999
characters, as CommonMark says; GitHub counts its bytes, three to a Thai letter, and commonmark.js
an emoji as two.
