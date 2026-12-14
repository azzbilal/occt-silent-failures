"""Render nominal vs bad result for each case (PNG, same camera), faulty faces in red.

"Faulty" = a face of the bad result with no counterpart (same surface type,
area and centroid within tolerance) in the nominal result. Geometry comes from
the repro scripts themselves. Bores are internal, so cases 2 and 3 are shown
as half sections through the relevant axis.

    python verify/figures.py        (CadQuery + matplotlib; writes figures/*.png)
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import importlib.util
import math
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from mpl_toolkits.mplot3d.art3d import Poly3DCollection  # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(HERE, "figures")
GREY, RED, LIGHT = np.array([0.72, 0.74, 0.78]), np.array([0.85, 0.12, 0.10]), np.array([0.4, -0.5, 0.75])


def load(name):
    path = os.path.join(HERE, "repro", name)
    spec = importlib.util.spec_from_file_location(name[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def triangles(face):
    from OCP.BRep import BRep_Tool
    from OCP.TopLoc import TopLoc_Location

    loc = TopLoc_Location()
    tri = BRep_Tool.Triangulation_s(face, loc)
    if tri is None:
        return np.empty((0, 3, 3))
    tr = loc.Transformation()
    nodes = []
    for i in range(1, tri.NbNodes() + 1):
        p = tri.Node(i).Transformed(tr)
        nodes.append((p.X(), p.Y(), p.Z()))
    nodes = np.array(nodes)
    idx = np.array([[tri.Triangle(i).Value(k) for k in (1, 2, 3)] for i in range(1, tri.NbTriangles() + 1)]) - 1
    return nodes[idx]


def face_key(f):
    c = f.Center()
    return f.geomType(), f.Area(), np.array([c.x, c.y, c.z])


def faulty(bad, nominal, tol=1e-3):
    """Indices of faces of `bad` without a matching face in `nominal`."""
    ref = [face_key(f) for f in nominal.Faces()]
    out = set()
    for i, f in enumerate(bad.Faces()):
        t, a, c = face_key(f)
        if not any(t == rt and abs(a - ra) <= tol * max(1.0, ra) and np.linalg.norm(c - rc) <= tol * 10
                   for rt, ra, rc in ref):
            out.add(i)
    return out


def refine(t, lo, hi, edge=0.4):
    """Split triangles that overlap the box [lo, hi] until no edge is longer than `edge`.

    Planar faces are triangulated with a few huge triangles; cropping those by
    centroid leaves jagged fans, so they are refined near the crop first.
    """
    lo, hi = np.asarray(lo) - edge, np.asarray(hi) + edge
    done = []
    while len(t):
        inside = np.all(t.max(axis=1) >= lo, axis=1) & np.all(t.min(axis=1) <= hi, axis=1)
        t = t[inside]
        longest = np.max(np.linalg.norm(t - np.roll(t, 1, axis=1), axis=2), axis=1)
        small = longest <= edge
        done.append(t[small])
        big = t[~small]
        a, b, c = big[:, 0], big[:, 1], big[:, 2]
        ab, bc, ca = (a + b) / 2, (b + c) / 2, (c + a) / 2
        t = np.concatenate([np.stack(q, axis=1) for q in ((a, ab, ca), (ab, b, bc), (ca, bc, c), (ab, bc, ca))]) \
            if len(big) else np.empty((0, 3, 3))
    return np.concatenate(done) if done else np.empty((0, 3, 3))


def mesh(shape, red=(), keep=None, limits=None, deflection=0.02):
    """List of (triangles, colour) for every face; `keep(centroids) -> mask` crops triangles."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh

    BRepMesh_IncrementalMesh(shape.wrapped, deflection, False, 0.2, True)
    out = []
    for i, f in enumerate(shape.Faces()):
        t = triangles(f.wrapped)
        if keep is not None and len(t):
            if limits is not None:
                t = refine(t, [l[0] for l in limits], [l[1] for l in limits])
            t = t[keep(t.mean(axis=1))]
        if len(t):
            out.append((t, RED if i in red else GREY))
    return out


