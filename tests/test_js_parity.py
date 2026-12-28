# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The JavaScript implementation matches the Python one (ADR 0008): the same
reading of Markdown, the same .docx bytes, the same checker report on sound and
damaged packages (ADR 0017), and the same command line — output, exit code and
file. The committed bundle is the one the sources build.
"""

from __future__ import annotations

import ast
import base64
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys

import pytest

import parity
from growth import javascript_in_proportion
from test_build import CODE_MEASURED, LONG_CODE, NO_ROOM_FOR_A_PICTURE, OVERFULL, REGISTER, TWO_SHORT, WORDS_MEASURED
from test_markdown import (FENCES, HTML_OPENERS, LINKS_ON_PICTURES, LINKS_TO_ONE_ADDRESS, NUMBERED_UNDER_TEXT, REFUSED_BY_NAME,
                           WHERE_A_REFERENCE_IS_READ, fenced, titles_of)
from test_markdown import (
    AFTER_DEFINITIONS, AROUND_A_REFERENCE, DOT_APART_CASES, EQUATIONS, LINKS_WITH_NO_TEXT, MARKED_LABELS, NOTES_IN_NOTES,
    REFERENCES_IN_A_LINK,
)
from thai_docx import markdown as md
from thai_docx.check import FONT_SPACES

ROOT = parity.ROOT
sys.path.insert(0, str(ROOT / "tools"))
import oracle_set  # noqa: E402
PY_CLI = [sys.executable, str(ROOT / "skills" / "thai-docx" / "scripts" / "thai_docx")]
BUNDLE = ROOT / "skills" / "thai-docx" / "scripts" / "thai_docx.js"
JS_CLI = ["node", str(BUNDLE)]


@pytest.fixture(autouse=True)
def _node():
    if shutil.which("node"):
        return
    if os.environ.get("CI"):
        pytest.fail("Node.js is required in CI: the JavaScript implementation is a gate, not an option")
    pytest.skip("Node.js is not installed")


def _first_difference(py: list, js: list, inputs: list) -> str:
    for i, (a, b) in enumerate(zip(py, js, strict=False)):  # lengths may differ; the caller compares them
        if a != b:
            return f"case {i}: input {inputs[i]!r:.300}\n python: {str(a):.600}\n     js: {str(b):.600}"
    return f"lengths differ: {len(py)} and {len(js)}"


def _same(py: list, js: list, inputs: list) -> None:
    """Fail on the first case that differs, by name. Not `assert py == js`: where CI is set pytest
    writes out the whole difference of the two lists — hundreds of packages in base64 — and one
    failure of the build's parity took eight minutes on a runner, past the job's limit, before a
    word of it was shown."""
    if py != js:
        pytest.fail(_first_difference(py, js, inputs))


def test_a_difference_between_the_two_is_named_and_not_written_out():
    """`_same` names the first case that differs and passes two lists that are equal, and it is
    the one place a list of results from both implementations is compared: a test that asserts
    the two lists equal hands pytest both of them to write out."""
    package = base64.b64encode(bytes(range(256)) * 400).decode()
    py = [{"n": i, "bytes": package} for i in range(40)]
    js = [dict(row) for row in py]
    _same(py, js, list(range(40)))
    js[3]["n"] = -1
    with pytest.raises(pytest.fail.Exception, match=r"^case 3: input 3\n python: \{'n': 3, .*\n     js: \{'n': -1, ") as caught:
        _same(py, js, list(range(40)))
    assert len(str(caught.value)) < 1500
    with pytest.raises(pytest.fail.Exception, match=r"^lengths differ: 40 and 39$"):
        _same(py, py[:39], list(range(40)))
    tree = ast.parse(pathlib.Path(__file__).read_text(encoding="utf-8"))
    callers = [f.name for f in tree.body if isinstance(f, ast.FunctionDef)
               for node in ast.walk(f) if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_first_difference"]
    assert callers == ["_same"], "a list of results is compared through _same, which names one case"


# --- the bundle ------------------------------------------------------------------


def test_bundle_is_built_from_the_committed_sources():
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "bundle_js.py"), "--check"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_expat_that_reads_here_takes_every_name_of_the_table():
    """ADR 0044: a name the table holds and this expat refuses would part the Python from the JavaScript."""
    done = subprocess.run([sys.executable, str(ROOT / "tools" / "measure_xml_names.py")], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


# what the JavaScript file may not hold; beside each name, the ways round a name-by-name reading
# the review of 0.3.0 planted (F-07): a space before a call, a property read by index
FORBIDDEN_JS = (r"child_process", r"\beval\s*\(", r"\bFunction\s*\(", r"\bfetch\s*\(", r"XMLHttpRequest", r"WebSocket",
                r"\bimport\s*\(", r"process\s*\.\s*env", r"process\s*\[", r"globalThis\s*\[", r"\bglobal\s*\[",
                r"module\s*\.\s*constructor", r"\.constructor\s*\(", r"\bDate\b", r"Math\.random")


def js_findings(source: str) -> list[str]:
    """ADR 0040 §1–2 for JavaScript: only fs, os and path; no network, no child process, no code
    built from strings."""
    out = []
    if sorted(set(re.findall(r"require\(\s*\"([^\"]+)\"\s*\)", source))) != ["fs", "os", "path"]:
        out.append("requires something other than fs, os and path")
    if "require(" in re.sub(r"require\(\s*\"(fs|os|path)\"\s*\)", "", source).replace('typeof require !== "undefined"', ""):
        out.append("requires by a name it builds")
    for forbidden in FORBIDDEN_JS:
        hits = [line[:120] for line in source.splitlines() if re.search(forbidden, line) and not line.lstrip().startswith("//")]
        if hits:
            out.append(f"{forbidden!r}: {hits[:2]}")
    return out


def test_bundle_stays_within_the_script_limits():
    assert js_findings(BUNDLE.read_text(encoding="utf-8")) == []


def test_the_javascript_limits_catch_what_they_name():
    base = 'const fs = require("fs"); const os = require("os"); const path = require("path");\n'
    for planted in ("new Function (\"return 1\")();", 'const e = process["env"];', 'globalThis["ev" + "al"]("1");',
                    "module.constructor._load(\"child\" + \"_process\");", 'const x = eval ("1");', 'const e = process.env;'):
        assert js_findings(base + planted + "\n") != [], planted
    assert js_findings(base + "const n = path.join(\"a\", \"b\");\n") == []


# --- what each language would fill in for itself --------------------------------------

# A class of a pattern, or a method of a string, that knows a space, a letter or a digit by itself
# knows other ones in Python than in JavaScript, so the characters are written out (ADR 0015). `\s`
# and `strip()` take U+0085 in the one, `\s` and `trim()` U+FEFF in the other; Python's `\w`, `\b`
# and `\d` go by the letters and digits of every script. JavaScript's go by ASCII, and so does every
# class of a Python pattern on bytes: those mean one thing as they stand, and are not looked for.
PY_CLASS = re.compile(r"\\[sSwWbBdD]")
PY_KNOWS = {"isspace", "isdigit", "isalpha", "isalnum", "isdecimal", "isnumeric", "splitlines"}
PY_TRIMS = {"strip", "lstrip", "rstrip", "split", "rsplit"}  # where they are told no characters
JS_KNOWS = re.compile(r"\\[sS]|\.trim(?:Start|End)?\b")
ANY_CHARACTER = r"[\s\S]"  # every one there is, in both

# The places where it is safe, and why: what stands there can hold no character on which the two differ.
FIELD_SWITCH = (r"STYLEREF 1 \s", r" \s 1")  # Word's own `\s`, in the text of a field: no pattern
LINE_NUMBER = ("m.split(':')[0].split()",)  # of a warning this skill wrote, "line 12: …"
SAFE = {
    "writer.py": FIELD_SWITCH, "50-writer.js": FIELD_SWITCH, "build.py": LINE_NUMBER, "markdown.py": LINE_NUMBER,
    # bytes, whose white space is ASCII's; and the code of a finding, "1" or "order", which is this skill's own
    "repair.py": ("raw[:at].rstrip()", "topen[:-1].rstrip()", "k.isdigit"),
    # inside a tag of a part both XML readers took, where white space is XML's own: round the `=` of
    # an attribute, after a name, in the pattern of a name, at the end of the tag. (Not in a value that
    # itself spells an attribute: there a no-break space still reads two ways.) What an element holds
    # is not inside a tag, and is read with ASCII_S.
    "54-repair.js": (r"\s*=\s*", r"(?:\s(?:", r"(\sw:val", r"(?:\s+[^\s=/>]+", r"([^\s=/>]+)", r"<[^\s/>]+",
                     r")\s*\/?>", r")*\s*(\/?)>", r"\s+$"),
}


def _asked_of_python(path: pathlib.Path, safe: tuple[str, ...]) -> list[str]:
    """Each place in one file that leaves the characters to Python: a class in a string that is not
    bytes, or a method told no characters — unless the same text was asked `isascii()` just before."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    prose = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}  # docstrings
    ascii_already = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
            asked = [v.func for v in node.values if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute)]
            ascii_already |= {id(func) for i, func in enumerate(asked)
                              if any(f.attr == "isascii" and ast.dump(f.value) == ast.dump(func.value) for f in asked[:i])}
    out = []
    for node in ast.walk(tree):
        found = None
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in prose:
            text = node.value.replace(ANY_CHARACTER, "")
            found = text if PY_CLASS.search(text) else None
        elif isinstance(node, ast.Attribute) and node.attr in PY_KNOWS and id(node) not in ascii_already:
            found = ast.unparse(node)
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in PY_TRIMS:
            told = [*node.args[:1], *(word.value for word in node.keywords if word.arg != "maxsplit")]
            found = None if told and ast.unparse(told[0]) != "None" else ast.unparse(node)
        if found is not None and found not in safe:
            out.append(f"{path.name}:{node.lineno} {found}")
    return out


