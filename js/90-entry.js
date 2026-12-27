// SPDX-FileCopyrightText: 2026 Sayam Sriphua
// SPDX-License-Identifier: MIT
// thai-docx — entry: the command line under Node.js, and the ThaiDocx object for a
// sandbox that runs JavaScript with no file system (ADR 0007, 0008, 0040).

const OS_ERRORS = { ENOENT: "No such file or directory", EACCES: "Permission denied", EISDIR: "Is a directory", ENOTDIR: "Not a directory",
  EEXIST: "File exists", ENOSPC: "No space left on device", EFBIG: "File too large", EDQUOT: "Disk quota exceeded",
  ENOTREG: "not a regular file" };

function osError(e, otherwise = "cannot be read") {
  return OS_ERRORS[e && e.code] || otherwise;
}

const PARTIAL = ".partial"; // what writeWhole adds to a path until the file is whole

// The whole file or none of it, and only at `p` — write_whole() in thai_docx/package.py, which
// says why: a new PATH.partial (never written through a link planted under that name), then put
// in place, so a write cut short leaves the old file and a link at `p` is replaced, not followed;
// a directory, a FIFO, a device or a socket at `p` is refused before anything is opened; a new
// file is its owner's alone, a file replaced keeps its permissions. What stands at PATH.partial
// is removed whatever it is, so a command first refuses a path whose .partial is a file it was
// given (ADR 0040 §3).
function writeWhole(fs, p, data) {
  let st = null;
  try {
    st = fs.lstatSync(p);
  } catch (e) {
    if (e.code !== "ENOENT") throw e;
  }
  if (st && st.isDirectory()) throw codedError("EISDIR");
  if (st && !st.isFile() && !st.isSymbolicLink()) throw codedError("ENOTREG");
  const partial = p + PARTIAL;
  try {
    fs.unlinkSync(partial);
  } catch {
    // none there; or one that cannot be removed, which the exclusive open below refuses
  }
  const c = fs.constants;
  const fd = fs.openSync(partial, c.O_WRONLY | c.O_CREAT | c.O_EXCL | (c.O_NOFOLLOW || 0), 0o600);
  try {
    try {
      if (st && st.isFile() && process.platform !== "win32") fs.fchmodSync(fd, st.mode & 0o7777); // keeps its permissions
      let n = 0;
      while (n < data.length) n += fs.writeSync(fd, data, n, data.length - n);
    } finally {
      fs.closeSync(fd);
    }
    fs.renameSync(partial, p);
  } catch (e) {
    try {
      fs.unlinkSync(partial);
    } catch {
      // already gone
    }
    throw e;
  }
}

function codedError(code) {
  const e = new Error(code);
  e.code = code;
  return e;
}

// At most `cap + 1` bytes of a regular file, so a caller sees that it is over the cap without
// asking the size first — read_regular() in thai_docx/package.py. The file is opened without
// waiting — a FIFO would otherwise wait for a writer — and what was opened is what is judged,
// so nothing can change between the look and the read. A directory is refused as the OS
// would name it; anything else that is not a regular file is refused before a byte is read.
function readRegular(fs, p, cap) {
  const fd = fs.openSync(p, fs.constants.O_RDONLY | (fs.constants.O_NONBLOCK || 0));
  try {
    const st = fs.fstatSync(fd);
    if (st.isDirectory()) throw codedError("EISDIR");
    if (!st.isFile()) throw codedError("ENOTREG");
    // sized by what is read, not by the size the file reports: /proc reports 0, and a file still
    // being written grows past it (the review of 0.3.0, D-17)
    let buf = new Uint8Array(Math.min(Math.max(st.size, 65536), cap) + 1);
    let n = 0;
    for (;;) {
      if (n === buf.length) {
        if (n === cap + 1) break;
        const bigger = new Uint8Array(Math.min(buf.length * 2, cap + 1));
        bigger.set(buf);
        buf = bigger;
      }
      const got = fs.readSync(fd, buf, n, buf.length - n, null);
      if (got === 0) break;
      n += got;
    }
    return buf.subarray(0, n);
  } finally {
    fs.closeSync(fd);
  }
}

// Do two paths name one file — the same path, a symbolic link to it, or a hard link? A path
// that does not exist names no file yet (same_file() in thai_docx/package.py).
function sameFile(fs, a, b) {
  try {
    const one = fs.statSync(a, { bigint: true });
    const two = fs.statSync(b, { bigint: true });
    return one.dev === two.dev && one.ino === two.ino;
  } catch {
    return false;
  }
}

