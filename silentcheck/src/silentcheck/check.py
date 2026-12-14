"""Checks one STEP file or one CadQuery script for silent OCCT failures.

Verdicts:
  OK              every check passed. When the second engine could not run on some step, the
                  reason says "OCCT checks only" for it; OK never hides that.
  REFUSED         the kernel or the script raised an error, or the file could not be read.
  SILENTLY WRONG  a shape came back without an error but fails a check: OCCT's own validity check
                  (BRepCheck) says it is invalid, its volume is zero or negative, or a second
                  engine does not reproduce its volume.

The second engine is manifold3d, a mesh boolean library that shares no code with OCCT. In a
CadQuery script every boolean (fuse, cut, intersect) and every clean step is redone there: the
operands are meshed (a copy of each, never the shape itself) and the same operation is run on the
meshes. A STEP file holds only the final shape, not the operations that made it, so nothing can be
redone: a STEP check runs OCCT's own checks and compares OCCT's volume with the volume of its own
mesh (not an independent engine), and says so in its reason.

Nothing here opens a network connection.
"""
from __future__ import annotations

import os
import runpy
import sys
import traceback
from dataclasses import asdict, dataclass, field
from pathlib import Path

OK, REFUSED, WRONG = "OK", "REFUSED", "SILENTLY WRONG"
REL_TOL = 1e-3        # volumes agree when within 0.1 % of the larger one (or the mesh error bound)
MESH_REL_DEFL = 2e-4  # linear mesh deflection, relative to the bounding box diagonal
MESH_ANG_DEFL = 0.05  # angular mesh deflection, radians
OPS = {"BRepAlgoAPI_Fuse": "fuse", "BRepAlgoAPI_Cut": "cut", "BRepAlgoAPI_Common": "intersect"}


@dataclass
class Step:
    n: int
    op: str                       # fuse, cut, intersect, clean, result, solid
    verdict: str
    reason: str
    occt_volume: float | None = None
    engine_volume: float | None = None
    engine: str = ""              # "manifold3d", "OCCT mesh (not independent)" or "none (why)"
    error: float | None = None    # (occt_volume - engine_volume) / |engine_volume|
    valid: bool | None = None     # BRepCheck on the result


@dataclass
class Report:
    path: str
    mode: str                     # "step" or "script"
    verdict: str = OK
    reason: str = ""
    versions: dict = field(default_factory=dict)
    steps: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


class MeshError(ValueError):
    """The shape could not be turned into a closed mesh for the second engine."""


class UsageError(ValueError):
    """The path is neither a STEP file nor a Python script."""


# ---------------------------------------------------------------- OCCT measures


def occt_volume(shape) -> float:
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, g, 1e-9, False)  # the default precision can be off by mm3
    return g.Mass()


def occt_valid(shape) -> bool:
    from OCP.BRepCheck import BRepCheck_Analyzer
    return (not shape.IsNull()) and bool(BRepCheck_Analyzer(shape).IsValid())


def solids_of(shape) -> list:
    from OCP.TopAbs import TopAbs_SOLID
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    out, ex = [], TopExp_Explorer(shape, TopAbs_SOLID)
    while ex.More():
        out.append(TopoDS.Solid_s(ex.Current()))
        ex.Next()
    return out