def _asked_of_javascript(path: pathlib.Path, safe: tuple[str, ...]) -> list[str]:
    """The same for one JavaScript file, line by line, comment lines aside. A pattern written in a
    string has each backslash twice, and is read as the pattern it makes."""
    out = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.lstrip().startswith("//"):
            continue
        left = line.replace("\\\\", "\\").replace(ANY_CHARACTER, "")
        for text in safe:
            left = left.replace(text, "")
        out += [f"{path.name}:{number} {found}" for found in JS_KNOWS.findall(left)]
    return out


def _asked(path: pathlib.Path, safe: tuple[str, ...] | None = None) -> list[str]:
    safe = SAFE.get(path.name, ()) if safe is None else safe
    return _asked_of_python(path, safe) if path.suffix == ".py" else _asked_of_javascript(path, safe)


def test_neither_language_is_asked_what_a_space_a_letter_or_a_digit_is():
    """Four places left the characters to the language and gave two answers — the space after a
    written number, an element that looks empty, a picture's alternative text, where a run is cut —
    and each was met by itself, in a review, after it was released. The sources are read instead."""
    sources = {path.name: path for path in [*(ROOT / "skills" / "thai-docx" / "scripts").rglob("*.py"), *(ROOT / "js").glob("*.js")]}
    assert len(sources) >= 28, "the sources were not found"
    asked = [found for name in sorted(sources) for found in _asked(sources[name])]
    assert not asked, "write the characters out, as check.py's FONT_SPACES does, or say in SAFE why no text can differ there:\n" + "\n".join(asked)
    # every line of SAFE is a place there is: one that goes takes its line with it
    assert [(name, text) for name, texts in SAFE.items() for text in texts
            if not _asked(sources[name], tuple(t for t in texts if t != text))] == []


def test_the_reading_catches_each_old_form_put_back(tmp_path):
    """What the two implementations held before, and ways round a reading by name, are each named;
    the forms that mean one thing as they stand are not."""
    for name, text in (
            ("check.py", 'WRITTEN_SPACE = r"\\s"\n'), ("check.py", 'SEQ = re.compile("\\\\bSEQ\\\\b")\n'),
            ("layout.py", 'silent = not n["alt"].strip()\n'), ("writer.py", "neutral = ch.isspace()\n"),
            ("30-check.js", 'const WRITTEN_SPACE = "\\\\s";\n'), ("50-writer.js", 'if (/\\s/.test(ch)) return "N";\n'),
            ("54-repair.js", 'const EMPTY = new RegExp("<w:noProof" + ATTRS + "(?:\\\\/>|>\\\\s*<\\\\/w:noProof>)", "g");\n'),
            ("markdown.py", "words = text.split()\n"), ("markdown.py", "first = text.split(None, 1)\n"),
            ("markdown.py", "first = text.split(maxsplit=1)\n"), ("markdown.py", "lines = text.splitlines(True)\n"),
            ("markdown.py", "numbers = all(map(str.isdigit, text))\n"), ("markdown.py", 'word = re.compile(f"{name}\\\\w+")\n'),
            ("markdown.py", "found = c.isascii() or c.isalpha()\n"), ("markdown.py", "found = a.isascii() and b.isalpha()\n"),
            ("56-grill.js", "const said = text.trim();\n"), ("56-grill.js", "const words = said.split(/[^\\S\\n]+/);\n")):
        (tmp_path / name).write_text(text, encoding="utf-8")
        assert len(_asked(tmp_path / name)) == 1, (name, text, _asked(tmp_path / name))
    for name, text in (
            ("check.py", '"""What `\\\\s` is."""\nDOCTYPE = re.compile(rb"\\s*<!DOCTYPE")\nANY = "<!--[\\\\s\\\\S]*?-->"\nBACKSPACE = "\\b"\n'),
            ("layout.py", 'silent = not n["alt"].strip(FONT_SPACES) and c.isascii() and c.isalpha()\n'),
            ("30-check.js", '// `\\s` is the engine\'s own\nconst ANY = /<!--[\\s\\S]*?-->/, NAME = /[\\w:]+/, back = "\\b";\n')):
        (tmp_path / name).write_text(text, encoding="utf-8")
        assert _asked(tmp_path / name) == [], (name, text)


# --- a list as long as the document makes it ------------------------------------------

# a call that takes any number of arguments and is given the members of a list as them, `push(...lines)`;
# not a spread within an array or an object, `[...a, ...b]`, which an engine reads one member at a
# time, nor a function of two parameters given a list of two
SPREAD_INTO_A_CALL = re.compile(r"\.(?:push|unshift|splice|concat|max|min|fromCharCode|fromCodePoint)"
                                r"\((?:[^()\[\]{}]|\[[^\[\]]*\]|\([^()]*\))*?\.\.\.")


def _spreads(source: str) -> list[int]:
    code = re.sub(r"^[ \t]*//.*$", "", source, flags=re.M)
    return [code.count("\n", 0, m.end()) + 1 for m in SPREAD_INTO_A_CALL.finditer(code)]


def test_no_call_is_given_a_lists_members_as_its_arguments():
    """The arguments of a call go on the engine's stack, 125,000 of them in Node and fewer in another
    engine, and Python's `extend` has no such limit: a document of 130,000 lines was built by the one
    and stopped the other. The members are pushed one by one, by `extend` in js/00-base.js."""
    for planted in ("out.push(...lines);", "out.push(marker + lines[0], ...lines.slice(1));", "const top = Math.max(0, ...widths);",
                    "out.push(\n  first(a),\n  ...rest\n);"):
        assert _spreads("let a;\n" + planted) != [], planted
    for safe in ("const all = new Set([...a, ...b]);", "out.push([\"a\", { ...tags }, 1]);", "const f = (found, ...rest) => rest;",
                 "s.replace(RE, (found, ...rest) => rest);", "if (pair.length === 2) read(...pair);", "// out.push(...lines);"):
        assert _spreads(safe) == [], safe
    found = {path.name: at for path in sorted((ROOT / "js").glob("*.js")) if (at := _spreads(path.read_text(encoding="utf-8")))}
    assert found == {}


