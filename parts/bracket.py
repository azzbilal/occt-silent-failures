"""Aerospace L bracket (7075-T6 plate, machined), 120 x 80 x 6 mm base with a bent flange.

Engineering description
-----------------------
A machined angle bracket that ties a floor beam to a frame web. The 6 mm base
plate carries two weight-saving pockets (40 x 56, 4 deep, 2 mm floor) with
corner radius rc and floor fillet rf, a d24 lightening hole through each
pocket floor, and four d6.4 holes for NAS fasteners. At x = 0 the plate turns
up through a bend (inner radius Rb = 6) into a 38 mm flange with two d6.4
holes. Free corners of the plate and flange are rounded (R8).

Construction order:
  L profile (line, bend arcs, flange) extruded 80 mm -> fillet the two far
  plate corners -> fillet the two flange top corners -> cut two pockets
  (rounded-rectangle tools) -> fillet all pocket floor edges rf -> cut
  lightening holes -> cut four base holes and two flange holes.

`sdf`: the L profile is the set of points within T/2 of its mid-surface curve
(segment, arc, segment), which is an exact distance with no union seams; the
corner rounds are rounded-rectangle prisms; each pocket with its floor fillet
is the exact Minkowski sum of a core prism (corner radius rc - rf) and a ball
of radius rf, which is what a constant-radius rolling-ball fillet produces
when rf <= rc and rf <= pocket depth.
"""
from __future__ import annotations

import math

import numpy as np

from .common import (Ops, cylinder_occ, edge_info, edges_of, intersect, sd_cylinder, sd_extrude,
                     sd_round_rect2, subtract, tilt)

NAME = "bracket"
EXPECTED_SOLIDS = 1

NOMINAL = {
    "L": 120.0, "W": 80.0, "T": 6.0, "Rb": 6.0, "Hf": 38.0, "bend_dang": 0.0, "Rpc": 8.0,
    "pk1_x": 36.0, "pk2_x": 84.0, "pk_hx": 20.0, "pk_hy": 28.0, "dp": 4.0, "rc": 6.0, "rf": 2.0,
    "lh_r": 12.0, "lh_tilt": 0.0,
    "mh_r": 3.2, "mh_x1": 8.0, "mh_x2": 112.0, "mh_y": 30.0,
    "fh_r": 3.2, "fh_lambda": 23.0, "fh_y": 25.0,
}

JITTER_KEYS = ["L", "W", "T", "Rb", "Hf", "Rpc", "pk1_x", "pk2_x", "pk_hx", "pk_hy", "dp", "rc", "rf",
               "lh_r", "mh_r", "mh_x1", "mh_x2", "mh_y", "fh_r", "fh_lambda", "fh_y"]


def _geom(p):
    """Bend centre, mid radius, end angle phi1 (deg), flange direction t and normal n (in xz)."""
    T, Rb = p["T"], p["Rb"]
    C = np.array([0.0, Rb + T])
    theta = 90.0 + p["bend_dang"]
    phi1 = -90.0 - theta
    c, s = math.cos(math.radians(phi1)), math.sin(math.radians(phi1))
    n = np.array([c, s])            # radial, outward from the bend centre
    t = np.array([s, -c])           # along the flange, away from the bend
    return C, Rb + T / 2, theta, phi1, n, t


def bbox(p):
    C, Rm, theta, phi1, n, t = _geom(p)
    tops = [C + (p["Rb"] + k) * n + p["Hf"] * t for k in (0.0, p["T"])]
    xs = [p["L"], -(p["Rb"] + p["T"])] + [q[0] for q in tops]
    zs = [0.0] + [q[1] for q in tops]
    return ((min(xs), -p["W"] / 2, min(zs)), (max(xs), p["W"] / 2, max(zs)))


# ----------------------------------------------------------------------------- OCCT model

