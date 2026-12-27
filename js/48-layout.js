// SPDX-FileCopyrightText: 2026 Sayam Sriphua
// SPDX-License-Identifier: MIT
// thai-docx — layout: the port of scripts/thai_docx/layout.py. What the parsed document declares,
// before a byte is written: heading styles (ADR 0020), regions, captions and lists (ADR 0021, 0027).

// --- heading styles from front matter (ADR 0020) ---

const HEADING_KEY = /^heading-([1-6])$/;
const NEAR_HEADING_KEY = /^(?:h|heading)[-_ ]?[0-9]+$/i; // a slip worth a warning
const LENGTH = /^(-?)([0-9]+(?:\.[0-9]+)?)(in|cm|pt)$/;
const POINTS = /^([0-9]+(?:\.[0-9]+)?)pt$/;
const COLOR = /^#[0-9A-Fa-f]{6}$/;
const MAX_LENGTH_TWIPS = 14400; // 10 in
const ALIGN = { left: "left", center: "center", right: "right", justify: "both", "thai-distribute": "thaiDistribute" };
const UNDERLINE = { solid: "single", double: "double", dotted: "dotted", dashed: "dash", wavy: "wave", thick: "thick" }; // thick: Word's, not CSS
const HEADING_PROPERTIES = [
  "font-family", "font-size", "color", "font-weight", "font-style", "text-decoration", "text-align",
  "margin-left", "text-indent", "margin-top", "margin-bottom", "line-height", "page-break-before",
];
const has = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// `name: value; name: value` — `;` inside double quotes belongs to the value.
function declarations(value, line, key) {
  const pieces = [];
  let current = "";
  let inQuotes = false;
  for (const ch of value) {
    if (ch === '"') inQuotes = !inQuotes;
    if (ch === ";" && !inQuotes) {
      pieces.push(current);
      current = "";
    } else {
      current += ch;
    }
  }
  if (inQuotes) throw new Unsupported(line, key + ": a double quote is not closed");
  pieces.push(current);
  const out = [];
  for (let piece of pieces) {
    piece = stripChars(piece, " \t");
    if (!piece) continue;
    const colon = piece.indexOf(":");
    if (colon < 0) throw new Unsupported(line, key + ": '" + quoted(piece) + "' is not a property: value pair");
    out.push([stripChars(piece.slice(0, colon), " \t"), stripChars(piece.slice(colon + 1), " \t")]);
  }
  return out;
}

function cssLength(val, line, where, negative) {
  const m = LENGTH.exec(val);
  if (val === "0") return 0;
  if (m === null || (m[1] && !negative)) {
    throw new Unsupported(line, where + " takes a length in in, cm or pt" + (negative ? "" : " that is not negative") + ", e.g. 0.5in");
  }
  const x = Number(m[2]);
  const twips = m[3] === "in" ? halfUp(x * 1440) : m[3] === "cm" ? halfUp((x * 1440) / 2.54) : halfUp(x * 20);
  if (twips > MAX_LENGTH_TWIPS) throw new Unsupported(line, where + " is at most 10in");
  return m[1] ? -twips : twips;
}

