"""silentcheck --html: one self-contained page per report (the template ships three.js inline, so the
3D view works offline; only the fonts come from the web, and the page falls back to system fonts).

The page gets two JSON blocks: the report (as --json prints it, with the file name only, folders cut
from every message, the command as typed, and a "view" block with the words the page shows), and a
mesh: "result" is the final OCCT shape, "missing" is the second engine's shape minus OCCT's at the
first SILENTLY WRONG step (left out when there is none or it fails). Meshes are welded, coordinates
rounded to 3 decimals; the page stays under MAX_BYTES by meshing more coarsely, then by dropping
"missing", then by writing no mesh (null). A report too big for a page even without a mesh raises
PageTooLarge: the page is not written.
"""
from __future__ import annotations

import json
import re
from importlib.resources import files
from pathlib import Path

MAX_BYTES = 2_000_000
COARSEN = (1, 4, 16, 64, 256)  # deflection multipliers tried in order (linear, and angular up to MAX_ANG)
MAX_ANG = 0.8                  # radians
REPORT_TAG = '<script id="report" type="application/json">__REPORT__</script>'
MESH_TAG = '<script id="mesh" type="application/json">__MESH__</script>'

# a folder prefix: drive, UNC or root, then folder names, each followed by / \ or \\ (as in a repr)
_SEP = r"(?:\\{1,2}|/)"
_PART = r"[^\\/\s'\"<>|:*?]+"
FOLDERS = re.compile(rf"(?:(?<![\w])[A-Za-z]:{_SEP}|(?<![\w:/\\]){_SEP}{{1,2}}|(?<![\w])~{_SEP})(?:{_PART}{_SEP})*(?={_PART})")


class PageTooLarge(ValueError):
    pass


def template() -> str:
    return files("silentcheck").joinpath("report_template.html").read_text(encoding="utf-8").replace("\r\n", "\n")


def safe_json(obj) -> str:
    """JSON that cannot end its <script> block: every "</" becomes "<\\/" and "<!--" is escaped."""
    return json.dumps(obj, separators=(",", ":")).replace("</", "<\\/").replace("<!--", "<\\u0021--")


def strip_folders(text):
    """Cut every absolute folder from a message, keeping the file name (C:\\a\\b\\x.json -> x.json)."""
    return FOLDERS.sub("", text) if isinstance(text, str) else text


def num(v) -> str:
    return "n/a" if v is None else f"{v:,.2f}"


def pct(e) -> str:
    if e is None:
        return "n/a"
    return ("+" if e >= 0 else "\u2212") + f"{abs(100 * e):,.{3 if abs(e) < 0.01 else 1}f} %"


# The "Find the cause" box: one text, chosen by the first failing step (none on an OK page).
CAUSE_CLEAN = ("Rerun with `clean=False` on the unions before the failing step. If the volumes then "
               "agree, CadQuery's clean step is the trigger.")
CAUSE_INSIDE_OUT = ("The solid is inside out or empty. Check the step that made it; for an OCCT thickening, "
                    "this repo's safe_thicken shows a repair.")
CAUSE_RAISED = "OCCT or the script raised an error: the message above names it."
CLEAN_OPS = ("fuse", "cut", "intersect", "clean")


def cause(data: dict) -> str | None:
    """The "Find the cause" text, or None when the page shows no such box: an OK report, and a refusal
    that is not a raise (a missing file, a STEP file with no solid, a script that made no shape)."""
    if data["verdict"] == "OK":
        return None
    if data["verdict"] == "REFUSED":
        return CAUSE_RAISED if (data["reason"] or "").startswith("the script raised") else None
    first = next((s for s in data["steps"] if s["verdict"] == "SILENTLY WRONG"), None)
    if first is None:
        return "Start at the result, the first step that is wrong, and simplify the inputs it gets."
    if first["occt_volume"] is not None and first["occt_volume"] <= 0:  # zero or negative: inside out or empty
        return CAUSE_INSIDE_OUT
    if first["op"] in CLEAN_OPS:
        return CAUSE_CLEAN
    return f"Start at step {first['n']} ({first['op']}), the first step that is wrong, and simplify the inputs it gets."


def view(data: dict) -> dict:
    """The words the page shows, chosen from the verdict and what was measured (Codex r1 (html))."""
    steps = data["steps"]
    first = next((s for s in steps if s["verdict"] == "SILENTLY WRONG"), None)
    compared = (first is not None and first["engine"] == "manifold3d"
                and first["occt_volume"] is not None and first["engine_volume"] is not None)
    report = ("Report it", 'Open a "silent failure" issue on the silentcheck repo with your script, '
              "this report and the versions below.")
    if compared:
        summary = (f"At step {first['n']} ({first['op']}), OCCT returned {num(first['occt_volume'])} mm\u00b3 and "
                   f"called it {'valid' if first['valid'] else 'invalid'}. The second engine built "
                   f"{num(first['engine_volume'])} mm\u00b3 from the same inputs: {pct(first['error'])}.")
    else:
        summary = data["reason"] or "Every step agreed."
    if data["verdict"] == "OK":
        advice = [("Nothing to fix", "Every step silentcheck watched passed its checks. Keep this page with "
                   "the part if you need a record of the check.")]
    elif data["verdict"] == "REFUSED":
        advice = [("Fix the input first", f"silentcheck could not check this part: {data['reason']}. Fix that, "
                   "then run silentcheck again."),
                  ("Report it", "If silentcheck refused a part it should check, open an issue on the silentcheck "
                   "repo with your script, this report and the versions below.")]
        why = cause(data)
        if why:
            advice.insert(1, ("Find the cause", why))
    else:
        where = f"step {first['n']} ({first['op']})" if first else "the result"
        if compared:
            trust = ("OCCT raised no error, but the volume it returned disagrees with an engine that shares no "
                     "code with it. Do not export or measure it until the step is fixed.")
        else:
            trust = f"OCCT raised no error, but {where} fails a check: {(first or {}).get('reason') or data['reason']}. " \
                    "Do not export or measure it until the step is fixed."
        advice = [("Do not trust this shape yet", trust), ("Find the cause", cause(data)), report]
    return {"summary": summary, "advice": [list(a) for a in advice],
            "independent": sum(1 for s in steps if s["engine"] == "manifold3d")}