def test_a_document_of_more_lines_than_a_call_takes_arguments_is_read_the_same():
    """A code block under an item's own words in a quotation, and one alone in an item, reach each of
    the calls the text went through as arguments; a paragraph of addresses, the one in the reading."""
    lines = 130_000
    texts = ["> - ก\n>\n>   ```\n" + ">   a\n" * lines + ">   ```\n", "- ```\n" + "  a\n" * lines + "  ```\n", "a@b.co " * (lines // 2)]
    js = parity.run_js({"op": "text", "texts": texts})
    py = [md.plain_text(md.parse(text).blocks) for text in texts]
    assert [len(paragraphs) for paragraphs in py] == [lines + 1, lines + 1, 1]
    _same(py, js, [text[:40] for text in texts])


# --- Markdown, build, check --------------------------------------------------------


def test_markdown_is_read_the_same():
    texts = parity.markdown_texts(0, 1500)  # CommonMark, GFM and wide-Unicode text
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)


def test_build_gives_the_same_result_and_bytes():
    cases = parity.build_cases(0, 400)
    js = parity.run_js(parity.js_build_request(cases))
    py = [parity.py_build(c) for c in cases]
    _same(py, js, cases)
    assert sum(1 for r in py if r["bytes"]) > 150, "too few cases got as far as writing a package"


def test_a_document_past_what_a_docx_holds_is_refused_the_same():
    """The size of a document was judged once all of it was written, so 100 KB that put one address on a
    thousand links took 3.4 GB and was refused then, told to use smaller images though it held none
    (outside review, 2026-12-25). What each part holds is counted
    as it is written, and the first to pass 32 MiB stops there, before its size is known, so the
    refusal does not say it. A document too large only as a whole is refused as before, and told of
    its images where it has one."""
    named = parity.past_a_part()
    cases = [case for _, case in named] + [parity.past_the_whole(), parity.past_the_whole("![ก](p.png)\n\n")]
    py = [parity.py_build(case) for case in cases]
    _same(py, parity.run_js(parity.js_build_request(cases)), [case["text"][:80] for case in cases])
    for (what, _), got in zip(named, py[:-2], strict=True):
        assert got["bytes"] is None and got["result"]["error"] == (
            "the document does not fit in a .docx — its text, tables and links come to more than 32 MiB of XML, the most one part may"
            " hold; divide it into smaller documents"), (what, got["result"].get("error"))
    assert [got["result"]["error"] for got in py[-2:]] == [
        "the document does not fit in a .docx — package file is larger than 67108864 bytes; " + advice
        for advice in ("divide it into smaller documents", "images are what makes a document this large, so use smaller ones")]


def test_check_gives_the_same_report():
    corpus = parity.package_corpus(0, 1500)
    js = parity.run_js({"op": "check", "packages": [base64.b64encode(p).decode() for p in corpus]})
    py = [parity.py_check(p) for p in corpus]
    _same(py, js, [p[:80] for p in corpus])
    messages = {f["message"] for r in py for f in r["findings"][:1]}
    for expected in ("not a zip package", "entry cannot be read (corrupt data or checksum)", "entry name appears more than once",
                     "XML is not well-formed", "XML part is not UTF-8"):
        assert expected in messages, f"the corpus never produced {expected!r}"
    assert sum(1 for r in py if r["ok"]) > 50, "too few sound packages in the corpus"


def test_check_decides_each_named_rule_the_same():
    """ADR 0017 rules 8, 9 and the XML reader, one package per rule: the verdict is the
    one written down, and the JavaScript reader gives it too."""
    named = parity.named_packages()
    js = parity.run_js({"op": "check", "packages": [base64.b64encode(p).decode() for _, p, _ in named]})
    assert len(js) == len(named)
    for (what, package, expected), from_js in zip(named, js, strict=True):
        py = parity.py_check(package)
        assert (py["findings"][0]["message"] if py["findings"] else None) == expected, f"{what}: python says {py['findings'][:1]}"
        assert py == from_js, f"{what}:\n python: {py}\n     js: {from_js}"


def test_check_reads_which_way_the_numbers_are_made_the_same():
    """`\\s` and `\\b` are each engine's own, and `check` told one file's numbers `written` in one
    implementation and `none` or `automatic` in the other: U+0085 or U+FEFF after a heading's
    label, a Thai digit against `SEQ`. Both write out the spaces that part a written number from
    its words and the characters that join `SEQ` into another name, and read each package here
    as the list says (outside review, 2026-12-25)."""
    named = parity.numbering_packages()
    js = parity.run_js({"op": "check", "packages": [base64.b64encode(p).decode() for _, p, _ in named]})
    assert len(js) == len(named)
    for (what, package, expected), from_js in zip(named, js, strict=True):
        py = parity.py_check(package)
        assert py["numbering"] == expected, f"{what}: python says {py['numbering']}"
        assert py == from_js, f"{what}:\n python: {py}\n     js: {from_js}"


def test_a_counted_appendix_is_lettered_the_same():
    """The build's generated cases leave every number to the build, so each place an ordered list
    may stand beside appendices the application letters is put to both here: the same bytes, and
    in them the letter and the numbers that are drawn (outside review, 2026-12-25)."""
    from test_build import COUNTED_APPENDICES, counted

    cases = [{"text": text, "args": ["--auto-numbering", *flags]} for flags, text, _ in COUNTED_APPENDICES]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    assert [counted(base64.b64decode(built["bytes"])) for built in js] == [drawn for *_, drawn in COUNTED_APPENDICES]


def test_the_contents_title_takes_no_number_in_either():
    """The title above the contents, at each level and in each part of a document, put to both,
    with the numbers written and with the application counting: the same bytes, which read as the
    list says (outside review, 2026-12-25)."""
    from test_build import CONTENTS_TITLES, counted

    both_ways = [(flags + counts, text, reads) for flags, text, reads in CONTENTS_TITLES for counts in ([], ["--auto-numbering"])]
    cases = [{"text": text, "args": flags} for flags, text, _ in both_ways]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    assert [counted(base64.b64decode(built["bytes"])) for built in js] == [reads for *_, reads in both_ways]


def test_a_heading_the_next_ones_stand_under_is_no_title_of_the_contents_in_either():
    """The document's title above its contents, put to both, whoever counts, and the levels around a
    contents' title: the same bytes, the same warnings, and the numbers the list says (review of
    0.3.6, B-01, B-02)."""
    from test_build import HEADINGS_ABOVE_THE_CONTENTS, LEVELS_AROUND_THE_CONTENTS, counted

    both_ways = [(flags + counts, text, reads) for flags, text, reads in HEADINGS_ABOVE_THE_CONTENTS for counts in ([], ["--auto-numbering"])]
    cases = [{"text": text, "args": flags} for flags, text, _ in both_ways] + [{"text": text, "args": []} for text, _ in LEVELS_AROUND_THE_CONTENTS]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    assert [counted(base64.b64decode(built["bytes"])) for built in js[:len(both_ways)]] == [reads for *_, reads in both_ways]
    warned = [[w["message"].split(";")[0] for w in built["result"]["warnings"]] for built in js[len(both_ways):]]
    assert warned == [said for _, said in LEVELS_AROUND_THE_CONTENTS]


def test_an_english_contents_title_is_aligned_the_same():
    """The generated cases title no contents in English under `--align thai`, so one is put to both
    here: the same bytes, and no heading of level one is aligned apart from its style."""
    from test_build import ENGLISH_CONTENTS, headings_of

    cases = [{"text": ENGLISH_CONTENTS, "args": flags} for flags in (["--align", "thai"], ["--align", "thai", "--thai-digits", "--toc"], [])]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    assert [headings_of(base64.b64decode(built["bytes"])) for built in js] == [
        [("Heading1", ""), ("TOCHeading", ""), ("Heading1", ""), ("Heading1", "")]] * 3


def test_a_list_without_the_contents_names_the_same_styles():
    """The generated cases hold a list of tables or figures only beside the contents, so each list
    is put to both without them: the same bytes, and no style named that the file does not define."""
    from test_build import LISTS, undefined_styles

    cases = [{"text": text, "args": flags} for text in LISTS for flags in ([], ["--auto-numbering"], ["--toc"])]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    assert [undefined_styles(base64.b64decode(built["bytes"])) for built in js] == [set()] * len(cases)


def test_a_bare_address_is_read_the_same():
    """The generated corpus rarely writes a domain that is refused with another in it, or a bracket
    that is a character reference at the end of an address."""
    from test_markdown import BARE_ADDRESSES

    pieces = ["www.", "_", "a", ".", "-", "\\", "*", "(", ")", " ", "http://", "~", ":", "/", "&amp;", "&rpar;", "&#40;", "<", ";", "ก", "\n"]
    rng = random.Random(0)
    texts = [text for text, _ in BARE_ADDRESSES] + ["".join(rng.choice(pieces) for _ in range(rng.randint(1, 16))) for _ in range(1500)]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [[(n["s"], n["link"]) for n in read["blocks"][0]["inlines"]] for read in js[:len(BARE_ADDRESSES)]] == [read for _, read in BARE_ADDRESSES]


def test_a_soft_break_after_a_dot_is_read_the_same():
    """ADR 0043: the generated corpus rarely puts a Thai dot before a line break, so the cases of
    the rule are put to both implementations here."""
    texts = ["พ.\nศ. 2569", "ปี พ.ศ.\n๒๕๖๙", "**พ**.\nศ.", "ครับ.\nต่อไป", "พ.ศ.\n2569", "Mr.\nสมชาย",
             "สวัสดี,\nชาวโลก", "ก..\nข", "_พ_.\nศ.", "พ.\n**ศ**.", "พ.  \nศ.", "พ.<!-- x -->\nศ.", "𝐀.\nศ.",
             *(text for text, _ in DOT_APART_CASES)]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)


def test_the_fences_of_the_front_matter_are_read_the_same():
    """The generated corpus writes no front matter, and the build's own cases fence theirs with
    bare `---`, so each pair of lines is put to both here."""
    texts = [fenced(opens, closes) for opens, closes, _ in FENCES]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [read["front_matter"] == [["title", "ก"]] for read in js] == [fences for *_, fences in FENCES]


def test_an_equation_ends_at_the_same_place():
    """The generated corpus writes no `$$`, so each equation is put to both here, with a heading
    under it, and one left open, which runs to the end as a fence does."""
    texts = [text + "\n\n# ข" for text, _ in [*EQUATIONS, ("$$\nx", []), (" $$\n\tx\n\t$$ ก", [])]]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [read["blocks"][-1]["t"] for read in js] == ["heading"] * len(EQUATIONS) + ["code", "heading"]


def test_what_stands_after_link_definitions_is_named_by_the_same_line():
    """A refusal, a warning and the line of the block itself, for each shape; the generated corpus
    writes a definition as a paragraph of its own more often than at the head of one."""
    texts = [text.replace("@", put) for text, _ in AFTER_DEFINITIONS for put in ("<span>", "$y$", "")]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [read.get("line") for read in js[::3]] == [line for _, line in AFTER_DEFINITIONS]


