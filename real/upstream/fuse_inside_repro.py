"""Fuse(ring, body), with the ring already inside the body, returns a solid with the ring's volume.

Own geometry only (round numbers chosen for this script; no dataset geometry).

Body: a tube (inner radius R_IN, outer R_OUT, height H_TUBE) with a ring on top (inner R_IN,
outer R_MID, height H_RING) that carries two side tabs reaching out to R_OUT (|y| < T).
The body is built as the fuse of ring and tube, then ShapeUpgrade_UnifySameDomain
(faces, edges, ConcatBSplines on), as CadQuery's Workplane.union(clean=True) does.
Then a fresh copy of the same ring is fused with the body, the ring as the argument
(SetArguments) and the body as the tool (SetTools). The ring lies inside the body, so the fuse
must return the body. Truth: the closed-form body volume (tube annulus area x H_TUBE + ring area x H_RING).

Run (a few seconds):
    pip install cadquery-ocp==7.9.3.1.1
    python fuse_inside_repro.py

Every row builds new operands (BRepAlgoAPI raises operand tolerances in place) and reads the
operand tolerances before the boolean. Rows marked WRONG return a volume that differs from the
truth by more than 1e-6 relative. The script prints observations only; it does not name a cause.
"""

import math

from OCP.BOPAlgo import BOPAlgo_ArgumentAnalyzer, BOPAlgo_BOP, BOPAlgo_CheckerSI, BOPAlgo_FUSE
from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
from OCP.GC import GC_MakeArcOfCircle
from OCP.GProp import GProp_GProps
from OCP.Message import Message_Gravity
from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopAbs import TopAbs_FACE, TopAbs_SHAPE, TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
try:
    from OCP.TopTools import TopTools_ListOfShape
except ImportError:  # OCP 8 (OCCT 8.0) moved it to OCP.collections
    from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Vec

try:
    from importlib.metadata import version
    OCP_VERSION = version("cadquery-ocp")
except Exception:  # noqa: BLE001 (installed some other way)
    OCP_VERSION = "unknown"

# Dimension sets (mm): R_IN, R_MID, R_OUT, T (tab half width), H_TUBE, H_RING.
SIZES = {
    "S1": (10.0, 12.0, 14.0, 1.5, 20.0, 5.0),
    "S2": (30.0, 34.0, 40.0, 5.0, 40.0, 8.0),
    "S3": (5.0, 6.0, 8.0, 1.0, 12.0, 2.0),
}


# ---------------------------------------------------------------- geometry
def pnt(r, a, z):
    return gp_Pnt(r * math.cos(a), r * math.sin(a), z)


def arc(r, a0, a1, z):
    """Arc of radius r about the z axis, counter-clockwise from angle a0 to a1."""
    return BRepBuilderAPI_MakeEdge(
        GC_MakeArcOfCircle(pnt(r, a0, z), pnt(r, 0.5 * (a0 + a1), z), pnt(r, a1, z)).Value()).Edge()


def line(p, q):
    return BRepBuilderAPI_MakeEdge(p, q).Edge()


def circle_wire(r, z):
    c = gp_Circ(gp_Ax2(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)), r)
    return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(c).Edge()).Wire()


def prism_with_hole(outer_wire, r_hole, z0, h):
    mf = BRepBuilderAPI_MakeFace(outer_wire)
    hole = circle_wire(r_hole, z0)
    hole.Reverse()
    mf.Add(hole)
    return BRepPrimAPI_MakePrism(mf.Face(), gp_Vec(0, 0, h)).Shape()


def tube(r_in, r_out, z0, h):
    return prism_with_hole(circle_wire(r_out, z0), r_in, z0, h)


