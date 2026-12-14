"""Record each demo scene operation by operation, from real runs only.

For every step it stores what OCCT reports (IsDone, error and warning flags
from a BOPAlgo twin, BRepCheck validity) next to independent checks (solid
count, volume, manifold3d and SDF truth volumes, max edge tolerance, faulty
faces and edges). Meshes go to demo/data/<scene>/ as GLB, and everything
else to demo/data/trace.json.

    python demo/trace.py          (from occt-hunt; needs cadquery 2.8.0,
                                   cadquery-ocp 7.9.3.1.1, manifold3d, numpy)

Geometry comes from the repro scripts (repro/case1_*.py, repro/case2_*.py)
and the truth builders in verify/. Nothing in the output is typed in by hand.
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # L05: no crash popups in unattended runs; before any other import

import importlib.util
import json
import math
import os
import platform
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "data")
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "verify"))


def load(rel):
    path = os.path.join(ROOT, rel)
    spec = importlib.util.spec_from_file_location(os.path.basename(rel)[:-3], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


C1 = load("repro/case1_touching_port_chamfers.py")
C2 = load("repro/case2_cross_drilling_not_opened.py")
import manifold3d_truth as M3  # noqa: E402
from parts.common import port_profile, sd_box, sd_revolved, sdf_volume, subtract  # noqa: E402

BLOCK = ((-40, -30, 0), (40, 30, 50))

# ----------------------------------------------------------------------------- scenes

# (label, operation text, parameters for the repro port(), point)
SCENE1 = {
    "id": "case1",
    "title": "Touching port chamfers",
    "part": "Manifold block 80 x 60 x 50 mm",
    "caption": "A 1.5 nanometre change in one diameter. OCCT reports done at every step.",
    "trigger": "T port spot face d{T_cb_d} instead of d{T_cb_d_nom}. The two entry chamfer outlines, "
               "tangent by design, then overlap by {overlap_nm} nm.",
    "nominal": {"T_cb_d": 18.0},
    "bad": {"T_cb_d": 18.0000015},
    "claimed_nm": 1.5,          # the caption's "1.5 nanometre"; asserted against the run
    "section": None,
    "steps": [
        ("P", "Cut pressure port P", "d10 x 34, spot face d18 x 2.5, chamfer 1",
         lambda v: ((-22, 8, 50), (0, 0, -1), 10, 34, 18, 2.5, 1.0, True)),
        ("T", "Cut tank port T", "d10 x 44, spot face d{T_cb_d} x 2.5, chamfer 1",
         lambda v: ((22, 8, 50), (0, 0, -1), 10, 44, v["T_cb_d"], 2.5, 1.0, True)),
        ("R", "Cut relief cartridge cavity", "d16 x 30, spot face d22 x 3, chamfer 1",
         lambda v: ((0, 8, 50), (0, 0, -1), 16, 30, 22, 3.0, 1.0, True)),
        ("CR", "Cut crossover gallery", "d6 x 40 from the right face, plug spot face d10 x 1.5",
         lambda v: ((40, 8, 40), (-1, 0, 0), 6, 40, 10, 1.5, 0.5, True)),
        ("M3", "Cut M6 mounting hole", "d6.6 through, counterbore d11 x 6.5",
         lambda v: ((32, 22, 50), (0, 0, -1), 6.6, 51, 11, 6.5, 0.0, False)),
    ],
}

SCENE2 = {
    "id": "case2",
    "title": "Cross drilling not opened",
    "part": "Manifold block 80 x 60 x 50 mm",
    "caption": "Two drillings that never meet. OCCT says the part is valid.",
    "trigger": "Port A drilled d{A_d} instead of d{A_d_nom}, from the front face to the axis of the d10 "
               "P bore (equal-size cross drilling, drill-point shoulder on the P axis).",
    "nominal": {"A_d": 10.0},
    "bad": {"A_d": 10.000001},
    "claimed_nm": 1.0,          # the caption's "1 nanometre"; asserted against the run
    "caption_sub": "d{bad} vs d{nom} is a {nm} nanometre change in diameter.",
    "section": {"normal": [-1, 0, 0], "point": [-22, 8, 30], "label": "half section on x = -22 (both bore axes)"},
    # filled in by fuzzy_workaround() from a real run
    "footnote": "Workaround tested: setting a fuzzy value of {fuzzy_text} on this cut gives {volume:.3f} mm3 "
                "(truth {truth:.3f}) and {junction}.",
    "steps": [
        ("P", "Cut pressure port P", "d10 x 34 from the top, spot face d18 x 2.5, chamfer 1",
         lambda v: ((-22, 8, 50), (0, 0, -1), 10.0, 34, 18, 2.5, 1.0, True)),
        ("A", "Cut work port A", "d{A_d} x 38 from the front face to the P axis, spot face d14 x 2, chamfer 0.8",
         lambda v: ((-22, -30, 30), (0, 1, 0), v["A_d"], 38, 14, 2.0, 0.8, True)),
    ],
}


# ----------------------------------------------------------------------------- OCCT side

def port_args(args):
    origin, direction, bore_d, depth, cb_d, cb_h, ch, point = args
    return origin, direction, bore_d, depth, cb_d, cb_h, ch, point


def occt_tool(args):
    origin, direction, bore_d, depth, cb_d, cb_h, ch, point = port_args(args)
    return C1.port(*origin, direction, bore_d, depth, cb_d, cb_h, ch, point=point).wrapped


def occt_cut(a, b):
    """CadQuery's Workplane.cut: BRepAlgoAPI_Cut (parallel) then UnifySameDomain clean."""
    from OCP.BOPAlgo import BOPAlgo_BOP, BOPAlgo_Operation
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopTools import TopTools_ListOfShape

    args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(a)
    tools.Append(b)
    op = BRepAlgoAPI_Cut()
    op.SetArguments(args)
    op.SetTools(tools)
    op.SetRunParallel(True)
    op.Build()
    twin = BOPAlgo_BOP()
    twin.AddArgument(a)
    twin.AddTool(b)
    twin.SetOperation(BOPAlgo_Operation.BOPAlgo_CUT)
    twin.SetRunParallel(True)
    twin.Perform()
    status = {"is_done": bool(op.IsDone()), "has_errors": bool(twin.HasErrors()),
              "has_warnings": bool(twin.HasWarnings())}
    up = ShapeUpgrade_UnifySameDomain(op.Shape(), True, True, True)
    up.AllowInternalEdges(False)
    up.Build()
    return up.Shape(), status


