"""Shared helpers for the OCCT silent-failure hunt.

Three things live here:

1. `Ops`: the operations under test (boolean cut and fuse, fillet, shell),
   driven through OCP exactly as CadQuery 2.8 drives them, but recording
   IsDone, HasErrors and HasWarnings for every call. CadQuery's boolean
   wrapper calls Build() and returns Shape() without looking at HasErrors(),
   so "no exception from CadQuery" is not the same as "OCCT reported success".
   An operation counts as successful here only when OCCT itself says so.

2. Signed distance primitives in numpy. Each part also describes its design
   intent as a signed distance function (negative inside). It is built from
   the same parameters as the CAD model but never touches the OCCT result.
   Primitives are exact distances, and they are combined with min/max, which
   keeps |f| <= true distance, which is all the integrator needs.

3. `sdf_volume`: adaptive octree integration of such a function. Cells whose
   centre distance exceeds the half diagonal are wholly inside or outside and
   are counted exactly; boundary cells are split down to `h_min`, where the
   cell fraction is estimated as clip(0.5 - d/h, 0, 1), exact for a plane
   normal to an axis. This is the independent "volume from construction".
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

# --------------------------------------------------------------------------
# 1. Operations under test
# --------------------------------------------------------------------------


@dataclass
class Ops:
    """Run OCCT operations the way CadQuery does and record their status."""

    clean: bool = True              # CadQuery's Workplane default (clean=True)
    log: list[dict] = field(default_factory=list)

    def _record(self, name: str, builder, extra: dict | None = None) -> None:
        rec = {"op": name, "done": bool(builder.IsDone())}
        if extra:
            rec.update(extra)
        self.log.append(rec)

    def _unify(self, shape):
        """CadQuery's Shape.clean(): ShapeUpgrade_UnifySameDomain(s, True, True, True)."""
        if not self.clean:
            return shape
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain

        up = ShapeUpgrade_UnifySameDomain(shape, True, True, True)
        up.AllowInternalEdges(False)
        up.Build()
        return up.Shape()

    def _boolean(self, name: str, op, a, b, operation):
        """BRepAlgoAPI exactly as CadQuery's _bool_op, plus a BOPAlgo_BOP twin for warnings.

        OCP 7.9 does not bind HasErrors/HasWarnings on BRepAlgoAPI_*. In OCCT,
        BRepAlgoAPI_BuilderAlgo::Build leaves IsDone() false whenever the
        algorithm has errors, so IsDone carries the error status. Warnings are
        read from a BOPAlgo_BOP run on the same arguments, which exposes them.
        """
        from OCP.BOPAlgo import BOPAlgo_BOP
        from OCP.TopTools import TopTools_ListOfShape

        args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
        args.Append(a)
        tools.Append(b)
        op.SetArguments(args)
        op.SetTools(tools)
        op.SetRunParallel(True)    # as CadQuery does
        op.Build()
        twin = BOPAlgo_BOP()
        twin.AddArgument(a)
        twin.AddTool(b)
        twin.SetOperation(operation)
        twin.SetRunParallel(True)
        twin.Perform()
        res = op.Shape()
        # volume bookkeeping: a cut removes between 0 and the tool volume, a
        # common is no larger than either input, a fuse lies between the larger
        # input and the sum. Any boolean outside these bounds is wrong whatever
        # its status flags say.
        va, vb, vr = shape_volume(a), shape_volume(b), shape_volume(res)
        self._record(name, op, {"errors": bool(twin.HasErrors()) or not op.IsDone(),
                                "warnings": bool(twin.HasWarnings()),
                                "kind": BOPAlgo_Operation_name(operation),
                                "v_args": va, "v_tool": vb, "v_res": vr,
                                "vol_inconsistent": volume_inconsistent(operation, va, vb, vr)})
        return self._unify(res)

    def cut(self, a, b, label: str = "cut"):
        from OCP.BOPAlgo import BOPAlgo_Operation
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut

        return self._boolean(label, BRepAlgoAPI_Cut(), a, b, BOPAlgo_Operation.BOPAlgo_CUT)

    def fuse(self, a, b, label: str = "fuse"):
        from OCP.BOPAlgo import BOPAlgo_Operation
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse

        return self._boolean(label, BRepAlgoAPI_Fuse(), a, b, BOPAlgo_Operation.BOPAlgo_FUSE)

    def common(self, a, b, label: str = "common"):
        from OCP.BOPAlgo import BOPAlgo_Operation
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Common

        return self._boolean(label, BRepAlgoAPI_Common(), a, b, BOPAlgo_Operation.BOPAlgo_COMMON)

    def fillet(self, shape, radius: float, edges, label: str = "fillet"):
        """CadQuery Mixin3D.fillet: BRepFilletAPI_MakeFillet, Add(radius, e), Shape()."""
        from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet

        fb = BRepFilletAPI_MakeFillet(shape)
        n = 0
        for e in edges:
            fb.Add(radius, e)
            n += 1
        if n == 0:
            raise RuntimeError(f"{label}: no edges selected")
        fb.Build()
        self._record(label, fb, {"edges": n})
        if not fb.IsDone():
            raise RuntimeError(f"{label}: BRepFilletAPI_MakeFillet not done")
        return fb.Shape()

    def shell(self, shape, faces, thickness: float, label: str = "shell",
              tolerance: float = 1e-4, join: str = "arc"):
        """CadQuery Mixin3D.shell with a non-empty face list (MakeThickSolidByJoin)."""
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
        from OCP.GeomAbs import GeomAbs_JoinType
        from OCP.TopTools import TopTools_ListOfShape

        lst = TopTools_ListOfShape()
        for f in faces:
            lst.Append(f)
        sb = BRepOffsetAPI_MakeThickSolid()
        kind = GeomAbs_JoinType.GeomAbs_Arc if join == "arc" else GeomAbs_JoinType.GeomAbs_Intersection
        sb.MakeThickSolidByJoin(shape, lst, thickness, tolerance, Intersection=True, Join=kind)
        sb.Build()
        extra = {}
        try:
            extra["offset_error"] = int(sb.MakeOffset().Error())   # BRepOffset_Error, 0 = NoError
        except Exception:
            pass
        self._record(label, sb, extra)
        if not sb.IsDone():
            raise RuntimeError(f"{label}: BRepOffsetAPI_MakeThickSolid not done")
        return sb.Shape()

    @property
    def all_ok(self) -> bool:
        """OCCT reported success for every operation (IsDone and no error status)."""
        for r in self.log:
            if not r["done"] or r.get("errors") or r.get("offset_error", 0) != 0:
                return False
        return True

    @property
    def any_warning(self) -> bool:
        return any(r.get("warnings") for r in self.log)

    @property
    def inconsistent_ops(self) -> list[str]:
        return [f"{r['op']} (args {r['v_args']:.6f}, tool {r['v_tool']:.6f} -> {r['v_res']:.6f} mm3)"
                for r in self.log if r.get("vol_inconsistent")]


