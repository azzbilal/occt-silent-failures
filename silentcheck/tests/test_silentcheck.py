"""silentcheck on own-geometry cases, through its command line (no expected volume is given to it).

Every wrong case has a control that must print OK, so a checker that always flags fails here.
Needs the package installed (or src/ on PYTHONPATH) with cadquery, OCP and manifold3d. Without
them the tests skip, unless SILENTCHECK_REQUIRE_OCP=1 (CI), where they fail instead.

    python -m unittest discover -s tests -v
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CASES = Path(__file__).resolve().parent / "cases"
REQUIRED = os.environ.get("SILENTCHECK_REQUIRE_OCP") == "1"

try:
    import cadquery  # noqa: F401
    import manifold3d  # noqa: F401
    import OCP  # noqa: F401
    import silentcheck  # noqa: F401
    MISSING = None
except ImportError as e:
    MISSING = str(e)


def run(path: Path, *extra: str) -> tuple[int, str, str]:
    p = subprocess.run([sys.executable, "-m", "silentcheck", str(path), *extra],
                       capture_output=True, text=True, timeout=600)
    return p.returncode, p.stdout, p.stderr


def report(path: Path) -> tuple[int, dict]:
    code, out, _ = run(path, "--json")
    return code, json.loads(out)  # stdout holds the report only (kernel messages go to stderr)


def first_wrong(rep: dict) -> dict:
    return next(s for s in rep["steps"] if s["verdict"] == "SILENTLY WRONG")


class Base(unittest.TestCase):
    def setUp(self):
        if MISSING:
            if REQUIRED:
                self.fail(f"SILENTCHECK_REQUIRE_OCP=1 but {MISSING}")
            self.skipTest(MISSING)


class FuseInside(Base):
    """A ring fused into a tube body that the clean step had unified: OCCT returns a valid solid
    with the ring's volume only. Sizes S1, S2, S3 are our own."""

    def check_size(self, size: str, occt: float):
        sys.path.insert(0, str(CASES))
        try:
            from ring_tube import closed_form
        finally:
            sys.path.remove(str(CASES))
        code, rep = report(CASES / f"fuse_inside_{size.lower()}.py")
        self.assertEqual((code, rep["verdict"]), (1, "SILENTLY WRONG"))
        s = first_wrong(rep)
        self.assertEqual((s["op"], s["valid"], s["engine"]), ("fuse", True, "manifold3d"))
        self.assertAlmostEqual(s["occt_volume"], occt, places=2)
        # the second engine's volume agrees with the closed form, which shares nothing with either engine
        self.assertLess(abs(s["engine_volume"] - closed_form(size)) / closed_form(size), 1e-3)
        self.assertLess(s["error"], -0.85)

    def test_s1(self):
        self.check_size("S1", 751.285)

    def test_s2(self):
        self.check_size("S2", 7396.948)

    def test_s3(self):
        self.check_size("S3", 85.171)

    def test_control_clean_false(self):
        code, rep = report(CASES / "fuse_inside_ok.py")
        self.assertEqual((code, rep["verdict"]), (0, "OK"), rep["reason"])
        fuses = [s for s in rep["steps"] if s["op"] == "fuse"]
        self.assertEqual(len(fuses), 2)
        self.assertTrue(all(s["engine"] == "manifold3d" for s in fuses))
        self.assertNotIn("OCCT checks only", rep["reason"])


class CleanSlots(Base):
    """A valid tube with two slots (S); cleaning it with ConcatBSplines on returns an invalid
    shape with a much larger volume, with no error."""

    def test_clean_of_s(self):
        code, rep = report(CASES / "clean_slots.py")
        self.assertEqual((code, rep["verdict"]), (1, "SILENTLY WRONG"))
        s = first_wrong(rep)
        self.assertEqual((s["op"], s["valid"]), ("clean", False))
        self.assertAlmostEqual(s["occt_volume"], 194956.9493, places=3)
        self.assertLess(abs(s["engine_volume"] - 34721.85) / 34721.85, 1e-3)

    def test_notch_cut_clean_on(self):
        code, rep = report(CASES / "notch_cut.py")
        self.assertEqual((code, rep["verdict"]), (1, "SILENTLY WRONG"))
        s = first_wrong(rep)
        self.assertEqual((s["op"], s["valid"]), ("clean", False))
        self.assertAlmostEqual(s["occt_volume"], 191761.1118, places=3)
        cut = next(x for x in rep["steps"] if x["op"] == "cut")
        self.assertEqual(cut["verdict"], "OK")  # the cut itself is right; its clean breaks it

    def test_control_notch_cut_clean_off(self):
        code, rep = report(CASES / "notch_cut_ok.py")
        self.assertEqual((code, rep["verdict"]), (0, "OK"), rep["reason"])
        self.assertNotIn("OCCT checks only", rep["reason"])


