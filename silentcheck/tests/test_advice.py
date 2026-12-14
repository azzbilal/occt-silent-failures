"""The "Find the cause" box of the --html page: its text follows the first failing step (a boolean or
clean step, an inside-out or empty solid, a raise), and an OK page has no such box."""
from __future__ import annotations

import shutil
import tempfile
import textwrap
from pathlib import Path

from test_html_report import blocks
from test_silentcheck import CASES, Base, run

CLEAN = ("Rerun with `clean=False` on the unions before the failing step. If the volumes then "
         "agree, CadQuery's clean step is the trigger.")
INSIDE_OUT = ("The solid is inside out or empty. Check the step that made it; for an OCCT thickening, "
              "this repo's safe_thicken shows a repair.")
RAISED = "OCCT or the script raised an error: the message above names it."


class FindTheCause(Base):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(prefix="sc-advice-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def boxes(self, script: Path) -> tuple[str, dict[str, str]]:
        out = self.tmp / (script.stem + ".html")
        _, _, err = run(script, "--html", str(out))
        self.assertTrue(out.is_file(), err)
        rep = blocks(out.read_text(encoding="utf-8"))["report"]
        return rep["verdict"], dict(rep["view"]["advice"])

    def test_fuse_inside_s3_gets_clean_false(self):
        verdict, boxes = self.boxes(CASES / "fuse_inside_s3.py")
        self.assertEqual(verdict, "SILENTLY WRONG")
        self.assertEqual(boxes["Find the cause"], CLEAN)

    def test_notch_cut_gets_clean_false(self):
        verdict, boxes = self.boxes(CASES / "notch_cut.py")
        self.assertEqual(verdict, "SILENTLY WRONG")
        self.assertEqual(boxes["Find the cause"], CLEAN)

    def test_thick_square_gets_inside_out(self):
        verdict, boxes = self.boxes(CASES / "thick_square.py")
        self.assertEqual(verdict, "SILENTLY WRONG")
        self.assertEqual(boxes["Find the cause"], INSIDE_OUT)
        self.assertNotIn("clean=False", " ".join(boxes.values()))

    def test_ok_has_no_cause_box(self):
        for name in ("fuse_inside_ok.py", "thick_square_ok.py"):
            with self.subTest(name=name):
                verdict, boxes = self.boxes(CASES / name)
                self.assertEqual(verdict, "OK")
                self.assertNotIn("Find the cause", boxes)

    def test_raises_gets_raised(self):
        verdict, boxes = self.boxes(CASES / "raises.py")
        self.assertEqual(verdict, "REFUSED")
        self.assertEqual(boxes["Find the cause"], RAISED)

    def test_refusal_without_a_raise_has_no_cause_box(self):
        s = self.tmp / "noshape.py"
        s.write_text(textwrap.dedent("""
            import cadquery as cq
            x = 1
            """), encoding="utf-8")
        verdict, boxes = self.boxes(s)
        self.assertEqual(verdict, "REFUSED")
        self.assertNotIn("Find the cause", boxes)


class CauseUnit(Base):
    """cause() on report dicts: a zero or negative volume wins over the step's operation."""

    def step(self, op, vol, verdict="SILENTLY WRONG"):
        return {"n": 1, "op": op, "verdict": verdict, "occt_volume": vol}

    def test_order(self):
        from silentcheck.report_html import cause
        wrong = {"verdict": "SILENTLY WRONG", "reason": "x"}
        self.assertEqual(cause({**wrong, "steps": [self.step("cut", -3.0)]}), INSIDE_OUT)
        self.assertEqual(cause({**wrong, "steps": [self.step("result", 0.0)]}), INSIDE_OUT)
        self.assertEqual(cause({**wrong, "steps": [self.step("intersect", 5.0)]}), CLEAN)
        self.assertEqual(cause({**wrong, "steps": [self.step("clean", None)]}), CLEAN)
        self.assertIn("step 1 (result)", cause({**wrong, "steps": [self.step("result", 5.0)]}))
        self.assertIsNone(cause({"verdict": "OK", "reason": "", "steps": []}))
