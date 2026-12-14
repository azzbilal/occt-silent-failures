# OCCT silent-failure hunt (CadQuery 2.8.0, cadquery-ocp 7.9.3.1.1)

Goal: find realistic, intermediate-complexity parts where OpenCascade reports
success (no exception, `IsDone` true, no error status) but the shape is wrong.

## Result in one paragraph

1,081 variants of three parametric parts were run. **32 hard silent failures**:
28 in the hydraulic manifold (of 427), 4 in the pump housing (of 349), 0 in the
aerospace bracket (of 305). They come from four mechanisms, three of which
have a plain-CadQuery script that reproduces the failure in under 10 s:

| # | Case | Part | Trigger | What goes wrong | Script |
|---|---|---|---|---|---|
| 1 | Touching port chamfers | manifold | T spot face d18 edited to d18.0000015 (outlines overlap by 0.75 nm) | the cartridge cut returns an **invalid** solid: a 5.7 um edge carries a **24 mm tolerance**. Downstream, the next cuts read 447 mm3 low and then return an **empty shape** (0 solids) | `repro/case1_touching_port_chamfers.py` (2.7 s) |
| 2 | Equal-size cross drilling | manifold | A bore d10.000001 drilled to the axis of P bore d10 | **valid** solid whose P wall face covers the opening where A enters; A's drill-point cone is left inside the P bore; the volume reads 412 mm3 low (the overlap bounded twice) | `repro/case2_cross_drilling_not_opened.py` (6.1 s) |
| 3 | Bolt holes grazing a fillet | pump housing | bolt PCD radius 53.499 instead of 53.5 (hole edge 1 um radially into the fillet foot) | each hole cut lowers the volume by 63.6 mm3 more than the hole holds; the holes carry phantom d9 lids at z = 10 and z = 11; BRepCheck says **valid** | `repro/case3_bolt_holes_grazing_flange_fillet.py` (2.9 s) |

All three reproduce with identical numbers on OCCT 7.9.3 (Windows and
Linux) and OCCT 8.0.1. An independent mesh-boolean engine (manifold3d)
builds the correct shape in every case. See "Independent verification"
below, and the pictures in `figures/`.

## What was built

| File | Content |
|---|---|
| `parts/manifold.py` | 80 x 60 x 50 manifold: P, T (top), A, B (front), MP, MT (back) ports with chamfer, spot face, 118 deg drill point; relief cartridge cavity; crossover gallery from both sides; case-drain gallery drilled from both ends with 2 mm overlap; 4 plug ports; 4 counterbored M6 holes; B carries a ball check valve (coined spherical seat or cone seat on the drill-point shoulder) |
| `parts/pump_housing.py` | d90 x 70 drum, rim fillet, shelled 4 mm open at the bottom, flange ring d130 with a concave casting fillet, 6 bolt holes on PCD 110, axial inlet boss with foot fillet, radial outlet boss with end round, inlet and outlet bores |
| `parts/bracket.py` | 120 x 80 x 6 L bracket: bent flange (Rb 6), 2 pockets with corner radius rc and floor fillet rf, d24 lightening holes, 4 + 2 fastener holes, R8 free corners |
| `parts/common.py` | the operations under test, driven through OCP with status recording; exact signed distance primitives; octree volume integrator |
| `hunt.py` | the sweep (`list`, `run`, `one`, `export`, `rerun-crashes`) |
| `analyze.py`, `analysis.txt` | the tables below |
| `shrink.py` | delta debugging: reduces a failing variant to the fewest perturbed dimensions |
| `results.csv` | every variant: family, overrides (enough to rebuild it), status, per-op success, warnings, validity, solid and shell counts, volume, reference volume and error, `_boundary_consistent`, max tolerance, out-of-bounds operations, feature checks, verdict |
| `repro/` | the three case scripts, their STEP (and for case 1 BREP) exports, and `lead_two_spheres.py` |
| `verify/` | `manifold3d_truth.py` (independent mesh-boolean truth), `sdf_truth.py` (design-intent volumes), `figures.py` (renders `figures/`) |
| `figures/` | nominal vs bad result for each case, faulty faces in red |

Each engineering description is in the module docstring of its part.

## Method

