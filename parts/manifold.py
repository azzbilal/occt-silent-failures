"""Hydraulic manifold block, 80 x 60 x 50 mm (aluminium 6061-T6).

Engineering description
-----------------------
A single-station valve manifold. Pressure (P) and tank (T) ports enter from
the top face, working ports A and B from the front face (B carries an
in-line ball check valve: d10 bore, coined spherical seat for a d8 ball,
d6 passage on to T; alternatively the ball seats on a 118 degree cone seat
countersunk onto the drill-point shoulder), and gauge ports MP
and MT from the back face. A cartridge relief valve cavity (d16) sits in the
middle of the top face. A crossover gallery at z = 40, drilled from both side
faces to the cartridge axis, connects P and T through the relief cartridge.
A case-drain gallery at z = 8 is drilled from both side faces, the two
drillings overlapping by 2 mm at mid-length (the usual way to make a gallery
longer than one drill reaches), and it breaks into the bottom of the T bore.
The four gallery mouths are plug ports (counterbore + chamfer).
Every port: 45 degree entry chamfer, spot-face counterbore, drilled bore,
118 degree drill point. Four M6 counterbored through holes mount the block.

Coordinates: x in [-40, 40], y in [-30, 30], z in [0, 50]; top face z = 50,
front face y = -30.

The model is built in CadQuery/OCP: a box, then one cut per drilled feature,
each cut tool being the revolved drilling profile (as a hole wizard makes it).
`sdf` describes the same design intent as an exact signed distance function
so its volume is computed without the OCCT result.
"""
from __future__ import annotations

import numpy as np

from .common import (Ops, box_occ, port_profile, revolve_profile_occ, sd_box, sd_revolved,
                     subtract, tilt)

NAME = "manifold"
EXPECTED_SOLIDS = 1

NOMINAL = {
    # block
    "Lx": 80.0, "Ly": 60.0, "Lz": 50.0,
    # P and T: top face
    "P_x": -22.0, "P_y": 8.0, "P_d": 10.0, "P_depth": 34.0, "P_cb_d": 18.0, "P_cb_h": 2.5, "P_ch": 1.0,
    "T_x": 22.0, "T_y": 8.0, "T_d": 10.0, "T_depth": 44.0, "T_cb_d": 18.0, "T_cb_h": 2.5, "T_ch": 1.0,
    # relief cartridge cavity: top face
    "R_x": 0.0, "R_y": 8.0, "R_d": 16.0, "R_depth": 30.0, "R_cb_d": 22.0, "R_cb_h": 3.0, "R_ch": 1.0,
    # A and B: front face (y = -30), drilled +y to the P/T axis
    "A_x": -22.0, "A_z": 30.0, "A_d": 8.0, "A_depth": 38.0, "A_cb_d": 14.0, "A_cb_h": 2.0, "A_ch": 0.8,
    "A_tilt": 0.0,
    "B_x": 22.0, "B_z": 30.0, "B_d": 10.0, "B_seat_depth": 18.0, "B_cb_d": 16.0, "B_cb_h": 2.0, "B_ch": 0.8,
    "B_pass_d": 6.0, "B_depth": 38.0,
    # check valve seat: "sphere" = coined spherical seat (centre on the axis at
    # B_seat_depth + B_sph_off, radius B_sph_r); "cone" = 118 degree seat
    # countersink whose apex coincides with the d10 drill-point apex
    "B_seat_type": "sphere", "B_sph_r": 4.0, "B_sph_off": -1.5,
    "B_cone_apex_off": 0.0, "B_cone_dang": 0.0,
    # the check ball (a separate part) used for the seat interference check
    "ball_r": 4.0, "ball_ds": 0.0,
    # gauge ports MP and MT: back face (y = +30), drilled -y to the P/T axis
    "MP_x": -22.0, "MP_z": 22.0, "MP_d": 6.0, "MP_depth": 22.0, "MP_cb_d": 12.0, "MP_cb_h": 2.0, "MP_ch": 0.5,
    "MT_x": 22.0, "MT_z": 22.0, "MT_d": 6.0, "MT_depth": 22.0, "MT_cb_d": 12.0, "MT_cb_h": 2.0, "MT_ch": 0.5,
    # crossover gallery, z = 40, from both side faces to the cartridge axis
    "C_y": 8.0, "C_z": 40.0, "C_d": 6.0, "CL_depth": 40.0, "CR_depth": 40.0,
    # case drain gallery, z = 8, from both side faces, overlapping 2 mm
    "D_y": 8.0, "D_z": 8.0, "D_d": 6.0, "DL_depth": 41.0,
    "DR_dy": 0.0, "DR_dz": 0.0, "DR_d": 6.0, "DR_depth": 41.0, "DR_tilt": 0.0,
    # plug counterbores on the four gallery mouths
    "plug_cb_d": 10.0, "plug_cb_h": 1.5, "plug_ch": 0.5,
    # mounting: 4 x M6 SHCS, counterbored from the top
    "M_x": 32.0, "M_y": 22.0, "M_d": 6.6, "M_cb_d": 11.0, "M_cb_h": 6.5,
    "M1_dx": 0.0,   # x shift of the front-left mounting hole only
}