def invalid_faces(shape):
    """Indices of faces that BRepCheck rejects on their own."""
    from OCP.BRepCheck import BRepCheck_Analyzer

    return {i for i, f in enumerate(shape.Faces()) if not BRepCheck_Analyzer(f.wrapped).IsValid()}


def loose_edges(shape, limit=1e-3):
    """(centre, tolerance, length) of edges whose stored tolerance exceeds `limit` mm."""
    from OCP.BRep import BRep_Tool

    out = []
    for e in shape.Edges():
        t = BRep_Tool.Tolerance_s(e.wrapped)
        if t > limit:
            out.append((np.array(e.Center().toTuple()), t, e.Length()))
    return out


def draw(ax, parts, limits, view, title, alpha=1.0, note=None):
    for tris, col in parts:
        n = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        shade = 0.35 + 0.65 * np.abs(n @ (LIGHT / np.linalg.norm(LIGHT)))
        colours = np.clip(col[None, :] * shade[:, None], 0, 1)
        pc = Poly3DCollection(tris, facecolors=np.c_[colours, np.full(len(tris), alpha)], linewidths=0,
                              antialiased=False)
        ax.add_collection3d(pc)
    (x0, x1), (y0, y1), (z0, z1) = limits
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_zlim(z0, z1)
    ax.set_box_aspect((x1 - x0, y1 - y0, z1 - z0))
    ax.view_init(*view)
    ax.set_axis_off()
    ax.set_title(title, fontsize=10)
    if note:
        ax.text2D(0.5, 0.02, note, transform=ax.transAxes, ha="center", fontsize=9, color="#b01010")


def save(fig, name):
    os.makedirs(OUT, exist_ok=True)
    path = os.path.join(OUT, name)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print("wrote", path)


# ----------------------------------------------------------------------------- cases

def case1():
    c1 = load("case1_touching_port_chamfers.py")
    import cadquery as cq

    def build(d, upto):
        blk = cq.Workplane("XY").box(80, 60, 50, centered=(True, True, False))
        steps = [(-22, 8, 50, (0, 0, -1), 10, 34, 18, 2.5, 1.0), (22, 8, 50, (0, 0, -1), 10, 44, d, 2.5, 1.0),
                 (0, 8, 50, (0, 0, -1), 16, 30, 22, 3.0, 1.0), (40, 8, 40, (-1, 0, 0), 6, 40, 10, 1.5, 0.5),
                 (32, 22, 50, (0, 0, -1), 6.6, 51, 11, 6.5, 0.0)]
        for i, s in enumerate(steps[:upto]):
            blk = blk.cut(c1.port(*s, point=(i != 4)))
        return blk.val()

    good, bad = build(18.0, 5), build(18.0000015, 5)
    good_r, bad_r = build(18.0, 3), build(18.0000015, 3)
    lim = ((-42, 42), (-32, 32), (-2, 52))
    view = (28, -60)
    fig = plt.figure(figsize=(16, 5.6))
    draw(fig.add_subplot(1, 3, 1, projection="3d"), mesh(good), lim, view,
         "nominal: T spot face d18.0\nafter all 5 cuts: 223026.6 mm3, valid")
    # where it starts: the cartridge cut. Red = faces BRepCheck rejects; marker = edges
    # carrying an absurd tolerance (a 5.7 um edge with a 24 mm tolerance)
    del good_r
    ax = fig.add_subplot(1, 3, 2, projection="3d")
    loose = loose_edges(bad_r)
    note = "; ".join(f"edge at ({c[0]:.0f}, {c[1]:.0f}, {c[2]:.0f}): {length * 1000:.1f} um long, "
                     f"tolerance {tol:.1f} mm" for c, tol, length in loose)
    draw(ax, mesh(bad_r, red=invalid_faces(bad_r)), lim, view,
         "d18.0000015, after the cartridge cut: BRepCheck invalid\n"
         "red: rejected face (cartridge entry chamfer)", note=note)
    for c, tol, length in loose:
        ax.scatter([c[0]], [c[1]], [c[2] + 0.3], color=RED, s=40, depthshade=False)
    n_solids = len(bad.Solids()) if bad is not None else 0
    draw(fig.add_subplot(1, 3, 3, projection="3d"), mesh(good, red=set(range(len(good.Faces())))), lim, view,
         f"d18.0000015, after all 5 cuts: {n_solids} solids\nred ghost = the material that should be there",
         alpha=0.18, note="result is an empty shape, no error raised")
    save(fig, "case1_touching_port_chamfers.png")


