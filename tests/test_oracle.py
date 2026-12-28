# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""The parser held to two reference implementations over generated documents
(ADR 0015): commonmark.js on CommonMark-only text, cmark-gfm on GFM text.

Every document is generated from a fixed seed, so a failure names a seed that
reproduces it. A mismatch passes only when known_divergence() names it. A
refusal passes in the first corpus only when the reference shows the raw HTML
the build refuses, and in the second only as one of the refusals counted here.
The large campaigns behind these samples are recorded in docs/evidence/.
"""

from __future__ import annotations

import collections
import os
import re
import shutil

import pytest

import oracle
from test_markdown import AROUND_A_REFERENCE, MARKED_LABELS
from thai_docx import markdown as md

CORE_DOCS = 1500
GFM_DOCS = 1500


def _need_node():
    if shutil.which("node") and (oracle.CM_CANON.parent / "node_modules" / "commonmark").exists():
        return
    if os.environ.get("CI"):
        pytest.fail("Node.js and `npm ci` in tests/js are required in CI")
    pytest.skip("Node.js or tests/js/node_modules missing (run `npm ci` in tests/js)")


def test_core_dialect_matches_commonmark_js():
    _need_node()
    texts = [oracle.generate_core(seed) for seed in range(CORE_DOCS)]
    refs = oracle.cm_canon_many(texts)
    unexplained, unjustified = [], []
    for seed, (text, ref) in enumerate(zip(texts, refs, strict=True)):
        assert not isinstance(ref, dict), f"seed {seed}: commonmark.js failed: {ref}"
        try:
            doc = md.parse(text)
        except md.Unsupported:
            if not any(entry[0] == "html_block" for entry in ref) and "html" not in repr(ref):
                unjustified.append(seed)
            continue
        if oracle.ours_canon(doc, core=True) != ref:
            unexplained.append(seed)
    assert unjustified == [], f"refused documents the reference read without raw HTML: seeds {unjustified[:10]}"
    assert unexplained == [], f"differs from commonmark.js: seeds {unexplained[:10]}"


# what the build refuses of the second corpus, by its reason: a document refused for another reason, or
# one more or fewer for these, is a change of what the build takes, and is made here as well
GFM_REFUSED = {
    "footnote [^…] refers to footnote [^…] in its own text": 45,
    "footnote [^…] is defined twice": 1,
    "table row has 3 cells": 1,
}


def test_gfm_dialect_matches_cmark_gfm():
    oracle.gfm_task_presence_only[0] = True
    try:
        unexplained, refused = [], collections.Counter()
        for seed in range(GFM_DOCS):
            text = oracle.generate_gfm(seed)
            try:
                doc = md.parse(text)
            except md.Unsupported as exc:
                refused[re.sub(r"\[\^[^\]]*\]", "[^…]", exc.what.split(";")[0])] += 1
                continue
            ours, ref = oracle.ours_canon(doc), oracle.gfm_canon(text)
            if ours != ref and oracle.known_divergence(text, ours, ref) is None:
                unexplained.append(seed)
        assert unexplained == [], f"differs from cmark-gfm outside the named divergences: seeds {unexplained[:10]}"
        assert refused == GFM_REFUSED
    finally:
        oracle.gfm_task_presence_only[0] = False


def test_a_number_written_with_leading_zeros_is_read_as_commonmark_js_reads_it():
    """The generated corpus numbers its lists `1.`, `2.`, `3)` and `10.`, so no seed puts a
    leading zero under a line of text, where commonmark.js compares the number with 1 and this
    parser compared its digits with "1". The cases are put to the reference here: under a
    paragraph at the top level, in a quotation and in a list item, and where no paragraph is
    interrupted at all."""
    _need_node()
    texts = ["a\n01. b", "a\n001) b\n", "a\n000000001. b", "a\n1. b", "a\n02. b", "a\n10. b", "a\n0. b", "a\n00) b", "a\n011. b",
             "> a\n> 01. b", "> a\n01. b", "- a\n  01. b", "- a\n  02. b", "a\n   01. b\n   02. c", "01. a\n02. b", "a\n\n02. b",
             "# a\n01. b", "a\n01.", "a\n01.b", "ก\n01. ข\nค"]
    refs = oracle.cm_canon_many(texts)
    for text, ref in zip(texts, refs, strict=True):
        assert not isinstance(ref, dict), f"{text!r}: commonmark.js failed: {ref}"
        assert oracle.ours_canon(md.parse(text), core=True) == ref, text


def test_a_link_label_is_as_long_as_the_markdown_page_says_to_each_reader():
    """CommonMark gives a link's label 999 characters, and a character is a code point. This parser
    counts so; commonmark.js counts UTF-16 units and cmark-gfm, which is GitHub's, bytes. The three
    part on a label nobody types by accident, so the page declares it with the other differences. The
    longest label each still reads as a link is held here, and one letter more is text."""
    page = " ".join((oracle.CM_CANON.parents[2] / "skills" / "thai-docx" / "references" / "markdown.md").read_text(encoding="utf-8").split())
    assert ("A link's label may hold 999 characters, as CommonMark says; GitHub counts its bytes, three to a Thai letter,"
            " and commonmark.js an emoji as two.") in page
    _need_node()
    for letter, ours, commonmark_js, github in (("ก", 999, 999, 333), ("😀", 999, 499, 250)):
        def paragraphs(read, longest, letter=letter):
            return [len(read(f"[{letter * n}]\n\n[{letter * n}]: /u\n")) for n in (longest, longest + 1)]

        assert paragraphs(lambda text: oracle.ours_canon(md.parse(text), core=True), ours) == [1, 2], letter
        assert paragraphs(lambda text: oracle.cm_canon_many([text])[0], commonmark_js) == [1, 2], letter
        assert paragraphs(oracle.gfm_canon, github) == [1, 2], letter


def test_a_footnote_whose_label_holds_marks_is_read_as_github_reads_it():
    """The generated corpus labels its footnotes with letters and digits, so labels with pairs of
    marks in them are put to cmark-gfm here, in every place a reference may stand."""
    for around in AROUND_A_REFERENCE:
        for label in MARKED_LABELS:
            text = around.format(label) + "\n\n[^" + label + "]: ง\n"
            assert oracle.ours_canon(md.parse(text)) == oracle.gfm_canon(text), text


@pytest.mark.parametrize("text,checked", [("- [ ] a", False), ("- [x] a", True), ("- [X] a", True), ("- [ ] a [x]", False)])
def test_task_checked_state(text, checked):
    # cmark-gfm marks "- [ ] a [x]" checked; the oracle compares presence only, so
    # the checked state is held here
    assert md.parse(text).blocks[0]["items"][0][0]["inlines"][0] == {"t": "task", "checked": checked}


def test_the_core_corpus_holds_no_table():
    """C-01 (the review of 0.3.0): the core corpus is CommonMark only, yet a line like `  -:` after
    a paragraph is a GFM table's delimiter row — which this parser reads, as cmark-gfm does, and
    commonmark.js does not; a campaign of 150,000 seeds stopped on four such. The corpus draws again
    where it would make one."""
    _need_node()
    for seed in (49361,) + tuple(range(200)):
        assert not oracle.DELIMITER_ROW.search(oracle.generate_core(seed)), seed
    text = oracle.generate_core(49361)
    assert oracle.ours_canon(md.parse(text), core=True) == oracle.cm_canon_many([text])[0], text