# dimensions an imported model could carry rounding on
JITTER_KEYS = [k for k, v in NOMINAL.items() if isinstance(v, float) and not k.endswith("tilt")
               and k not in ("Lx", "Ly", "Lz", "M1_dx", "DR_dy", "DR_dz", "B_sph_off", "B_cone_apex_off",
                             "B_cone_dang", "ball_ds")]


def features(p):
    """Every drilled feature as (label, origin, axis, profile)."""
    hx, hy, hz = p["Lx"] / 2, p["Ly"] / 2, p["Lz"]
    feats = []
    for k in ("P", "T", "R"):
        feats.append((k, (p[f"{k}_x"], p[f"{k}_y"], hz), (0, 0, -1),
                      port_profile(p[f"{k}_d"], p[f"{k}_depth"], p[f"{k}_cb_d"], p[f"{k}_cb_h"], p[f"{k}_ch"])))
    a_axis = tilt((0, 1, 0), p["A_tilt"], (0, 0, 1))
    feats.append(("A", (p["A_x"], -hy, p["A_z"]), a_axis,
                  port_profile(p["A_d"], p["A_depth"], p["A_cb_d"], p["A_cb_h"], p["A_ch"])))
    b_o = (p["B_x"], -hy, p["B_z"])
    cone = p["B_seat_type"] == "cone"
    feats.append(("B", b_o, (0, 1, 0), port_profile(p["B_d"], p["B_seat_depth"], p["B_cb_d"], p["B_cb_h"],
                                                      p["B_ch"], point=cone)))
    feats.append(("Bpass", b_o, (0, 1, 0), port_profile(p["B_pass_d"], p["B_depth"], margin=1.0)))
    for k in ("MP", "MT"):
        feats.append((k, (p[f"{k}_x"], hy, p[f"{k}_z"]), (0, -1, 0),
                      port_profile(p[f"{k}_d"], p[f"{k}_depth"], p[f"{k}_cb_d"], p[f"{k}_cb_h"], p[f"{k}_ch"])))
    plug = (p["plug_cb_d"], p["plug_cb_h"], p["plug_ch"])
    feats.append(("CL", (-hx, p["C_y"], p["C_z"]), (1, 0, 0), port_profile(p["C_d"], p["CL_depth"], *plug)))
    feats.append(("CR", (hx, p["C_y"], p["C_z"]), (-1, 0, 0), port_profile(p["C_d"], p["CR_depth"], *plug)))
    feats.append(("DL", (-hx, p["D_y"], p["D_z"]), (1, 0, 0), port_profile(p["D_d"], p["DL_depth"], *plug)))
    dr_axis = tilt((-1, 0, 0), p["DR_tilt"], (0, 1, 0))
    feats.append(("DR", (hx, p["D_y"] + p["DR_dy"], p["D_z"] + p["DR_dz"]), dr_axis,
                  port_profile(p["DR_d"], p["DR_depth"], *plug)))
    for i, (sx, sy) in enumerate(((-1, -1), (1, -1), (1, 1), (-1, 1))):
        x = sx * p["M_x"] + (p["M1_dx"] if i == 0 else 0.0)
        feats.append((f"M{i + 1}", (x, sy * p["M_y"], hz), (0, 0, -1),
                      port_profile(p["M_d"], hz + 1.0, p["M_cb_d"], p["M_cb_h"], 0.0, point=False)))
    return feats