def mesh_arrays(shape, rel_defl: float = MESH_REL_DEFL, ang_defl: float = MESH_ANG_DEFL):
    """(vertices N x 3, triangles M x 3) of a mesh of a copy of the shape, triangles wound
    outward by face orientation. Raises MeshError when a face gets no triangles. The checks use
    the default deflections; only the --html picture asks for coarser ones."""
    import numpy as np
    from OCP.Bnd import Bnd_Box
    from OCP.BRep import BRep_Tool
    from OCP.BRepBndLib import BRepBndLib
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    s = BRepBuilderAPI_Copy(shape).Shape()
    bb = Bnd_Box()
    BRepBndLib.Add_s(s, bb)
    if bb.IsVoid():
        raise MeshError("empty shape")
    diag = bb.CornerMin().Distance(bb.CornerMax())
    BRepMesh_IncrementalMesh(s, rel_defl * diag, False, ang_defl, True)
    verts, tris = [], []
    ex = TopExp_Explorer(s, TopAbs_FACE)
    while ex.More():
        f = TopoDS.Face_s(ex.Current())
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(f, loc)
        if tri is None or tri.NbTriangles() == 0:
            raise MeshError("a face has no triangles")
        tr, base = loc.Transformation(), len(verts)
        for k in range(1, tri.NbNodes() + 1):
            p = tri.Node(k).Transformed(tr)
            verts.append((p.X(), p.Y(), p.Z()))
        rev = f.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            tris.append((base + a - 1, base + c - 1, base + b - 1) if rev else (base + a - 1, base + b - 1, base + c - 1))
        ex.Next()
    return np.array(verts, dtype=np.float64), np.array(tris, dtype=np.int64)


def mesh_volume(verts, tris) -> float:
    """Divergence-theorem volume, taken about the centre of the bounding box so that rounding does
    not grow with the distance from the origin (Codex r1 #4)."""
    import numpy as np
    v = verts - (verts.min(axis=0) + verts.max(axis=0)) / 2.0
    p, q, r = v[tris[:, 0]], v[tris[:, 1]], v[tris[:, 2]]
    return float(np.einsum("ij,ij->i", p, np.cross(q, r)).sum() / 6.0)


def to_manifold(shape):
    """(manifold3d solid, its mesh volume) from one mesh of the shape. Raises MeshError when the
    mesh is not a closed solid."""
    import numpy as np
    from manifold3d import Error, Manifold, Mesh64
    verts, tris = mesh_arrays(shape)
    m = Mesh64(vert_properties=np.ascontiguousarray(verts), tri_verts=np.ascontiguousarray(tris.astype(np.uint64)))
    # manifold3d 3.x merges in place and returns a bool; 4.x returns the merged mesh and leaves m as it was
    merged = m.merge()
    if isinstance(merged, Mesh64):
        m = merged
    # 4.x raises ManifoldError where 3.x returns a solid with an error status: the same MeshError either way
    try:
        solid = Manifold(m)
    except manifold_error() as e:  # e.code is the same Error value 3.x puts in status(): same text on both
        raise MeshError(f"mesh is not a closed solid ({getattr(e.code, 'name', e)})") from None
    if solid.status() != Error.NoError:
        raise MeshError(f"mesh is not a closed solid ({solid.status().name})")
    return solid, mesh_volume(verts, tris)


def manifold_error():
    """manifold3d 4.x's ManifoldError; () on 3.x, which has none (an empty except catches nothing)."""
    import manifold3d
    return getattr(manifold3d, "ManifoldError", ())


# ---------------------------------------------------------------- one checked step

ENGINE = "second engine (manifold3d)"
OWN_MESH = "OCCT's own mesh (not independent)"


def tolerance(engine: float, occt: float, mesh_err: float) -> float:
    return max(REL_TOL * max(abs(engine), abs(occt)), 20.0 * mesh_err, 1e-9)


def compare(step: Step, occt: float, engine: float, mesh_err: float, what: str, source: str = ENGINE) -> None:
    """Records both volumes and the error; a disagreement makes the step wrong unless an earlier
    check already did (that reason stays)."""
    step.occt_volume, step.engine_volume = occt, engine
    step.engine = "manifold3d" if source == ENGINE else "OCCT mesh (not independent)"
    step.error = (occt - engine) / abs(engine) if abs(engine) > 1e-12 else None
    if step.verdict == OK and abs(occt - engine) > tolerance(engine, occt, mesh_err):
        step.verdict = WRONG
        pct = f"{100 * step.error:+.1f} %" if step.error is not None else "n/a"
        step.reason = f"{what}: OCCT volume {occt:.6g}, {source} {engine:.6g}, error {pct}"


