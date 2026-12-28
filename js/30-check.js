// SPDX-FileCopyrightText: 2026 Sayam Sriphua
// SPDX-License-Identifier: MIT
// thai-docx — check: the JavaScript port of scripts/thai_docx/check.py. Findings,
// messages, counts and their order match it exactly (ADR 0004, 0023, 0008, 0040).

const OOXML = /*@@OOXML@@*/ null;

const W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main";
const RPR_ORDER = OOXML.rpr_order;
// the same names, one after another: the order Word writes them back in (ooxml.py's RPR_NAMES)
const RPR_NAMES = [...RPR_ORDER[0], ...RPR_ORDER.slice(1)];
const PPR_ORDER = OOXML.ppr_order;
const SETTINGS_ORDER = OOXML.settings_order;
const SECTPR_ORDER = OOXML.sectpr_order;
const TBLPR_ORDER = OOXML.tblpr_order;
const TRPR_ORDER = OOXML.trpr_order;
const TCPR_ORDER = OOXML.tcpr_order;
const LVL_ORDER = OOXML.lvl_order;
const STYLE_ORDER = OOXML.style_order;

// Each name's place in an order; the names of a list inside it share one (ooxml.py's rank).
function rankOf(order) {
  const out = new Map();
  order.forEach((entry, i) => {
    for (const name of typeof entry === "string" ? [entry] : entry) out.set(name, i);
  });
  return out;
}

// ST_OnOff: "off" is one of these values, "on" any other or none (ooxml.py's is_on).
const OFF = new Set(["0", "false", "off"]);
function isOn(el) {
  return !OFF.has(el.get(w("val")));
}
const INVISIBLE = OOXML.invisible;
// Every other format character (Unicode category Cf), from the list both implementations read,
// so neither asks its own runtime's Unicode tables, which differ in version (ADR 0008).
const FORMAT = new Set(OOXML.format.flatMap(([first, last]) => Array.from({ length: last - first + 1 }, (_, k) => String.fromCodePoint(first + k))));

// U+FDD0 to U+FDEF, and the last two code points of every plane.
function isNoncharacter(cp) {
  return (cp >= 0xfdd0 && cp <= 0xfdef) || (cp & 0xfffe) === 0xfffe;
}

// How a character a reader cannot see is named in a message, or null.
function unseen(ch) {
  if (Object.prototype.hasOwnProperty.call(INVISIBLE, ch)) return INVISIBLE[ch];
  const cp = ch.codePointAt(0);
  if (FORMAT.has(ch)) return "U+" + cp.toString(16).toUpperCase().padStart(4, "0") + ", a format character";
  if (isNoncharacter(cp)) return "U+" + cp.toString(16).toUpperCase().padStart(4, "0") + ", a noncharacter";
  return null;
}
const THAI_FONTS = new Set(OOXML.thai_fonts);

const MAX_PART = 32 * 1024 * 1024;
const MAX_TOTAL = 64 * 1024 * 1024;
const MAX_ELEMENTS = 3000000; // check.py says why (D-04)

// Elements counted on the bytes, as check.py counts them: a "<" not followed by "/", "!" or "?".
function countElements(data) {
  let n = 0;
  for (let i = 0; i + 1 < data.length; i++) {
    if (data[i] === 60 && data[i + 1] !== 47 && data[i + 1] !== 33 && data[i + 1] !== 63) n++;
  }
  return n;
}
const MAX_FILE = 64 * 1024 * 1024;
const COMPAT_URI = "http://schemas.microsoft.com/office/word";
const TEXT_PARTS = /^word\/(document|comments|footnotes|endnotes|header[0-9]*|footer[0-9]*)\.xml$/;
const RELATIONSHIPS = ["http://schemas.openxmlformats.org/officeDocument/2006/relationships/",
  "http://purl.oclc.org/ooxml/officeDocument/relationships/"];
const TEXT_KINDS = ["header", "footer", "footnotes", "endnotes", "comments"];
const STRICT_W = "http://purl.oclc.org/ooxml/wordprocessingml/main";
const MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}";

function w(tag) {
  return "{" + W + "}" + tag;
}

function local(tag) {
  const i = tag.lastIndexOf("}");
  return i < 0 ? tag : tag.slice(i + 1);
}

const RPR_RANK = rankOf(RPR_ORDER), PPR_RANK = rankOf(PPR_ORDER), SETTINGS_RANK = rankOf(SETTINGS_ORDER);
const LVL_RANK = rankOf(LVL_ORDER), STYLE_RANK = rankOf(STYLE_ORDER);
const STRUCTURE = [["sectPr", rankOf(SECTPR_ORDER)], ["tblPr", rankOf(TBLPR_ORDER)], ["trPr", rankOf(TRPR_ORDER)],
  ["tcPr", rankOf(TCPR_ORDER)]];

