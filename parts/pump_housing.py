"""Centrifugal pump housing (cast aluminium A356, machined).

Engineering description
-----------------------
A volute-style cover housing that bolts onto a pump backplate. The body is a
d90 x 70 mm drum with a filleted top rim, shelled to a uniform wall t
(nominal 4 mm) and open at the bottom where the backplate closes it. A
mounting flange ring (d130 x 10 mm) is added around the open end, its bore
matching the inner wall, and the flange-to-body corner gets a concave fillet
for casting. Six d9 bolt holes on a 110 mm pitch circle hold it to the
backplate. An axial inlet boss (d30 x 12) sits on the top face with a d20
inlet bore into the cavity; a radial outlet boss (d20) on the side carries a
d12 outlet bore.

Construction order (as a CAD user would model it):
  drum -> fillet top rim R_t -> shell inward t, bottom face removed
  -> fuse flange ring -> fillet flange corner R_c -> fuse inlet and outlet
  bosses -> cut inlet and outlet bores -> cut six bolt holes.

`sdf` gives the same design intent as an exact signed distance function in
(rho, z) for the revolved body plus 3D primitives for bosses and holes. The
shelled cavity is the exact inward offset of the filleted drum: a drum of
radius R - t and height H - t whose rim radius is max(R_t - t, 0).
"""
from __future__ import annotations

import math

import numpy as np

from .common import (Ops, cylinder_occ, edge_info, faces_of, face_info, edges_of, sd_cylinder,
                     subtract, union, intersect, tilt, to_axial)

NAME = "pump_housing"
EXPECTED_SOLIDS = 1

NOMINAL = {
    "R": 45.0, "H": 70.0, "R_t": 8.0, "t": 4.0,
    "Rf": 65.0, "hf": 10.0, "ring_rin_delta": 0.0,     # ring inner radius = R - t + delta
    "R_c": 4.0,
    "ib_r": 15.0, "ib_h": 12.0, "ib_z0_delta": 0.0,    # inlet boss starts at z = H - delta
    "ib_bore_d": 20.0,
    "ob_r": 10.0, "ob_x0": 42.5, "ob_x1": 62.0, "ob_z": 40.0, "ob_tilt": 0.0,
    "ob_bore_d": 12.0,
    "bolt_d": 9.0, "bolt_pcd_r": 55.0, "bolt_n": 6,
    "R_bf": 3.0,       # concave casting fillet at the inlet boss foot (torus)
    "ob_end_r": 1.0,   # round on the outer end edge of the outlet boss (torus)
}

JITTER_KEYS = ["R", "H", "R_t", "t", "Rf", "hf", "R_c", "ib_r", "ib_h", "ib_bore_d", "ob_r",
               "ob_x0", "ob_x1", "ob_z", "ob_bore_d", "bolt_d", "bolt_pcd_r", "R_bf", "ob_end_r"]


def _ob_axis(p):
    return tilt((1.0, 0.0, 0.0), p["ob_tilt"], (0.0, 0.0, 1.0))


def _bolt_xy(p):
    return [(p["bolt_pcd_r"] * math.cos(math.radians(30 + 60 * k)),
             p["bolt_pcd_r"] * math.sin(math.radians(30 + 60 * k))) for k in range(int(p["bolt_n"]))]


def bbox(p):
    r = max(p["Rf"], p["ob_x1"] + p["ob_r"])
    return ((-r, -r, 0.0), (r, r, p["H"] + p["ib_h"]))


def _ring_occ(rin, rout, h):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt

    poly = BRepBuilderAPI_MakePolygon()
    for x, z in ((rin, 0.0), (rout, 0.0), (rout, h), (rin, h)):
        poly.Add(gp_Pnt(x, 0.0, z))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    return BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 2 * math.pi).Shape()


def _circle_edges(shape, z, r, tol=1e-3):
    out = []
    for e in edges_of(shape):
        kind, p0, p1, pm, c = edge_info(e)
        if kind != "Circle":
            continue
        if abs(pm[2] - z) < tol and abs(math.hypot(pm[0], pm[1]) - r) < tol and abs(p0[2] - z) < tol:
            out.append(e)
    return out


