"""Demo 1: a CadQuery union that OCCT calls valid, with the wrong volume.

Our own small part (round numbers made up for this demo): a tube (inner radius 5 mm, outer 8 mm,
12 mm tall) with a 2 mm ring on top whose two side tabs reach out to the tube's outer wall.
  step 1  body = ring.union(tube)   CadQuery's default clean=True merges the ring and tube faces
                                    that lie on the same cylinder
  step 2  part = ring.union(body)   the ring is already inside the body, so the part must equal
                                    the body
With the default, step 2 returns a solid that OCCT calls valid, with the volume of the ring alone.
With clean=False on step 1, the part is right. Two independent sources give the right volume: a
second engine (manifold3d, a mesh library that shares no code with OCCT) building the same two
unions from the same numbers, and a closed-form formula. clean=False avoids the bug, it does not
fix it: the union still goes wrong on a cleaned body.

    python demo/clean_step.py [--out FOLDER] [--no-png]
    (run from this folder's parent; needs cadquery 2.8.0, cadquery-ocp 7.9.3.1.1, manifold3d,
    numpy and matplotlib; about 10 s)

Exit code 0 when the two truths agree, the failure showed as the ring alone and the clean=False
part is right, 1 otherwise.
"""
from __future__ import annotations

import sys, pathlib  # noqa: E401
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
import nopopup  # noqa: E402

nopopup.on()  # no crash popups in unattended runs; before any other import

import argparse  # noqa: E402
import math  # noqa: E402
import time  # noqa: E402

# Sizes in mm: tube inner radius, ring outer radius, tube outer radius (= tab reach), tab half
# width, tube height, ring height.
R_IN, R_MID, R_OUT, T, H_TUBE, H_RING = 5.0, 6.0, 8.0, 1.0, 12.0, 2.0
MANIFOLD_SEGMENTS = (512, 1024, 2048)   # circles become n-gons; three n give an error estimate
REL_TOL = 1e-4                          # "matches" means within this relative difference


# ---------------------------------------------------------------- the part in CadQuery


def ring_sketch(wp):
    """The ring outline (annulus R_IN..R_MID with two tabs out to R_OUT where |y| < T) on wp."""
    m, o = math.asin(T / R_MID), math.asin(T / R_OUT)

    def p(r, a):
        return (r * math.cos(a), r * math.sin(a))

    pi = math.pi
    return (wp.moveTo(*p(R_MID, m))
            .threePointArc(p(R_MID, pi / 2), p(R_MID, pi - m))
            .lineTo(*p(R_OUT, pi - o))
            .threePointArc(p(R_OUT, pi), p(R_OUT, pi + o))
            .lineTo(*p(R_MID, pi + m))
            .threePointArc(p(R_MID, 3 * pi / 2), p(R_MID, 2 * pi - m))
            .lineTo(*p(R_OUT, 2 * pi - o))
            .threePointArc(p(R_OUT, 0.0), p(R_OUT, o))
            .close()
            .moveTo(0, 0).circle(R_IN))


def build(clean_body: bool):
    """Returns (ring, body, part) as CadQuery shapes. Every call builds new operands."""
    import cadquery as cq
    tube = cq.Workplane("XY").circle(R_OUT).circle(R_IN).extrude(H_TUBE)
    ring = ring_sketch(cq.Workplane("XY").workplane(offset=H_TUBE)).extrude(H_RING)
    body = ring.union(tube, clean=clean_body)
    ring2 = ring_sketch(cq.Workplane("XY").workplane(offset=H_TUBE)).extrude(H_RING)
    part = ring2.union(body)
    return ring.val(), body.val(), part.val()


def occt_facts(shape):
    """What OCCT itself reports about a shape: BRepCheck validity, solid count, volume."""
    from OCP.BRepCheck import BRepCheck_Analyzer
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape.wrapped, g)
    return {"valid": bool(BRepCheck_Analyzer(shape.wrapped).IsValid()),
            "solids": len(shape.Solids()), "volume": g.Mass()}


# ---------------------------------------------------------------- the two independent truths


