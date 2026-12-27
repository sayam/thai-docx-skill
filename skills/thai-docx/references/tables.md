# Tables with Thai

Read this when a document has a table with more than three columns, a column of dates,
addresses or codes, or cells of more than a sentence. What a table looks like is decided by
the application that lays it out; the build decides the widths it starts from, and the
Markdown decides what each cell asks of them.

## What the build writes

- **Widths.** `equal` by default: every column the same. `--table-widths auto`: a column asks for
  a quarter of an equal share, or for the width of its longest word where that is more — at most
  eight letters of a Thai word, or sixteen characters of a date, an address or a code — and the
  rest is shared by the length of each column's text. That width is an estimate, in TH Sarabun
  New, and in Consolas for `` `code` ``, with a tenth to spare: a longer word, or one of the widest
  letters, can still be broken with nothing said. A picture is not counted: its column is as wide as
  the text in it asks, and the picture is drawn to fit, so keep `equal` for a table of pictures.
  In a column with less than a millimetre beside its margins the build says that the picture is
  drawn too small to see.
  Where the page has too little for what the columns ask, the build says which falls shortest;
  under `equal` it says which column may be narrower than its word. Pass both warnings on: an
  application breaks such a word inside, and a seven-column table once drew an id one letter a
  line.
- **The header row repeats on every page**, and is the row a screen reader reads as the column
  headers (`--no-repeat-table-header` takes both away).
- **The text size is the body's**; `--table-size 14` sets the table's own. `--landscape`
  turns the whole document, not one table.
- **A caption** is `Table:` on the line just before the table ([chapters.md](chapters.md)).
- **Inside a cell:** `<br>` breaks a line; `|` inside `` `code` `` is written `\|`; a code span
  takes the cell's size. A cell holds text, formatting, links and a picture, not a list or a
  second table.

## What works, from documents that were read

- **Two or three columns read best; six is the most a page holds** in 16 pt on A4 portrait.
- **A column of one short word beside a column of sentences is the shape that breaks.** Under
  `equal` the short column is as wide as the long one and the long one wraps on every line;
  under `auto` the short column holds its word and the rest goes to the text. Either way the
  page is better with the word folded into the first line of the cell beside it:
  `**ลำดับ 3** ด่วนมาก<br>ข้อความ…`.
- **Dates, times, addresses and codes** (`2026-12-10 06:46`, `192.0.2.10`, `DOC-2026-0001`) go in
  a column wide enough for them, or on two lines of their own: `2026-12-10<br>06:46`. Nothing
  breaks a date well.
- **A cell of several sentences, or with points inside it, is a paragraph or a list under the
  table**, with a short reference in the cell.
- **A header is a whole word, short:** ลำดับ, วันที่, สถานะ — not a phrase.
- **A record of many fields is a two-column table**, label and value, one field a row — not one
  wide row with a column per field.
- **Read the page, not the file.** `check` reads attributes, not layout: a table whose words
  are broken passes it. Open the file, or a PDF of it, and look at every page with a table.
