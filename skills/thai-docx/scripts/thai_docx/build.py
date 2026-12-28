# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""`thai_docx build IN.md OUT.docx [flags]` — Markdown to a .docx that passes
`thai_docx check`, with the content unchanged (ADR 0023) and the same bytes on
every run and in both implementations (ADR 0008).

The flow, and nothing else (ADR 0028): parse the Markdown, lay it out (layout.py), write
the package (writer.py, parts.py), pack it, check it (check.py), compare it with the
Markdown (fidelity.py), report. The output is written only when the package passes the
checker and the fidelity check; otherwise nothing is written and the JSON line says why.
Standard library only; reads the Markdown file and the images it names, writes one file
(ADR 0040).

Byte stability: zip entries are *stored*, not deflated — deflate output differs
between zlib builds. No clock, host name or user name enters any part. Escaping,
rounding and messages are spelled out here rather than borrowed from the
standard library, so the JavaScript port can say exactly the same (ADR 0015).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import re
import stat

from . import check as check_mod
from . import markdown as md
from . import package
from .fidelity import docx_text, expected_text
from .layout import chapter_title, image_only
from .parts import Package
from .settings import (  # noqa: F401  the names callers know the build's settings by
    DEFAULTS, PAPER, USAGE, BuildError, parse_args, settings_json, settings_warnings,
)

os_error = package.os_error  # the same words for the same errno in build and check


pack = package.pack  # stored entries, fixed metadata (ADR 0017)


def by_line(messages: list[str]) -> list[str]:
    """`line N: …` messages in line order; messages on one line keep theirs."""
    return sorted(messages, key=lambda m: int(m.split(":")[0].split()[1]))


# What a warning names: a name in quotes or in brackets, a comment, a character by its code, a number
NAMED = re.compile(r" '[^']*'|\[.*\]|<!--.*?-->|U\+[0-9A-F]+|[0-9]+")


def kind(warning: dict) -> str:
    """What a warning says, without what it names. All that is said of the Markdown is one code, so
    counted by the code alone twenty formulas would hide the heading level skipped after them. A
    name stands in quotes, and check.quoted leaves no quote in it, or in brackets, read to the
    last one: no file can make each of its warnings a kind of its own."""
    return warning["code"] + ":" + NAMED.sub("", warning["message"])


# --- entry ---------------------------------------------------------------------


