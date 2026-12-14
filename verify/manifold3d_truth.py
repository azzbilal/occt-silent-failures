"""Independent check of the three cases with manifold3d (a mesh boolean engine, no OCCT).

Every operand is built natively in manifold3d from the same parameters the
repro scripts use (box, revolved drilling profiles, cylinders, a revolved
fillet fill), never from an OCCT tessellation. Circles become n-gons, so each
case runs at three segment counts n, 2n, 4n; the meshing error is estimated by
Richardson extrapolation (the error of an inscribed n-gon falls as 1/n^2).

    python verify/manifold3d_truth.py          (needs: pip install manifold3d numpy)
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import math

import numpy as np
from manifold3d import CrossSection, Manifold

try:  # manifold3d 3.x: one constructor, the fill rule as an argument
    from manifold3d import FillRule
except ImportError:  # 4.x dropped FillRule: one constructor per rule (CrossSection.non_zero)
    FillRule = None

TAN59 = math.tan(math.radians(59))          # 118 deg drill point
SEGMENTS = (512, 1024, 2048)


# ----------------------------------------------------------------------------- helpers

def port_profile(bore_d, depth, cb_d, cb_h, ch, point=True, margin=2.0):
    """Same (rho, s) polygon as the repro scripts' port(): s = 0 at the entry face."""
    rb, rc = bore_d / 2, cb_d / 2
    return [(0, -margin), (rc + ch + margin, -margin), (rc, ch), (rc, cb_h), (rb, cb_h), (rb, depth),
            (0, depth + (rb / TAN59 if point else 0))]


def frame(direction):
    """Same radial direction as the repro scripts: helper x (or y) crossed with the axis."""
    w = np.asarray(direction, float)
    w = w / np.linalg.norm(w)
    helper = np.array([1.0, 0, 0]) if abs(w[0]) < 0.9 else np.array([0, 1.0, 0])
    u = np.cross(helper, w)
    u /= np.linalg.norm(u)
    return u, np.cross(w, u), w


def revolved(profile, origin, direction, n):
    """Revolve a (rho, s) polygon about the drill axis through `origin`."""
    pts = [[(float(r), float(s)) for r, s in profile]]
    cs = CrossSection(pts, FillRule.NonZero) if FillRule is not None else CrossSection.non_zero(pts)
    m = Manifold.revolve(cs, n)                     # profile y -> z axis, x -> radius
    u, v, w = frame(direction)
    mat = np.column_stack([u, v, w, np.asarray(origin, float)])
    return m.transform(mat)


def cylinder(origin, radius, height, n):
    return Manifold.cylinder(height, radius, radius, n).translate(origin)


def block():
    return Manifold.cube([80, 60, 50]).translate([-40, -30, 0])


def richardson(vals):
    """vals at n, 2n, 4n -> (extrapolated value, error estimate of the finest)."""
    v2, v4 = vals[1], vals[2]
    ext = v4 + (v4 - v2) / 3.0
    return ext, abs(v4 - ext)


# ----------------------------------------------------------------------------- cases

def case1(t_cb_d, n):
    blk = block()
    steps = [
        ("P port", revolved(port_profile(10, 34, 18, 2.5, 1.0), (-22, 8, 50), (0, 0, -1), n)),
        ("T port", revolved(port_profile(10, 44, t_cb_d, 2.5, 1.0), (22, 8, 50), (0, 0, -1), n)),
        ("cartridge R", revolved(port_profile(16, 30, 22, 3.0, 1.0), (0, 8, 50), (0, 0, -1), n)),
        ("crossover CR", revolved(port_profile(6, 40, 10, 1.5, 0.5), (40, 8, 40), (-1, 0, 0), n)),
        ("mount hole M3", revolved(port_profile(6.6, 51, 11, 6.5, 0.0, point=False), (32, 22, 50), (0, 0, -1), n)),
    ]
    out = []
    for name, tool in steps:
        blk = blk - tool
        out.append((name, blk.volume(), len(blk.decompose())))
    return out


