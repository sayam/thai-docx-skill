# 0044 — A name in XML is judged by the table, whichever expat reads

- Status: accepted
- Decided: 2026-12-26
- Amends: [0017](0017-files-read-by-stated-rules.md) *XML parts*, which read *"The JavaScript reader
  accepts exactly what expat, reading with namespaces, accepts"*, and measured the table of name
  characters again from the expat of every test run.

## Where it came from

0017 held the JavaScript to whatever expat takes, and expects a new record when a supported Python's
expat takes other names. The suite was run on a Python 3.11.18 that carries expat 2.11.0, and three
tests failed. Two rules had moved in expat itself [S42]:

- **Names, 2.11.0 (2026-11-23).** expat went over from the name characters of XML 1.0's fourth
  edition to the fifth's [S43]. Measured character by character, 34,462 could open a name in 2.7.1
  and 971,452 can in 2.11.0; every one of the first is among the second. `<w:aฯ/>` was refused and
  is read, and so is a name that opens with a tone mark.
- **The version in an XML declaration, 2.8.5 (2026-09-22).** `<?xml version="2.0"?>` was read and is
  refused: a version is `1.` and a number. The JavaScript still read it.

So one file had two verdicts, by the Python that read it.

## Decision

Both implementations read by these two rules, whichever expat is under the Python:

1. **A name** — an element's, an attribute's, a declared prefix's, a processing instruction's
   target — holds the characters of `assets/xml-names.json` and no other. The table stays as it was
   measured from expat 2.7.1, and is a rule now, not a measurement. In Python `check.parsed` asks it
   of every name that is not ASCII, after expat has read the part.
2. **An XML declaration's version** is `1.` and a number.

A part that breaks either is "XML is not well-formed", as before.

`tools/measure_xml_names.py` no longer writes the table. It asks whether the expat that reads takes
every name the table holds, and the test suite runs it: an expat that takes more is answered by rule
1, one that takes less is a red test.

Left out on purpose: reading the fifth edition's names in both. An older expat refuses them before any
code here sees them, and Python 3.11 with one is supported; it would take an XML parser of our own,
which 0017 left out.

## Why

Of the two rules expat has had, the narrower is the only one every supported Python can keep, so it is
the only one under which a verdict does not depend on where it ran, which is what 0017 is for. It
changes nothing for a document read until now: a name beyond the table was refused in the JavaScript,
and in Python by every expat before 2.11.0. No name in WordprocessingML is outside ASCII; a part a
program adds of its own can hold one, and is refused as it was.

## Expires when

An office application writes a part with a name the table does not hold, or every supported Python
carries expat 2.11.0 or later; the fifth edition's names can then be read in both.
