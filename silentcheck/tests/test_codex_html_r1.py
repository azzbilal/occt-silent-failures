"""Regression tests for the first outside review of --html; each fails on 059d349."""
from __future__ import annotations

import json
import shutil
import tempfile
import textwrap
from pathlib import Path

from test_html_report import blocks
from test_silentcheck import CASES, Base, run


class HtmlCodexR1(Base):
    def setUp(self):
        super().setUp()
        self.tmp = Path(tempfile.mkdtemp(prefix="sc-r1-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def script(self, name: str, body: str) -> Path:
        p = self.tmp / name
        p.write_text(textwrap.dedent(body), encoding="utf-8")
        return p

    def page(self, script: Path, *extra: str) -> tuple[int, str, str, dict]:
        out = self.tmp / (script.stem + ".html")
        code, stdout, err = run(script, *extra, "--html", str(out))
        return code, stdout, err, blocks(out.read_text(encoding="utf-8")) if out.is_file() else {}

    # P1: the page must never replace the checked file
    def test_html_onto_the_checked_file_is_refused(self):
        src = self.tmp / "part.py"
        shutil.copy(CASES / "thick_square_ok.py", src)
        before = src.read_bytes()
        for target in (src, self.tmp / "." / "part.py"):
            with self.subTest(target=str(target)):
                code, _, err = run(src, "--html", str(target))
                self.assertEqual(code, 64, err)
                self.assertEqual(src.read_bytes(), before)

    # P1: a folder inside an exception message does not reach the page (--json keeps it as before)
    def test_exception_path_stays_out_of_the_page(self):
        secret = self.tmp / "private" / "config.json"
        s = self.script("opens.py", f"""
            import cadquery as cq
            result = cq.Workplane().box(1, 1, 1)
            open({str(secret)!r})
            """)
        code, _, _, b = self.page(s)
        self.assertEqual((code, b["report"]["verdict"]), (2, "REFUSED"))
        page_text = json.dumps(b)
        self.assertNotIn(self.tmp.name, page_text)  # the folder names, in any spelling of the path
        self.assertNotIn("private", page_text)
        self.assertIn("config.json", b["report"]["reason"])
        _, out, _ = run(s, "--json")
        self.assertIn("private", json.loads(out)["reason"])  # --json output unchanged

    # P1, P1, P2: the words on the page follow the verdict and what was measured
    def test_view_follows_the_verdict(self):
        _, _, _, ok = self.page(CASES / "fuse_inside_ok.py")
        titles = [a[0] for a in ok["report"]["view"]["advice"]]
        self.assertNotIn("Do not trust this shape yet", titles)
        _, _, _, refused = self.page(CASES / "raises.py")
        self.assertNotIn("raised no error", json.dumps(refused["report"]["view"]))
        self.assertIn("raised", refused["report"]["view"]["summary"])
        _, _, _, sq = self.page(CASES / "thick_square.py")
        self.assertEqual(sq["report"]["view"]["summary"], sq["report"]["reason"])  # no second engine there
        self.assertNotIn("clean=False", json.dumps(sq["report"]["view"]["advice"]))
        _, _, _, s3 = self.page(CASES / "fuse_inside_s3.py")
        self.assertIn("Do not trust this shape yet", [a[0] for a in s3["report"]["view"]["advice"]])
        self.assertIn("clean=False", json.dumps(s3["report"]["view"]["advice"]))
        self.assertIn("1,555.29", s3["report"]["view"]["summary"])
        _, _, _, cs = self.page(CASES / "clean_slots.py")
        rebuilt = sum(1 for s in cs["report"]["steps"] if s["engine"] == "manifold3d")
        self.assertEqual(cs["report"]["view"]["independent"], rebuilt)
        self.assertLess(rebuilt, len(cs["report"]["steps"]))

    # P2: an object that does not mesh (a wire beside a solid) does not stop the page or the report
    def test_solid_and_wire(self):
        s = self.script("mixed.py", """
            import cadquery as cq
            show_object(cq.Workplane().box(2, 2, 2))
            show_object(cq.Workplane().polyline([(0, 0), (1, 0), (1, 1)]))
            """)
        code, out, err, b = self.page(s)
        jcode, jout, _ = run(s, "--json")
        self.assertEqual(code, jcode, err)
        self.assertEqual(b["report"]["verdict"], json.loads(jout)["verdict"])
        self.assertGreater(len(b["mesh"]["result"]["t"]), 0)

    # P2: a curved part is coarsened (angular deflection too) instead of losing its 3D view
    def test_sphere_keeps_a_mesh_under_the_cap(self):
        s = self.script("ball.py", """
            import cadquery as cq
            result = cq.Workplane().sphere(10)
            """)
        out = self.tmp / "ball.html"
        code, _, err = run(s, "--html", str(out))
        self.assertEqual(code, 0, err)
        self.assertLess(out.stat().st_size, 2_000_000)
        self.assertIsNotNone(blocks(out.read_text(encoding="utf-8"))["mesh"])

    # P2: a page that cannot be written is not a verdict; the report is still printed
    def test_unwritable_destination(self):
        code, out, err = run(CASES / "thick_square_ok.py", "--html", str(self.tmp / "no-such-folder" / "r.html"))
        self.assertEqual(code, 73, err)
        self.assertTrue(out.startswith("OK: "), out)
        self.assertIn("--html", err)


class PageSize(Base):
    # P2: a report too big for a page is refused with a reason, never written over the cap
    def test_report_alone_over_the_cap(self):
        from silentcheck.check import OK, Report, Step
        from silentcheck.report_html import PageTooLarge, page
        rep = Report("big.step", "step", OK, "OCCT checks only")
        rep.steps = [Step(k, f"solid {k}", OK, "", 1.0, 1.0, "OCCT mesh (not independent)", 0.0, True)
                     for k in range(1, 20001)]
        with self.assertRaises(PageTooLarge):
            page(rep, "silentcheck big.step --html r.html")


class BlindCheckR1(Base):
    """Blind review of --html: items Codex did not raise."""

    def test_no_tool_meta_tag(self):
        from importlib.resources import files
        html = files("silentcheck").joinpath("report_template.html").read_text(encoding="utf-8")
        self.assertNotIn("claude:search", html)

    def test_versions_lose_their_folders(self):
        from silentcheck.check import REFUSED, Report
        from silentcheck.report_html import report_data
        rep = Report("p.py", "script", REFUSED, "x",
                     versions={"OCP": "not importable: DLL load failed in D:\\tools\\py311\\Lib\\OCP.pyd"})
        self.assertEqual(report_data(rep, "silentcheck p.py")["versions"]["OCP"],
                         "not importable: DLL load failed in OCP.pyd")
