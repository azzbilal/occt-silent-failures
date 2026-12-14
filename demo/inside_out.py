"""Demo 2: a thickened square that OCCT calls valid, but inside out; safe_thicken() repairs it.

Our own part: a flat 10 x 10 mm square face in z = 0 (normal +Z), thickened by 0.2 mm. The right
solid is a 10 x 10 x 0.2 mm slab, 20 mm3.
  before  OCCT's BRepOffsetAPI_MakeThickSolid.MakeThickSolidBySimple(face, +0.2): no error, valid
          per OCCT's own check, but its volume is -20 mm3: every face points into the solid.
  after   safe_thicken(face, +0.2) from safe_thicken.py next to this script: the same build, then a
          gate (valid, one solid, volume > 0 and equal to the expected 20, a point at mid-thickness
          inside, a point past the top outside, a box common of the same volume); when the plain
          build fails the gate it tries repairs in order and returns the first one that passes.
Two independent sources give the right volume: the closed form 10 x 10 x 0.2 and a second engine
(manifold3d, a mesh library that shares no code with OCCT). A third check reads the mesh of each
result: a triangle "faces inward" when its normal points to the solid's centre; the signed mesh
volume has the sign of the solid's orientation.

    python demo/inside_out.py [--out FOLDER] [--no-png]
    (run from this folder's parent; needs cadquery 2.8.0, cadquery-ocp 7.9.3.1.1, manifold3d,
    numpy and matplotlib; a few seconds)

Exit code 0 when the inside-out result showed and the repaired solid passed every check, 1 otherwise.
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import nopopup  # noqa: E402

nopopup.on()  # no crash popups in unattended runs; before any other import
sys.path.insert(0, str(HERE))  # safe_thicken.py next to this script

import argparse  # noqa: E402
import time  # noqa: E402

SIDE, OFFSET = 10.0, 0.2  # mm
REL_TOL = 1e-9            # "matches" means within this relative difference


def square():
    """The flat 10 x 10 mm square face in z = 0, normal +Z."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln
    return BRepBuilderAPI_MakeFace(gp_Pln(), 0.0, SIDE, 0.0, SIDE).Face()


def second_engine() -> float:
    """The same slab in manifold3d, from the numbers above (never from OCCT)."""
    from manifold3d import CrossSection
    sq = [(0.0, 0.0), (SIDE, 0.0), (SIDE, SIDE), (0.0, SIDE)]
    return CrossSection([sq]).extrude(OFFSET).volume()


def mesh(shape):
    """Triangles of a copy of the shape (never the shape itself), each wound as its face is
    oriented in the solid. Returns an (n, 3, 3) numpy array."""
    import cadquery as cq
    import numpy as np
    import safe_thicken as st
    verts, tris = cq.Shape.cast(st._copy(shape)).tessellate(0.01, 0.1)
    pts = np.array([(v.x, v.y, v.z) for v in verts])
    return pts[np.array(tris)]


def mesh_facts(polys) -> dict:
    """Signed mesh volume (divergence theorem about the mesh centre) and how many triangles face
    inward (normal pointing to the mesh centre)."""
    import numpy as np
    c = polys.reshape(-1, 3).mean(axis=0)
    a, b, d = polys[:, 0] - c, polys[:, 1] - c, polys[:, 2] - c
    signed = float(np.einsum("ij,ij->i", a, np.cross(b, d)).sum() / 6.0)
    normals = np.cross(polys[:, 1] - polys[:, 0], polys[:, 2] - polys[:, 0])
    inward = int((np.einsum("ij,ij->i", normals, polys.mean(axis=1) - c) < 0).sum())
    return {"mesh_volume": signed, "inward": inward, "triangles": len(polys)}