def build_text(text: str, opts: dict, read_image) -> tuple[dict, bytes | None]:
    """The whole build except reading the Markdown and writing the file: the part
    both implementations must agree on byte for byte."""
    result: dict = {}
    try:
        doc = md.parse(text)
        writer = Package(doc, opts, read_image)
        parts = writer.package()
    except md.Unsupported as exc:
        return {"error": exc.what, "line": exc.line}, None
    except BuildError as exc:
        return {"error": exc.what}, None
    data = pack(parts)
    report = check_mod.check(io.BytesIO(data))
    findings = list(report.findings)
    if not findings:
        expected, actual = expected_text(doc, opts), docx_text(dict(parts), len(doc.footnote_order))
        if expected != actual:
            # the runs may differ in length; the first difference, or where the shorter ends
            idx = next((i for i, (a, b) in enumerate(zip(expected, actual)) if a != b), min(len(expected), len(actual)))  # noqa: B905
            findings.append({"code": "fidelity", "part": "word/document.xml",
                             "message": "paragraph " + str(idx + 1) + " does not match the Markdown (" + str(len(expected))
                             + " paragraphs expected, " + str(len(actual)) + " written)"})
    items = writer.items
    present = {name for name, there in (
        ("tables", writer.counts["tables"] > 0),
        ("table captions", any(item.get("caption", {}).get("kind") == "table" for item in items)),
        ("figure captions", any(item.get("caption", {}).get("kind") == "figure" for item in items)),
        ("captions", any("caption" in item for item in items)),
        ("images", any(image_only(item["block"]) for item in items)),
        ("chapters or appendices", writer.has_chapters),
        ("numbered headings", any(chapter_title(item) for item in items)),
        ("appendices", "appendices" in writer.regions),
        ("appendix headings", any("number" in item and item["region"] == "appendices" for item in items)),
        ("chapter headings", any("number" in item and item["region"] == "chapters" for item in items)),
        ("front", "front" in writer.regions),
        ("numbers", writer.has_ordered_list or any("number" in item or "caption" in item for item in items)),
        ("toc comment", any(item["block"]["t"] == "directive" and item["block"]["name"] == "toc" for item in items)),
        ("thai text", True in writer.scripts),
        ("headings", any(item["block"]["t"] == "heading" and not item.get("toc_heading") for item in items)),
        # a chapter's or an appendix's own # heading is numbered without --heading-numbers
        ("headings it numbers", any(item["block"]["t"] == "heading" and "number" in item
                                    and (item["block"]["level"] > 1 or not writer.regions) for item in items)),
        ("body paragraphs", any("caption" not in item and item["block"]["t"] == "paragraph"
                                and not image_only(item["block"]) for item in items)),
        # what --thai-digits reaches: a page number, a field that lists pages, or a number written
        ("numbers shown", bool(opts["page_numbers"] or opts["toc"] or doc.footnote_order or writer.has_ordered_list)
         or any("number" in item or "caption" in item or item["block"]["t"] == "directive" for item in items)),
        ("other text", False in writer.scripts),
        # a cover has no page number, and a document with region comments is all cover until something follows one
        ("numbered pages", not writer.regions or any(region != "cover" for region in writer.regions)),
    ) if there}
    warnings, warnings_omitted = check_mod.listed(
        [{"code": "markdown", "message": m} for m in by_line(writer.style_warnings + writer.layout_warnings + doc.warnings)]
        + [{"code": "settings", "message": m} for m in settings_warnings(opts, present)] + report.warnings, kind)
    findings_listed, findings_omitted = check_mod.listed(findings)
    result.update(
        counts={**writer.counts, "runs": report.counts.get("runs", 0)},
        warnings=warnings,
        **({"warnings_omitted": warnings_omitted} if warnings_omitted else {}),
        findings=findings_listed,
        **({"findings_omitted": findings_omitted} if findings_omitted else {}),
    )
    # `size` is not a defect in the builder: it says what the user asked for does not fit
    # in a .docx. SKILL.md reads exit 1 as "a defect in this skill; do not retry", so this
    # leaves by the other door — `error`, exit 2, the door for input a user can change.
    too_big = next((f for f in findings if f["code"] == "size"), None)
    if too_big is not None:
        result["findings"] = [f for f in findings if f is not too_big]
        result["error"] = (md.DOES_NOT_FIT + too_big["message"].replace("; refused", "")
                           + ("; images are what makes a document this large, so use smaller ones" if writer.counts["images"]
                              else "; divide it into smaller documents"))
        return result, None
    if findings:
        return result, None
    # the hash and the size of the file, so only of one that is to be written
    result.update(sha256=hashlib.sha256(data).hexdigest(), bytes=len(data))
    return result, data


# no system opens a longer one — Windows stops at 32,767 characters, the others far before — and every
# folder it names would be looked up, each by the whole path to it
MAX_PATH = 32_768
MAX_LINKS = 40
# Read no further than this: a package is at most 64 MiB, and no Markdown a
# package could hold, nor one picture in it, comes near these.
MAX_MARKDOWN = 16 * 1024 * 1024
MAX_IMAGE = 32 * 1024 * 1024


def _split_root(path: str) -> tuple[str, list[str]]:
    drive, rest = os.path.splitdrive(path)
    parts = re.split(r"[\\/]", rest) if os.sep == "\\" else rest.split("/")
    return drive + os.sep, [part for part in parts if part not in ("", ".")]


def _parent(path: str, root: str) -> str:
    cut = path.rstrip(os.sep).rfind(os.sep)
    return root if cut < len(root) else path[:cut]


