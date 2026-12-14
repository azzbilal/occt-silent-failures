"""Decision 3 (Codex #3 P1, #5 P2): was OCCT_HUNT_VOLUME=mesh set during a recorded run?

With OCCT_HUNT_VOLUME=mesh, occt_side.volume() returns mesh_volume(), so every pair the
records hold as (GProp, mesh) is the same deterministic mesh call twice and is bitwise equal.
With the default (gprop) the two differ in the last digits on almost every shape; they can
coincide on a planar shape with few pairs (a box). So a run made with the setting shows every
pair equal on curved designs too; a GProp run shows that only on a few planar designs.

Pairs read anywhere in a record: (va, va_mesh), (vb, vb_mesh), (volume, volume_mesh),
(gprop, mesh), (volume_gprop, volume_mesh). Records without any pair (the pilot, which
measured one way only) are counted as "no pairs" and cannot be judged from the record.

Usage: python audit_volume_method.py [root ...]   (default: every runs* directory here)
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05

import json  # noqa: E402
from collections import defaultdict  # noqa: E402
from pathlib import Path

PAIRS = (("va", "va_mesh"), ("vb", "vb_mesh"), ("volume", "volume_mesh"),
         ("gprop", "mesh"), ("volume_gprop", "volume_mesh"))


def pairs(node, out):
    if isinstance(node, dict):
        for g, m in PAIRS:
            a, b = node.get(g), node.get(m)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)) and (a or b):
                out.append(a == b)
        for v in node.values():
            pairs(v, out)
    elif isinstance(node, list):
        for v in node:
            pairs(v, out)


def main(roots):
    here = Path(__file__).resolve().parent
    if not roots:
        roots = sorted(p for p in here.iterdir() if p.is_dir() and p.name.startswith("runs"))
    for root in map(Path, roots):
        by_dir = defaultdict(lambda: {"files": 0, "no_pairs": 0, "differ": 0, "all_equal": []})
        for f in sorted(root.rglob("*.json")):
            try:
                rec = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            d = by_dir[str(f.parent.relative_to(here) if f.parent.is_relative_to(here) else f.parent)]
            d["files"] += 1
            eq = []
            pairs(rec, eq)
            if not eq:
                d["no_pairs"] += 1
            elif all(eq):
                d["all_equal"].append((f.stem, len(eq)))
            else:
                d["differ"] += 1
        for name, d in sorted(by_dir.items()):
            print(f"{name}: files {d['files']}, no pairs {d['no_pairs']}, "
                  f"GProp != mesh somewhere {d['differ']}, every pair equal {len(d['all_equal'])}")
            curved = 0
            for stem, n in d["all_equal"]:
                kinds = curve_kinds(here, stem)
                curved += bool(set(kinds) - {"line"})
                print(f"    every pair equal: {stem} ({n} pairs) curves {','.join(kinds) or '?'}")
            if d["all_equal"]:
                print(f"    -> every-pair-equal designs with a non-line curve: {curved}")


def curve_kinds(here: Path, stem: str) -> list:
    """Curve kinds of the design's sketches, from its 5,000-run record (or the pilot v2 record)."""
    for sub in ("runs5000", "runs_v2"):
        f = here / sub / f"{stem}.json"
        if f.exists():
            try:
                return json.loads(f.read_text(encoding="utf-8")).get("curve_kinds") or []
            except (OSError, ValueError):
                return []
    return []


def pilot(here: Path):
    """The pilot dirs record one volume per state. runs_v2 records GProp ("volume") and mesh
    ("volume_mesh") for the same states, so each pilot state is matched against both."""
    for sub in ("runs", "runs_mesh"):
        n = {"gprop": 0, "mesh": 0, "both": 0, "neither": 0}
        for f in sorted((here / "runs_v2").glob("*.json")):
            g = here / sub / f.name
            if not g.exists():
                continue
            try:
                v2 = json.loads(f.read_text(encoding="utf-8")).get("occt_states") or []
                p = json.loads(g.read_text(encoding="utf-8")).get("occt_states") or []
            except (OSError, ValueError):
                continue
            for a, b in zip(v2, p):
                if "volume_mesh" not in a or "volume" not in b:
                    continue
                is_g, is_m = b["volume"] == a["volume"], b["volume"] == a["volume_mesh"]
                n["both" if is_g and is_m else "gprop" if is_g else "mesh" if is_m else "neither"] += 1
        print(f"pilot {sub}: states equal to v2 GProp only {n['gprop']}, mesh only {n['mesh']}, "
              f"both {n['both']}, neither {n['neither']}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--pilot"]:
        pilot(Path(__file__).resolve().parent)
    else:
        main(sys.argv[1:])