function isThai(ch) {
  return ch >= "฀" && ch <= "๿";
}

// A character of a complex script: the run holding it is marked <w:cs/> (ooxml.py's is_complex).
const COMPLEX_SCRIPT = OOXML.complex_script;
function isComplex(ch) {
  const cp = ch.codePointAt(0);
  return COMPLEX_SCRIPT.some(([a, b]) => a <= cp && cp <= b);
}

// U+200C and U+200D between two letters of a complex script other than Thai: how Persian and
// Devanagari spell, so text, not an invisible character (ooxml.py's joins; B-D1). `chars` is the
// text as code points.
const JOINERS = "\u200c\u200d";
function joins(chars, i) {
  return JOINERS.includes(chars[i]) && i > 0 && i < chars.length - 1 &&
    [chars[i - 1], chars[i + 1]].every((c) => isComplex(c) && !isThai(c));
}

// How the first invisible character in `text` is named — the five by name first, then any other
// in text order — or null. A joiner that joins is not one (ooxml.py's unseen_in).
function unseenIn(text) {
  const chars = Array.from(text);
  const kept = chars.filter((ch, i) => !joins(chars, i)).join("");
  for (const ch of Object.keys(INVISIBLE)) if (kept.indexOf(ch) !== -1) return INVISIBLE[ch];
  for (const ch of kept) {
    const label = unseen(ch);
    if (label !== null) return label;
  }
  return null;
}

// How much of one code the JSON lists, and what a name taken from the file may show — check.py
// says why (the review of 0.3.0, D-10, D-11).
const LISTED = 20;
const VALUES_SHOWN = 3; // of one setting declared again and again, the rest counted
const QUOTED_MAX = 64;
const FONT_MAX = 31; // a font's name: 31 characters in Windows and Word (check.py says why)
// every space the input takes (the others are refused by forbiddenChar): a font's name neither
// begins nor ends with one
const FONT_SPACES = " \t\n\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000";
const PLAIN = new Set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_./()[]+&,");

// The order Python sorts names in: by code point, not by UTF-16 unit as sort() alone would.
function byCodePoints(a, b) {
  const x = [...a], y = [...b];
  for (let i = 0; i < x.length && i < y.length; i++) {
    const d = x[i].codePointAt(0) - y[i].codePointAt(0);
    if (d) return d;
  }
  return x.length - y.length;
}

// one argument only: it is handed to map(), which would pass the index as a second
function quoted(value) {
  return quotedTo(value, QUOTED_MAX);
}

function quotedTo(value, most) {
  const shown = [];
  for (const c of value) {
    if (shown.length === most) return shown.slice(0, most - 1).join("") + "…"; // read no further (check.py says why)
    shown.push(PLAIN.has(c) || (c >= "\u0e00" && c <= "\u0e7f") ? c : "?");
  }
  return shown.join("");
}

// The path of a file, cut at its head: the file's own name stands last (check.py's quoted_path).
function quotedPath(path) {
  // one unit more than QUOTED_MAX characters can take, a character being one or two: enough to tell
  // whether there are more, and to show the last of them
  const chars = [...path.slice(-2 * QUOTED_MAX - 1)];
  return chars.length <= QUOTED_MAX ? quoted(path) : "…" + quoted(chars.slice(1 - QUOTED_MAX).join(""));
}

// The spaces other than U+0020 among an array of characters, by code (check.py says why)
function spacesNamed(spaces) {
  const codes = [...new Set(spaces.filter((c) => c !== " ")
    .map((c) => "U+" + c.codePointAt(0).toString(16).toUpperCase().padStart(4, "0")))];
  return codes.length ? " (" + codes.join(", ") + ")" : "";
}

// At most LISTED items of each kind — of each code, where `kind` says nothing finer — in order,
// and how many of each code were left out.
function listed(items, kind = (item) => item.code) {
  const seen = new Map();
  const kept = [];
  const omitted = new Map();
  for (const item of items) {
    const of = kind(item);
    seen.set(of, (seen.get(of) || 0) + 1);
    if (seen.get(of) <= LISTED) kept.push(item);
    else omitted.set(item.code, (omitted.get(item.code) || 0) + 1);
  }
  return [kept, [...omitted].map(([code, count]) => ({ code, count }))];
}

class Report {
  constructor(label) {
    this.path = label;
    this.error = null;  // the path could not be read at all: not about the document
    this.findings = [];
    this.warnings = [];
    this.warned = new Set();
    this.counts = {};
    this.numbering = null; // which way the document's numbers are made (ADR 0037)
  }

  find(code, part, message) {
    this.findings.push({ code, part: quoted(part), message });
  }

