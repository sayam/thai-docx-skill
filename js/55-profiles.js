// SPDX-FileCopyrightText: 2026 Sayam Sriphua
// SPDX-License-Identifier: MIT
// thai-docx — profiles: the JavaScript port of scripts/thai_docx/profiles.py. A profile
// holds settings and nothing else; its values are checked by turning them into the
// build's own flags, each alone first (ADR 0024), and reads and writes stay inside the
// profile directories (ADR 0040).

const PROFILE_SCHEMA = 1;
const PROFILE_DIR = ".thai-docx";
const PROFILE_KEYS = ["schema", "id", "title", "description", "version", "source", "maintainer", "settings"];
const PROFILE_TEXT_KEYS = ["id", "version", "source", "maintainer"];
const PROFILE_MAX_TEXT = 200;
const PROFILE_MAX_BYTES = 64 * 1024; // a profile is settings; anything larger is not one (ADR 0040)
const PROFILE_LISTED = 100; // rows of `profile list` in each place (profiles.py says why)
// setting → how it is written as a flag, from the registry (ADR 0028); "switch" flags say the value that turns them on
const PROFILE_FLAGS = Object.fromEntries(SETTINGS.map((s) => [s.key, [s.kind, s.flag]]));
const FLOAT_SETTINGS = SETTINGS.filter((s) => s.read && (s.read[0] === "number" || s.read[0] === "numbers")).map((s) => s.key); // Python writes these as floats

class ProfileError extends Error {
  constructor(what) {
    super(what);
    this.what = what;
  }
}

// A number as a flag takes it, the same text from both implementations: written out in full, where
// String() writes an exponent below 0.000001 and from 1e21 (profiles.py's number says why).
function profileNumber(x) {
  const v = x instanceof PyFloat ? x.value : x;
  if (Number.isInteger(v)) return String(BigInt(v));
  const [digits, exponent] = String(Math.abs(v)).split("e");
  const full = exponent === undefined ? digits : "0." + "0".repeat(-Number(exponent) - 1) + digits.replace(".", "");
  return v < 0 ? "-" + full : full;
}

// The settings as the flags that set them, in one fixed order.
function profileAsFlags(settings) {
  const out = [];
  for (const key of Object.keys(PROFILE_FLAGS)) {
    if (!Object.prototype.hasOwnProperty.call(settings, key)) continue;
    const [kind, flag] = PROFILE_FLAGS[key];
    const raw = settings[key];
    const value = raw instanceof PyFloat ? raw.value : raw;
    if (kind === "switch") {
      if (value === true) out.push(flag);
    } else if (kind === "off") {
      if (value === false) out.push(flag);
    } else if (kind === "list") {
      out.push(flag, value.map(profileNumber).join(","));

    } else if (value !== null && value !== false && value !== undefined) {
      out.push(flag, typeof value === "string" ? value : profileNumber(value));
    }
  }
  return out;
}

// What a profile would hold for these options: every setting that is not the default.
function profileSettingsOf(opts) {
  const out = {};
  for (const key of Object.keys(PROFILE_FLAGS)) {
    const value = opts[key];
    const fallback = DEFAULTS[key];
    const same = Array.isArray(value) ? value.length === fallback.length && value.every((v, i) => v === fallback[i]) : value === fallback;
    if (same) continue;
    if (key === "margins") out[key] = value.map((v) => new PyFloat(v));
    else if (FLOAT_SETTINGS.includes(key)) out[key] = new PyFloat(value);
    else out[key] = value;
  }
  return out;
}

// One written form: sorted keys, two spaces, UTF-8 as itself, one final newline —
// json.dumps(ensure_ascii=False, indent=2, sort_keys=True) in Python.
function canonicalJson(value, indent) {
  const pad = indent === undefined ? "" : indent;
  if (value === null || value === undefined) return "null";
  if (value === true) return "true";
  if (value === false) return "false";
  if (value instanceof PyFloat) return pyFloatRepr(value.value);
  if (typeof value === "number") return String(value);
  if (typeof value === "string") return pyString(value);
  const inner = pad + "  ";
  if (Array.isArray(value)) {
    if (!value.length) return "[]";
    return "[\n" + value.map((v) => inner + canonicalJson(v, inner)).join(",\n") + "\n" + pad + "]";
  }
  const keys = Object.keys(value).sort();
  if (!keys.length) return "{}";
  return "{\n" + keys.map((k) => inner + pyString(k) + ": " + canonicalJson(value[k], inner)).join(",\n") + "\n" + pad + "}";
}