**Operation success** is read from OCCT, not from CadQuery. CadQuery 2.8's
boolean wrapper calls `Build()` and returns `Shape()` without checking
anything, so "CadQuery raised nothing" is not "OCCT reported success". Every
boolean, fillet and shell goes through `parts/common.py:Ops`, which repeats
CadQuery's exact calls (including `SetRunParallel(True)` and the
`UnifySameDomain` clean) and records `IsDone`. OCP 7.9 does not bind
`HasErrors`/`HasWarnings` on `BRepAlgoAPI_*`. In OCCT, `IsDone` is false
whenever the boolean has errors, so `IsDone` carries the error status, and
warnings are read from a `BOPAlgo_BOP` twin run on the same arguments. For
shells, the `BRepOffset_Error` code is recorded too.

**Expected volume from construction** is computed without the OCCT result.
Each part also states its design intent as an exact signed distance function
(drilled ports as revolved profiles, the shelled cavity as the exact inward
offset, the bracket's L profile as the set of points within T/2 of its
mid-curve, pocket floor fillets as the Minkowski sum of a core prism and a
ball). An adaptive octree integrates it. Agreement with the nominal OCCT
parts: manifold -0.0024 %, pump +0.0005 %, bracket -0.0012 %, so the 0.1 %
threshold has a margin of more than 40x. A first version of the pump
reference was off by 0.028 %. That error was mine: face-to-face unions read
as half-empty layers. It was fixed (union pieces now overlap the material
they join) before any flag was counted.

**Two further detectors** were added because a 0.1 %-of-part volume check
cannot see small slivers:
- *Operation volume bounds*: a cut removes between 0 and the tool volume, a
  common is no larger than either input, a fuse lies between the larger input
  and the sum. A boolean outside these bounds is wrong whatever its flags say.
- *Exact feature checks* on the check valve, where closed forms exist: the
  volume removed by the seat cut, and an assembly interference check of the
  d8 ball against the block (`common` and `cut`), both against an axisymmetric
  slice integral.

**Volume measurement.** The default `BRepGProp.VolumeProperties` was measured
to be off by up to about 1e-3 mm3 on these parts. A first sweep run with it
produced 98 flags, about 70 of them false feature-check flags from this noise.
All volumes now use adaptive integration (relative eps 1e-9), which cost
under 0.05 s per call. That call skips shells that are not closed
(`OnlyClosed=True`), so a broken result with an open shell reads 0 mm3 in
`results.csv`. Every hard row was re-measured with open shells included: all
32 stay hard (each also fails validity, solid count, volume or the operation
bounds), and the descriptions below use the open-shell-inclusive numbers.

**Hard silent failure** (counted): no exception, OCCT reported success for
every operation, and the shape is invalid, or has the wrong solid count, or
is off by more than 0.1 % from construction (where the design intent is
geometrically defined), or a boolean is outside its volume bounds, or a
feature check is off by more than 0.1 % of its expected value (floor 1e-6
mm3 for the ball, 1e-4 mm3 for the seat-removal difference).

**`_boundary_consistent` is recorded but not counted as hard.** It forces
every tolerance to 1e-7 mm, and an approximated intersection curve between
two cylinders of different diameter never meets that. A **correct** box with
a d10 bore crossed by a d8 bore fails it (probe in this session), and so do
the correct nominal manifold and pump housing. The nominal bracket passes.
Counting it would mark 100 % of the manifold variants.

**Perturbation families**: one realistic factor at a time (diameters off by
+-1e-7 to 1e-3 mm, positions, tilts of 0.001 to 0.1 deg, fillet radii at the
wall height or corner radius, shell thickness at the fillet radius), a few
two-factor grids, and "jitter" families where every dimension carries a
uniform random error of +-1e-5 or +-1e-3 mm (the scale of rounding that unit
conversion or re-entering dimensions can introduce; a plain STEP round trip
was checked and does not change these values). The family name and the exact overrides are in
every CSV row. Each variant runs in its own process with a 180 s limit;
crashes and hangs are a separate category.

## Silent failures per part

| part | variants | OCCT reported success | OCCT reported failure (correct refusal) | selector failed (harness) | timeout | **hard silent** | bc fail (success rows) | bc only |
|---|---|---|---|---|---|---|---|---|
| manifold | 427 | 426 | 1 | 0 | 0 | **28** | 425 | 398 |
| pump housing | 349 | 228 | 110 | 8 | 3 | **4** | 228 | 224 |
| bracket | 305 | 283 | 22 | 0 | 0 | **0** | 12 | 12 |
| total | 1,081 | 937 | 133 | 8 | 3 | **32** | 665 | 634 |

