"""Design-intent volume of each repro configuration, without any boolean engine.

Each case is written as an exact signed distance function (the same primitives
the hunt used: revolved drilling profiles, cylinders, a concave fillet fill)
and integrated by adaptive octree (parts/common.py:sdf_volume). Integration
error is estimated from leaf sizes 0.2 and 0.1 mm. Case 3 also has a closed
form (Pappus).

    python verify/sdf_truth.py            (needs numpy; run from occt-hunt)
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from parts.common import (intersect, port_profile, sd_box, sd_cylinder, sd_revolved,  # noqa: E402
                          sdf_volume, subtract, union)

LO, HI = (-40, -30, 0), (40, 30, 50)


def case1(t_cb_d, upto):
    tools = [("P", (-22, 8, 50), (0, 0, -1), port_profile(10, 34, 18, 2.5, 1.0)),
             ("T", (22, 8, 50), (0, 0, -1), port_profile(10, 44, t_cb_d, 2.5, 1.0)),
             ("R", (0, 8, 50), (0, 0, -1), port_profile(16, 30, 22, 3.0, 1.0)),
             ("CR", (40, 8, 40), (-1, 0, 0), port_profile(6, 40, 10, 1.5, 0.5)),
             ("M3", (32, 22, 50), (0, 0, -1), port_profile(6.6, 51, 11, 6.5, 0.0, point=False))]
    tools = tools[:[t[0] for t in tools].index(upto) + 1]
    return lambda p: subtract(sd_box(p, LO, HI), *[sd_revolved(p, o, a, pr) for _, o, a, pr in tools])


def case2(a_d):
    P = port_profile(10.0, 34, 18, 2.5, 1.0)
    A = port_profile(a_d, 38, 14, 2.0, 0.8)
    return lambda p: subtract(sd_box(p, LO, HI), sd_revolved(p, (-22, 8, 50), (0, 0, -1), P),
                              sd_revolved(p, (-22, -30, 30), (0, 1, 0), A))


def _box2(x, y, x0, x1, y0, y1):
    qx = np.abs(x - 0.5 * (x0 + x1)) - 0.5 * (x1 - x0)
    qy = np.abs(y - 0.5 * (y0 + y1)) - 0.5 * (y1 - y0)
    return np.minimum(np.maximum(qx, qy), 0.0) + np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))


def case3(pcd_r):
    def f(p):
        rho, z = np.hypot(p[:, 0], p[:, 1]), p[:, 2]
        body = _box2(rho, z, -45, 45, 0, 70)
        ring = _box2(rho, z, 41, 65, 0, 10)
        fill = intersect(_box2(rho, z, 44, 49, 9, 14), 4 - np.hypot(rho - 49, z - 14))
        holes = [sd_cylinder(p, (pcd_r * math.cos(math.radians(30 + 60 * i)),
                                 pcd_r * math.sin(math.radians(30 + 60 * i)), -1), (0, 0, 1), 4.5, 12)
                 for i in range(6)]
        return subtract(union(body, ring, fill), *holes)
    return f


def case3_closed_form(pcd_r):
    k = (10 - 3 * math.pi) / (12 - 3 * math.pi)        # centroid of the fillet spandrel
    fill = 2 * math.pi * 16 * (1 - math.pi / 4) * (45 + 4 * k)
    v = math.pi * 45 ** 2 * 70 + math.pi * (65 ** 2 - 45 ** 2) * 10 + fill - 6 * math.pi * 4.5 ** 2 * 10
    # at PCD < 53.5 each hole also removes a sliver of the fillet foot: the
    # fill is z = 10 + 4 - sqrt(16 - (49 - rho)^2) thick, about (49 - rho)^2 / 8,
    # so a 1 um overlap removes ~1e-13 mm3 per hole (negligible)
    return v


def integrate(f, lo, hi):
    a = sdf_volume(f, np.array(lo) - 1.0, np.array(hi) + 1.0, h_min=0.2)
    b = sdf_volume(f, np.array(lo) - 1.0, np.array(hi) + 1.0, h_min=0.1)
    return b, abs(b - a)


def main():
    print("SDF design-intent volumes (octree leaf 0.1 mm; error = |V(0.1) - V(0.2)|)")
    for d in (18.0, 18.0000015):
        for upto in ("R", "M3"):
            v, e = integrate(case1(d, upto), LO, HI)
            print(f"  case 1  T spot face d{d!r:<11} after {upto:3s}  {v:12.3f} mm3  (+- {e:.3f})")
    for d in (10.0, 10.000001):
        v, e = integrate(case2(d), LO, HI)
        print(f"  case 2  A d{d!r:<10}                {v:12.3f} mm3  (+- {e:.3f})")
    for r in (53.5, 53.499):
        v, e = integrate(case3(r), (-65, -65, 0), (65, 65, 70))
        print(f"  case 3  PCD r{r!r:<7}                 {v:12.3f} mm3  (+- {e:.3f})   closed form {case3_closed_form(r):.3f}")


if __name__ == "__main__":
    main()
