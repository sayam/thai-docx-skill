// SPDX-FileCopyrightText: 2026 Sayam Sriphua
// SPDX-License-Identifier: MIT
// thai-docx — parts: the port of scripts/thai_docx/parts.py. The package around the body: sections,
// styles, numbering, settings, footnotes, headers and footers, and the package in order.

// The paragraph at `at` belongs to a field: it carries part of one, or a field opened in an
// earlier paragraph and has not closed by the time this one starts.
function holdsAField(xml, at) {
  const last = xml.slice(at);
  if (last.includes("<w:fldChar") || last.includes("<w:instrText")) return true;
  const before = xml.slice(0, at);
  const times = (needle) => before.split(needle).length - 1;
  return times('w:fldCharType="begin"') > times('w:fldCharType="end"');
}

// Close a section in the properties of its last top-level paragraph — a table's is the
// empty paragraph after it — so no empty paragraph can spill onto a page of its own.
//
// A paragraph a field holds is not one to close in. Updating a field rewrites every paragraph
// between its begin and its end, and a section break sitting on one of them goes with it; a list
// of contents, tables or figures at the end of a region would hand Word the whole region to lose
// (docs/evidence/2026-09-20-the-field-keeps-nothing-of-the-section.md). Such a section gets a
// paragraph of its own after the list, which is what --toc has always written.
function endSection(xml, sect) {
  const at = xml.lastIndexOf("<w:p>");
  if (holdsAField(xml, at)) return xml + "<w:p><w:pPr>" + sect + "</w:pPr></w:p>";
  if (xml.startsWith("<w:p><w:pPr/>", at)) return xml.slice(0, at) + "<w:p><w:pPr>" + sect + "</w:pPr>" + xml.slice(at + "<w:p><w:pPr/>".length);
  const end = xml.indexOf("</w:pPr>", at);
  return xml.slice(0, end) + sect + xml.slice(end);
}

// A Writer that also writes every other part, and the whole package in order.
// the built-in look of Heading 1 … 6: [points above the body size, bold, italic]
const HEADING_LOOK = [[4, true, false], [2, true, false], [0, true, false], [0, true, true], [0, true, false], [0, false, true]];

// what a picture is written in, declared by every part that can hold one
const DRAWING_NAMESPACES = 'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" ' +
  'xmlns:a="' + DRAWING + '" xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"';

function relationshipsXml(rels) {
  return XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
    rels.map(([rid, kind, target, ext]) => '<Relationship Id="' + rid + '" Type="' + kind + '" Target=' + attr(target) +
      (ext ? ' TargetMode="External"/>' : "/>")).join("") + "</Relationships>";
}

class Package extends Writer {
  // Heading n's font as the front matter names it (null: the document's), and the rest of its
  // run properties in schema order — the built-in look, with what heading-n changes (ADR 0020).
  // The style and the number Word draws for the heading both take them.
  headingRun(n) {
    const p = this.headingProps.get(n) || {};
    const [more, bold, italic] = HEADING_LOOK[n - 1];
    const pt = has(p, "size") ? p.size : this.opts.size + more;
    const half = String(halfUp(pt * 2));
    return [has(p, "font") ? p.font : null,
      ((has(p, "bold") ? p.bold : bold) ? "<w:b/><w:bCs/>" : "") + ((has(p, "italic") ? p.italic : italic) ? "<w:i/><w:iCs/>" : "") +
      (p.strike ? "<w:strike/>" : "") +
      (has(p, "color") ? '<w:color w:val="' + p.color + '"/>' : "") +
      '<w:sz w:val="' + half + '"/><w:szCs w:val="' + half + '"/>' +
      (p.underline ? '<w:u w:val="' + p.underline + '"/>' : "")];
  }