// `heading-1` … `heading-6` in the front matter → Map level → properties, and warnings
// for keys that look meant as one. A property or value outside ADR 0020 stops the build.
function headingStyles(doc) {
  const styles = new Map();
  const warnings = [];
  const decoration = " takes none, or underline and line-through, the underline solid, double, dotted, dashed, wavy or thick";
  for (const [key, value] of doc.frontMatter) {
    const line = doc.frontMatterLines.get(key);
    const m = HEADING_KEY.exec(key);
    if (m === null) {
      if (NEAR_HEADING_KEY.test(key)) warnings.push("line " + line + ": front matter key '" + quoted(key) + "' is not used; heading styles are heading-1 to heading-6");
      continue;
    }
    const props = {};
    for (let [name, val] of declarations(value, line, key)) {
      const where = key + ": " + name;
      if (name === "font-family") {
        if (val.length >= 2 && val[0] === val[val.length - 1] && (val[0] === '"' || val[0] === "'")) val = val.slice(1, -1);
        let bad = fontStripped([...val]).length === 0 || codePointLength(val) > 64 || val.includes('"');
        for (const c of val) if (forbiddenChar(c) !== null) bad = true;
        if (bad) throw new Unsupported(line, where + " takes a font name of 1 to 64 characters");
        const kept = fontCut(val);
        if (kept !== null) warnings.push("line " + line + ": " + fontCutSaid(where, val, kept));
        props.font = kept === null ? val : kept;
      } else if (name === "font-size") {
        const pm = POINTS.exec(val);
        if (pm === null || !(Number(pm[1]) >= 1 && Number(pm[1]) <= 400)) throw new Unsupported(line, where + " takes points from 1pt to 400pt, e.g. 20pt");
        props.size = Number(pm[1]);
      } else if (name === "color") {
        if (!COLOR.test(val)) throw new Unsupported(line, where + " takes #RRGGBB, e.g. #1F4E79");
        props.color = val.slice(1).toUpperCase();
      } else if (name === "font-weight") {
        if (val !== "bold" && val !== "normal") throw new Unsupported(line, where + " takes bold or normal");
        props.bold = val === "bold";
      } else if (name === "font-style") {
        if (val !== "italic" && val !== "normal") throw new Unsupported(line, where + " takes italic or normal");
        props.italic = val === "italic";
      } else if (name === "text-decoration") {
        // CSS's `line || style`, in any order; the style is the underline's (Word has no styled strike)
        const words = val.split(/[ \t]+/).filter((x) => x);
        let under = false;
        let strike = false;
        let style = null;
        let bad = !words.length;
        for (const word of words.length === 1 && words[0] === "none" ? [] : words) {
          if (word === "underline" && !under) under = true;
          else if (word === "line-through" && !strike) strike = true;
          else if (has(UNDERLINE, word) && style === null) style = UNDERLINE[word];
          else bad = true;
        }
        if (bad || (style && !under)) throw new Unsupported(line, where + decoration);
        props.underline = under ? style || "single" : null;
        props.strike = strike;
      } else if (name === "text-align") {
        if (!has(ALIGN, val)) throw new Unsupported(line, where + " takes left, center, right, justify or thai-distribute");
        props.jc = ALIGN[val];
      } else if (name === "margin-left") {
        props.left = cssLength(val, line, where, false);
      } else if (name === "text-indent") {
        props.first = cssLength(val, line, where, true);
      } else if (name === "margin-top") {
        props.before = cssLength(val, line, where, false);
      } else if (name === "margin-bottom") {
        props.after = cssLength(val, line, where, false);
      } else if (name === "line-height") {
        if (!NUMBER.test(val) || !(Number(val) >= 1 && Number(val) <= 3)) throw new Unsupported(line, where + " takes a multiple of single spacing from 1 to 3");
        props.line = halfUp(Number(val) * 240);
      } else if (name === "page-break-before") {
        if (val !== "always" && val !== "auto") throw new Unsupported(line, where + " takes always or auto");
        props.break = val === "always";
      } else {
        throw new Unsupported(line, key + ": unknown property '" + quoted(name) + "'; the heading properties are " + HEADING_PROPERTIES.join(", "));
      }
    }
    styles.set(Number(m[1]), props);
  }
  return [styles, warnings];
}

// --- regions, sections and captions (ADR 0021) ---

const REGIONS = ["front", "chapters", "back", "appendices"];
const ORDER = "front, chapters, back, appendices, back"; // a second back only after the appendices
function hasThai(text) {
  for (const ch of text) if (ch >= "\u0e00" && ch <= "\u0e7f") return true;
  return false;
}

const THAI_LETTERS = [..."กขคงจฉชซฌญฎฏฐฑฒณดตถทธนบปผฝพฟภมยรลวศษสหฬอฮ"]; // as appendices are lettered: no ฃ or ฅ
const ROMAN = [[1000, "M"], [900, "CM"], [500, "D"], [400, "CD"], [100, "C"], [90, "XC"], [50, "L"], [40, "XL"], [10, "X"], [9, "IX"], [5, "V"], [4, "IV"], [1, "I"]];