def shape_volume(shape) -> float:
    """Volume by adaptive integration (relative eps 1e-9).

    The default BRepGProp.VolumeProperties uses fixed Gauss points and was
    measured to be off by up to ~1e-3 mm3 on these ~2e5 mm3 parts, which is
    larger than the slivers the feature checks look for.
    """
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    if shape.IsNull():
        return 0.0
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g, 1e-9, True)
    return g.Mass()


def BOPAlgo_Operation_name(operation) -> str:
    return str(operation).split(".")[-1].replace("BOPAlgo_", "").lower()


def volume_inconsistent(operation, va: float, vb: float, vr: float) -> bool:
    """Is a boolean result volume outside the bounds any correct result must satisfy?"""
    kind = BOPAlgo_Operation_name(operation)
    tol = 1e-6 * max(va, vb, 1.0) + 1e-7
    if kind == "cut":
        removed = va - vr
        return removed < -tol or removed > vb + tol
    if kind == "common":
        return vr < -tol or vr > min(va, vb) + tol
    if kind == "fuse":
        return vr < max(va, vb) - tol or vr > va + vb + tol
    return False


def edges_of(shape):
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    ex = TopExp_Explorer(shape, TopAbs_EDGE)
    seen, out = set(), []
    while ex.More():
        e = TopoDS.Edge_s(ex.Current())
        h = e.__hash__()
        if h not in seen:
            seen.add(h)
            out.append(e)
        ex.Next()
    return out