  warn(code, part, message) {
    const entry = { code, part: quoted(part), message };
    const key = entry.code + "\u0000" + entry.part + "\u0000" + entry.message;
    if (!this.warned.has(key)) { // a set: a search of every warning before it took 101 s (D-06)
      this.warned.add(key);
      this.warnings.push(entry);
    }
  }

  get ok() {
    return this.error === null && this.findings.length === 0;
  }

  asDict() {
    if (this.error !== null) return { ok: false, file: this.path, error: this.error };
    const [findings, findingsOmitted] = listed(this.findings);
    const [warnings, warningsOmitted] = listed(this.warnings);
    const out = { ok: this.ok, file: this.path, counts: this.counts, findings };
    if (findingsOmitted.length) out.findings_omitted = findingsOmitted;
    out.warnings = warnings;
    if (warningsOmitted.length) out.warnings_omitted = warningsOmitted;
    if (this.numbering !== null) out.numbering = this.numbering;
    return out;
  }
}

// An entry read as XML: named .xml or .rels, in any case, as OPC matches part names.
function isMarkup(name) {
  const lower = asciiLower(name);
  return lower.endsWith(".xml") || lower.endsWith(".rels");
}

// Whether a part declares a DOCTYPE, its letters in any case, as check.py's DOCTYPE reads it: on the
// bytes. A string of the part, made a character at a time, takes forty times its size.
const DOCTYPE = utf8("<!DOCTYPE");
function declaresDoctype(data) {
  for (let i = data.indexOf(DOCTYPE[0]); i !== -1; i = data.indexOf(DOCTYPE[0], i + 1)) {
    let k = 1;
    while (k < DOCTYPE.length && (k === 1 ? data[i + k] : data[i + k] & 0xdf) === DOCTYPE[k]) k++; // 0xdf: a letter as a capital
    if (k === DOCTYPE.length) return true;
  }
  return false;
}

// The package's XML parts and the names of all its entries, or null with a finding; every entry
// is read, only the XML kept (check.py's _read_parts says why).
function readParts(bytes, report) {
  if (bytes.length > MAX_FILE) {
    report.find("size", "", "package file is larger than " + MAX_FILE + " bytes; refused");
    return null;
  }
  let entries;
  try {
    entries = readZipDirectory(bytes);
  } catch (e) {
    if (!(e instanceof ZipError)) throw e;
    report.find("package", "", "not a zip package");
    return null;
  }
  const seen = new Set();
  for (const e of entries) {
    if (seen.has(e.name)) {
      report.find("package", e.name, "entry name appears more than once");
      return null;
    }
    seen.add(e.name);
  }
  let total = 0;
  for (const e of entries) total += e.fileSize;
  if (total > MAX_TOTAL || entries.some((e) => e.fileSize > MAX_PART)) {
    report.find("size", "", "package would decompress to " + total + " bytes; refused");
    return null;
  }
  // every entry, not only the parts read (check.py says why)
  for (const e of entries) {
    if ((e.method !== 0 && e.method !== 8) || (e.flags & 0x1)) {
      report.find("package", e.name, "entry uses encryption or a compression method other than stored or deflate");
      return null;
    }
  }
  const parts = new Map();
  for (const e of entries) {
    let data;
    try {
      data = readZipEntry(bytes, e);
    } catch (err) {
      if (!(err instanceof ZipError)) throw err;
      report.find("package", e.name, "entry cannot be read (corrupt data or checksum)");
      return null;
    }
    if (!isMarkup(e.name)) continue;
    if (declaresDoctype(data)) {
      report.find("doctype", e.name, "XML part declares a DOCTYPE; refused");
      return null;
    }
    parts.set(e.name, data);
  }
  let elements = 0;
  for (const data of parts.values()) elements += countElements(data);
  if (elements > MAX_ELEMENTS) {
    report.find("size", "", "the XML holds " + elements + " elements, more than " + MAX_ELEMENTS + "; refused");
    return null;
  }
  return [parts, entries.map((e) => e.name)];
}

const RE_DECLARED_ENCODING = /^\uFEFF?<\?xml[^>]*?[ \t\r\n]encoding[ \t\r\n]*=[ \t\r\n]*["']([^"']*)["']/;

// No declared encoding, or UTF-8: the only XML both implementations read the same way.
function declaresUtf8(text) {
  const m = RE_DECLARED_ENCODING.exec(text);
  return m === null || ["utf-8", "utf8"].includes(m[1].toLowerCase());
}

function parseParts(parts, report) {
  const trees = new Map();
  for (const [name, data] of parts) {
    // Decided on the bytes: a NUL is valid UTF-8 and never valid XML, and it is what UTF-16 and
    // UCS-4 are full of (check.py's _parse says why that matters there)
    if (data.includes(0)) {
      report.find("package", name, "XML part is not UTF-8");
      continue;
    }
    const text = data.length >= 2 && ((data[0] === 0xff && data[1] === 0xfe) || (data[0] === 0xfe && data[1] === 0xff)) ? null : fromUtf8(data);
    if (text === null || !declaresUtf8(text)) {
      report.find("package", name, "XML part is not UTF-8");
      continue;
    }
    try {
      trees.set(name, parseXml(text));
    } catch (e) {
      if (!(e instanceof XmlError)) throw e;
      report.find("package", name, "XML is not well-formed");
    }
  }
  return trees;
}