Hard failures by signal (a variant can show several):

| part | invalid | wrong solid count | volume > 0.1 % | op volume out of bounds | feature check |
|---|---|---|---|---|---|
| manifold | 12 | 3 | 16 | 5 | 13 |
| pump housing | 3 | 0 | 1 | 3 | 0 |
| bracket | 0 | 0 | 0 | 0 | 0 |

Hard failures by mechanism:

| mechanism | part | families (count) | variants |
|---|---|---|---|
| Touching entry chamfers / spot faces on the top face (case 1) | manifold | spotface_tangent (7), jitter_1e-5 #377 and #391, A_equal_dia_jitter_1e-5 #422 (all three shrunk to P/R or T/R chamfer deltas by `shrink.py`) | 10 |
| Equal-diameter cross drilling, A slightly larger than P (case 2) | manifold | A_equal_dia (4), A_equal_dia_axis_offset (3), A_equal_dia_jitter_1e-5 #421 (shrunk to the A/P diameters and positions), #420 and #424 (same -0.201 % signature, not shrunk) | 10 |
| Drill tip or flat bottom exactly tangent to a gallery | manifold | R_tip_on_drain (1: the next cut returns an empty shape, 0 solids), T_bottom_tangent_drain (1: invalid, +0.233 %) | 2 |
| Ball interference with slivers of 1e-7 to 3e-7 mm | manifold | ball_vs_sphere_seat_radius (2), ball_axial_offset_sphere_seat (2), sphere_seat_radius (2) | 6 |
| Bolt hole grazing the flange fillet by 1 um (case 3) | pump | bolt_hole_tangent_fillet (1) | 1 |
| Boss-foot fillet 1e-4 to 1e-3 mm too large for the flat it sits on: fillet reports done but returns a solid with an open shell; later cuts add material (the inlet bore cut adds 6,400 mm3); final shape invalid | pump | boss_foot_fillet_tangent_rim (3) | 3 |

Notes on the counts:
- The 6 ball-sliver flags are real by the definition (`common` returns
  nothing where a 1e-6 to 1e-5 mm3 lens exists), but the lens is at most 3x
  `Precision::Confusion()` thick, so treating it as touching is defensible. I
  do not consider them convincing. The same check passes for every offset
  from 1e-6 to 1e-3 mm.
- Where OCCT refused, it did so loudly and correctly: shell with thickness
  equal to the rim fillet radius (90 refusals), floor fillets that cannot fit
  (22), oversize end rounds (10). These are not silent and not counted.
- One manifold variant (#68, equal diameters with a 1e-6 axis offset) has
  `IsDone` false, so it counts as a reported failure here, but it returns a
  NULL shape. **Plain CadQuery passes that NULL shape on without an error**,
  because it never checks `IsDone` on booleans.
- 8 pump variants failed in my edge selector (a coincident edge merged away),
  and 3 pump variants hung for more than 180 s (`ring_bore_on_inner_wall`
  +-3e-7, `rim_fillet_meets_boss` -3e-7). Neither group is counted.
- BOPAlgo warnings were set on 14 of the 32 hard failures, and on 40 correct
  variants, so they neither catch these failures nor clear correct results.

## The three most convincing cases

### Case 1: two port chamfers touch on the top face; the cut writes a 24 mm tolerance

*Manifold. Plain CadQuery. `repro/case1_touching_port_chamfers.py`, 2.7 s. Figure: `figures/case1_touching_port_chamfers.png`.*

The T port (d18 spot face, 1 mm chamfer, outline r10 at the face) and the
relief cartridge (d22 spot face, 1 mm chamfer, outline r12) sit 22 mm apart,
so their chamfer outlines are tangent. Nobody draws that on purpose; it
happens when features are placed by spot-face size and chamfers are added
later. Change the T spot face from 18 to 18.0000015, so the outlines overlap
by 0.75 nm (7.5x `Precision::Confusion`).

Both inputs to the cartridge cut are valid, with tolerances of 1e-7 mm. The
cut reports success and returns an invalid solid. A 5.72 um circular edge at
the tangency point (12, 8, 50), the right length for the overlap lens, carries
a tolerance of **24.0 mm** (its vertices 24.24 mm). BRepCheck rejects the
cartridge entry-chamfer face (self-intersecting wire, unorientable face).
Everything after that is a consequence of feeding an invalid shape to the
next boolean:

| step | d18.0 | d18.0000015 |
|---|---|---|
| after cartridge cut | 225851.465 mm3, valid, max tolerance 1e-7 | 225851.465 mm3, **invalid, max tolerance 24.24 mm** |
| after crossover gallery cut | 225132.551 mm3, valid | volume reads 224686.006 mm3 (447 mm3 low), invalid |
| after M6 mounting hole cut | 223026.616 mm3, valid, 1 solid | **empty shape: 0 solids, 0 faces** |

No exception, no OCCT error or warning (`BOPAlgo_BOP` twin: `HasErrors` and
`HasWarnings` both false). CadQuery's clean is not involved, and fuzzy values
of 1e-6 and 1e-5 do not help. The window is narrow but deterministic. Overlaps
of about 0.5 to 1 nm fail. Exact tangency, gaps, overlaps up to 0.25 nm, and
overlaps from 1.5 nm up are correct. The sweep found it without looking for
it: `shrink.py` reduced the `jitter_1e-5` variant #391 (all 72 dimensions
perturbed by up to 1e-5 mm) to this single dimension. It also reduced #377
and #422 (+3.1 % volume, about 6,500 mm3 of cavity never removed) to the
P-side counterpart. The `spotface_tangent` family (spot faces themselves
tangent) gives invalid shapes from exact tangency through +-1e-6 mm.