def occt_facts(shape) -> dict:
    """What OCCT itself reports: BRepCheck validity, solid count, volume."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    import safe_thicken as st
    return {"valid": bool(BRepCheck_Analyzer(shape).IsValid()), "solids": len(st.solids(shape)),
            "volume": st.volume(shape)}


class PlainFailed(RuntimeError):
    """OCCT did not finish the plain thickening, so there is no before result to show."""


def run(out_dir: pathlib.Path | None = None) -> dict:
    import OCP
    import cadquery as cq
    import safe_thicken as st
    t0 = time.perf_counter()
    truth = SIDE * SIDE * OFFSET
    face = square()
    before, note = st.plain(face, OFFSET)
    if before is None:
        raise PlainFailed(note)
    after, info = st.safe_thicken(face, OFFSET, expected=truth)
    pb, pa = mesh(before), mesh(after)
    r = {"ocp": OCP.__version__, "cadquery": cq.__version__, "closed_form": truth,
         "manifold": second_engine(), "rung": info["rung"],
         "plain_gate": info["tried"][0], "after_gate": info["tried"][-1],
         "before": dict(occt_facts(before), **mesh_facts(pb)),
         "after": dict(occt_facts(after), **mesh_facts(pa))}
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        r["png_before"] = render(pb, out_dir / "inside_out_before.png",
                                 caption("Before, MakeThickSolidBySimple", r["before"]))
        r["png_after"] = render(pa, out_dir / "inside_out_after.png",
                                caption(f"After, safe_thicken (used: {r['rung']})", r["after"]))
    r["seconds"] = time.perf_counter() - t0
    return r


# ---------------------------------------------------------------- pictures


def render(polys, path: pathlib.Path, title: str) -> pathlib.Path:
    """A PNG of the mesh: triangles facing outward grey-blue, triangles facing inward red. Same
    camera for both pictures; the slab's thickness is drawn 10 times larger so its sides show."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import numpy as np
    c = polys.reshape(-1, 3).mean(axis=0)
    normals = np.cross(polys[:, 1] - polys[:, 0], polys[:, 2] - polys[:, 0])
    inward = np.einsum("ij,ij->i", normals, polys.mean(axis=1) - c) < 0
    shown_polys = polys * np.array([1.0, 1.0, 10.0])
    colors = np.where(inward[:, None], [[0.85, 0.25, 0.2]], [[0.56, 0.66, 0.78]])
    fig = plt.figure(figsize=(6.4, 6.4), dpi=150)
    ax = fig.add_subplot(projection="3d")
    ax.add_collection3d(Poly3DCollection(shown_polys, facecolors=colors, edgecolor="k", linewidths=0.3))
    ax.set_xlim(-1, SIDE + 1)
    ax.set_ylim(-1, SIDE + 1)
    ax.set_zlim(-2, 10 * OFFSET + 2)
    ax.set_box_aspect((SIDE + 2, SIDE + 2, 10 * OFFSET + 4))
    ax.view_init(elev=28, azim=-58)
    ax.set_axis_off()
    ax.set_title(title, fontsize=10)
    fig.text(0.5, 0.06, "red: face points into the solid   grey-blue: face points out   (height x10)",
             ha="center", fontsize=8)
    fig.savefig(path)
    plt.close(fig)
    return path


def caption(label: str, f: dict) -> str:
    """A picture title from measured facts only."""
    return (f"{label}\nOCCT volume {f['volume']:+.3f} mm3, {'valid' if f['valid'] else 'NOT valid'} per OCCT, "
            f"{f['inward']} of {f['triangles']} triangles face inward")


# ---------------------------------------------------------------- printed story


def near(a: float, b: float) -> bool:
    return abs(a - b) <= REL_TOL * abs(b)


def checks(r: dict) -> dict:
    """Every claim the printed story makes, as a measured yes or no (two truths must agree)."""
    b, a, t, g = r["before"], r["after"], r["closed_form"], r["after_gate"]
    return {
        "truths_agree": near(r["manifold"], t),
        "before_valid_inside_out": (b["valid"] and b["solids"] == 1 and near(b["volume"], -t)
                                    and b["inward"] == b["triangles"] > 0 and b["mesh_volume"] < 0),
        "plain_refused": not r["plain_gate"]["ok"],
        "after_right": (a["valid"] and a["solids"] == 1 and near(a["volume"], t) and a["inward"] == 0
                        and a["triangles"] > 0 and near(a["mesh_volume"], t)),
        "after_gate": (g["ok"] and g["in"] == "IN" and g["out"] == "OUT" and g["common"] is not None
                       and near(g["common"], t)),
    }


