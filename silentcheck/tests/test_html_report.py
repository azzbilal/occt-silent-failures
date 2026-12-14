"""silentcheck --html: one page per report. The JSON in the page parses and matches --json, the page
holds no absolute path and no user name, stays under 2 MB, is the same on a second run, and runs
offline (three.js inline, the same bytes as the vendored copy in the repository)."""
from __future__ import annotations

import getpass
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from test_silentcheck import CASES, Base, run

MAX = 2_000_000
BLOCK = re.compile(r'<script id="(report|mesh)" type="application/json">(.*?)</script>', re.S)
CASE_FILES = ("fuse_inside_s3.py", "thick_square.py", "fuse_inside_ok.py", "raises.py")


def blocks(html: str) -> dict:
    found = dict(BLOCK.findall(html))
    return {k: json.loads(v) for k, v in found.items()}


class HtmlReport(Base):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="sc-html-"))
        cls.pages, cls.json, cls.codes = {}, {}, {}

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def page(self, name: str, tag: str = "a") -> tuple[int, bytes]:
        key = (name, tag)
        if key not in self.pages:
            (self.tmp / tag).mkdir(exist_ok=True)
            out = self.tmp / tag / f"{Path(name).stem}.html"
            code, _, err = run(CASES / name, "--html", str(out))
            self.assertTrue(out.is_file(), err)
            self.pages[key] = (code, out.read_bytes())
        return self.pages[key]

    def json_report(self, name: str) -> tuple[int, dict]:
        if name not in self.json:
            code, out, _ = run(CASES / name, "--json")
            self.json[name] = (code, json.loads(out))
        return self.json[name]

    def test_page_json_matches_json_output(self):
        for name in CASE_FILES:
            with self.subTest(case=name):
                code, data = self.page(name)
                jcode, rep = self.json_report(name)
                b = blocks(data.decode("utf-8"))
                self.assertEqual(code, jcode)
                self.assertEqual(b["report"]["verdict"], rep["verdict"])
                self.assertEqual(b["report"]["reason"], rep["reason"])
                self.assertEqual([(s["n"], s["op"], s["verdict"], s["occt_volume"], s["engine_volume"])
                                  for s in b["report"]["steps"]],
                                 [(s["n"], s["op"], s["verdict"], s["occt_volume"], s["engine_volume"])
                                  for s in rep["steps"]])
                self.assertEqual(b["report"]["path"], name)
                self.assertTrue(b["report"]["command"].startswith(f"silentcheck {name} --html "), b["report"]["command"])

    def test_meshes(self):
        b = blocks(self.page("fuse_inside_s3.py")[1].decode("utf-8"))
        self.assertGreater(len(b["mesh"]["result"]["t"]), 0)
        self.assertGreater(len(b["mesh"]["missing"]["t"]), 0)  # the wrong fuse lost most of the part
        self.assertEqual(len(b["mesh"]["result"]["v"]) % 3, 0)
        self.assertLess(max(b["mesh"]["result"]["t"]), len(b["mesh"]["result"]["v"]) // 3)
        ok = blocks(self.page("fuse_inside_ok.py")[1].decode("utf-8"))
        self.assertNotIn("missing", ok["mesh"])  # nothing wrong, nothing missing
        sq = blocks(self.page("thick_square.py")[1].decode("utf-8"))
        self.assertNotIn("missing", sq["mesh"])  # no second engine on a lone shape
        self.assertGreater(len(sq["mesh"]["result"]["t"]), 0)
        self.assertIsNone(blocks(self.page("raises.py")[1].decode("utf-8"))["mesh"])  # no shape: null
        for v in (b["mesh"]["result"]["v"][:300]):
            self.assertEqual(round(v, 3), v)

    def test_no_paths_no_user_size_same_twice(self):
        user = getpass.getuser().lower()
        for name in CASE_FILES:
            with self.subTest(case=name):
                code, data = self.page(name)
                text = data.decode("utf-8")
                self.assertLess(len(data), MAX)
                for part in (str(CASES), str(CASES).replace("\\", "/"), str(self.tmp), str(self.tmp).replace("\\", "/")):
                    self.assertNotIn(part.lower(), text.lower())
                payload = json.dumps(blocks(text)).lower()
                self.assertNotRegex(payload, r"[a-z]:[\\/]|/(?:home|users)/")
                if len(user) >= 3:
                    self.assertNotIn(user, payload)
                self.assertEqual(self.page(name, "b"), (code, data))

    def test_json_and_html_together(self):
        out = self.tmp / "both.html"
        code, stdout, _ = run(CASES / "fuse_inside_s3.py", "--json", "--html", str(out))
        self.assertEqual((code, json.loads(stdout)["verdict"]), (1, "SILENTLY WRONG"))
        self.assertEqual(blocks(out.read_text(encoding="utf-8"))["report"]["verdict"], "SILENTLY WRONG")


class Template(unittest.TestCase):
    """No network for the 3D view: no import map, no CDN script; the inline three.js is the
    vendored copy byte for byte (when the repository's demo/ is next to the package)."""

    def test_offline_template(self):
        from importlib.resources import files
        html = files("silentcheck").joinpath("report_template.html").read_text(encoding="utf-8")
        self.assertNotIn("importmap", html)
        self.assertNotRegex(html, r"<script[^>]*\bsrc=")
        self.assertIn("SPDX-License-Identifier: MIT", html)
        self.assertIn("The MIT License", html)
        self.assertEqual(html.count("__REPORT__"), 1)
        self.assertEqual(html.count("__MESH__"), 1)
        vendor = Path(__file__).resolve().parents[2] / "demo" / "vendor" / "three.module.js"
        if vendor.is_file():
            three = vendor.read_text(encoding="utf-8").replace("\r\n", "\n")
            self.assertIn('<script id="three-src" type="text/plain">' + three + "</script>", html.replace("\r\n", "\n"))
