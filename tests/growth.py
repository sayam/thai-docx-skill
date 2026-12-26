# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""How the time a reading takes grows with its input, in both implementations.

A limit on a file's size does not hold what a small one can ask for: three kilobytes that are
read again from every element, or every character, take minutes. A ceiling in seconds does not
hold it either, on a machine slower than the one it was set on, or busier. So one input is read
at a size and at four times that size: in proportion to the input the larger takes four times as
long, and read again from every place in it, sixteen. What is neither, on a machine fast enough to
be done with both in a moment, is read again at twice the size. The time is the processor's, spent on
the reading alone: not the clock's, which other work on the machine makes longer, nor what a
language takes to start.
"""

from __future__ import annotations

import base64
import concurrent.futures
import gc
import io
import json
import math
import pathlib
import subprocess
import sys
import tempfile
import time

from thai_docx import build as build_mod
from thai_docx import check as check_mod
from thai_docx import markdown as md
from thai_docx import repair as repair_mod

BUNDLE = pathlib.Path(__file__).resolve().parent.parent / "skills" / "thai-docx" / "scripts" / "thai_docx.js"


def _repair(package: bytes) -> None:
    with tempfile.TemporaryDirectory() as at:
        given, out = pathlib.Path(at, "in.docx"), pathlib.Path(at, "out.docx")
        given.write_bytes(package)
        assert repair_mod.repair(str(given), str(out))["ok"]


PYTHON = {"check": lambda package: check_mod.check(io.BytesIO(package)), "parse": md.parse,
          "repair": _repair,
          "build": lambda text: build_mod.build_text(text, dict(build_mod.DEFAULTS), None),
          "build --thai-language": lambda text: build_mod.build_text(text, dict(build_mod.DEFAULTS, thai_language=True), None)}
JAVASCRIPT = """
const api = require(process.argv[1]);
const fs = require("fs");
const { op, inputs } = JSON.parse(fs.readFileSync(0, "utf8"));
const say = process.stdout.write.bind(process.stdout);
let answer;
process.stdout.write = (text) => { answer = text; return true; }; // a command prints its answer; what this prints is the times
const read = { check: (b64) => { const b = new Uint8Array(Buffer.from(b64, "base64")); return () => api.checkDocument(b); },
  repair: (b64) => { fs.writeFileSync("in" + b64.length, Buffer.from(b64, "base64")); return () => {
    fs.rmSync("out", { force: true });
    api.cliMain(["repair", "in" + b64.length, "out"]);
    if (!JSON.parse(answer).ok) throw new Error(answer); }; },
  parse: (text) => () => api.parseMarkdown(text),
  build: (text) => () => api.buildDocument(text, op.split(" ").slice(1), {}) }[op.split(" ")[0]];
const each = inputs.map(([input, turns]) => ({ once: read(input), turns, best: Infinity }));
// the inputs take turns: Node makes code fast only after it has run for long, and the best time of
// each is then of the same fast code, where one read before it would hide how much longer the other takes
for (let i = 0; each.some((one) => i < one.turns); i++) {
  for (const one of each) {
    if (i >= one.turns) continue;
    const began = process.cpuUsage();
    one.once();
    const spent = process.cpuUsage(began);
    one.best = Math.min(one.best, (spent.user + spent.system) / 1e6);
  }
}
say(JSON.stringify(each.map((one) => one.best)));
"""


def _spent(read, given) -> float:
    """The processor's seconds of `read(given)`, in a thread of its own that nothing follows. Coverage
    follows each line of the thread it runs in, and Python 3.11, followed, copies the whole of a string
    for each piece added to it: a reading in proportion to its text then took the square of it. Nor is
    anything cleared meanwhile: what other tests left to be looked over can take longer than a reading."""
    def timed() -> float:
        sys.settrace(None)  # this thread's alone: what follows the test itself is as it was
        began = time.thread_time()
        read(given)
        return time.thread_time() - began
    gc.disable()
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as alone:
            return alone.submit(timed).result()
    finally:
        gc.enable()


def _python(read, inputs: list[tuple]) -> list[float]:
    """The best time of each of `inputs`, what makes it and how many times it is read. They take turns, as
    in the JavaScript: a machine slow for a while is slow for each, not for all the turns of the smaller,
    which would hide how much longer the larger takes. It is made for each turn: a reading may use it up."""
    best = [math.inf] * len(inputs)
    for turn in range(max(turns for _, turns in inputs)):
        for at, (make, turns) in enumerate(inputs):
            if turn < turns:
                best[at] = min(best[at], _spent(read, make()))
    return best


def _javascript(op: str, inputs: list[tuple]) -> list[float]:
    request = json.dumps({"op": op, "inputs": [[base64.b64encode(g).decode() if isinstance(g, bytes) else g, turns] for g, turns in inputs]})
    # one thread: the time is the whole process's, and what Node clears and compiles beside the reading is not the reading
    with tempfile.TemporaryDirectory() as at:
        done = subprocess.run(["node", "--single-threaded", "-e", JAVASCRIPT, str(BUNDLE)], input=request, capture_output=True, text=True,
                              timeout=600, cwd=at)
    assert done.returncode == 0, done.stderr[-2000:]
    return json.loads(done.stdout)


def seconds(op: str, inputs: list[tuple]):
    """(implementation, the processor's seconds each of `inputs` takes it), one implementation after
    the other. An input is a package `check` or `repair` reads, or a text `parse` or `build` reads, and how many
    times it is read: its best time is taken, because one slow turn is not the reading."""
    yield "python", _python(PYTHON[op], [(lambda given=given: given, turns) for given, turns in inputs])
    yield "javascript", _javascript(op, inputs)


def _told(spent, size: int, *what: str) -> None:
    """`spent(size)`, the seconds a size and four times it take, are in proportion to the size. Under
    six times as long is; eight times, with a quarter of a second to spare for what else the machine
    did, is not. Between them nothing is told yet, and twice the size is asked: that quarter alone let
    a reading by the square pass on a machine that took less than it for the larger (2026-12-26)."""
    for size in [size * 2 ** i for i in range(6)]:
        small, large = spent(size)
        assert large < 8 * small + 0.25, (*what, size, small, large)
        if large < 6 * small:
            return
    raise AssertionError((*what, size, small, large, "not told apart"))


def in_proportion(op: str, make, n: int, what: str = "", javascript: int | None = None) -> None:
    """`make(n)` and `make(4 * n)` take each implementation a time in proportion to their size.
    `javascript` is the size for the JavaScript where it needs a larger one for a spot to show."""
    python_in_proportion(PYTHON[op], make, n, what, "python")
    javascript_in_proportion(op, make, javascript or n, what)


def javascript_in_proportion(op: str, make, n: int, what: str = "") -> None:
    """in_proportion for the JavaScript by itself, where the Python is asked of a step of its own."""
    _told(lambda size: _javascript(op, [(make(size), 3), (make(4 * size), 2)]), n, what, "javascript")


def python_in_proportion(read, make, n: int, *what: str) -> None:
    """in_proportion for one step of the Python by itself, which its other steps would hide: `read`
    of what `make` makes at a size and at four times that size."""
    _told(lambda size: _python(read, [(lambda: make(size), 3), (lambda: make(4 * size), 2)]), n, *what)
