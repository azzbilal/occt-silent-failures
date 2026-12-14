# Silent failures in OpenCascade

[![Open in GitHub Codespaces](https://github.com/codespaces/badge.svg)](https://codespaces.new/azzbilal/occt-silent-failures)

<picture><source srcset="demo/shots/silentcheck-demo.webp" type="image/webp"><img src="demo/shots/silentcheck-demo.gif" alt="silentcheck catching a silent OCCT failure"></picture>

*The numbers in the animation are silentcheck's output on `silentcheck/tests/cases/fuse_inside_s3.py`.*

CAD kernels sometimes say done, valid, and hand back the wrong part.

| Before: CadQuery's default, the part comes back as the ring alone | After: `clean=False` on the first union, the whole part |
|---|---|
| ![The wrong part OCCT returns](demo/shots/clean_step_before.png) | ![The right part](demo/shots/clean_step_after.png) |

| Operation | What OCCT returns, valid, no error | Right volume |
|---|---|---|
| Fuse after CadQuery's clean step | 85.171 mm3 | 1,555.436 mm3 |
| Thicken a flat square | -20 mm3 (inside out) | +20 mm3 |

Reported upstream:

- OCCT #1851, UnifySameDomain with ConcatBSplines turns a valid solid into an invalid one:
  https://github.com/Open-Cascade-SAS/OCCT/issues/1851
- OCCT #1856, UnifySameDomain with SafeInputMode on modifies its input and leaves it invalid:
  https://github.com/Open-Cascade-SAS/OCCT/issues/1856
- OCCT #1875: https://github.com/Open-Cascade-SAS/OCCT/issues/1875
- CadQuery #2143, clean() can silently turn a valid solid invalid:
  https://github.com/CadQuery/cadquery/issues/2143

A fix for CadQuery #2143 is in review: CadQuery PR #2148, https://github.com/CadQuery/cadquery/pull/2148

## Try it

```
git clone https://github.com/azzbilal/occt-silent-failures.git
cd occt-silent-failures
pip install cadquery "manifold3d>=3.5,<5"
python demo/clean_step.py
```

In a Codespace (the badge above) everything is already installed: run `python demo/clean_step.py`.

To check your own part: `pip install ./silentcheck`, then `silentcheck my_part.py`.
Install silentcheck from the repository root as shown: on PyPI the name `silentcheck` belongs to
another project, so installing it by name alone gets that project, not this one.

For a report you can open in a browser: `silentcheck my_part.py --html report.html` (one file, works offline).

![A silentcheck report: the wrong fuse, with the missing material in red](demo/shots/silentcheck_report.png)

## What this is

OpenCascade (OCCT) is the geometry kernel under CadQuery, FreeCAD and other open source CAD
tools. Sometimes an operation (a boolean, CadQuery's clean step, a thickening) reports success,
raises no exception, sets no error, and still returns a wrong shape. We call that a silent
failure. The wrong shape can be invalid, have the wrong volume, or be turned inside out. A
program that trusts the success flag passes it on, and nothing tells the user.

This repository holds small cases built from our own dimensions, two demos you can run in a few
seconds, and `silentcheck`, a command that checks a CadQuery script for this kind of failure.

## The two demos

Both are in `demo/`; [demo/DEMOS.md](demo/DEMOS.md) has the tested versions and what each prints.

```
python demo/clean_step.py
python demo/inside_out.py
```

1. **A fuse after the clean step.** A tube with a ring on top, joined with plain CadQuery unions
   and the default settings. CadQuery's clean step merges the joined faces, and that body is
   valid. Fusing the same ring onto the merged body again should change nothing, but OCCT returns
   a solid it calls valid with a volume of 85.171 mm3 where the right volume is 1,555.436 mm3:
   the part came back as the ring alone. A second engine that shares no code with OCCT agrees
   with the right volume within its meshing error, and `clean=False` on the first union gives it. Turning the clean step off avoids
   the bug; it does not fix it.
2. **The inside-out thickening.** A flat 10 x 10 square thickened by +0.2 with OCCT's
   `MakeThickSolidBySimple` comes back as a solid that passes OCCT's validity check with a volume
   of -20: it is inside out. The demo then builds it with `safe_thicken`, which rejects that
   result, tries repairs in order, and keeps the first one that passes its checks (positive
   volume equal to the expected one, points inside and outside where they should be).

## Check your own part

```
pip install ./silentcheck
silentcheck my_part.py            # a CadQuery script that sets `result` or calls show_object(...)
silentcheck my_part.step
silentcheck my_part.py --json     # every step, as JSON
```

The script must hand over its final part: assign it to `result` or pass it to
`show_object(...)`. silentcheck prints OK, REFUSED (the kernel or the script raised an
error) or SILENTLY WRONG (with OCCT's volume, the second engine's volume and the error). For a
script, every fuse, cut and intersect made through CadQuery's Shape or Workplane methods is redone
in manifold3d, a mesh engine that shares no code with OCCT; after every clean step, the volume is
compared with manifold3d's volume of the shape before the clean. A difference of more than 0.1 %
(or the mesh error bound, whichever is larger) is a failure. Booleans called through other
functions or directly in OCP are not redone; the final shapes still get OCCT's own checks. A STEP
file holds only the final shape, so it gets OCCT's own checks only (validity, a positive volume,
OCCT's volume against the volume of its own mesh), and a wrong shape can pass them. Details and
limits: [silentcheck/README.md](silentcheck/README.md).

## Results on our own geometry

Every part here is our own, built from primitives. Volumes in mm3. The clean and fuse rows give
the same numbers on OCCT 7.9.3 and 8.0.1; the thickening row was measured on OCCT 7.9.3.

| Case | What OCCT returns, no error | Right volume | Without the clean step | Script |
|---|---|---|---|---|
| Clean step on a valid slotted tube | invalid, 194,956.9493, a tolerance of 2.44e+96 | 34,721.8493 (the input; a clean must not change it) | the input, valid | `real/upstream/usd_concat_repro.py` |
| CadQuery `cut` of a notch from that tube, clean on | invalid, 191,761.1118 | not measured | valid, 34,662.1827 | `real/upstream/usd_concat_repro.py` |
| Ring fused onto a cleaned tube, size S1 | valid, 751.285 | 6,783.143 | right, 6,783.143 | `real/upstream/fuse_inside_repro.py` |
| Ring fused onto a cleaned tube, size S2 | valid, 7,396.948 | 95,361.542 | right, 95,361.542 | `real/upstream/fuse_inside_repro.py` |
| Ring fused onto a cleaned tube, size S3 (the first demo) | valid, 85.171 | 1,555.436 | right, 1,555.436 | `real/upstream/fuse_inside_repro.py` |
| Flat square thickened by +0.2 (the second demo) | valid, -20 (inside out) | 20 (10 x 10 x 0.2) | not a clean step | `silentcheck silentcheck/tests/cases/thick_square.py` |

The "right volume" of the fuse rows is a formula from the part's dimensions, computed in the
script. "Without the clean step" means the same fuse onto a body that was not merged first. The
wrong fuse also needs the ring as the first argument; the other order is right. The slotted tube
is built with direct OCCT calls in the order CadQuery uses; built through CadQuery's own shape
methods it comes out slightly different and its clean does not fail. Each `real/upstream/` script
has its printed output stored next to it (`*-7.9.3.txt`, `*-8.0.1.txt`).

We also replayed a set of real CAD designs from a public research dataset and checked every
boolean of each design that replayed to completion. Those counts are not published yet.

Three earlier cases, found by a sweep of 1,081 small perturbations of three parts, are in
[CASES.md](CASES.md).

## How results are checked

A case counts in one of three ways:

- the right volume comes from something that does not use the operation under test (a formula
  from the dimensions, or manifold3d redoing the operations on meshes), and OCCT's volume differs
  from it;
- OCCT's own check (BRepCheck) calls the returned shape invalid, though no error was raised (the
  two clean rows);
- the returned solid has a negative volume, so it is inside out (the thickening row).

silentcheck applies the same rules. When its second engine cannot run on a step (for example an
operand that will not mesh into a closed solid), it says "OCCT checks only" for that step instead
of guessing.

## How it was found

An automated pipeline of AI agents builds parts, checks each result with two engines (OCCT and
manifold3d, which share no code) and writes the cases up. A human reviews every upstream report
before it is posted.

## Limits

- The cases are our own parts. They show each mechanism; they say nothing about how often it
  happens in real designs.
- silentcheck watches CadQuery's booleans and clean step only. A STEP file gets OCCT's own checks
  only; the inside-out square even reads back from STEP as a right solid.
- `clean=False` is a measurement on these parts, not advice: it avoids these bugs and may hide
  others.

## Where each number comes from

Paths are relative to this repository; each line holds the quoted text.

- OCCT 7.9.3 with CadQuery 2.8.0: [src: real/upstream/usd-concat-7.9.3.txt:1 "OCP 7.9.3.1 | cadquery 2.8.0"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:1 "cadquery-ocp 7.9.3.1.1"]
- OCCT 7.9.3 and 8.0.1 as release numbers: [src: silentcheck/README.md:37 "Result (OCCT 7.9.3)"]
  [src: CASES.md:50 "| 8.0.1 (8.0.1.1.0) |"]
- OCCT 8.0.1: [src: real/upstream/usd-concat-8.0.1.txt:1 "OCP 8.0.1.1"]
  [src: real/upstream/fuse-inside-repro-8.0.1.txt:1 "cadquery-ocp 8.0.1.1.0"]
- Slotted tube, input: [src: real/upstream/usd-concat-7.9.3.txt:5 "S       volume 34721.8493 valid True"]
  [src: real/upstream/usd-concat-8.0.1.txt:5 "S       volume 34721.8493 valid True"]
- Slotted tube, clean: [src: real/upstream/usd-concat-7.9.3.txt:7 "volume 194956.9493 valid False max tol 2.44e+96"]
  [src: real/upstream/usd-concat-8.0.1.txt:6 "volume 194956.9493 valid False max tol 2.44e+96"]
- Notch cut: [src: real/upstream/usd-concat-7.9.3.txt:13 "Workplane.cut(notch, clean=True): volume 191761.1118 valid False"]
  [src: real/upstream/usd-concat-7.9.3.txt:14 "Workplane.cut(notch, clean=False): volume 34662.1827 valid True"]
  [src: real/upstream/usd-concat-8.0.1.txt:12 "Workplane.cut(notch, clean=True): volume 191761.1118 valid False"]
  [src: real/upstream/usd-concat-8.0.1.txt:13 "Workplane.cut(notch, clean=False): volume 34662.1827 valid True"]
- Tube built through CadQuery's shape methods: [src: silentcheck/tests/cases/slots.py:88 "its clean keeps"]
- S1: [src: real/upstream/fuse-inside-repro-7.9.3.txt:2 "truth (closed form) V 6783.143"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:3 "solids 1 V     751.285 valid True  WRONG"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:11 "solids 1 V    6783.143 valid True  right"]
  [src: real/upstream/fuse-inside-repro-8.0.1.txt:3 "solids 1 V     751.285 valid True  WRONG"]
- S2: [src: real/upstream/fuse-inside-repro-7.9.3.txt:21 "truth (closed form) V 95361.542"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:22 "solids 1 V    7396.948 valid True  WRONG"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:30 "solids 1 V   95361.542 valid True  right"]
  [src: real/upstream/fuse-inside-repro-8.0.1.txt:22 "solids 1 V    7396.948 valid True  WRONG"]
- S3: [src: real/upstream/fuse-inside-repro-7.9.3.txt:40 "truth (closed form) V 1555.436"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:41 "solids 1 V      85.171 valid True  WRONG"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:48 "Fuse(body, ring) (other argument order)"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:49 "Fuse(ring, body), body not unified"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:49 "solids 1 V    1555.436 valid True  right"]
  [src: real/upstream/fuse-inside-repro-8.0.1.txt:41 "solids 1 V      85.171 valid True  WRONG"]
- Thickened square: [src: silentcheck/README.md:41 "A flat 10 x 10 square thickened by +0.2"]
  [src: silentcheck/README.md:41 "SILENTLY WRONG: volume -20, the solid is inside out"]
  [src: silentcheck/README.md:37 "Result (OCCT 7.9.3)"]
  [src: silentcheck/tests/cases/thick.py:2 "The exact volume is 20 mm3"]
- silentcheck threshold: [src: silentcheck/README.md:26 "than 0.1 % (or the mesh error bound, whichever is larger)"]
- Earlier sweep: [src: CASES.md:9 "(1,081 variants)"]
- Top tables, fuse after the clean step: [src: demo/DEMOS.md:27 "returns a valid solid of 85.171 mm3: the ring alone"]
  [src: demo/DEMOS.md:27 "The right volume, 1,555.436 mm3"]
- Top tables, thickened square: [src: demo/DEMOS.md:36 "solid it calls valid, with volume -20 mm3"]
  [src: demo/DEMOS.md:38 "volume +20 mm3"]

## Built by

Bilal Azzouzi, aerospace structures engineer (CAD, certification, 3D metrology).

Open to: CAD and geometry software roles (kernel testing, verification, CAD automation) and mechanical design engineering.

LinkedIn: https://www.linkedin.com/in/bilal-azzouzi

If silentcheck catches a silent failure in your work, a star on GitHub helps other CAD users find it.