def weld(verts, tris) -> dict | None:
    """{"v": flat rounded coordinates, "t": flat indices}: vertices equal after rounding to 3
    decimals are merged, triangles that collapse are dropped."""
    import numpy as np
    verts, tris = np.asarray(verts, dtype=np.float64), np.asarray(tris, dtype=np.int64)
    if verts.ndim != 2 or tris.ndim != 2 or len(tris) == 0:
        return None
    r = np.round(verts[:, :3], 3) + 0.0  # + 0.0: no -0.0
    uniq, inv = np.unique(r, axis=0, return_inverse=True)
    t = inv.reshape(-1)[tris]
    t = t[(t[:, 0] != t[:, 1]) & (t[:, 1] != t[:, 2]) & (t[:, 0] != t[:, 2])]
    if len(t) == 0:
        return None
    used, t = np.unique(t, return_inverse=True)  # keep only vertices a triangle uses
    return {"v": [float(x) for x in uniq[used].reshape(-1)], "t": [int(i) for i in t.reshape(-1)]}


def result_mesh(shapes, factor: int) -> dict | None:
    import numpy as np

    from .check import MESH_ANG_DEFL, MESH_REL_DEFL, mesh_arrays
    vs, ts, base = [], [], 0
    for s in shapes:
        try:
            v, t = mesh_arrays(s, rel_defl=MESH_REL_DEFL * factor, ang_defl=min(MAX_ANG, MESH_ANG_DEFL * factor))
        except Exception:  # noqa: BLE001  a wire, a null shape, a face that does not mesh: not in the picture
            continue
        v, t = np.asarray(v), np.asarray(t)
        if v.ndim != 2 or t.ndim != 2 or len(t) == 0:
            continue
        vs.append(v[:, :3])
        ts.append(t + base)
        base += len(v)
    if not vs:
        return None
    return weld(np.concatenate(vs), np.concatenate(ts))


def missing_mesh(rep) -> dict | None:
    """Second engine minus OCCT at the first SILENTLY WRONG step that has both shapes."""
    from .check import WRONG, to_manifold
    step = next((s for s in rep.steps if s.verdict == WRONG), None)
    if step is None or getattr(step, "engine_solid", None) is None or getattr(step, "occt_shape", None) is None:
        return None
    try:
        occt, _ = to_manifold(step.occt_shape)
        mesh = (step.engine_solid - occt).to_mesh()
        return weld(mesh.vert_properties, mesh.tri_verts)
    except Exception:  # noqa: BLE001  any failure here only drops the red part of the picture
        return None


def fill(data: dict, mesh) -> str:
    html = template()
    assert html.count(REPORT_TAG) == 1 and html.count(MESH_TAG) == 1
    return (html.replace(REPORT_TAG, REPORT_TAG.replace("__REPORT__", safe_json(data)))
                .replace(MESH_TAG, MESH_TAG.replace("__MESH__", safe_json(mesh))))


def report_data(rep, command: str) -> dict:
    data = rep.to_dict()
    data["path"] = Path(data["path"]).name
    data["reason"] = strip_folders(data["reason"])
    data["versions"] = {k: strip_folders(v) for k, v in data["versions"].items()}  # "not importable: <error>"
    for s in data["steps"]:
        s["reason"], s["engine"] = strip_folders(s["reason"]), strip_folders(s["engine"])
    data["command"] = command
    data["view"] = view(data)
    return data


def page(rep, command: str) -> str:
    data = report_data(rep, command)
    if len(fill(data, None).encode("utf-8")) >= MAX_BYTES:
        raise PageTooLarge(f"the report alone ({len(data['steps'])} steps) does not fit in a "
                           f"{MAX_BYTES:,}-byte page")
    shapes = getattr(rep, "final_shapes", None) or []
    missing = missing_mesh(rep) if shapes else None
    results = {}
    # coarser meshes first; only when the coarsest one is still too big, drop the red part
    for miss in ([missing, None] if missing else [None]):
        for factor in COARSEN:
            if factor not in results:
                results[factor] = result_mesh(shapes, factor) if shapes else None
            if results[factor] is None:
                return fill(data, None)
            mesh = {"result": results[factor], "missing": miss} if miss else {"result": results[factor]}
            out = fill(data, mesh)
            if len(out.encode("utf-8")) < MAX_BYTES:
                return out
    return fill(data, None)


def write(rep, path: str | Path, command: str) -> None:
    Path(path).write_bytes(page(rep, command).encode("utf-8"))
