"""Does UnifySameDomain write into its input? Checked on our own synthetic S (no dataset files).

S = real/upstream/usd_concat_S.brep (built by usd_concat_repro.py). One variant per process:
read S fresh, write its BREP text, run ShapeUpgrade_UnifySameDomain(S, True, True, CONCAT) with
AllowInternalEdges(False) (CadQuery's clean), SafeInputMode left at its default unless SAFE is
given, write S's BREP text again from the same handle, and compare. Each edge of S is also
written alone before and after, so a change can be pinned to edges. Handles are taken before
the call; topology does not change, so the edge order is the same before and after.

    python usd_inplace_S.py CONCAT [SAFE] [--no-build] [--target=S|copy_geom|copy_topo]
        CONCAT 1 | 0; SAFE default | 1 | 0; --no-build: construct only (control)
        --target: clean S itself (default) or BRepBuilderAPI_Copy(S, True / False) of S read fresh;
        for a copy, S's own text is compared too, and both shapes' tables are printed before the call.

Changed lines are +/- lines of a unified diff of the BREP text (as the L25 blind check counts).
Dumps go to real/runs_verify/inplace_S/ (git-ignored).
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[2]))
import nopopup  # noqa: E402

nopopup.on()  # L05

import difflib  # noqa: E402
import re  # noqa: E402
from collections import Counter  # noqa: E402
from pathlib import Path  # noqa: E402

from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface  # noqa: E402
from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.BRepGProp import BRepGProp  # noqa: E402
from OCP.BRepTools import BRepTools  # noqa: E402
from OCP.GProp import GProp_GProps  # noqa: E402
from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance  # noqa: E402
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # noqa: E402
from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_VERTEX  # noqa: E402
from OCP.TopExp import TopExp  # noqa: E402
from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape  # noqa: E402
from OCP.TopoDS import TopoDS, TopoDS_Shape  # noqa: E402

HERE = Path(__file__).resolve().parent
S_FILE = HERE / "usd_concat_S.brep"
OUT = HERE.parent / "runs_verify" / "inplace_S"
CURVE = {0: "line", 1: "circle", 2: "ellipse", 3: "hyperbola", 4: "parabola", 5: "bezier", 6: "bspline",
         7: "offset", 8: "other"}
SURF = {0: "plane", 1: "cylinder", 2: "cone", 3: "sphere", 4: "torus", 5: "bezier", 6: "bspline",
        7: "revolution", 8: "extrusion", 9: "offset", 10: "other"}


def volume(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s, g, 1e-9, False)  # as usd_concat_repro.py
    return g.Mass()


def area(f):
    g = GProp_GProps()
    BRepGProp.SurfaceProperties_s(f, g)
    return g.Mass()


def max_tol(s):
    t = ShapeAnalysis_ShapeTolerance()
    return max(t.Tolerance(s, 1, k) for k in (TopAbs_VERTEX, TopAbs_EDGE, TopAbs_FACE))


def items(s, kind):
    m = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(s, kind, m)
    return [m.FindKey(i) for i in range(1, m.Extent() + 1)]


def desc(s):
    return (f"V {volume(s):.4f} valid {BRepCheck_Analyzer(s).IsValid()} max tol {max_tol(s):.3g} "
            f"F/E/V {len(items(s, TopAbs_FACE))}/{len(items(s, TopAbs_EDGE))}/{len(items(s, TopAbs_VERTEX))}")


def read(p):
    s = TopoDS_Shape()
    BRepTools.Read_s(s, str(p), BRep_Builder())
    return s


def write(s, p):
    BRepTools.Write_s(s, str(p))
    return p.read_text().splitlines()


def changed(a, b):
    return sum(1 for x in difflib.unified_diff(a, b, lineterm="", n=0) if x[:1] in "+-" and x[:3] not in ("+++", "---"))


def sections(lines):
    """Header counts: Locations, Curve2ds, Curves, Surfaces, TShapes, ..."""
    return {m.group(1): int(m.group(2)) for x in lines if (m := re.match(r"^([A-Za-z0-9]+) (\d+)$", x))}


def tshape_blocks(lines):
    """TShapes section split into (type, block text) in file order."""
    i = next(k for k, x in enumerate(lines) if x.startswith("TShapes "))
    blocks, cur = [], None
    for x in lines[i + 1:]:
        if x in ("Ve", "Ed", "Wi", "Fa", "Sh", "So", "CS", "Co"):
            cur = [x]
            blocks.append(cur)
        elif cur is not None:
            cur.append(x)
    return [(b[0], "\n".join(b)) for b in blocks]


def edge_reps(text):
    """Representation lines of an Ed block: code 1 = 3D curve, 2 = pcurve on a surface, 3 = seam
    pair on a closed surface, 4 = regularity; the surface index is the field after the curve(s)."""
    rows = text.split("\n")[2:]
    out = []
    for r in rows:
        f = r.split()
        if not f or f[0] == "0":
            break
        out.append(r.strip())
    return out


HEADER = re.compile(r"^[A-Z][A-Za-z0-9]* \d+$")
HUGE = 1e90


def section(lines, name):
    """Lines of one table (Curve2ds, Curves, Surfaces, ...), without its header line."""
    i = next(k for k, x in enumerate(lines) if x.startswith(name + " "))
    j = next((k for k in range(i + 1, len(lines)) if HEADER.match(lines[k])), len(lines))
    return lines[i + 1:j]


def bspline_poles(block):
    """Pole facts of a BSpline surface entry (BREP code 9): header, poles per axis >= 1e90, max |coord|."""
    from OCP.Precision import Precision
    t = " ".join(block).split()
    if t[0] != "9":
        return f"type code {t[0]} (not a BSpline surface)"
    ur, vr, up, vp, ud, vd, nu, nv, nku, nkv = (int(x) for x in t[1:11])
    per = 4 if (ur or vr) else 3
    c = [float(x) for x in t[11:11 + per * nu * nv]]
    axes = [c[k::per] for k in range(3)]
    inf = Precision.Infinite_s()
    huge = [sum(abs(v) >= HUGE for v in a) for a in axes]
    at_inf = [sum(abs(v) == inf for v in a) for a in axes]
    return (f"u/v rational {ur}/{vr}, periodic {up}/{vp}, degree {ud}/{vd}, poles {nu} x {nv} = {nu * nv}, "
            f"knots {nku}/{nkv}; poles with |coord| >= 1e90 by axis x/y/z {huge[0]}/{huge[1]}/{huge[2]}; "
            f"max |coord| x/y/z {max(map(abs, axes[0])):.4g}/{max(map(abs, axes[1])):.4g}/{max(map(abs, axes[2])):.4g}; "
            f"|coord| == Precision::Infinite ({inf:g}) by axis {at_inf[0]}/{at_inf[1]}/{at_inf[2]}; "
            f"numbers >= 1e90 in the whole entry {sum(1 for x in t if abs(float(x)) >= HUGE)}")


def edge_label(e, faces_of):
    c = BRepAdaptor_Curve(TopoDS.Edge_s(e))
    p = c.Value((c.FirstParameter() + c.LastParameter()) / 2)
    fs = [SURF.get(int(BRepAdaptor_Surface(TopoDS.Face_s(f)).GetType()), "?") for f in faces_of]
    return f"{CURVE.get(int(c.GetType()), '?')} mid ({p.X():.3f}, {p.Y():.3f}, {p.Z():.3f}) faces {'+'.join(fs)}"


def tables(lines):
    """What a shape's BREP text holds: table counts, faces per surface entry, pcurve records."""
    h = sections(lines)
    fa = [x.split("\n")[1].split() for t, x in tshape_blocks(lines) if t == "Fa"]
    surf_of_face = Counter(f[2] for f in fa)
    reps = Counter(r.split()[0] for t, x in tshape_blocks(lines) if t == "Ed" for r in edge_reps(x))
    return (f"Curve2ds {h.get('Curve2ds')}, Curves {h.get('Curves')}, Surfaces {h.get('Surfaces')}, "
            f"TShapes {h.get('TShapes')}; {len(fa)} faces on {len(surf_of_face)} surface entries "
            f"(entries used by 2+ faces: {sorted(n for n in surf_of_face.values() if n > 1)}); "
            f"edge records by code {dict(sorted(reps.items()))}")