def build(p, ops: Ops):
    R, H, t = p["R"], p["H"], p["t"]
    body = cylinder_occ((0, 0, 0), (0, 0, 1), R, H)
    body = ops.fillet(body, p["R_t"], _circle_edges(body, H, R), label="fillet_top_rim")
    bottom = [f for f in faces_of(body)
              if face_info(f)[0] == "Plane" and abs(face_info(f)[2][2]) < 1e-6]
    body = ops.shell(body, bottom, -t, label="shell")
    ring = _ring_occ(R - t + p["ring_rin_delta"], p["Rf"], p["hf"])
    body = ops.fuse(body, ring, label="fuse_flange")
    body = ops.fillet(body, p["R_c"], _circle_edges(body, p["hf"], R), label="fillet_flange")
    z0 = H - p["ib_z0_delta"]
    body = ops.fuse(body, cylinder_occ((0, 0, z0), (0, 0, 1), p["ib_r"], H + p["ib_h"] - z0),
                    label="fuse_inlet_boss")
    if p["R_bf"] > 0:
        body = ops.fillet(body, p["R_bf"], _circle_edges(body, H, p["ib_r"]), label="fillet_inlet_boss_foot")
    ax = _ob_axis(p)
    o = np.array([0, 0, p["ob_z"]]) + ax * p["ob_x0"]
    body = ops.fuse(body, cylinder_occ(o, ax, p["ob_r"], p["ob_x1"] - p["ob_x0"]), label="fuse_outlet_boss")
    top = H + p["ib_h"]
    body = ops.cut(body, cylinder_occ((0, 0, top + 1), (0, 0, -1), p["ib_bore_d"] / 2, p["ib_h"] + t + 3),
                   label="cut_inlet_bore")
    ob = np.array([0, 0, p["ob_z"]]) + ax * (p["ob_x1"] + 1)
    body = ops.cut(body, cylinder_occ(ob, -ax, p["ob_bore_d"] / 2, p["ob_x1"] + 1 - (R - t - 3)),
                   label="cut_outlet_bore")
    if p["ob_end_r"] > 0:
        end_c = np.array([0, 0, p["ob_z"]]) + ax * p["ob_x1"]
        edges = []
        for e in edges_of(body):
            kind, p0, p1, pm, c = edge_info(e)
            if kind == "Circle" and abs(np.dot(np.array(pm) - end_c, ax)) < 1e-3                     and abs(np.linalg.norm(np.array(pm) - end_c) - p["ob_r"]) < 1e-3:
                edges.append(e)
        body = ops.fillet(body, p["ob_end_r"], edges, label="fillet_outlet_boss_end")
    for i, (x, y) in enumerate(_bolt_xy(p)):
        body = ops.cut(body, cylinder_occ((x, y, -1), (0, 0, 1), p["bolt_d"] / 2, p["hf"] + 2),
                       label=f"cut_bolt{i + 1}")
    return body


def _round_rect_top(rho, z, half_w, z_lo, z_hi, r_top):
    """2D rectangle |rho| <= half_w, z in [z_lo, z_hi], top corners radius r_top (exact)."""
    cz, hz = 0.5 * (z_lo + z_hi), 0.5 * (z_hi - z_lo)
    r = np.where(z > cz, r_top, 0.0)
    qx = np.abs(rho) - half_w + r
    qz = np.abs(z - cz) - hz + r
    return np.minimum(np.maximum(qx, qz), 0.0) + np.hypot(np.maximum(qx, 0.0), np.maximum(qz, 0.0)) - r


def _box2(x, y, x0, x1, y0, y1):
    qx = np.abs(x - 0.5 * (x0 + x1)) - 0.5 * (x1 - x0)
    qy = np.abs(y - 0.5 * (y0 + y1)) - 0.5 * (y1 - y0)
    return np.minimum(np.maximum(qx, qy), 0.0) + np.hypot(np.maximum(qx, 0.0), np.maximum(qy, 0.0))


def sdf(p):
    R, H, t, Rt, Rc, hf = p["R"], p["H"], p["t"], p["R_t"], p["R_c"], p["hf"]
    ax = _ob_axis(p)
    z0 = H - p["ib_z0_delta"]
    top = H + p["ib_h"]

    def f(pts):
        rho = np.hypot(pts[:, 0], pts[:, 1])
        z = pts[:, 2]
        outer = _round_rect_top(rho, z, R, 0.0, H, Rt)
        cavity = _round_rect_top(rho, z, R - t, -50.0, H - t, max(Rt - t, 0.0))
        ring = _box2(rho, z, R - t + p["ring_rin_delta"], p["Rf"], 0.0, hf)
        # fillet fill regions overlap the material they blend into (1 mm), so
        # the union has no face-to-face seam (a seam reads as a half-empty layer)
        fill = intersect(_box2(rho, z, R - 1.0, R + Rc, hf - 1.0, hf + Rc),
                         Rc - np.hypot(rho - (R + Rc), z - (hf + Rc)))
        rbf = p["R_bf"]
        if rbf > 0:
            rb0 = p["ib_r"]
            fill = union(fill, intersect(_box2(rho, z, rb0 - 1.0, rb0 + rbf, H - 1.0, H + rbf),
                                         rbf - np.hypot(rho - (rb0 + rbf), z - (H + rbf))))
        body = union(subtract(outer, cavity), ring, fill)
        # inlet boss reaches 1 mm into the top wall for the same reason
        boss_in = sd_cylinder(pts, (0, 0, z0 - 1.0), (0, 0, 1), p["ib_r"], top - z0 + 1.0)
        o = np.array([0, 0, p["ob_z"]]) + ax * p["ob_x0"]
        rho_o, s_o = to_axial(pts, o, ax)
        boss_out = _round_rect_top(rho_o, s_o, p["ob_r"], 0.0, p["ob_x1"] - p["ob_x0"], p["ob_end_r"])
        d = union(body, boss_in, boss_out)
        bore_in = sd_cylinder(pts, (0, 0, top + 1), (0, 0, -1), p["ib_bore_d"] / 2, p["ib_h"] + t + 3)
        ob = np.array([0, 0, p["ob_z"]]) + ax * (p["ob_x1"] + 1)
        bore_out = sd_cylinder(pts, ob, -ax, p["ob_bore_d"] / 2, p["ob_x1"] + 1 - (R - t - 3))
        bolts = [sd_cylinder(pts, (x, y, -1), (0, 0, 1), p["bolt_d"] / 2, hf + 2) for x, y in _bolt_xy(p)]
        return subtract(d, bore_in, bore_out, *bolts)
    return f