def manifold_volume(n: int) -> float:
    """The same two unions in manifold3d, operands built from the numbers above (never from OCCT)."""
    import numpy as np
    from manifold3d import CrossSection

    def circle(r):
        a = np.linspace(0, 2 * np.pi, n, endpoint=False)
        return [(float(r * math.cos(t)), float(r * math.sin(t))) for t in a]

    def arc(r, a0, a1):
        k = max(2, int(round(n * abs(a1 - a0) / (2 * math.pi))))
        return [(float(r * math.cos(t)), float(r * math.sin(t))) for t in np.linspace(a0, a1, k + 1)]

    m, o, pi = math.asin(T / R_MID), math.asin(T / R_OUT), math.pi
    outline = (arc(R_MID, m, pi - m) + arc(R_OUT, pi - o, pi + o)
               + arc(R_MID, pi + m, 2 * pi - m) + arc(R_OUT, 2 * pi - o, 2 * pi + o))
    hole = CrossSection([circle(R_IN)])
    tube = (CrossSection([circle(R_OUT)]) - hole).extrude(H_TUBE)
    ring = (CrossSection([outline]) - hole).extrude(H_RING).translate([0, 0, H_TUBE])
    return (ring + tube + ring).volume()


def closed_form() -> float:
    def chord(r, t):  # integral of sqrt(r^2 - y^2) dy over [-t, t]
        return t * math.sqrt(r * r - t * t) + r * r * math.asin(t / r)
    ring_area = math.pi * (R_MID ** 2 - R_IN ** 2) + 2 * (chord(R_OUT, T) - chord(R_MID, T))
    return math.pi * (R_OUT ** 2 - R_IN ** 2) * H_TUBE + ring_area * H_RING


def second_engine() -> float:
    """manifold3d at three segment counts; Richardson extrapolation (n-gon error falls as 1/n^2)."""
    vals = [manifold_volume(n) for n in MANIFOLD_SEGMENTS]
    return vals[2] + (vals[2] - vals[1]) / 3.0


def run(out_dir: pathlib.Path | None = None) -> dict:
    """Builds both ways, checks them, optionally renders; returns every number it prints."""
    import OCP
    import cadquery as cq
    t0 = time.perf_counter()
    ring, _, wrong = build(clean_body=True)
    _, _, right = build(clean_body=False)
    r = {"ocp": OCP.__version__, "cadquery": cq.__version__, "ring": occt_facts(ring),
         "wrong": occt_facts(wrong), "right": occt_facts(right),
         "manifold": second_engine(), "closed_form": closed_form()}
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        r["png_before"] = render(wrong, out_dir / "clean_step_before.png",
                                 caption("Before, CadQuery default", r["wrong"]))
        r["png_after"] = render(right, out_dir / "clean_step_after.png",
                                caption("After, clean=False on step 1", r["right"]))
    r["seconds"] = time.perf_counter() - t0
    return r


# ---------------------------------------------------------------- pictures


