// SPDX-FileCopyrightText: 2026 Sayam Sriphua
// SPDX-License-Identifier: MIT
// thai-docx — writer: the port of scripts/thai_docx/writer.py. The body of word/document.xml;
// Package in 51-parts.js adds the other parts. The same Markdown, images and settings give
// the same bytes (ADR 0008).

// A text inline whose run properties are the ones a caption's label carries: bold, nothing else.
function isBoldOnly(node) {
  return Boolean(node.b) && !(node.i || node.strike || node.code || node.u || node.sup || node.sub || node.link);
}

// A text inline that carries any formatting of its own.
function isFormatted(node) {
  return Boolean(node.b || node.i || node.strike || node.code || node.u || node.sup || node.sub || node.link);
}

const CODE_FONT = "Consolas";
// Styles whose own definition fixes the alignment — the styles part writes a <w:jc> into each
// of them but TOCHeading, which takes that of the Heading1 it is based on. A paragraph in one of
// these takes its style's alignment, so latinJc leaves it alone.
const STYLE_FIXES_ALIGNMENT = new Set(["Heading1", "Heading2", "Heading3", "Heading4", "Heading5", "Heading6", "CodeBlock", "TOCHeading"]);
const RE_PSTYLE = /<w:pStyle w:val="([^"]+)"\/>/;
// The box a task list draws, and the font that has it. Not ☐/☑ in Segoe UI Symbol: those
// characters live only in symbol fonts, and the one Windows has is on no other machine, so the
// box vanished everywhere else (ADR 0033). A white and a black square are in every ordinary
// text font, and Arial is on Windows and macOS and is what fontconfig gives for Arial on Linux.
const SYMBOL_FONT = "Arial";
const BOX = "□ ", BOX_CHECKED = "■ ";
const NS_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships";
const REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/";
const XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n';
const DRAWING = "http://schemas.openxmlformats.org/drawingml/2006/main"; // the theme, and a picture's own namespace
const EMU_PER_PX = 9525;
const EMU_PER_TWIP = 635;
const EMU_PER_MM = 36000;
// The most pixels a side this writes: a PNG may declare two thousand million, and an extent from
// that is past what the format can hold, or rounds to nothing once it is made to fit.
const MAX_SIDE_PX = 20000;
// In an appendix's heading, for the numId of the appendices' list, which is known once every
// ordered list has one: pkg() puts it in. Like SECTION_MARK, a character the input cannot hold.
const APPENDIX_MARK = "\x01";

function imageWithin(wpx, hpx) {
  if (wpx > MAX_SIDE_PX || hpx > MAX_SIDE_PX) {
    throw new BuildError("image is " + wpx + " by " + hpx + " pixels; this skill writes none wider or taller than " + MAX_SIDE_PX);
  }
  return [wpx, hpx];
}
// A run says it is complex script where its text is complex script, and says nothing where it is
// not (ADR 0039, amending cause 2 of ADR 0004). Omission is how it says nothing: no style and no
// document default carries the element either, so there is nothing to inherit. Whether the text
// also says *which* complex-script language it is in is --thai-language's to decide (ADR 0038);
// w:bidi="th-TH" reaches no run that holds no complex script, so it goes on the marked runs.
// No run carries w:lang otherwise: docDefaults declares the Latin and East Asian languages once.
const CS = "<w:cs/>";
const CS_THAI = '<w:cs/><w:lang w:bidi="th-TH"/>';

// `C` complex script, `L` not, `N` neutral — it takes the script of the letter beside it. Thai is
// the complex script this skill writes. Arabic digits and ASCII punctuation are not complex
// script, which is measured, not assumed: Word cuts `120 ` out of a Thai sentence and leaves it
// unmarked (2026-09-22, what Word writes when a person types).
// `P` punctuation, which is Thai only between Thai (writer.py's _script says why); the list is
// ooxml.json's, so neither runtime is asked what punctuation is.
const PUNCTUATION = new Set(Array.from(OOXML.punctuation));
// The characters with no script of their own (writer.py's SPACES says which, and why they are named).
const SPACES = new Set(Array.from(FONT_SPACES + "\r\u0085"));
function script(ch) {
  if (isComplex(ch)) return "C";
  if (SPACES.has(ch)) return "N";
  return PUNCTUATION.has(ch) ? "P" : "L";
}

// `text` cut where the script changes, as Word cuts it (ADR 0039). A neutral character takes the
// script of the strong character before it. One that opens the text has none before it, so it
// takes the first strong character instead, and text that is neutral throughout is not complex
// script — neither case was measured in Word, and neither is visible while a run's Latin and
// complex-script fonts and sizes are the same. An empty string is one piece, so an empty
// paragraph still carries a run for fidelity to read.
// `before` and `after` are the scripts of the nearest letters outside `text` in its paragraph
// (B-04); with `thai`, Thai and every other complex script are cut apart (B-09) — writer.py's
// script_runs says why.
function scriptRuns(text, before = "", after = "", thai = false) {
  const chars = Array.from(text);
  if (!chars.length) return [[false, ""]];
  // a joiner between two letters of Persian or Devanagari is part of the word it joins (B-D1)
  let marks = chars.map((ch, i) => (joins(chars, i) ? "C" : script(ch)));
  // punctuation takes Thai where the nearest letter on each side that has one is Thai
  const left = new Array(marks.length).fill(""), right = new Array(marks.length).fill("");
  let last = before;
  for (let i = 0; i < marks.length; i++) {
    left[i] = last;
    if (marks[i] === "C" || marks[i] === "L") last = marks[i];
  }
  last = after;
  for (let i = marks.length - 1; i >= 0; i--) {
    right[i] = last;
    if (marks[i] === "C" || marks[i] === "L") last = marks[i];
  }
  marks = marks.map((m, i) => {
    if (m !== "P") return m;
    const sides = [left[i], right[i]].filter((x) => x);
    return sides.length && sides.every((x) => x === "C") ? "C" : "L";
  });
  const first = marks.find((m) => m !== "N") || "L";
  const out = [];
  let prev = "";
  for (const m of marks) {
    if (m === "N") out.push(prev || first);
    else { out.push(m); prev = m; }
  }
  if (thai) {
    const kinds = chars.map((ch) => (isThai(ch) ? "T" : isComplex(ch) ? "O" : ""));
    let firstKind = "T";
    for (let i = 0; i < chars.length; i++) if (kinds[i] && out[i] === "C") { firstKind = kinds[i]; break; }
    let prevKind = "";
    for (let i = 0; i < chars.length; i++) {
      if (out[i] !== "C") { prevKind = ""; continue; }
      if (kinds[i]) prevKind = kinds[i];
      if (!prevKind) { // kept once found, as writer.py keeps it
        prevKind = firstKind;
        for (let j = i; j < chars.length; j++) if (kinds[j] && out[j] === "C") { prevKind = kinds[j]; break; }
      }
      out[i] = "C" + prevKind;
    }
  }
  const pieces = [];
  let start = 0;
  for (let i = 1; i <= chars.length; i += 1) {
    if (i === chars.length || out[i] !== out[start]) {
      pieces.push([out[start].startsWith("C"), chars.slice(start, i).join("")]);
      start = i;
    }
  }
  return pieces;
}

