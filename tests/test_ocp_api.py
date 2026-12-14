"""L27 guard: OCP 7.9 binds no HasErrors/HasWarnings on BRepAlgoAPI_*; calling them raises AttributeError.

Static check over tracked .py files (no OCP needed): a name assigned from an expression that builds a
BRepAlgoAPI_* object must not call .HasErrors() or .HasWarnings(). Use IsDone() (false on errors) and,
for warnings, a BOPAlgo_BOP twin as parts/common.py does.
"""
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSIGN = re.compile(r"^\s*([\w\s,]+?)\s*=(?!=)(.*)$")
CALL = re.compile(r"\b(\w+)\.Has(?:Errors|Warnings)\(")


def offenders(text: str):
    algo = set()
    out = []
    for i, line in enumerate(text.splitlines(), 1):
        m = ASSIGN.match(line)
        if m and "BRepAlgoAPI_" in m.group(2):
            algo |= {n.strip() for n in m.group(1).split(",") if n.strip()}
        for c in CALL.finditer(line):
            if c.group(1) in algo:
                out.append((i, line.strip()))
    return out


class TestNoHasErrorsOnBRepAlgoAPI(unittest.TestCase):
    def test_detector(self):
        bad = "co, fo = BRepAlgoAPI_Common(a, b), BRepAlgoAPI_Fuse(a, b)\nok = co.IsDone() and not co.HasErrors()\n"
        good = "twin = BOPAlgo_BOP()\nop = BRepAlgoAPI_Cut()\nx = twin.HasErrors() or not op.IsDone()\n"
        self.assertEqual(len(offenders(bad)), 1)
        self.assertEqual(offenders(good), [])

    def test_tracked_files(self):
        files = subprocess.run(["git", "ls-files", "*.py"], cwd=ROOT, capture_output=True, text=True,
                               check=True).stdout.split()
        found = []
        for f in files:
            p = ROOT / f
            if p.exists():
                found += [f"{f}:{i}: {s}" for i, s in offenders(p.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(found, [], "HasErrors/HasWarnings on a BRepAlgoAPI_* object (L27):\n" + "\n".join(found))