def bbox(p):
    return ((-p["Lx"] / 2, -p["Ly"] / 2, 0.0), (p["Lx"] / 2, p["Ly"] / 2, p["Lz"]))


def _tip(r, half_deg=59.0):
    return r / np.tan(np.radians(half_deg))


def seat_tool(p):
    """('sphere', centre, r) or ('cone', origin, axis, profile) for the B check-valve seat."""
    hy = p["Ly"] / 2
    if p["B_seat_type"] == "sphere":
        c = (p["B_x"], -hy + p["B_seat_depth"] + p["B_sph_off"], p["B_z"])
        return ("sphere", c, p["B_sph_r"])
    rb = p["B_d"] / 2
    apex = p["B_seat_depth"] + _tip(rb) + p["B_cone_apex_off"]
    half = 59.0 + p["B_cone_dang"]
    prof = [(0.0, p["B_seat_depth"] - 1.0), (rb, p["B_seat_depth"] - 1.0),
            (rb, apex - _tip(rb, half)), (0.0, apex)]
    return ("cone", (p["B_x"], -hy, p["B_z"]), (0, 1, 0), prof)


def _sphere_occ(c, r):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeSphere(gp_Pnt(*map(float, c)), float(r)).Shape()


def build(p, ops: Ops):
    lo, hi = bbox(p)
    shape = box_occ(lo, hi)
    for label, origin, axis, prof in features(p):
        shape = ops.cut(shape, revolve_profile_occ(prof, origin, axis), label=f"cut_{label}")
    if p.get("_no_seat"):
        return shape
    st = seat_tool(p)
    if st[0] == "sphere":
        shape = ops.cut(shape, _sphere_occ(st[1], st[2]), label="cut_B_seat_sphere")
    else:
        shape = ops.cut(shape, revolve_profile_occ(st[3], st[1], st[2]), label="cut_B_seat_cone")
    return shape


def sdf(p):
    lo, hi = bbox(p)
    feats = features(p)
    st = seat_tool(p)

    def f(pts):
        d = sd_box(pts, lo, hi)
        tools = [sd_revolved(pts, o, a, prof) for _, o, a, prof in feats]
        if st[0] == "sphere":
            tools.append(np.linalg.norm(pts - np.asarray(st[1], float), axis=1) - st[2])
        else:
            tools.append(sd_revolved(pts, st[1], st[2], st[3]))
        return subtract(d, *tools)
    return f


# ---- assembly check: the check ball against its seat ---------------------------------

def ball_centre_s(p):
    """Axial position (from the front face) of the seated ball centre, plus ball_ds."""
    if p["B_seat_type"] == "sphere":
        s0 = p["B_seat_depth"] + p["B_sph_off"]
    else:   # the ball rests on the edge where the d6 passage breaks through the drill-point cone
        rp = p["B_pass_d"] / 2
        s_edge = p["B_seat_depth"] + _tip(p["B_d"] / 2) - _tip(rp)
        s0 = s_edge - np.sqrt(p["ball_r"] ** 2 - rp ** 2)
    return s0 + p["ball_ds"]


def ball(p):
    return (p["B_x"], -p["Ly"] / 2 + ball_centre_s(p), p["B_z"]), p["ball_r"]


