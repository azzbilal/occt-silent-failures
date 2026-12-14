# The story: CAD that says yes and hands back the wrong part

## What was found

OpenCascade (OCCT) is the free geometry kernel under CadQuery, FreeCAD and many other tools. We
looked for operations that report success and still return a wrong shape, with no exception and
no error flag. We found them in three places, all on small parts of our own:

- **CadQuery's clean step.** After each Workplane union, cut or intersect, CadQuery by default
  merges faces that lie on the same surface (the lower-level Shape methods do not). On a valid tube with two slots (built with direct OCCT calls in the order CadQuery
  uses), that step returns a solid OCCT itself calls invalid, with a volume of 194,956.9493 mm3
  for a part of 34,721.8493 mm3 and a tolerance of 2.44e+96.
- **A fuse after the clean step.** Fusing a ring onto a tube that the clean step had already
  merged gives a valid solid of 85.171 mm3 where the right volume is 1,555.436 mm3: the part
  comes back as the ring alone. Two more sizes fail the same way (751.285 for 6,783.143, and
  7,396.948 for 95,361.542). Swapping the order of the two shapes gives the right answer.
- **Thickening.** A flat 10 x 10 square thickened by +0.2 with OCCT's `MakeThickSolidBySimple`
  comes back with a volume of -20 where the right one is 20. It is inside out, and OCCT's validity
  check does not notice.

The clean and fuse results are identical on OCCT 7.9.3 and 8.0.1, the newest release we tested.

We also replayed a set of real CAD designs from a public research dataset, checking every boolean
of each design that replayed to completion. Those counts are not published yet.

## How it was proven

- **A second answer that does not share the bug.** The right volume of each fuse comes from a
  formula over the part's dimensions, and manifold3d, a separate mesh engine, redoing the
  operations agrees with it within its meshing error (1,555.29 against 1,555.436 for the demo).
- **OCCT's own word against itself.** The clean results count because OCCT's own check calls
  them invalid although no error was raised; the thickening counts because a solid cannot have a
  negative volume.
- **No guessing.** When the second engine cannot run on a step, the checker says so instead of
  calling the step right.
- **Everything reruns.** Each case is a short script, the clean and fuse scripts have their
  printed output stored next to them, and every number on this page points to the line it comes
  from (list at the end).

## What comes next

- `silentcheck` runs these checks on a CadQuery script, redoing the booleans and clean steps
  made through CadQuery's methods (a STEP file gets OCCT's own checks only); it is in this repository, and so are the two demos (see README.md).
- Upstream: OCCT #1851, #1856 and #1875 and CadQuery #2143.
- The counts from the real-design replay, once they can be published.

## Where each number comes from

Paths are relative to this repository; each line holds the quoted text.

- Slotted tube: [src: real/upstream/usd-concat-7.9.3.txt:5 "S       volume 34721.8493 valid True"]
  [src: real/upstream/usd-concat-7.9.3.txt:7 "volume 194956.9493 valid False max tol 2.44e+96"]
  [src: real/upstream/usd-concat-8.0.1.txt:6 "volume 194956.9493 valid False max tol 2.44e+96"]
- Fuse, three sizes: [src: real/upstream/fuse-inside-repro-7.9.3.txt:40 "truth (closed form) V 1555.436"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:41 "solids 1 V      85.171 valid True  WRONG"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:48 "Fuse(body, ring) (other argument order)"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:2 "truth (closed form) V 6783.143"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:3 "solids 1 V     751.285 valid True  WRONG"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:21 "truth (closed form) V 95361.542"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:22 "solids 1 V    7396.948 valid True  WRONG"]
  [src: real/upstream/fuse-inside-repro-8.0.1.txt:41 "solids 1 V      85.171 valid True  WRONG"]
- Second engine on the fuse: [src: silentcheck/README.md:39 "second engine 1,555.29"]
- Versions: [src: silentcheck/README.md:37 "Result (OCCT 7.9.3)"] [src: CASES.md:50 "| 8.0.1 (8.0.1.1.0) |"]
  [src: real/upstream/fuse-inside-repro-7.9.3.txt:1 "cadquery-ocp 7.9.3.1.1"]
  [src: real/upstream/fuse-inside-repro-8.0.1.txt:1 "cadquery-ocp 8.0.1.1.0"]
- Thickened square: [src: silentcheck/README.md:41 "A flat 10 x 10 square thickened by +0.2"]
  [src: silentcheck/README.md:41 "SILENTLY WRONG: volume -20, the solid is inside out"]
  [src: silentcheck/tests/cases/thick.py:2 "The exact volume is 20 mm3"]