def operand_problem(shapes) -> str | None:
    for s in shapes:
        if s.IsNull() or not solids_of(s):
            return "an operand is not a solid"
        if not occt_valid(s):
            return "an operand is invalid (an earlier step is wrong)"
        if occt_volume(s) <= 0:
            return "an operand has no positive volume (an earlier step is wrong)"
    return None


def result_step(n: int, op: str, result) -> Step:
    """The step with OCCT's own facts on the result; an invalid result is wrong whether or not
    the second engine can run (Codex r1 #2)."""
    step = Step(n, op, OK, "")
    step.valid = occt_valid(result)
    step.occt_volume = occt_volume(result) if not result.IsNull() else 0.0
    if not step.valid:
        step.verdict, step.reason = WRONG, f"{op}: OCCT's own check (BRepCheck) says the result is invalid"
    return step


def engine_off(step: Step, why: str) -> Step:
    step.engine = f"none ({why})"
    if step.verdict == OK:
        step.reason = f"OCCT checks only: {why}"
    return step


def check_boolean(n: int, op: str, args: list, tools: list, result) -> Step:
    """Redoes `args op tools` in manifold3d. The objects and the tools stay two groups, as OCCT
    treats them: (union of args) op (union of tools) (Codex r1 #1)."""
    step = result_step(n, op, result)
    why = operand_problem(args + tools)
    if why:
        return engine_off(step, why)
    try:
        a, t = [to_manifold(s) for s in args], [to_manifold(s) for s in tools]
    except MeshError as e:
        return engine_off(step, str(e))
    err = sum(abs(mv - occt_volume(s)) for (_, mv), s in zip(a + t, args + tools))
    ga, gt = a[0][0], t[0][0]
    for m, _ in a[1:]:
        ga = ga + m
    for m, _ in t[1:]:
        gt = gt + m
    out = ga + gt if op == "fuse" else (ga - gt if op == "cut" else ga ^ gt)
    try:
        engine_volume = out.volume()
    except manifold_error() as e:  # 4.x raises on a result with an error status; 3.x never raises here
        return engine_off(step, f"second engine result has an error ({getattr(e.code, 'name', e)})")
    compare(step, step.occt_volume, engine_volume, err, op)
    keep_shapes(step, out, result)
    return step


def keep_shapes(step: Step, engine_solid, occt_shape) -> None:
    """A wrong step keeps the second engine's solid and OCCT's shape for the --html picture (plain
    attributes, not dataclass fields: --json and the verdict do not see them)."""
    if step.verdict == WRONG:
        step.engine_solid, step.occt_shape = engine_solid, occt_shape


def check_clean(n: int, before, after) -> Step:
    """A clean step must keep the shape: its volume is compared with the second engine's volume
    of the shape before the clean."""
    step = result_step(n, "clean", after)
    why = operand_problem([before])
    if why:
        return engine_off(step, why)
    try:
        m, mv = to_manifold(before)
    except MeshError as e:
        return engine_off(step, str(e))
    compare(step, step.occt_volume, m.volume(), abs(mv - occt_volume(before)), "clean changed the volume")
    keep_shapes(step, m, after)
    return step


def check_lone(n: int, op: str, shape) -> Step:
    """One solid with no history: OCCT's validity check, a positive volume, and OCCT's volume
    against the volume of its own mesh (not an independent engine)."""
    step = Step(n, op, OK, "", engine="OCCT mesh (not independent)")
    if shape.IsNull() or not solids_of(shape):
        step.verdict, step.reason, step.engine = WRONG, f"{op}: holds no solid", "none"
        return step
    step.valid = occt_valid(shape)
    step.occt_volume = occt_volume(shape)
    if not step.valid:
        step.verdict, step.reason = WRONG, f"{op}: OCCT's own check (BRepCheck) says it is invalid"
        step.engine = "none (invalid shape not meshed)"
        return step
    if step.occt_volume <= 0:
        step.verdict = WRONG
        step.reason = (f"{op}: volume is {'zero' if step.occt_volume == 0 else 'negative'} "
                       f"({step.occt_volume:.6g}): the solid is inside out or empty")
    try:
        verts, tris = mesh_arrays(shape)
    except MeshError as e:
        step.engine = f"none ({e})"
        return step
    compare(step, step.occt_volume, mesh_volume(verts, tris), 0.0, f"{op} volume", source=OWN_MESH)
    return step


