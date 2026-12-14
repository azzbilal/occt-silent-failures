# silentcheck

Finds silent OCCT failures: an operation that returns a shape without any error, but the shape
is wrong. One command checks a CadQuery script or a STEP file and prints one of three words:

- **OK**: every check passed.
- **REFUSED**: the kernel or the script raised an error, or the file could not be read.
- **SILENTLY WRONG**: a shape came back without an error but fails a check. The line gives the
  OCCT volume, the second engine's volume and the error.

```
pip install ./silentcheck
silentcheck my_part.py            # a CadQuery script: sets `result` or calls show_object(...)
silentcheck my_part.step
silentcheck my_part.py --json     # the full report, every step
```

Exit status: 0 OK, 1 SILENTLY WRONG, 2 REFUSED, 64 usage error, 73 the `--html` page could not be written. Works offline.

## How it checks

**A CadQuery script** is run with every boolean (fuse, cut, intersect) and every clean step
watched. Each one is redone by a second engine, manifold3d, a mesh boolean library that shares
no code with OCCT: the operands are meshed (copies, never the shapes themselves) and the same
operation runs on the meshes. When OCCT's volume and the second engine's volume differ by more
than 0.1 % (or the mesh error bound, whichever is larger), the step is SILENTLY WRONG. A step
whose result OCCT's own check (BRepCheck) calls invalid is SILENTLY WRONG too, since CadQuery
returns it without an error. The final shapes must be valid with a positive volume.

**A STEP file** holds only the final shape, not the operations that made it, so nothing can be
redone. silentcheck runs OCCT's own checks, requires a positive volume and compares OCCT's volume
with the volume of OCCT's own mesh (not an independent engine). Its OK reason says "OCCT checks
only".

## Examples (own geometry, in tests/cases)

| Case | Result (OCCT 7.9.3) |
|---|---|
| A ring fused into a tube body that the clean step had unified (fuse_inside_s3.py) | SILENTLY WRONG: OCCT volume 85.17, second engine 1,555.29, error -94.5 % |
| Cleaning a valid slotted tube (clean_slots.py) | SILENTLY WRONG: invalid, OCCT volume 194,956.95 for a part of about 34,720 |
| A flat 10 x 10 square thickened by +0.2 (thick_square.py) | SILENTLY WRONG: volume -20, the solid is inside out |
| The same three with the fix or the other sign (`*_ok.py`) | OK |

## Limits

- Only `Shape._bool_op` (every Shape and Workplane fuse, cut and intersect) and `Shape.clean`
  are watched. Free functions and direct OCP calls are not; their shapes get the final-shape
  checks only.
- From a STEP file, a wrong shape that is valid with a positive volume passes ("OCCT checks
  only"). The inside-out square, written to STEP, reads back as a right solid (+20), so the file
  cannot show that defect either.
- When an operand cannot be meshed into a closed solid, or an operand is already wrong, that step
  gets OCCT checks only and the reason counts it.
- The script runs with full Python rights: check only scripts you trust.

## Web report

`silentcheck my_part.py --html report.html` also writes the report as one web page (it can be
combined with `--json`): the verdict, a 3D view of the shape OCCT returned with the material it
lost in red (the second engine's shape minus OCCT's, at the first wrong step), every step with
both volumes, and the versions. The page is one file and works offline (three.js, MIT, is inside
it; only the fonts come from the web). It names the checked file but no folder. Meshes are
coarsened to keep the page under 2 MB, and left out when they cannot be made.