How a real model gets the 1.5 nm is the weak point: a plain STEP round trip
does not produce it, and neither does inch rounding at 6 to 8 decimals. Any
edit, parametric expression or rounding that lands in the 1 nm band does.

Exports: `repro/case1_after_cartridge_R.brep|.step`,
`repro/case1_after_crossover_CR.brep|.step`. The STEP round trip heals the
first shape (it re-imports valid), while the BREP keeps it invalid. The
second re-imports from STEP without a solid.

### Case 2: equal-size cross drilling with a 1 nm diameter difference is not opened

*Manifold. Plain CadQuery. `repro/case2_cross_drilling_not_opened.py`, 6.1 s. Figure: `figures/case2_cross_drilling_not_opened.png`.*

P is drilled from the top (d10). A is drilled from the front with the same
d10 drill to the P axis, so its drill-point shoulder sits on the P axis.
Equal-diameter cross drilling to the centreline is everyday practice in
manifolds. Two cuts only:

| A diameter | volume | BRepCheck | faces | P bore wall face |
|---|---|---|---|---|
| 10.0 | 233965.263 mm3 | valid | 15 | 889.6 mm2: open where A breaks in |
| 10.000001 | 233553.276 mm3 | **valid** | 18 | **989.6 mm2 = 2*pi*5*31.5: domain covers the opening** |

The closed form is 233965.26 mm3 for both diameters: 240000 - P - A plus the
A-inside-P overlap (half a Steinmetz solid, 8r^3/3, plus A's tip cone, 412.0
mm3). The d10.0 result is right. The d10.000001 result equals 240000 - P - A
with no overlap credit (233553.276): the boundary contains both the full P
wall and A's faces inside the P bore, so the overlap is bounded twice. The P
wall face still carries the loop where A breaks in, but its domain ignores
it: a point in the opening classifies as on the face (at d10.0 it does not).
A's drill-point cone (91.6 mm2) and A wall patches remain as stray faces
inside the P bore. No material is actually missing. The B-rep is malformed
while BRepCheck calls it valid, and any tool that reads faces (CAM, a
flow-path check, a mesher) sees a P wall across the junction.

The trigger is specific: A larger than P by 1e-6 to 1e-5 mm (10x to 100x
`Precision::Confusion`; smaller, or larger by 1e-4 mm or more, is correct),
and A's drill-point shoulder at or very near the P axis. A flat-bottom
`hole()` does not trigger it. A realistic route exists: writing only A's
size as 0.393701 in gives back 10.0000054 mm. Fuzzy 1e-6 is a working fix.
In the full manifold the same trigger also gives an invalid shape (+1e-5)
and an inside-out result (+3e-5: 4 solids, total volume -14,920 mm3).
`repro/case2_cross_drilling_not_opened.step` re-imports at 233553.277 mm3.

### Case 3: bolt holes that graze a casting fillet by 1 um get phantom lids

*Pump housing. Plain CadQuery, about 15 lines. `repro/case3_bolt_holes_grazing_flange_fillet.py`, 2.9 s. Figure: `figures/case3_bolt_holes_grazing_fillet.png`.*