// The script ("C" or "L") of the first — or, with `last`, the last — letter in `text` that has
// one, or "".
function letterScript(text, last) {
  const chars = Array.from(text);
  if (last) chars.reverse();
  for (const ch of chars) {
    const m = script(ch);
    if (m === "C" || m === "L") return m;
  }
  return "";
}
// Thai marks above and below a consonant take no width of their own when a column is measured
const THAI_MARKS = new Set([0x0e31, 0x0e34, 0x0e35, 0x0e36, 0x0e37, 0x0e38, 0x0e39, 0x0e3a, 0x0e47, 0x0e48, 0x0e49, 0x0e4a, 0x0e4b, 0x0e4c, 0x0e4d, 0x0e4e]);
const CELL_MARGIN_TWIPS = 216; // the two cell margins, which a cell's text does not reach
// How wide a character is, in thousandths of an em, by its class: the mean advance of the class
// in TH Sarabun New (writer.py's advance_milli says where the figures come from).
const THAI_VOWEL_LETTERS = new Set("ฯะาำเแโใไๅๆ");
const CODE_ADVANCE = 550; // CODE_FONT gives every character 1126 of its 2048 units
// a Thai word of up to eight advancing letters, or a run of other characters of up to sixteen, is
// held on one line (writer.py says why a longer Thai run asks for eight, and what a Thai digit is)
const UNBROKEN_THAI = 8;
const UNBROKEN_OTHER = 16;
const ASKED = 11; // what a column asks for, in tenths of what its word measures (writer.py says why)
const RE_WORD = /[^ \t\n]+/g;
const RE_THAI_RUN = /[\u0e01-\u0e3a\u0e40-\u0e4e]+/g;

function advanceMilli(ch) {
  const o = ch.codePointAt(0);
  if (THAI_MARKS.has(o)) return 0;
  if (o >= 0x0e01 && o <= 0x0e2e) return 406;
  if (THAI_VOWEL_LETTERS.has(ch)) return 308;
  if (o >= 0x0e50 && o <= 0x0e59) return 449;
  if (o >= 48 && o <= 57) return 362;
  if (o >= 97 && o <= 122) return 335;
  if (o >= 65 && o <= 90) return 401;
  if (o < 128) return 198;
  return 500;
}

// The width in twips a cell asks for beside its margins, at `hp` half-points: that of its widest
// word, and the word itself (writer.py's widest_word says how a word is read).
function widestWord(cell, hp) {
  const advances = [];
  for (const node of cell) {
    for (const c of inlineText([node])) {
      advances.push(node.code && !isComplex(c) ? CODE_ADVANCE : advanceMilli(c));
      if (c.length === 2) advances.push(0); // its second unit, so that an index is one of the text
    }
  }
  let widest = 0;
  let word = "";
  for (const m of inlineText(cell).matchAll(RE_WORD)) {
    const pieces = [];
    let start = m.index;
    for (const thai of m[0].matchAll(RE_THAI_RUN)) {
      const at = m.index + thai.index;
      const end = at + thai[0].length;
      if (advances.slice(at, end).filter((a) => a !== 0).length > UNBROKEN_THAI) {
        pieces.push([start, at, UNBROKEN_OTHER], [at, end, UNBROKEN_THAI]);
        start = end;
      }
    }
    pieces.push([start, m.index + m[0].length, UNBROKEN_OTHER]);
    for (const [at, end, cap] of pieces) {
      const milli = advances.slice(at, end).filter((a) => a !== 0).slice(0, cap).reduce((sum, a) => sum + a, 0);
      if (milli > widest) {
        widest = milli;
        word = m[0];
      }
    }
  }
  return [Math.floor((widest * hp * 10 * ASKED + 5000) / 10000), word]; // an em is 10 twips to the half-point
}
// Word's own table default; with no table style it would otherwise be 0 and text touches the borders
const CELL_MARGINS = '<w:tblCellMar><w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar>';