# ---------------------------------------------------------------- the two modes


def versions() -> dict:
    from importlib.metadata import PackageNotFoundError, version
    out = {}
    try:
        import OCP
        out["OCP"] = OCP.__version__
    except Exception as e:  # noqa: BLE001
        out["OCP"] = f"not importable: {e}"
    for pkg in ("cadquery", "manifold3d"):
        try:
            out[pkg] = version(pkg)
        except PackageNotFoundError:
            out[pkg] = "not installed"
    return out


def check_step(path: Path) -> Report:
    rep = Report(str(path), "step", versions=versions())
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.STEPControl import STEPControl_Reader
    reader = STEPControl_Reader()
    if not path.is_file() or reader.ReadFile(str(path)) != IFSelect_RetDone:
        rep.verdict, rep.reason = REFUSED, "OCCT could not read the STEP file"
        return rep
    roots = reader.NbRootsForTransfer()
    done = reader.TransferRoots()
    if done < roots:  # Codex r1 #5: a part OCCT could not translate is not left out of an OK
        rep.verdict, rep.reason = REFUSED, f"OCCT translated only {done} of {roots} root(s) of the STEP file"
        return rep
    shape = reader.OneShape()
    solids = solids_of(shape) if not shape.IsNull() else []
    if not solids:
        rep.verdict, rep.reason = REFUSED, "the STEP file holds no solid"
        return rep
    rep.steps = [check_lone(k + 1, f"solid {k + 1}", s) for k, s in enumerate(solids)]
    rep.final_shapes = solids  # for the --html picture; not a field, so not in --json
    return summarize(rep, None)


def to_topods(obj) -> list:
    """TopoDS shapes in a script value: a CadQuery Workplane, Shape, Assembly-free list, or OCP shape."""
    from OCP.TopoDS import TopoDS_Shape
    if isinstance(obj, TopoDS_Shape):
        return [obj]
    if hasattr(obj, "vals"):          # cq.Workplane
        return [v.wrapped for v in obj.vals() if hasattr(v, "wrapped") and isinstance(v.wrapped, TopoDS_Shape)]
    if hasattr(obj, "wrapped") and isinstance(obj.wrapped, TopoDS_Shape):
        return [obj.wrapped]
    if isinstance(obj, (list, tuple)):
        return [s for o in obj for s in to_topods(o)]
    return []


def has_solid(shape) -> bool:
    """Steps on wires and faces (sketching) have no volume to check and are not recorded."""
    return not shape.IsNull() and bool(solids_of(shape))


class Hooks:
    """Wraps CadQuery's Shape._bool_op and Shape.clean while a script runs. Only these two are
    seen: free functions (cadquery.occ_impl.shapes.fuse and the like) and direct OCCT calls are
    not, and their shapes get only the final-shape checks."""

    def __init__(self):
        self.steps: list[Step] = []
        self.busy = False

    def __enter__(self):
        import cadquery as cq
        self.cls = cq.Shape
        self.orig_bool, self.orig_clean = cq.Shape._bool_op, cq.Shape.clean
        hooks = self

        def bool_op(shape, args, tools, op, *a, **k):
            args, tools = list(args), list(tools)
            out = hooks.orig_bool(shape, args, tools, op, *a, **k)
            name = OPS.get(type(op).__name__)
            # Codex r1 #7: any operand with a solid is enough; a non-solid operand makes it OCCT-only
            if name and not hooks.busy and any(has_solid(s.wrapped) for s in args + tools):
                hooks.record(lambda n: check_boolean(n, name, [s.wrapped for s in args],
                                                     [s.wrapped for s in tools], out.wrapped))
            return out

        def clean(shape, *a, **k):
            out = hooks.orig_clean(shape, *a, **k)
            if not hooks.busy and has_solid(shape.wrapped):
                hooks.record(lambda n: check_clean(n, shape.wrapped, out.wrapped))
            return out

        cq.Shape._bool_op, cq.Shape.clean = bool_op, clean
        return self

    def record(self, make) -> None:
        self.busy = True
        try:
            self.steps.append(make(len(self.steps) + 1))
        finally:
            self.busy = False

    def __exit__(self, *exc):
        self.cls._bool_op, self.cls.clean = self.orig_bool, self.orig_clean
        return False