def faces_of(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    ex = TopExp_Explorer(shape, TopAbs_FACE)
    out = []
    while ex.More():
        out.append(TopoDS.Face_s(ex.Current()))
        ex.Next()
    return out


def edge_info(e):
    """(curve type name, first point, last point, mid point, bbox) of an edge."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve

    c = BRepAdaptor_Curve(e)
    u0, u1 = c.FirstParameter(), c.LastParameter()
    p0, p1, pm = c.Value(u0), c.Value(u1), c.Value(0.5 * (u0 + u1))
    t = str(c.GetType()).split(".")[-1].replace("GeomAbs_", "")
    xyz = lambda p: (p.X(), p.Y(), p.Z())  # noqa: E731
    return t, xyz(p0), xyz(p1), xyz(pm), c


def face_info(f):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    s = BRepAdaptor_Surface(f)
    t = str(s.GetType()).split(".")[-1].replace("GeomAbs_", "")
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(f, g)
    c = g.CentreOfMass()
    return t, g.Mass(), (c.X(), c.Y(), c.Z()), s


# --------------------------------------------------------------------------
# 2. Signed distance primitives (numpy, points shape (N, 3), negative inside)
# --------------------------------------------------------------------------


def _norm(v):
    v = np.asarray(v, float)
    return v / np.linalg.norm(v)


def frame(axis):
    """Orthonormal (u, v, w) with w along `axis`."""
    w = _norm(axis)
    helper = np.array([1.0, 0.0, 0.0]) if abs(w[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = _norm(np.cross(helper, w))
    v = np.cross(w, u)
    return u, v, w


def to_axial(p, origin, axis):
    """(rho, s): radial distance from the axis and axial coordinate."""
    w = _norm(axis)
    d = p - np.asarray(origin, float)
    s = d @ w
    rho = np.sqrt(np.maximum(np.einsum("ij,ij->i", d, d) - s * s, 0.0))
    return rho, s


def sd_box(p, lo, hi):
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    c, h = (lo + hi) / 2, (hi - lo) / 2
    q = np.abs(p - c) - h
    return np.linalg.norm(np.maximum(q, 0.0), axis=1) + np.minimum(q.max(axis=1), 0.0)


def sd_extrude(d2, z, z0, z1):
    """Exact extrusion of a 2D distance d2 between z0 and z1."""
    hz = 0.5 * (z1 - z0)
    wz = np.abs(z - 0.5 * (z0 + z1)) - hz
    return np.minimum(np.maximum(d2, wz), 0.0) + np.hypot(np.maximum(d2, 0.0), np.maximum(wz, 0.0))


def sd_cylinder(p, origin, axis, radius, length):
    """Capped cylinder from `origin` along unit `axis` for `length`."""
    rho, s = to_axial(p, origin, axis)
    return sd_extrude(rho - radius, s, 0.0, length)


def sd_polygon2(px, py, verts):
    """Exact signed distance to a simple closed polygon (iq's sdPolygon)."""
    v = np.asarray(verts, float)
    n = len(v)
    d = (px - v[0, 0]) ** 2 + (py - v[0, 1]) ** 2
    s = np.ones_like(px)
    j = n - 1
    for i in range(n):
        ex, ey = v[j, 0] - v[i, 0], v[j, 1] - v[i, 1]
        wx, wy = px - v[i, 0], py - v[i, 1]
        t = np.clip((wx * ex + wy * ey) / (ex * ex + ey * ey), 0.0, 1.0)
        bx, by = wx - ex * t, wy - ey * t
        d = np.minimum(d, bx * bx + by * by)
        c1 = py >= v[i, 1]
        c2 = py < v[j, 1]
        c3 = ex * wy > ey * wx
        flip = (c1 & c2 & c3) | (~c1 & ~c2 & ~c3)
        s = np.where(flip, -s, s)
        j = i
    return s * np.sqrt(d)


def sd_revolved(p, origin, axis, profile):
    """Solid of revolution of a profile [(rho, s), ...] with rho >= 0.

    The profile must start and end on the axis (rho = 0). It is mirrored to
    -rho so the axis segment is not mistaken for a boundary.
    """
    prof = [tuple(map(float, q)) for q in profile]
    back = [(-r, s) for r, s in reversed(prof)]
    # the first and last profile points lie on the axis: do not repeat them
    mirrored = prof + back[1:-1]
    rho, s = to_axial(p, origin, axis)
    # Far from the feature use the distance to its bounding cylinder: it is a
    # lower bound of the true distance with the same (positive) sign, which
    # keeps min/max combinations sign-correct and conservative.
    rmax = max(r for r, _ in prof)
    smin, smax = min(q[1] for q in prof), max(q[1] for q in prof)
    out = sd_extrude(rho - rmax, s, smin, smax)
    near = out < 1.0
    if near.any():
        out[near] = sd_polygon2(rho[near], s[near], mirrored)
    return out


def sd_round_rect2(px, py, cx, cy, hx, hy, r):
    """2D rectangle centred (cx, cy), half sizes (hx, hy), all corners radius r (r <= min(hx, hy))."""
    qx = np.abs(px - cx) - hx + r
    qy = np.abs(py - cy) - hy + r
    return np.minimum(np.maximum(qx, qy), 0.0) + np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0)) - r


def union(*ds):
    out = ds[0]
    for d in ds[1:]:
        out = np.minimum(out, d)
    return out


def intersect(*ds):
    out = ds[0]
    for d in ds[1:]:
        out = np.maximum(out, d)
    return out


def subtract(a, *bs):
    out = a
    for b in bs:
        out = np.maximum(out, -b)
    return out


# --------------------------------------------------------------------------
# 3. Volume of a signed distance function by adaptive octree
# --------------------------------------------------------------------------