def fuzzy_workaround(sc, fuzzy=1e-6):
    """Scene 2 footnote: the last cut again with a fuzzy value, measured, not typed in."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopTools import TopTools_ListOfShape

    shape = occt_block()
    for i, (_, _, _, argf) in enumerate(sc["steps"]):
        tool = occt_tool(argf(sc["bad"]))
        if i < len(sc["steps"]) - 1:
            shape, _ = occt_cut(shape, tool)
            continue
        args, tools = TopTools_ListOfShape(), TopTools_ListOfShape()
        args.Append(shape)
        tools.Append(tool)
        op = BRepAlgoAPI_Cut()
        op.SetArguments(args)
        op.SetTools(tools)
        op.SetFuzzyValue(fuzzy)
        op.SetRunParallel(True)
        op.Build()
        up = ShapeUpgrade_UnifySameDomain(op.Shape(), True, True, True)
        up.AllowInternalEdges(False)
        up.Build()
        shape = up.Shape()
    covered, _, _ = opening_covered(shape)
    return {"fuzzy": fuzzy, "fuzzy_text": f"{fuzzy:.0e}".replace("e-0", "e-"), "volume": volume(shape),
            "junction": "the bore wall face open at the junction" if covered is False
            else "the bore wall face still covering the junction"}


def occt_block():
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt

    return BRepPrimAPI_MakeBox(gp_Pnt(*BLOCK[0]), gp_Pnt(*BLOCK[1])).Shape()


def faces(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_FACE, m)
    return [TopoDS.Face_s(m.FindKey(i)) for i in range(1, m.Extent() + 1)]


def edges(shape):
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, m)
    return [TopoDS.Edge_s(m.FindKey(i)) for i in range(1, m.Extent() + 1)]


def count(shape, kind):
    from OCP.TopAbs import TopAbs_SHELL, TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer

    ex = TopExp_Explorer(shape, {"solid": TopAbs_SOLID, "shell": TopAbs_SHELL}[kind])
    n = 0
    while ex.More():
        n += 1
        ex.Next()
    return n


def volume(shape):
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    if shape.IsNull():
        return 0.0
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g, 1e-9, False)   # open shells included
    return g.Mass()


def face_key(f):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(f, g)
    c = g.CentreOfMass()
    kind = str(BRepAdaptor_Surface(f).GetType()).split(".")[-1].replace("GeomAbs_", "")
    return kind, g.Mass(), np.array([c.X(), c.Y(), c.Z()])


def unmatched_faces(bad, nominal, tol=1e-3):
    ref = [face_key(f) for f in faces(nominal)]
    out = []
    for i, f in enumerate(faces(bad)):
        k, a, c = face_key(f)
        if not any(k == rk and abs(a - ra) <= tol * max(1.0, ra) and np.linalg.norm(c - rc) <= 10 * tol
                   for rk, ra, rc in ref):
            out.append(i)
    return out


def invalid_faces(shape):
    from OCP.BRepCheck import BRepCheck_Analyzer

    return [i for i, f in enumerate(faces(shape)) if not BRepCheck_Analyzer(f).IsValid()]


def loose_edges(shape, limit=1e-3):
    """Edges whose stored tolerance exceeds `limit` mm, with length and a sampled polyline."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps

    out = []
    for e in edges(shape):
        tol = BRep_Tool.Tolerance_s(e)
        if tol <= limit:
            continue
        g = GProp_GProps()
        BRepGProp.LinearProperties_s(e, g)
        c = BRepAdaptor_Curve(e)
        us = np.linspace(c.FirstParameter(), c.LastParameter(), 9)
        pts = [[c.Value(u).X(), c.Value(u).Y(), c.Value(u).Z()] for u in us]
        out.append({"tolerance_mm": tol, "length_mm": g.Mass(), "points": pts,
                    "centre": list(np.mean(pts, axis=0))})
    return out