  documentXml(body) {
    const [pw, ph, top, right, bottom, left] = this.page;
    const rids = []; // [kind, numbered part, plain part]
    for (const kind of this.pageParts()) {
      const numbered = this.rel(REL + kind, kind + "1.xml");
      rids.push([kind, numbered, this.plainPagePart() ? this.rel(REL + kind, kind + "2.xml") : null]);
    }
    const toc = this.opts.toc ? this.field('TOC \\o "1-3" \\h \\z \\u', "", listEntries(this.items, "toc")) + "<w:p><w:pPr/></w:p>" : "";
    const numbers = this.opts.thai_digits ? "thaiNumbers" : "decimal";
    // A cover shows the plain parts; front pages count ก ข ค from ก, the rest from 1.
    const sect = (region, start) => {
      let refs = "";
      for (const [kind, numbered, plain] of rids) {
        if (region === "cover") {
          refs += "<w:" + kind + 'Reference w:type="default" r:id="' + plain + '"/>';
          continue;
        }
        refs += "<w:" + kind + 'Reference w:type="default" r:id="' + numbered + '"/>';
        if (this.titlePage()) refs += "<w:" + kind + 'Reference w:type="first" r:id="' + plain + '"/>';
      }
      let pg;
      if (region === null) pg = this.opts.thai_digits ? '<w:pgNumType w:fmt="thaiNumbers"/>' : "";
      else if (region === "cover") pg = "";
      else {
        let front = FRONT_NUMBERS[this.opts.front_page_numbers];
        if (front === "decimal" && this.opts.thai_digits) front = "thaiNumbers";
        pg = '<w:pgNumType w:fmt="' + (region === "front" ? front : numbers) + '"' + (start ? ' w:start="1"' : "") + "/>";
      }
      return (
        "<w:sectPr>" + refs + this.footnoteFormat() + '<w:pgSz w:w="' + pw + '" w:h="' + ph + '"' + (this.opts.landscape ? ' w:orient="landscape"' : "") + "/>" +
        '<w:pgMar w:top="' + top + '" w:right="' + right + '" w:bottom="' + bottom + '" w:left="' + left +
        '" w:header="720" w:footer="720" w:gutter="0"/>' + pg +
        (this.titlePage() && region !== "cover" ? "<w:titlePg/>" : "") + "</w:sectPr>"
      );
    };
    if (!this.regions.length) {
      body += sect(null, false);
    } else {
      const pieces = body.split(SECTION_MARK);
      const started = new Set();
      this.regions.forEach((region, k) => {
        const group = region === "front" ? "front" : region === "cover" ? "cover" : "numbered";
        const xml = sect(region, !started.has(group));
        started.add(group);
        pieces[k] = k === this.regions.length - 1 ? pieces[k] + xml : endSection(pieces[k], xml);
      });
      body = pieces.join("");
    }
    return (
      XML_DECL + '<w:document xmlns:w="' + W + '" xmlns:r="' + NS_R + '" ' + DRAWING_NAMESPACES + ">" +
      "<w:body>" + toc + body + "</w:body></w:document>"
    );
  }

  footnotesXml() {
    const parts = [
      '<w:footnote w:type="separator" w:id="-1"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:separator/></w:r></w:p></w:footnote>',
      '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:continuationSeparator/></w:r></w:p></w:footnote>',
    ];
    const mark = "<w:r>" + this.rpr('<w:rStyle w:val="FootnoteReference"/>' + this.marker(false)) + "<w:footnoteRef/></w:r>" +
      "<w:r>" + this.rpr(this.marker(false)) + "<w:tab/></w:r>";
    this.partRels = this.footnoteRels; // a link or a picture here is this part's (B-02, B-03)
    this.doc.footnoteOrder.forEach((label, k) => {
      const fid = k + 1;
      this.counts.footnotes += 1;
      const blocks = this.doc.footnotes.get(label);
      let first, rest;
      if (blocks.length && blocks[0].t === "paragraph") {
        first = blocks[0].inlines;
        rest = blocks.slice(1);
      } else {
        first = [];
        rest = blocks;
      }
      this.counts.paragraphs += 1;
      const head = '<w:pStyle w:val="FootnoteText"/>';
      const body = "<w:p><w:pPr>" + head + this.latinJc(head, inlineText(first)) + "</w:pPr>" + mark + this.inlines(first) + "</w:p>" +
        this.blocks(rest);
      parts.push('<w:footnote w:id="' + fid + '">' + body + "</w:footnote>");
      this.more("text", parts[parts.length - 1]);
    });
    this.partRels = this.rels;
    const body = parts.join("");
    const drawing = body.includes("<w:drawing>") ? " " + DRAWING_NAMESPACES : ""; // only where a picture is
    return XML_DECL + '<w:footnotes xmlns:w="' + W + '" xmlns:r="' + NS_R + '"' + drawing + ">" + body + "</w:footnotes>";
  }

