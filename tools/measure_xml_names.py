# SPDX-FileCopyrightText: 2026 Sayam Sriphua
# SPDX-License-Identifier: MIT
"""Does the expat that reads here take every name both implementations take (ADR 0017, 0044)?

    python3 tools/measure_xml_names.py

skills/thai-docx/assets/xml-names.json holds which characters may start a name and which may go on
in one. It was measured from expat 2.7.1, character by character, and is a rule since: expat went
over to the names of XML 1.0's fifth edition in 2.11.0, and both readers hold to the table, which is
part of those. What an expat takes beyond it, check.py refuses; what the table holds and an expat
refuses, no code here could read, and this exits 1 and names it.

Role: decider.
"""

from __future__ import annotations

import json
import pathlib
import sys
from xml.etree import ElementTree as ET

ASSET = pathlib.Path(__file__).resolve().parent.parent / "skills" / "thai-docx" / "assets" / "xml-names.json"


def _parses(text: str) -> bool:
    try:
        ET.fromstring(text)
    except ET.ParseError:
        return False
    return True


def refused(table: dict) -> list[str]:
    """Each character of the table that this expat refuses where the table takes it."""
    return [f"U+{cp:04X} {where} a name" for key, where, before in (("start", "opening", "<"), ("char", "in", "<a"))
            for first, last in table[key] for cp in range(first, last + 1) if not _parses(before + chr(cp) + "/>")]


def main() -> int:
    found = refused(json.loads(ASSET.read_text(encoding="utf-8")))
    if found:
        print(f"this expat refuses {len(found)} characters of assets/xml-names.json, the first " + ", ".join(found[:5]))
        return 1
    print("this expat takes every name of assets/xml-names.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