// A part name matches in any case (OPC); ASCII only, which both runtimes lower alike.
function asciiLower(name) {
  return name.replace(/[A-Z]/g, (c) => String.fromCharCode(c.charCodeAt(0) + 32));
}

// A relationship's target as a part name: relative to the folder of `source`, or to the
// package's root when it begins with a slash.
function resolvePart(source, target) {
  const path = target.startsWith("/") ? [] : source.split("/").slice(0, -1);
  for (const segment of target.split("/")) {
    if (segment === "..") {
      if (path.length) path.pop();
    } else if (segment !== "" && segment !== ".") path.push(segment);
  }
  return path.join("/");
}

// [kind, part] for each relationship of `source` ("" for the package's own) to a part the
// package holds. `names` maps each part name, lowered, to the name itself.
function related(names, treeOf, source) {
  const cut = source.lastIndexOf("/");
  const folder = cut < 0 ? "" : source.slice(0, cut), file = source.slice(cut + 1);
  const relsName = names.get(asciiLower((folder ? folder + "/" : "") + "_rels/" + file + ".rels"));
  const root = relsName === undefined ? null : treeOf(relsName);
  const out = [];
  for (const rel of root === null ? [] : root.children) {
    const kind = rel.get("Type") || "";
    const prefix = RELATIONSHIPS.find((p) => kind.startsWith(p));
    if (local(rel.tag) !== "Relationship" || rel.get("TargetMode") === "External" || prefix === undefined) continue;
    const name = names.get(asciiLower(resolvePart(source, rel.get("Target") || "")));
    if (name !== undefined) out.push([kind.slice(prefix.length), name]);
  }
  return out;
}

// Which part is which, as Word finds them (check.py's part_roles says how).
const R_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}";

// The first relationship id a part refers to that its own relationships do not hold (check.py's
// _dangling says why: B-02).
function dangling(name, root, lowered, treeOf) {
  const slash = name.lastIndexOf("/");
  const folder = slash < 0 ? "" : name.slice(0, slash + 1);
  const rels = treeOf(lowered.get(asciiLower(folder + "_rels/" + name.slice(slash + 1) + ".rels")) || "");
  const held = new Set(rels === null ? [] : rels.children.map((r) => r.get("Id")));
  for (const el of root.iter()) {
    for (const [key, value] of el.attrib) {
      if (key.startsWith(R_NS) && ["id", "embed", "link"].includes(key.slice(R_NS.length)) && !held.has(value)) return value;
    }
  }
  return null;
}

function partRoles(names, treeOf) {
  const lowered = new Map();
  for (let i = names.length - 1; i >= 0; i--) lowered.set(asciiLower(names[i]), names[i]);
  const found = related(lowered, treeOf, "").find(([kind]) => kind === "officeDocument");
  let main = found === undefined ? null : found[1];
  if (main === null && names.includes("word/document.xml")) main = "word/document.xml";
  const roles = { document: main, text: [], footnotes: null, styles: null, numbering: null, settings: null };
  if (main === null) return roles;
  const text = new Set([main, ...names.filter((n) => TEXT_PARTS.test(n))]);
  for (const [kind, name] of related(lowered, treeOf, main)) {
    if (TEXT_KINDS.includes(kind)) text.add(name);
    if (["footnotes", "styles", "numbering", "settings"].includes(kind) && roles[kind] === null) roles[kind] = name;
  }
  for (const kind of ["footnotes", "styles", "numbering", "settings"]) {
    if (roles[kind] === null && names.includes("word/" + kind + ".xml")) roles[kind] = "word/" + kind + ".xml";
  }
  roles.text = names.filter((n) => text.has(n));
  return roles;
}

// partRoles for a package the checker has already read without a finding that refuses it.
function partRolesOf(parts) {
  return partRoles([...parts.keys()], (name) => {
    if (!asciiLower(name).endsWith(".rels") || !parts.has(name)) return null;
    const text = fromUtf8(parts.get(name));
    if (text === null) return null;
    try {
      return parseXml(text);
    } catch (e) {
      if (!(e instanceof XmlError)) throw e;
      return null;
    }
  });
}