  stylesXml() {
    const font = attr(this.opts.font);
    const size = this.opts.size;
    const small = Math.max(size - 3, 1);
    const hp = (pt) => String(halfUp(pt * 2));
    const jc = this.opts.align === "thai" ? '<w:jc w:val="thaiDistribute"/>' : "";
    const ppr = '<w:spacing w:after="120" w:line="' + halfUp(this.opts.line_spacing * 240) + '" w:lineRule="auto"/>' + jc;
    // The built-in look, with what the front matter's heading-n changes (ADR 0020).
    const heading = (n) => {
      const p = this.headingProps.get(n) || {};
      const [name, rest] = this.headingRun(n);
      const face = name !== null ? attr(name) : "";
      const rpr = (face ? "<w:rFonts w:ascii=" + face + " w:hAnsi=" + face + " w:cs=" + face + " w:eastAsia=" + face + "/>" : "") + rest;
      let spacing = '<w:spacing w:before="' + (has(p, "before") ? p.before : n === 1 ? 240 : 200) + '" w:after="' + (has(p, "after") ? p.after : 80) + '"';
      spacing += has(p, "line") ? ' w:line="' + p.line + '" w:lineRule="auto"/>' : "/>";
      const num = this.headingNumbering() && this.numberedLevels().has(n)
        ? '<w:numPr><w:ilvl w:val="' + (n - 1) + '"/><w:numId w:val="' + this.headingNumId() + '"/></w:numPr>' : "";
      let ind = "";
      if (has(p, "left") || has(p, "first")) {
        ind = "<w:ind" + (has(p, "left") ? ' w:left="' + p.left + '"' : "");
        if (has(p, "first")) ind += p.first < 0 ? ' w:hanging="' + -p.first + '"' : ' w:firstLine="' + p.first + '"';
        ind += "/>";
      }
      return (
        '<w:style w:type="paragraph" w:styleId="Heading' + n + '"><w:name w:val="heading ' + n + '"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/><w:qFormat/>' +
        "<w:pPr><w:keepNext/><w:keepLines/>" + (p.break ? "<w:pageBreakBefore/>" : "") + num + spacing + ind +
        '<w:jc w:val="' + (has(p, "jc") ? p.jc : "left") + '"/><w:outlineLvl w:val="' + (n - 1) + '"/></w:pPr>' +
        "<w:rPr>" + rpr + "</w:rPr></w:style>"
      );
    };
    // A style Word applies itself (a TOC entry, a header): missing from the file, Word
    // takes its own template's definition — another font and size — so it is written out.
    const own = (styleId, name, ppr) =>
      '<w:style w:type="paragraph" w:styleId="' + styleId + '"><w:name w:val="' + name + '"/><w:basedOn w:val="Normal"/><w:next w:val="Normal"/>' +
      (ppr ? "<w:pPr>" + ppr + "</w:pPr>" : "") +
      "<w:rPr><w:rFonts w:ascii=" + font + " w:hAnsi=" + font + " w:cs=" + font + " w:eastAsia=" + font + "/>" +
      '<w:sz w:val="' + hp(size) + '"/><w:szCs w:val="' + hp(size) + '"/></w:rPr></w:style>';
    let applied = "";
    if (this.opts.toc) applied += own("TOC1", "toc 1") + own("TOC2", "toc 2", '<w:ind w:left="240"/>') + own("TOC3", "toc 3", '<w:ind w:left="480"/>');
    for (const kind of this.pageParts()) applied += own(kind[0].toUpperCase() + kind.slice(1), kind);
    const kinds = [...new Set(this.items.filter((item) => item.caption).map((item) => item.caption.kind))].sort();
    if (kinds.length) {
      // a caption style of its own for each kind: the list of tables and the list of figures
      // collect the paragraphs in one style, where they used to collect SEQ fields (ADR 0036)
      applied += own("Caption", "caption", '<w:spacing w:before="120" w:after="120"/>');
      for (const kind of kinds) {
        applied += '<w:style w:type="paragraph" w:styleId="' + CAPTION_STYLE[kind] + '"><w:name w:val="' +
          CAPTION_STYLE_NAME[kind] + '"/><w:basedOn w:val="Caption"/><w:next w:val="Normal"/></w:style>';
      }
    }
    if (this.items.some((item) => item.block.t === "directive" && item.block.name !== "toc")) applied += own("TableofFigures", "table of figures");
    if (this.items.some((item) => item.block.t === "directive") && !this.opts.toc) {
      // the entries of all three lists are in these; a list of tables or figures has its own in TOC 1
      applied += own("TOC1", "toc 1") + own("TOC2", "toc 2", '<w:ind w:left="240"/>') + own("TOC3", "toc 3", '<w:ind w:left="480"/>');
    }
    if (this.items.some((item) => item.toc_heading)) {
      // the title above the contents, as Word's own TOC Heading (parts.py says why)
      applied += '<w:style w:type="paragraph" w:styleId="TOCHeading"><w:name w:val="TOC Heading"/><w:basedOn w:val="Heading1"/>' +
        '<w:next w:val="Normal"/><w:pPr><w:outlineLvl w:val="9"/></w:pPr></w:style>';
    }
    if (this.opts.table_size !== null) {
      const pt = hp(this.opts.table_size);
      applied += '<w:style w:type="paragraph" w:styleId="TableText"><w:name w:val="Table Text"/><w:basedOn w:val="Normal"/><w:qFormat/>' +
        '<w:rPr><w:sz w:val="' + pt + '"/><w:szCs w:val="' + pt + '"/></w:rPr></w:style>';
    }
    return (
      XML_DECL + '<w:styles xmlns:w="' + W + '">' +
      "<w:docDefaults><w:rPrDefault><w:rPr>" +
      "<w:rFonts w:ascii=" + font + " w:hAnsi=" + font + " w:cs=" + font + " w:eastAsia=" + font + "/>" +
      '<w:sz w:val="' + hp(size) + '"/><w:szCs w:val="' + hp(size) + '"/><w:lang w:val="en-US" w:eastAsia="en-US"' + (this.opts.thai_language ? ' w:bidi="th-TH"' : "") + "/>" +
      "</w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>" +
      ppr + "</w:pPr></w:pPrDefault></w:docDefaults>" +
      // Normal repeats what the defaults above already say: an application that reads styles
      // but not w:docDefaults (WPS numbers one) then still has the spacing, the alignment, the
      // font and the size
      '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/><w:qFormat/>' +
      "<w:pPr>" + ppr + "</w:pPr><w:rPr>" +
      "<w:rFonts w:ascii=" + font + " w:hAnsi=" + font + " w:cs=" + font + " w:eastAsia=" + font + "/>" +
      '<w:sz w:val="' + hp(size) + '"/><w:szCs w:val="' + hp(size) + '"/>' + this.styleLang + "</w:rPr></w:style>" +
      [1, 2, 3, 4, 5, 6].map((n) => heading(n)).join("") +
      '<w:style w:type="paragraph" w:styleId="ListParagraph"><w:name w:val="List Paragraph"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:ind w:left="720"/><w:contextualSpacing/></w:pPr></w:style>' +
      '<w:style w:type="paragraph" w:styleId="Quote"><w:name w:val="Quote"/><w:basedOn w:val="Normal"/><w:qFormat/><w:pPr><w:ind w:left="720" w:right="720"/></w:pPr><w:rPr><w:i/><w:iCs/></w:rPr></w:style>' +
      '<w:style w:type="paragraph" w:styleId="CodeBlock"><w:name w:val="Code Block"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:jc w:val="left"/></w:pPr><w:rPr><w:rFonts w:ascii="' +
      CODE_FONT + '" w:hAnsi="' + CODE_FONT + '" w:cs=' + font + '/><w:sz w:val="' + hp(small) + '"/><w:szCs w:val="' + hp(small) + '"/></w:rPr></w:style>' +
      '<w:style w:type="paragraph" w:styleId="FootnoteText"><w:name w:val="footnote text"/><w:basedOn w:val="Normal"/><w:pPr><w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:ind w:left="360" w:hanging="360"/></w:pPr><w:rPr><w:sz w:val="' +
      hp(small) + '"/><w:szCs w:val="' + hp(small) + '"/></w:rPr></w:style>' +
      '<w:style w:type="character" w:styleId="FootnoteReference"><w:name w:val="footnote reference"/><w:rPr><w:vertAlign w:val="superscript"/></w:rPr></w:style>' +
      '<w:style w:type="character" w:styleId="Hyperlink"><w:name w:val="Hyperlink"/><w:rPr><w:rFonts w:ascii=' + font + " w:hAnsi=" + font + " w:cs=" + font + '/><w:color w:val="0563C1"/><w:u w:val="single"/></w:rPr></w:style>' +
      applied +
      "</w:styles>"
    );
  }