const TOO_LONG = DOES_NOT_FIT + "its text, tables and links come to more than 32 MiB of XML, the most one part may hold;" +
  " divide it into smaller documents";

// What the parts of the document hold so far; the first to pass what one may hold stops the build
// there (layout.py's Held says what is counted, and why).
class Held {
  constructor() {
    this.bytes = new Map();
  }

  more(what, text) {
    this.bytes.set(what, (this.bytes.get(what) || 0) + utf8(text).length);
    if (this.bytes.get(what) > MAX_PART) throw new BuildError(TOO_LONG);
  }
}

// n in a chapter or appendix number format, as the caption's field result shows it.
function numberText(n, fmt, thai) {
  if (fmt === "thai-letters") return THAI_LETTERS[(n - 1) % THAI_LETTERS.length].repeat(Math.floor((n - 1) / THAI_LETTERS.length) + 1);
  if (fmt === "upper-letters") return String.fromCharCode(65 + ((n - 1) % 26)).repeat(Math.floor((n - 1) / 26) + 1);
  if (fmt === "upper-roman") {
    let out = "";
    for (const [value, letters] of ROMAN) {
      while (n >= value) {
        out += letters;
        n -= value;
      }
    }
    return out;
  }
  return thai ? thaiDigits(String(n)) : String(n);
}
const SECTION_MARK = "\x00"; // between sections in the body; the input can hold no control character
// A caption of each kind takes a style of its own, and a list collects that style: \c collects
// SEQ fields, which a caption stopped carrying when its number became text (ADR 0036).
const CAPTION_STYLE = { table: "TableCaption", figure: "FigureCaption" };
const CAPTION_STYLE_NAME = { table: "Table Caption", figure: "Figure Caption" };
// which kind of caption each list collects
const LIST_KINDS = { "list-of-tables": "table", "list-of-figures": "figure" };
const LIST_FIELDS = {
  toc: 'TOC \\o "1-3" \\h \\z \\u',
  "list-of-tables": 'TOC \\h \\z \\t "' + CAPTION_STYLE_NAME.table + ',1"',
  "list-of-figures": 'TOC \\h \\z \\t "' + CAPTION_STYLE_NAME.figure + ',1"',
};

// The instruction a list of contents, tables or figures carries. A list of tables or figures
// collects by the *caption style* where the build writes the numbers, because a caption whose
// number is text carries no SEQ field to collect (ADR 0036). Where the application counts, every
// caption carries one — and so does a caption the reader adds with References -> Insert Caption,
// or pastes from another — so the list collects by the *counter's name* instead. Measured in Word
// 365 for Windows on 2026-09-23: collecting by style, neither an inserted nor a pasted caption
// joined the list however many times the fields were updated, although both numbered themselves
// correctly.
function listField(name, opts) {
  const kind = LIST_KINDS[name];
  if (kind === undefined || !opts.auto_numbering) return LIST_FIELDS[name];
  return 'TOC \\h \\z \\c "' + opts[kind + "_label"] + '"';
}
const CAPTION_PREFIX = { table: "Table:", figure: "Figure:" };
// What a Thai writer reaches for instead. These make no caption — the prefix is one word,
// written in English, so one rule holds in both languages — but a paragraph that opens with
// one of them where a caption would go is a mistake worth naming (ADR 0021).
const THAI_CAPTION_PREFIX = { table: ["ตาราง:", "ตารางที่:"], figure: ["รูป:", "รูปที่:", "ภาพ:", "ภาพที่:"] };
const PLAIN_KEYS = ["link", "code", "b", "i", "strike", "u", "sup", "sub"];

// "table" or "figure" for a paragraph that opens with plain `Table:` or `Figure:`.
function captionKind(b) {
  if (b.t !== "paragraph" || !b.inlines.length) return null;
  const first = b.inlines[0];
  if (first.t !== "text" || PLAIN_KEYS.some((k) => first[k])) return null;
  for (const kind of ["table", "figure"]) {
    const prefix = CAPTION_PREFIX[kind];
    const s = first.s;
    if (s.startsWith(prefix) && (s.length === prefix.length || s[prefix.length] === " " || s[prefix.length] === "\t")) return kind;
  }
  return null;
}