SHOWN_IF = ("truths_agree", "before_valid_inside_out", "plain_refused", "after_right", "after_gate")


def shown(path: pathlib.Path) -> str:
    """The path relative to the current folder when it is inside it (no machine paths in output)."""
    try:
        return path.resolve().relative_to(pathlib.Path.cwd().resolve()).as_posix()
    except ValueError:
        return path.name


def yes(flag: bool) -> str:
    return "yes" if flag else "NO"


def report(r: dict) -> bool:
    """Prints the story; a sentence that states a result is printed only when measured true.
    Returns True when every SHOWN_IF check holds."""
    c = checks(r)
    b, a, g = r["before"], r["after"], r["after_gate"]
    print(f"OCCT (cadquery-ocp) {r['ocp']}, CadQuery {r['cadquery']}")
    print(f"Our part: a flat {SIDE:g} x {SIDE:g} mm square, thickened by {OFFSET:g} mm.")
    print()
    print(f"Right volume, closed form {SIDE:g} x {SIDE:g} x {OFFSET:g}: {r['closed_form']:8.3f} mm3")
    print(f"Right volume, second engine (manifold3d): {r['manifold']:8.3f} mm3"
          f"  ({'they agree' if c['truths_agree'] else 'THEY DISAGREE'})")
    print()
    print("BEFORE, OCCT's MakeThickSolidBySimple(face, +0.2):")
    print(f"  valid per OCCT: {yes(b['valid'])}   solids: {b['solids']}   OCCT volume: {b['volume']:+8.3f} mm3")
    print(f"  mesh: {b['inward']} of {b['triangles']} triangles face inward, "
          f"signed mesh volume {b['mesh_volume']:+8.3f} mm3")
    if c["before_valid_inside_out"]:
        print("  No error, OCCT says valid, but the solid is inside out: a silent failure.")
    if c["plain_refused"]:
        print(f"  safe_thicken's gate refused this result (failed: {r['plain_gate']['why']}).")
    print()
    failed = [k for k in SHOWN_IF if not c[k]]
    if r["rung"] == "plain":
        print("AFTER, safe_thicken(face, +0.2): the plain build passed its gate, no repair rung was used")
    else:
        print(f"AFTER, safe_thicken(face, +0.2), repair used: {r['rung']}")
    print(f"  valid per OCCT: {yes(a['valid'])}   solids: {a['solids']}   OCCT volume: {a['volume']:+8.3f} mm3")
    print(f"  mesh: {a['inward']} of {a['triangles']} triangles face inward, "
          f"signed mesh volume {a['mesh_volume']:+8.3f} mm3")
    common = "none" if g.get("common") is None else f"{g['common']:.3f} mm3"
    print(f"  point at mid-thickness: {g.get('in')}   point past the top: {g.get('out')}   "
          f"common with a box: {common}")
    if not failed:  # the plain build was refused, a repair rung passed and the two truths agree
        print("  Every check holds: the repaired solid is the right part.")
    print()
    for k in ("png_before", "png_after"):
        if k in r:
            print("wrote", shown(r[k]))
    print(f"took {r['seconds']:.1f} s")
    print("RESULT: inside-out result shown, safe_thicken result right" if not failed
          else "RESULT: not shown (" + ", ".join(failed) + ")")
    return not failed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(HERE / "shots"),
                    help="folder for the two PNG renders (default: shots/ next to this script)")
    ap.add_argument("--no-png", action="store_true", help="skip the renders")
    a = ap.parse_args()
    import safe_thicken as st
    try:
        r = run(None if a.no_png else pathlib.Path(a.out))
    except PlainFailed as e:
        print(f"OCCT did not build the plain thickening ({e}); there is no inside-out result to show.")
        print("RESULT: not shown (plain build failed)")
        return 1
    except st.ThickenFailed as e:
        print(f"safe_thicken refused every build: {e}")
        print("RESULT: not shown (no repaired solid)")
        return 1
    return 0 if report(r) else 1


if __name__ == "__main__":
    sys.exit(main())