def main(args):
    build = "--no-build" not in args
    target = next((a.split("=", 1)[1] for a in args if a.startswith("--target=")), "S")
    args = [a for a in args if a != "--no-build" and not a.startswith("--target=")]
    concat = args[0] == "1"
    safe = args[1] if len(args) > 1 else "default"
    tag = f"{target}_c{int(concat)}_s{safe}_b{int(build)}"
    OUT.mkdir(parents=True, exist_ok=True)
    S0 = read(S_FILE)
    if target == "S":
        S = S0
    else:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
        S = BRepBuilderAPI_Copy(S0, target == "copy_geom").Shape()
        so0 = write(S0, OUT / f"Sorig_before_{tag}.brep")
        print(f"target {target}: BRepBuilderAPI_Copy(S, copyGeom={target == 'copy_geom'}), taken from S read fresh")
        print(f"  S tables:    {tables(so0)}")
        print(f"  copy tables: {tables(write(S, OUT / f'copy_tables_{tag}.brep'))}")
    print(f"{target} ({S_FILE.name}), UnifySameDomain({target}, True, True, {concat}), AllowInternalEdges False, "
          f"SafeInputMode {safe}, {'Build' if build else 'no Build (control)'}")
    print(f"  {target} before: {desc(S)}")
    faces = items(S, TopAbs_FACE)
    edges = items(S, TopAbs_EDGE)
    anc = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(S, TopAbs_EDGE, TopAbs_FACE, anc)
    labels = [edge_label(e, list(anc.FindFromKey(e))) for e in edges]
    areas0 = [area(f) for f in faces]
    s0 = write(S, OUT / f"S_before_{tag}.brep")
    e0 = [write(e, OUT / f"e{i}_before_{tag}.brep") for i, e in enumerate(edges, 1)]

    up = ShapeUpgrade_UnifySameDomain(S, True, True, concat)
    up.AllowInternalEdges(False)
    if safe != "default":
        up.SetSafeInputMode(safe == "1")
    res = None
    if build:
        up.Build()
        res = up.Shape()
        print(f"  result:   {desc(res)}")

    if target != "S":
        so1 = write(S0, OUT / f"Sorig_after_{tag}.brep")
        print(f"  original S (not cleaned): BREP text {'IDENTICAL' if so0 == so1 else f'DIFFERS, {changed(so0, so1)} changed lines'}")
    s1 = write(S, OUT / f"S_after_{tag}.brep")
    print(f"  {target} after (same handle): {desc(S)}")
    print(f"  {target} after, read back from its file: {desc(read(OUT / f'S_after_{tag}.brep'))}")
    if s0 == s1:
        print(f"  {target} BREP text IDENTICAL ({len(s0)} lines)")
        return
    h0, h1 = sections(s0), sections(s1)
    print(f"  {target} BREP text DIFFERS: {changed(s0, s1)} changed lines ({len(s0)} -> {len(s1)} lines)")
    print("  section counts: " + ", ".join(f"{k} {h0.get(k)} -> {h1.get(k)}" for k in h0 if h0.get(k) != h1.get(k))
          + "; unchanged: " + ", ".join(k for k in h0 if h0.get(k) == h1.get(k)))
    for name in ("Curve2ds", "Curves"):
        print(f"  {name} table: {'byte-identical' if section(s0, name) == section(s1, name) else 'CHANGED'}")
    sf0, sf1 = section(s0, "Surfaces"), section(s1, "Surfaces")
    ops = difflib.SequenceMatcher(None, sf0, sf1, autojunk=False).get_opcodes()
    other_ops = [op for op in ops if op[0] not in ("equal", "insert")]
    inserted = [sf1[j1:j2] for tag, _, _, j1, j2 in ops if tag == "insert"]
    print(f"  Surfaces table: old entries {'byte-identical' if not other_ops else f'CHANGED {other_ops}'}; "
          f"{len(inserted)} inserted block(s) of {[len(b) for b in inserted]} lines")
    res_text = write(res, OUT / f"result_{tag}.brep") if res is not None else []
    res_srf = "\n".join(section(res_text, "Surfaces")) if res_text else ""
    for k, b in enumerate(inserted, 1):
        print(f"    inserted surface {k}: {bspline_poles(b)}; in the result's Surfaces table: "
              f"{'yes' if res_text and chr(10).join(b) in res_srf else 'no'}")
    b0, b1 = tshape_blocks(s0), tshape_blocks(s1)
    kinds = Counter(t for (t, x), (_, y) in zip(b0, b1) if x != y)
    print(f"  TShape blocks changed by type: {dict(kinds)} of {dict(Counter(t for t, _ in b0))}")
    for kind in ("Ve", "Wi", "Fa", "Sh", "So"):
        for (t, x), (_, y) in zip(b0, b1):
            if t == kind and x != y:
                print(f"    {kind} block changed:\n      before {x!r}\n      after  {y!r}")
    da = [(i, a, b) for i, (a, b) in enumerate(zip(areas0, [area(f) for f in faces]), 1) if a != b]
    print(f"  face areas changed (map index, before, after): {da if da else 'none'}")
    n_changed = []
    for i, (e, a, lab) in enumerate(zip(edges, e0, labels), 1):
        b = write(e, OUT / f"e{i}_after_{tag}.brep")
        if a == b:
            continue
        n_changed.append(i)
        ha, hb = sections(a), sections(b)
        ea, eb = tshape_blocks(a), tshape_blocks(b)
        ra = next(x for t, x in reversed(ea) if t == "Ed")
        rb = next(x for t, x in reversed(eb) if t == "Ed")
        head_a, head_b = ra.split("\n")[1].strip(), rb.split("\n")[1].strip()
        other = [t for (t, x), (_, y) in zip(ea, eb) if x != y and t != "Ed"]
        print(f"  edge {i} ({lab}): {changed(a, b)} changed lines; Curve2ds {ha.get('Curve2ds')} -> "
              f"{hb.get('Curve2ds')}, Curves {ha.get('Curves')} -> {hb.get('Curves')}, Surfaces "
              f"{ha.get('Surfaces')} -> {hb.get('Surfaces')}; tol/flags line {'same' if head_a == head_b else f'{head_a!r} -> {head_b!r}'}"
              f"; other blocks changed: {other or 'none'}")
        print(f"      reps before {edge_reps(ra)}")
        print(f"      reps after  {edge_reps(rb)}")
    print(f"  edges whose own BREP text changed: {len(n_changed)} of {len(edges)} ({n_changed})")
    if res is not None:
        m = TopTools_IndexedMapOfShape()
        TopExp.MapShapes_s(res, TopAbs_EDGE, m)
        shared = [i for i, e in enumerate(edges, 1) if m.Contains(e)]
        print(f"  {target} edges that are also result edges (IsSame): {len(shared)} of {len(edges)} {shared}; "
              f"of the changed edges: {len([i for i in n_changed if i in shared])} of {len(n_changed)}")


if __name__ == "__main__":
    main(sys.argv[1:])