def test_a_reference_refused_in_a_link_is_named_by_the_same_line():
    """A character refused in a link's address or title, in a link and in a definition: the same line."""
    texts = [text.replace("@", "&shy;") for text, _ in REFERENCES_IN_A_LINK]
    js = parity.run_js({"op": "ast", "texts": texts})
    _same([parity.py_ast(t) for t in texts], js, texts)
    assert [read.get("line") for read in js] == [line for _, line in REFERENCES_IN_A_LINK]


def test_a_footnote_whose_label_holds_marks_is_read_the_same():
    """Both stopped as on a defect of their own: the marks of the label were paired after the label
    was taken out of the text."""
    texts = [around.format(label) + "\n\n[^" + label + "]: ง" for around in AROUND_A_REFERENCE for label in MARKED_LABELS]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert {len(read.get("footnotes", ())) for read in js} == {1}


def test_a_reference_in_the_text_of_a_footnote_is_refused_the_same():
    """The same words at the same line, wherever in the note the reference stands."""
    texts = [text for text, *_ in NOTES_IN_NOTES]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [read.get("line") for read in js] == [line for _, line, *_ in NOTES_IN_NOTES]


def test_a_named_reference_to_a_refused_character_is_refused_the_same():
    """The generated corpus writes a refused character only by its number (`&#10;`, `&#x7F;`), so
    every name the table gives one, in every place a reference is read, is put to both here: the
    same refusal, of the same reference, at the same line."""
    cases = [(name, text.format("&" + name + ";"), line) for name in REFUSED_BY_NAME for text, line in WHERE_A_REFERENCE_IS_READ]
    texts = [text for _, text, _ in cases]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    for (name, text, line), read in zip(cases, py, strict=True):
        assert read.get("line") == line and read.get("error", "").startswith("character reference &" + name + "; is "), (text, read)


def test_links_to_one_address_are_read_the_same():
    """The generated corpus leads every link to `/u` and titles none, so links to one address with
    titles of their own are put to both here: each piece of text carries its own link's title."""
    texts = [text for text, _ in LINKS_TO_ONE_ADDRESS]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [titles_of(read["blocks"][0]) for read in js] == [expected for _, expected in LINKS_TO_ONE_ADDRESS]


def test_a_link_wrapped_round_a_picture_is_named_the_same():
    """The generated corpus wraps no link round a picture, so the cases are put to both here: the
    same tree, and the same warning for each picture whose link is not written."""
    texts = [text for text, _ in LINKS_ON_PICTURES]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [read["warnings"] for read in js] == [said for _, said in LINKS_ON_PICTURES]


def test_a_link_with_no_text_is_named_the_same():
    texts = [text for text, _ in LINKS_WITH_NO_TEXT]
    js = parity.run_js({"op": "ast", "texts": texts})
    _same([parity.py_ast(t) for t in texts], js, texts)
    assert [read["warnings"] for read in js] == [said for _, said in LINKS_WITH_NO_TEXT]


def test_the_line_a_picture_opens_on_is_read_the_same():
    """The generated corpus writes few pictures inside a paragraph of several lines, a list or a
    footnote, so a picture in each place is put to both here: the same tree, the same line."""
    from test_markdown import PICTURES_AT_THEIR_LINES, lines_of_pictures

    texts = [text for text, _ in PICTURES_AT_THEIR_LINES]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [lines_of_pictures(read) for read in js] == [lines for _, lines in PICTURES_AT_THEIR_LINES]


def test_a_picture_with_only_spaces_for_its_text_is_named_the_same():
    """Python asked `str.strip()` whether the brackets of `![]` hold any text, which takes off every
    Unicode space; the JavaScript took off the space and the tab. A picture whose alternative text
    was a no-break space or U+3000 alone was named by one and passed in silence by the other. Both
    now ask the spaces check.py lists, every one the input takes; the last three texts are not
    spaces alone, whatever a reader sees of them."""
    spaces = [*FONT_SPACES, "&nbsp;", "&emsp;&#x3000;", " \u00a0\n\u3000\t"]
    cases = [{"text": "ก ![" + alt + "](p.png) ข\n", "args": []} for alt in [*spaces, "\u00a0ก", "\u2800", "\u3164"]]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    said = {"code": "markdown", "message": "line 1: the image 'p.png' has no text between the brackets of ![]; a reader who cannot"
                                           " see it is told nothing"}
    assert [r["result"]["warnings"] for r in js] == [[said]] * len(spaces) + [[]] * 3


def test_a_name_the_markdown_wrote_is_shown_the_same():
    """The generated corpus names nothing longer than a word, so each name a refusal or a warning
    gives is put to both here, short, long and of characters no message shows. This is the door a
    sandbox comes in by, which refuses a picture in words of its own."""
    from test_build_writes_what_it_was_given import LONG_NAME, NAMES_THE_MARKDOWN_WROTE

    pictures = ["รูปที่ ๓.png", "图表 #2.png", "ภาคผนวก/" * 9 + "แผนผัง ๒๕๖๙.png", "../" + LONG_NAME, "a\\" * 40 + "..\\p.png", "\U0001F600" * 64,
                "\U0001F600" * 65, "https://example.org/" + LONG_NAME, "data:image/png;base64," + "iVBORw0KGgo" * 90, "mailto:" + "ก" * 70]
    texts = [text.format(name) for text, _ in NAMES_THE_MARKDOWN_WROTE for name in ("x-note", LONG_NAME)]
    texts += [text.format(name) for text in ("ก\n\n[^{}]: a\n", "ก\n\n[{}]: /u\n") for name in ("\U0001F600" * 64, "\U0001F600" * 65, "é`rm`" * 20)]
    texts += ["ก\n\n![" + alt + "](<" + src + ">)\n" for src in pictures for alt in ("ข", "")]
    named = [{"text": text, "args": []} for text in texts]
    js = parity.run_js(parity.js_build_request(named))
    _same([parity.py_build(case) for case in named], js, named)
    messages = [m for r in js for m in [r["result"].get("error", ""), *(w["message"] for w in r["result"].get("warnings", []))]]
    assert max(map(len, messages)) < 300 and sum(1 for m in messages if "…" in m) > 15, messages


def test_a_number_written_with_leading_zeros_is_read_the_same():
    """The generated corpus writes no number with a leading zero, so a numbered line under a line
    of text is put to both here: a list where the number is 1, however it is written, and the
    paragraph's own text where it is any other."""
    texts = [text for text, _ in NUMBERED_UNDER_TEXT] + ["- a\n  01. b", "> a\n> 001) b", "a\n   01. b\n   02. c"]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert [[b["t"] for b in read["blocks"]] == ["paragraph", "list"] for read in js[:len(NUMBERED_UNDER_TEXT)]] == [
        opens for _, opens in NUMBERED_UNDER_TEXT]


def test_a_link_label_is_measured_in_characters_by_both():
    """A link label holds 999 characters (CommonMark §6.3), and the Python counts characters. The
    JavaScript counted UTF-16 units, in the pattern and in the length it tests, so 500 to 999
    characters outside the BMP — or 334 to 499 of them each behind a backslash — were a label in
    Python and text in JavaScript, which then wrote the definition's own line into the document.
    The generated corpus holds no label so long."""
    face = "\U0001F600"
    labels = ([face * n for n in (499, 500, 999, 1000)] + [("\\" + face) * n for n in (333, 334, 499, 500)]
              + ["ก" * n for n in (999, 1000)])
    texts = [use + "\n\n[" + label + "]: /u\n" for label in labels for use in ("[" + label + "]", "[x][" + label + "]")]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    linked = [any(n.get("link") == "/u" for n in read["blocks"][0]["inlines"]) for read in js]
    # by label: 499, 500 and 999 faces are a label and 1000 are not; behind backslashes 333, 334
    # and 499 are and 500 are not; and the same two limits in the BMP
    assert linked == [True] * 6 + [False] * 2 + [True] * 6 + [False] * 2 + [True] * 2 + [False] * 2, linked
    cases = [{"text": t, "args": []} for t in texts]
    _same([parity.py_build(c) for c in cases], parity.run_js(parity.js_build_request(cases)), cases)


def test_the_width_a_column_asks_for_is_the_same():
    """The tables of the generated corpus hold a few letters to a cell, so each word whose width
    tests/test_build.py writes down is put to both here, in a column of its own beside one of
    text: the same widths under `--table-widths auto`, to the byte."""
    row = "| {} | ข้อความที่ยาวกว่าคำในช่องแรก และเขียนต่อไปอีกหนึ่งบรรทัด |\n"
    tables = [{"text": row.format("ก") + "|---|---|\n" + row.format(word), "args": ["--table-widths", "auto"]}
              for word, _ in WORDS_MEASURED + CODE_MEASURED]
    js = parity.run_js(parity.js_build_request(tables))
    py = [parity.py_build(t) for t in tables]
    _same(py, js, tables)
    assert all(built["bytes"] for built in py)


def test_the_warnings_on_the_widths_of_a_table_are_the_same():
    """No table of the generated corpus or of the command line's runs has a word too wide for its
    column, so each kind of warning is put to both here: the same words, and the same file."""
    tables = [{"text": table, "args": ["--table-widths", widths]}
              for table in (REGISTER, LONG_CODE, OVERFULL, TWO_SHORT) for widths in ("equal", "auto")]
    js = parity.run_js(parity.js_build_request(tables))
    py = [parity.py_build(t) for t in tables]
    _same(py, js, tables)
    assert [len(built["result"]["warnings"]) for built in py] == [1, 1, 1, 0, 1, 1, 1, 0]