const MAX_MARKDOWN = 16 * 1024 * 1024;
const MAX_IMAGE = 32 * 1024 * 1024;

const MAX_PATH = 32768; // no system opens a longer one (build.py says why it is judged)
const MAX_LINKS = 40;

function splitRoot(path, p) {
  if (path.sep === "\\") {
    const m = /^(?:[A-Za-z]:|[\\/]{2}[^\\/]+[\\/][^\\/]+)?/.exec(p);
    return [m[0] + "\\", p.slice(m[0].length).split(/[\\/]/).filter((x) => x !== "" && x !== ".")];
  }
  return ["/", p.split("/").filter((x) => x !== "" && x !== ".")];
}

function parentOf(path, p, root) {
  let q = p;
  while (q.endsWith(path.sep)) q = q.slice(0, -1);
  const cut = q.lastIndexOf(path.sep);
  return cut < root.length ? root : q.slice(0, cut);
}

// The path as the file system walks it — the same walk as real_path() in
// thai_docx/build.py: each component's symbolic link followed, `..` taken from
// what is already resolved; a missing component stays as written. A walk that
// meets a link past the fortieth has no end this answers for: null (ADR 0040 §4).
const NETWORK = /^[\\/]{2}/; // a network share on Windows: looking it up reaches the host (D-12)

function realPath(fs, path, p, refuseNetwork = false) {
  if (!path.isAbsolute(p)) p = process.cwd() + path.sep + p;
  let [root, parts] = splitRoot(path, p);
  const pending = parts.reverse();
  let resolved = root;
  let links = 0;
  while (pending.length) {
    const part = pending.pop();
    if (part === "..") {
      resolved = parentOf(path, resolved, root);
      continue;
    }
    const candidate = resolved.endsWith(path.sep) ? resolved + part : resolved + path.sep + part;
    let isLink;
    try {
      isLink = fs.lstatSync(candidate).isSymbolicLink();
    } catch {
      isLink = false;
    }
    if (!isLink) {
      resolved = candidate;
      continue;
    }
    if (links >= MAX_LINKS) return null;
    links++;
    let target;
    try {
      target = fs.readlinkSync(candidate);
    } catch {
      resolved = candidate;
      continue;
    }
    if (refuseNetwork && NETWORK.test(target)) throw codedError("ENETWORK");
    if (path.isAbsolute(target)) {
      [root, parts] = splitRoot(path, target);
      resolved = root;
    } else {
      parts = splitRoot(path, path.sep + target)[1];
    }
    for (let i = parts.length - 1; i >= 0; i--) pending.push(parts[i]);
  }
  return resolved;
}

function inside(path, p, dir) {
  return p === dir || p.startsWith(dir.endsWith(path.sep) ? dir : dir + path.sep);
}

// The refusal of an output that would be the end of `given`, a file this build reads, or null —
// over_input() in thai_docx/build.py: the output is that file, or the file stands at OUT.partial,
// which the writer clears before it writes.
function overInput(fs, what, given, outPath) {
  let said;
  if (sameFile(fs, given, outPath)) said = "the output is ";
  else if (sameFile(fs, given, outPath + PARTIAL)) said = "the output is first written as " + outPath + PARTIAL + ", which is ";
  else return null;
  return said + what + " itself; the build writes a new file, never over its input; give the output another name";
}

