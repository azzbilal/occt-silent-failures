"""Case 1: two port entry chamfers that touch on the manifold top face.

Plain CadQuery 2.8 / OCP 7.9.3. Hydraulic manifold block 80 x 60 x 50 mm.
Tank port T (d10 bore, d18 spot face, 1 mm x 45 deg entry chamfer) at x = 22,
relief cartridge cavity R (d16, d22 spot face, 1 mm chamfer) at x = 0. The
chamfer outlines (r10 and r12) are 22 mm apart: tangent by design.

Change the T spot face to d18.0000015 (a 1.5 nm edit; the outlines then
overlap by 0.75 nm, about 7x Precision::Confusion). Both inputs to the
cartridge cut are valid, with tolerances of 1e-7 mm. The cut reports success
and returns an INVALID solid: a 5.7 um circular edge at the tangency point
(12, 8, 50) carries a tolerance of 24 mm, and BRepCheck rejects the cartridge
entry-chamfer face. Everything after that is garbage in, garbage out. The
crossover cut's volume reads 447 mm3 low, and the next cut (an M6 mounting
hole) returns an EMPTY shape (0 solids). CadQuery raises nothing, and OCCT
reports no error or warning. Fuzzy 1e-6 and 1e-5 do not help. With d18.0,
or any overlap outside roughly 0.5 to 1 nm, everything is correct.
Tested on OCCT 7.9.3 (Windows, Linux) and 8.0.1 with identical output.
Runs in about 3 s. --export writes the shapes after the cartridge cut
(invalid) and after the crossover cut as STEP and BREP. The STEP round trip
heals the first one; the BREP keeps it invalid.
"""
import math
import os
import sys

import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps

TAN59 = math.tan(math.radians(59))   # 118 deg drill point


def port(x, y, z, direction, bore_d, depth, cb_d, cb_h, ch, point=True, margin=2.0):
    """Revolved drilling tool: entry chamfer, spot face, bore, drill point (s = 0 at the face)."""
    rb, rc = bore_d / 2, cb_d / 2
    pts = [(0, -margin), (rc + ch + margin, -margin), (rc, ch), (rc, cb_h), (rb, cb_h), (rb, depth),
           (0, depth + (rb / TAN59 if point else 0))]
    w = cq.Vector(*direction).normalized()
    helper = cq.Vector(1, 0, 0) if abs(w.x) < 0.9 else cq.Vector(0, 1, 0)
    u = helper.cross(w).normalized()                  # radial direction (sketch X)
    plane = cq.Plane(origin=(x, y, z), xDir=u, normal=u.cross(w))   # sketch Y = drill axis
    return cq.Workplane(plane).polyline(pts).close().revolve(360, (0, 0, 0), (0, 1, 0)).val()


def vol(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s.wrapped, g, 1e-9, True)
    return g.Mass()


def run(t_cb_d, export=None):
    blk = cq.Workplane("XY").box(80, 60, 50, centered=(True, True, False))
    steps = [
        ("P port", port(-22, 8, 50, (0, 0, -1), 10, 34, 18, 2.5, 1.0)),
        ("T port", port(22, 8, 50, (0, 0, -1), 10, 44, t_cb_d, 2.5, 1.0)),
        ("cartridge R", port(0, 8, 50, (0, 0, -1), 16, 30, 22, 3.0, 1.0)),
        ("crossover CR", port(40, 8, 40, (-1, 0, 0), 6, 40, 10, 1.5, 0.5)),
        ("mount hole M3", port(32, 22, 50, (0, 0, -1), 6.6, 51, 11, 6.5, 0.0, point=False)),
    ]
    print(f"T spot face d{t_cb_d!r}")
    for name, tool in steps:
        blk = blk.cut(tool)              # CadQuery: no exception, no status
        s = blk.val()
        print(f"  after {name:14s} volume {vol(s):12.3f} mm3  valid {BRepCheck_Analyzer(s.wrapped).IsValid()}"
              f"  solids {len(s.Solids())}")
        if export and name in ("cartridge R", "crossover CR"):
            from OCP.BRepTools import BRepTools
            base = export.format(name.replace(" ", "_"))
            cq.exporters.export(blk, base + ".step")
            BRepTools.Write_s(s.wrapped, base + ".brep")   # BREP keeps the invalid topology
    return blk


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    run(18.0)
    run(18.0000015, export=os.path.join(here, "case1_after_{}") if "--export" in sys.argv else None)