function profileCanonical(profile) {
  return canonicalJson(profile, "") + "\n";
}

function profileDigest(settings) {
  return sha256Hex(new TextEncoder().encode(profileCanonical(settings)));
}

// Where an object of the file keeps its keys in the order the file gives them, as a Python dict does:
// JavaScript's own order puts whole numbers first, and a message names the first key at fault.
const WRITTEN_KEYS = Symbol("the keys, as the file gives them");

// JSON as Python's json.loads reads it: a number written with a fraction or an exponent
// is a float (kept as PyFloat, so it is written back as one), any other is an integer.
// Nothing else is accepted — no NaN, no Infinity, no trailing text.
function jsonParsePy(text, where) {
  let i = 0;
  const fail = () => {
    // the two implementations read JSON with their own parsers; the fault is the file
    throw new ProfileError(where + ": not JSON");
  };
  const ws = () => {
    while (i < text.length && (text[i] === " " || text[i] === "\t" || text[i] === "\n" || text[i] === "\r")) i += 1;
  };
  const literal = (word, value) => {
    if (text.startsWith(word, i)) {
      i += word.length;
      return value;
    }
    return fail();
  };
  const string = () => {
    if (text[i] !== '"') return fail();
    i += 1;
    let out = "";
    while (true) {
      if (i >= text.length) return fail();
      const c = text[i];
      if (c === '"') {
        i += 1;
        return out;
      }
      if (c === "\\") {
        const e = text[i + 1];
        i += 2;
        if (e === "u") {
          const hex = text.slice(i, i + 4);
          if (!/^[0-9A-Fa-f]{4}$/.test(hex)) return fail();
          out += String.fromCharCode(parseInt(hex, 16));
          i += 4;
        } else if ('"\\/'.includes(e)) out += e;
        else if (e === "b") out += "\b";
        else if (e === "f") out += "\f";
        else if (e === "n") out += "\n";
        else if (e === "r") out += "\r";
        else if (e === "t") out += "\t";
        else return fail();
        continue;
      }
      if (c < " ") return fail();
      out += c;
      i += 1;
    }
  };
  const value = () => {
    ws();
    if (i >= text.length) return fail();
    const c = text[i];
    if (c === "{") {
      i += 1;
      // no prototype: "__proto__" is then a key like any other, refused as Python refuses it
      const out = Object.create(null);
      out[WRITTEN_KEYS] = [];
      ws();
      if (text[i] === "}") {
        i += 1;
        return out;
      }
      while (true) {
        ws();
        const key = string();
        ws();
        if (text[i] !== ":") return fail();
        i += 1;
        if (!(key in out)) out[WRITTEN_KEYS].push(key);
        out[key] = value();
        ws();
        if (text[i] === ",") {
          i += 1;
          continue;
        }
        if (text[i] === "}") {
          i += 1;
          return out;
        }
        return fail();
      }
    }
    if (c === "[") {
      i += 1;
      const out = [];
      ws();
      if (text[i] === "]") {
        i += 1;
        return out;
      }
      while (true) {
        out.push(value());
        ws();
        if (text[i] === ",") {
          i += 1;
          continue;
        }
        if (text[i] === "]") {
          i += 1;
          return out;
        }
        return fail();
      }
    }
    if (c === '"') return string();
    if (c === "t") return literal("true", true);
    if (c === "f") return literal("false", false);
    if (c === "n") return literal("null", null);
    const m = /^-?(?:0|[1-9][0-9]*)(\.[0-9]+)?([eE][-+]?[0-9]+)?/.exec(text.slice(i));
    if (!m) return fail();
    i += m[0].length;
    const n = Number(m[0]);
    return m[1] || m[2] ? new PyFloat(n) : n;
  };
  const out = value();
  ws();
  if (i !== text.length) fail();
  return out;
}