function captionRest(b, kind) {
  const first = b.inlines[0];
  const s = first.s.slice(CAPTION_PREFIX[kind].length).replace(/^[ \t]+/, "");
  return (s ? [{ ...first, s }] : []).concat(b.inlines.slice(1));
}

// `Figure:` on the line under an image, with no blank line: one paragraph, no caption.
function figureInImageParagraph(b) {
  if (b.t !== "paragraph") return false;
  let seenImage = false;
  for (const n of b.inlines) {
    if (n.t === "image") seenImage = true;
    else if (n.t === "hardbreak" || (n.t === "text" && !stripChars(n.s, " \t"))) continue;
    else if (n.t === "text" && seenImage && !PLAIN_KEYS.some((k) => n[k])) {
      const s = n.s.replace(/^[ \t]+/, "");
      return s.startsWith("Figure:") && (s.length === 7 || s[7] === " " || s[7] === "\t");
    } else return false;
  }
  return false;
}

// `Table:` on the line under a table, with no blank line: the table's last row.
function tableEndsInCaption(b) {
  if (b.t !== "table" || b.rows.length < 2) return false;
  const last = b.rows[b.rows.length - 1];
  return last[0].length > 0 && captionKind({ t: "paragraph", inlines: last[0] }) === "table" && !last.slice(1).some((cell) => cell.length);
}

function thaiCaptionKind(b) {
  if (b.t !== "paragraph" || !b.inlines.length) return null;
  const first = b.inlines[0];
  if (first.t !== "text" || PLAIN_KEYS.some((k) => first[k])) return null;
  for (const kind of Object.keys(THAI_CAPTION_PREFIX)) {
    for (const prefix of THAI_CAPTION_PREFIX[kind]) {
      const s = first.s;
      if (s.startsWith(prefix) && (s.length === prefix.length || s[prefix.length] === " " || s[prefix.length] === "\t")) return kind;
    }
  }
  return null;
}

// Whether block i is the heading just above <!-- toc -->, a region comment between them aside:
// the contents' own title, not listed in them and given no number, unless the next heading of its
// region stands under it (layout.py says why).
function contentsTitle(blocks, i, region, sub) {
  if (blocks[i].t !== "heading" || region === "chapters" || region === "appendices") return false;
  let after = i + 1;
  while (after < blocks.length && blocks[after].t === "directive" && REGIONS.includes(blocks[after].name)) after += 1;
  if (after === blocks.length || blocks[after].t !== "directive" || blocks[after].name !== "toc") return false;
  while (after < blocks.length && blocks[after].t !== "heading") {
    if (blocks[after].t === "directive" && REGIONS.includes(blocks[after].name)) return true;
    after += 1;
  }
  const level = blocks[i].level;
  return after === blocks.length || blocks[after].level <= level || sub[level - 1] > 0;
}

// A numbered level-one heading in the chapters or the appendices: the one heading
// --chapter-title-on-new-line breaks after its number (layout.py says why: B-01).
function chapterTitle(item) {
  const b = item.block;
  return b.t === "heading" && b.level === 1 && item.number !== undefined && (item.region === "chapters" || item.region === "appendices");
}

function imageOnly(b) {
  return b.t === "paragraph" && b.inlines.some((n) => n.t === "image") &&
    b.inlines.every((n) => n.t === "image" || (n.t === "text" && !stripChars(n.s, " \t")));
}

// A quotation of a comment or of link definitions alone: no paragraph of the document comes of it.
function writesNothing(b) {
  return b.t === "quote" && b.blocks.every(writesNothing);
}

// Every inline the blocks hold, however deep: a paragraph's, a cell's, an item's, a quotation's.
function* inlinesIn(blocks) {
  for (const b of blocks) {
    yield* b.inlines || [];
    for (const row of b.rows || []) for (const cell of row) yield* cell;
    for (const inner of [b.blocks || [], ...(b.items || [])]) yield* inlinesIn(inner);
  }
}