def case2(a_d, n):
    blk = block()
    P = revolved(port_profile(10.0, 34, 18, 2.5, 1.0), (-22, 8, 50), (0, 0, -1), n)
    A = revolved(port_profile(a_d, 38, 14, 2.0, 0.8), (-22, -30, 30), (0, 1, 0), n)
    res = blk - P - A
    # opening checks: (1) material on the A axis between the A mouth and the P axis
    probe = cylinder((0, 0, 0), 1.0, 36.0, 64)            # along z, then turned onto the A axis
    probe = probe.transform(np.column_stack([[1, 0, 0], [0, 0, -1], [0, 1, 0], [-22, -28, 30]]))
    on_axis = (res ^ probe).volume()
    # (2) the air inside the block: one connected cavity means A opens into P
    air = blk - res
    return res.volume(), len(res.decompose()), on_axis, len(air.decompose())


def case3(pcd_r, n):
    body = cylinder((0, 0, 0), 45, 70, n)
    ring = revolved([(41, 0), (65, 0), (65, 10), (41, 10)], (0, 0, 0), (0, 0, 1), n)
    # concave R4 fillet fill in the (rho, z) corner at (45, 10), arc finely discretised,
    # overlapping the body and the ring by 1 mm so the union has no face-to-face seam
    # arc centre (49, 14), radius 4, from (49, 10) to (45, 14)
    k = 4 * n
    fill = [(49, 9)] + [(49 - 4 * math.sin(t), 14 - 4 * math.cos(t)) for t in np.linspace(0, math.pi / 2, k)] \
        + [(44, 14), (44, 9)]
    fill_m = revolved(fill, (0, 0, 0), (0, 0, 1), n)
    part = body + ring + fill_m
    removed = []
    for i in range(6):
        a = math.radians(30 + 60 * i)
        before = part.volume()
        part = part - cylinder((pcd_r * math.cos(a), pcd_r * math.sin(a), -1), 4.5, 12, n)
        removed.append(before - part.volume())
    return part.volume(), removed, len(part.decompose())


def main():
    print("manifold3d independent check; segment counts", SEGMENTS)
    print("\nCase 1 (final part after the M3 cut, and after the cartridge cut)")
    for d in (18.0, 18.0000015):
        runs = [case1(d, n) for n in SEGMENTS]
        for step in (2, 4):
            vals = [r[step][1] for r in runs]
            ext, err = richardson(vals)
            print(f"  T spot face d{d!r:<11} after {runs[0][step][0]:14s} V(n=2048) {vals[2]:12.3f}  "
                  f"extrapolated {ext:12.3f}  meshing error {err:.3f} mm3  pieces {runs[2][step][2]}")
    print("\nCase 2 (P d10, A as given)")
    for d in (10.0, 10.000001):
        runs = [case2(d, n) for n in SEGMENTS]
        ext, err = richardson([r[0] for r in runs])
        v, pieces, on_axis, air = runs[2]
        print(f"  A d{d!r:<10} V(n=2048) {v:12.3f}  extrapolated {ext:12.3f}  meshing error {err:.3f} mm3  "
              f"pieces {pieces}  material on the A axis to the P axis {on_axis:.6f} mm3  "
              f"air pockets {air} ({'A opens into P' if air == 1 else 'A NOT connected to P'})")
    print("\nCase 3 (pump flange, six d9 holes)")
    for r in (53.5, 53.499):
        runs = [case3(r, n) for n in SEGMENTS]
        ext, err = richardson([x[0] for x in runs])
        exts = [richardson([x[1][i] for x in runs])[0] for i in range(6)]
        print(f"  PCD r{r!r:<7} V(n=2048) {runs[2][0]:12.3f}  extrapolated {ext:12.3f}  meshing error {err:.3f} mm3  "
              f"removed per hole (extrapolated) {[round(e, 2) for e in exts]}  pieces {runs[2][2]}")


if __name__ == "__main__":
    main()
