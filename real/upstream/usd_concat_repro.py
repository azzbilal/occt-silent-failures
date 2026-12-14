"""ShapeUpgrade_UnifySameDomain with ConcatBSplines=True breaks a valid solid (synthetic shapes).

All geometry here is built from scratch: a tube with two crosswise cylindrical slots.
No dataset geometry is used.

Steps, each as CadQuery 2.8 runs a boolean (BRepAlgoAPI_*, SetRunParallel(True), Build,
then Workplane.clean: ShapeUpgrade_UnifySameDomain(s, True, True, True),
AllowInternalEdges(False)):
  1. tube: an annulus (two full circles) extruded along X;
  2. slot tool: six planar profiles in the XZ plane, two per slot quarter plus a cap,
     every arc its own circle edge, each extruded along Y; fused one by one, cleaned
     after each fuse;
  3. S = tube cut by the tool, cleaned. S is valid.
  4. Clean S again with several flag sets, and after BRepBuilderAPI_Copy.

Run (a few seconds):
    pip install cadquery==2.8.0 cadquery-ocp==7.9.3.1.1
    python usd_concat_repro.py [--out S.brep] [--r-out 40 --r-in 37 --r-slot 5 ...] [--one-circle]

The failure depends on the sizes: in a grid of tube radius 25 to 50 mm and slot radius
5 to 6.5 mm, 17 of 36 pairs fail and the rest clean correctly. With --one-circle (one
full-circle profile per slot) none of 11 sizes tried failed.
"""
import argparse
import math

import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Check, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.GProp import GProp_GProps
from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SOLID, TopAbs_VERTEX
from OCP.TopExp import TopExp_Explorer
try:
    from OCP.TopTools import TopTools_ListOfShape
except ImportError:  # OCP 8
    from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt

SIZES = dict(r_out=40.0, r_in=37.0, half_len=25.0, r_slot=5.0, slot_half=45.0)  # mm


# ---------------------------------------------------------------- sketch helpers
# A sketch plane: origin, x and y axes, normal z = x cross y (all world vectors).
TUBE_PLANE = ((0, 0, 0), (0, 0, -1), (0, 1, 0), (1, 0, 0))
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
    """Counterclockwise arc on its own circle: from `start` (a point on it), `sweep` radians."""
    ref = ((start[0] - c[0]) / r, (start[1] - c[1]) / r)
    ax = gp_Ax2(world(pl, c), gp_Dir(*pl[3]), wdir(pl, ref))
    return BRepBuilderAPI_MakeEdge(gp_Circ(ax, r), 0.0, sweep).Edge()


def line(pl, a, b):
    return BRepBuilderAPI_MakeEdge(world(pl, a), world(pl, b)).Edge()


def face(*loops):
    wires = [cq.Wire.assembleEdges([cq.Edge(e) for e in lp]) for lp in loops]
    return cq.Face.makeFromWires(wires[0], wires[1:])


def prism(f, pl, lo, hi):
    n = cq.Vector(*pl[3])
    return cq.Solid.extrudeLinear(f.translate(n * lo), n * (hi - lo)).wrapped


def ang(v):
    return math.atan2(v[1], v[0])


# ---------------------------------------------------------------- measures


def volume(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s, g, 1e-9, False)  # the default (no Eps) is off by ~2 mm3 on S
    return g.Mass()


def max_tol(s):
    t = ShapeAnalysis_ShapeTolerance()
    return max(t.Tolerance(s, 1, k) for k in (TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE))


def count(s, kind):
    e, n = TopExp_Explorer(s, kind), 0
    while e.More():
        n += 1
        e.Next()
    return n


def desc(s):
    return (f"volume {volume(s):.4f} valid {BRepCheck_Analyzer(s).IsValid()} max tol {max_tol(s):.3g} "
            f"solids {count(s, TopAbs_SOLID)} faces {count(s, TopAbs_FACE)}")


# ---------------------------------------------------------------- CadQuery's boolean and clean


def clean(s, edges=True, faces=True, concat=True):
    up = ShapeUpgrade_UnifySameDomain(s, edges, faces, concat)
    up.AllowInternalEdges(False)
    up.Build()
    return up.Shape()


def boolean(cls, a, b):
    op = cls()
    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(a)
    tools.Append(b)
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetRunParallel(True)
    op.Build()
    assert op.IsDone()
    return clean(op.Shape())


# ---------------------------------------------------------------- the part


