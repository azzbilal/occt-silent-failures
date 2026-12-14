"""Case 2: equal-size cross drillings, one diameter 1e-6 mm larger: the junction is not opened.

Plain CadQuery 2.8 / OCP 7.9.3. Manifold block 80 x 60 x 50 mm. Pressure
port P is drilled from the top (d10, depth 34, d18 x 2.5 spot face, 1 mm
chamfer, 118 deg point). Work port A is drilled from the front face with the
SAME d10 drill, to the P axis (depth 38). Equal-diameter cross drilling to
the centreline is normal practice. If A's diameter is 10.000001 (1e-6 to
1e-5 mm larger fails; for example, 10 mm written as 0.393701 in comes back
as 10.0000054), the cut reports success and BRepCheck calls the result
valid, but:
  * the P bore wall face (989.6 mm2 = 2*pi*5*31.5, the whole wall) still
    carries the loop where A breaks in, but its domain covers the opening:
    a point in the opening classifies as on the face. A's drill-point cone
    and A wall patches remain as stray faces inside the P bore. With d10.0
    the P wall face is 889.6 mm2 and open where A enters;
  * the volume integral reads 412 mm3 low (233553.276 against the closed
    form 233965.26): that is exactly the A-inside-P overlap, bounded twice;
  * the point classifier reports 8.2 % of the P bore volume at the junction
    as material. The solid is self-inconsistent.
It needs the drill-point tool with its shoulder on the P axis; a flat-bottom
hole does not trigger it. Fuzzy 1e-6 is a working fix. Tested on OCCT 7.9.3
(Windows, Linux) and 8.0.1 with identical output.
Runs in about 6 s. --export writes the bad shape as STEP next to this file.
"""
import math
import os
import sys

import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepClass3d import BRepClass3d_SolidClassifier
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_IN
from OCP.gp import gp_Pnt

TAN59 = math.tan(math.radians(59))   # 118 deg drill point


def port(x, y, z, direction, bore_d, depth, cb_d, cb_h, ch, margin=2.0):
    """Revolved drilling tool: entry chamfer, spot face, bore, drill point (s = 0 at the face)."""
    rb, rc = bore_d / 2, cb_d / 2
    pts = [(0, -margin), (rc + ch + margin, -margin), (rc, ch), (rc, cb_h), (rb, cb_h), (rb, depth),
           (0, depth + rb / TAN59)]
    w = cq.Vector(*direction).normalized()
    helper = cq.Vector(1, 0, 0) if abs(w.x) < 0.9 else cq.Vector(0, 1, 0)
    u = helper.cross(w).normalized()
    plane = cq.Plane(origin=(x, y, z), xDir=u, normal=u.cross(w))
    return cq.Workplane(plane).polyline(pts).close().revolve(360, (0, 0, 0), (0, 1, 0)).val()


def vol(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s.wrapped, g, 1e-9, True)
    return g.Mass()


def material_fraction(s, n=2000):
    """Fraction of sample points inside the P bore near the junction that classify as material."""
    import random

    rnd = random.Random(0)
    c = BRepClass3d_SolidClassifier(s.wrapped)
    hits = 0
    for _ in range(n):
        while True:   # uniform in the P bore cylinder (axis x=-22, y=8), z 25..35
            dx, dy = rnd.uniform(-4.9, 4.9), rnd.uniform(-4.9, 4.9)
            if dx * dx + dy * dy < 4.9 ** 2:
                break
        c.Perform(gp_Pnt(-22 + dx, 8 + dy, rnd.uniform(25, 35)), 1e-7)
        hits += c.State() == TopAbs_IN
    return hits / n


def p_wall_faces(s):
    """Areas of the P bore wall faces (cylinders on the P axis, radius 5)."""
    out = []
    for f in s.Faces():
        c = f.Center()
        if f.geomType() == "CYLINDER" and abs(c.x + 22) < 0.01 and abs(c.y - 8) < 1.0 and f.Area() > 500:
            out.append(round(f.Area(), 1))
    return out


def run(a_d, export=None):
    blk = cq.Workplane("XY").box(80, 60, 50, centered=(True, True, False))
    blk = blk.cut(port(-22, 8, 50, (0, 0, -1), 10.0, 34, 18, 2.5, 1.0))     # P, from the top
    blk = blk.cut(port(-22, -30, 30, (0, 1, 0), a_d, 38, 14, 2.0, 0.8))     # A, from the front, to the P axis
    s = blk.val()
    print(f"A d{a_d!r}: volume {vol(s):.3f} mm3, valid {BRepCheck_Analyzer(s.wrapped).IsValid()}, "
          f"solids {len(s.Solids())}, faces {len(s.Faces())}, P bore wall faces {p_wall_faces(s)} mm2 "
          f"(full wall {2 * math.pi * 5 * 31.5:.1f}), P bore at the junction {100 * material_fraction(s):.1f} % material")
    if export:
        cq.exporters.export(blk, export)
    return blk


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    run(10.0)
    run(10.000001, export=os.path.join(here, "case2_cross_drilling_not_opened.step") if "--export" in sys.argv else None)
