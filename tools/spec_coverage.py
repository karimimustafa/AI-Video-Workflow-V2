#!/usr/bin/env python
"""Every acceptance criterion in specs/*/spec.md is covered by a test or marked as a manual check.

A test names what it covers on the first line of its docstring: \"\"\"spec::001::AC-003 spec::001::AC-004\"\"\".
A manual criterion contains 'Manual:' in its spec line; a replaced one starts with 'Superseded'. Exit 1 on an uncovered criterion or an unknown id.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AC = re.compile(r"^- \*\*(AC-\d{3})\*\*(.*)$", re.M)
REF = re.compile(r"spec::(\d{3})::(AC-\d{3})")


def criteria() -> dict[tuple[str, str], bool]:
    out = {}
    for spec in sorted(ROOT.glob("specs/[0-9][0-9][0-9]-*/spec.md")):
        num = spec.parent.name[:3]
        for ac, rest in AC.findall(spec.read_text(encoding="utf-8")):
            out[(num, ac)] = "Manual:" in rest or rest.strip().startswith("Superseded")
    return out


def references() -> set[tuple[str, str]]:
    return {m for f in ROOT.glob("tests/test_*.py") for m in REF.findall(f.read_text(encoding="utf-8"))}


def main() -> int:
    crit, refs = criteria(), references()
    missing = [k for k, manual in crit.items() if not manual and k not in refs]
    unknown = sorted(refs - crit.keys())
    for num, ac in missing:
        print(f"no test for spec {num} {ac}")
    for num, ac in unknown:
        print(f"tests name spec {num} {ac}, which does not exist")
    tested = sum(1 for k in crit if k in refs)
    manual = sum(crit.values())
    print(f"spec-coverage: {len(crit)} criteria, {tested} tested, {manual} manual or superseded, {len(missing)} missing"
          + ("" if not unknown else f", {len(unknown)} unknown"))
    return 1 if missing or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
