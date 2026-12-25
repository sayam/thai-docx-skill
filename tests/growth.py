# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""How the time a reading takes grows with its input, in both implementations.

A limit on a file's size does not hold what a small one can ask for: three kilobytes that are
read again from every element, or every character, take minutes. A ceiling in seconds does not
hold it either, on a machine slower than the one it was set on, or busier. So one input is read
at a size and at four times that size, and the larger may take eight times as long with a
quarter of a second to spare: in proportion to the input it takes four times as long, and read
again from every place in it, sixteen. The time is the processor's, spent on the reading alone:
not the clock's, which other work on the machine makes longer, nor what a language takes to start.
"""

from __future__ import annotations

import base64
import io
import json
import pathlib
import subprocess
import time

from thai_docx import build as build_mod
from thai_docx import check as check_mod
from thai_docx import markdown as md

BUNDLE = pathlib.Path(__file__).resolve().parent.parent / "skills" / "thai-docx" / "scripts" / "thai_docx.js"
PYTHON = {"check": lambda package: check_mod.check(io.BytesIO(package)), "parse": md.parse,
          "build": lambda text: build_mod.build_text(text, dict(build_mod.DEFAULTS), None),
          "build --thai-language": lambda text: build_mod.build_text(text, dict(build_mod.DEFAULTS, thai_language=True), None)}
JAVASCRIPT = """
const api = require(process.argv[1]);
const { op, inputs } = JSON.parse(require("fs").readFileSync(0, "utf8"));
const read = { check: (b64) => { const b = new Uint8Array(Buffer.from(b64, "base64")); return () => api.checkDocument(b); },
  parse: (text) => () => api.parseMarkdown(text),
  build: (text) => () => api.buildDocument(text, op.split(" ").slice(1), {}) }[op.split(" ")[0]];
process.stdout.write(JSON.stringify(inputs.map(([input, turns]) => {
  const once = read(input);
  let best = Infinity;
  for (let i = 0; i < turns; i++) {
    const began = process.cpuUsage();
    once();
    const spent = process.cpuUsage(began);
    best = Math.min(best, (spent.user + spent.system) / 1e6);
  }
  return best;
})));
"""


def _python(op: str, given, turns: int) -> float:
    best = float("inf")
    for _ in range(turns):
        began = time.process_time()
        PYTHON[op](given)
        best = min(best, time.process_time() - began)
    return best


def _javascript(op: str, inputs: list[tuple]) -> list[float]:
    request = json.dumps({"op": op, "inputs": [[base64.b64encode(g).decode() if op == "check" else g, turns] for g, turns in inputs]})
    done = subprocess.run(["node", "-e", JAVASCRIPT, str(BUNDLE)], input=request, capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def seconds(op: str, inputs: list[tuple]):
    """(implementation, the processor's seconds each of `inputs` takes it), one implementation after
    the other. An input is a package `check` reads, or a text `parse` or `build` reads, and how many
    times it is read: its best time is taken, because one slow turn is not the reading."""
    yield "python", [_python(op, *given) for given in inputs]
    yield "javascript", _javascript(op, inputs)


def in_proportion(op: str, make, n: int, what: str = "", javascript: int | None = None) -> None:
    """`make(n)` and `make(4 * n)` take each implementation a time in proportion to their size.
    `javascript` is the size for the JavaScript where it needs a larger one for a spot to show."""
    for runtime, size in (("python", n), ("javascript", javascript or n)):
        inputs = [(make(size), 3), (make(4 * size), 1)]
        small, large = [_python(op, *given) for given in inputs] if runtime == "python" else _javascript(op, inputs)
        assert large < 8 * small + 0.25, (what, runtime, size, small, large)


def python_in_proportion(read, make, n: int, what: str) -> None:
    """in_proportion for one step of the Python by itself, which its other steps would hide: `read`
    of what `make` makes at a size and at four times that size."""
    def spent(size: int) -> float:
        given = make(size)
        began = time.process_time()
        read(given)
        return time.process_time() - began
    small, large = min(spent(n) for _ in range(3)), spent(4 * n)
    assert large < 8 * small + 0.25, (what, n, small, large)
