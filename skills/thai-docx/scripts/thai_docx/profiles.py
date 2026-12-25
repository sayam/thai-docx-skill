# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""Profiles: a file of settings a user saves, shares and uses again (ADR 0024).

    thai_docx profile list
    thai_docx profile show NAME
    thai_docx profile save NAME [--from NAME [--default SETTING,…]] [--project] [build flags]
    thai_docx profile export NAME [OUT.json]
    thai_docx profile import FILE.json [--name NAME] [--project]
    thai_docx build IN.md OUT.docx --profile NAME|PATH [--default SETTING,…] [flags]

A profile holds settings and nothing else. Its values are checked by turning them into
the build's own flags — each alone first, so that none is read as a flag itself — so a
profile can hold nothing a command line could not, and a flag typed after it wins (ADR
0024). Reads and writes stay inside the profile directories of ADR 0040.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import pathlib
import unicodedata

from . import build as b
from . import check as check_mod
from . import package
from . import settings as st

SCHEMA = 1
DIR_NAME = ".thai-docx"
KEYS = ("schema", "id", "title", "description", "version", "source", "maintainer", "settings")
TEXT_KEYS = ("id", "version", "source", "maintainer")
MAX_TEXT = 200
MAX_BYTES = 64 * 1024  # a profile is settings; anything larger is not one (ADR 0040)
LISTED = 100  # rows of `profile list` in each place; a folder of thousands is not an answer (ADR 0040 §8)
# setting → how it is written as a flag, from the registry (ADR 0028); "switch" flags say the value that turns them on
FLAGS: dict[str, tuple[str, str]] = {s["key"]: (s["kind"], s["flag"]) for s in st.SETTINGS}


class ProfileError(Exception):
    def __init__(self, what: str):
        super().__init__(what)
        self.what = what


def number(x) -> str:
    """A number as a flag takes it, the same text from both implementations: written out in full.
    No flag takes an exponent, and repr() writes one for a length below 0.0001, so a profile saved
    with `--indent 0.00001` could not be read back."""
    x = float(x)
    if x == int(x):
        return str(int(x))
    digits, _, exponent = repr(abs(x)).partition("e")
    if exponent:  # a negative one: a number large enough for the other kind is whole
        digits = "0." + "0" * (-int(exponent) - 1) + digits.replace(".", "")
    return "-" + digits if x < 0 else digits


def as_flags(settings: dict) -> list[str]:
    """The settings as the flags that set them, in one fixed order."""
    out: list[str] = []
    for key, (kind, flag) in FLAGS.items():
        if key not in settings:
            continue
        value = settings[key]
        if kind == "switch":
            if value is True:
                out.append(flag)
        elif kind == "off":
            if value is False:
                out.append(flag)
        elif kind == "list":
            out += [flag, ",".join(number(v) for v in value)]
        elif value is not None and value is not False:
            out += [flag, value if isinstance(value, str) else number(value)]
    return out


def settings_of(opts: dict) -> dict:
    """What a profile would hold for these options: every setting that is not the default."""
    out = {}
    for key in FLAGS:
        value = list(opts[key]) if key == "margins" else opts[key]
        if value != (list(b.DEFAULTS[key]) if key == "margins" else b.DEFAULTS[key]):
            out[key] = value
    return out