def ring_with_tabs(r_in, r_mid, r_out, t, z0, h):
    """Annulus r_in..r_mid with two tabs out to r_out where |y| < t (on +x and -x)."""
    m, o = math.asin(t / r_mid), math.asin(t / r_out)
    pi = math.pi
    edges = [
        arc(r_mid, m, pi - m, z0),
        line(pnt(r_mid, pi - m, z0), pnt(r_out, pi - o, z0)),
        arc(r_out, pi - o, pi + o, z0),
        line(pnt(r_out, pi + o, z0), pnt(r_mid, pi + m, z0)),
        arc(r_mid, pi + m, 2 * pi - m, z0),
        line(pnt(r_mid, 2 * pi - m, z0), pnt(r_out, 2 * pi - o, z0)),
        arc(r_out, 2 * pi - o, 2 * pi + o, z0),
        line(pnt(r_out, o, z0), pnt(r_mid, m, z0)),
    ]
    w = BRepBuilderAPI_MakeWire()
    for e in edges:
        w.Add(e)
    return prism_with_hole(w.Wire(), r_in, z0, h)


def chord_integral(r, t):
    """Integral of sqrt(r^2 - y^2) dy for y in [-t, t]."""
    return t * math.sqrt(r * r - t * t) + r * r * math.asin(t / r)


def truth(size):
    r_in, r_mid, r_out, t, h_tube, h_ring = size
    ring_area = math.pi * (r_mid ** 2 - r_in ** 2) + 2 * (chord_integral(r_out, t) - chord_integral(r_mid, t))
    return math.pi * (r_out ** 2 - r_in ** 2) * h_tube + ring_area * h_ring


# ---------------------------------------------------------------- OCCT calls
def lst(*shapes):
    out = TopTools_ListOfShape()
    for s in shapes:
        out.Append(s)
    return out


def fuse(arg, tool, parallel=True, fuzzy=None, two_arg=False):
    """Returns IsDone, the result and the fuzzy value in effect (None: OCCT's default is kept)."""
    if two_arg:
        op = BRepAlgoAPI_Fuse(arg, tool)
        return op.IsDone(), op.Shape(), op.FuzzyValue()
    op = BRepAlgoAPI_Fuse()
    op.SetArguments(lst(arg))
    op.SetTools(lst(tool))
    op.SetRunParallel(parallel)
    if fuzzy is not None:
        op.SetFuzzyValue(fuzzy)
    op.Build()
    return op.IsDone(), op.Shape(), op.FuzzyValue()


def clean(s, faces=True, edges=True, concat=True):
    u = ShapeUpgrade_UnifySameDomain(s, edges, faces, concat)
    u.Build()
    return u.Shape()


def volume(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s, g)
    return g.Mass()


def count(s, kind):
    e, n = TopExp_Explorer(s, kind), 0
    while e.More():
        n += 1
        e.Next()
    return n


def valid(s):
    return BRepCheck_Analyzer(s).IsValid()


def max_tol(s):
    return ShapeAnalysis_ShapeTolerance().Tolerance(s, 1, TopAbs_SHAPE)


def alerts(algo):
    out = []
    for g in (Message_Gravity.Message_Warning, Message_Gravity.Message_Fail):
        for al in algo.GetReport().GetAlerts(g):
            out.append(type(al).__name__)
    return sorted(set(out))


# ---------------------------------------------------------------- builds
def operands(size, body_clean=(True, True, True), ring_size=None):
    """A fresh (ring, body) pair; ring_size gives the second ring other dimensions than the body's."""
    r_in, r_mid, r_out, t, h_tube, h_ring = size
    body = fuse(ring_with_tabs(r_in, r_mid, r_out, t, h_tube, h_ring), tube(r_in, r_out, 0.0, h_tube))[1]
    if body_clean is not None:
        body = clean(body, *body_clean)
    rs = ring_size or size
    ring = ring_with_tabs(rs[0], rs[1], rs[2], rs[3], rs[4], rs[5])
    return ring, body


ANALYZER_MODES = ("ArgumentTypeMode", "SelfInterMode", "SmallEdgeMode", "RebuildFaceMode", "TangentMode",
                  "MergeVertexMode", "MergeEdgeMode", "ContinuityMode", "CurveOnSurfaceMode")


