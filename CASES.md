# Three hand-found boolean cases

This page was the first README of this repository; the text below is unchanged. Run every
command from the repository root. The main README is [README.md](README.md).

Three small CadQuery scripts in which an OpenCascade (OCCT) boolean reports
success but returns a wrong shape. No exception is raised, `IsDone()` is
true, and OCCT sets no error or warning. Each case was found by sweeping
small, realistic perturbations of three parametric parts (1,081 variants),
then checked against independent truths and an adversarial review.

## The three cases

| # | Script | Geometry | Trigger | Result |
|---|---|---|---|---|
| 1 | `repro/case1_touching_port_chamfers.py` | manifold block, two port entry chamfers tangent on the top face | spot face d18 changed to d18.0000015 (outlines overlap 0.75 nm) | invalid solid with a 24 mm tolerance on a 5.7 um edge; two cuts later an empty shape |
| 2 | `repro/case2_cross_drilling_not_opened.py` | two d10 drillings, one drilled to the other's axis | second diameter 10.000001 | BRepCheck-valid solid whose bore wall face covers the junction; volume reads 412 mm3 low |
| 3 | `repro/case3_bolt_holes_grazing_flange_fillet.py` | flange with an R4 corner fillet, six d9 bolt holes | pitch radius 53.499 instead of 53.5 (hole edge 1 um radially into the fillet foot) | BRepCheck-valid solid; each hole gets two phantom lid faces and lowers the volume by 63.6 mm3 more than it holds |

Every script prints the nominal and the perturbed run side by side.

## Run

```
pip install cadquery==2.8.0 cadquery-ocp==7.9.3.1.1
python repro/case1_touching_port_chamfers.py
python repro/case2_cross_drilling_not_opened.py
python repro/case3_bolt_holes_grazing_flange_fillet.py
```

Each runs in about 3 to 6 s, most of it importing CadQuery. Add `--export` to
write the bad shape as STEP (case 1 also as BREP, because the STEP round trip
heals its invalid intermediate shape).

Independent checks:

```
pip install manifold3d numpy
python verify/manifold3d_truth.py    # mesh-boolean engine, no OCCT; about 3 min
python verify/sdf_truth.py           # design-intent volumes by octree integration; about 1 min
python verify/figures.py             # needs cadquery and matplotlib; writes figures/*.png
```

## Versions tested

| Environment | CadQuery | OCCT (cadquery-ocp) | Result |
|---|---|---|---|
| Windows 11, Python 3.12 | 2.8.0 | 7.9.3 (7.9.3.1.1) | all three wrong |
| WSL Ubuntu 24.04.5, Python 3.12.3 | 2.8.0 | 7.9.3 (7.9.3.1.1) | all three wrong, identical numbers |
| Windows 11, Python 3.12 | master d10fbbb (2.9.0.dev0) | 8.0.1 (8.0.1.1.0) | all three wrong, identical numbers |

## Numbers

Volumes in mm3. "Truth" is manifold3d at 2048 segments, Richardson-extrapolated
(meshing error in brackets); case 3 also has a closed form.

| Case | OCCT, nominal | OCCT, perturbed | Truth, perturbed |
|---|---|---|---|
| 1, final part | 223026.616, valid | 0.000, 0 solids | 223026.616 (0.026) |
| 1, after the cartridge cut | 225851.465, valid | 225851.465, invalid, max tolerance 24.24 mm | 225851.465 (0.022) |
| 2 | 233965.263, valid | 233553.276, valid | 233965.262 (0.009); A opens into P |
| 3 | 511608.874, valid | 511227.170, valid | 511608.874 (0.80); closed form 511608.874 |

Trigger windows (all deterministic):
- **Case 1:** an outline overlap of about 0.5 to 1 nm fails. Exact tangency
  and overlaps of 1.5 nm or more are correct.
- **Case 2:** a second diameter larger by 1e-6 to 1e-5 mm fails, and the
  drill-point shoulder must sit on the other bore's axis. Fuzzy 1e-6 fixes it.
- **Case 3:** a radial overlap of about 0.62 to 1.36 um fails. The material
  actually inside the tool is then about 1.25e-7 mm thick, close to
  `Precision::Confusion`, so this case is a tolerance-boundary case. The
  output (phantom faces, volume removed that does not exist) is wrong either
  way.

## Contents

- `repro/`: the three cases, their exports, and `lead_two_spheres.py` (two
  spheres offset by up to 1e-4 mm: `cut` returns empty and `common` returns
  the whole first sphere).
- `verify/`: the independent checks and the figure renderer.
- `figures/`: nominal vs perturbed result per case, faulty faces in red.
- `REPORT.md`: method, sweep statistics and full details.
- `parts/`, `hunt.py`, `analyze.py`, `shrink.py`, `results.csv`,
  `analysis.txt`: the sweep that found the cases. `hunt.py` imports two
  helper functions from a separate, unpublished package (`cad_spec.measure`),
  so the sweep does not run standalone; the repro and verify scripts do.