// The top-level blocks as ADR 0021 arranges them → [items, the region of each section,
// warnings]. No region comment: no sections, and captions numbered through the document.
function layout(doc, opts) {
  const seen = [];
  const ranks = [];
  for (const b of doc.blocks) {
    if (b.t === "directive" && REGIONS.includes(b.name)) {
      const rank = b.name === "back" && seen.includes("appendices") ? 4 : REGIONS.indexOf(b.name);
      if (ranks.includes(rank)) {
        const again = b.name === "back" ? "; a second <!-- back --> comes only after <!-- appendices -->" : "; each region comment comes once";
        throw new Unsupported(b.line, "<!-- " + b.name + " --> is given twice" + again);
      }
      if (ranks.length && rank < ranks[ranks.length - 1]) {
        throw new Unsupported(b.line, "<!-- " + b.name + " --> comes after <!-- " + seen[seen.length - 1] + " -->; the regions go " + ORDER);
      }
      seen.push(b.name);
      ranks.push(rank);
    }
  }
  const sectioned = seen.length > 0;
  const items = [];
  items.lists = new Map(); // each list of its headings, tables or figures, gathered once (listEntries)
  const regions = sectioned ? ["cover"] : [];
  const warnings = [];
  let region = "cover";
  let pending = null;
  let hasContent = false;
  let chapter = 0;
  let appendix = 0;
  let counters = { table: 0, figure: 0 };
  const sub = [0, 0, 0, 0, 0, 0]; // the counter of each heading level (ADR 0036)
  const held = new Held(); // the numbers written as text (layout.py says why they are counted)
  let lastLevel = 0;  // the heading level before this one: a jump leaves a gap in the outline
  const blocks = doc.blocks;
  blocks.forEach((b, i) => {
    if (b.t === "directive" && REGIONS.includes(b.name)) {
      pending = b.name;
      return;
    }
    if (writesNothing(b)) return; // a section that held it alone would have no paragraph to end in
    const heading1 = b.t === "heading" && b.level === 1;
    const item = { block: b, region: pending === null ? region : pending };
    if (sectioned && hasContent && (pending !== null || heading1)) {
      item.new_section = true;
      regions.push(item.region);
    } else if (sectioned && pending !== null) {
      regions[regions.length - 1] = pending;
    }
    region = item.region;
    pending = null;
    hasContent = true;
    if (sectioned && heading1) {
      counters = { table: 0, figure: 0 };
      if (region === "chapters") {
        chapter += 1;
        item.number = opts.chapter_label + " " + numberText(chapter, "decimal", opts.thai_digits);
      } else if (region === "appendices") {
        appendix += 1;
        item.number = opts.appendix_label + " " + numberText(appendix, opts.appendix_numbers, opts.thai_digits);
      }
    }
    if (contentsTitle(blocks, i, region, sub)) {
      item.toc_heading = true;
    } else if (b.t === "heading") {
      countHeading(b.level, sub);
      const number = headingNumber(b.level, sub, sectioned ? region : "chapters", sectioned, chapter, appendix, opts);
      if (number !== null && !opts.auto_numbering) held.more("numbers", number);
      if (number !== null) item.number = number;
    }
    if (b.t === "heading" && item.toc_heading === undefined) { // the contents' title is in no outline
      if (b.level > lastLevel + 1 && lastLevel) {
        warnings.push("line " + b.line + ": a heading of level " + b.level + " follows one of level "
          + lastLevel + "; the contents and a screen reader read the levels in order");
      }
      lastLevel = b.level;
    }
    let kind = captionKind(b);
    if (kind === "table" && !(i + 1 < blocks.length && blocks[i + 1].t === "table")) {
      warnings.push("line " + b.line + ": 'Table:' makes a caption only in the paragraph just before a table; kept as text");
      kind = null;
    }
    if (kind === "figure" && !(i > 0 && imageOnly(blocks[i - 1]))) {
      warnings.push("line " + b.line + ": 'Figure:' makes a caption only in the paragraph just after an image on its own; kept as text");
      kind = null;
    }
    if (figureInImageParagraph(b)) {
      warnings.push("line " + b.line + ": 'Figure:' shares a paragraph with the image above it; leave a blank line between them to make a caption");
    }
    if (kind === null) {
      const thai = thaiCaptionKind(b);
      const inPlace = (thai === "table" && i + 1 < blocks.length && blocks[i + 1].t === "table") ||
        (thai === "figure" && i > 0 && imageOnly(blocks[i - 1]));
      if (inPlace) {
        warnings.push("line " + b.line + ": a caption is written '" + CAPTION_PREFIX[thai]
          + "' in English, in every language; this paragraph is kept as text");
      }
    }
    if (tableEndsInCaption(b)) {
      warnings.push("line " + b.line + ": the table's last row starts with 'Table:'; a caption goes before the table, on its own line");
    }
    if (kind !== null) {
      counters[kind] += 1;
      let chap = "";
      if (region === "chapters" && chapter) chap = numberText(chapter, "decimal", opts.thai_digits);
      else if (region === "appendices" && appendix) chap = numberText(appendix, opts.appendix_numbers, opts.thai_digits);
      held.more("numbers", chap);
      const seq = numberText(counters[kind], "decimal", opts.thai_digits);
      item.caption = { kind, label: opts[kind + "_label"], chapter: chap, seq, reset: sectioned, inlines: captionRest(b, kind) };
      if (kind === "table") item.keep_next = true;
      else items[items.length - 1].keep_next = true;
    }
    items.push(item);
  });
  for (const n of inlinesIn([...blocks, ...doc.footnoteOrder.flatMap((label) => doc.footnotes.get(label))])) {
    // FONT_SPACES is every space the input takes: a text of nothing else tells a reader nothing
    if (n.t === "image" && !stripChars(n.alt, FONT_SPACES)) {
      warnings.push("line " + n.line + ": the image '" + quotedPath(n.src)
        + "' has no text between the brackets of ![]; a reader who cannot see it is told nothing");
    }
  }
  return [items, regions, warnings];
}