def _cavity_radius(p, s, seat=True):
    """Radius of the coaxial B cavity (bore, passage, seat) at axial position s (vectorised)."""
    rb, rp = p["B_d"] / 2, p["B_pass_d"] / 2
    k = np.tan(np.radians(59.0))
    r = np.where(s <= p["B_seat_depth"], rb, 0.0)
    if p["B_seat_type"] == "cone":   # drill point of the d10 bore
        apex0 = p["B_seat_depth"] + _tip(rb)
        r = np.maximum(r, np.where((s > p["B_seat_depth"]) & (s < apex0), (apex0 - s) * k, 0.0))
    r = np.maximum(r, np.where(s <= p["B_depth"], rp,
                               np.minimum(rp, np.maximum(0.0, p["B_depth"] + _tip(rp) - s) * k)))
    if not seat:
        return r
    st = seat_tool(p)
    if st[0] == "sphere":
        sc = p["B_seat_depth"] + p["B_sph_off"]
        r = np.maximum(r, np.sqrt(np.maximum(st[2] ** 2 - (s - sc) ** 2, 0.0)))
    else:
        apex = p["B_seat_depth"] + _tip(rb) + p["B_cone_apex_off"]
        kk = np.tan(np.radians(59.0 + p["B_cone_dang"]))
        r = np.maximum(r, np.where((s >= p["B_seat_depth"] - 1.0) & (s <= apex),
                                   np.minimum(rb, (apex - s) * kk), 0.0))
    return r


def ball_expected(p, n=400001):
    """Exact interference of the coaxial ball with the block: integral of pi*max(0, rb^2 - rc^2) ds.

    The ball and every B feature share one axis and no other feature comes
    within reach of the ball, so this slice integral is exact up to quadrature.
    """
    sc, r = ball_centre_s(p), p["ball_r"]
    s = np.linspace(sc - r, sc + r, n)
    rb2 = np.maximum(r * r - (s - sc) ** 2, 0.0)
    area = np.pi * np.maximum(rb2 - _cavity_radius(p, s) ** 2, 0.0)
    common = float(np.trapezoid(area, s))
    full = 4.0 / 3.0 * np.pi * r ** 3
    return {"ball_common": common, "ball_cut": full - common, "ball_volume": full}


def seat_removed_expected(p, n=400001):
    """Exact volume the seat cut removes: integral of pi*(rc_with^2 - rc_without^2) ds."""
    s = np.linspace(p["B_seat_depth"] - 8.0, p["B_seat_depth"] + 8.0, n)
    a = _cavity_radius(p, s, seat=True) ** 2 - _cavity_radius(p, s, seat=False) ** 2
    return float(np.trapezoid(np.pi * np.maximum(a, 0.0), s))


def extra_checks(p, ops: Ops, shape, build_ops: Ops):
    """Feature-level checks with exact expected values.

    seat_removed: volume removed by the check-valve seat cut (the block just
      before and just after that cut, same build) vs a slice integral.
    ball_common / ball_cut: interference check of the check ball against the
      block, as a CAD assembly check does it.
    """
    rec = [r for r in build_ops.log if r["op"].startswith("cut_B_seat")][-1]
    c, r = ball(p)
    b = _sphere_occ(c, r)
    out = {"ball_common": ops.common(shape, b, label="ball_common"),
           "ball_cut": ops.cut(b, shape, label="ball_cut")}
    exp = ball_expected(p)
    exp["seat_removed"] = seat_removed_expected(p)
    vals = {"seat_removed": rec["v_args"] - rec["v_res"]}
    return out, exp, vals


def reference_defined(p):
    return True, ""


EPS = [0.0] + [s * e for e in (1e-7, 3e-7, 1e-6, 3e-6, 1e-5, 3e-5, 1e-4, 3e-4, 1e-3) for s in (1, -1)]
TILTS = [s * t for t in (0.001, 0.002, 0.005, 0.01, 0.02, 0.05, 0.1) for s in (1, -1)]