def slot_profiles(R, r, sign):
    """Three profiles for the slot circle (radius r) centred on the tube outline circle (radius R)
    at sketch (0, sign * R): two quarters split by the vertical through the centre, and the cap
    outside the outline. Every arc is its own circle edge."""
    pl = SLOT_PLANE
    pz = R - r * r / (2 * R)               # outline and slot circles meet at (+-px, sign * pz)
    px = math.sqrt(R * R - pz * pz)
    C, B = (0.0, sign * R), (0.0, sign * (R - r))
    Pl, Pr = (-px, sign * pz), (px, sign * pz)
    th = ang((px, pz)) - ang((0, R))         # half angle of the outline arc inside the slot (< 0)
    th = abs(th)
    q = math.pi / 2 - math.asin((R - pz) / r)  # quarter arc sweep, from a meeting point to B
    cap = 2 * math.pi - 2 * q                 # the rest of the slot circle
    if sign > 0:
        quarter_l = [arc(pl, C, r, Pl, q), line(pl, B, C), arc(pl, (0, 0), R, C, th)]
        quarter_r = [arc(pl, (0, 0), R, Pr, th), line(pl, B, C), arc(pl, C, r, B, q)]
        cap_f = [arc(pl, (0, 0), R, C, th), arc(pl, C, r, Pr, cap), arc(pl, (0, 0), R, Pr, th)]
    else:
        quarter_l = [arc(pl, (0, 0), R, Pl, th), line(pl, C, B), arc(pl, C, r, B, q)]
        quarter_r = [arc(pl, C, r, Pr, q), line(pl, C, B), arc(pl, (0, 0), R, C, th)]
        cap_f = [arc(pl, (0, 0), R, C, th), arc(pl, C, r, Pl, cap), arc(pl, (0, 0), R, Pl, th)]
    return [face(quarter_l), face(quarter_r), face(cap_f)]


def build(d, one_circle=False):
    R, Ri, r = d["r_out"], d["r_in"], d["r_slot"]
    tube = prism(face([circle(TUBE_PLANE, (0, 0), R)], [circle(TUBE_PLANE, (0, 0), Ri)]),
                 TUBE_PLANE, -d["half_len"], d["half_len"])
    if one_circle:
        faces = [face([circle(SLOT_PLANE, (0, s * R), r)]) for s in (1, -1)]
    else:
        faces = slot_profiles(R, r, +1) + slot_profiles(R, r, -1)
    prisms = [prism(f, SLOT_PLANE, -d["slot_half"], d["slot_half"]) for f in faces]
    tool = prisms[0]
    for p in prisms[1:]:
        tool = boolean(BRepAlgoAPI_Fuse, tool, p)
    return tube, tool, boolean(BRepAlgoAPI_Cut, tube, tool)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="write S (the input of the failing clean) as BREP")
    ap.add_argument("--one-circle", action="store_true", help="one full-circle profile per slot (does not fail)")
    for k, v in SIZES.items():
        ap.add_argument("--" + k.replace("_", "-"), type=float, default=v)
    a = ap.parse_args()
    d = {k: getattr(a, k) for k in SIZES}
    import OCP
    print("OCP", OCP.__version__, "| cadquery", cq.__version__)
    print("sizes", d, "| one circle" if a.one_circle else "")
    tube, tool, s = build(d, a.one_circle)
    print("tube   ", desc(tube))
    print("tool   ", desc(tool))
    print("S      ", desc(s), "| BRepAlgoAPI_Check", BRepAlgoAPI_Check(s, True, True).IsValid())
    if a.out:
        BRepTools.Write_s(s, a.out)
        print("wrote", a.out)
    for flags in [(True, True, True), (False, True, True), (True, True, False), (False, True, False)]:
        print("clean(S, UnifyEdges %s, UnifyFaces %s, ConcatBSplines %s):" % flags, desc(clean(s, *flags)))
    print("clean(Copy(S)):        ", desc(clean(BRepBuilderAPI_Copy(s).Shape())))
    print("clean(Copy(S, False)): ", desc(clean(BRepBuilderAPI_Copy(s, False).Shape())))

    # What a CadQuery user sees: the next Workplane operation on S, here a small notch at the
    # tube end, far from the slots. Workplane.cut(clean=True) is CadQuery's default.
    R = d["r_out"]
    box = cq.Solid.makeBox(6, 4, 4, cq.Vector(d["half_len"] - 5, R - 3, -2))
    for c in (True, False):
        r = cq.Workplane().add(cq.Solid(s)).cut(box, clean=c).val().wrapped
        print(f"Workplane.cut(notch, clean={c}):", desc(r))


if __name__ == "__main__":
    main()