def case2():
    c2 = load("case2_cross_drilling_not_opened.py")
    import cadquery as cq

    def build(d):
        blk = cq.Workplane("XY").box(80, 60, 50, centered=(True, True, False))
        blk = blk.cut(c2.port(-22, 8, 50, (0, 0, -1), 10.0, 34, 18, 2.5, 1.0))
        return blk.cut(c2.port(-22, -30, 30, (0, 1, 0), d, 38, 14, 2.0, 0.8)).val()

    good, bad = build(10.0), build(10.000001)
    # half section through the plane x = -22 (both axes lie in it): keep the far half x < -22
    keep = lambda c: (c[:, 0] < -22.0) & (c[:, 0] > -40.5) & (c[:, 1] > -31) & (c[:, 1] < 16)  # noqa: E731
    lim = ((-30, -14), (-31, 16), (14, 51))
    view = (18, -8)
    fig = plt.figure(figsize=(12, 6.5))
    draw(fig.add_subplot(1, 2, 1, projection="3d"), mesh(good, keep=keep, limits=lim), lim, view,
         "nominal: A d10.0 meets P d10\nP wall face is open where A enters (889.6 mm2)")
    draw(fig.add_subplot(1, 2, 2, projection="3d"), mesh(bad, red=faulty(bad, good), keep=keep, limits=lim), lim, view,
         "A d10.000001: BRepCheck valid, volume reads 412 mm3 low\n"
         "red: P wall face covering the opening (989.6 mm2) and stray A faces",
         note="the P wall face's domain ignores its opening loop")
    save(fig, "case2_cross_drilling_not_opened.png")


def case3():
    c3 = load("case3_bolt_holes_grazing_flange_fillet.py")
    import cadquery as cq

    def build(r):
        body = cq.Workplane("XY").circle(45).extrude(70)
        ring = cq.Workplane("XY").circle(65).circle(41).extrude(10)
        part = body.union(ring).edges(cq.selectors.BoxSelector((-46, -46, 9.9), (46, 46, 10.1),
                                                              boundingbox=True)).fillet(4)
        a = math.radians(30)
        hole = cq.Workplane("XY").workplane(offset=-1).center(r * math.cos(a), r * math.sin(a)).circle(4.5).extrude(12)
        return part.cut(hole).val()

    del c3
    good, bad = build(53.5), build(53.499)
    a = math.radians(30)
    cx, cy = 53.5 * math.cos(a), 53.5 * math.sin(a)
    ux, uy = math.cos(a), math.sin(a)                 # radial direction through the hole axis

    def keep(c):
        dx, dy = c[:, 0] - cx, c[:, 1] - cy
        tangential = -dx * uy + dy * ux               # half section: keep one side of the radial plane
        return (np.abs(dx) < 9) & (np.abs(dy) < 9) & (c[:, 2] < 16) & (tangential > 0)

    lim = ((cx - 9, cx + 9), (cy - 9, cy + 9), (-1, 16))
    view = (22, math.degrees(a) - 90 + 180)
    fig = plt.figure(figsize=(12, 6.5))
    draw(fig.add_subplot(1, 2, 1, projection="3d"), mesh(good, keep=keep, limits=lim), lim, view,
         "nominal: PCD r53.5, one d9 bolt hole (half section)\nremoves 636.17 mm3, through hole")
    draw(fig.add_subplot(1, 2, 2, projection="3d"), mesh(bad, red=faulty(bad, good), keep=keep, limits=lim), lim, view,
         "PCD r53.499 (hole edge 1 um into the fillet foot), BRepCheck valid\n"
         "red: lids at z = 10 and z = 11, hole wall 11 mm tall",
         note="volume drops 699.79 mm3, 63.6 more than the hole holds")
    save(fig, "case3_bolt_holes_grazing_fillet.png")


if __name__ == "__main__":
    case1()
    case2()
    case3()