// A heading advances its own level's counter and starts the deeper ones again.
function countHeading(level, sub) {
  sub[level - 1] += 1;
  for (let k = level; k < sub.length; k++) sub[k] = 0;
}

// The number a heading carries, or null for a heading that carries none. Written into the
// document as text rather than left to the application to compute (ADR 0036).
function headingNumber(level, sub, region, sectioned, chapter, appendix, opts) {
  if (level > 1 && !opts.heading_numbers) return null;
  if (sectioned && region !== "chapters" && region !== "appendices") return null;
  const thai = opts.thai_digits;
  let first, label;
  if (region === "appendices") {
    if (!appendix) return null;
    first = numberText(appendix, opts.appendix_numbers, thai);
    label = opts.appendix_label;
  } else if (sectioned) {
    if (!chapter) return null;
    first = numberText(chapter, "decimal", thai);
    label = opts.chapter_label;
  } else {
    if (!opts.heading_numbers) return null;
    first = numberText(sub[0], "decimal", thai);
    label = null;
  }
  if (level === 1) return label === null ? first + "." : label + " " + first;
  const parts = [first];
  for (let k = 1; k < level; k++) parts.push(numberText(sub[k], "decimal", thai));
  return parts.join(".");
}


// An entry is one line: a heading broken over two lines reads as one in the list.
function oneLine(text) {
  return text.split("\n").join(" ");
}

// What a table of contents, tables or figures holds, as [heading level, text]. Written
// into the field so an application that never updates fields still shows it; Word, which
// does update, replaces it with its own — with the page numbers only a layout knows
// (ADR 0027).
function listEntries(items, name) {
  if (items.lists.has(name)) return items.lists.get(name);
  const out = [];
  items.lists.set(name, out);
  for (const item of items) {
    const b = item.block;
    if (name === "toc") {
      if (!item.caption && b.t === "heading" && b.level <= 3 && !item.toc_heading) {
        out.push([b.level, oneLine((item.number === undefined ? "" : item.number + " ") + inlineText(b.inlines))]);
      }
    } else if (item.caption && item.caption.kind === LIST_KINDS[name]) {
      out.push([1, oneLine(captionText(item.caption))]);
    }
  }
  return out;
}

// What a caption paragraph reads as: its label and number, then the Markdown's text.
function captionText(c) {
  const number = (c.chapter ? c.chapter + "-" : "") + c.seq;
  return c.label + " " + number + (c.inlines.length ? " " + inlineText(c.inlines) : "");
}