def test_a_picture_with_no_room_is_named_the_same():
    cases = [{"text": text, "args": ["--table-widths", widths]} for text, *_ in NO_ROOM_FOR_A_PICTURE for widths in ("equal", "auto")]
    js = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], js, cases)
    said = [sum("a picture has less" in w["message"] for w in built["result"]["warnings"]) for built in js[1::2]]
    assert said == [len(lines) for _, lines, _ in NO_ROOM_FOR_A_PICTURE]


def test_html_openers_that_nothing_closes_are_read_in_a_moment_by_the_javascript():
    """The JavaScript read on to the end of the paragraph from every `<!--`, `<?`, `<!a` or
    `<![CDATA[` that nothing closes, as the Python did (tests/test_markdown.py holds the Python):
    80 KB of `<!--` took Node 3 s, and four times as much sixteen times as long."""
    for opener, n in (("<!--", 8000), ("<?", 12000), ("<!a", 6000), ("<![CDATA[", 8000)):
        javascript_in_proportion("parse", lambda n, opener=opener: "x " + opener * n + "\n", n, opener)


def test_html_openers_and_what_closes_them_are_read_the_same():
    """Whether anything closes an HTML comment, processing instruction, declaration or CDATA
    section is answered by a search each implementation keeps for the rest of a paragraph. The
    generated corpus holds one closed comment and no other opener, so openers and closers in
    every order are put to both here, seeded: the same tree, or the same refusal at the same line."""
    pieces = ["<!--", "-->", "<!-->", "<!--->", "<?", "?>", "<!a", "<!DOCTYPE x", ">", "<![CDATA[", "]]>", "<", "!", "-", "?", "[",
              "]", "a", " ", "\n", "<u>", "</u>", "ก", "\U0001F600", "\\", "`", "*", " | "]
    rng = random.Random(0)
    texts = [text for text, _ in HTML_OPENERS]
    texts += [rng.choice(["x ", "x\n", "| a |\n|---|\n| ", "> "]) + "".join(rng.choice(pieces) for _ in range(rng.randint(1, 14)))
              for _ in range(800)]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    refused = sum(1 for read in py if read.get("error", "").startswith("HTML declarations, processing instructions and CDATA"))
    assert refused > 50 and sum(1 for read in py if "blocks" in read) > 300, "the texts are of one kind: too few refused, or too few read"


def test_sara_am_written_the_long_way_is_read_the_same():
    """ADR 0034: the generated corpus never writes ำ the long way, so the two characters
    that look like it are put to both implementations here — same text out, same warning."""
    long_way, short_way = "\u0e17\u0e4d\u0e32", "\u0e17\u0e33"
    texts = [
        long_way + "\n", short_way + "\n", short_way + " " + long_way + "\n",
        "# " + long_way + "\n\n- " + long_way + "\n\n| " + long_way + " |\n|---|\n| " + short_way + " |\n",
        "**" + long_way + "**\n", "`" + long_way + "`\n", "\u0e4d\n", "\u0e32\u0e4d\n",
    ]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    # the last two are a ํ with no letter before it, which is named since B-10
    assert [len(r["warnings"]) for r in py] == [1, 0, 1, 3, 1, 1, 1, 1]