Drum d90 fused to a flange ring, R4 fillet in the flange-to-body corner, and
six d9 holes on a pitch circle chosen to clear the fillet foot exactly
(radius 49 + 4.5 = 53.5). At 53.499 the hole edge enters the fillet foot by
1 um radially:

| PCD radius | volume removed per hole | part volume | BRepCheck |
|---|---|---|---|
| 53.5 | 636.17 mm3 each (= d9 x 10) | 511608.874 mm3 (= closed form) | valid |
| 53.499 | **699.79 mm3 each** (63.6 more than the hole holds) | 511227.170 mm3 | **valid** |

A cut cannot remove material that is not there, so the result has to be
malformed, and it is. Each hole gains two planar d9 disks (area 63.617 mm2)
at z = 10 and z = 11, and its wall runs 11 mm tall instead of 10. The part
of the tool above the flange became a capped phantom stub, counted negative
in the volume. Fuzzy 1e-6 and 1e-5 do not help; fuzzy 1e-4 makes it worse,
and the cut then returns an empty shape, reported valid.

This is the weakest of the three on fairness. The fillet is nearly tangent
to the flange at its foot, so a 1 um radial overlap puts only a 1.25e-7 mm
high sliver of material inside the tool, about `Precision::Confusion`.
"Touching" or "tiny sliver" would both be acceptable answers; phantom lids
and 63.6 mm3 of non-existent material removed are not. The failing band is a
radial overlap of about 0.62 to 1.36 um (one hole, 306 radii scanned). At
53.5 and outside that band, results are correct. No export mechanism
produces 53.499 from 53.5. The trigger is a 1 um design or position change.

An earlier version of this script also rounded the r65 flange rim (a
`BoxSelector` matches edge centres), which made its "nominal" 1,383 mm3 low.
That did not cause the defect. It was found by the manifold3d check and by
the blind review, and is fixed (`boundingbox=True`). In the full pump model,
4 of the 6 holes fail.

## Independent verification (2026-11-30)

Each repro was rerun unchanged in three environments, and an independent
truth was built without OCCT.

- **Windows 7.9.3:** cad-spec-env (CadQuery 2.8.0, cadquery-ocp 7.9.3.1.1,
  Python 3.12, Windows 11).
- **Linux 7.9.3:** WSL Ubuntu 24.04.5, Python 3.12.3, the same pins,
  throwaway venv (deleted).
- **OCCT 8.0.1:** CadQuery master d10fbbb (2.9.0.dev0) with cadquery-ocp
  8.0.1.1.0 on Windows, throwaway venv (deleted). Its TKernel library
  embeds "8.0.1"; the 7.9.3 builds embed "7.9.3".
- **manifold3d 3.5.5:** a mesh boolean engine, not OCCT. Every operand is
  built natively from the same parameters (revolved profiles, cylinders, a
  revolved fillet fill; `verify/manifold3d_truth.py`), at 512, 1024 and
  2048 circular segments. The volume is Richardson-extrapolated, and the
  meshing error is |V(2048) - V(extrapolated)|.
- **SDF:** design-intent signed distance integration
  (`verify/sdf_truth.py`); error |V(0.1 mm) - V(0.2 mm)|. Case 3 also has a
  closed form.

**Case 1** (final part, after all 5 cuts; mm3)

| | Windows 7.9.3 | Linux 7.9.3 | OCCT 8.0.1 | manifold3d truth | SDF truth |
|---|---|---|---|---|---|
| d18.0 | 223026.616, valid | 223026.616, valid | 223026.616, valid | 223026.616 +- 0.026, 1 piece | 223024.7 +- 3.3 |
| d18.0000015 | **0.000, 0 solids** | **0.000, 0 solids** | **0.000, 0 solids** | 223026.616 +- 0.026, 1 piece | 223024.7 +- 3.3 |
| after cartridge cut, d18.0000015 | 225851.465, **invalid** | same | same | 225851.465 +- 0.022 | 225849.9 +- 2.4 |

Verdict: **still wrong** on all three OCCT builds; the truth engines agree
with the d18.0 result.

**Case 2** (mm3)

