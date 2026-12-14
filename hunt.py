"""Sweep realistic perturbations of three parts and look for OCCT silent failures.

Usage (from occt-hunt, with the cad-spec-env interpreter):
  python -B hunt.py list                      # variant counts per part
  python -B hunt.py run [--workers 8]         # every variant -> results.csv
  python -B hunt.py one <part> <index>        # one variant, JSON on stdout
  python -B hunt.py export <part> <index> <dir>   # STEP + BREP of one variant

Each variant runs in its own process (a crash or a hang cannot take the sweep
down) and records: whether every OCCT operation reported success (IsDone, no
error status, read directly, not through CadQuery), BRepCheck validity,
solid and shell counts, volume vs the independent design-intent volume
(octree integration of the part's signed distance function), cad_spec's
_boundary_consistent, the largest stored tolerance, and any exception.

Silent failure (hard): no exception, every operation reported success, and
  the shape is invalid, or has the wrong solid count, or its volume is off by
  more than 0.1 % from construction (only where the design intent is defined),
  or an interference check (manifold check ball) is off by more than 0.1 % of
  the ball volume or returns an invalid shape.
_boundary_consistent failures are recorded and tallied separately: the
nominal manifold and pump housing already fail it while being correct
(see REPORT.md), so a bc failure alone is not counted as a hard failure.
"""
from __future__ import annotations

import nopopup

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import csv
import importlib
import json
import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
CAD_SPEC = os.path.join(os.path.dirname(HERE), "cad-spec-env", "environments", "cad_spec")
sys.path.insert(0, HERE)
sys.path.insert(0, CAD_SPEC)

PARTS = ["manifold", "pump_housing", "bracket"]
SEEDS = {"manifold": 11, "pump_housing": 22, "bracket": 33}
H_MIN = 0.2          # octree leaf size for the reference volume (mm)
VOL_TOL = 0.1        # percent
TIMEOUT = 180        # seconds per variant

FIELDS = ["part", "idx", "family", "overrides", "status", "ops_ok", "any_warning", "failed_ops",
          "exception", "valid", "solids", "shells", "volume", "ref_volume", "vol_err_pct",
          "ref_defined", "ref_note", "boundary_consistent", "max_tol", "op_vol_inconsistent", "extra",
          "silent_hard",
          "silent_reasons", "bc_fail", "time_s"]


def load(part):
    return importlib.import_module(f"parts.{part}")


def variant_list(part):
    import numpy as np

    m = load(part)
    return [("nominal", {})] + m.variants(np.random.default_rng(SEEDS[part]))


def params(part, idx):
    m = load(part)
    fam, over = variant_list(part)[idx]
    p = dict(m.NOMINAL)
    p.update(over)
    return m, fam, over, p


def volume(shape):
    from parts.common import shape_volume

    return shape_volume(shape)


