"""safe_thicken(), a thickening of one face that refuses to return an inside-out solid.

This is a copy of the project's own module for the demos in this folder; only this docstring and one
comment differ (a test in the full project checks that the code stays the same).

    from safe_thicken import safe_thicken
    solid, info = safe_thicken(face, offset)        # raises ThickenFailed when no rung passes the gate

Sign convention (this module's own; OCCT documents none for MakeThickSolidBySimple): the solid lies on
the side the face normal points to (face orientation included) when offset > 0, on the other side when
offset < 0, between the face and its parallel at distance |offset|.

Order: the plain BRepOffsetAPI_MakeThickSolid.MakeThickSolidBySimple first; if its result fails the gate,
the repair rungs below in order; the first result that passes the gate is returned with its rung name.
The gate (gate()) needs no exact volume: BRepCheck valid, exactly one solid, GProp volume > 0, a point at
mid-thickness along the face normal (at the middle of the face's UV bounds, which must lie on the face)
classified IN, a point past the parallel face classified OUT, and a common with a box 1 mm larger than the
bounding box whose volume equals the solid's within REL. With `expected` given (finite, > 0), the volume
and the common's volume must both be within REL of `expected` instead. Every rung starts from a fresh
face copy and a fresh build (booleans and fixes may change shapes in place), so the caller's face is
never changed.

Rungs (OCP names confirmed on cadquery-ocp 7.9.3.1.1 and 8.0.1.1.0):
  a1_orient   BRepLib.OrientClosedSolid_s on the solid of the plain build (it changes its argument, a copy)
  a2_shapefix ShapeFix_Solid(solid).Perform(), then .Solid() (Perform's return value is not used: it can be
              False while Solid() differs from the input; only the gate decides)
  b_revface   MakeThickSolidBySimple on the reversed face with the negated offset (same side by the convention)
  c1_byjoin   BRepOffsetAPI_MakeThickSolid.MakeThickSolidByJoin(face, no closing faces, offset, JOIN_SETTINGS)
              (on the 81 inside-out faces we tested it returned a shell, 0 solids, on 7.9.3 and 8.0.1:
              kept to show it)
  c2_thicken  BRepOffset_MakeOffset with thickening on (CadQuery Face.thicken's call; THICKEN_SETTINGS)
  d_prism     planar faces only: BRepPrimAPI_MakePrism of the face along normal * offset
"""
from __future__ import annotations

import math
import sys
import time

REL = 1e-9            # relative volume tolerance
TOL = 1e-6            # offset tolerance for the join and thicken calls (as composite_probe.thicken)
JOIN_SETTINGS = "Tol 1e-6, BRepOffset_Skin, Intersection False, SelfInter False, GeomAbs_Arc, RemoveIntEdges False"
THICKEN_SETTINGS = "Tol 1e-6, BRepOffset_Skin, Intersection False, SelfInter False, GeomAbs_Intersection, Thickening True"
RUNGS = ("a1_orient", "a2_shapefix", "b_revface", "c1_byjoin", "c2_thicken", "d_prism")


class ThickenFailed(RuntimeError):
    """No rung passed the gate; .info holds every attempt."""

    def __init__(self, info: dict):
        super().__init__(f"no rung passed the gate: {[(a['rung'], a['why']) for a in info['tried']]}")
        self.info = info


# ------------------------------------------------------------------ small OCP helpers (lazy imports)
def _copy(shape):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    return BRepBuilderAPI_Copy(shape, True, False).Shape()


def _static(owner, name: str):
    """OCP 7.9 binds static functions as name_s; OCP 8 binds TopoDS as a namespace with plain names."""
    return getattr(owner, name + "_s", None) or getattr(owner, name)


def api_names() -> dict:
    """The attribute each call resolved to on this OCP (recorded per run for the item's name check)."""
    from OCP.BRepLib import BRepLib
    from OCP.TopoDS import TopoDS
    out = {}
    for o, n in ((TopoDS, "Face"), (TopoDS, "Solid"), (BRepLib, "OrientClosedSolid")):
        owner = f"{o.__name__.split('.')[-1]} ({'module' if isinstance(o, type(sys)) else 'class'})"
        out[f"{owner}.{n}"] = n + "_s" if getattr(o, n + "_s", None) is not None else n
    return out


def _face(shape):
    from OCP.TopoDS import TopoDS
    return _static(TopoDS, "Face")(shape)


def solids(shape) -> list:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    solid = _static(TopoDS, "Solid")
    out, e = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while e.More():
        out.append(solid(e.Current()))
        e.Next()
    return out


def volume(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g, 1e-9, False)  # eps 1e-9 as occt_side and L2-26/L2-27
    return g.Mass()