| | Windows 7.9.3 | Linux 7.9.3 | OCCT 8.0.1 | manifold3d truth | SDF truth |
|---|---|---|---|---|---|
| A d10.0 | 233965.263, valid | 233965.263, valid | 233965.263, valid | 233965.263 +- 0.009 | 233964.2 +- 1.6 |
| A d10.000001 | **233553.276, valid, P wall face 989.6** | same | same | 233965.262 +- 0.009 | 233964.2 +- 1.6 |
| opening between A and P (d10.000001) | P wall face covers it | same | same | **yes**: no material on the A axis up to the P axis, and the air inside the block is one connected pocket | n/a |

Verdict: **still wrong** on all three OCCT builds; manifold3d opens the
junction and matches the closed form 233965.26.

**Case 3** (mm3)

| | Windows 7.9.3 | Linux 7.9.3 | OCCT 8.0.1 | manifold3d truth | SDF truth | closed form |
|---|---|---|---|---|---|---|
| PCD r53.5 | 511608.874, valid | 511608.874 | 511608.874 | 511608.874 +- 0.80 | 511606.1 +- 2.4 | 511608.874 |
| PCD r53.499 | **511227.170, valid, 699.79 per hole** | same | same | 511608.874 +- 0.80, 636.17 per hole | 511606.1 +- 2.4 | 511608.874 (sliver about 1e-13) |

Verdict: **still wrong** on all three OCCT builds; truth removes 636.17 per
hole.

Scope of this check: the repro scripts only. The sweep statistics (1,081
variants) were produced on Windows 7.9.3 only.

**Blind review.** An agent with only `REPORT.md` and `repro/` (no hunt code
or history) tried to prove each case is not an OCCT bug.
Verdicts: case 1 **holds** (strongest; it found
the 24 mm tolerance), case 2 **holds**, case 3 **holds as a bug, weakened in
framing**. None was refuted. The corrections it prompted are in this
version of the report and the docstrings.

## The lead from the other session (two near-coincident spheres)

`repro/lead_two_spheres.py` confirms it on this build. For two r4 spheres
with centre offset d of 1e-7 to 1e-4 mm, `cut` returns an empty shape (0
mm3, expected up to 0.005 mm3) and `common` returns the whole first sphere,
all reported done and valid. At d = 1e-3 mm both are correct.

In engineering geometry the same pattern did **not** reproduce at those
offsets. The B check valve was swept with a coined spherical seat matching
the d8 ball (ball radius, ball axial position, seat radius and seat centre,
each +-1e-7 to 1e-3 mm), plus a 118 deg cone seat coincident with the drill
point (apex offset +-1e-7 to 1e-3 mm, angle +-0.001 to 0.1 deg): 109
variants. The seat cut and the ball interference check were exact for every
offset of 1e-6 mm and above. Only the 1e-7 and 3e-7 mm slivers came back
empty. The difference from the lead: a seat is a spherical band trimmed by a
cylinder, not two full spheres, so the coincident patches never form a
closed near-duplicate surface. The near-tangent toroidal fillets added to
the pump (boss-foot fillet meeting the rim fillet, full round on the outlet
boss end) produced 3 silent failures (a fillet that reports done but leaves an open shell), described
above. Otherwise OCCT refused where the geometry could not exist.

## Recommendation for a live demo

**The hydraulic manifold.** It carries two independent mechanisms on features
every hydraulic engineer recognises, both triggered far below any
manufacturing tolerance. Case 2 is the one to lead with: a realistic trigger
(same drill size, one value written in inches), a part that BRepCheck calls
valid, and a picture that shows the P wall across the junction. Case 1 is
the dramatic follow-up: a 1.5 nm edit puts a 24 mm tolerance on a 5.7 um
edge, and two cuts later the block is an empty shape with no error anywhere.
Be upfront that its trigger window is about 1 nm wide. Case 3 (pump
housing) is the shortest script and the easiest picture (phantom lids). Its
trigger sits at the kernel tolerance, so present it as such.

## Limits

- The part-level reference resolves about 0.0025 %. Slivers well below that
  are only seen where an exact feature check or the operation volume bounds
  apply.
- The bracket produced no hard silent failure. Its degenerate cases (rf = rc
  spherical corner blends, rf at the pocket depth, holes tangent to fillet
  feet and to the bend seam, bend angle tilts) were either built correctly
  or refused.
- Repro timings were measured on an otherwise idle machine. Under load,
  CadQuery's import alone takes about 5 s.
- Nothing outside `occt-hunt` was modified. One gitignored bytecode cache
  file in `cad-spec-env` (`environment.cpython-312.pyc`) was probably
  refreshed by my first probe, which ran without `-B`. Every later run used
  `-B`.