class NetworkPath(Exception):
    """A link whose target begins with two separators: a network share on Windows, where looking
    it up opens a connection to that host (the review of 0.3.0, D-12)."""


NETWORK = re.compile(r"^[\\/]{2}")


def real_path(path: str, refuse_network: bool = False) -> str | None:
    """The path as the file system walks it: each component's symbolic link
    followed, `..` taken from what is already resolved. A component that does not
    exist stays as written. A walk that meets a link past the fortieth has no end
    this answers for: None. Left as written, a forty-first link inside the directory
    passed the check and the OS then followed it out of it. js/90-entry.js walks it
    the same way, so both implementations judge ADR 0040 §4 on the same file."""
    if not os.path.isabs(path):
        path = os.getcwd() + os.sep + path
    root, pending = _split_root(path)
    pending.reverse()
    resolved, links = root, 0
    while pending:
        part = pending.pop()
        if part == "..":
            resolved = _parent(resolved, root)
            continue
        candidate = resolved + part if resolved.endswith(os.sep) else resolved + os.sep + part
        try:
            is_link = stat.S_ISLNK(os.lstat(candidate).st_mode)
        except (OSError, ValueError):
            is_link = False
        if not is_link:
            resolved = candidate
            continue
        if links >= MAX_LINKS:
            return None
        links += 1
        try:
            target = os.readlink(candidate)
        except (OSError, ValueError):
            resolved = candidate
            continue
        if refuse_network and NETWORK.match(target):
            raise NetworkPath(target)
        if os.path.isabs(target):
            root, parts = _split_root(target)
            resolved = root
        else:
            _, parts = _split_root(os.sep + target)
        pending.extend(reversed(parts))
    return resolved


def _inside(path: str, directory: str) -> bool:
    return path == directory or path.startswith(directory if directory.endswith(os.sep) else directory + os.sep)


def image_reader(md_dir: str, allow_dirs: list[str], at_root: bool = False, out_path: str | None = None):
    """`read(src)` for the writer. A Markdown file at the filesystem's root allows no picture by
    where it stands — that would be every picture on the machine, which `--allow-dir /` is refused
    for (the review of 0.3.0, D-17). The pictures read add up to at most a package's size, and the
    one that crosses it is named before the rest are read (D-15). A picture is an input the build
    learns of only here, so an `out_path` that would be the end of one is refused here: the
    document is not written until every picture is read."""
    roots = allow_dirs if at_root else [md_dir] + allow_dirs
    seen: set[str] = set()
    total = [0]

    def read(given: str) -> tuple[str, bytes]:
        src = check_mod.quoted_path(given)  # as every message here shows it
        network = "image '" + src + "': a network path is never read"
        if NETWORK.match(given):
            raise BuildError(network)  # judged as written: looking it up is what reaches the host
        if len(given.encode("utf-8", "surrogatepass")) > MAX_PATH:
            raise BuildError("image '" + src + "': cannot be read")
        why = package.misread(given)
        if why is not None:
            raise BuildError("image '" + src + "': " + why)
        try:
            path = real_path(given if os.path.isabs(given) else md_dir + os.sep + given, refuse_network=True)
        except NetworkPath:
            raise BuildError(network) from None
        if path is None:
            raise BuildError("image '" + src + "': more than " + str(MAX_LINKS) + " symbolic links")
        if not any(_inside(path, root) for root in roots):
            if at_root:
                raise BuildError("image '" + src + "' lies outside the folders a build may read: the Markdown file is at the"
                                 " filesystem's root, which allows no picture by itself; pass --allow-dir for its directory")
            raise BuildError("image '" + src + "' lies outside the Markdown file's directory; pass --allow-dir for its directory")
        refused = None if out_path is None else over_input("the picture", path, out_path)
        if refused is not None:
            raise BuildError("image '" + src + "': " + refused)
        try:
            data = package.read_regular(path, MAX_IMAGE)
        except OSError as exc:
            raise BuildError("image '" + src + "': " + os_error(exc)) from None
        except ValueError:  # a path the OS cannot name, e.g. with a NUL
            raise BuildError("image '" + src + "': cannot be read") from None
        if len(data) > MAX_IMAGE:
            raise BuildError("image '" + src + "': larger than 32 MiB")
        if path not in seen:
            seen.add(path)
            total[0] += len(data)
            if total[0] > package.MAX_FILE:
                raise BuildError("image '" + src + "': the pictures add up to more than 64 MiB, more than a .docx holds")
        return path, data

    return read