function profileIsNumber(v) {
  return typeof v === "number" ? Number.isFinite(v) : v instanceof PyFloat && Number.isFinite(v.value);
}

// What is wrong with a setting's value before it becomes a flag, or null: a value of the
// wrong type would otherwise reach the flag writer and stop it.
function profileValueFault(key, value) {
  const [kind] = PROFILE_FLAGS[key];
  const s = SETTINGS.find((x) => x.key === key);
  const read = s.read ? s.read[0] : "switch";
  if (kind === "switch" || kind === "off") return typeof value === "boolean" ? null : "true or false";
  if (kind === "list") return Array.isArray(value) && value.every(profileIsNumber) ? null : "a list of numbers";
  if (kind === "option" && (value === null || value === false)) return null;
  if (read === "text" || read === "choice" || read === "position") return typeof value === "string" ? null : "text";
  return profileIsNumber(value) ? null : "a number";
}

// Does any key or string in the JSON hold a lone surrogate — which \ud800 spells, and which
// no file can hold as text?
function profileSurrogateIn(data) {
  const pending = [data];
  while (pending.length) {
    const value = pending.pop();
    if (typeof value === "string") {
      if (/[\ud800-\udbff](?![\udc00-\udfff])|(?<![\ud800-\udbff])[\udc00-\udfff]/.test(value)) return true;
    } else if (Array.isArray(value)) {
      extend(pending, value);
    } else if (value !== null && typeof value === "object" && !(value instanceof PyFloat)) {
      for (const k of Object.keys(value)) pending.push(k, value[k]);
    }
  }
  return false;
}

// A profile as ADR 0024 allows it, or ProfileError naming the file and the key.
function profileValidate(data, where) {
  if (data === null || typeof data !== "object" || Array.isArray(data) || data instanceof PyFloat) {
    throw new ProfileError(where + ": a profile is a JSON object");
  }
  if (profileSurrogateIn(data)) throw new ProfileError(where + ": holds a lone surrogate (\\ud800 to \\udfff), which is not text");
  if (data.schema !== PROFILE_SCHEMA) throw new ProfileError(where + ': "schema" must be ' + PROFILE_SCHEMA);
  for (const key of data[WRITTEN_KEYS]) {
    if (!PROFILE_KEYS.includes(key)) throw new ProfileError(where + ': unknown key "' + quoted(key) + '"; a profile holds ' + PROFILE_KEYS.join(", ")); // D-10
  }
  for (const key of PROFILE_TEXT_KEYS) {
    if (Object.prototype.hasOwnProperty.call(data, key) &&
        (typeof data[key] !== "string" || !data[key] || codePointLength(data[key]) > PROFILE_MAX_TEXT)) {
      throw new ProfileError(where + ': "' + key + '" takes text of 1 to ' + PROFILE_MAX_TEXT + " characters");
    }
  }
  for (const key of ["title", "description"]) {
    const value = Object.prototype.hasOwnProperty.call(data, key) ? data[key] : {};
    const bad = value === null || typeof value !== "object" || Array.isArray(value) ||
      Object.keys(value).some((k) => k !== "th" && k !== "en") ||
      Object.values(value).some((v) => typeof v !== "string" || codePointLength(v) > PROFILE_MAX_TEXT);
    if (bad) throw new ProfileError(where + ': "' + key + '" takes th and/or en text of at most ' + PROFILE_MAX_TEXT + " characters");
  }
  const settings = data.settings;
  if (settings === null || typeof settings !== "object" || Array.isArray(settings) || settings instanceof PyFloat) {
    throw new ProfileError(where + ': "settings" must be an object');
  }
  for (const key of settings[WRITTEN_KEYS]) {
    if (!Object.prototype.hasOwnProperty.call(PROFILE_FLAGS, key)) {
      throw new ProfileError(where + ': unknown setting "' + quoted(key) + '"; the settings are ' + Object.keys(PROFILE_FLAGS).join(", "));
    }
    const fault = profileValueFault(key, settings[key]);
    if (fault !== null) throw new ProfileError(where + ': "' + key + '" takes ' + fault);
  }
  try {
    for (const key of Object.keys(PROFILE_FLAGS)) {
      // each value alone, as the value of its own flag, before the flags stand in one line: in it
      // text that is no position would be read as an argument of its own (profiles.py says why)
      const words = Object.prototype.hasOwnProperty.call(settings, key) ? profileAsFlags({ [key]: settings[key] }) : [];
      if (words.length === 2) readValue(...words); // a switch is one word, and a value left out is none
    }
    parseArgs(profileAsFlags(settings).concat(["in.md", "out.docx"]));
  } catch (e) {
    if (!(e instanceof BuildError)) throw e;
    throw new ProfileError(where + ": " + e.what);
  }
  return data;
}