  // Only the bullet list is numbered by the package now: every other marker and number is
  // written into the document as text (ADR 0036), because an application that does not know a
  // format draws it its own way — thaiNumbers as 1, 2, 3 — and then the same file reads
  // differently in two readers.
  headingNumId() {
    return this.nums.length + 2;
  }

  // Whether the package numbers the headings: not where the numbers are the build's own text,
  // and not where no heading outside the appendices takes a number at all.
  headingNumbering() {
    return !this.numbersAreText() && this.items.some((item) => item.number !== undefined && item.region !== "appendices");
  }

  // The bullet list, and — unless the numbers are the build's own text (ADR 0036) — the ordered
  // lists, the headings and the appendices.
  numberingXml() {
    const font = attr(this.opts.font);
    const fmt = this.opts.thai_digits ? "thaiNumbers" : "decimal";
    let bullet = "";
    let decimal = "";
    // a level with no font of its own is drawn in the application's default, which need not
    // carry Thai: WPS showed "บทที่ ๑" as Latin letters until every level named one
    const half = String(halfUp(this.opts.size * 2));
    const levelFont = "<w:rPr><w:rFonts w:ascii=" + font + " w:hAnsi=" + font + " w:cs=" + font + "/>" +
      '<w:sz w:val="' + half + '"/><w:szCs w:val="' + half + '"/>' + this.cs + "</w:rPr>";
    // A heading level's number is drawn as its heading is — "บทที่ 1" at Heading 1's size, not
    // the body's — naming the font all the same; levels past Heading 6 have none.
    const headingFont = (l) => {
      if (l >= HEADING_LOOK.length) return levelFont;
      const [name, rest] = this.headingRun(l + 1);
      const face = name !== null ? attr(name) : font;
      return "<w:rPr><w:rFonts w:ascii=" + face + " w:hAnsi=" + face + " w:cs=" + face + "/>" + rest + this.cs + "</w:rPr>";
    };
    for (let l = 0; l < 9; l++) {
      bullet += '<w:lvl w:ilvl="' + l + '"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="•"/><w:lvlJc w:val="left"/>' +
        '<w:pPr><w:ind w:left="' + 720 * (l + 1) + '" w:hanging="360"/></w:pPr>' + levelFont + "</w:lvl>";
      decimal += '<w:lvl w:ilvl="' + l + '"><w:start w:val="1"/><w:numFmt w:val="' + fmt + '"/><w:lvlText w:val="%' + (l + 1) + '."/><w:lvlJc w:val="left"/>' +
        '<w:pPr><w:ind w:left="' + 720 * (l + 1) + '" w:hanging="360"/></w:pPr>' + levelFont + "</w:lvl>";
    }
    let nums = '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>' + this.nums.map(([nid, start, level]) =>
      '<w:num w:numId="' + nid + '"><w:abstractNumId w:val="1"/><w:lvlOverride w:ilvl="' + Math.min(level, 8) +
      '"><w:startOverride w:val="' + start + '"/></w:lvlOverride></w:num>').join("");
    if (this.numbersAreText()) {
      return (
        XML_DECL + '<w:numbering xmlns:w="' + W + '">' +
        '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>' + bullet + "</w:abstractNum>" +
        '<w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
      );
    }
    let headings = "";
    const levelsOn = this.headingNumbering() ? this.numberedLevels() : new Set();
    if (levelsOn.size) {
      // "1." for a # heading — "บทที่ 1" with chapters — then "1.1", "1.1.1" ... followed by a space, no hanging indent
      let levels = "";
      for (let l = 0; l < 9; l++) {
        const text = l === 0 ? (this.hasChapters ? this.opts.chapter_label + " %1" : "%1.") : Array.from({ length: l + 1 }, (_, k) => "%" + (k + 1)).join(".");
        levels += '<w:lvl w:ilvl="' + l + '"><w:start w:val="1"/><w:numFmt w:val="' + fmt + '"/>' +
          (levelsOn.has(l + 1) ? '<w:pStyle w:val="Heading' + (l + 1) + '"/>' : "") +
          '<w:suff w:val="space"/><w:lvlText w:val=' + attr(text) + '/><w:lvlJc w:val="left"/>' + headingFont(l) + "</w:lvl>";
      }
      headings = '<w:abstractNum w:abstractNumId="2"><w:multiLevelType w:val="multilevel"/>' + levels + "</w:abstractNum>";
      nums += '<w:num w:numId="' + this.headingNumId() + '"><w:abstractNumId w:val="2"/></w:num>';
    }
    if (this.items.some((item) => item.number !== undefined && item.region === "appendices")) {
      // "ภาคผนวก ก", then "ก.1", "ก.1.1" with --heading-numbers; set on each heading, linked to no style
      let first = APPENDIX_NUMBERS[this.opts.appendix_numbers];
      if (first === "decimal" && this.opts.thai_digits) first = "thaiNumbers";
      let levels = "";
      for (let l = 0; l < 9; l++) {
        const text = l === 0 ? this.opts.appendix_label + " %1" : Array.from({ length: l + 1 }, (_, k) => "%" + (k + 1)).join(".");
        levels += '<w:lvl w:ilvl="' + l + '"><w:start w:val="1"/><w:numFmt w:val="' + (l === 0 ? first : fmt) + '"/>' +
          '<w:suff w:val="space"/><w:lvlText w:val=' + attr(text) + '/><w:lvlJc w:val="left"/>' + headingFont(l) + "</w:lvl>";
      }
      headings += '<w:abstractNum w:abstractNumId="3"><w:multiLevelType w:val="multilevel"/>' + levels + "</w:abstractNum>";
      nums += '<w:num w:numId="' + (this.headingNumId() + 1) + '"><w:abstractNumId w:val="3"/></w:num>';
    }
    return (
      XML_DECL + '<w:numbering xmlns:w="' + W + '">' +
      '<w:abstractNum w:abstractNumId="0"><w:multiLevelType w:val="hybridMultilevel"/>' + bullet + "</w:abstractNum>" +
      // the ordered lists' definition only where there is one: a flag that reaches nothing
      // changes no byte, and the settings registry says so (ADR 0028)
      (this.nums.length ? '<w:abstractNum w:abstractNumId="1"><w:multiLevelType w:val="hybridMultilevel"/>' + decimal + "</w:abstractNum>" : "") +
      headings + nums + "</w:numbering>"
    );
  }