def canonical(profile: dict) -> str:
    """One written form: sorted keys, two spaces, UTF-8 as itself, one final newline."""
    return json.dumps(profile, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def digest(settings: dict) -> str:
    return hashlib.sha256(canonical(settings).encode("utf-8")).hexdigest()


def _is_number(value) -> bool:
    """A finite number, as JavaScript reads one: an integer too large for a float is not."""
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(float(value))
    except OverflowError:
        return False


def _value_fault(key: str, value) -> str | None:
    """What is wrong with a setting's value before it becomes a flag, or None: a value of
    the wrong type would otherwise reach the flag writer and stop it."""
    kind, flag = FLAGS[key]
    read = st.BY_KEY[key].get("read", ("switch",))[0]
    if kind in ("switch", "off"):
        return None if type(value) is bool else "true or false"
    if kind == "list":
        return None if type(value) is list and all(_is_number(v) for v in value) else "a list of numbers"
    if kind == "option" and (value is None or value is False):
        return None
    if read in ("text", "choice", "position"):
        return None if type(value) is str else "text"
    return None if _is_number(value) else "a number"


def _surrogate_in(data) -> bool:
    """Does any key or string in the JSON hold a lone surrogate — which `\\ud800` spells,
    and which no file can hold as text?"""
    pending = [data]
    while pending:
        value = pending.pop()
        if isinstance(value, str):
            if any("\ud800" <= c <= "\udfff" for c in value):
                return True
        elif isinstance(value, dict):
            pending += list(value.keys()) + list(value.values())
        elif isinstance(value, list):
            pending += value
    return False


def validate(data, where: str) -> dict:
    """A profile as ADR 0024 allows it, or ProfileError naming the file and the key."""
    if not isinstance(data, dict):
        raise ProfileError(where + ": a profile is a JSON object")
    if _surrogate_in(data):
        raise ProfileError(where + ": holds a lone surrogate (\\ud800 to \\udfff), which is not text")
    if type(data.get("schema")) is not int or data["schema"] != SCHEMA:
        raise ProfileError(where + ': "schema" must be ' + str(SCHEMA))
    for key in data:
        if key not in KEYS:
            # a name from a file someone else may have written, shown as check shows one (D-10)
            raise ProfileError(where + ': unknown key "' + check_mod.quoted(key) + '"; a profile holds ' + ", ".join(KEYS))
    for key in TEXT_KEYS:
        if key in data and (not isinstance(data[key], str) or not data[key] or len(data[key]) > MAX_TEXT):
            raise ProfileError(where + ': "' + key + '" takes text of 1 to ' + str(MAX_TEXT) + " characters")
    for key in ("title", "description"):
        value = data.get(key, {})
        if not isinstance(value, dict) or any(k not in ("th", "en") for k in value) or any(
            not isinstance(v, str) or len(v) > MAX_TEXT for v in value.values()
        ):
            raise ProfileError(where + ': "' + key + '" takes th and/or en text of at most ' + str(MAX_TEXT) + " characters")
    settings = data.get("settings")
    if not isinstance(settings, dict):
        raise ProfileError(where + ': "settings" must be an object')
    for key in settings:
        if key not in FLAGS:
            raise ProfileError(where + ': unknown setting "' + check_mod.quoted(key) + '"; the settings are ' + ", ".join(FLAGS))
        fault = _value_fault(key, settings[key])
        if fault is not None:
            raise ProfileError(where + ': "' + key + '" takes ' + fault)
    try:
        for key in FLAGS:
            # each value alone, as the value of its own flag, before the flags stand in one line: a
            # flag whose value may be left out takes the next word there only when that names one, and
            # any other text would be read as an argument of its own — --allow-dir, which a profile
            # may never carry, among them (ADR 0028)
            words = as_flags({key: settings[key]}) if key in settings else []
            if len(words) == 2:  # a switch is one word, and a value left out is none
                st.read_value(*words)
        b.parse_args(as_flags(settings) + ["in.md", "out.docx"])
    except b.BuildError as exc:
        raise ProfileError(where + ": " + exc.what) from None
    return data


def directories(skill: pathlib.Path | None = None) -> list[tuple[str, pathlib.Path]]:
    """Where a name is looked for, first match winning (ADR 0024, 0040). Where the system gives no
    home — a container whose user has none — there is no such place."""
    skill = skill or pathlib.Path(__file__).resolve().parent.parent.parent
    places = [("project", pathlib.Path(".").resolve() / DIR_NAME / "profiles")]
    home = os.path.expanduser("~")
    if home != "~":  # handed back as it was given: no home, and as a path a folder named ~ right here
        places.append(("home", pathlib.Path(home) / DIR_NAME / "profiles"))
    return [*places, ("skill", skill / "profiles")]


def is_path(name: str) -> bool:
    return "/" in name or "\\" in name or name.endswith(".json")


def check_name(name: str) -> str:
    """A name, never a path: what a profile is saved, imported or looked for under. Letters —
    Thai among them, with their marks — digits, - and _, and nothing a shell reads, since
    grill hands the name back inside a command; never a leading -, which is a
    flag, and never the name of an option."""
    fine = bool(name) and len(name) <= 64 and not name.startswith("-") and all(
        c in "-_" or unicodedata.category(c)[0] in "LMN" for c in name)
    if not fine:
        # the name can come from a file (an import's id, a folder's file name): shown as check
        # shows a name from a file (ADR 0040 §8)
        raise ProfileError("profile name '" + check_mod.quoted(name) + "' is not a name; use letters, digits, - or _")
    return name


def find(name: str) -> tuple[str, pathlib.Path]:
    if is_path(name):
        return "path", pathlib.Path(name)
    check_name(name)
    for where, directory in directories():
        path = directory / (name + ".json")
        # os.path asks what is there, here and below, and not pathlib: what the system will not look
        # at — a name longer than a file's may be, a home the user may not enter — is not there, as
        # Node has it, where Path.is_file raises
        if os.path.isfile(path):
            return where, path
    raise ProfileError("no profile named '" + name + "'; `thai_docx profile list` shows the ones there are")


def _whole(digits: str) -> int | float:
    """A whole number of the file; one too long for a float is infinite, as JavaScript reads it.
    int() stops at 4,300 digits, or wherever the installation has set its limit."""
    x = float(digits)
    return int(digits) if math.isfinite(x) else x


def _constant(name: str):
    """`NaN`, `Infinity` or `-Infinity`: Python's parser takes them, and JSON holds none of them."""
    raise ValueError(name)


def read(path: pathlib.Path) -> dict:
    # read at most one byte past the limit, rather than ask the size first: a file that
    # changes between the two, or has no size (/dev/zero), cannot get past it
    try:
        raw = b.package.read_regular(str(path), MAX_BYTES)
    except OSError as exc:
        raise ProfileError("cannot read " + str(path) + ": " + b.os_error(exc)) from None
    if len(raw) > MAX_BYTES:
        raise ProfileError(str(path) + ": larger than 64 KiB; a profile is settings")
    try:
        text = raw.decode("utf-8")
    except ValueError:
        raise ProfileError(str(path) + ": not UTF-8 text") from None
    try:
        data = json.loads(text, parse_int=_whole, parse_constant=_constant)
    except (ValueError, RecursionError):  # nested past the parser's depth is not a profile either
        # the two implementations read JSON with their own parsers; the fault is the file
        raise ProfileError(str(path) + ": not JSON") from None
    return validate(data, str(path))


def _plain(file_name: str) -> str:
    """A file name to put in a command the other person runs: as it is when it holds letters,
    marks, digits and `-_.` only, else `FILE.json` — a name like `x;touch y;.json` is a command
    (the review of 0.3.0, D-16; grill reads a source the same way)."""
    plain = file_name and all(c in "-_." or unicodedata.category(c)[0] in "LMN" for c in file_name)
    return file_name if plain else "FILE.json"


def load(name: str) -> tuple[dict, str, pathlib.Path]:
    where, path = find(name)
    return read(path), where, path


def write(profile: dict, path: pathlib.Path, given: pathlib.Path | None, make_folder: bool = True) -> None:
    """The whole file or none of it: written beside the target, then put in its place, so
    a write that fails leaves the profile that was there as it was. `given` is the file the
    profile was read from, where it was: one that stands where the writer first writes, which it
    clears, is refused. The folders a profile is kept in are made when missing, and so is a home
    that is not there yet, with the folders above it (ADR 0040); `export` makes none: it writes
    where it is told (`./NAME.json` when told nothing), or nowhere."""
    data = canonical(profile).encode("utf-8")
    partial = str(path) + package.PARTIAL
    if given is not None and package.same_file(str(given), partial):
        raise ProfileError("cannot write " + str(path) + ": it is first written as " + partial
                           + ", which is the profile file given; give the new one another name")
    try:
        if make_folder:
            # the folder itself, never one a link points to: a link planted as .thai-docx or as
            # profiles took the file elsewhere, where write_whole's own guard does not look
            # (the reviews of 0.3.1). One that may not be looked at cannot be written to either
            for folder in (path.parent.parent, path.parent):
                if folder.is_symlink():
                    raise ProfileError("cannot write " + str(path) + ": " + str(folder)
                                       + " is a link; a profile is written into the folder itself, never through a link")
            path.parent.mkdir(parents=True, exist_ok=True)
        package.write_whole(str(path), data)  # never through a link planted as NAME.json.partial
    except OSError as exc:
        raise ProfileError("cannot write " + str(path) + ": " + package.os_error(exc, "cannot be written")) from None


def target(name: str, project: bool) -> tuple[str, pathlib.Path]:
    """The place a profile of this name is written to, and its file there: the user's home, or the
    project where that is asked for or there is no home."""
    check_name(name)
    places = dict(directories())
    where = "project" if project or "home" not in places else "home"
    return where, places[where] / (name + ".json")


def as_utf8_reads(name: str) -> str:
    """A file name as UTF-8 reads it, as Node reads one: a byte that is not UTF-8 is U+FFFD, not
    the surrogate Python keeps it as, which neither sorts nor prints (the review of 0.3.4)."""
    try:
        return name.encode("utf-8", "surrogateescape").decode("utf-8", "replace")
    except UnicodeEncodeError:  # a lone surrogate, which a name on Windows can hold
        return "".join("\ufffd" if "\ud800" <= c <= "\udfff" else c for c in name)


def listing() -> tuple[list[dict], list[dict]]:
    """Every profile found, in search order; a name found twice says which one a build uses: the one
    `find` finds.

    What a row shows, an agent reads (ADR 0040 §8, the review of 0.3.3): a file whose stem is not
    a name is not read, and its row shows the stem through `quoted` with an error, since no command
    takes that name; a title is shown through `quoted`. At most LISTED rows of each place, in the
    order of the names' code points — the same order in both implementations — and how many were
    left out, unread, under `omitted`."""
    out, omitted = [], []
    for where, directory in directories():
        names = sorted((as_utf8_reads(p.name) for p in directory.glob("*.json")), key=lambda n: n.encode("utf-8")) if os.path.isdir(directory) else []
        if len(names) > LISTED:
            omitted.append({"where": where, "count": len(names) - LISTED})
        for file_name in names[:LISTED]:
            name = file_name[:-len(".json")]
            try:
                check_name(name)
            except ProfileError:
                shown = check_mod.quoted(name)
                out.append({"name": shown, "where": where, "path": str(directory / (shown + ".json")),
                            "error": "is not a name; use letters, digits, - or _", "used": False})
                continue
            path = directory / file_name
            try:
                data = read(path)
                title = {key: check_mod.quoted(text) for key, text in data.get("title", {}).items()}
                row = {"name": name, "where": where, "path": str(path), "title": title, "settings": len(data["settings"])}
            except ProfileError as exc:
                row = {"name": name, "where": where, "path": str(path), "error": exc.what}
            try:
                row["used"] = find(name)[1] == path
            except ProfileError:  # a folder of that name, or a link to nothing, and no profile behind it
                row["used"] = False
            out.append(row)
    return out, omitted


# --- the command ----------------------------------------------------------------------


USAGE = ("usage: thai_docx profile list | show NAME | save NAME [--from NAME [--default SETTING[,SETTING]]] [--project] [build flags] | "
         "export NAME [OUT.json] | import FILE.json [--name NAME] [--project]")


def _flag(argv: list[str], name: str) -> tuple[list[str], str | None]:
    """Take `--name VALUE` or `--name=VALUE` out of argv; None when it is not there."""
    out, value, i = [], None, 0
    while i < len(argv):
        head, eq, tail = argv[i].partition("=")
        if head == name:
            if eq:
                value = tail
            elif i + 1 < len(argv):
                value, i = argv[i + 1], i + 1
            else:
                raise ProfileError(name + " needs a value")
            i += 1
            continue
        out.append(argv[i])
        i += 1
    return out, value


def _defaults(argv: list[str]) -> tuple[list[str], list[str]]:
    """Take every `--default SETTING[,SETTING]` out of argv: the settings a profile gives
    back to their defaults before any flag applies (ADR 0029)."""
    out, keys, i = [], [], 0
    while i < len(argv):
        head, eq, tail = argv[i].partition("=")
        if head != "--default":
            out.append(argv[i])
            i += 1
            continue
        if not eq and i + 1 >= len(argv):
            raise ProfileError("--default needs a value")
        value = tail if eq else argv[i + 1]
        i += 1 if eq else 2
        for key in value.split(","):
            if key not in FLAGS:
                raise ProfileError('--default: unknown setting "' + key + '"; the settings are ' + ", ".join(FLAGS))
            keys.append(key)
    return out, keys


def main(argv: list[str]) -> int:
    try:
        result = run(argv)
    except ProfileError as exc:
        print(json.dumps({"ok": False, "error": exc.what}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False))
    return 0


HIDDEN = {"home": "is in your home folder", "skill": "the skill ships"}


def _replacing(result: dict) -> dict:
    """A save or import that took the place of a profile says so where the user will hear it —
    and so does one that now hides a profile of the same name further down the search, since a
    build and grill will take this one where they took that one before, and nothing else says so."""
    warnings = []
    if result["replaced"]:
        warnings.append("replaced the profile " + result["name"] + " that was there before")
    places = [where for where, _directory in directories()]
    for where, directory in directories()[places.index(result["where"]) + 1:]:
        if os.path.isfile(directory / (result["name"] + ".json")):
            result["shadows"] = where
            warnings.append("the profile " + result["name"] + " that " + HIDDEN[where] + " is now hidden by this one:"
                            " --profile " + result["name"] + " and grill from " + result["name"] + " use this one")
            break
    if warnings:
        result["warnings"] = warnings
    return result


def run(argv: list[str]) -> dict:
    if not argv:
        raise ProfileError(USAGE)
    command, rest = argv[0], argv[1:]
    if rest and rest[0].startswith("-"):
        raise ProfileError(USAGE)  # `save --help` is a question, not a name
    if command == "list" and not rest:
        profiles, omitted = listing()
        return {"ok": True, "profiles": profiles, **({"omitted": omitted} if omitted else {})}
    if command == "show" and len(rest) == 1:
        data, where, path = load(rest[0])
        opts, _, _ = b.parse_args(as_flags(data["settings"]) + ["in.md", "out.docx"])
        return {"ok": True, "name": path.stem, "where": where, "path": str(path),
                "settings": data["settings"], "resolved": b.settings_json(opts), "sha256": digest(data["settings"])}
    if command == "save" and rest:
        name, rest = rest[0], rest[1:]
        rest, project = ([a for a in rest if a != "--project"], "--project" in rest)
        rest, reset = _defaults(rest)
        rest, base = _flag(rest, "--from")
        data, _where, given = load(base) if base else ({"settings": {}}, None, None)
        settings = {k: v for k, v in data["settings"].items() if k not in reset}
        try:
            opts, _, _ = b.parse_args(as_flags(settings) + rest + ["in.md", "out.docx"])
        except b.BuildError as exc:
            raise ProfileError(exc.what) from None
        profile = {"schema": SCHEMA, "id": name, "settings": settings_of(opts)}
        where, path = target(name, project)
        existed = os.path.isfile(path)
        if given is not None and package.same_file(str(given), str(path)):
            # saved over the very file it starts from: the title, description, version, source and
            # maintainer in it are its owner's words and stay. Anywhere else it is another profile,
            # which they do not describe
            profile = {**data, **profile}
        write(profile, path, given)
        return _replacing({"ok": True, "name": name, "where": where, "path": str(path),
                           "replaced": existed, "settings": profile["settings"], "sha256": digest(profile["settings"])})
    if command == "export" and 1 <= len(rest) <= 2:
        data, _where, path = load(rest[0])
        out = pathlib.Path(rest[1]) if len(rest) == 2 else pathlib.Path(path.stem + ".json")
        write(data, out, path, make_folder=False)
        return {"ok": True, "name": path.stem, "path": str(out), "sha256": digest(data["settings"]),
                "share": "send this file; the other side runs `thai_docx profile import " + _plain(out.name) + "`"}
    if command == "import" and rest:
        source, rest = rest[0], rest[1:]
        rest, project = ([a for a in rest if a != "--project"], "--project" in rest)
        rest, name = _flag(rest, "--name")
        if rest:
            raise ProfileError(USAGE)
        if name is not None:
            check_name(name)  # a name the user typed is judged before the file is read
        data = read(pathlib.Path(source))
        name = name or str(data.get("id") or pathlib.Path(source).stem)  # target() judges it
        data["id"] = name
        where, path = target(name, project)
        existed = os.path.isfile(path)
        write(data, path, pathlib.Path(source))
        return _replacing({"ok": True, "name": name, "where": where, "path": str(path),
                           "replaced": existed, "settings": data["settings"], "sha256": digest(data["settings"])})
    raise ProfileError(USAGE)


# --- the build's --profile ---------------------------------------------------------------


def expand(argv: list[str]) -> tuple[list[str], dict | None, set[str]]:
    """`--profile NAME` → the profile's flags before the rest, less the settings `--default`
    names; what to report; and the settings the profile gave that no flag typed after it names,
    of which a "changed nothing" is not said — the user never asked for them (the review of
    0.3.0, B-15)."""
    rest, reset = _defaults(argv)
    rest, name = _flag(rest, "--profile")
    if name is None:
        return rest, None, set()
    data, where, path = load(name)
    used = {"name": path.stem, "where": where, "path": str(path), "sha256": digest(data["settings"])}
    given = {k: v for k, v in data["settings"].items() if k not in reset}
    typed = {s["key"] for s in st.SETTINGS if any(a == s["flag"] or a.startswith(s["flag"] + "=") for a in rest)}
    return as_flags(given) + rest, used, set(given) - typed
