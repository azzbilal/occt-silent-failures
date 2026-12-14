"""Shrink a failing variant to the fewest perturbed parameters that still fail.

  python -B shrink.py <part> <index>

A variant "fails" when OCCT reports success for every operation but a boolean's
result volume is out of bounds, the shape is invalid, or the solid count is
wrong (the cheap signals: no reference volume needed). Delta debugging (ddmin)
over the overridden keys; keys not kept go back to their nominal value.
"""
from __future__ import annotations

import nopopup

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import json
import sys

sys.argv = sys.argv
sys.path.insert(0, ".")

import hunt  # noqa: E402
from parts.common import Ops  # noqa: E402


def fails(m, over):
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.TopAbs import TopAbs_SOLID

    from cad_spec.measure import _count

    p = dict(m.NOMINAL)
    p.update(over)
    ops = Ops()
    try:
        s = m.build(p, ops)
    except Exception:
        return False, "exception"
    if not ops.all_ok:
        return False, "reported failure"
    why = []
    if s.IsNull():
        return True, "null"
    if not BRepCheck_Analyzer(s).IsValid():
        why.append("invalid")
    n = _count(s, TopAbs_SOLID)
    if n != m.EXPECTED_SOLIDS:
        why.append(f"solids={n}")
    why += ops.inconsistent_ops
    if WITH_VOLUME and not why:
        import numpy as np

        from parts.common import sdf_volume, shape_volume

        lo, hi = m.bbox(p)
        ref = sdf_volume(m.sdf(p), np.array(lo) - 1, np.array(hi) + 1, h_min=hunt.H_MIN)
        err = (shape_volume(s) - ref) / ref * 100
        if abs(err) > hunt.VOL_TOL:
            why.append(f"volume {err:+.3f}%")
    return bool(why), "; ".join(why)


WITH_VOLUME = "--volume" in sys.argv


def ddmin(m, over):
    keys = sorted(over)
    n = 2
    while len(keys) >= 2:
        chunk = max(1, len(keys) // n)
        subsets = [keys[i:i + chunk] for i in range(0, len(keys), chunk)]
        reduced = False
        for sub in subsets:
            comp = [k for k in keys if k not in sub]
            for cand in (sub, comp):
                if cand and fails(m, {k: over[k] for k in cand})[0]:
                    keys, n, reduced = cand, max(2, n - 1) if cand is comp else 2, True
                    break
            if reduced:
                break
        if not reduced:
            if n >= len(keys):
                break
            n = min(len(keys), 2 * n)
    return {k: over[k] for k in keys}


if __name__ == "__main__":
    part, idx = sys.argv[1], int(sys.argv[2])
    m, fam, over, p = hunt.params(part, idx)
    ok, why = fails(m, over)
    print(f"{part}#{idx} {fam}: fails={ok} ({why})")
    if ok:
        small = ddmin(m, over)
        print("minimal overrides:", json.dumps(small))
        print("deltas from nominal:", {k: v - m.NOMINAL[k] for k, v in small.items()
                                       if isinstance(v, float) and isinstance(m.NOMINAL.get(k), float)})
        print("check:", fails(m, small))