def loose_vertices(shape, limit=1e-3):
    """Vertices whose stored tolerance exceeds `limit` mm."""
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_VERTEX
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import TopTools_IndexedMapOfShape

    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_VERTEX, m)
    out = []
    for i in range(1, m.Extent() + 1):
        v = TopoDS.Vertex_s(m.FindKey(i))
        tol = BRep_Tool.Tolerance_s(v)
        if tol > limit:
            p = BRep_Tool.Pnt_s(v)
            out.append({"tolerance_mm": tol, "point": [p.X(), p.Y(), p.Z()]})
    return sorted(out, key=lambda d: -d["tolerance_mm"])


def max_tolerance(shape):
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance

    if shape.IsNull() or not faces(shape) and not edges(shape):
        return None
    return ShapeAnalysis_ShapeTolerance().Tolerance(shape, 1)


def opening_covered(shape, axis_pt=(-22.0, 8.0), probe=(-22.0, 3.0, 30.0), r=5.0):
    """Scene 2: does a P-wall face claim the point where A breaks into P? Returns (covered, area, face index)."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.BRepGProp import BRepGProp
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    from OCP.GProp import GProp_GProps
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_IN, TopAbs_ON
    from OCP.gp import gp_Pnt, gp_Pnt2d

    for i, f in enumerate(faces(shape)):
        s = BRepAdaptor_Surface(f)
        if "Cylinder" not in str(s.GetType()):
            continue
        cyl = s.Cylinder()
        loc = cyl.Location()
        if abs(cyl.Radius() - r) > 1e-3 or abs(loc.X() - axis_pt[0]) > 1e-3 or abs(loc.Y() - axis_pt[1]) > 1e-3:
            continue
        proj = GeomAPI_ProjectPointOnSurf(gp_Pnt(*probe), BRep_Tool.Surface_s(f))
        u, v = proj.LowerDistanceParameters()
        st = BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1e-7).State()
        g = GProp_GProps()
        BRepGProp.SurfaceProperties_s(f, g)
        return st in (TopAbs_IN, TopAbs_ON), g.Mass(), i
    return None, None, None


def face_info(shape, ids, rejected, differs):
    out = []
    fs = faces(shape)
    for i in ids:
        kind, area, c = face_key(fs[i])
        out.append({"index": i, "type": kind.lower(), "area": area, "centroid": c.tolist(),
                    "rejected_by_brepcheck": i in rejected, "differs_from_nominal": i in differs})
    return out


# ----------------------------------------------------------------------------- meshes

MESH_AREA_TOL = 0.01      # a face whose BRepMesh area is off by more than 1 % is drawn from its surface


def tessellate(shape, subset=None, deflection=0.05, angular=0.1, patched=None):
    """(positions, normals, indices) for all faces or the face indices in `subset`.

    Each face's BRepMesh triangulation is checked against its BRepGProp area, both ways.
    A face whose triangulation is off by more than 1 % (and 0.05 mm2) is broken: it is
    drawn from its own surface over its UV bounds instead, and that patch must match the
    BRepGProp area within 1 %. Each replaced face is appended to `patched` if given."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy

    # Mesh a copy. BRepMesh writes triangulation into the shape it is given, and the
    # next boolean must see exactly what the repro scripts see.
    shape = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepMesh_IncrementalMesh(shape, deflection, False, angular, True)
    P, N, I = [], [], []
    base = 0
    for i, f in enumerate(faces(shape)):
        if subset is not None and i not in subset:
            continue
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None:
            continue
        tr = loc.Transformation()
        pts = np.array([[q.X(), q.Y(), q.Z()] for q in
                        (tri.Node(k).Transformed(tr) for k in range(1, tri.NbNodes() + 1))])
        idx = np.array([[tri.Triangle(k).Value(j) for j in (1, 2, 3)]
                        for k in range(1, tri.NbTriangles() + 1)]) - 1
        if f.Orientation() == TopAbs_REVERSED:
            idx = idx[:, [0, 2, 1]]
        area, got = face_key(f)[1], mesh_area((pts, None, idx))
        if abs(got - area) > max(MESH_AREA_TOL * area, 0.05):
            pts, n, idx = surface_patch(shape, i)
            drawn = mesh_area((pts, None, idx))
            assert abs(drawn - area) <= MESH_AREA_TOL * area, f"face {i}: patch {drawn} vs BRepGProp {area}"
            if patched is not None:
                patched.append({"index": i, "type": face_key(f)[0].lower(), "area": area,
                                "brepmesh_area": got, "drawn_area": drawn,
                                "drawn_from": "surface over its UV bounds (BRepMesh triangulation is broken)"})
        else:
            n = np.zeros_like(pts)
            fn = np.cross(pts[idx[:, 1]] - pts[idx[:, 0]], pts[idx[:, 2]] - pts[idx[:, 0]])
            for j in range(3):
                np.add.at(n, idx[:, j], fn)
            n /= np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        P.append(pts)
        N.append(n)
        I.append(idx + base)
        base += len(pts)
    if not P:
        return None
    return np.concatenate(P), np.concatenate(N), np.concatenate(I)