  // The theme, naming this document's font as the document's own. A package with no theme leaves
  // Word to resolve +Body and +Headings against its own built-in Office theme, and everything
  // Word makes afterwards — a table it inserts, the Caption style it creates the first time a
  // caption is inserted — comes out in that theme's Latin font instead of the document's, with
  // the font box showing no name at all. w:themeFontLang in settings.xml already says which
  // language takes which theme font; this is the part it points at (ADR 0027). Nothing in the
  // document refers to the theme: every style names its fonts outright, so the theme changes no
  // run this build writes. It is there for what the reader adds.
  themeXml() {
    const font = attr(this.opts.font);
    const faces = ["latin", "ea", "cs"].map((tag) => "<a:" + tag + " typeface=" + font + "/>").join("");
    // a colour scheme is required, and these are the twelve the Office theme names
    const colours = [
      ["dk1", "windowText", "000000"], ["lt1", "window", "FFFFFF"], ["dk2", "44546A", ""],
      ["lt2", "E7E6E6", ""], ["accent1", "4472C4", ""], ["accent2", "ED7D31", ""],
      ["accent3", "A5A5A5", ""], ["accent4", "FFC000", ""], ["accent5", "5B9BD5", ""],
      ["accent6", "70AD47", ""], ["hlink", "0563C1", ""], ["folHlink", "954F72", ""],
    ].map(([tag, val, last]) => "<a:" + tag + ">" +
      (val.startsWith("window") ? '<a:sysClr val="' + val + '" lastClr="' + last + '"/>' : '<a:srgbClr val="' + val + '"/>') +
      "</a:" + tag + ">").join("");
    // three of each is what the format asks for; a document this skill writes uses none of them
    const fill = '<a:solidFill><a:schemeClr val="phClr"/></a:solidFill>';
    const line = '<a:ln w="6350" cap="flat" cmpd="sng" algn="ctr">' + fill + '<a:prstDash val="solid"/></a:ln>';
    return (
      XML_DECL + '<a:theme xmlns:a="' + DRAWING + '" name="Office Theme"><a:themeElements>' +
      '<a:clrScheme name="Office">' + colours + "</a:clrScheme>" +
      '<a:fontScheme name="Office"><a:majorFont>' + faces + "</a:majorFont>" +
      "<a:minorFont>" + faces + "</a:minorFont></a:fontScheme>" +
      '<a:fmtScheme name="Office">' +
      "<a:fillStyleLst>" + fill.repeat(3) + "</a:fillStyleLst>" +
      "<a:lnStyleLst>" + line.repeat(3) + "</a:lnStyleLst>" +
      "<a:effectStyleLst>" + "<a:effectStyle><a:effectLst/></a:effectStyle>".repeat(3) + "</a:effectStyleLst>" +
      "<a:bgFillStyleLst>" + fill.repeat(3) + "</a:bgFillStyleLst>" +
      "</a:fmtScheme></a:themeElements></a:theme>"
    );
  }