// `profile` is the path of the profile file the settings came from, or null.
function nodeBuild(mdPath, outPath, opts, allowDirs, profile) {
  const fs = require("fs");
  const path = require("path");
  const result = { ok: false, file: outPath, settings: settingsJson(opts) };
  if (sameFile(fs, mdPath, outPath)) {
    result.error = "the output is the Markdown file itself; the build writes a new file, never over its input";
    return result;
  }
  let refused = overInput(fs, "the Markdown file", mdPath, outPath);
  if (refused === null && profile !== null) refused = overInput(fs, "the profile file", profile, outPath);
  if (refused !== null) {
    result.error = refused;
    return result;
  }
  let raw;
  try {
    raw = readRegular(fs, mdPath, MAX_MARKDOWN);
  } catch (e) {
    result.error = "cannot read " + mdPath + ": " + osError(e);
    return result;
  }
  if (raw.length > MAX_MARKDOWN) {
    result.error = "cannot read " + mdPath + ": larger than 16 MiB";
    return result;
  }
  const text = fromUtf8(raw);
  if (text === null) {
    result.error = "cannot read " + mdPath + ": not UTF-8 text";
    return result;
  }
  const resolved = realPath(fs, path, mdPath);
  if (resolved === null) {
    result.error = "cannot read " + mdPath + ": more than " + MAX_LINKS + " symbolic links";
    return result;
  }
  const mdDir = parentOf(path, resolved, splitRoot(path, resolved)[0]);
  // a directory past the fortieth link is no directory this answers for, so it allows nothing
  const allowed = allowDirs.map((d) => realPath(fs, path, d)).filter((d) => d !== null);
  if (allowed.some((d) => d === splitRoot(path, d)[0])) {
    result.error = "--allow-dir names the filesystem's root, which would allow every picture on the machine";
    return result;
  }
  // image_reader() in thai_docx/build.py says why: a Markdown file at the root allows no picture
  // by where it stands (D-17), the pictures stop at a package's size (D-15), and an output that
  // would be the end of a picture is refused here, where the build learns of it
  const atRoot = mdDir === splitRoot(path, mdDir)[0];
  const roots = atRoot ? allowed : [mdDir, ...allowed];
  const seen = new Set();
  let total = 0;
  const readImage = (given) => {
    const src = quotedPath(given); // as every message here shows it
    const network = "image '" + src + "': a network path is never read";
    if (NETWORK.test(given)) throw new BuildError(network);
    if (enc.encode(given).length > MAX_PATH) throw new BuildError("image '" + src + "': cannot be read");
    let p;
    try {
      p = realPath(fs, path, path.isAbsolute(given) ? given : mdDir + path.sep + given, true);
    } catch (e) {
      if (e.code === "ENETWORK") throw new BuildError(network);
      throw e;
    }
    if (p === null) throw new BuildError("image '" + src + "': more than " + MAX_LINKS + " symbolic links");
    if (!roots.some((root) => inside(path, p, root))) {
      if (atRoot) {
        throw new BuildError("image '" + src + "' lies outside the folders a build may read: the Markdown file is at the" +
          " filesystem's root, which allows no picture by itself; pass --allow-dir for its directory");
      }
      throw new BuildError("image '" + src + "' lies outside the Markdown file's directory; pass --allow-dir for its directory");
    }
    const over = overInput(fs, "the picture", p, outPath);
    if (over !== null) throw new BuildError("image '" + src + "': " + over);
    let b;
    try {
      b = readRegular(fs, p, MAX_IMAGE);
    } catch (e) {
      throw new BuildError("image '" + src + "': " + osError(e));
    }
    if (b.length > MAX_IMAGE) throw new BuildError("image '" + src + "': larger than 32 MiB");
    if (!seen.has(p)) {
      seen.add(p);
      total += b.length;
      if (total > MAX_FILE) throw new BuildError("image '" + src + "': the pictures add up to more than 64 MiB, more than a .docx holds");
    }
    return [p, b];
  };
  const [outcome, data] = buildText(text, opts, readImage);
  Object.assign(result, outcome);
  if (data === null) return result;
  try {
    writeWhole(fs, outPath, data);
  } catch (e) {
    result.error = "cannot write " + outPath + ": " + osError(e, "cannot be written");
    delete result.sha256; // bytes that were never written
    delete result.bytes;
    return result;
  }
  result.ok = true;
  return result;
}

function nodeCheck(argv) {
  if (argv.length !== 1 || argv[0] === "--help") {
    process.stdout.write(pyDumps({ ok: false, error: "usage: thai_docx check FILE.docx" }) + "\n");
    return 2;
  }
  const fs = require("fs");
  // at most one byte past the cap is read, as the Python checker reads it
  let bytes;
  try {
    bytes = readRegular(fs, argv[0], MAX_FILE);
  } catch (e) {
    // a name typed wrong is not a damaged document: `error`, as `build` answers it
    const report = new Report(argv[0]);
    report.error = "cannot read " + argv[0] + ": " + osError(e);
    process.stdout.write(pyDumps(report.asDict()) + "\n");
    return 2;
  }
  const report = checkBytes(bytes, argv[0]);
  process.stdout.write(pyDumps(report.asDict()) + "\n");
  if (report.findings.some((f) => f.code === "package" || f.code === "doctype" || f.code === "size")) return 2;
  return report.ok ? 0 : 1;
}