def _profile_face(p):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
    from OCP.GC import GC_MakeArcOfCircle, GC_MakeSegment
    from OCP.gp import gp_Pnt

    T, Rb, L = p["T"], p["Rb"], p["L"]
    C, Rm, theta, phi1, n, t = _geom(p)
    P = lambda q: gp_Pnt(float(q[0]), 0.0, float(q[1]))  # noqa: E731
    mid = math.radians(-90.0 - theta / 2)
    nm = np.array([math.cos(mid), math.sin(mid)])
    o0, o1 = np.array([0.0, 0.0]), C + (Rb + T) * n
    i0, i1 = np.array([0.0, T]), C + Rb * n
    oT, iT = o1 + p["Hf"] * t, i1 + p["Hf"] * t
    segs = [
        GC_MakeSegment(P((L, 0.0)), P(o0)).Value(),
        GC_MakeArcOfCircle(P(o0), P(C + (Rb + T) * nm), P(o1)).Value(),
        GC_MakeSegment(P(o1), P(oT)).Value(),
        GC_MakeSegment(P(oT), P(iT)).Value(),
        GC_MakeSegment(P(iT), P(i1)).Value(),
        GC_MakeArcOfCircle(P(i1), P(C + Rb * nm), P(i0)).Value(),
        GC_MakeSegment(P(i0), P((L, T))).Value(),
        GC_MakeSegment(P((L, T)), P((L, 0.0))).Value(),
    ]
    w = BRepBuilderAPI_MakeWire()
    for g in segs:
        w.Add(BRepBuilderAPI_MakeEdge(g).Edge())
    return BRepBuilderAPI_MakeFace(w.Wire(), True).Face()


def _prism(face, p):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Trsf, gp_Vec

    tr = gp_Trsf()
    tr.SetTranslation(gp_Vec(0, -p["W"] / 2, 0))
    f = BRepBuilderAPI_Transform(face, tr, True).Shape()
    return BRepPrimAPI_MakePrism(f, gp_Vec(0, p["W"], 0)).Shape()


def _pocket_tool(p, cx):
    import cadquery as cq

    z0 = p["T"] - p["dp"]
    wp = cq.Workplane("XY", origin=(cx, 0, z0))
    sk = cq.Sketch().rect(2 * p["pk_hx"], 2 * p["pk_hy"]).vertices().fillet(p["rc"])
    return wp.placeSketch(sk).extrude(p["dp"] + 1.0).val().wrapped


def build(p, ops: Ops):
    W, T, L = p["W"], p["T"], p["L"]
    C, Rm, theta, phi1, n, t = _geom(p)
    s = _prism(_profile_face(p), p)
    tol = 1e-4

    def lines(pred):
        out = []
        for e in edges_of(s):
            kind, a, b, m, _ = edge_info(e)
            if kind == "Line" and pred(np.array(a), np.array(b), np.array(m)):
                out.append(e)
        return out

    s = ops.fillet(s, p["Rpc"], lines(lambda a, b, m: abs(m[0] - L) < tol and abs(abs(m[1]) - W / 2) < tol
                                      and abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol),
                   label="fillet_plate_corners")
    top_lambda = lambda q: float(np.dot(np.array([q[0], q[2]]) - (C + (p["Rb"] + T / 2) * n), t))  # noqa: E731
    s = ops.fillet(s, p["Rpc"], lines(lambda a, b, m: abs(abs(m[1]) - W / 2) < tol
                                      and abs(top_lambda(a) - p["Hf"]) < tol and abs(top_lambda(b) - p["Hf"]) < tol),
                   label="fillet_flange_corners")
    for i, cx in enumerate((p["pk1_x"], p["pk2_x"])):
        s = ops.cut(s, _pocket_tool(p, cx), label=f"cut_pocket{i + 1}")
    zf = T - p["dp"]
    floor = []
    for e in edges_of(s):
        kind, a, b, m, _ = edge_info(e)
        if abs(a[2] - zf) < tol and abs(b[2] - zf) < tol and abs(m[2] - zf) < tol:
            floor.append(e)
    s = ops.fillet(s, p["rf"], floor, label="fillet_pocket_floors")
    lh_axis = tilt((0, 0, 1), p["lh_tilt"], (0, 1, 0))
    for i, cx in enumerate((p["pk1_x"], p["pk2_x"])):
        o = np.array([cx, 0.0, T / 2]) - lh_axis * (T / 2 + 1)
        s = ops.cut(s, cylinder_occ(o, lh_axis, p["lh_r"], T + 2), label=f"cut_lightening{i + 1}")
    for i, (x, y) in enumerate(_base_holes(p)):
        s = ops.cut(s, cylinder_occ((x, y, -1), (0, 0, 1), p["mh_r"], T + 2), label=f"cut_base_hole{i + 1}")
    for i, (o, ax) in enumerate(_flange_holes(p)):
        s = ops.cut(s, cylinder_occ(o, ax, p["fh_r"], T + 2), label=f"cut_flange_hole{i + 1}")
    return s