  settingsXml() {
    const parts = [];
    if (this.opts.hide_spelling_errors) parts.push("<w:hideSpellingErrors/><w:hideGrammaticalErrors/>");
    parts.push('<w:defaultTabStop w:val="720"/><w:characterSpacingControl w:val="doNotCompress"/>');
    if (this.opts.toc || this.items.some((item) => item.block.t === "directive")) parts.push('<w:updateFields w:val="true"/>');
    if (this.doc.footnoteOrder.length) {
      const fmt = this.opts.thai_digits ? '<w:numFmt w:val="thaiNumbers"/>' : "";
      parts.push("<w:footnotePr>" + fmt + '<w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr>');
    }
    const uri = ' w:uri="http://schemas.microsoft.com/office/word" ';
    // Thai distributed spreads a line that ends in a manual break letter by letter across the
    // page; Word's "don't expand character spaces on a line ending with SHIFT+RETURN" keeps
    // such a line as it is. It goes before every compatSetting.
    const shiftReturn = this.opts.align === "thai" ? "<w:doNotExpandShiftReturn/>" : "";
    parts.push(
      "<w:compat>" + shiftReturn +
      '<w:compatSetting w:name="compatibilityMode"' + uri + 'w:val="15"/>' +
      '<w:compatSetting w:name="overrideTableStyleFontSizeAndJustification"' + uri + 'w:val="1"/>' +
      '<w:compatSetting w:name="enableOpenTypeFeatures"' + uri + 'w:val="1"/>' +
      '<w:compatSetting w:name="doNotFlipMirrorIndents"' + uri + 'w:val="1"/>' +
      '<w:compatSetting w:name="differentiateMultirowTableHeaders"' + uri + 'w:val="1"/>' +
      "</w:compat>" +
      '<w:themeFontLang w:val="en-US"' + (this.opts.thai_language ? ' w:bidi="th-TH"' : "") + "/>"
    );
    parts.push(this.captionsXml());
    return XML_DECL + '<w:settings xmlns:w="' + W + '">' + parts.join("") + "</w:settings>";
  }

