"""Which input edges and faces does UnifySameDomain(ConcatBSplines True) merge into the bad sub-shapes?

    python usd_diag.py BREP [TOL]

Cleans BREP as CadQuery does (UnifySameDomain(s, True, True, True), AllowInternalEdges False) and lists
every result edge and vertex with tolerance above TOL (default 1e-3 mm), then, through the algorithm's
history, the input edges it was made from (curve type, length, tolerance, vertex positions) and the
input faces around them (surface type). Also lists result faces made from more than one input face.
Facts for a synthetic repro (raw.brep itself is dataset-derived and cannot be posted, L12).
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05

from pathlib import Path  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))


def main(args):
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.GCPnts import GCPnts_AbscissaPoint
    from OCP.GeomAbs import GeomAbs_CurveType, GeomAbs_SurfaceType
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape
    from OCP.TopoDS import TopoDS, TopoDS_Shape

    lim = float(args[1]) if len(args) > 1 else 1e-3
    s = TopoDS_Shape()
    BRepTools.Read_s(s, args[0], BRep_Builder())
    up = ShapeUpgrade_UnifySameDomain(s, True, True, True)
    up.AllowInternalEdges(False)
    up.Build()
    r = up.Shape()
    hist = up.History()

    def emap(shape, kind):
        m = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(shape, kind, m)
        return [m.FindKey(i) for i in range(1, m.Extent() + 1)]

    def ctype(e):
        return GeomAbs_CurveType(BRepAdaptor_Curve(TopoDS.Edge_s(e)).GetType()).name

    def stype(f):
        return GeomAbs_SurfaceType(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()).name

    def pnt(v):
        p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))
        return f"({p.X():.4f}, {p.Y():.4f}, {p.Z():.4f})"

    def length(e):
        try:
            return GCPnts_AbscissaPoint.Length_s(BRepAdaptor_Curve(TopoDS.Edge_s(e)))
        except Exception:
            return float("nan")

    in_edges, in_faces = emap(s, TopAbs_EDGE), emap(s, TopAbs_FACE)
    e2f = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(s, TopAbs_EDGE, TopAbs_FACE, e2f)
    print(f"input: {len(in_edges)} edges, {len(in_faces)} faces; result: "
          f"{len(emap(r, TopAbs_EDGE))} edges, {len(emap(r, TopAbs_FACE))} faces")

    def sources(res_sub, inputs):
        out = []
        for x in inputs:
            mods = hist.Modified(x)
            if any(m.IsSame(res_sub) for m in mods):
                out.append(x)
        return out

    def face_index(f):
        return next(i for i, g in enumerate(in_faces) if g.IsSame(f))

    for i, v in enumerate(emap(r, TopAbs_VERTEX)):
        t = BRep_Tool.Tolerance_s(TopoDS.Vertex_s(v))
        if t > lim:
            print(f"result vertex {i} at {pnt(v)} tol {t:.3g}")
    for i, e in enumerate(emap(r, TopAbs_EDGE)):
        t = BRep_Tool.Tolerance_s(TopoDS.Edge_s(e))
        if t <= lim:
            continue
        vs = emap(e, TopAbs_VERTEX)
        print(f"result edge {i}: {ctype(e)} tol {t:.3g} length {length(e):.6g} vertices {[pnt(v) for v in vs]}")
        for x in sources(e, in_edges):
            fs = e2f.FindFromKey(x)
            faces = [f"face {face_index(f)} {stype(f)}" for f in fs]
            xv = emap(x, TopAbs_VERTEX)
            k = next(j for j, g in enumerate(in_edges) if g.IsSame(x))
            print(f"    from input edge {k}: {ctype(x)} length {length(x):.6g} "
                  f"tol {BRep_Tool.Tolerance_s(TopoDS.Edge_s(x)):.3g} vertices {[pnt(v) for v in xv]} faces {faces}")
    from OCP.BRepTools import BRepTools as BT
    from OCP.TopAbs import TopAbs_Orientation

    def fdesc(g):
        a = BRepAdaptor_Surface(TopoDS.Face_s(g))
        u0, u1, v0, v1 = BT.UVBounds_s(TopoDS.Face_s(g))
        txt = (f"{stype(g)} {TopAbs_Orientation(g.Orientation()).name} u [{u0:.6f}, {u1:.6f}] v [{v0:.6f}, {v1:.6f}] "
               f"tol {BRep_Tool.Tolerance_s(TopoDS.Face_s(g)):.3g}")
        if stype(g) == "GeomAbs_Cylinder":
            c = a.Cylinder()
            ax = c.Position()
            o, d, x = ax.Location(), ax.Direction(), ax.XDirection()
            txt += (f" R {c.Radius():.6f} loc ({o.X():.6f}, {o.Y():.6f}, {o.Z():.6f}) dir ({d.X():.6f}, {d.Y():.6f}, "
                    f"{d.Z():.6f}) xdir ({x.X():.6f}, {x.Y():.6f}, {x.Z():.6f}) direct {ax.Direct()}")
        # no surface identity here: Python id() of a handle wrapper says nothing about sharing (blind check
        # 2026-12-03 found faces 5 and 6 share one surface object)
        txt += f" {BRep_Tool.Surface_s(TopoDS.Face_s(g)).DynamicType().Name()}"
        return txt

    for i, f in enumerate(emap(r, TopAbs_FACE)):
        src = sources(f, in_faces)
        if len(src) > 1:
            print(f"result face {i} {stype(f)} from input faces {[face_index(g) for g in src]} "
                  f"({', '.join(sorted({stype(g) for g in src}))})")
            print(f"    result: {fdesc(f)}")
            for g in src:
                print(f"    input face {face_index(g)}: {fdesc(g)}")
                for e in emap(g, TopAbs_EDGE):
                    ev = emap(e, TopAbs_VERTEX)
                    print(f"        edge {ctype(e)} len {length(e):.6g} tol {BRep_Tool.Tolerance_s(TopoDS.Edge_s(e)):.3g} "
                          f"vertices {[pnt(v) for v in ev]}")
    for i, v in enumerate(emap(r, TopAbs_VERTEX)):
        if BRep_Tool.Tolerance_s(TopoDS.Vertex_s(v)) > lim:
            v2f = TopTools_IndexedDataMapOfShapeListOfShape()
            TopExp.MapShapesAndAncestors_s(r, TopAbs_VERTEX, TopAbs_FACE, v2f)
            fs = v2f.FindFromKey(v)
            print(f"bad vertex {i} lies on result faces {[j for j, g in enumerate(emap(r, TopAbs_FACE)) if any(g.IsSame(x) for x in fs)]}")


if __name__ == "__main__":
    main(sys.argv[1:])