def check_script(path: Path) -> Report:
    rep = Report(str(path), "script", versions=versions())
    if not path.is_file():
        rep.verdict, rep.reason = REFUSED, "the script file does not exist"
        return rep
    shown: list = []
    error = None
    argv, sys_path = sys.argv[:], sys.path[:]
    sys.argv, sys.path = [str(path)], [str(path.parent.resolve())] + sys.path
    cwd = os.getcwd()
    with Hooks() as hooks:
        try:
            ns = runpy.run_path(str(path), init_globals={"show_object": lambda obj, *a, **k: shown.append(obj)},
                                run_name="__main__")
        except BaseException as e:  # noqa: BLE001  a script error is the REFUSED verdict
            if isinstance(e, KeyboardInterrupt):
                raise
            ns = {}
            last = traceback.extract_tb(e.__traceback__)[-1]
            error = f"{type(e).__name__}: {e} (at {Path(last.filename).name}:{last.lineno})".strip()
        finally:
            sys.argv, sys.path = argv, sys_path
            os.chdir(cwd)
    rep.steps = hooks.steps
    if error is None:
        # Codex r1 #6: shown objects that hold no shape do not hide `result`
        finals = [s for o in shown for s in to_topods(o)] or to_topods(ns.get("result"))
        rep.final_shapes = finals  # for the --html picture; not a field, so not in --json
        for s in finals:
            # Codex r1 #3: each solid on its own, so a larger solid cannot hide an inside-out one
            for part in solids_of(s) or [s]:
                hooks.steps.append(check_lone(len(hooks.steps) + 1, "result", part))
        if not finals and not hooks.steps:
            rep.verdict, rep.reason = REFUSED, "the script made no shape to check (no result, no show_object)"
            return rep
    return summarize(rep, error)


def summarize(rep: Report, error: str | None) -> Report:
    wrong = [s for s in rep.steps if s.verdict == WRONG]
    if wrong:
        rep.verdict = WRONG
        rep.reason = f"step {wrong[0].n} ({wrong[0].op}): {wrong[0].reason}"
        if len(wrong) > 1:
            rep.reason += f" (and {len(wrong) - 1} more wrong step(s))"
        if error:
            rep.reason += f"; the script then raised {error}"
        return rep
    if error:
        rep.verdict, rep.reason = REFUSED, f"the script raised {error}"
        return rep
    ops = [s for s in rep.steps if s.op not in ("result",) and not s.op.startswith("solid")]
    engine = [s for s in ops if s.engine == "manifold3d"]
    if rep.mode == "step":
        rep.reason = (f"OCCT checks only: {len(rep.steps)} solid(s) valid with positive volume; a STEP file "
                      "holds no operations, so the second engine cannot redo them")
    elif not ops:
        rep.reason = ("OCCT checks only: the script ran no CadQuery boolean or clean on solids; the final "
                      "shape(s) are valid with positive volume")
    elif len(engine) == len(ops):
        rep.reason = f"{len(ops)} operation(s) redone by the second engine, all agree; final shape(s) valid"
    else:
        rep.reason = (f"OCCT checks only for {len(ops) - len(engine)} of {len(ops)} operation(s); "
                      f"the second engine agreed on the other {len(engine)}")
    return rep


def check_path(path: str | Path) -> Report:
    p = Path(path)
    if p.suffix.lower() in (".step", ".stp"):
        return check_step(p)
    if p.suffix.lower() == ".py":
        return check_script(p)
    raise UsageError(f"not a STEP file (.step, .stp) or a CadQuery script (.py): {p.name}")