const MADE_WORSE = "the repair made a file its own checker faults";
const TOO_LARGE = "once repaired, the file would be larger than this version reads: 32 MiB of XML in one part, 64 MiB in all, 3,000,000" +
  " elements; nothing was written. Divide it into smaller documents";

function nodeRepair(argv) {
  let font = null;
  let thaiLanguage = false;
  let csAll = false;
  if (argv.indexOf("--thai-language") !== -1) {
    argv = argv.filter((a) => a !== "--thai-language");
    thaiLanguage = true;
  }
  if (argv.indexOf("--force-cs-whole-doc") !== -1) {
    argv = argv.filter((a) => a !== "--force-cs-whole-doc");
    csAll = true;
  }
  if (argv.length === 4 && argv[2] === "--font") {
    try {
      font = readValue("--font", argv[3]); // read as the build reads it
    } catch (e) {
      if (!(e instanceof BuildError)) throw e;
      process.stdout.write(pyDumps({ ok: false, error: e.what }) + "\n");
      return 2;
    }
    argv = argv.slice(0, 2);
  }
  if (argv.length !== 2 || argv.includes("--help")) {
    process.stdout.write(pyDumps({ ok: false, error: REPAIR_USAGE }) + "\n");
    return 2;
  }
  const fs = require("fs");
  const [inPath, outPath] = argv;
  const result = { ok: false, file: outPath };
  if (sameFile(fs, inPath, outPath)) {
    result.error = "the output is the file to repair; repair writes a new file, never over the one given";
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  if (sameFile(fs, inPath, outPath + PARTIAL)) {
    result.error = "the output is first written as " + outPath + PARTIAL + ", which is the file to repair;" +
      " repair writes a new file, never over the one given; give the output another name";
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  let data;
  try {
    data = readRegular(fs, inPath, MAX_FILE);
  } catch (e) {
    result.error = "cannot read " + inPath + ": " + osError(e);
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  const before = checkBytes(data, inPath);
  const refused = before.findings.filter((f) => f.code === "package" || f.code === "doctype" || f.code === "size");
  if (refused.length) {
    // the same answer `check` gives: a file it cannot read is refused, not repaired
    result.error = inPath + ": " + refused[0].message;
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  const ents = readZipDirectory(data);
  // the parts the checker read, and no other (repair.py says why: D-01)
  const parts = new Map(ents.filter((e) => isMarkup(e.name)).map((e) => [e.name, readZipEntry(data, e)]));
  const foreign = foreignPrefix(parts);
  if (foreign !== null) {
    result.error = quoted(foreign) + " writes WordprocessingML under a prefix other than w:; this version repairs" +
      " only the prefix Word writes, so nothing was written";
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  for (const name of [...parts.keys()].sort(byCodePoints)) {
    const xml = fromUtf8(parts.get(name));
    if (holdsWhatIsNotMarkup(xml)) continue; // left as it came, never edited
    const [tag, depth] = deepestNesting(xml);
    if (depth > MAX_NESTING) {
      result.error = quoted(name) + " nests <" + quoted(tag) + "> " + depth + " deep in itself; this version repairs to a depth of " +
        MAX_NESTING + ", so nothing was written";
      process.stdout.write(pyDumps(result) + "\n");
      return 2;
    }
  }
  const [replace, repaired, chosen, leftNames] = repairParts(parts, before.findings, font, thaiLanguage, csAll);
  const named = new Set(before.findings.map((f) => f.part));
  const left = leftNames.filter((name) => named.has(quoted(name))).map((name) => ({ code: "left",
    message: quoted(name) + " holds a comment, a CDATA section or a processing instruction; it is left as it came, and its findings with it" }));
  if (!replace.size && !before.findings.length) {
    // a clean file is an answer, not a fault: nothing to repair, so nothing is written
    delete result.file;
    const [warnings, omitted] = listed([{ code: "clean", message:
      "nothing here needs a repair; no file was written, and " + inPath + " can be used as it is" }].concat(before.warnings));
    Object.assign(result, { ok: true, repaired: {}, remaining: [], warnings });
    if (omitted.length) result.warnings_omitted = omitted;
    process.stdout.write(pyDumps(result) + "\n");
    return 0;
  }
  if (!replace.size) {
    result.repaired = {};
    const [remaining, omitted] = listed(before.findings);
    result.remaining = remaining;
    if (omitted.length) result.remaining_omitted = omitted;
    if (left.length) {
      const [warnings, warningsOmitted] = listed(left);
      result.warnings = warnings;
      if (warningsOmitted.length) result.warnings_omitted = warningsOmitted;
    }
    // what is wrong in a part left as it came may well be what this version repairs elsewhere
    result.error = (left.length ? "nothing was repaired: each part the warnings name is left as it came"
      : "nothing here is a repair this version makes") + "; the findings say what is wrong";
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  if (ents.length > MAX_ENTRIES) {
    result.error = "the package holds " + ents.length + " entries; this version writes " + MAX_ENTRIES + " at most, so nothing was written";
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  const out = repackZip(data, ents, Object.fromEntries(replace));
  // a repair answers for the file it writes: a fault its own checker finds there that the input
  // did not have is this version's, and nothing is written (exit 1) — counted (repair.py says why)
  const after = checkBytes(out, outPath);
  // a cut run is two: a limit the repair itself passes is a limit met, not a fault (repair.py says why)
  if (after.findings.some((f) => f.code === "size")) {
    result.error = TOO_LARGE;
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  const had = new Map();
  for (const f of before.findings) had.set(f.code + "\u0000" + f.part, (had.get(f.code + "\u0000" + f.part) || 0) + 1);
  let made = [];
  for (const f of after.findings) {
    const key = f.code + "\u0000" + f.part;
    had.set(key, (had.get(key) || 0) - 1);
    if (had.get(key) < 0) made.push(f);
  }
  // two runs side by side that it left the same are a split word the file came with (repair.py says why)
  const alikeNow = made.filter((f) => f.code === "4").length;
  made = made.filter((f) => f.code !== "4");
  // a run cut between two characters nobody sees is two runs that each hold one
  const unseen = new Set(before.findings.filter((f) => f.code === "invisible").map((f) => f.part));
  made = made.filter((f) => f.code !== "invisible" || !unseen.has(f.part));
  if (made.length) {
    result.error = MADE_WORSE + " (" + made[0].code + " in " + made[0].part + "); nothing was written";
    process.stdout.write(pyDumps(result) + "\n");
    return 1;
  }
  const now = new Map(parts);
  for (const [k, v] of replace) now.set(k, v);
  // the text is the user's (ADR 0023, 0037): every part a reader sees, not only the body — a
  // difference of one character writes nothing
  const was = packageText(parts), is = packageText(now);
  if (was.length !== is.length || was.some((t, i) => t !== is[i])) {
    result.error = "the repair would have changed the document's text; nothing was written";
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  const marked = repaired["thai-language"] || 0;
  delete repaired["thai-language"];
  // a finding in a part left as it came is still there by design, not a repair that failed
  const leftQuoted = new Set(leftNames.map(quoted));
  const still = new Set(after.findings.filter((f) => !leftQuoted.has(f.part)).map((f) => f.code));
  for (const code of Object.keys(repaired)) {
    if (still.has(code)) {
      result.error = "finding " + code + " is still there after the repair; nothing was written";
      process.stdout.write(pyDumps(result) + "\n");
      return 2;
    }
  }
  try {
    writeWhole(fs, outPath, out);
  } catch (e) {
    result.error = "cannot write " + outPath + ": " + osError(e, "cannot be written");
    process.stdout.write(pyDumps(result) + "\n");
    return 2;
  }
  result.ok = true;
  result.repaired = repaired;
  const [remaining, remainingOmitted] = listed(after.findings);
  result.remaining = remaining;
  if (remainingOmitted.length) result.remaining_omitted = remainingOmitted;
  // what the user must hear before sending the file on (repair.py says why: E-03)
  const reflow = repaired["1"] ? [{ code: "layout", message: "compatibility mode 15 reflows the document: page breaks can move" +
    " — say so before the file is sent to anyone" }] : [];
  const split = alikeNow ? [{ code: "split-word", message: "runs side by side that the repair left the same, " + alikeNow + " in all: a word" +
    " split across them was split in the file as it came, and repair joins no runs (finding 4)" }] : [];
  let warnings = reflow.concat(chosen ? [chosen] : [], left, split, after.warnings);
  if (marked) {
    warnings = warnings.concat([{ code: "thai-language", message:
      'the Thai complex-script language w:bidi="th-TH" was written into ' + marked +
      " run properties, as --thai-language asked" }]);
  }
  const [shown, warningsOmitted] = listed(warnings);
  result.warnings = shown;
  if (warningsOmitted.length) result.warnings_omitted = warningsOmitted;
  result.sha256 = sha256Hex(out);
  result.bytes = out.length;
  process.stdout.write(pyDumps(result) + "\n");
  return after.findings.length ? 1 : 0;
}

function refuseLine(message, code) {
  process.stdout.write(pyDumps({ ok: false, error: message }) + "\n");
  return code;
}

// An argument that held bytes of another encoding: Node puts U+FFFD in each one's place and
// cannot tell it from one typed, Python keeps a lone surrogate — so both refuse either, and give
// the same answer for the same argument.
function notText(arg) {
  return arg.includes("\ufffd") || /[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/.test(arg);
}

function cliMain(argv) {
  const bad = argv.findIndex(notText);
  if (bad >= 0) return refuseLine("argument " + (bad + 1) + " is not UTF-8 text; a name or value in another encoding cannot be read", 2);
  try {
    process.cwd();
  } catch {
    return refuseLine("the working directory no longer exists; run the command from one that does", 2);
  }
  try {
    return cliCommand(argv);
  } catch {
    // SKILL.md reads exit 1 as a defect in this skill: that is what this is
    return refuseLine("a defect in thai-docx stopped this command; do not retry — report it with the input that caused it", 1);
  }
}

function cliCommand(argv) {
  if (argv.length && argv[0] === "check") return nodeCheck(argv.slice(1));
  if (argv.length && argv[0] === "repair") return nodeRepair(argv.slice(1));
  if (argv.length && argv[0] === "grill") {
    const result = grillRun(argv.slice(1));
    process.stdout.write(pyDumps(result) + "\n");
    return result.ok ? 0 : 2;
  }
  if (argv.length && argv[0] === "profile") {
    let result;
    try {
      result = profileRun(argv.slice(1));
    } catch (e) {
      if (!(e instanceof ProfileError)) throw e;
      process.stdout.write(pyDumps({ ok: false, error: e.what }) + "\n");
      return 2;
    }
    process.stdout.write(pyDumps(result) + "\n");
    return 0;
  }
  if (argv.length && argv[0] === "build") {
    let opts, positional, allow, used;
    try {
      let rest, quiet;
      [rest, used, quiet] = profileExpand(argv.slice(1));
      [opts, positional, allow] = parseArgs(rest);
      opts._quiet = quiet; // the profile's settings no flag named: no "changed nothing" (B-15)
    } catch (e) {
      if (!(e instanceof BuildError) && !(e instanceof ProfileError)) throw e;
      process.stdout.write(pyDumps({ ok: false, error: e.what }) + "\n");
      return 2;
    }
    const result = nodeBuild(positional[0], positional[1], opts, allow, used === null ? null : used.path);
    if (used !== null) result.profile = used;
    process.stdout.write(pyDumps(result) + "\n");
    if (result.ok) return 0;
    return "error" in result ? 2 : 1;
  }
  process.stdout.write(pyDumps({ ok: false, error: "usage: thai_docx check FILE.docx | build IN.md OUT.docx | repair IN.docx OUT.docx | profile ... | grill --said ..." }) + "\n");
  return 2;
}

// For a JavaScript sandbox (no files): build from Markdown text. `args` are the
// command's flags, e.g. ["--toc"]; `images` maps a Markdown image path to its bytes.
// Returns { result, bytes } — result is the JSON line the command would print
// (without "file"), bytes the .docx, or null when the build refused.
function buildDocument(markdown, args, images) {
  let opts;
  try {
    [opts] = parseArgs([...(args || []), "in.md", "out.docx"]);
  } catch (e) {
    if (!(e instanceof BuildError)) throw e;
    return { result: { ok: false, error: e.what }, bytes: null };
  }
  const table = images || {};
  const readImage = (given) => {
    const src = quotedPath(given); // as both messages here show it
    if (given.split(/[\\/]/).includes("..") || given.startsWith("/") || given.startsWith("\\")) {
      throw new BuildError("image '" + src + "' lies outside the Markdown file's directory; pass --allow-dir for its directory");
    }
    if (!Object.prototype.hasOwnProperty.call(table, given)) throw new BuildError("image '" + src + "': No such file or directory");
    return [given, table[given]];
  };
  const result = { ok: false, settings: settingsJson(opts) };
  const [outcome, data] = buildText(markdown, opts, readImage);
  Object.assign(result, outcome);
  result.ok = data !== null;
  return { result: JSON.parse(pyDumps(result)), bytes: data };
}

function checkDocument(bytes) {
  return JSON.parse(pyDumps(checkBytes(bytes, "<bytes>").asDict()));
}