def variants(rng):
    """(family, overrides) list. Every family is one realistic perturbation."""
    v = []
    tip8 = 4.0 / np.tan(np.radians(59.0))
    for e in EPS:
        # A drilled with the same drill as P (d10), import rounding on the diameter
        v.append(("A_equal_dia", {"A_d": 10.0 + e}))
        # equal diameters, A axis misses the P axis by e (positional rounding)
        v.append(("A_equal_dia_axis_offset", {"A_d": 10.0, "A_x": -22.0 + e}))
        # drain drilled from both ends: second drilling off-axis by e (z), by e (y), diameter off by e
        v.append(("drain_coax_offset_z", {"DR_dz": e}))
        v.append(("drain_coax_offset_y", {"DR_dy": e}))
        v.append(("drain_coax_dia", {"DR_d": 6.0 + e}))
        # drain drillings meeting end to end instead of overlapping (overlap e)
        v.append(("drain_end_to_end", {"DL_depth": 40.0 + e / 2, "DR_depth": 40.0 + e / 2}))
        # A drilled deep enough that its drill-point tip just reaches the far wall of the P bore
        v.append(("A_tip_on_P_wall", {"A_depth": 38.0 + 5.0 - tip8 + e}))
        # T drilled until its flat bottom just touches the top of the drain gallery
        v.append(("T_bottom_tangent_drain", {"T_depth": 50.0 - (8.0 + 3.0) + e}))
        # cartridge cavity drill tip just reaching the top of the drain gallery
        v.append(("R_tip_on_drain", {"R_depth": 50.0 - 11.0 - 8.0 / np.tan(np.radians(59.0)) + e}))
        # spot faces of P/T and the cartridge just touching (gap e)
        v.append(("spotface_tangent", {"R_cb_d": 2 * (22.0 - 9.0) + e}))
        # front-left mounting hole wall tangent to the A bore
        v.append(("mount_hole_tangent_A", {"M1_dx": 32.0 - 22.0 - 4.0 - 3.3 - e}))
    for e in EPS:
        # check valve, spherical seat: ball radius vs coined seat radius (ball 4 + e in a 4.000 seat)
        v.append(("ball_vs_sphere_seat_radius", {"ball_r": 4.0 + e}))
        # ball pressed e along the axis into (e > 0) or lifted off (e < 0) the spherical seat
        v.append(("ball_axial_offset_sphere_seat", {"ball_ds": e}))
        # coined seat radius off by e from the d8 ball (seat is part geometry)
        v.append(("sphere_seat_radius", {"B_sph_r": 4.0 + e}))
        # seat centre off by e along the axis (seat cut and ball no longer concentric)
        v.append(("sphere_seat_centre_offset", {"B_sph_off": -1.5 + e}))
        # cone seat countersink whose apex lands e from the drill-point apex (coincident cones)
        v.append(("cone_seat_apex_offset", {"B_seat_type": "cone", "B_cone_apex_off": e}))
    for t in TILTS:
        # cone seat half angle 59 deg + t vs the 118 deg drill point (nearly coincident cones)
        v.append(("cone_seat_angle", {"B_seat_type": "cone", "B_cone_dang": t}))
    for t in TILTS:
        v.append(("A_tilt", {"A_tilt": t}))
        v.append(("A_tilt_equal_dia", {"A_d": 10.0, "A_tilt": t}))
        v.append(("drain_coax_tilt", {"DR_tilt": t}))
    for e1 in (1e-6, -1e-6, 1e-4, -1e-4):
        for e2 in (1e-6, -1e-6, 1e-4, -1e-4):
            v.append(("drain_coax_offset_and_dia", {"DR_dz": e1, "DR_d": 6.0 + e2}))
    for i in range(20):
        v.append(("jitter_1e-5", jitter(rng, 1e-5)))
    for i in range(20):
        v.append(("jitter_1e-3", jitter(rng, 1e-3)))
    for i in range(10):
        j = jitter(rng, 1e-5)
        j["A_d"] = 10.0 + (j.get("A_d", 8.0) - 8.0)
        v.append(("A_equal_dia_jitter_1e-5", j))
    return v


def jitter(rng, amp):
    return {k: float(NOMINAL[k] + rng.uniform(-amp, amp)) for k in JITTER_KEYS}