def _base_holes(p):
    return [(p["mh_x1"], -p["mh_y"]), (p["mh_x1"], p["mh_y"]), (p["mh_x2"], -p["mh_y"]), (p["mh_x2"], p["mh_y"])]


def _flange_holes(p):
    C, Rm, theta, phi1, n, t = _geom(p)
    q = C + (p["Rb"] - 1.0) * n + p["fh_lambda"] * t
    ax = (float(n[0]), 0.0, float(n[1]))
    return [((float(q[0]), y, float(q[1])), ax) for y in (-p["fh_y"], p["fh_y"])]


# ----------------------------------------------------------------------------- design intent

def _dist_seg(px, pz, a, b):
    ex, ez = b[0] - a[0], b[1] - a[1]
    wx, wz = px - a[0], pz - a[1]
    u = np.clip((wx * ex + wz * ez) / (ex * ex + ez * ez), 0.0, 1.0)
    return np.hypot(wx - ex * u, wz - ez * u)


def sdf(p):
    W, T, L = p["W"], p["T"], p["L"]
    C, Rm, theta, phi1, n, t = _geom(p)
    a_end = C + Rm * n
    f_end = a_end + p["Hf"] * t
    big = 400.0
    pockets = []
    rcore = p["rc"] - p["rf"]
    for cx in (p["pk1_x"], p["pk2_x"]):
        pockets.append(cx)
    lh_axis = tilt((0, 0, 1), p["lh_tilt"], (0, 1, 0))
    fh = _flange_holes(p)

    def f(pts):
        x, y, z = pts[:, 0], pts[:, 1], pts[:, 2]
        # distance to the mid-surface curve: base segment, bend arc, flange segment
        d_base = _dist_seg(x, z, (L + T, T / 2), (0.0, T / 2))
        d_flange = _dist_seg(x, z, a_end, f_end)
        dx, dz = x - C[0], z - C[1]
        r = np.hypot(dx, dz)
        psi = np.degrees(np.arctan2(dz, dx))
        rel = np.mod(psi - phi1, 360.0)
        on_arc = rel <= theta
        b0 = C + Rm * np.array([0.0, -1.0])
        d_arc = np.where(on_arc, np.abs(r - Rm),
                         np.minimum(np.hypot(x - b0[0], z - b0[1]), np.hypot(x - a_end[0], z - a_end[1])))
        d2 = np.minimum(np.minimum(d_base, d_flange), d_arc) - T / 2
        body = intersect(
            d2,
            # plate: |y| <= W/2, x <= L, far corners R_pc (prism along z)
            sd_round_rect2(x, y, (L - big) / 2, 0.0, (L + big) / 2, W / 2, p["Rpc"]),
            # flange: lambda <= Hf, top corners R_pc (prism along the flange normal)
            sd_round_rect2((x - a_end[0]) * t[0] + (z - a_end[1]) * t[1], y,
                           (p["Hf"] - big) / 2, 0.0, (p["Hf"] + big) / 2, W / 2, p["Rpc"]),
        )
        cuts = []
        zf = T - p["dp"]
        for cx in pockets:
            core = sd_round_rect2(x, y, cx, 0.0, p["pk_hx"] - p["rf"], p["pk_hy"] - p["rf"], rcore)
            cuts.append(sd_extrude(core, z, zf + p["rf"], T + big) - p["rf"])
            o = np.array([cx, 0.0, T / 2]) - lh_axis * (T / 2 + 1)
            cuts.append(sd_cylinder(pts, o, lh_axis, p["lh_r"], T + 2))
        for hx, hy in _base_holes(p):
            cuts.append(sd_cylinder(pts, (hx, hy, -1), (0, 0, 1), p["mh_r"], T + 2))
        for o, ax in fh:
            cuts.append(sd_cylinder(pts, o, ax, p["fh_r"], T + 2))
        return subtract(body, *cuts)
    return f