// A run's formatting as a comparable value; rsid attributes are noise. Flat — each element
// opens, its children follow, and it closes — and built with a stack of its own, because the
// input sets the depth and neither implementation reads by recursion where it does (ADR 0017).
// A run that stands inside is a run of its own, and is compared as one.
function canonical(el) {
  if (el === null) return "";
  const out = [];
  const pending = [el];
  while (pending.length) {
    const node = pending.pop();
    if (node === null) {
      out.push("/"); // the element before it closes here
      continue;
    }
    const attrs = [];
    for (const [k, v] of node.attrib) if (!local(k).startsWith("rsid")) attrs.push([local(k), v]);
    attrs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : a[1] < b[1] ? -1 : a[1] > b[1] ? 1 : 0));
    out.push(JSON.stringify([local(node.tag), attrs]));
    pending.push(null);
    for (let i = node.children.length - 1; i >= 0; i--) if (node.children[i].tag !== w("r")) pending.push(node.children[i]);
  }
  return out.join("\n");
}

function checkOrder(el, ranks, part, report, what) {
  let lastRank = -1;
  let lastName = "";
  for (const child of el.children) {
    const name = local(child.tag);
    if (!ranks.has(name)) continue;
    const at = ranks.get(name);
    if (at < lastRank) {
      report.find("order", part, "in " + what + ", <w:" + name + "> must come before <w:" + lastName + ">");
      return;
    }
    lastRank = at;
    lastName = name;
  }
}

function checkStructure(root, part, report) {
  for (const [tag, ranks] of STRUCTURE) for (const el of root.iter(w(tag))) checkOrder(el, ranks, part, report, "w:" + tag);
}

function checkRprTwins(rpr, part, report, what, thai) {
  const fonts = rpr.find(w("rFonts"));
  if (fonts !== null) {
    // a name the build would not write; one name is one warning (check.py says why)
    for (const a of ["ascii", "hAnsi", "eastAsia", "cs"]) {
      const name = fonts.get(w(a));
      if (name === null) continue;
      const chars = [...name];
      const kept = fontStripped(chars);
      if (kept.length === chars.length) continue;
      let s = 0;
      while (FONT_SPACES.includes(chars[s])) s += 1;
      report.warn("font", part, "in " + what + ", font '" + quotedTo(name, FONT_MAX) + "' begins or ends with a space" +
        spacesNamed(chars.slice(0, s).concat(chars.slice(s + kept.length))) + ", which no font's name does, so it may name no font installed");
    }
    const latin = ["ascii", "hAnsi", "asciiTheme", "hAnsiTheme"].some((a) => !!fonts.get(w(a)));
    const cs = fonts.get(w("cs")) || fonts.get(w("cstheme"));
    if (latin && !cs) report.find("5", part, "in " + what + ", w:rFonts names a Latin font but no w:cs font");
    else if (thai && cs && !fonts.get(w("cstheme")) && !THAI_FONTS.has(fontStripped([...cs]).join("").toLowerCase())) {
      report.warn("font", part, "in " + what + ", complex-script font '" + quotedTo(cs, FONT_MAX) + "' is not known to carry Thai glyphs");
    }
  }
  for (const [latin, twin] of [["sz", "szCs"], ["b", "bCs"], ["i", "iCs"]]) {
    if (rpr.find(w(latin)) !== null && rpr.find(w(twin)) === null) {
      report.find("5", part, "in " + what + ", <w:" + latin + "> has no <w:" + twin + "> beside it");
    }
  }
}

function checkSettings(part, root, report) {
  checkOrder(root, SETTINGS_RANK, part, report, "w:settings");
  const modes = [];
  for (const cs of root.iter(w("compatSetting"))) {
    if (cs.get(w("name")) === "compatibilityMode" && cs.get(w("uri")) === COMPAT_URI) modes.push(cs.get(w("val")));
  }
  if (!(modes.length === 1 && modes[0] === "15")) {
    const shown = modes.slice(0, VALUES_SHOWN).map((m) => (m === null ? "no w:val" : quoted(m))).join(", ");
    const more = modes.length > VALUES_SHOWN ? " and " + (modes.length - VALUES_SHOWN) + " more" : "";
    report.find("1", part, "compatibilityMode declared as " + (shown || "nothing") + more + "; must be exactly one 15");
  }
}