def sdf_volume(f: Callable[[np.ndarray], np.ndarray], lo, hi, h_min: float = 0.05,
               h0: float = 2.0, chunk: int = 2_000_000) -> float:
    """Volume of {f < 0} inside the box [lo, hi] (the box must contain the solid)."""
    lo, hi = np.asarray(lo, float), np.asarray(hi, float)
    levels = max(0, int(math.ceil(math.log2(h0 / h_min))))
    h = h_min * 2 ** levels
    n = np.ceil((hi - lo) / h).astype(int)
    ii = np.stack(np.meshgrid(*[np.arange(k) for k in n], indexing="ij"), axis=-1).reshape(-1, 3)
    centres = lo + (ii + 0.5) * h
    vol = 0.0
    offs = np.array([[i, j, k] for i in (-1, 1) for j in (-1, 1) for k in (-1, 1)], float)
    while True:
        hd = 0.5 * math.sqrt(3.0) * h
        nxt = []
        for a in range(0, len(centres), chunk):
            c = centres[a:a + chunk]
            d = f(c)
            vol += h ** 3 * np.count_nonzero(d <= -hd)
            edge = np.abs(d) < hd
            if h <= h_min * 1.0000001:
                vol += h ** 3 * float(np.clip(0.5 - d[edge] / h, 0.0, 1.0).sum())
            else:
                ce = c[edge]
                nxt.append((ce[:, None, :] + offs[None, :, :] * (h / 4)).reshape(-1, 3))
        if h <= h_min * 1.0000001:
            break
        centres = np.concatenate(nxt) if nxt else np.empty((0, 3))
        h /= 2
    return vol


# --------------------------------------------------------------------------
# Small geometry helpers shared by the parts
# --------------------------------------------------------------------------


def rotate_about(vec, axis, deg):
    """Rodrigues rotation of `vec` about unit `axis` by `deg` degrees."""
    k = _norm(axis)
    v = np.asarray(vec, float)
    t = math.radians(deg)
    return v * math.cos(t) + np.cross(k, v) * math.sin(t) + k * (k @ v) * (1 - math.cos(t))


def tilt(axis, deg, about):
    """Tilt a direction by `deg` degrees about the direction `about` (perpendicular to it)."""
    if deg == 0:
        return _norm(axis)
    return _norm(rotate_about(axis, about, deg))


DRILL_HALF_ANGLE = 59.0   # 118 degree twist drill point


def port_profile(bore_d, bore_depth, cb_d=0.0, cb_depth=0.0, chamfer=0.0, margin=2.0,
                 point=True):
    """Revolve profile (rho, s) of a drilled port, s = 0 at the entry face, + into the part.

    Entry chamfer (45 deg) on the counterbore rim, counterbore, drilled bore,
    118 degree drill point. The profile extends `margin` outside the face so the
    tool overlaps the stock (normal CAD practice). Returns the polygon starting
    and ending on the axis.
    """
    rb = bore_d / 2
    r_mouth = cb_d / 2 if cb_d > 0 else rb
    pts = [(0.0, -margin)]
    if chamfer > 0:
        pts.append((r_mouth + chamfer + margin, -margin))
        pts.append((r_mouth, chamfer))
    else:
        pts.append((r_mouth, -margin))
    if cb_d > 0:
        pts.append((r_mouth, cb_depth))
        pts.append((rb, cb_depth))
    pts.append((rb, bore_depth))
    if point:
        pts.append((0.0, bore_depth + rb / math.tan(math.radians(DRILL_HALF_ANGLE))))
    else:
        pts.append((0.0, bore_depth))
    return pts


def revolve_profile_occ(profile, origin, axis):
    """OCCT solid of revolution of the same (rho, s) profile about `axis` through `origin`."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt

    u, _, w = frame(axis)
    o = np.asarray(origin, float)
    poly = BRepBuilderAPI_MakePolygon()
    for rho, s in profile:
        q = o + u * rho + w * s
        poly.Add(gp_Pnt(*map(float, q)))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    ax = gp_Ax1(gp_Pnt(*map(float, o)), gp_Dir(*map(float, w)))
    return BRepPrimAPI_MakeRevol(face, ax, 2 * math.pi).Shape()


def cylinder_occ(origin, axis, radius, length):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    u, _, w = frame(axis)
    ax = gp_Ax2(gp_Pnt(*map(float, origin)), gp_Dir(*map(float, w)), gp_Dir(*map(float, u)))
    return BRepPrimAPI_MakeCylinder(ax, float(radius), float(length)).Shape()


def box_occ(lo, hi):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeBox(gp_Pnt(*map(float, lo)), gp_Pnt(*map(float, hi))).Shape()