def mesh_area(mesh):
    if mesh is None:
        return 0.0
    t = mesh[0][mesh[2]]
    return float(0.5 * np.linalg.norm(np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]), axis=1).sum())


def surface_patch(shape, i, nu=128, nv=24):
    """Face i drawn from its own surface over its UV bounds, for a face whose BRepMesh
    triangulation is broken. The caller checks the patch area against BRepGProp."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepTools import BRepTools
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import TopAbs_REVERSED

    f = faces(shape)[i]
    u0, u1, v0, v1 = BRepTools.UVBounds_s(f)
    s = BRepAdaptor_Surface(f)
    P = np.zeros((nu + 1, nv + 1, 3))
    N = np.zeros_like(P)
    for a, u in enumerate(np.linspace(u0, u1, nu + 1)):
        for b, v in enumerate(np.linspace(v0, v1, nv + 1)):
            p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
            s.D1(u, v, p, du, dv)
            n = du.Crossed(dv)
            P[a, b] = (p.X(), p.Y(), p.Z())
            N[a, b] = (n.X(), n.Y(), n.Z())
    N /= np.maximum(np.linalg.norm(N, axis=2, keepdims=True), 1e-12)
    k = np.arange((nu + 1) * (nv + 1)).reshape(nu + 1, nv + 1)
    q = np.stack([k[:-1, :-1], k[1:, :-1], k[1:, 1:], k[:-1, 1:]], axis=-1).reshape(-1, 4)
    idx = np.concatenate([q[:, [0, 1, 2]], q[:, [0, 2, 3]]])
    if f.Orientation() == TopAbs_REVERSED:
        idx, N = idx[:, [0, 2, 1]], -N
    return P.reshape(-1, 3), N.reshape(-1, 3), idx


def note_patches(faces_info, patched):
    """Record in the face list how each listed face is drawn (tessellate() decides)."""
    by = {p["index"]: p for p in patched}
    for info in faces_info:
        p = by.get(info["index"])
        info["drawn_from"] = p["drawn_from"] if p else "BRepMesh triangulation"
        if p:
            info["brepmesh_area"], info["drawn_area"] = p["brepmesh_area"], p["drawn_area"]


def manifold_mesh(m):
    mesh = m.to_mesh()
    pts = np.asarray(mesh.vert_properties)[:, :3].astype(float)
    idx = np.asarray(mesh.tri_verts).astype(np.int64)
    if len(idx) == 0:
        return None
    # unshared vertices + face normals: crisp shading for a ghost
    tri = pts[idx]
    fn = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
    return tri.reshape(-1, 3), np.repeat(fn, 3, axis=0), np.arange(len(idx) * 3).reshape(-1, 3)


def write_glb(path, mesh):
    """Minimal glTF 2.0 binary: one mesh, POSITION + NORMAL + uint32 indices (CAD frame, mm)."""
    if mesh is None:
        return None
    pos, nrm, idx = (np.ascontiguousarray(mesh[0], np.float32), np.ascontiguousarray(mesh[1], np.float32),
                     np.ascontiguousarray(mesh[2], np.uint32).ravel())

    def pad(b, fill=b"\0"):
        return b + fill * ((4 - len(b) % 4) % 4)

    blobs = [pad(pos.tobytes()), pad(nrm.tobytes()), pad(idx.tobytes())]
    offs = np.cumsum([0] + [len(b) for b in blobs])
    gltf = {
        "asset": {"version": "2.0", "generator": "occt-hunt demo/trace.py"},
        "scene": 0, "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "NORMAL": 1}, "indices": 2, "mode": 4}]}],
        "buffers": [{"byteLength": int(offs[-1])}],
        "bufferViews": [
            {"buffer": 0, "byteOffset": int(offs[0]), "byteLength": pos.nbytes, "target": 34962},
            {"buffer": 0, "byteOffset": int(offs[1]), "byteLength": nrm.nbytes, "target": 34962},
            {"buffer": 0, "byteOffset": int(offs[2]), "byteLength": idx.nbytes, "target": 34963},
        ],
        "accessors": [
            {"bufferView": 0, "componentType": 5126, "count": len(pos), "type": "VEC3",
             "min": pos.min(axis=0).tolist(), "max": pos.max(axis=0).tolist()},
            {"bufferView": 1, "componentType": 5126, "count": len(nrm), "type": "VEC3"},
            {"bufferView": 2, "componentType": 5125, "count": int(idx.size), "type": "SCALAR"},
        ],
    }
    js = pad(json.dumps(gltf, separators=(",", ":")).encode(), b" ")
    binary = b"".join(blobs)
    total = 12 + 8 + len(js) + 8 + len(binary)
    with open(path, "wb") as fh:
        fh.write(struct.pack("<4sII", b"glTF", 2, total))
        fh.write(struct.pack("<I4s", len(js), b"JSON") + js)
        fh.write(struct.pack("<I4s", len(binary), b"BIN\0") + binary)
    return os.path.relpath(path, HERE).replace("\\", "/")


# ----------------------------------------------------------------------------- truth side

def m3_tool(args, n):
    origin, direction, bore_d, depth, cb_d, cb_h, ch, point = port_args(args)
    return M3.revolved(M3.port_profile(bore_d, depth, cb_d, cb_h, ch, point=point), origin, direction, n)


GHOST_SEGMENTS = 192   # display mesh of the truth; volumes use 1024 and 2048


def truth_m3(tools_args):
    """manifold3d volume of block minus tools, extrapolated from 1024 and 2048 segments,
    plus a lighter real manifold3d run of the same booleans for display."""
    vols = []
    for n in (1024, 2048):
        m = M3.block()
        for a in tools_args:
            m = m - m3_tool(a, n)
        vols.append(m.volume())
    ext = vols[1] + (vols[1] - vols[0]) / 3.0
    ghost = M3.block()
    for a in tools_args:
        ghost = ghost - m3_tool(a, GHOST_SEGMENTS)
    return ext, abs(vols[1] - ext), ghost


def m3_opening_patch(p_args, a_args, shell=0.06, n=256):
    """Scene 2: where the P bore wall should be open, computed by manifold3d.

    A thin shell around the P bore wall (radius +- `shell`) intersected with the
    A drilling tool: the part of P's wall that the A drilling removes. Returned
    as a display mesh; its area is volume / (2 * shell).
    """
    (x, y, z), _, bore_d, depth, cb_d, cb_h, ch, _pt = port_args(p_args)
    r = bore_d / 2
    z_lo, z_hi = z - depth, z - cb_h
    outer = M3.cylinder((x, y, z_lo), r + shell, z_hi - z_lo, n)
    inner = M3.cylinder((x, y, z_lo - 1), r - shell, z_hi - z_lo + 2, n)
    patch = (outer - inner) ^ m3_tool(a_args, n)
    return patch, patch.volume() / (2 * shell)


def truth_sdf(tools_args):
    profs = [(a[0], a[1], port_profile(a[2], a[3], a[4], a[5], a[6], point=a[7])) for a in tools_args]

    def f(p):
        return subtract(sd_box(p, *BLOCK), *[sd_revolved(p, o, d, pr) for o, d, pr in profs])
    lo, hi = np.array(BLOCK[0]) - 1.0, np.array(BLOCK[1]) + 1.0
    a = sdf_volume(f, lo, hi, h_min=0.2)
    b = sdf_volume(f, lo, hi, h_min=0.1)
    return b, abs(b - a)


def m3_opening(tools_args):
    """Scene 2 truth: material on the A axis up to the P axis, and connected air pockets."""
    m = M3.block()
    for a in tools_args:
        m = m - m3_tool(a, 2048)
    probe = M3.cylinder((0, 0, 0), 1.0, 36.0, 64)
    probe = probe.transform(np.column_stack([[1, 0, 0], [0, 0, -1], [0, 1, 0], [-22, -28, 30]]))
    return (m ^ probe).volume(), len(M3.block().__sub__(m).decompose())


# ----------------------------------------------------------------------------- run

def run_scene(sc):
    out_dir = os.path.join(DATA, sc["id"])
    os.makedirs(out_dir, exist_ok=True)
    bad_shape, nom_shape = occt_block(), occt_block()
    steps = []
    applied = []
    from OCP.BRepCheck import BRepCheck_Analyzer

    v_block = volume(bad_shape)
    m3v0, m3e0, _ = truth_m3([])
    sv0, se0 = truth_sdf([])
    steps.append({
        "index": 0, "label": "block", "operation": "Start with the block", "params": sc["part"],
        "occt": None,
        "checks": {"valid": bool(BRepCheck_Analyzer(bad_shape).IsValid()), "solids": count(bad_shape, "solid"),
                   "volume": v_block, "max_tolerance": max_tolerance(bad_shape),
                   "truth_m3": m3v0, "truth_m3_err": m3e0, "truth_sdf": sv0, "truth_sdf_err": se0,
                   "verdict": "ok", "failure": None},
        "mesh": write_glb(os.path.join(out_dir, "step0_part.glb"), tessellate(bad_shape)),
        "tool_mesh": None, "fault_mesh": None, "truth_mesh": None, "loose_edges": [], "focus": [0, 0, 25],
    })
    prev_valid = True
    for k, (label, op_text, param_text, argf) in enumerate(sc["steps"], start=1):
        bad_args, nom_args = argf(sc["bad"]), argf(sc["nominal"])
        tool = occt_tool(bad_args)
        bad_shape, status = occt_cut(bad_shape, tool)
        nom_shape, _ = occt_cut(nom_shape, occt_tool(nom_args))
        applied.append(bad_args)

        from OCP.BRepCheck import BRepCheck_Analyzer
        valid = (not bad_shape.IsNull()) and bool(BRepCheck_Analyzer(bad_shape).IsValid())
        solids = 0 if bad_shape.IsNull() else count(bad_shape, "solid")
        vol = volume(bad_shape)
        m3v, m3e, m3_shape = truth_m3(applied)
        sv, se = truth_sdf(applied)
        mt = max_tolerance(bad_shape)
        loose = loose_edges(bad_shape) if not bad_shape.IsNull() else []
        loose_v = loose_vertices(bad_shape) if not bad_shape.IsNull() else []
        rejected = set(invalid_faces(bad_shape)) if not bad_shape.IsNull() else set()
        differs = set(unmatched_faces(bad_shape, nom_shape)) if not bad_shape.IsNull() else set()
        fault_ids = sorted(rejected | differs)

        reasons = []
        if solids != 1:
            reasons.append("empty" if solids == 0 else "solids")
        if not valid and solids:
            reasons.append("invalid")
        volume_ok = abs(vol - m3v) <= max(1.0, 10 * m3e)
        if not volume_ok:
            reasons.append("volume")
        extra = {}
        covering, opening_path = None, None
        if sc["id"] == "case2" and label == "A":
            covered, area, covering = opening_covered(bad_shape)
            on_axis, pockets = m3_opening(applied)
            p_args = sc["steps"][0][3](sc["bad"])           # P: depth 34, spot face 2.5
            patch, patch_area = m3_opening_patch(p_args, bad_args)
            opening_path = write_glb(os.path.join(out_dir, f"step{k}_opening.glb"), manifold_mesh(patch))
            extra = {"p_wall_covers_opening": covered, "p_wall_area": area,
                     "p_wall_full_area": 2 * math.pi * (p_args[2] / 2) * (p_args[3] - p_args[5]),
                     "probe_point": [-22.0, 3.0, 30.0],   # where A breaks into P; used by opening_covered()
                     "opening_centre": list(np.mean(np.asarray(patch.to_mesh().vert_properties)[:, :3], axis=0)),
                     "truth_opening_area": patch_area,
                     "truth_material_on_A_axis": on_axis, "truth_air_pockets": pockets}
            if covered:
                reasons.append("covered")
        faces_info = face_info(bad_shape, fault_ids, rejected, differs) if fault_ids else []
        title, lines = describe(reasons, vol, m3v, loose, loose_v, prev_valid, extra, faces_info)
        failure = "; ".join(lines) if lines else None
        verdict = "fault" if reasons else "ok"
        # shown in red: for the junction case only the covering wall face, so port A stays neutral
        shown = [covering] if "covered" in reasons and covering is not None else fault_ids
        for f in faces_info:
            f["shown_in_red"] = f["index"] in shown
            f["role"] = "bore wall covering the junction" if f["index"] == covering else None
        # the volume is still right while the topology is already broken: say so, from the numbers
        insight = "Volume still right. Topology already broken." if (not valid and solids and volume_ok) else None

        # tool clipped to the block, for the camera focus
        tm = tessellate(tool, deflection=0.05)
        focus = list(np.clip(tm[0].mean(axis=0), BLOCK[0], BLOCK[1])) if tm is not None else [0, 0, 25]
        # the part mesh; faces whose BRepMesh triangulation is broken are drawn from their surfaces
        part_patched = []
        part_mesh = tessellate(bad_shape, patched=part_patched) if not bad_shape.IsNull() and faces(bad_shape) else None
        note_patches(faces_info, part_patched)
        step = {
            "index": k, "label": label, "operation": op_text, "params": param_text.format(**sc["bad"]),
            "occt": {**status, "brepcheck_valid": valid},
            "checks": {"valid": valid, "solids": solids, "volume": vol, "max_tolerance": mt,
                       "truth_m3": m3v, "truth_m3_err": m3e, "truth_sdf": sv, "truth_sdf_err": se,
                       "verdict": verdict, "verdict_title": title, "detail_lines": lines, "insight": insight,
                       "failure": failure, "reasons": reasons, **extra},
            "mesh": write_glb(os.path.join(out_dir, f"step{k}_part.glb"), part_mesh),
            "mesh_patched_faces": part_patched,
            "tool_mesh": write_glb(os.path.join(out_dir, f"step{k}_tool.glb"), tm),
            "fault_mesh": write_glb(os.path.join(out_dir, f"step{k}_fault.glb"),
                                    tessellate(bad_shape, subset=set(shown))) if shown else None,
            # the same red faces split in two, for the x-ray view: faces BRepCheck rejects on
            # their own, and faces that only differ from the nominal run (zero-area faces
            # have no triangles, so they draw nothing)
            "rejected_mesh": write_glb(os.path.join(out_dir, f"step{k}_rejected.glb"),
                                       tessellate(bad_shape, subset=set(shown) & rejected))
            if set(shown) & rejected and set(shown) - rejected else None,
            "differs_mesh": write_glb(os.path.join(out_dir, f"step{k}_differs.glb"),
                                      tessellate(bad_shape, subset=set(shown) - rejected))
            if set(shown) & rejected and set(shown) - rejected else None,
            "fault_faces": fault_ids,
            "fault_faces_info": faces_info,
            "opening_mesh": opening_path,
            "truth_mesh": write_glb(os.path.join(out_dir, f"step{k}_truth.glb"), manifold_mesh(m3_shape)),
            "loose_edges": loose,
            "loose_vertices": loose_v[:8],
            "focus": focus,
            "tool_axis": list(map(float, bad_args[1])),
        }
        steps.append(step)
        prev_valid = valid
        print(f"  {sc['id']} step {k} {label:3s} done={status['is_done']} valid={valid} solids={solids} "
              f"V={vol:.3f} truth={m3v:.3f} verdict={verdict} {failure or ''}", flush=True)
    out = {k: v for k, v in sc.items() if k not in ("steps", "nominal", "bad")}
    fmt = {**sc["bad"], **{k + "_nom": v for k, v in sc["nominal"].items()}}
    if "T_cb_d" in sc["bad"]:
        overlap_mm = (sc["bad"]["T_cb_d"] - sc["nominal"]["T_cb_d"]) / 2      # outline radius change
        fmt["overlap_nm"] = f"{overlap_mm * 1e6:.2f}"
        # the caption's "1.5 nanometre" must be the diameter change actually run
        assert abs((sc["bad"]["T_cb_d"] - sc["nominal"]["T_cb_d"]) * 1e6 - 1.5) < 1e-6, "caption out of date"
    out["trigger"] = sc["trigger"].format(**fmt)
    if sc.get("footnote"):
        out["footnote"] = sc["footnote"].format(**fuzzy_workaround(sc), truth=steps[-1]["checks"]["truth_m3"])

    # scale of the change, in nanometres of diameter, from the parameters actually run
    (key,) = sc["bad"].keys()
    nm = (sc["bad"][key] - sc["nominal"][key]) * 1e6
    assert abs(nm - sc["claimed_nm"]) < 1e-6, f"caption says {sc['claimed_nm']} nm, run used {nm} nm"
    nm_text = f"{nm:.1f}".rstrip("0").rstrip(".")
    if sc.get("caption_sub"):
        out["caption_sub"] = sc["caption_sub"].format(bad=sc["bad"][key], nom=sc["nominal"][key], nm=nm_text)
    out["end_card"] = end_card(sc, steps, nm_text)
    return out | {"params_bad": sc["bad"], "params_nominal": sc["nominal"], "steps": steps}


def end_card(sc, steps, nm_text):
    """Summary after the last step. Every clause is checked against the run before it is written."""
    ops = [s for s in steps if s["occt"]]
    done = sum(s["occt"]["is_done"] for s in ops)
    last = steps[-1]["checks"]
    facts = [f"OCCT volume {last['volume']:.3f} mm3", f"manifold3d truth {last['truth_m3']:.3f} mm3"]
    if sc["id"] == "case1":
        assert done == len(ops) and last["solids"] == 0
        gone = last["truth_m3"] - last["volume"]
        return {"headline": f"{len(ops)} operations. OCCT said done {done} times.",
                "in": f"a {nm_text} nm change", "out": f"{gone:,.1f} mm3 of part gone", "facts": facts}
    assert done == len(ops) and steps[-1]["occt"]["brepcheck_valid"] and last["p_wall_covers_opening"]
    return {"headline": f"{len(ops)} operations. OCCT said done and valid.",
            "in": f"a {nm_text} nm change", "out": "two drillings that never connect",
            "facts": facts + [f"bore wall kept {last['p_wall_area']:.1f} of {last['p_wall_full_area']:.1f} mm2"]}


def describe(reasons, vol, truth, loose, loose_v, prev_valid, extra, faces_info):
    """Verdict title and detail lines, from the measured values only."""
    if not reasons:
        return None, []
    titles = [("covered", "Junction not opened"), ("empty", "Empty result"), ("invalid", "Invalid shape"),
              ("volume", "Wrong volume"), ("solids", "Wrong solid count")]
    title = next(t for r, t in titles if r in reasons)
    lines = []
    d = vol - truth
    if "covered" in reasons:
        whole = abs(extra["p_wall_area"] - extra["p_wall_full_area"]) < 0.05
        lines.append(f"OCCT kept {'the whole' if whole else 'part of the'} bore wall "
                     f"({extra['p_wall_area']:.1f} of {extra['p_wall_full_area']:.1f} mm2)")
        lines.append(f"volume off by {abs(d):.3f} mm3")
        return title, lines
    if "empty" in reasons:
        lines.append(f"0 solids: {truth - vol:.3f} mm3 of part gone")
    if "invalid" in reasons:
        if loose:
            e = max(loose, key=lambda q: q["tolerance_mm"])
            lines.append(f"an edge {e['length_mm'] * 1000:.1f} um long carries a tolerance of {e['tolerance_mm']:.1f} mm")
        elif loose_v:
            lines.append(f"a vertex carries a tolerance of {loose_v[0]['tolerance_mm']:.1f} mm")
        for f in faces_info:
            if f["rejected_by_brepcheck"]:
                top = f["type"] == "plane" and abs(f["centroid"][2] - BLOCK[1][2]) < 1e-6
                lines.append("the rejected face is the whole top face" if top
                             else f"rejected face: {f['type']}, {f['area']:.1f} mm2")
        others = [f for f in faces_info if not f["rejected_by_brepcheck"]]
        if others:
            lines.append(f"{len(others)} more face{'s' if len(others) > 1 else ''} differ from the nominal run")
    if "volume" in reasons and "empty" not in reasons:
        lines.append(f"volume {abs(d):.3f} mm3 {'low' if d < 0 else 'high'} against the truth")
    if not prev_valid:
        lines.append("input to this cut was already invalid")
    return title, lines


def main():
    t0 = time.time()
    import cadquery
    import manifold3d

    os.makedirs(DATA, exist_ok=True)
    scenes = []
    for sc in (SCENE1, SCENE2):
        print(f"scene {sc['id']}", flush=True)
        scenes.append(run_scene(sc))
    meta = {
        "generated_by": "demo/trace.py",
        "seconds": round(time.time() - t0, 1),
        "platform": platform.platform(),
        "python": sys.version.split()[0],
        "cadquery": cadquery.__version__,
        "occt": occt_version(),
        "manifold3d": getattr(manifold3d, "__version__", None) or pkg_version("manifold3d"),
        "units": "mm, mm2, mm3; meshes in the CAD frame (Z up)",
        "truth_note": "truth_m3: manifold3d, extrapolated from 1024 and 2048 segments, err = |V2048 - Vext|; "
                      "truth_sdf: octree SDF integration at 0.1 mm, err = |V0.1 - V0.2|; "
                      f"truth meshes: the same manifold3d booleans at {GHOST_SEGMENTS} segments, for display",
    }
    with open(os.path.join(DATA, "trace.json"), "w", encoding="utf-8") as fh:
        json.dump({"meta": meta, "scenes": scenes}, fh, indent=1, default=float)
    print(f"wrote {os.path.join(DATA, 'trace.json')} in {meta['seconds']} s")


def occt_version():
    import glob
    import re

    import OCP

    libs = glob.glob(os.path.join(os.path.dirname(os.path.dirname(OCP.__file__)), "cadquery_ocp.libs", "*TKernel*"))
    for f in libs:
        hits = re.findall(rb"(?<![0-9.])([78]\.\d\.\d)(?![0-9])", open(f, "rb").read())
        if hits:
            return hits[0].decode()
    return pkg_version("cadquery-ocp")


def pkg_version(name):
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version(name)
    except PackageNotFoundError:
        return None


if __name__ == "__main__":
    main()