def row(tag, expected, ring, body, ring_first=True, **kw):
    tol_r, tol_b = max_tol(ring), max_tol(body)
    vb, vr0 = volume(body), volume(ring)
    arg, other = (ring, body) if ring_first else (body, ring)
    done, res, fz = fuse(arg, other, **kw)
    vr = volume(res)
    wrong = abs(vr - expected) > 1e-6 * expected
    print(f"  {tag + f' FuzzyValue {fz:g}':58s} body V {vb:11.3f} faces {count(body, TopAbs_FACE):2d} "
          f"tol {tol_b:.0e} | ring V {vr0:9.3f} tol {tol_r:.0e} | IsDone {done} solids {count(res, TopAbs_SOLID)} "
          f"V {vr:11.3f} valid {valid(res)}  {'WRONG' if wrong else 'right'}")
    return wrong


def checks(size):
    ring, body = operands(size)
    print(f"  cleaned body: BRepCheck valid {valid(body)}, ring valid {valid(ring)}")
    si = BOPAlgo_CheckerSI()
    si.SetArguments(lst(body))
    si.Perform()
    print(f"  BOPAlgo_CheckerSI on the body: errors {si.HasErrors()} warnings {si.HasWarnings()} {alerts(si)}")
    ring, body = operands(size)
    an = BOPAlgo_ArgumentAnalyzer()
    an.SetShape1(ring)
    an.SetShape2(body)
    for m in ANALYZER_MODES:  # all default to False; the operation type cannot be set from OCP
        setattr(an, m, True)
    on = sum(bool(getattr(an, m)) for m in ANALYZER_MODES)
    an.Perform()
    st = sorted({str(r.GetCheckStatus()).split(".")[-1] for r in an.GetCheckResult()})
    print(f"  BOPAlgo_ArgumentAnalyzer(ring, body), {on} of {len(ANALYZER_MODES)} check modes on, "
          f"operation type left at its default: faulty {an.HasFaulty()} {st}")
    ring, body = operands(size)
    bop = BOPAlgo_BOP()
    bop.AddArgument(ring)
    bop.AddTool(body)
    bop.SetOperation(BOPAlgo_FUSE)
    bop.SetRunParallel(True)
    bop.Perform()
    print(f"  BOPAlgo_BOP fuse(ring, body): errors {bop.HasErrors()} warnings {bop.HasWarnings()} {alerts(bop)} "
          f"V {volume(bop.Shape()):.3f}")


def main():
    print(f"cadquery-ocp {OCP_VERSION}")
    for name, size in SIZES.items():
        exp = truth(size)
        print(f"== {name} R_IN, R_MID, R_OUT, T, H_TUBE, H_RING = {size}; truth (closed form) V {exp:.3f}")
        for par in (True, False):
            for fz in (None, 1e-6, 1e-4):  # None: OCCT's default fuzzy value, printed as in effect
                row(f"Fuse(ring, body) parallel={par}", exp, *operands(size), parallel=par, fuzzy=fz)
        row("Fuse(ring, body) two-argument constructor", exp, *operands(size), two_arg=True)
        row("Fuse(body, ring) (other argument order)", exp, *operands(size), ring_first=False)
        row("Fuse(ring, body), body not unified", exp, *operands(size, body_clean=None))
        row("Fuse(ring, body), body unified faces only", exp, *operands(size, body_clean=(True, False, True)))
        row("Fuse(ring, body), body unified edges only", exp, *operands(size, body_clean=(False, True, True)))
        row("Fuse(ring, body), ConcatBSplines off", exp, *operands(size, body_clean=(True, True, False)))
        r_in, r_mid, r_out, t, h_tube, h_ring = size
        # rings that are not an exact copy of the body's: the result must still be the body plus what sticks out
        taller = (r_in, r_mid, r_out, t, h_tube, h_ring * 1.25)
        extra = truth(taller) - truth(size)
        row("Fuse(ring 25 % taller, body)", exp + extra, *operands(size, ring_size=taller))
        narrow = (r_in, r_mid, r_out, t * 0.5, h_tube, h_ring)
        row("Fuse(ring with tabs half as wide, body)", exp, *operands(size, ring_size=narrow))
        checks(size)


if __name__ == "__main__":
    main()