  // The caption labels the document uses, so Word's own Insert Caption offers them. Only where
  // the application counts (--auto-numbering): a reader who inserts a caption there continues
  // the document's numbering, and one who inserts a caption into a document whose numbers are
  // text would start a counter of its own beside them — the half-numbered document ADR 0036
  // refuses. Word keeps a label the user makes in their own profile, not in the file; written
  // here, the label travels with the document, already carrying its number format, its chapter
  // number and the side of the table or figure it belongs on.
  captionsXml() {
    if (this.numbersAreText()) return "";
    const kinds = ["table", "figure"].filter((k) => this.items.some((item) => item.caption && item.caption.kind === k));
    if (!kinds.length) return "";
    const fmt = this.opts.thai_digits ? "thaiNumbers" : "decimal";
    const chapter = this.regions.length ? "1" : "0";
    // a table's caption goes above it and a figure's below it, as the build writes them
    const pos = { table: "above", figure: "below" };
    return "<w:captions>" + kinds.map((kind) =>
      "<w:caption w:name=" + attr(this.opts[kind + "_label"]) + ' w:pos="' + pos[kind] + '" w:chapNum="' + chapter +
      '" w:heading="0" w:noLabel="0" w:numFmt="' + fmt + '" w:sep="hyphen"/>').join("") + "</w:captions>";
  }

  // Thai-digit footnote marks, for the section; settings.xml says the same for the document.
  footnoteFormat() {
    return this.opts.thai_digits && this.doc.footnoteOrder.length ? '<w:footnotePr><w:numFmt w:val="thaiNumbers"/></w:footnotePr>' : "";
  }

  // Where the page number goes; only when there is one.
  pageNumberPart() {
    return this.opts.page_numbers.startsWith("bottom-") ? "footer" : "header";
  }

  // "header", "footer", both or neither: where --header, --footer and --page-numbers put something.
  pageParts() {
    return ["header", "footer"].filter((kind) => this.opts[kind] !== null || (this.opts.page_numbers && this.pageNumberPart() === kind));
  }

  // A header or footer without the page number: for a first page without it, and a cover.
  plainPagePart() {
    return this.titlePage() || (this.regions.length > 0 && this.regions[0] === "cover");
  }

  titlePage() {
    return Boolean(this.opts.page_numbers) && !this.opts.page_number_on_first;
  }