def reference_defined(p):
    if p["rf"] > p["rc"] + 1e-12:
        return False, "floor fillet larger than pocket corner radius (no rolling-ball corner)"
    if p["rf"] > p["dp"] + 1e-12:
        return False, "floor fillet larger than pocket depth (fillet cannot fit the wall)"
    return True, ""


EPS = [0.0] + [s * e for e in (1e-7, 3e-7, 1e-6, 3e-6, 1e-5, 3e-5, 1e-4, 3e-4, 1e-3) for s in (1, -1)]
POS = [e for e in EPS if e >= 0]
TILTS = [s * t for t in (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1) for s in (1, -1)]


def variants(rng):
    v = []
    for e in POS:
        # floor fillet equal to the pocket corner radius: corner torus degenerates to a sphere
        v.append(("rf_eq_rc_3", {"rc": 3.0, "rf": 3.0 - e}))
        v.append(("rc_eq_rf_2", {"rc": 2.0 + e, "rf": 2.0}))
        # rf = rc = pocket depth: spherical corner blend that also meets the top face tangentially
        v.append(("rf_eq_rc_eq_depth_4", {"rc": 4.0, "rf": 4.0 - e}))
    for e in EPS:
        # floor fillet equal to the pocket wall height (fillet tangent to the top face)
        v.append(("rf_eq_pocket_depth", {"rf": 4.0 + e}))
        # largest lightening hole that stays in the flat floor (edge tangent to the fillet foot)
        v.append(("lightening_tangent_fillet", {"lh_r": 20.0 - 2.0 + e}))
        # same with rf = rc (spherical corner blends)
        v.append(("lightening_tangent_fillet_rf_eq_rc", {"rc": 3.0, "rf": 3.0, "lh_r": 20.0 - 3.0 + e}))
        # flange hole as close to the bend as possible: hole edge tangent to the bend seam line
        v.append(("flange_hole_tangent_bend", {"fh_lambda": 3.2 + e}))
    for t_ in TILTS:
        v.append(("bend_angle", {"bend_dang": t_}))
        v.append(("lightening_tilt", {"lh_tilt": t_}))
    steps = (0.0, 1e-6, 1e-5, 1e-4, 1e-3)
    for a in steps:
        for b in steps:
            v.append(("rf_rc_grid", {"rc": 3.0 + a, "rf": 3.0 - b}))
            v.append(("rf_depth_grid", {"rf": 4.0 - a, "dp": 4.0 + b}))
    for i in range(30):
        v.append(("jitter_1e-5", jitter(rng, 1e-5)))
    for i in range(30):
        v.append(("jitter_1e-3", jitter(rng, 1e-3)))
    for i in range(20):
        j = jitter(rng, 1e-5)
        j["rc"] = j["rf"] = 3.0
        v.append(("rf_eq_rc_jitter_1e-5", j))
    for i in range(10):
        j = jitter(rng, 1e-5)
        j["rc"] = j["rf"] = j["dp"] = 4.0
        v.append(("rf_eq_rc_eq_depth_jitter_1e-5", j))
    for i in range(20):
        j = jitter(rng, 1e-5)
        j["lh_r"] = j["pk_hx"] - j["rf"]
        v.append(("lightening_tangent_jitter_1e-5", j))
    # appended last so earlier indices and the random stream are unchanged
    for i in range(10):
        j = jitter(rng, 1e-3)
        j["rc"] = j["rf"] = 3.0
        v.append(("rf_eq_rc_jitter_1e-3", j))
    return v


def jitter(rng, amp):
    return {k: float(NOMINAL[k] + rng.uniform(-amp, amp)) for k in JITTER_KEYS}