// The user's home as Python's expanduser("~") gives it, or null where the system gives none: Node
// throws there, and Python hands back the `~` it was given, as it does where HOME is `~` itself. An
// empty HOME is the root in Python.
function profileHome() {
  let home;
  try {
    home = require("os").homedir();
  } catch {
    return null;
  }
  return /^~\/*$/.test(home) ? null : home || "/";
}

// Where a name is looked for, first match winning (ADR 0024, 0040); no home, no such place.
function profileDirectories() {
  const path = require("path");
  const skill = path.resolve(__dirname, "..");
  const home = profileHome();
  return [
    ["project", path.join(path.resolve("."), PROFILE_DIR, "profiles")],
    ...(home === null ? [] : [["home", path.join(home, PROFILE_DIR, "profiles")]]),
    ["skill", path.join(skill, "profiles")],
  ];
}

function profileIsPath(name) {
  return name.includes("/") || name.includes("\\") || name.endsWith(".json");
}

// A name, never a path: what a profile is saved, imported or looked for under. Letters — Thai
// among them, with their marks — digits, - and _, and nothing a shell reads, since grill hands
// the name back inside a command; never a leading -, which is a flag.
function profileCheckName(name) {
  if (!name || codePointLength(name) > 64 || name.startsWith("-") || !/^[\p{L}\p{M}\p{N}_-]+$/u.test(name)) {
    // the name can come from a file (an import's id, a folder's file name): shown as check
    // shows a name from a file (ADR 0040 §8)
    throw new ProfileError("profile name '" + quoted(name) + "' is not a name; use letters, digits, - or _");
  }
  return name;
}

// A path as Python's pathlib writes it: "." and empty components dropped, a leading "//"
// kept, "." for nothing. POSIX only; on Windows the path stays as given.
function profilePathString(p) {
  const path = require("path");
  if (path.sep !== "/") return p;
  const root = p.startsWith("//") && !p.startsWith("///") ? "//" : p.startsWith("/") ? "/" : "";
  return root + p.split("/").filter((x) => x !== "" && x !== ".").join("/") || ".";
}

// The name of a profile's file without its last extension, whatever that is, as pathlib's stem
// gives it in Python: a file with no id is named by it, and so is what `export` writes. A dot that
// begins the name or ends it begins no extension.
function profileStem(p) {
  const name = require("path").basename(p);
  const dot = name.lastIndexOf(".");
  return dot > 0 && dot < name.length - 1 ? name.slice(0, dot) : name;
}

function profileFind(name) {
  const fs = require("fs");
  const path = require("path");
  if (profileIsPath(name)) return ["path", profilePathString(name)];
  profileCheckName(name);
  for (const [where, directory] of profileDirectories()) {
    const p = path.join(directory, name + ".json");
    try {
      if (fs.statSync(p).isFile()) return [where, p];
    } catch {
      // not there
    }
  }
  throw new ProfileError("no profile named '" + name + "'; `thai_docx profile list` shows the ones there are");
}

function profileRead(p) {
  const fs = require("fs");
  // read at most one byte past the limit, rather than ask the size first: a file that
  // changes between the two, or has no size (/dev/zero), cannot get past it
  let raw;
  try {
    raw = readRegular(fs, p, PROFILE_MAX_BYTES);
  } catch (e) {
    throw new ProfileError("cannot read " + p + ": " + osError(e));
  }
  if (raw.length > PROFILE_MAX_BYTES) throw new ProfileError(p + ": larger than 64 KiB; a profile is settings");
  const text = fromUtf8(raw); // strictly, as Python decodes it
  if (text === null) throw new ProfileError(p + ": not UTF-8 text");
  let data;
  try {
    data = jsonParsePy(text, p);
  } catch (e) {
    // nested past the stack's depth is not a profile either
    if (e instanceof RangeError) throw new ProfileError(p + ": not JSON");
    throw e;
  }
  return profileValidate(data, p);
}

function profileIsFile(p) {
  const fs = require("fs");
  try {
    return fs.statSync(p).isFile();
  } catch {
    return false;
  }
}

// The whole file or none of it: written beside the target, then put in its place, so a
// write that fails leaves the profile that was there as it was. `given` is the file the profile
// was read from, or null: one that stands where the writer first writes, which it clears, is
// refused. The folders a profile is kept in are made when missing, and so is a home that is not
// there yet, with the folders above it (ADR 0040); `export` makes none: it writes where it is told
// (`./NAME.json` when told nothing), or nowhere.
function profileWrite(profile, p, given, makeFolder = true) {
  const fs = require("fs");
  const path = require("path");
  const data = utf8(profileCanonical(profile));
  const partial = p + PARTIAL;
  if (given !== null && sameFile(fs, given, partial)) {
    throw new ProfileError("cannot write " + p + ": it is first written as " + partial +
      ", which is the profile file given; give the new one another name");
  }
  try {
    if (makeFolder) {
      // the folder itself, never one a link points to, nor one that may not be looked at (profiles.py says why)
      for (const folder of [path.dirname(path.dirname(p)), path.dirname(p)]) {
        const link = fs.lstatSync(folder, { throwIfNoEntry: false }); // not there yet: made below
        if (link !== undefined && link.isSymbolicLink()) throw new ProfileError("cannot write " + p + ": " + folder + " is a link; a profile is written into the folder itself, never through a link");
      }
      fs.mkdirSync(path.dirname(p), { recursive: true });
    }
    writeWhole(fs, p, data); // never through a link planted as NAME.json.partial
  } catch (e) {
    if (e instanceof ProfileError) throw e;
    throw new ProfileError("cannot write " + p + ": " + osError(e, "cannot be written"));
  }
}

// A file name to put in a command the other person runs — _plain() in thai_docx/profiles.py:
// as it is when it holds letters, marks, digits and `-_.` only, else FILE.json (D-16).
function plainFileName(fileName) {
  const plain = fileName !== "" && [...fileName].every((c) => "-_.".includes(c) || /^[\p{L}\p{M}\p{N}]$/u.test(c));
  return plain ? fileName : "FILE.json";
}

// The place a profile of this name is written to, and its file there: the user's home, or the
// project where that is asked for or there is no home.
function profileTarget(name, project) {
  const path = require("path");
  profileCheckName(name);
  const places = new Map(profileDirectories());
  const where = project || !places.has("home") ? "project" : "home";
  return [where, path.join(places.get(where), name + ".json")];
}

// Every profile found, in search order; a name found twice says which one a build uses: the one
// profileFind finds. What a row shows, an agent reads — listing() in thai_docx/profiles.py says
// what: a stem that is not a name is not read and is shown through quoted() with an error; a title
// through quoted(); at most PROFILE_LISTED rows of each place, in the order of the names' code
// points, the rest counted.
function profileListing() {
  const fs = require("fs");
  const path = require("path");
  const out = [];
  const omitted = [];
  for (const [where, directory] of profileDirectories()) {
    let names;
    try {
      names = fs.readdirSync(directory).filter((n) => n.endsWith(".json")).sort(byCodePoints);
    } catch {
      names = [];
    }
    if (names.length > PROFILE_LISTED) omitted.push({ where, count: names.length - PROFILE_LISTED });
    for (const file of names.slice(0, PROFILE_LISTED)) {
      const name = file.slice(0, -5);
      try {
        profileCheckName(name);
      } catch (e) {
        if (!(e instanceof ProfileError)) throw e;
        const shown = quoted(name);
        out.push({ name: shown, where, path: path.join(directory, shown + ".json"), error: "is not a name; use letters, digits, - or _", used: false });
        continue;
      }
      const p = path.join(directory, file);
      let row;
      try {
        const data = profileRead(p);
        const title = {};
        if (Object.prototype.hasOwnProperty.call(data, "title")) for (const key of Object.keys(data.title)) title[key] = quoted(data.title[key]);
        row = { name, where, path: p, title, settings: Object.keys(data.settings).length };
      } catch (e) {
        if (!(e instanceof ProfileError)) throw e;
        row = { name, where, path: p, error: e.what };
      }
      try {
        row.used = profileFind(name)[1] === p;
      } catch (e) {
        if (!(e instanceof ProfileError)) throw e;
        row.used = false; // a folder of that name, or a link to nothing, and no profile behind it
      }
      out.push(row);
    }
  }
  return [out, omitted];
}

const PROFILE_USAGE = "usage: thai_docx profile list | show NAME | save NAME [--from NAME [--default SETTING[,SETTING]]] [--project] [build flags] | " +
  "export NAME [OUT.json] | import FILE.json [--name NAME] [--project]";

// Take `--name VALUE` or `--name=VALUE` out of argv; null when it is not there.
function profileTakeFlag(argv, name) {
  const out = [];
  let value = null;
  let i = 0;
  while (i < argv.length) {
    const at = argv[i].indexOf("=");
    const head = at < 0 ? argv[i] : argv[i].slice(0, at);
    if (head === name) {
      if (at >= 0) value = argv[i].slice(at + 1);
      else if (i + 1 < argv.length) {
        value = argv[i + 1];
        i += 1;
      } else throw new ProfileError(name + " needs a value");
      i += 1;
      continue;
    }
    out.push(argv[i]);
    i += 1;
  }
  return [out, value];
}

// Take every `--default SETTING[,SETTING]` out of argv: the settings a profile gives back
// to their defaults before any flag applies (ADR 0029).
function profileTakeDefaults(argv) {
  const out = [];
  const keys = [];
  let i = 0;
  while (i < argv.length) {
    const at = argv[i].indexOf("=");
    const head = at < 0 ? argv[i] : argv[i].slice(0, at);
    if (head !== "--default") {
      out.push(argv[i]);
      i += 1;
      continue;
    }
    if (at < 0 && i + 1 >= argv.length) throw new ProfileError("--default needs a value");
    const value = at >= 0 ? argv[i].slice(at + 1) : argv[i + 1];
    i += at >= 0 ? 1 : 2;
    for (const key of value.split(",")) {
      if (!Object.prototype.hasOwnProperty.call(PROFILE_FLAGS, key)) {
        throw new ProfileError('--default: unknown setting "' + key + '"; the settings are ' + Object.keys(PROFILE_FLAGS).join(", "));
      }
      keys.push(key);
    }
  }
  return [out, keys];
}

function profileWithout(settings, keys) {
  const out = {};
  for (const [k, v] of Object.entries(settings)) if (!keys.includes(k)) out[k] = v;
  return out;
}

const PROFILE_HIDDEN = { home: "is in your home folder", skill: "the skill ships" };

// A save or import that took the place of a profile says so where the user will hear it — and
// so does one that now hides a profile of the same name further down the search, since a build
// and grill will take this one where they took that one before, and nothing else says so.
function profileReplacing(result) {
  const path = require("path");
  const warnings = [];
  if (result.replaced) warnings.push("replaced the profile " + result.name + " that was there before");
  const dirs = profileDirectories();
  const at = dirs.findIndex(([where]) => where === result.where);
  for (const [where, directory] of dirs.slice(at + 1)) {
    if (profileIsFile(path.join(directory, result.name + ".json"))) {
      result.shadows = where;
      warnings.push("the profile " + result.name + " that " + PROFILE_HIDDEN[where] + " is now hidden by this one:" +
        " --profile " + result.name + " and grill from " + result.name + " use this one");
      break;
    }
  }
  if (warnings.length) result.warnings = warnings;
  return result;
}

function profileRun(argv) {
  const path = require("path");
  if (!argv.length) throw new ProfileError(PROFILE_USAGE);
  const command = argv[0];
  let rest = argv.slice(1);
  if (rest.length && rest[0].startsWith("-")) throw new ProfileError(PROFILE_USAGE); // `save --help` is a question, not a name
  if (command === "list" && !rest.length) {
    const [profiles, omitted] = profileListing();
    return omitted.length ? { ok: true, profiles, omitted } : { ok: true, profiles };
  }
  if (command === "show" && rest.length === 1) {
    const [where, p] = profileFind(rest[0]);
    const data = profileRead(p);
    const [opts] = parseArgs(profileAsFlags(data.settings).concat(["in.md", "out.docx"]));
    return { ok: true, name: profileStem(p), where, path: p, settings: data.settings,
      resolved: settingsJson(opts), sha256: profileDigest(data.settings) };
  }
  if (command === "save" && rest.length) {
    const name = rest[0];
    rest = rest.slice(1);
    const project = rest.includes("--project");
    rest = rest.filter((a) => a !== "--project");
    let base, reset;
    [rest, reset] = profileTakeDefaults(rest);
    [rest, base] = profileTakeFlag(rest, "--from");
    const given = base === null ? null : profileFind(base)[1];
    const data = given === null ? { settings: {} } : profileRead(given);
    const settings = profileWithout(data.settings, reset);
    let opts;
    try {
      [opts] = parseArgs(profileAsFlags(settings).concat(rest, ["in.md", "out.docx"]));
    } catch (e) {
      if (!(e instanceof BuildError)) throw e;
      throw new ProfileError(e.what);
    }
    let profile = { schema: PROFILE_SCHEMA, id: name, settings: profileSettingsOf(opts) };
    const [where, p] = profileTarget(name, project);
    const existed = profileIsFile(p);
    // saved over the very file it starts from, it keeps what its owner wrote about it (profiles.py says why)
    if (given !== null && sameFile(require("fs"), given, p)) profile = { ...data, ...profile };
    profileWrite(profile, p, given);
    return profileReplacing({ ok: true, name, where, path: p, replaced: existed,
      settings: profile.settings, sha256: profileDigest(profile.settings) });
  }
  if (command === "export" && rest.length >= 1 && rest.length <= 2) {
    const [, p] = profileFind(rest[0]);
    const data = profileRead(p);
    const name = profileStem(p);
    const out = rest.length === 2 ? profilePathString(rest[1]) : name + ".json";
    profileWrite(data, out, p, false);
    return { ok: true, name, path: out, sha256: profileDigest(data.settings),
      share: "send this file; the other side runs `thai_docx profile import " + plainFileName(path.basename(out)) + "`" };
  }
  if (command === "import" && rest.length) {
    const source = profilePathString(rest[0]);
    rest = rest.slice(1);
    const project = rest.includes("--project");
    rest = rest.filter((a) => a !== "--project");
    let name;
    [rest, name] = profileTakeFlag(rest, "--name");
    if (rest.length) throw new ProfileError(PROFILE_USAGE);
    if (name !== null) profileCheckName(name); // a name the user typed is judged before the file is read
    const data = profileRead(source);
    if (name === null) name = String(data.id === undefined || data.id === null ? profileStem(source) : data.id);
    data.id = name; // profileTarget judges the name
    const [where, p] = profileTarget(name, project);
    const existed = profileIsFile(p);
    profileWrite(data, p, source);
    return profileReplacing({ ok: true, name, where, path: p, replaced: existed,
      settings: data.settings, sha256: profileDigest(data.settings) });
  }
  throw new ProfileError(PROFILE_USAGE);
}

// `--profile NAME` → the profile's flags before the rest, and what to report.
function profileExpand(argv) {
  const [withoutDefaults, reset] = profileTakeDefaults(argv.slice());
  const [rest, name] = profileTakeFlag(withoutDefaults, "--profile");
  if (name === null) return [rest, null, new Set()];
  const [where, p] = profileFind(name);
  const data = profileRead(p);
  const used = { name: profileStem(p), where, path: p, sha256: profileDigest(data.settings) };
  const given = profileWithout(data.settings, reset);
  // the profile's settings no flag typed after it names (profiles.py's expand says why: B-15)
  const typed = new Set(SETTINGS.filter((s) => rest.some((a) => a === s.flag || a.startsWith(s.flag + "="))).map((s) => s.key));
  return [profileAsFlags(given).concat(rest), used, new Set(Object.keys(given).filter((k) => !typed.has(k)))];
}