class ThickSquare(Base):
    """A flat 10 x 10 square thickened by 0.2 (exact volume 20): +0.2 is valid but inside out."""

    def test_positive_offset_inside_out(self):
        code, rep = report(CASES / "thick_square.py")
        self.assertEqual((code, rep["verdict"]), (1, "SILENTLY WRONG"))
        s = first_wrong(rep)
        self.assertEqual((s["op"], s["valid"]), ("result", True))
        self.assertAlmostEqual(s["occt_volume"], -20.0, places=6)
        self.assertIn("inside out", rep["reason"])

    def test_control_negative_offset(self):
        code, rep = report(CASES / "thick_square_ok.py")
        self.assertEqual((code, rep["verdict"]), (0, "OK"), rep["reason"])
        self.assertAlmostEqual(rep["steps"][-1]["occt_volume"], 20.0, places=6)
        self.assertTrue(rep["reason"].startswith("OCCT checks only"))


class StepFiles(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        sys.path.insert(0, str(CASES))

    def tearDown(self):
        sys.path.remove(str(CASES))
        self.tmp.cleanup()

    def test_inside_out_square_reads_back_right(self):
        """A limit: the inside-out square (volume -20 in memory) written to STEP reads back as a
        right solid (volume +20), so the file cannot show the defect; check the script instead."""
        import cadquery as cq
        from thick import thick_square
        shape = cq.Shape.cast(thick_square(0.2))
        self.assertAlmostEqual(shape.Volume(), -20.0, places=6)
        path = self.dir / "square_plus.step"
        shape.exportStep(str(path))
        code, rep = report(path)
        self.assertEqual((code, rep["verdict"]), (0, "OK"), rep["reason"])
        self.assertAlmostEqual(rep["steps"][0]["occt_volume"], 20.0, places=6)

    def test_wrong_fuse_result_passes_occt_checks_only(self):
        """The limit: a STEP file holds no operations, so the wrong fuse (a valid solid with the
        ring's volume) cannot be caught from the file, and the reason says so."""
        from ring_tube import part
        path = self.dir / "fuse_s3.step"
        part("S3").val().exportStep(str(path))
        code, rep = report(path)
        self.assertEqual((code, rep["verdict"]), (0, "OK"))
        self.assertTrue(rep["reason"].startswith("OCCT checks only"))
        self.assertAlmostEqual(rep["steps"][0]["occt_volume"], 85.171, places=2)

    def test_unreadable_file_refused(self):
        path = self.dir / "broken.step"
        path.write_text("not a STEP file\n")
        code, rep = report(path)
        self.assertEqual((code, rep["verdict"]), (2, "REFUSED"))


class CommandLine(Base):
    def test_script_error_refused(self):
        code, rep = report(CASES / "raises.py")
        self.assertEqual((code, rep["verdict"]), (2, "REFUSED"))
        self.assertIn("StdFail_NotDone", rep["reason"])

    def test_plain_words(self):
        code, out, _ = run(CASES / "fuse_inside_s3.py")
        self.assertEqual(code, 1)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("SILENTLY WRONG: "), first)
        for words in ("OCCT volume", "second engine (manifold3d)", "error"):
            self.assertIn(words, first)

    def test_other_file_type_is_a_usage_error(self):
        code, _, err = run(CASES / "README.txt")
        self.assertEqual(code, 64)
        self.assertIn("not a STEP file", err)


class Offline(Base):
    def test_no_network_used(self):
        """The check runs in this process with every socket connection refused."""
        def refuse(*a, **k):
            raise AssertionError("silentcheck tried to open a network connection")
        saved = socket.socket.connect, socket.create_connection
        socket.socket.connect, socket.create_connection = refuse, refuse
        try:
            from silentcheck import check_path
            rep = check_path(CASES / "fuse_inside_s3.py")
        finally:
            socket.socket.connect, socket.create_connection = saved
        self.assertEqual(rep.verdict, "SILENTLY WRONG")