  // The text of --header or --footer, centred, then the page number when it goes
  // here — except on a first page that goes without it. A part with neither is written
  // out empty, so no application falls back to the numbered one.
  pagePartXml(kind, first) {
    const style = '<w:pStyle w:val="' + kind[0].toUpperCase() + kind.slice(1) + '"/>';
    let body = "";
    if (this.opts[kind] !== null) {
      body += "<w:p><w:pPr>" + style + '<w:jc w:val="center"/></w:pPr>' + this.runs(this.opts[kind]) + "</w:p>";
    }
    if (this.opts.page_numbers && this.pageNumberPart() === kind && !first) {
      body += this.field("PAGE", style + '<w:jc w:val="' + this.opts.page_numbers.split("-")[1] + '"/>');
    }
    const tag = kind === "header" ? "hdr" : "ftr";
    return XML_DECL + "<w:" + tag + ' xmlns:w="' + W + '">' + (body || "<w:p><w:pPr>" + style + "</w:pPr></w:p>") + "</w:" + tag + ">";
  }

  coreXml() {
    const fm = this.doc.frontMatter;
    let inner = "";
    if (fm.get("title")) inner += "<dc:title>" + esc(fm.get("title")) + "</dc:title>";
    if (fm.get("author")) inner += "<dc:creator>" + esc(fm.get("author")) + "</dc:creator>";
    return (
      XML_DECL + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" ' +
      'xmlns:dc="http://purl.org/dc/elements/1.1/">' + inner + "</cp:coreProperties>"
    );
  }

  pkg() {
    const body = this.body();
    let document = this.documentXml(body);
    const overrides = [
      ["/word/document.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"],
      ["/word/styles.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"],
      ["/word/settings.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.settings+xml"],
      ["/word/numbering.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.numbering+xml"],
      ["/word/theme/theme1.xml", "application/vnd.openxmlformats-officedocument.theme+xml"],
      ["/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"],
    ];
    this.rel(REL + "styles", "styles.xml");
    this.rel(REL + "settings", "settings.xml");
    this.rel(REL + "numbering", "numbering.xml");
    this.rel(REL + "theme", "theme/theme1.xml");
    let footnotes = null;
    if (this.doc.footnoteOrder.length) {
      this.rel(REL + "footnotes", "footnotes.xml");
      overrides.push(["/word/footnotes.xml", "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml"]);
      footnotes = this.footnotesXml();
    }
    document = document.replaceAll(APPENDIX_MARK, String(this.headingNumId() + 1));
    const pageParts = []; // [part name, xml]
    for (const kind of this.pageParts()) {
      for (const [n, first] of this.plainPagePart() ? [["1", false], ["2", true]] : [["1", false]]) {
        overrides.push(["/word/" + kind + n + ".xml", "application/vnd.openxmlformats-officedocument.wordprocessingml." + kind + "+xml"]);
        pageParts.push(["word/" + kind + n + ".xml", this.pagePartXml(kind, first)]);
      }
    }
    let defaults = '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>';
    const exts = [...new Set(this.media.map(([name]) => name.slice(name.lastIndexOf(".") + 1)))].sort();
    for (const ext of exts) defaults += '<Default Extension="' + ext + '" ContentType="image/' + ext + '"/>';
    const parts = [
      ["[Content_Types].xml", XML_DECL + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' + defaults +
        overrides.map(([p, ct]) => '<Override PartName="' + p + '" ContentType="' + ct + '"/>').join("") + "</Types>"],
      ["_rels/.rels", XML_DECL + '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
        '<Relationship Id="rId1" Type="' + REL + 'officeDocument" Target="word/document.xml"/>' +
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>' +
        "</Relationships>"],
      ["docProps/core.xml", this.coreXml()],
      ["word/document.xml", document],
      ["word/styles.xml", this.stylesXml()],
      ["word/settings.xml", this.settingsXml()],
      ["word/numbering.xml", this.numberingXml()],
      ["word/theme/theme1.xml", this.themeXml()],
    ];
    if (footnotes !== null) parts.push(["word/footnotes.xml", footnotes]);
    extend(parts, pageParts);
    parts.push(["word/_rels/document.xml.rels", relationshipsXml(this.rels)]);
    if (this.footnoteRels.length) parts.push(["word/_rels/footnotes.xml.rels", relationshipsXml(this.footnoteRels)]);
    for (const m of this.media) parts.push(m);
    return parts.map(([name, data]) => [name, typeof data === "string" ? utf8(data) : data]);
  }
}
