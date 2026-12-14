"""manifold3d 4.x raised "Not manifold" from the Manifold constructor where 3.x set a status (and its
merge() returns a new mesh), so every script with a boolean came back REFUSED until to_manifold
handled both (test_manifold4). The pin is >=3.5,<5: these tests fail outside it or when the pin is
dropped, and run the S3 ring case through the command as a user would, on whichever version is in."""
from __future__ import annotations

import re
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

from test_silentcheck import CASES, Base, run

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"


class ManifoldPin(Base):
    def test_installed_manifold3d_is_3x_or_4x(self):
        try:
            v = version("manifold3d")
        except PackageNotFoundError:
            self.skipTest("manifold3d not installed")
        major, minor = (int(x) for x in v.split(".")[:2])
        self.assertTrue((major, minor) >= (3, 5) and major < 5, f"manifold3d {v} installed; silentcheck needs >=3.5,<5")

    def test_pyproject_pins_below_5(self):
        deps = re.search(r"^dependencies = \[(.*)\]$", PYPROJECT.read_text(encoding="utf-8"), re.M).group(1)
        self.assertIn('"manifold3d>=3.5,<5"', deps)

    def test_ring_tube_s3_is_silently_wrong(self):
        """tests/cases/fuse_inside_s3.py is ring_tube.part("S3"): plain output, exit 1."""
        code, out, err = run(CASES / "fuse_inside_s3.py")
        first = out.splitlines()[0] if out else ""
        self.assertEqual(code, 1, out + err)
        self.assertTrue(first.startswith("SILENTLY WRONG: "), first)
        self.assertNotIn("REFUSED", out)