def state(shape, p) -> str:
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.gp import gp_Pnt
    return str(BRepClass3d_SolidClassifier(shape, gp_Pnt(*p), 1e-7).State()).split(".")[-1].replace("TopAbs_", "")


def common_with_box(shape) -> float | None:
    """The later boolean of L2-27: common with a box 1 mm larger than the bounding box on every side."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.Bnd import Bnd_Box
    from OCP.gp import gp_Pnt
    bb = Bnd_Box()
    BRepBndLib.Add_s(shape, bb)
    a, b = bb.CornerMin(), bb.CornerMax()
    box = BRepPrimAPI_MakeBox(gp_Pnt(a.X() - 1, a.Y() - 1, a.Z() - 1), gp_Pnt(b.X() + 1, b.Y() + 1, b.Z() + 1)).Shape()
    op = BRepAlgoAPI_Common(shape, box)  # L27: IsDone only, no HasErrors on OCP 7.9
    return volume(op.Shape()) if op.IsDone() else None


def face_frame(face):
    """(point, unit normal with the face orientation, planar?) at the middle of the face's UV bounds, or
    None when that point does not lie on the face."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TopAbs import TopAbs_IN, TopAbs_REVERSED
    from OCP.gp import gp_Pnt2d
    s = BRepAdaptor_Surface(face)
    u = (s.FirstUParameter() + s.LastUParameter()) / 2
    v = (s.FirstVParameter() + s.LastVParameter()) / 2
    if BRepClass_FaceClassifier(face, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:
        return None
    pr = BRepLProp_SLProps(s, u, v, 1, 1e-9)
    if not pr.IsNormalDefined():
        return None
    n = pr.Normal()
    if face.Orientation() == TopAbs_REVERSED:
        n.Reverse()
    p = pr.Value()
    return (p.X(), p.Y(), p.Z()), (n.X(), n.Y(), n.Z()), s.GetType() == GeomAbs_Plane


def probe_points(face, offset: float):
    """Mid-thickness point (expected IN) and a point past the parallel face (expected OUT), or None."""
    fr = face_frame(face)
    if fr is None:
        return None
    p, n, _ = fr
    far = offset + math.copysign(max(abs(offset), 1.0), offset)  # as composite_probe: past by max(t, 1)
    return (tuple(p[i] + n[i] * offset / 2 for i in range(3)), tuple(p[i] + n[i] * far for i in range(3)))


# ------------------------------------------------------------------ the gate
def gate(shape, points, expected: float | None = None, rel: float = REL) -> dict:
    """Measure and decide. points = (inside, outside). ok is True only when every check holds."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    check_expected(expected)
    m = dict(ok=False, why="")
    if shape is None or shape.IsNull():
        return dict(m, why="no shape")
    m["solids"] = len(solids(shape))
    m["valid"] = BRepCheck_Analyzer(shape).IsValid()
    m["v"] = volume(shape)
    if points is None:
        return dict(m, why="no probe point on the face")
    m["in"], m["out"] = state(shape, points[0]), state(shape, points[1])
    m["common"] = common_with_box(shape)
    ref = expected if expected is not None else abs(m["v"])
    fails = []
    if m["solids"] != 1:
        fails.append("solids")
    if not m["valid"]:
        fails.append("invalid")
    if not (math.isfinite(m["v"]) and m["v"] > 0):
        fails.append("nonpositive")
    if expected is not None and not within(m["v"], expected, rel):
        fails.append("volume")
    if m["in"] != "IN" or m["out"] != "OUT":
        fails.append("probe")
    if m["common"] is None or not within(m["common"], ref, rel):
        fails.append("common")
    return dict(m, ok=not fails, why=",".join(fails))


def within(v: float, ref: float, rel: float) -> bool:
    """|v - ref| <= rel |ref| with both finite and ref not 0 (Codex r1: NaN and inf passed a '>' test)."""
    return math.isfinite(v) and math.isfinite(ref) and ref != 0 and abs(v - ref) <= rel * abs(ref)


def check_expected(expected: float | None) -> None:
    if expected is not None and not (math.isfinite(expected) and expected > 0):
        raise ValueError(f"expected volume must be finite and > 0, got {expected!r}")


# ------------------------------------------------------------------ builds (each returns (shape or None, note))
def plain(face, offset: float):
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    m = BRepOffsetAPI_MakeThickSolid()
    m.MakeThickSolidBySimple(face, offset)
    m.Build()
    if not m.IsDone():
        return None, "IsDone False"
    return m.Shape(), ""


def _one_solid_of_plain(face, offset):
    s, note = plain(face, offset)
    if s is None:
        return None, f"plain build: {note}"
    ss = solids(s)
    if len(ss) != 1:
        return None, f"plain build has {len(ss)} solids"
    return ss[0], ""


def rung_a1_orient(face, offset):
    from OCP.BRepLib import BRepLib
    sol, note = _one_solid_of_plain(face, offset)
    if sol is None:
        return None, note
    ret = _static(BRepLib, "OrientClosedSolid")(sol)
    return sol, f"OrientClosedSolid returned {ret}"


def rung_a2_shapefix(face, offset):
    from OCP.ShapeFix import ShapeFix_Solid
    sol, note = _one_solid_of_plain(face, offset)
    if sol is None:
        return None, note
    f = ShapeFix_Solid(sol)
    ret = f.Perform()
    return f.Solid(), f"Perform returned {ret}"


def rung_b_revface(face, offset):
    return plain(_face(face.Reversed()), -offset)


def rung_c1_byjoin(face, offset):
    from OCP.BRepOffset import BRepOffset_Mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
    from OCP.GeomAbs import GeomAbs_Arc
    try:
        from OCP.TopTools import TopTools_ListOfShape
    except ImportError:  # L20: OCP 8 moved it
        from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
    m = BRepOffsetAPI_MakeThickSolid()
    m.MakeThickSolidByJoin(face, TopTools_ListOfShape(), offset, TOL, BRepOffset_Mode.BRepOffset_Skin, False, False,
                           GeomAbs_Arc, False)
    m.Build()
    if not m.IsDone():
        return None, "IsDone False"
    s = m.Shape()
    return s, f"returns {str(s.ShapeType()).split('.')[-1].replace('TopAbs_', '')}"


def rung_c2_thicken(face, offset):
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Mode
    from OCP.GeomAbs import GeomAbs_Intersection
    b = BRepOffset_MakeOffset()
    b.Initialize(face, offset, TOL, BRepOffset_Mode.BRepOffset_Skin, False, False, GeomAbs_Intersection, True)
    b.MakeOffsetShape()
    if not b.IsDone():
        return None, f"IsDone False {str(b.Error()).split('.')[-1]}"
    return b.Shape(), ""


def rung_d_prism(face, offset):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Vec
    fr = face_frame(face)
    if fr is None:
        return None, "no frame point on the face"
    _, n, planar = fr
    if not planar:
        return None, "n/a: face not planar"
    mk = BRepPrimAPI_MakePrism(face, gp_Vec(n[0] * offset, n[1] * offset, n[2] * offset))
    if not mk.IsDone():
        return None, "IsDone False"
    return mk.Shape(), ""


BUILDERS = {"plain": plain, "a1_orient": rung_a1_orient, "a2_shapefix": rung_a2_shapefix,
            "b_revface": rung_b_revface, "c1_byjoin": rung_c1_byjoin, "c2_thicken": rung_c2_thicken,
            "d_prism": rung_d_prism}


def attempt(name: str, face, offset: float, points, expected=None, keep_copy: bool = False) -> dict:
    """One build on a fresh copy of the face, then the gate. A raise is a failed attempt, not an abort.
    keep_copy: also return in 'copy' a copy of the result made before the gate (whose common may change
    the result in place, L19), for a second, independent measurement."""
    t0 = time.perf_counter()
    try:
        s, note = BUILDERS[name](_face(_copy(face)), offset)
    except Exception as e:  # noqa: BLE001 - OCCT raises Standard_Failure subclasses
        s, note = None, f"raised {type(e).__name__}"
    t_build = time.perf_counter() - t0
    copy = _copy(s) if keep_copy and s is not None and not s.IsNull() else None
    t1 = time.perf_counter()
    try:
        g = gate(s, points, expected)
    except Exception as e:  # noqa: BLE001
        g = dict(ok=False, why=f"gate raised {type(e).__name__}")
    return dict(g, rung=name, note=note, shape=s, copy=copy, build_s=t_build, gate_s=time.perf_counter() - t1)


def safe_thicken(face, offset: float, expected: float | None = None):
    """Thicken `face` by `offset` (sign convention in the module docstring). Returns (solid, info) where
    info['rung'] is 'plain' or the repair rung used and info['tried'] lists every attempt. Raises
    ThickenFailed when no build passes the gate; never returns a solid that failed it."""
    if not (math.isfinite(offset) and offset != 0):
        raise ValueError(f"offset must be finite and not 0, got {offset!r}")
    check_expected(expected)  # Codex r1: NaN or inf passed every volume comparison
    points = probe_points(face, offset)
    tried = []
    for name in ("plain",) + RUNGS:
        a = attempt(name, face, offset, points, expected)
        a.pop("copy")
        shape = a.pop("shape")
        tried.append(a)
        if a["ok"]:
            return shape, dict(rung=name, tried=tried)
    raise ThickenFailed(dict(rung=None, tried=tried))
