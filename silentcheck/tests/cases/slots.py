"""Own geometry: a tube (radius 40 and 37 mm, 50 mm long) with two crosswise slots (radius 5 mm)
that break into the bore. Every slot profile is split in three faces, each arc its own circle
edge; the profiles are extruded, fused one by one and cleaned after each fuse, then cut from the
tube and cleaned: S. S is valid. Cleaning S again (UnifySameDomain with ConcatBSplines on, as
CadQuery's Shape.clean() does) returns an invalid shape with a much larger volume, and so does
the next Workplane.cut on S with clean on (the default).
"""
import math

import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

try:
    from OCP.TopTools import TopTools_ListOfShape
except ImportError:  # OCP 8
    from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape

R_OUT, R_IN, HALF_LEN, R_SLOT, SLOT_HALF = 40.0, 37.0, 25.0, 5.0, 45.0
TUBE_PLANE = ((0, 0, 0), (0, 0, -1), (0, 1, 0), (1, 0, 0))   # origin, x, y, normal
SLOT_PLANE = ((0, 0, 0), (1, 0, 0), (0, 0, -1), (0, 1, 0))


def world(pl, uv):
    o, x, y, _ = pl
    return gp_Pnt(*(o[i] + uv[0] * x[i] + uv[1] * y[i] for i in range(3)))


def wdir(pl, uv):
    _, x, y, _ = pl
    return gp_Dir(*(uv[0] * x[i] + uv[1] * y[i] for i in range(3)))


def circle(pl, c, r):
    return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(world(pl, c), gp_Dir(*pl[3]), wdir(pl, (1, 0))), r)).Edge()


def arc(pl, c, r, start, sweep):
    ref = ((start[0] - c[0]) / r, (start[1] - c[1]) / r)
    return BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(world(pl, c), gp_Dir(*pl[3]), wdir(pl, ref)), r), 0.0, sweep).Edge()


def line(pl, a, b):
    return BRepBuilderAPI_MakeEdge(world(pl, a), world(pl, b)).Edge()


def face(*loops):
    wires = [cq.Wire.assembleEdges([cq.Edge(e) for e in lp]) for lp in loops]
    return cq.Face.makeFromWires(wires[0], wires[1:])


def prism(f, pl, lo, hi):
    n = cq.Vector(*pl[3])
    return cq.Solid.extrudeLinear(f.translate(n * lo), n * (hi - lo))


def slot_profiles(R, r, sign):
    pl = SLOT_PLANE
    pz = R - r * r / (2 * R)
    px = math.sqrt(R * R - pz * pz)
    C, B = (0.0, sign * R), (0.0, sign * (R - r))
    Pl, Pr = (-px, sign * pz), (px, sign * pz)
    th = abs(math.atan2(pz, px) - math.atan2(R, 0))
    q = math.pi / 2 - math.asin((R - pz) / r)
    cap = 2 * math.pi - 2 * q
    if sign > 0:
        ql = [arc(pl, C, r, Pl, q), line(pl, B, C), arc(pl, (0, 0), R, C, th)]
        qr = [arc(pl, (0, 0), R, Pr, th), line(pl, B, C), arc(pl, C, r, B, q)]
        cf = [arc(pl, (0, 0), R, C, th), arc(pl, C, r, Pr, cap), arc(pl, (0, 0), R, Pr, th)]
    else:
        ql = [arc(pl, (0, 0), R, Pl, th), line(pl, C, B), arc(pl, C, r, B, q)]
        qr = [arc(pl, C, r, Pr, q), line(pl, C, B), arc(pl, (0, 0), R, C, th)]
        cf = [arc(pl, (0, 0), R, C, th), arc(pl, C, r, Pl, cap), arc(pl, (0, 0), R, Pl, th)]
    return [face(ql), face(qr), face(cf)]


def occt_clean(s):
    up = ShapeUpgrade_UnifySameDomain(s, True, True, True)
    up.AllowInternalEdges(False)
    up.Build()
    return up.Shape()


def occt_boolean(cls, a, b):
    """A boolean and a clean as CadQuery 2.8 runs them, called on OCCT directly: S built through
    CadQuery's Shape API instead comes out different (its clean keeps 8 faces and does not fail)."""
    op = cls()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(a)
    tools.Append(b)
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetRunParallel(True)
    op.Build()
    return occt_clean(op.Shape())


def build_s():
    tube = prism(face([circle(TUBE_PLANE, (0, 0), R_OUT)], [circle(TUBE_PLANE, (0, 0), R_IN)]),
                 TUBE_PLANE, -HALF_LEN, HALF_LEN).wrapped
    prisms = [prism(f, SLOT_PLANE, -SLOT_HALF, SLOT_HALF).wrapped
              for f in slot_profiles(R_OUT, R_SLOT, +1) + slot_profiles(R_OUT, R_SLOT, -1)]
    tool = prisms[0]
    for p in prisms[1:]:
        tool = occt_boolean(BRepAlgoAPI_Fuse, tool, p)
    return cq.Solid(occt_boolean(BRepAlgoAPI_Cut, tube, tool))


def notch():
    return cq.Solid.makeBox(6, 4, 4, cq.Vector(HALF_LEN - 5, R_OUT - 3, -2))