function checkTextPart(name, root, report, roles) {
  for (const parent of root.iter()) {
    if (!parent.children.some((c) => c.tag === w("r"))) continue;
    let previous = null;
    let prevHasText = false;
    for (const run of parent.children) {
      if (run.tag !== w("r")) {
        previous = null;
        prevHasText = false;
        continue;
      }
      const rpr = run.find(w("rPr"));
      // deleted text is text (check.py says why)
      const texts = run.children.filter((c) => c.tag === w("t") || c.tag === w("delText"));
      const hasText = texts.length > 0;
      let thai = false;
      let complexText = false;
      for (const t of texts) {
        for (const ch of t.text || "") {
          if (isThai(ch)) thai = true; // the font warning's: Thai glyphs
          if (isComplex(ch)) complexText = true;
        }
      }
      if (rpr !== null) {
        checkOrder(rpr, RPR_RANK, name, report, "a run's w:rPr");
        checkRprTwins(rpr, name, report, "a run", thai);
      }
      if (hasText) {
        report.counts.runs = (report.counts.runs || 0) + 1;
        const cs = rpr === null ? null : rpr.find(w("cs"));
        const marked = cs !== null && isOn(cs);
        // <w:rtl/> makes a run use its complex-script properties too (check.py says why: B-08)
        const rtl = rpr === null ? null : rpr.find(w("rtl"));
        const rightToLeft = rtl !== null && isOn(rtl);
        // one direction only: a run that holds no complex script may carry the marker, because
        // --force-cs-whole-doc writes it on every run and that file is ours too
        if (complexText && !marked && !rightToLeft) {
          report.find("2", name, "a run whose text is complex script has no <w:cs/> element");
        }
        if (marked) {
          const lang = rpr.find(w("lang"));
          if (lang !== null && lang.get(w("bidi")) === "th-TH") {
            report.counts.thai_language_runs = (report.counts.thai_language_runs || 0) + 1;
          }
        }
        for (const t of texts) {
          const label = unseenIn(t.text || "");
          if (label !== null) report.find("invisible", name, "text contains " + label);
        }
      }
      const shape = canonical(rpr);
      if (hasText && prevHasText && shape === previous) {
        report.find("4", name, "two adjacent runs carry identical formatting; a word may be split across them");
      }
      previous = shape;
      prevHasText = hasText;
    }
  }
  for (const p of root.iter(w("p"))) {
    const ppr = p.find(w("pPr"));
    if (ppr === null) continue;
    checkOrder(ppr, PPR_RANK, name, report, "a paragraph's w:pPr");
    const mark = ppr.find(w("rPr"));
    if (mark !== null) {
      checkOrder(mark, RPR_RANK, name, report, "a paragraph mark's w:rPr");
      checkRprTwins(mark, name, report, "a paragraph mark", false);
    }
  }
  checkStructure(root, name, report);
  report.counts.paragraphs = (report.counts.paragraphs || 0) + root.countDescendants(w("p"));
  if (name === roles.document) report.counts.tables = root.countDescendants(w("tbl"));
  if (name === roles.footnotes) {
    let k = 0;
    for (const f of root.iter(w("footnote"))) {
      const type = f.get(w("type"));
      if (type !== "separator" && type !== "continuationSeparator") k++;
    }
    report.counts.footnotes = k;
  }
}

// What a tracked change says the formatting was: history, not formatting any text has.
function historyOf(root) {
  const out = new Set();
  for (const change of root.iter()) {
    if ((change.tag !== w("rPrChange") && change.tag !== w("pPrChange")) || out.has(change)) continue; // one inside another was read with it
    for (const el of change.iter()) if (el !== change) out.add(el);
  }
  return out;
}

function checkStyles(name, root, report) {
  const history = historyOf(root);
  for (const style of root.iter(w("style"))) checkOrder(style, STYLE_RANK, name, report, "w:style");
  for (const rpr of root.iter(w("rPr"))) {
    checkOrder(rpr, RPR_RANK, name, report, "a style's w:rPr");
    if (!history.has(rpr)) checkRprTwins(rpr, name, report, "a style", true);
  }
  for (const ppr of root.iter(w("pPr"))) checkOrder(ppr, PPR_RANK, name, report, "a style's w:pPr");
  checkStructure(root, name, report);
}

function checkNumbering(name, root, report) {
  for (const lvl of root.iter(w("lvl"))) {
    const fmt = lvl.find(w("numFmt"));
    const rprForFonts = lvl.find(w("rPr"));
    const fonts = rprForFonts === null ? null : rprForFonts.find(w("rFonts"));
    if (fmt !== null && fmt.get(w("val")) === "bullet" && fonts !== null) {
      if ([...fonts.attrib.values()].some((v) => v === "Symbol")) {
        report.find("5", name, "a bullet level uses the Symbol font; bullets need a Thai-capable font");
      }
    }
    checkOrder(lvl, LVL_RANK, name, report, "w:lvl");
    const ppr = lvl.find(w("pPr"));
    if (ppr !== null) checkOrder(ppr, PPR_RANK, name, report, "a numbering level's w:pPr");
    const rpr = lvl.find(w("rPr"));
    if (rpr !== null) {
      checkOrder(rpr, RPR_RANK, name, report, "a numbering level's w:rPr");
      checkRprTwins(rpr, name, report, "a numbering level", false);
    }
  }
}