def reference_defined(p):
    """Is the design intent geometrically defined (fillets that fit their faces)?"""
    if p["ob_end_r"] > p["ob_r"] - p["ob_bore_d"] / 2 + 1e-12:
        return False, "outlet boss end round wider than the end face"
    if p["R_bf"] > 0 and p["ib_r"] + p["R_bf"] > p["R"] - p["R_t"] + 1e-12:
        return False, "inlet boss foot fillet runs past the flat top into the rim fillet"
    return True, ""


EPS = [0.0] + [s * e for e in (1e-7, 3e-7, 1e-6, 3e-6, 1e-5, 3e-5, 1e-4, 3e-4, 1e-3) for s in (1, -1)]
TILTS = [s * t for t in (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1) for s in (1, -1)]


def variants(rng):
    v = []
    for e in EPS:
        # shell thickness equal to the rim fillet radius (inner rim radius R_t - t -> 0)
        v.append(("shell_t_eq_Rt4", {"R_t": 4.0, "t": 4.0 + e}))
        v.append(("Rt_eq_shell_t4", {"R_t": 4.0 + e, "t": 4.0}))
        v.append(("shell_t_eq_Rt6", {"R_t": 6.0, "t": 6.0 + e}))
        v.append(("shell_t_eq_Rt8", {"R_t": 8.0, "t": 8.0 + e}))
        # flange ring bore nominally equal to the shelled inner wall
        v.append(("ring_bore_on_inner_wall", {"ring_rin_delta": e}))
        # rim fillet grown until its tangent edge meets the inlet boss foot (flat top radius = boss radius)
        v.append(("rim_fillet_meets_boss", {"R_t": 30.0 + e}))
        # bolt holes moved in until they touch the foot of the flange fillet
        v.append(("bolt_hole_tangent_fillet", {"bolt_pcd_r": 45.0 + 4.0 + 4.5 + e}))
        # outlet boss start plane on the inner wall radius (plane tangent to the cavity cylinder)
        v.append(("outlet_boss_plane_on_cavity", {"ob_x0": 41.0 + e}))
    for e in EPS:
        # toroidal fillets made tangent: inlet boss foot fillet meeting the rim fillet edge
        # (rim R_t = 20 leaves a flat top out to r = 25; foot fillet 10 reaches r = 25)
        v.append(("boss_foot_fillet_tangent_rim", {"R_t": 20.0, "R_bf": 10.0 + e}))
        # full round on the outlet boss end: round radius = end face width (10 - 6)
        v.append(("outlet_boss_full_round", {"ob_end_r": 4.0 + e}))
    for e in EPS:
        if e >= 0:
            # inlet boss start sunk e into the top wall (coincident faces when e = 0)
            v.append(("inlet_boss_embed", {"ib_z0_delta": e}))
    for t_ in TILTS:
        v.append(("outlet_tilt", {"ob_tilt": t_}))
    for a in (1e-6, -1e-6, 1e-5, -1e-5, 1e-4, -1e-4, 1e-3, -1e-3):
        for b in (1e-6, -1e-6, 1e-5, -1e-5, 1e-4, -1e-4, 1e-3, -1e-3):
            v.append(("Rt_t_grid", {"R_t": 4.0 + a, "t": 4.0 + b}))
    for i in range(20):
        v.append(("jitter_1e-5", jitter(rng, 1e-5)))
    for i in range(20):
        v.append(("jitter_1e-3", jitter(rng, 1e-3)))
    for i in range(20):
        j = jitter(rng, 1e-5)
        j["R_t"] = j["t"] = 4.0
        v.append(("Rt_eq_t_jitter_1e-5", j))
    for i in range(10):
        j = jitter(rng, 1e-5)
        j["ring_rin_delta"] = 0.0
        v.append(("ring_on_wall_jitter_1e-5", j))
    return v


def jitter(rng, amp):
    return {k: float(NOMINAL[k] + rng.uniform(-amp, amp)) for k in JITTER_KEYS}