function esc(s) {
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

// What a URI may carry as it is (RFC 3986): the rest — a space, Thai, a quote — is written as the
// percent-encoded bytes of its UTF-8, as Word writes it. A `%` already there stays, so a link
// encoded once is not encoded twice. The text a reader sees is not this; it is unchanged.
const URI_AS_IS = new Set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~:/?#[]@!$&'()*+,;=%");

function uri(link) {
  let out = "";
  for (const ch of link) {
    if (URI_AS_IS.has(ch)) out += ch;
    else for (const b of utf8(ch)) out += "%" + b.toString(16).toUpperCase().padStart(2, "0");
  }
  return out;
}

function attr(s) {
  return '"' + esc(s).replace(/"/g, "&quot;").replace(/\t/g, "&#9;").replace(/\n/g, "&#10;").replace(/\r/g, "&#13;") + '"';
}

function imageSize(data) {
  const sig = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  if (data.length >= 24 && sig.every((v, i) => data[i] === v) && data[12] === 0x49 && data[13] === 0x48 && data[14] === 0x44 && data[15] === 0x52) {
    const wpx = rd32be(data, 16);
    const hpx = rd32be(data, 20);
    if (!(wpx && hpx)) throw new BuildError("image has no width or height");
    // a signature and an IHDR say how big the picture is, not that its pixels arrived;
    // a copy or a download that stopped has both, and Word draws a blank frame for it
    const end = data.length;
    if (!(data[end - 8] === 0x49 && data[end - 7] === 0x45 && data[end - 6] === 0x4e && data[end - 5] === 0x44)) {
      throw new BuildError("image stops partway: a PNG ends with its IEND chunk and this one does not");
    }
    return ["png", ...imageWithin(wpx, hpx)];
  }
  if (data.length >= 3 && data[0] === 0xff && data[1] === 0xd8 && data[2] === 0xff) {
    let i = 2;
    while (i + 9 <= data.length) {
      if (data[i] !== 0xff) {
        i += 1;
        continue;
      }
      const marker = data[i + 1];
      if (marker === 0xd8 || marker === 0x01 || marker === 0xff || (marker >= 0xd0 && marker <= 0xd7)) {
        i += marker === 0xff ? 1 : 2;
        continue;
      }
      const length = (data[i + 2] << 8) | data[i + 3];
      if ([0xc0, 0xc1, 0xc2, 0xc3, 0xc5, 0xc6, 0xc7, 0xc9, 0xca, 0xcb, 0xcd, 0xce, 0xcf].includes(marker)) {
        const hpx = (data[i + 5] << 8) | data[i + 6];
        const wpx = (data[i + 7] << 8) | data[i + 8];
        if (!(wpx && hpx)) throw new BuildError("image has no width or height");
        if (!(data[data.length - 2] === 0xff && data[data.length - 1] === 0xd9)) {
          throw new BuildError("image stops partway: a JPEG ends with its end-of-image marker and this one does not");
        }
        return ["jpeg", ...imageWithin(wpx, hpx)];
      }
      if (length < 2) break;
      i += 2 + length;
    }
  }
  throw new BuildError("image is not a PNG or JPEG file (by its bytes, not its name)");
}

function rd32be(b, o) {
  return ((b[o] << 24) | (b[o + 1] << 16) | (b[o + 2] << 8) | b[o + 3]) >>> 0;
}

class Writer {
  constructor(doc, opts, readImage) {
    this.doc = doc;
    this.opts = opts;
    this.readImage = readImage;
    this.rels = []; // the document's; a footnote's link or picture is the footnotes part's (B-02, B-03)
    this.footnoteRels = [];
    this.partRels = this.rels;
    this.held = [new Held(), new Held()]; // what the body holds so far, and what the footnotes do
    this.media = [];
    this.imageMedia = new Map(); // path: [media target, pixels wide, high]
    this.imageRid = new Map(); // "in a footnote\0path": its id in that part
    this.captionPictures = 0; // how many pictures the paragraph before a caption holds
    this.docPr = 0;
    this.hasOrderedList = false; // whether --auto-numbering has anything to count (ADR 0028)
    this.noRoomLines = new Set(); // the lines whose picture was said to have no room
    this.imageTwips = 0; // the width the last image was drawn at, for --caption-matches-object
    this.indentTwips = 0; // what the paragraph being written takes off the line a picture sits on
    this.cs = opts.thai_language ? CS_THAI : CS;
    this.csAll = opts.force_cs_whole_doc; // mark every run, as releases before 0.2.0 did
    this.scripts = new Set(); // whether a run of each kind was written: a flag's need
    this.tableCaption = ""; // the text of the Table: caption just written, for its table's tblCaption
    // a style is not a run: it names the Latin language for an application that reads styles but
    // not docDefaults, and never says complex script, which each run says for itself
    this.styleLang = '<w:lang w:val="en-US"' + (opts.thai_language ? ' w:bidi="th-TH"' : "") + "/>";
    [this.headingProps, this.styleWarnings] = headingStyles(doc);
    [this.items, this.regions, this.layoutWarnings] = layout(doc, opts);
    this.nums = [];
    this.hasChapters = this.regions.includes("chapters") || this.regions.includes("appendices"); // headings Word numbers by region
    this.counts = { headings: 0, paragraphs: 0, list_items: 0, tables: 0, table_rows: 0, code_blocks: 0, images: 0, footnotes: 0, links: 0 };
    const [pw, ph] = pageSize(opts);
    const [top, right, bottom, left] = opts.margins.map((m) => halfUp(m * 1440));
    this.page = [pw, ph, top, right, bottom, left];
    this.textWidthTwips = pw - left - right;
  }

  more(what, text) {
    this.held[this.partRels === this.footnoteRels ? 1 : 0].more(what, text);
  }

  rel(kind, target, external) {
    this.more("links", target);
    const rid = "rId" + (this.partRels.length + 1);
    this.partRels.push([rid, kind, target, !!external]);
    return rid;
  }

  // What says a run is complex script, or nothing when its text is not.
  marker(complexScript, thai = true) {
    this.scripts.add(complexScript);
    if (!(complexScript || this.csAll)) return "";
    return thai ? this.cs : CS; // the Thai language on Thai alone (B-09)
  }

  // A run's properties, or nothing at all rather than an empty element.
  rpr(props) {
    return props ? "<w:rPr>" + props + "</w:rPr>" : "";
  }

  // `text` as runs, one per stretch of a single script (ADR 0039). Two stretches that end up with
  // the same run properties are one run again: cause 4 of ADR 0004 says contiguous text with the
  // same formatting is one run, and the checker holds the build to it. Under
  // --force-cs-whole-doc every stretch carries the same marker, so this puts the whole text back
  // into the one run releases before 0.2.0 wrote.
  // `proofless`, when given, is the properties of a stretch that holds no complex script: code,
  // which no language proofs (B-D2).
  runs(text, props, before = "", after = "", proofless = null) {
    const grouped = [];
    for (const [complexScript, piece] of scriptRuns(text, before, after, this.opts.thai_language)) {
      const own = proofless === null || complexScript ? props || "" : proofless;
      const rpr = this.rpr(own + this.marker(complexScript, !complexScript || Array.from(piece).some(isThai)));
      if (grouped.length && grouped[grouped.length - 1][0] === rpr) grouped[grouped.length - 1][1] += piece;
      else grouped.push([rpr, piece]);
    }
    return grouped.map(([rpr, piece]) =>
      "<w:r>" + rpr + piece.split("\t").map((part) => '<w:t xml:space="preserve">' + esc(part) + "</w:t>").join("<w:tab/>") + "</w:r>"
    ).join("");
  }

  runProps(node, bold, noProof = false) {
    const p = [];
    if (node.link) p.push('<w:rStyle w:val="Hyperlink"/>');
    if (node.code) p.push('<w:rFonts w:ascii="' + CODE_FONT + '" w:hAnsi="' + CODE_FONT + '" w:cs=' + attr(this.opts.font) + "/>");
    if (node.b || bold) p.push("<w:b/><w:bCs/>");
    if (node.i) p.push("<w:i/><w:iCs/>");
    if (node.strike) p.push("<w:strike/>");
    if (noProof) p.push("<w:noProof/>");
    if (node.u) p.push('<w:u w:val="single"/>');
    if (node.sup) p.push('<w:vertAlign w:val="superscript"/>');
    else if (node.sub) p.push('<w:vertAlign w:val="subscript"/>');
    return p.join("");
  }

  textRun(node, bold, context = ["", ""]) {
    // code is proofed as no language, only where the text holds no complex script (writer.py's
    // text_run says why; B-D2)
    const proofless = node.code || node.no_proof ? this.runProps(node, bold, true) : null;
    return this.runs(node.s, this.runProps(node, bold), context[0], context[1], proofless);
  }

  // The inlines with texts side by side that are written alike as one text, since they are one run
  // (cause 4; writer.py's written_alike says which the reader cannot know).
  writtenAlike(nodes, bold) {
    const groups = [];
    let last = null;
    for (const n of nodes) {
      const how = n.t === "text"
        ? JSON.stringify([this.runProps(n, bold), n.link || null, n.title || null, Boolean(n.code || n.no_proof)]) : null;
      if (how !== null && how === last) groups[groups.length - 1].push(n);
      else groups.push([n]);
      last = how;
    }
    return groups.map((g) => (g.length === 1 ? g[0] : { ...g[0], s: g.map((n) => n.s).join("") }));
  }

  inlines(given, bold) {
    const nodes = this.writtenAlike(given, bold);
    // each text node's nearest letters outside it in the paragraph (writer.py says why: B-04)
    const context = nodes.map(() => ["", ""]);
    let last = "";
    nodes.forEach((n, k) => {
      if (n.t !== "text") { last = ""; return; }
      context[k] = [last, ""];
      last = letterScript(n.s, true) || last;
    });
    last = "";
    for (let k = nodes.length - 1; k >= 0; k--) {
      const n = nodes[k];
      if (n.t !== "text") { last = ""; continue; }
      context[k] = [context[k][0], last];
      last = letterScript(n.s, false) || last;
    }
    const out = [];
    let i = 0;
    while (i < nodes.length) {
      const n = nodes[i];
      if (n.t === "text" && n.link) {
        let j = i;
        // one hyperlink runs as far as the text shares both its address and its title
        while (j < nodes.length && nodes[j].t === "text" && nodes[j].link === n.link && nodes[j].title === n.title) j++;
        const rid = this.rel(REL + "hyperlink", uri(n.link), true);
        this.counts.links += 1;
        let runs = "";
        for (let k = i; k < j; k++) runs += this.textRun(nodes[k], bold, context[k]);
        const title = n.title; // the link's title, shown as it is pointed at (B-11)
        this.more("titles", title || "");
        out.push('<w:hyperlink r:id="' + rid + '"' + (title ? " w:tooltip=" + attr(title) : "") + ' w:history="1">' + runs + "</w:hyperlink>");
        i = j;
        continue;
      }
      const t = n.t;
      if (t === "text") out.push(this.textRun(n, bold, context[i]));
      else if (t === "hardbreak") out.push("<w:r>" + this.rpr(this.marker(false)) + "<w:br/></w:r>");
      else if (t === "task") {
        const mark = n.checked ? BOX_CHECKED : BOX;
        out.push(this.runs(mark, '<w:rFonts w:ascii="' + SYMBOL_FONT + '" w:hAnsi="' + SYMBOL_FONT + '" w:cs="' + SYMBOL_FONT + '"/>'));
      } else if (t === "footnote_ref") {
        out.push("<w:r>" + this.rpr('<w:rStyle w:val="FootnoteReference"/>' + this.marker(false)) + '<w:footnoteReference w:id="' + n.id + '"/></w:r>');
      } else if (t === "image") {
        try {
          out.push(this.image(n));
        } catch (e) {
          if (!(e instanceof BuildError)) throw e;
          throw new Unsupported(n.line, e.what); // whatever the reason, refused at its line (writer.py)
        }
      }
      i++;
    }
    if (!out.length) out.push(this.runs(""));
    return out.join("");
  }

  image(node) {
    const src = node.src;
    // a drive letter is a path, not a URL scheme (writer.py says why)
    if (/^[A-Za-z][A-Za-z0-9+.-]*:/.test(src) && !/^[A-Za-z]:[\\/]/.test(src)) {
      throw new BuildError("image '" + quotedAddress(src) + "': remote images are not supported; only local PNG or JPEG files");
    }
    const [path, data] = this.readImage(src);
    if (!this.imageMedia.has(path)) {
      let size;
      try {
        size = imageSize(data);
      } catch (e) {
        if (!(e instanceof BuildError)) throw e;
        throw new BuildError("image '" + quotedPath(src) + "'" + e.what.slice("image".length)); // which picture
      }
      const [kind, wpx, hpx] = size;
      const n = this.media.length + 1;
      this.media.push(["word/media/image" + n + "." + kind, data]);
      this.imageMedia.set(path, ["media/image" + n + "." + kind, wpx, hpx]);
      this.counts.images += 1;
    }
    const [target, wpx, hpx] = this.imageMedia.get(path);
    const key = (this.partRels === this.footnoteRels) + "\u0000" + path;
    if (!this.imageRid.has(key)) this.imageRid.set(key, this.rel(REL + "image", target));
    const rid = this.imageRid.get(key);
    let cx = BigInt(wpx) * BigInt(EMU_PER_PX);
    let cy = BigInt(hpx) * BigInt(EMU_PER_PX);
    const maxCx = BigInt(this.textWidthTwips - this.indentTwips) * BigInt(EMU_PER_TWIP);
    if (cx > maxCx) {
      if (maxCx < BigInt(EMU_PER_MM) && !this.noRoomLines.has(node.line)) {
        this.noRoomLines.add(node.line); // once a line: a row of a table may hold sixty
        this.layoutWarnings.push("line " + node.line + ": a picture has less than a millimetre of room beside its" +
          " margin or indent, and is drawn too small to see; give it a wider column, or a place" +
          " outside the table or the list");
      }
      cy = (cy * maxCx) / cx;
      cx = maxCx;
    }
    // and to the page's height: a picture taller than the text area runs off the page
    const [, ph, top, , bottom] = this.page;
    const maxCy = BigInt(ph - top - bottom) * BigInt(EMU_PER_TWIP);
    if (cy > maxCy) {
      cx = (cx * maxCy) / cy;
      cy = maxCy;
    }
    if (cx < 1n) cx = 1n; // a side of nothing is no picture
    if (cy < 1n) cy = 1n;
    this.imageTwips = Number(cx / BigInt(EMU_PER_TWIP)); // what --caption-matches-object measures against
    this.docPr += 1;
    const k = String(this.docPr);
    this.more("titles", node.title || "");
    return (
      "<w:r>" + this.rpr(this.marker(false)) + "<w:drawing>" +
      '<wp:inline distT="0" distB="0" distL="0" distR="0"><wp:extent cx="' + cx + '" cy="' + cy + '"/>' +
      '<wp:docPr id="' + k + '" name="Picture ' + k + '" descr=' + attr(node.alt) + (node.title ? " title=" + attr(node.title) : "") + "/>" +
      '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">' +
      '<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="Picture ' + k + '"/><pic:cNvPicPr/></pic:nvPicPr>' +
      '<pic:blipFill><a:blip r:embed="' + rid + '"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>' +
      '<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="' + cx + '" cy="' + cy + '"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>' +
      "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
    );
  }

  paragraph(inlines, style, ppr, bold, lead) {
    const head = (style ? '<w:pStyle w:val="' + style + '"/>' : "") + (ppr || "");
    this.counts.paragraphs += 1;
    return "<w:p><w:pPr>" + head + this.latinJc(head, inlineText(inlines)) + "</w:pPr>" + (lead || "") + this.inlines(inlines, !!bold) + "</w:p>";
  }

  // Thai distributed fills a line by spreading what is on it, which is how Thai is set — it
  // has no spaces between words — and not how English is: a paragraph with no Thai in it keeps
  // the ordinary left alignment, so "(2024a)" does not come out as "( 2 0 2 4 a)" and a title
  // does not stretch across the page. Alignment only — ADR 0023 stands.
  latinJc(head, text) {
    if (this.opts.align !== "thai" || head.includes("<w:jc ") || !text || hasThai(text)) return "";
    const style = RE_PSTYLE.exec(head);
    if (style !== null && STYLE_FIXES_ALIGNMENT.has(style[1])) return "";
    return '<w:jc w:val="left"/>';
  }

  // --chapter-title-on-new-line: the number keeps the first line and the heading's own text
  // starts the next one.
  titleBreak(item) {
    if (!this.opts.chapter_title_on_new_line || !chapterTitle(item)) return ""; // writer.py says why (B-01)
    return "<w:r>" + this.rpr(this.marker(false)) + "<w:br/></w:r>";
  }

  // Whether the build writes this document's numbers itself (ADR 0036). One answer for the
  // whole document, never a number here and a field there: a document that renumbers its
  // headings but not its captions goes wrong silently the first time a reader inserts a
  // chapter. The build writes them unless --auto-numbering asks otherwise, because a written
  // number reads the same in all five applications and a counted one does not: LibreOffice
  // draws thaiNumbers as 1, 2, 3, and answers a caption's STYLEREF with the chapter's title.
  // With --auto-numbering the application counts, whole, and references/numbering.md says
  // what each of the other four draws.
  numbersAreText() {
    return !this.opts.auto_numbering;
  }

  // A field and the result the build already knows, between `separate` and `end`.
  fieldRuns(instr, result, rpr) {
    return (
      "<w:r>" + this.rpr(rpr + this.marker(false)) + '<w:fldChar w:fldCharType="begin"/></w:r>' +
      "<w:r>" + this.rpr(rpr + this.marker(false)) + '<w:instrText xml:space="preserve"> ' + esc(instr) + " </w:instrText></w:r>" +
      "<w:r>" + this.rpr(rpr + this.marker(false)) + '<w:fldChar w:fldCharType="separate"/></w:r>' +
      this.runs(result, rpr) +
      "<w:r>" + this.rpr(rpr + this.marker(false)) + '<w:fldChar w:fldCharType="end"/></w:r>'
    );
  }

  // Heading levels the numbering part numbers.
  numberedLevels() {
    const rest = this.opts.heading_numbers ? [2, 3, 4, 5, 6] : [];
    if (this.hasChapters) return new Set([1, ...rest]);
    return new Set(this.opts.heading_numbers ? [1, ...rest] : []);
  }

  headingNumId() {
    return this.nums.length + 2;
  }

  // A heading's inlines and what goes before them: its number, written into the paragraph as
  // text (ADR 0036). The number carries no run properties of its own, so it takes the heading
  // style's. Where the first word is unformatted the number joins its run rather than sitting
  // in one beside it, formatted alike (cause 4).
  numberedHeading(item) {
    const b = item.block;
    const inlines = b.inlines;
    if (!this.numbersAreText()) {
      // the numbering part numbers the heading, through its style or its own list
      let ppr = "";
      if (item.toc_heading) {
        // the contents' title takes no number; its style is based on Heading1, whatever level it is
        // written at, so where Heading1 carries the list the paragraph steps out of it
        ppr = this.headingNumbering() ? '<w:numPr><w:numId w:val="0"/></w:numPr>' : "";
      } else if (this.regions.length && item.region !== "chapters" && this.numberedLevels().has(b.level)) {
        // appendices take their own list ("ภาคผนวก ก"); headings in any other region, none
        ppr = item.region === "appendices" && item.number !== undefined
          ? '<w:numPr><w:ilvl w:val="' + (b.level - 1) + '"/><w:numId w:val="' + APPENDIX_MARK + '"/></w:numPr>'
          : '<w:numPr><w:numId w:val="0"/></w:numPr>';
      }
      return [inlines, ppr, this.titleBreak(item)];
    }
    if (item.number === undefined) return [inlines, "", ""];
    const brk = this.titleBreak(item);
    if (!brk && inlines.length && inlines[0].t === "text" && !isFormatted(inlines[0])) {
      return [[{ ...inlines[0], s: item.number + " " + inlines[0].s }, ...inlines.slice(1)], "", ""];
    }
    const text = brk ? item.number : item.number + " ";
    if (!inlines.length && !brk) return [[{ t: "text", s: text }], "", ""]; // a heading of no words: its number is the whole of it, one run
    return [inlines, "", this.runs(text) + brk];
  }

  // `body` marks the document's own top level: only its paragraphs take the first-line
  // indent — not headings, lists, quotes, tables, code or footnotes.
  // The document's own top level, as layout() arranged it: sections apart by
  // SECTION_MARK, captions, directives, and headings outside the chapters unnumbered.
  body() {
    const out = [];
    for (const item of this.items) {
      const b = item.block;
      if (item.new_section) out.push(SECTION_MARK);
      if (item.caption) {
        out.push(this.caption(item.caption, Boolean(item.keep_next), b.line));
        if (item.caption.kind === "table") this.tableCaption = captionText(item.caption);
      } else if (b.t === "directive") {
        out.push(this.field(listField(b.name, this.opts), "", listEntries(this.items, b.name)));
      } else if (b.t === "heading") {
        this.counts.headings += 1;
        const [inlines, ppr, lead] = this.numberedHeading(item);
        out.push(this.paragraph(inlines, item.toc_heading ? "TOCHeading" : "Heading" + b.level, ppr, false, lead));
      } else {
        out.push(this.blocks([b], 0, false, true, Boolean(item.keep_next)));
      }
      this.more("text", out[out.length - 1]);
    }
    return out.join("");
  }

  // Label and number, bold, then the caption text. Where the document's numbers are the
  // build's own (ADR 0036) the number is text. With --auto-numbering it is the pair of fields
  // Word's own Insert Caption writes — the chapter from a STYLEREF, the count from a SEQ named
  // after the label and starting again at each chapter, in Thai digits when those are asked for
  // — with the results written in, so an application that never updates fields still shows them.
  // settings.xml carries the label itself (captionsXml).
  caption(c, keepNext, line) {
    this.counts.paragraphs += 1;
    const bold = "<w:b/><w:bCs/>";
    const run = (text, rpr) => this.runs(text, rpr);
    // --caption-hanging-indent: the label and number keep the margin and every line after the
    // first is indented, so a caption that runs on reads as one block beside its number
    const hang = halfUp(this.opts.caption_hanging_indent * 1440);
    const [boxLeft, boxRight, boxed] = this.captionBox(c, hang, line);
    const attrs = (boxLeft + hang ? ' w:left="' + (boxLeft + hang) + '"' : "") + (boxRight ? ' w:right="' + boxRight + '"' : "");
    const ind = attrs || hang ? "<w:ind" + attrs + (hang ? ' w:hanging="' + hang + '"' : "") + "/>" : "";
    let ppr = '<w:pStyle w:val="' + CAPTION_STYLE[c.kind] + '"/>' + (keepNext ? "<w:keepNext/>" : "") + ind +
      (c.kind === "figure" && !boxed ? '<w:jc w:val="center"/>' : "") +
      (boxed && this.boxJc(null) ? '<w:jc w:val="' + this.boxJc(null) + '"/>' : "");
    ppr += this.latinJc(ppr, captionText(c));
    const rest = c.inlines;
    if (!this.numbersAreText()) {
      let plain = "<w:p><w:pPr>" + ppr + "</w:pPr>" + run(c.label + " ", bold);
      if (c.chapter) plain += this.fieldRuns("STYLEREF 1 \\s", c.chapter, bold) + run("-", bold);
      // the counter is named after the label, which is what Word's own Insert Caption names it:
      // a caption a reader inserts then continues this document's numbering instead of
      // starting a second count beside it
      const seq = "SEQ " + c.label + " \\* " + (this.opts.thai_digits ? "ThaiArabic" : "ARABIC") +
        (c.reset ? " \\s 1" : "");
      plain += this.fieldRuns(seq, c.seq, bold);
      if (rest.length && rest[0].t === "text") plain += this.inlines([{ ...rest[0], s: " " + rest[0].s }, ...rest.slice(1)]);
      else if (rest.length) plain += run(" ", "") + this.inlines(rest);
      return plain + "</w:p>";
    }
    const head = c.label + " " + ((c.chapter ? c.chapter + "-" : "") + c.seq);
    if (rest.length && rest[0].t === "text" && isBoldOnly(rest[0])) {
      // the caption opens in bold, as the label does: one run, or two formatted alike (cause 4)
      return "<w:p><w:pPr>" + ppr + "</w:pPr>" + this.inlines([{ ...rest[0], s: head + " " + rest[0].s }, ...rest.slice(1)]) + "</w:p>";
    }
    let out = "<w:p><w:pPr>" + ppr + "</w:pPr>" + run(head, bold);
    if (rest.length && rest[0].t === "text") {
      // the space joins the first text run: a run of its own would sit beside one formatted alike (cause 4)
      out += this.inlines([{ ...rest[0], s: " " + rest[0].s }, ...rest.slice(1)]);
    } else if (rest.length) {
      out += run(" ", "") + this.inlines(rest);
    }
    return out + "</w:p>";
  }

  // The indents that make a caption as wide as the picture it belongs to, in twips
  // (--caption-matches-object), or [0, 0] for a caption that fills the text width. Only a
  // picture: a table is written at the full width of the text, so its caption already ends
  // where it does. The width is the one the image was drawn at, and never less than 3 inches
  // (or the text width where that is less); where --center-images centres the picture the slack
  // is split, so the box is centred with it. A caption in a box starts where the picture does,
  // not centred, and is justified at the spaces between words under --align thai (boxJc).
  // A box that hang leaves less than an inch gives its caption the text width instead, and says
  // so (writer.py's caption_box says why).
  // A paragraph inside a box — a table cell, a caption boxed to its picture: the column's own
  // centre or right, and otherwise, under --align thai, justified at the spaces between words;
  // Thai distributed alignment is for the body's paragraphs alone (writer.py's box_jc says why).
  boxJc(jc) {
    if (jc === "center" || jc === "right") return jc;
    if (this.opts.align !== "thai") return null;
    return jc === "left" ? "left" : "both";
  }

  captionBox(c, hang, line) {
    // under more than one picture the caption fills the text width (writer.py says why: B-07)
    if (!(this.opts.caption_matches_object && c.kind === "figure" && this.imageTwips) || this.captionPictures > 1) return [0, 0, false];
    const box = Math.max(Math.min(this.imageTwips, this.textWidthTwips), Math.min(MIN_CAPTION_TWIPS, this.textWidthTwips));
    if (box - hang < MIN_TEXT_TWIPS) {
      this.layoutWarnings.push("line " + line + ": --caption-hanging-indent leaves the caption of this picture" +
        " less than an inch; the caption takes the width of the text");
      return [0, 0, false];
    }
    const slack = this.textWidthTwips - box;
    const left = this.opts.center_images ? Math.floor(slack / 2) : 0;
    return [left, slack - left, true];
  }

  blocks(blocks, level, quote, body, keepNext) {
    level = level || 0;
    const out = [];
    const firstLine = body ? halfUp(this.opts.indent * 1440) : 0;
    for (const b of blocks) {
      const t = b.t;
      const ind = level ? '<w:ind w:left="' + 720 * level + '"/>' : "";
      if (t === "heading") {
        this.counts.headings += 1;
        out.push(this.paragraph(b.inlines, "Heading" + b.level));
      } else if (t === "paragraph") {
        if (imageOnly(b)) this.captionPictures = b.inlines.filter((n) => n.t === "image").length;
        if (this.opts.center_images && imageOnly(b) && body) {
          // at the top level only: a picture in a list or a quotation keeps its place there (B-05)
          // a picture on a line of its own is centred, and takes no first-line indent: an
          // indent would move it off the centre its caption is measured against
          out.push(this.paragraph(b.inlines, null, (keepNext ? "<w:keepNext/>" : "") + '<w:jc w:val="center"/>'));
          continue;
        }
        // a picture alone in its paragraph takes no first-line indent, and one that opens a
        // paragraph is drawn no wider than its first line: a picture as wide as the text would
        // otherwise run past the right margin by the indent
        const alone = imageOnly(b);
        const ppr = (keepNext ? "<w:keepNext/>" : "") + (firstLine && !alone ? '<w:ind w:firstLine="' + firstLine + '"/>' : ind);
        const left = level ? 720 * level : quote ? 720 : 0; // Quote's own left, unless a level replaces it
        const opens = b.inlines.length > 0 && b.inlines[0].t === "image" && !alone;
        this.indentTwips = left + (quote ? 720 : 0) + (opens ? firstLine : 0);
        out.push(this.paragraph(b.inlines, quote ? "Quote" : level ? "ListParagraph" : null, ppr));
        this.indentTwips = 0;
      } else if (t === "code") {
        this.counts.code_blocks += 1;
        for (const line of b.lines.length ? b.lines : [""]) {
          out.push(this.paragraph([{ t: "text", s: line, no_proof: true }], "CodeBlock", ind));
        }
      } else if (t === "quote") {
        out.push(this.blocks(b.blocks, level, true));
      } else if (t === "break") {
        this.counts.paragraphs += 1;
        out.push('<w:p><w:pPr><w:pBdr><w:bottom w:val="single" w:sz="6" w:space="1" w:color="808080"/></w:pBdr></w:pPr></w:p>');
      } else if (t === "list") {
        out.push(this.list(b, level, quote));
      } else if (t === "table") {
        out.push(this.table(b));
      }
    }
    return out.join("");
  }

  // A bullet is drawn by the numbering part, which every application reads the same way. An
  // ordered list's number is written as text instead (ADR 0036): its format is one a reader may
  // not have — LibreOffice draws thaiNumbers as 1, 2, 3 — and the hanging indent and the tab
  // after the marker put it where the numbering put it.
  list(b, level, quote) {
    const out = [];
    const written = this.numbersAreText();
    this.hasOrderedList = this.hasOrderedList || b.ordered;
    let numId = 0;
    if (b.ordered && !written) {
      numId = this.nums.length + 2;
      this.nums.push([numId, b.start, level]);
    }
    const indent = '<w:ind w:left="' + 720 * (level + 1) + '" w:hanging="360"/>';
    for (let n = 0; n < b.items.length; n++) {
      const item = b.items[n];
      this.counts.list_items += 1;
      let first, rest;
      if (item.length && item[0].t === "paragraph") {
        first = item[0].inlines;
        rest = item.slice(1);
      } else {
        first = [];
        rest = item;
      }
      let ppr, lead = "";
      if (first.length && first[0].t === "task") {
        ppr = '<w:ind w:left="' + 720 * (level + 1) + '"/>';
      } else if (b.ordered && !written) {
        ppr = '<w:numPr><w:ilvl w:val="' + Math.min(level, 8) + '"/><w:numId w:val="' + numId + '"/></w:numPr>';
      } else if (b.ordered) {
        const marker = numberText(b.start + n, "decimal", this.opts.thai_digits) + ".";
        ppr = indent;
        lead = this.runs(marker) + "<w:r>" + this.rpr(this.marker(false)) + "<w:tab/></w:r>";
      } else {
        ppr = '<w:numPr><w:ilvl w:val="' + Math.min(level, 8) + '"/><w:numId w:val="1"/></w:numPr>';
      }
      out.push(this.paragraph(first, "ListParagraph", ppr, false, lead));
      out.push(this.blocks(rest, level + 1, quote));
    }
    return out.join("");
  }

  // Twips per column, filling the text width. `auto`: each column a quarter of an equal share, or
  // the width of its longest word where that is more, and the rest shared by the longest line of
  // text the column holds (writer.py's column_widths says what the two warnings may promise).
  columnWidths(b) {
    const n = b.aligns.length;
    const width = this.textWidthTwips;
    const hp = halfUp((this.opts.table_size !== null ? this.opts.table_size : this.opts.size) * 2);
    const need = new Array(n).fill(1);
    const hold = new Array(n).fill(0);
    const word = new Array(n).fill("");
    for (const row of b.rows) {
      row.forEach((cell, ci) => {
        const text = inlineText(cell);
        for (const line of text.split("\n")) {
          let count = 0;
          for (const c of line) if (!THAI_MARKS.has(c.codePointAt(0))) count += 1;
          need[ci] = Math.max(need[ci], count);
        }
        const [twips, token] = widestWord(cell, hp);
        if (twips + CELL_MARGIN_TWIPS > hold[ci]) {
          hold[ci] = twips + CELL_MARGIN_TWIPS;
          word[ci] = token;
        }
      });
    }
    if (this.opts.table_widths === "equal") {
      const share = Math.floor(width / n);
      const short = [...Array(n).keys()].filter((ci) => word[ci] && hold[ci] > share);
      if (short.length) {
        const ci = short.reduce((best, k) => (hold[k] - share > hold[best] - share ? k : best), short[0]);
        this.layoutWarnings.push("line " + b.line + ": column " + (ci + 1) + " of the table may be narrower than its" +
          " longest word, " + codePointLength(word[ci]) + " characters long, which an application then" +
          " breaks inside the word; --table-widths auto shares the page by what each column needs;" +
          " a smaller --table-size, --landscape or fewer columns help where that is not enough");
      }
      return new Array(n).fill(share);
    }
    const floor = Math.floor(width / (4 * n));
    let base = hold.map((h) => Math.max(floor, h));
    let sumBase = base.reduce((a, k) => a + k, 0);
    if (sumBase > width) {
      // not every column can hold its longest word: what each asks above the floor is cut in
      // the same proportion, and the build says which column is shortest of it
      const room = width - floor * n;
      const asked = sumBase - floor * n;
      base = base.map((h) => floor + Math.floor(((h - floor) * room) / asked));
      sumBase = base.reduce((a, k) => a + k, 0);
      // a column with no word asks for its margins: `image` says what became of a picture in it
      const worded = [...Array(n).keys()].filter((k) => word[k]);
      if (worded.length) {
        const ci = worded.reduce((best, k) => (hold[k] - base[k] > hold[best] - base[best] ? k : best), worded[0]);
        this.layoutWarnings.push("line " + b.line + ": the table's " + n + " columns may not all hold their longest" +
          " word at this width; column " + (ci + 1) + ", whose longest word is " + codePointLength(word[ci]) +
          " characters long, falls shortest of it, and an application then breaks inside the word;" +
          " a smaller --table-size, --landscape or fewer columns help");
      }
    }
    const spare = width - sumBase;
    const total = need.reduce((a, k) => a + k, 0);
    const widths = base.map((k, ci) => k + Math.floor((spare * need[ci]) / total));
    widths[n - 1] += width - widths.reduce((a, k) => a + k, 0);
    return widths;
  }

  table(b) {
    this.counts.tables += 1;
    // the caption above it, as the table's own name (writer.py says why)
    const caption = this.tableCaption ? "<w:tblCaption w:val=" + attr(this.tableCaption) + "/>" : "";
    this.tableCaption = "";
    const widths = this.columnWidths(b);
    const grid = widths.map((col) => '<w:gridCol w:w="' + col + '"/>').join("");
    const borders = ["top", "left", "bottom", "right", "insideH", "insideV"].map((s) => "<w:" + s + ' w:val="single" w:sz="4" w:space="0" w:color="808080"/>').join("");
    const rows = [];
    b.rows.forEach((row, ri) => {
      this.counts.table_rows += 1;
      const cells = row.map((cell, ci) => {
        const jc = this.boxJc(b.aligns[ci]);
        // no space after: the body's 6 pt would leave every row taller than its text
        const ppr = (this.opts.table_size !== null ? '<w:pStyle w:val="TableText"/>' : "") + '<w:spacing w:after="0"/>' + (jc ? '<w:jc w:val="' + jc + '"/>' : "");
        // a picture in a cell is drawn no wider than the cell, less its margins (B-06)
        this.indentTwips = this.textWidthTwips - widths[ci] + 216;
        const cellXml = this.paragraph(cell, null, ppr, ri === 0);
        this.indentTwips = 0;
        return '<w:tc><w:tcPr><w:tcW w:w="' + widths[ci] + '" w:type="dxa"/></w:tcPr>' + cellXml + "</w:tc>";
      });
      rows.push("<w:tr>" + (ri === 0 && this.opts.repeat_table_header ? "<w:trPr><w:tblHeader/></w:trPr>" : "") + cells.join("") + "</w:tr>");
    });
    return (
      '<w:tbl><w:tblPr><w:tblW w:w="5000" w:type="pct"/><w:tblBorders>' + borders + "</w:tblBorders>" +
      '<w:tblLayout w:type="autofit"/>' + CELL_MARGINS + caption + "</w:tblPr><w:tblGrid>" + grid + "</w:tblGrid>" + rows.join("") + "</w:tbl>" +
      "<w:p><w:pPr/></w:p>"
    );
  }

  // A field paragraph, and — for a list of contents, tables or figures — the entries it
  // already holds between `separate` and `end`, one paragraph each (ADR 0027). The field
  // opens in the first entry and closes in the last, as Word writes it.
  field(instr, ppr, entries) {
    const char = (kind) => "<w:r>" + this.rpr(this.marker(false)) + '<w:fldChar w:fldCharType="' + kind + '"/></w:r>';
    const instruction = "<w:r>" + this.rpr(this.marker(false)) + '<w:instrText xml:space="preserve"> ' + esc(instr) + " </w:instrText></w:r>";
    if (!entries || !entries.length) {
      return "<w:p><w:pPr>" + (ppr || "") + "</w:pPr>" + char("begin") + instruction + char("separate") + char("end") + "</w:p>";
    }
    this.counts.paragraphs += entries.length;
    const out = [];
    entries.forEach(([level, text], i) => {
      const opening = i === 0 ? char("begin") + instruction + char("separate") : "";
      const closing = i === entries.length - 1 ? char("end") : "";
      const entryPpr = '<w:pStyle w:val="TOC' + Math.min(level, 3) + '"/>';
      out.push(
        "<w:p><w:pPr>" + entryPpr + this.latinJc(entryPpr, text) + "</w:pPr>" + opening +
        this.runs(text) + closing + "</w:p>"
      );
    });
    return out.join("");
  }
}