def test_deep_nesting_is_read_or_refused_the_same_way():
    """Past markdown.MAX_DEPTH every later step recurses, so both refuse there, with the
    same message and line, rather than overflow a stack at a depth that depends on the
    runtime — where Python once crashed and Node answered."""
    limit = md.MAX_DEPTH
    texts = []
    for n in (limit - 2, limit, limit * 10):
        texts += [
            ">" * n + " ก\n",
            "".join("  " * i + "- ก\n" for i in range(n // 2 + 1)),
            "*ก " * n + "ข" + " ก*" * n + "\n",
            "| a |\n|---|\n| " + "*ก " * n + "ข" + " ก*" * n + " |\n",
        ]
    js = parity.run_js({"op": "ast", "texts": texts})
    py = [parity.py_ast(t) for t in texts]
    _same(py, js, texts)
    assert {r.get("error", "read") for r in py} == {"read", f"blocks nested more than {limit} deep are not supported",
                                                    f"inline formatting nested more than {limit} deep is not supported"}
    cases = [{"text": t, "args": []} for t in texts]
    built = parity.run_js(parity.js_build_request(cases))
    _same([parity.py_build(c) for c in cases], built, cases)


# --- the command line ----------------------------------------------------------------


def _scenarios(tmp: pathlib.Path) -> list[list[str]]:
    doc, elsewhere = tmp / "doc", tmp / "elsewhere"
    (doc / "sub").mkdir(parents=True)
    elsewhere.mkdir()
    shutil.copy(parity.FIXTURES / "sample.md", doc / "in.md")
    shutil.copy(parity.FIXTURES / "pixel.png", doc / "pixel.png")
    shutil.copy(parity.FIXTURES / "pixel.png", elsewhere / "p.png")
    (doc / "sub" / "เอกสาร.md").write_text("# หัวเรื่อง\n\n![ภาพ](รูป.png)\n", encoding="utf-8")
    shutil.copy(parity.FIXTURES / "pixel.png", doc / "sub" / "รูป.png")
    # a link into the directory, then back out of it: `..` applies to where the link leads
    (doc / "up").symlink_to(elsewhere)
    (doc / "updots.md").write_text("![x](up/../elsewhere/p.png) ![y](up/p.png)\n", encoding="utf-8")
    (elsewhere / "p.png").with_name("chain").symlink_to("p.png")
    (doc / "chain.md").write_text("![x](up/chain)\n", encoding="utf-8")
    (doc / "absolute.md").write_text(f"![x]({doc / 'pixel.png'})\n", encoding="utf-8")
    (doc / "absolute-out.md").write_text(f"![x]({elsewhere / 'p.png'})\n", encoding="utf-8")
    # a Markdown file reached through a link: its images are looked for beside the real file
    (elsewhere / "real.md").write_text("ก\n\n![x](p.png)\n", encoding="utf-8")
    (doc / "via-link.md").symlink_to(elsewhere / "real.md")
    (doc / "outside.md").write_text("ก\n\n![x](../elsewhere/p.png)\n", encoding="utf-8")
    (doc / "link.md").write_text("![x](link.png)\n", encoding="utf-8")
    (doc / "link.png").symlink_to(elsewhere / "p.png")
    (doc / "loop.md").write_text("![x](loop.png)\n", encoding="utf-8")
    (doc / "loop.png").symlink_to(doc / "loop.png")
    (doc / "html.md").write_text("ก <span>x</span>\n", encoding="utf-8")
    # more warnings of one kind than are listed: the line printed holds the count, where both put it
    (doc / "many.md").write_text("".join("$x_{%d}$\n\n" % k for k in range(25)) + "ก[^1]\n\n[^1]: ![](pixel.png)\n", encoding="utf-8")
    (doc / "deep.md").write_text(">" * 1000 + " ก\n", encoding="utf-8")  # once a Python traceback
    (doc / "latin1.md").write_bytes("caf\xe9".encode("latin-1"))
    (doc / "dir.md").mkdir()
    (doc / "unreadable.png").write_bytes(parity.PNG)
    (doc / "unreadable.png").chmod(0)
    (doc / "perm.md").write_text("![x](unreadable.png)\n", encoding="utf-8")
    (tmp / "not-a-zip.docx").write_bytes(b"not a zip")
    with open(tmp / "huge.docx", "wb") as f:  # sparse: one byte past the cap costs no disk
        f.truncate(64 * 1024 * 1024 + 1)
    for f in ("sample-default.docx", "sample-all-flags.docx"):
        shutil.copy(parity.GOLDEN / f, tmp / f)
    shutil.copy(parity.FIXTURES / "legacy-python-docx-default.docx", tmp / "legacy.docx")
    # a package whose only fault is the order of a run's properties: a revision's record first
    import zipfile as _zipfile
    with _zipfile.ZipFile(parity.GOLDEN / "sample-default.docx") as _z:
        _parts = {n: _z.read(n) for n in _z.namelist()}
    _before = _parts["word/document.xml"]
    _parts["word/document.xml"] = _before.replace(
        b'<w:rPr><w:b/><w:bCs/><w:cs/></w:rPr>',
        b'<w:rPr><w:rPrChange w:id="1" w:author="a" w:date="2026-01-01T00:00:00Z"><w:rPr/></w:rPrChange><w:b/><w:bCs/><w:cs/></w:rPr>', 1)
    assert _parts["word/document.xml"] != _before
    from thai_docx import package as _package
    (tmp / "out-of-order.docx").write_bytes(_package.pack(list(_parts.items())))
    # a package whose only fault is a <w:noProof> that looks empty and holds a no-break space
    _parts["word/document.xml"] = _before.replace(b"<w:b/><w:bCs/><w:cs/>", "<w:noProof>\u00a0</w:noProof><w:b/><w:bCs/><w:cs/>".encode(), 1)
    assert _parts["word/document.xml"] != _before
    (tmp / "not-empty.docx").write_bytes(_package.pack(list(_parts.items())))
    shutil.copytree(parity.FIXTURES / "thesis", tmp / "thesis")
    # profiles a run can read: one in the project, one written by hand, one refused (ADR 0024)
    project = tmp / ".thai-docx" / "profiles"
    project.mkdir(parents=True)
    (project / "report.json").write_text(
        '{\n  "id": "report",\n  "schema": 1,\n  "settings": {\n    "align": "thai",\n    "line_spacing": 1.5,\n'
        '    "margins": [\n      1.0,\n      1.0,\n      1.0,\n      1.5\n    ],\n    "page_numbers": "bottom-center",\n'
        '    "size": 15,\n    "thai_digits": true\n  },\n  "title": {\n    "th": "รายงาน",\n    "en": "Report"\n  }\n}\n',
        encoding="utf-8")
    (tmp / "loose.json").write_text('{"schema": 1, "settings": {"size": 14}}\n', encoding="utf-8")
    shutil.copy(tmp / "loose.json", tmp / "loose.txt")  # no id in it: named by its file, whose extension is not `.json`
    shutil.copy(tmp / "loose.json", tmp / "doc" / "LOOSE.JSON")
    (tmp / "bad-key.json").write_text('{"schema": 1, "settings": {"font_size": 14}}\n', encoding="utf-8")
    (tmp / "bad-value.json").write_text('{"schema": 1, "settings": {"size": 500}}\n', encoding="utf-8")
    (tmp / "bad-json.json").write_text("{not json", encoding="utf-8")
    (tmp / "bad-shape.json").write_text('{"schema": 2, "settings": {}}\n', encoding="utf-8")
    (tmp / "sneaky.json").write_text('{"id": "../../escape", "schema": 1, "settings": {"size": 14}}\n', encoding="utf-8")
    (tmp / "big.json").write_text('{"schema": 1, "settings": {}, "version": "' + "x" * 70000 + '"}', encoding="utf-8")
    # a file given that stands at OUT.partial, which a write clears first: refused by both, and still there for the other
    (tmp / "half.docx.partial").write_text("# หัวเรื่อง\n", encoding="utf-8")
    shutil.copy(tmp / "legacy.docx", tmp / "cut.docx.partial")
    shutil.copy(tmp / "loose.json", tmp / "half.json.partial")
    out = "out.docx"
    return [
        ["build", "doc/in.md", out],
        ["build", "doc/in.md", out, "--toc", "--page-numbers", "--hide-spelling-errors", "--align", "thai", "--paper", "letter", "--size", "15",
         "--margins", "1,1,1,1"],
        ["build", "doc/sub/เอกสาร.md", "ผล.docx", "--font=Sarabun"],
        ["build", "doc/outside.md", out],
        ["build", "doc/outside.md", out, "--allow-dir", "elsewhere"],
        ["build", "doc/link.md", out],
        ["build", "doc/link.md", out, "--allow-dir", str(tmp / "elsewhere")],
        ["build", "doc/loop.md", out],
        ["build", "doc/updots.md", out],
        ["build", "doc/updots.md", out, "--allow-dir", "doc/up"],
        ["build", "doc/chain.md", out, "--allow-dir", "elsewhere/"],
        ["build", "doc/absolute.md", out],
        ["build", "doc/absolute-out.md", out],
        ["build", str(tmp / "doc" / "via-link.md"), out],
        ["build", "doc/./sub/../in.md", out, "--allow-dir", "."],
        ["build", "doc/perm.md", out],
        ["build", "doc/html.md", out],
        ["build", "doc/deep.md", out],
        ["build", "doc/many.md", out],
        ["build", "doc/latin1.md", out],
        ["build", "doc/dir.md", out],
        ["build", "doc/missing.md", out],
        ["build", "doc/in.md", "no/such/dir/out.docx"],
        ["build", "doc/in.md", "doc"],
        ["build", "half.docx.partial", "half.docx"],
        ["build", "doc/absolute.md", "doc/pixel.png"],      # the picture it shows, named as its output
        ["build", "doc/in.md", out, "--margins", "1,2"],
        ["build", "doc/in.md", out, "--indent", "0.5", "--align=thai"],
        ["build", "doc/in.md", out, "--indent", "7"],
        ["build", "doc/in.md", out, "--line-spacing", "1.5", "--indent", "0.5"],
        ["build", "doc/in.md", out, "--line-spacing", "4"],
        ["build", "doc/in.md", out, "--page-numbers", "bottom-center"],
        ["build", "doc/in.md", out, "--landscape", "--paper", "letter", "--indent", "0.5"],
        ["build", "doc/in.md", out, "--landscape", "--margins", "3.5,1,3.5,1"],
        ["build", "doc/in.md", out, "--paper", "f14", "--toc"],
        ["build", "doc/in.md", out, "--page-numbers", "bottom-center", "--no-page-number-first"],
        ["build", "doc/in.md", out, "--no-page-number-first"],
        ["build", "doc/in.md", out, "--table-widths", "auto"],
        ["build", "doc/in.md", out, "--table-size", "12.5", "--size", "15"],
        ["build", "doc/in.md", out, "--table-size", "401"],
        ["build", "doc/in.md", out, "--header", "เอกสารลับ", "--footer", "สำนักงาน", "--page-numbers", "--no-page-number-first", "--thai-digits"],
        ["build", "doc/in.md", out, "--header"],
        ["build", "doc/in.md", out, "--chapter-label", "Chapter", "--table-label=Table", "--figure-label", "Fig."],
        ["build", "doc/in.md", out, "--chapter-label", "บท%"],
        ["build", "doc/in.md", out, "--front-page-numbers", "roman"],
        ["build", "doc/in.md", out, "--appendix-numbers", "lower-roman", "--appendix-label", "ผนวก"],
        ["build", "doc/in.md", out, "--table-widths", "Auto"],
        ["build", "doc/in.md", out, "--heading-numbers", "--toc", "--thai-digits"],
        ["build", "doc/in.md", out, "--paper", "f4"],
        ["build", "doc/in.md", out, "--thai-digits", "--page-numbers", "top-center", "--toc"],
        ["build", "doc/in.md", out, "--page-numbers=top-center", "--toc"],
        ["build", "doc/in.md", out, "--page-numbers", "--toc"],
        ["build", "doc/in.md", out, "--page-numbers=bottom"],
        ["build", "doc/in.md", "--page-numbers", "top-center", out],
        ["build", "doc/in.md", out, "--no-repeat-table-header", "--align", "thai"],
        ["build", "doc/in.md"],
        ["build", "doc/in.md", out, "extra"],
        ["build", "doc/in.md", out, "--allow-dir"],
        ["build", "doc/in.md", out, "--font", "Papyrus"],
        ["build"],
        ["check", "sample-default.docx"],
        ["check", "sample-all-flags.docx"],
        ["check", "legacy.docx"],
        ["check", "not-a-zip.docx"],
        ["check", "huge.docx"],
        ["check", "missing.docx"],
        # repair: the same file out of both, or the same refusal (ADR 0037, 0008)
        ["repair", "legacy.docx", "repaired.docx"],
        ["repair", "out-of-order.docx", "ordered.docx"],   # properties in the wrong order
        ["repair", "not-empty.docx", "kept.docx"],         # an element holding a space XML does not name: left, and said
        ["repair", "sample-default.docx", "clean.docx"],   # nothing to repair: nothing written
        ["repair", "not-a-zip.docx", "nope.docx"],
        ["repair", "missing.docx", "nope.docx"],
        ["repair", "legacy.docx"],                          # one path is not two
        ["repair", "legacy.docx", "doc/dir.md"],            # a path that cannot be written: a folder
        ["repair", "cut.docx.partial", "./cut.docx"],
        ["check", "doc"],
        ["check"],
        ["check", "a.docx", "b.docx"],
        [],
        ["convert", "x"],
        # the release oracle's thesis variants, whose goldens are held below
        *(["build", "thesis/thesis.md", out, *flags] for source, flags, *_ in list(oracle_set.VARIANTS.values())[1:]),
        # profiles (ADR 0024): saved, listed, shown, exported, imported, built with
        ["profile"],
        ["profile", "list"],
        ["profile", "show", "report"],
        ["profile", "show", "loose.json"],
        ["profile", "show", "missing"],
        ["profile", "show", "../outside"],
        ["profile", "save", "mine", "--size", "14", "--indent", "0.5", "--header", "ลับ", "--margins", "1,1,1,1"],
        # whole numbers that are floats: Python writes 1.0, and so must the JavaScript
        ["profile", "save", "whole", "--indent", "1", "--line-spacing", "2", "--margins", "1,2,1,2", "--size", "16"],
        ["profile", "save", "mine", "--from", "report", "--toc", "--no-repeat-table-header"],
        ["profile", "save", "mine", "--size", "0"],
        ["profile", "save", "bad name", "--size", "14"],
        ["profile", "export", "report", "shared.json"],
        ["profile", "export", "missing"],
        ["profile", "export", "./half.json.partial", "./half.json"],
        ["profile", "import", "loose.json", "--name", "borrowed"],
        ["profile", "import", "loose.txt"],
        ["profile", "import", "./doc//LOOSE.JSON"],
        ["profile", "import", "./doc//missing.JSON"],
        ["profile", "show", "./loose.txt"],
        ["profile", "export", "./loose.txt"],
        ["build", "doc/in.md", out, "--profile", "./loose.txt"],
        ["profile", "import", "bad-key.json"],
        ["profile", "import", "bad-value.json"],
        ["profile", "import", "bad-json.json"],
        ["profile", "import", "bad-shape.json"],
        ["profile", "show", "big.json"],
        *([["profile", "show", "/dev/zero"]] if os.path.exists("/dev/zero") else []),  # no size: read only to the limit
        ["profile", "import", "loose.json", "--name", "a/b"],
        ["profile", "import", "sneaky.json"],
        ["build", "doc/in.md", out, "--profile", "report"],
        ["build", "doc/in.md", out, "--profile", "report", "--size", "18", "--align", "left"],
        ["build", "doc/in.md", out, "--profile", "loose.json"],
        ["build", "doc/in.md", out, "--profile", "missing"],
        ["build", "doc/in.md", out, "--profile"],
        ["build", "thesis/thesis.md", out, "--chapter-title-on-new-line", "--toc"],
        ["build", "doc/in.md", out, "--chapter-title-on-new-line"],  # a document with no regions: the warning
        # flags whose structure the document lacks share a warning per structure (ADR 0028)
        ["build", "doc/in.md", out, "--chapter-label", "บท", "--appendix-label", "Appendix", "--appendix-numbers", "decimal", "--front-page-numbers",
         "decimal", "--figure-label", "ภาพ"],
        ["build", "doc/sub/เอกสาร.md", out, "--table-widths", "auto", "--no-repeat-table-header", "--table-label", "ตาราง"],
        # grill mode is the user's word (ADR 0029): both read the message the same way
        ["grill", "--said", "thai-docx grill"],
        ["grill", "--said", "ขอ THAI_DOCX\tGRILL หน่อย"],
        ["grill", "--said", "ทำไฟล์ word ให้หน่อย ใส่สารบัญ เลขหน้า บทที่ ตารางที่"],
        ["grill", "--said", ""],
        ["grill", "--said", "ก" * 20050 + " thai-docx grill"],
        ["grill", "--said", "THAİ-DOCX GRILL"],  # a letter no ASCII fold touches: neither mode changes
        ["grill", "--said", "thai docx grill from report"],  # the two words joined by a space
        # a character outside the BMP is one character in both, not two (ADR 0029's cap)
        ["grill", "--said", "\U0001F600" * 10000 + " thai-docx grill"],
        ["grill"],
        ["grill", "--message", "thai-docx grill"],
        # grill from a profile, save as another (ADR 0029), and --default
        ["grill", "--said", "thai-docx grill from report save to report-v1"],
        ["grill", "--said", "ขอ thai-docx grill จาก report เฉพาะ toc,2,page-numbers"],
        ["grill", "--said", "THAI_DOCX GRILL บันทึกเป็นv2 only 9"],
        ["grill", "--said", "thai-docx grill from ./.thai-docx//profiles/report.json"],
        ["grill", "--said", "thai-docx grill from missing"],
        ["grill", "--said", "thai-docx grill save to ../x"],
        ["grill", "--said", "thai-docx grill only margins"],
        ["grill", "--said", "thai-docx grill from report from report"],
        # the profile the skill ships holds a setting that needs another: a no to page numbers takes both back (E-01)
        ["grill", "--said", "thai-docx grill from thesis"],
        ["build", "doc/in.md", out, "--profile", "thesis", "--default", "page_numbers,page_number_on_first"],
        ["profile", "show", "./.thai-docx//profiles/./report.json"],
        ["profile", "save", "mine", "--from", "report", "--default", "thai_digits,page_numbers", "--default=size", "--toc"],
        ["build", "doc/in.md", out, "--profile", "report", "--default", "align,line_spacing"],
        ["build", "doc/in.md", out, "--profile", "report", "--default", "bogus"],
        ["build", "doc/in.md", out, "--default"],
    ]


# every file a scenario may leave beside its input: compared, and gone before the next run
LEFT = ("out.docx", "ผล.docx", "shared.json", "repaired.docx", "ordered.docx")


def _run(cmd: list[str], args: list[str], cwd: pathlib.Path) -> tuple:
    for leftover in LEFT:
        (cwd / leftover).unlink(missing_ok=True)
    before = set(os.listdir(cwd))
    # both implementations start each run from the same home: profiles saved or imported
    # by one must not be there for the other (ADR 0024)
    shutil.rmtree(cwd / "home", ignore_errors=True)
    env = {**os.environ, "HOME": str(cwd / "home"), "USERPROFILE": str(cwd / "home")}
    # a bounded wait: a path walk that never ends must fail this test, not hang the job
    done = subprocess.run(cmd + args, cwd=cwd, capture_output=True, timeout=60, env=env)
    left = set(os.listdir(cwd)) - before - {"home"}
    assert left <= set(LEFT), f"{args}: a file no comparison reads: {sorted(left - set(LEFT))}"
    written = {name: (cwd / name).read_bytes() for name in sorted(left)}
    home = cwd / "home" / ".thai-docx" / "profiles"
    written.update({"home/" + p.name: p.read_bytes() for p in sorted(home.glob("*.json"))} if home.is_dir() else {})
    return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8"), written


def test_text_in_a_profile_is_the_value_of_its_own_setting_or_refused_and_never_a_flag(tmp_path, monkeypatch):
    """ADR 0028: a profile holds settings and never `--allow-dir`. Its values are written as flags
    and read by the build's own parser, so text that begins with `--` is put in every setting of
    the registry, one to a profile, and each profile is shown, imported, saved from and built with
    in both. The setting refuses the text in its own words, or takes it as its text and no more:
    no other setting moves, and a picture outside the Markdown's folder stays outside."""
    from thai_docx import settings as st

    home, project = tmp_path / "home", tmp_path / "project"
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "elsewhere" / "p.png").write_bytes(parity.PNG)
    (project / "given").mkdir(parents=True)
    (project / "in.md").write_text("ก\n\n![ภาพ](../elsewhere/p.png)\n", encoding="utf-8")
    monkeypatch.chdir(project)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    cases, runs = [], []
    for s in st.SETTINGS:
        # and text that begins with none, where a flag's value may be left out: refused in the same words
        bare = ("-x", "in.md", "", *(v.upper() for v in s["read"][1])) if s.get("read", ("",))[0] == "position" else ()
        for text in ("--allow-dir=../elsewhere", "--allow-dir", "--toc", "--font=Arial", s["flag"], "--help", "--", *bare):
            name = f"given/{len(cases)}.json"
            (project / name).write_text(json.dumps({"schema": 1, "settings": {s["key"]: text}}), encoding="utf-8")
            runs += [["profile", "show", name], ["profile", "import", name, "--name", f"imported-{len(cases)}"],
                     ["profile", "save", f"saved-{len(cases)}", "--from", name], ["build", "in.md", "out.docx", "--profile", name]]
            cases.append((name, s, text))

    def answers(cli) -> tuple[list, dict]:
        shutil.rmtree(home, ignore_errors=True)  # what one saves is not there for the other
        said = cli(runs)
        assert not (project / "out.docx").exists(), "a picture from outside the Markdown's folder is in a document"
        return said, {p.name: p.read_bytes() for p in (home / ".thai-docx" / "profiles").iterdir()}

    (py, written), (js, too) = answers(parity.py_cli), answers(lambda r: parity.run_js({"op": "cli", "runs": r}, cwd=project, env=dict(os.environ)))
    _same(py, js, runs)
    assert written == too
    defaults, taken = parity.plain(st.settings_json(st.DEFAULTS)), []
    for i, (name, s, text) in enumerate(cases):
        four = [(code, json.loads(printed)) for code, printed in js[4 * i:4 * i + 4]]
        if s.get("read", ("",))[0] != "text":
            own = {"choice": s["flag"] + " takes " + s.get("takes", ""), "position": s["flag"] + " takes " + s.get("takes", ""),
                   "numbers": f'"{s["key"]}" takes a list of numbers'}.get(
                       s.get("read", ("",))[0], f'"{s["key"]}" takes ' + ("a number" if "read" in s else "true or false"))
            assert four == [(2, {"ok": False, "error": name + ": " + own})] * 4, (s["key"], text, four)
            continue
        taken.append(s["key"])
        (shown, show), (_, imported), (_, saved), (built, build) = four
        assert (shown, built) == (0, 2) and build["error"].startswith("image '../elsewhere/p.png' lies outside"), (s["key"], text, four)
        assert show["settings"] == imported["settings"] == saved["settings"] == {s["key"]: text}
        assert show["resolved"] == build["settings"] == {**defaults, s["report"][0]: text}, (s["key"], text)
    assert sorted(set(taken)) == ["appendix_label", "chapter_label", "figure_label", "font", "footer", "header", "table_label"]


def test_a_writer_defect_is_refused_the_same_way(tmp_path):
    """The one road to exit 1 from build: the writer breaks a cause and its own check
    refuses the package. No input reaches it, so the same defect is planted in both."""
    python_cs = 'CS = "<w:cs/>"'
    js_cs = 'const CS = "<w:cs/>";'
    assert python_cs in (ROOT / "skills/thai-docx/scripts/thai_docx/writer.py").read_text(encoding="utf-8")
    source = BUNDLE.read_text(encoding="utf-8")
    assert source.count(js_cs) == 1
    broken = tmp_path / "broken.cjs"
    # a run of Thai loses <w:cs/>, which is cause 2's fix and finding 2 (ADR 0039)
    broken.write_text(source.replace(js_cs, 'const CS = "";'), encoding="utf-8")
    (tmp_path / "in.md").write_text("ก\n", encoding="utf-8")
    planted = ("import sys; sys.path.insert(0, sys.argv[1]); from thai_docx import writer, __main__; "
               'writer.CS = ""; sys.exit(__main__.main(sys.argv[2:]))')
    args = ["build", "in.md", "out.docx"]
    py = _run([sys.executable, "-c", planted, str(ROOT / "skills/thai-docx/scripts")], args, tmp_path)
    js = _run(["node", str(broken)], args, tmp_path)
    assert py[0] == 1 and '"code": "2"' in py[1] and py[3] == {}, py[:2]
    assert py == js, f"\n python: {py[:3]}\n     js: {js[:3]}"


def test_an_answer_with_no_file_written_gives_no_hash_or_size_of_one(tmp_path):
    """`sha256` and `bytes` are the written file's, and they were in the answer before the build knew
    whether it would write one: a package its own check refused (exit 1) and one too large for a
    .docx (exit 2) came with the hash and the size of a file that is nowhere. No input reaches the
    first road, and only a vast one the second, so each is planted in both implementations."""
    (tmp_path / "in.md").write_text("ก\n", encoding="utf-8")
    source, broken = BUNDLE.read_text(encoding="utf-8"), tmp_path / "broken.cjs"
    for module, name, value, was, code in (("writer", "CS", '""', '"<w:cs/>"', 1), ("check", "MAX_TOTAL", "1000", "64 * 1024 * 1024", 2)):
        line = "const " + name + " = "
        assert source.count(line + was + ";") == 1, name
        broken.write_text(source.replace(line + was + ";", line + value + ";"), encoding="utf-8")
        planted = (f"import sys; sys.path.insert(0, sys.argv[1]); from thai_docx import {module}, __main__; "
                   f"{module}.{name} = {value}; sys.exit(__main__.main(sys.argv[2:]))")
        args = ["build", "in.md", "out.docx"]
        py = _run([sys.executable, "-c", planted, str(ROOT / "skills/thai-docx/scripts")], args, tmp_path)
        js = _run(["node", str(broken)], args, tmp_path)
        assert py == js and (py[0], py[3]) == (code, {}), f"\n python: {py[:3]}\n     js: {js[:3]}"
        answer = json.loads(py[1])
        assert answer["ok"] is False and answer["counts"]["paragraphs"] == 1, answer
        assert "sha256" not in answer and "bytes" not in answer, answer


def test_the_findings_of_a_build_its_own_check_stopped_are_listed_to_twenty(tmp_path):
    """ADR 0040 §8: twenty findings of a code are listed and the rest counted. `check` does so; the
    build printed each of them, and a defect in the writer is one for every run it writes: 20,000
    paragraphs, an answer of 2 MB. The line is compared as it is printed."""
    line = 'const CS = "<w:cs/>";'
    source, broken = BUNDLE.read_text(encoding="utf-8"), tmp_path / "broken.cjs"
    assert source.count(line) == 1
    broken.write_text(source.replace(line, 'const CS = "";'), encoding="utf-8")
    planted = ("import sys; sys.path.insert(0, sys.argv[1]); from thai_docx import writer, __main__; "
               'writer.CS = ""; sys.exit(__main__.main(sys.argv[2:]))')
    args = ["build", "in.md", "out.docx"]
    for n, omitted in ((20, None), (25, [{"code": "2", "count": 5}])):
        (tmp_path / "in.md").write_text("ก\n\n" * n, encoding="utf-8")
        py = _run([sys.executable, "-c", planted, str(ROOT / "skills/thai-docx/scripts")], args, tmp_path)
        js = _run(["node", str(broken)], args, tmp_path)
        assert py == js and (py[0], py[3]) == (1, {}), f"\n python: {py[:3]}\n     js: {js[:3]}"
        answer = json.loads(py[1])
        assert [f["code"] for f in answer["findings"]] == ["2"] * 20 and answer.get("findings_omitted") == omitted, answer


def test_command_line_is_the_same(tmp_path):
    if os.geteuid() == 0:
        pytest.skip("running as root: an unreadable file is readable")
    runs = []
    for args in _scenarios(tmp_path):
        py, js = _run(PY_CLI, args, tmp_path), _run(JS_CLI, args, tmp_path)
        assert py[2] == "", f"{args}: python wrote to stderr: {py[2][-800:]}"
        assert py == js, f"{args}:\n python: {py[:3]}\n     js: {js[:3]}"
        runs.append((args, py))
    # a repair that says it wrote a file left one, and one with nothing to repair left none
    repaired = [(a[2], code, written) for a, (code, _out, _err, written) in runs if a[:1] == ["repair"] and len(a) == 3]
    assert [name for name, _, written in repaired if written] == ["repaired.docx", "ordered.docx"]
    assert all(list(written) == [name] for name, _, written in repaired if written)
    assert [code for name, code, _ in repaired if name == "doc/dir.md"] == [2]
    codes = {tuple(a[:1]) + (code,) for a, (code, *_rest) in runs}
    assert {("build", 0), ("build", 2), ("check", 0), ("check", 1), ("check", 2)} <= codes  # build exits 1 only on a writer defect
    default = next(r for a, r in runs if a == ["build", "doc/in.md", "out.docx"])
    assert default[3]["out.docx"] == (parity.GOLDEN / "sample-default.docx").read_bytes()
    all_flags = runs[1][1]
    assert all_flags[3]["out.docx"] == (parity.GOLDEN / "sample-all-flags.docx").read_bytes()
    thesis = [(a, r) for a, r in runs if a[:2] == ["build", "thesis/thesis.md"]]
    # thesis has one more run
    for (args, run), (_source, _flags, golden, *_) in zip(thesis, list(oracle_set.VARIANTS.values())[1:], strict=False):
        assert run[0] == 0 and run[3]["out.docx"] == (parity.GOLDEN / f"{golden}.docx").read_bytes(), args
    assert len(thesis) == 6  # the five golden variants, then --chapter-title-on-new-line
    assert thesis[5][1][3]["out.docx"] not in [(parity.GOLDEN / f"{g}.docx").read_bytes()
                                               for _s, _f, g, *_ in oracle_set.VARIANTS.values()]


def test_every_set_of_answers_to_the_interview_is_a_command_both_take(tmp_path, monkeypatch):
    """ADR 0029 in both implementations (E-01, outside review, 2026-12-25): each is asked the questions
    from every start tests/test_grill.py sweeps, and every set of answers its own args make is
    handed to its own `build`. The Markdown file named is not there, so the command judges the
    arguments, reports the settings it would build with and builds nothing: each answer is
    "cannot read", never a refusal of the arguments, and its settings are the answers'."""
    from test_grill import STARTS, answer_sets
    from thai_docx import profiles as pf
    from thai_docx import settings as st

    home = tmp_path / "home"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    def js_cli(runs):
        return parity.run_js({"op": "cli", "runs": runs}, cwd=tmp_path, env=dict(os.environ))

    for start, made_from, _no_page_numbers in STARTS:
        base = ["--profile", start] if start else []
        first = ([["profile", "save", start, *made_from]] if made_from else []) + [
            ["grill", "--said", "thai-docx grill" + (" from " + start if start else "")]]
        ran = []
        for cli in (parity.py_cli, js_cli):
            shutil.rmtree(home, ignore_errors=True)  # what one saves is not there for the other
            asked = cli(first)
            now = st.parse_args(pf.expand(base + ["in.md", "out.docx"])[0])[0]
            sets = list(answer_sets(json.loads(asked[-1][1]), now))
            runs = [["build", "nothing.md", "out.docx", *base, *args] for args, _held in sets]
            ran.append((first + runs, asked + cli(runs), [held for _args, held in sets]))
        (inputs, py, held), (_inputs, js, _held) = ran
        _same(py, js, inputs)
        assert len(held) >= 1296
        for argv, (code, printed), want in zip(inputs[len(first):], js[len(first):], held, strict=True):
            answer = json.loads(printed)
            assert code == 2 and answer["error"] == "cannot read nothing.md: No such file or directory", (argv, answer["error"])
            assert answer["settings"] == parity.plain(st.settings_json(want)), argv