// Check a package's bytes; `label` is what the report names as its file.
// The <w:noProof/> of every run whose text holds no complex script: code, which the build writes
// as no language (check.py's _proofless_code; B-D2).
function prooflessCode(root) {
  const out = new Set();
  for (const run of root.iter(w("r"))) {
    const rpr = run.find(w("rPr"));
    if (rpr === null) continue;
    let text = "";
    // its own text, the children: a nested run is a run of its own (check.py says why)
    for (const t of run.children) if (t.tag === w("t") || t.tag === w("delText")) text += t.text || "";
    if (!Array.from(text).some(isComplex)) for (const el of rpr.findall(w("noProof"))) out.add(el);
  }
  return out;
}

function checkBytes(bytes, label) {
  const report = new Report(label);
  const read = readParts(bytes, report);
  if (read === null) return report;
  const [parts, names] = read;
  const trees = parseParts(parts, report);
  const roles = partRoles(names, (name) => (trees.has(name) ? trees.get(name) : null));
  const document = roles.document;
  if (document === null) {
    report.find("package", "", "no main document (word/document.xml, or the part _rels/.rels names);" +
      " not a WordprocessingML package");
    return report;
  }
  // a part the document reads is XML by its name, or it is refused (check.py says why: D-01)
  for (const name of [document, ...roles.text, roles.styles, roles.numbering, roles.settings]) {
    if (name !== null && !isMarkup(name)) {
      report.find("package", name, "the document reads " + quoted(name) + " as one of its parts, and that name does not end in .xml; refused");
      return report;
    }
  }
  if (!trees.has(document)) return report;  // not UTF-8 or not well-formed, and found so above
  const tag = trees.get(document).tag;
  if (tag !== w("document")) {
    if (tag.startsWith("{" + STRICT_W + "}")) {
      report.find("package", document, "Strict Open XML (ISO/IEC 29500 Strict) is not read: every element" +
        " would be missed; save it from Word as Word Document (.docx)");
    } else report.find("package", document, "the main document is not a WordprocessingML document");
    return report;
  }
  const named = new Set([roles.styles, roles.numbering, roles.settings, ...roles.text].filter((n) => n !== null));
  for (const [name, root] of trees) {
    if (!name.startsWith("word/") && !named.has(name)) continue;
    const code = prooflessCode(root), history = historyOf(root);
    let off = true;
    for (const el of root.iter(w("noProof"))) if (isOn(el) && !code.has(el) && !history.has(el)) off = false;
    if (!off) report.find("3", name, "<w:noProof/> switches Thai proofing — and Thai line breaking — off");
  }
  const settings = roles.settings || "word/settings.xml";
  if (!trees.has(settings)) report.find("1", settings, "no settings part; compatibilityMode is not declared");
  else checkSettings(settings, trees.get(settings), report);
  const lowered = new Map(names.map((n) => [asciiLower(n), n]));
  for (const name of roles.text) {
    if (!trees.has(name)) continue;
    const missing = dangling(name, trees.get(name), lowered, (n) => (trees.has(n) ? trees.get(n) : null));
    if (missing !== null) {
      report.find("package", name, "refers to relationship " + quoted(missing) + ", which its own relationships do not hold");
      return report;
    }
  }
  for (const name of roles.text) if (trees.has(name)) checkTextPart(name, trees.get(name), report, roles);
  if (roles.styles !== null && trees.has(roles.styles)) checkStyles(roles.styles, trees.get(roles.styles), report);
  if (roles.numbering !== null && trees.has(roles.numbering)) checkNumbering(roles.numbering, trees.get(roles.numbering), report);
  report.numbering = numberingKind(trees.get(document), trees.get(roles.styles || "") || null, trees.get(roles.numbering || "") || null);
  return report;
}

// The space after a written number, and what joins SEQ into another name: each a list written
// out, never \s or \b, which Python reads another way (check.py says what is in each, and why).
const WRITTEN_SPACE = "[ \\t\\n\\r\\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]";
const WRITTEN_HEADING = new RegExp("^(?:(?:บทที่|ภาคผนวก)" + WRITTEN_SPACE + "|[0-9๐-๙]+(?:\\.[0-9๐-๙]+)*\\.?" + WRITTEN_SPACE + ")");
const WRITTEN_CAPTION = new RegExp("^(?:ตารางที่|รูปที่|Table|Figure)" + WRITTEN_SPACE + "*[0-9๐-๙ก-ฮA-Za-z]+(?:[-.][0-9๐-๙]+)?");
const WRITTEN_ITEM = /^[0-9๐-๙]+[.)](?![0-9๐-๙])/;
const SEQ_FIELD = /(?<![A-Za-z0-9_])SEQ(?![A-Za-z0-9_])/;