def over_input(what: str, given: str, out_path: str) -> str | None:
    """The refusal of an output that would be the end of `given`, a file this build reads, or
    None: the output is that file, or the file stands at OUT.partial, which the writer clears
    before it writes. A link to it and a hard link are the file, as same_file reads them."""
    if package.same_file(given, out_path):
        said = "the output is "
    elif package.same_file(given, out_path + package.PARTIAL):
        said = "the output is first written as " + out_path + package.PARTIAL + ", which is "
    else:
        return None
    return said + what + " itself; the build writes a new file, never over its input; give the output another name"


def build(md_path, out_path, opts: dict, allow_dirs: list, profile: str | None = None) -> dict:
    """`profile` is the path of the profile file the settings came from, where they did: this
    build's input, as the Markdown is."""
    md_path, out_path = str(md_path), str(out_path)
    result: dict = {"ok": False, "file": out_path, "settings": settings_json(opts)}
    if package.same_file(md_path, out_path):
        result["error"] = "the output is the Markdown file itself; the build writes a new file, never over its input"
        return result
    refused = over_input("the Markdown file", md_path, out_path)
    if refused is None and profile is not None:
        refused = over_input("the profile file", profile, out_path)
    if refused is not None:
        result["error"] = refused
        return result
    try:
        raw = package.read_regular(md_path, MAX_MARKDOWN)
    except OSError as exc:
        result["error"] = "cannot read " + md_path + ": " + os_error(exc)
        return result
    if len(raw) > MAX_MARKDOWN:
        result["error"] = "cannot read " + md_path + ": larger than 16 MiB"
        return result
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        result["error"] = "cannot read " + md_path + ": not UTF-8 text"
        return result
    resolved = real_path(md_path)
    if resolved is None:
        result["error"] = "cannot read " + md_path + ": more than " + str(MAX_LINKS) + " symbolic links"
        return result
    # a directory past the fortieth link is no directory this answers for, so it allows nothing
    allowed = [d for d in (real_path(str(d)) for d in allow_dirs) if d is not None]
    if any(d == _split_root(d)[0] for d in allowed):
        result["error"] = "--allow-dir names the filesystem's root, which would allow every picture on the machine"
        return result
    md_dir = _parent(resolved, _split_root(resolved)[0])
    reader = image_reader(md_dir, allowed, at_root=md_dir == _split_root(md_dir)[0], out_path=out_path)
    outcome, data = build_text(text, opts, reader)
    result.update(outcome)
    if data is None:
        return result
    try:
        package.write_whole(out_path, data)
    except OSError as exc:
        result["error"] = "cannot write " + out_path + ": " + os_error(exc, "cannot be written")
        result.pop("sha256", None), result.pop("bytes", None)  # bytes that were never written
        return result
    result["ok"] = True
    return result


def main(argv: list[str]) -> int:
    from . import profiles  # here: profiles reads this module's defaults and flags

    try:
        argv, used, quiet = profiles.expand(argv)
        opts, (md_path, out_path), allow = parse_args(argv)
        opts["_quiet"] = quiet  # the profile's settings no flag named: no "changed nothing" (B-15)
    except (BuildError, profiles.ProfileError) as exc:
        print(json.dumps({"ok": False, "error": exc.what}, ensure_ascii=False))
        return 2
    result = build(md_path, out_path, opts, allow, None if used is None else used["path"])
    if used is not None:
        result["profile"] = used
    print(json.dumps(result, ensure_ascii=False))
    if result["ok"]:
        return 0
    return 2 if "error" in result else 1