def render(shape, path: pathlib.Path, title: str) -> pathlib.Path:
    """A PNG of the shape's mesh. Meshes a copy, never the shape itself; same camera for both."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    import numpy as np
    verts, tris = shape.copy().tessellate(0.02, 0.2)
    pts = np.array([(v.x, v.y, v.z) for v in verts])
    polys = pts[np.array(tris)]
    normals = np.cross(polys[:, 1] - polys[:, 0], polys[:, 2] - polys[:, 0])
    normals /= np.linalg.norm(normals, axis=1, keepdims=True) + 1e-30
    light = np.array([-0.4, -0.7, 0.6]) / np.linalg.norm([-0.4, -0.7, 0.6])
    shade = 0.35 + 0.65 * np.clip(normals @ light, 0, 1)
    colors = np.outer(shade, [0.56, 0.66, 0.78])
    fig = plt.figure(figsize=(6.4, 6.4), dpi=150)
    ax = fig.add_subplot(projection="3d")
    ax.add_collection3d(Poly3DCollection(polys, facecolors=colors, edgecolor="none"))
    lim = R_OUT + 1
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_zlim(-1, H_TUBE + H_RING + 1)
    ax.set_box_aspect((2 * lim, 2 * lim, H_TUBE + H_RING + 2))
    ax.view_init(elev=24, azim=-58)
    ax.set_axis_off()
    ax.set_title(title, fontsize=10)
    fig.savefig(path)
    plt.close(fig)
    return path


def caption(label: str, f: dict) -> str:
    """A picture title from measured facts only."""
    return (f"{label}\nOCCT volume {f['volume']:,.1f} mm3, "
            f"{'valid' if f['valid'] else 'NOT valid'} per OCCT, {f['solids']} solid(s)")


# ---------------------------------------------------------------- printed story


def rel(a: float, b: float) -> float:
    """Relative difference of a from b; infinite when b is 0 and a is not."""
    if b == 0:
        return 0.0 if a == 0 else math.inf
    return abs(a - b) / abs(b)


def checks(r: dict) -> dict:
    """Every claim the printed story makes, as a measured yes or no. Neither result is judged
    right or wrong unless the two truths agree with each other first."""
    w, ok, m = r["wrong"], r["right"], r["manifold"]
    agree = m > 0 and rel(m, r["closed_form"]) < REL_TOL
    return {
        "truths_agree": agree,
        "default_valid_and_wrong": (agree and w["valid"] and w["solids"] == 1
                                    and rel(w["volume"], m) > REL_TOL),
        "wrong_is_the_ring": rel(w["volume"], r["ring"]["volume"]) < 1e-9,
        "clean_off_right": agree and ok["valid"] and ok["solids"] == 1 and rel(ok["volume"], m) < REL_TOL,
    }


SHOWN_IF = ("truths_agree", "default_valid_and_wrong", "wrong_is_the_ring", "clean_off_right")


def off_by(v: float, m: float) -> str:
    """Signed percentage of v against m, or n/a when m is 0."""
    return "n/a" if m == 0 else f"{100 * (v - m) / m:+.1f} %"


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
    w, ok, m = r["wrong"], r["right"], r["manifold"]
    print(f"OCCT (cadquery-ocp) {r['ocp']}, CadQuery {r['cadquery']}")
    print("Our part: a tube with a ring on top. Step 1: body = ring.union(tube).")
    print("Step 2: part = ring.union(body). The ring is already inside, so part must equal body.")
    print()
    print(f"Right volume, second engine (manifold3d): {m:10,.3f} mm3")
    print(f"Right volume, closed-form formula:        {r['closed_form']:10,.3f} mm3"
          f"  ({'they agree' if c['truths_agree'] else 'THEY DISAGREE'})")
    print()
    print("BEFORE, CadQuery's default (clean=True):")
    print(f"  valid per OCCT: {yes(w['valid'])}   solids: {w['solids']}   "
          f"OCCT volume: {w['volume']:10,.3f} mm3   off by {off_by(w['volume'], m)}")
    if c["default_valid_and_wrong"]:
        print("  No error, OCCT says valid, and the volume is wrong: a silent failure.")
    if c["wrong_is_the_ring"]:
        print(f"  The part came back as the ring alone ({r['ring']['volume']:,.3f} mm3).")
    print()
    print("AFTER, clean=False on step 1:")
    print(f"  valid per OCCT: {yes(ok['valid'])}   solids: {ok['solids']}   "
          f"OCCT volume: {ok['volume']:10,.3f} mm3   off by {100 * rel(ok['volume'], m):.5f} %")
    if c["clean_off_right"]:
        print("  Right part. This avoids the bug; it does not fix it.")
    print()
    for k in ("png_before", "png_after"):
        if k in r:
            print("wrote", shown(r[k]))
    print(f"took {r['seconds']:.1f} s")
    failed = [k for k in SHOWN_IF if not c[k]]
    print("RESULT: silent failure shown, clean=False part right" if not failed
          else "RESULT: not shown (" + ", ".join(failed) + ")")
    return not failed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--out", default=str(pathlib.Path(__file__).resolve().parent / "shots"),
                    help="folder for the two PNG renders (default: shots/ next to this script)")
    ap.add_argument("--no-png", action="store_true", help="skip the renders")
    a = ap.parse_args()
    r = run(None if a.no_png else pathlib.Path(a.out))
    return 0 if report(r) else 1


if __name__ == "__main__":
    sys.exit(main())