def run_one(part, idx, h_min=H_MIN):
    import numpy as np
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID

    from cad_spec.measure import _boundary_consistent, _count
    from parts.common import Ops, sdf_volume

    t0 = time.time()
    m, fam, over, p = params(part, idx)
    row = {"part": part, "idx": idx, "family": fam, "overrides": json.dumps(over, sort_keys=True)}
    ops = Ops()
    try:
        shape = m.build(p, ops)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"[:300]
        if "no edges selected" in msg:
            status = "setup_failed"          # our edge selector, not OCCT
        else:
            status = "reported_failure"      # OCCT said not done, or raised
        row.update(status=status, exception=msg, ops_ok=ops.all_ok, failed_ops=_failed(ops),
                   time_s=round(time.time() - t0, 2))
        return row
    row["ops_ok"] = ops.all_ok
    row["any_warning"] = ops.any_warning
    row["failed_ops"] = _failed(ops)
    if shape.IsNull():
        row.update(status="ok" if ops.all_ok else "reported_failure", valid=False, solids=0, shells=0,
                   volume=0.0, silent_hard=ops.all_ok, silent_reasons="null result shape",
                   bc_fail=True, time_s=round(time.time() - t0, 2))
        return row
    try:
        row["valid"] = bool(BRepCheck_Analyzer(shape).IsValid())
        row["solids"] = _count(shape, TopAbs_SOLID)
        row["shells"] = _count(shape, TopAbs_SHELL)
        row["volume"] = volume(shape)
        row["max_tol"] = ShapeAnalysis_ShapeTolerance().Tolerance(shape, 1)
        try:
            row["boundary_consistent"] = bool(_boundary_consistent(shape))
        except Exception as exc:  # noqa: BLE001
            row["boundary_consistent"] = f"error: {type(exc).__name__}"
    except Exception as exc:  # noqa: BLE001
        row.update(status="exception", exception=f"measure: {type(exc).__name__}: {exc}"[:300])
        return row
    ok, note = m.reference_defined(p)
    row["ref_defined"], row["ref_note"] = ok, note
    lo, hi = m.bbox(p)
    ref = sdf_volume(m.sdf(p), np.array(lo) - 1.0, np.array(hi) + 1.0, h_min=h_min)
    row["ref_volume"] = ref
    row["vol_err_pct"] = (row["volume"] - ref) / ref * 100.0
    row["op_vol_inconsistent"] = "; ".join(ops.inconsistent_ops)
    extra = {}
    if hasattr(m, "extra_checks"):
        eops = Ops()
        try:
            res, exp, vals = m.extra_checks(p, eops, shape, ops)
            for k, sh in res.items():
                v = volume(sh)
                extra[k] = {"volume": v, "expected": exp[k], "abs_err": v - exp[k],
                            "valid": bool(BRepCheck_Analyzer(sh).IsValid()),
                            "solids": _count(sh, TopAbs_SOLID), "floor": 1e-6}
            for k, v in vals.items():
                # difference of two ~2e5 mm3 volumes of the same build (adaptive
                # integration, eps 1e-9): allow 1e-4 mm3 of integration noise
                extra[k] = {"volume": v, "expected": exp[k], "abs_err": v - exp[k], "valid": True,
                            "floor": 1e-4}
            extra["ops_ok"] = eops.all_ok
            extra["inconsistent"] = eops.inconsistent_ops
            extra["log"] = eops.log
        except Exception as exc:  # noqa: BLE001
            extra["exception"] = f"{type(exc).__name__}: {exc}"[:200]
    row["extra"] = json.dumps(extra)
    classify(row, m.EXPECTED_SOLIDS, extra, ops)
    row["time_s"] = round(time.time() - t0, 2)
    return row


def _failed(ops):
    return ";".join(r["op"] for r in ops.log
                    if not r["done"] or r.get("errors") or r.get("offset_error", 0) != 0)


def classify(row, expected_solids, extra, ops):
    reasons = []
    if not row["ops_ok"]:
        row["status"] = "reported_failure"
    else:
        row["status"] = "ok"
        if not row["valid"]:
            reasons.append("invalid")
        if row["solids"] != expected_solids:
            reasons.append(f"solids={row['solids']}")
        if row["ref_defined"] and abs(row["vol_err_pct"]) > VOL_TOL:
            reasons.append(f"volume {row['vol_err_pct']:+.3f}%")
        for s in ops.inconsistent_ops:
            reasons.append(f"op volume out of bounds: {s}")
        if extra and "exception" not in extra and extra.get("ops_ok", True):
            for k, e in extra.items():
                if not isinstance(e, dict):
                    continue
                lim = max(VOL_TOL / 100 * abs(e["expected"]), e["floor"])
                if abs(e["abs_err"]) > lim:
                    reasons.append(f"{k} {e['volume']:.6f} vs {e['expected']:.6f} mm3")
                if not e["valid"]:
                    reasons.append(f"{k} invalid")
            for s in extra.get("inconsistent", []):
                reasons.append(f"check op volume out of bounds: {s}")
    row["silent_hard"] = bool(reasons)
    row["silent_reasons"] = "; ".join(reasons)
    row["bc_fail"] = row.get("boundary_consistent") is not True