// Every paragraph as the elements that are its own, itself the first (check.py's _paragraphs
// says which they are, and why).
function* paragraphsOf(document) {
  const paragraph = w("p"), either = MC + "AlternateContent";
  const pending = [document], owners = [null];
  while (pending.length) {
    const el = pending.pop();
    let own = owners.pop();
    if (el === null) {
      yield own;
      continue;
    }
    if (el.tag === paragraph) {
      own = [el];
      pending.push(null);
      owners.push(own);
    } else if (own !== null) own.push(el);
    const inside = el.tag === either ? el.children.slice(0, 1) : el.children;
    for (let i = inside.length - 1; i >= 0; i--) {
      pending.push(inside[i]);
      owners.push(own);
    }
  }
}

// Which way the document's numbers are made (check.py's numbering_kind says how and why).
function numberingKind(document, styles, numbering) {
  const headingStyles = new Set(), captionStyles = new Set(), countedStyles = new Set(), listingStyles = new Set();
  for (const style of styles === null ? [] : styles.iter(w("style"))) {
    const sid = style.get(w("styleId")) || "";
    const nameEl = style.find(w("name"));
    const name = nameEl === null ? "" : (nameEl.get(w("val")) || "").toLowerCase();
    if (name.startsWith("heading ") || sid.toLowerCase().startsWith("heading")) headingStyles.add(sid);
    if (name.includes("caption") || sid.toLowerCase().includes("caption")) captionStyles.add(sid);
    if (name.startsWith("toc ") || name === "table of figures" || sid.toLowerCase().startsWith("toc") ||
        sid.toLowerCase().startsWith("tableoffigures")) listingStyles.add(sid);
    const ppr = style.find(w("pPr"));
    const numPr = ppr === null ? null : ppr.find(w("numPr"));
    const num = numPr === null ? null : numPr.find(w("numId"));
    if (num !== null && ![null, "0"].includes(num.get(w("val")))) countedStyles.add(sid);
  }
  const formats = new Map(); // by number, the levels of the definition it names: one table, however many name it
  if (numbering !== null) {
    const abstract = new Map(); // the last of an id, as check.py's dict
    for (const a of numbering.iter(w("abstractNum"))) {
      abstract.set(a.get(w("abstractNumId")), new Map(a.findall(w("lvl")).map((lvl) => [lvl.get(w("ilvl")), lvl.find(w("numFmt"))])));
    }
    for (const lvl of numbering.iter(w("lvl"))) {
      const tied = lvl.find(w("pStyle"));
      if (tied !== null) countedStyles.add(tied.get(w("val")));
    }
    for (const num of numbering.iter(w("num"))) {
      const ref = num.find(w("abstractNumId"));
      if (ref !== null && abstract.has(ref.get(w("val")))) formats.set(num.get(w("numId")), abstract.get(ref.get(w("val"))));
    }
  }
  const found = { automatic: { headings: 0, captions: 0, lists: 0 }, written: { headings: 0, captions: 0, lists: 0 } };
  for (const own of paragraphsOf(document)) {
    const ppr = own[0].find(w("pPr"));
    const styleEl = ppr === null ? null : ppr.find(w("pStyle"));
    const style = styleEl === null ? "" : styleEl.get(w("val")) || "";
    const numPr = ppr === null ? null : ppr.find(w("numPr"));
    const numId = numPr === null ? null : numPr.find(w("numId"));
    const ilvl = numPr === null ? null : numPr.find(w("ilvl"));
    const ownNum = numId === null ? null : numId.get(w("val"));
    const held = (tag) => own.filter((el) => el.tag === w(tag));
    const text = held("t").map((t) => t.text || "").join("");
    const fields = [...held("instrText").map((t) => t.text || ""), ...held("fldSimple").map((f) => f.get(w("instr")) || "")].join(" ");
    if (listingStyles.has(style)) continue;
    if (headingStyles.has(style)) {
      if (![null, "0"].includes(ownNum) || (ownNum === null && countedStyles.has(style))) found.automatic.headings += 1;
      else if (WRITTEN_HEADING.test(text)) found.written.headings += 1;
    } else if (SEQ_FIELD.test(fields)) found.automatic.captions += 1;
    else if (captionStyles.has(style) || WRITTEN_CAPTION.test(text)) {
      if (WRITTEN_CAPTION.test(text)) found.written.captions += 1;
    } else if (![null, "0"].includes(ownNum)) {
      const levels = formats.get(ownNum) || new Map();
      const fmt = levels.get(ilvl === null ? "0" : ilvl.get(w("val")) || "0") || null;
      if (fmt === null || !["bullet", "none"].includes(fmt.get(w("val")))) found.automatic.lists += 1;
    } else if (WRITTEN_ITEM.test(text)) found.written.lists += 1;
  }
  const automatic = Object.values(found.automatic).some((n) => n > 0), written = Object.values(found.written).some((n) => n > 0);
  const kind = automatic && written ? "mixed" : automatic ? "automatic" : written ? "written" : "none";
  return { kind, automatic: found.automatic, written: found.written };
}