def export(part, idx, outdir):
    from OCP.BRepTools import BRepTools
    import cadquery as cq

    from parts.common import Ops

    m, fam, over, p = params(part, idx)
    shape = m.build(p, Ops())
    os.makedirs(outdir, exist_ok=True)
    base = os.path.join(outdir, f"{part}_{idx}_{fam}")
    cq.exporters.export(cq.Shape.cast(shape), base + ".step")
    BRepTools.Write_s(shape, base + ".brep")
    return base


def run_all(workers, parts, out_csv):
    jobs = [(part, i) for part in parts for i in range(len(variant_list(part)))]
    py = sys.executable
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    t0 = time.time()

    def one(job):
        part, i = job
        try:
            r = subprocess.run([py, "-B", os.path.join(HERE, "hunt.py"), "one", part, str(i)],
                               capture_output=True, text=True, timeout=TIMEOUT, env=env, cwd=HERE)
        except subprocess.TimeoutExpired:
            return {"part": part, "idx": i, "status": "timeout"}
        lines = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
        if r.returncode != 0 or not lines:
            return {"part": part, "idx": i, "status": f"crash rc={r.returncode}",
                    "exception": (r.stderr or "")[-300:]}
        return json.loads(lines[-1])

    rows = []
    with ThreadPoolExecutor(workers) as ex:
        futs = {ex.submit(one, j): j for j in jobs}
        for n, fut in enumerate(as_completed(futs), 1):
            row = fut.result()
            part, i = futs[fut]
            if "family" not in row:
                fam, over = variant_list(part)[i]
                row.update(family=fam, overrides=json.dumps(over, sort_keys=True))
            rows.append(row)
            if n % 50 == 0 or n == len(jobs):
                hard = sum(1 for r in rows if r.get("silent_hard"))
                print(f"{n}/{len(jobs)} done, {hard} hard silent failures, {time.time() - t0:.0f}s", flush=True)
    rows.sort(key=lambda r: (PARTS.index(r["part"]), r["idx"]))
    with open(out_csv, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return rows


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "list":
        for part in PARTS:
            print(part, len(variant_list(part)))
    elif cmd == "one":
        print(json.dumps(run_one(argv[2], int(argv[3])), default=str))
    elif cmd == "export":
        print(export(argv[2], int(argv[3]), argv[4]))
    elif cmd in ("rerun-crashes", "fill-missing"):
        # rerun-crashes: re-execute rows whose worker crashed (not timeouts);
        # fill-missing: run variants that have no row yet. Both merge into results.csv.
        path = os.path.join(HERE, "results.csv")
        rows = list(csv.DictReader(open(path, encoding="utf-8")))
        if cmd == "rerun-crashes":
            todo = [(r["part"], int(r["idx"])) for r in rows if r["status"].startswith("crash")]
        else:
            have = {(r["part"], int(r["idx"])) for r in rows}
            todo = [(part, i) for part in PARTS for i in range(len(variant_list(part))) if (part, i) not in have]
            rows += [{"part": part, "idx": i, "status": "crash pending"} for part, i in todo]
        print(f"rerunning {len(todo)} crashed rows")
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        new = {}
        for part, i in todo:
            r = subprocess.run([sys.executable, "-B", os.path.join(HERE, "hunt.py"), "one", part, str(i)],
                               capture_output=True, text=True, timeout=TIMEOUT, env=env, cwd=HERE)
            lines = [ln for ln in r.stdout.splitlines() if ln.startswith("{")]
            new[(part, i)] = json.loads(lines[-1]) if lines else {"part": part, "idx": i,
                                                                   "status": f"crash rc={r.returncode}"}
        rows = [new.get((r["part"], int(r["idx"])), r) for r in rows]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=FIELDS, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
    elif cmd == "run":
        workers = int(argv[argv.index("--workers") + 1]) if "--workers" in argv else 8
        parts = [a for a in argv[2:] if a in PARTS] or PARTS
        run_all(workers, parts, os.path.join(HERE, "results.csv"))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
