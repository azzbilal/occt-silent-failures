# Two silent-failure demos

Each demo builds a small part of our own (round numbers, made up for the demo), shows OCCT returning
a wrong solid without an error while its own validity check passes, then shows the right part. Each
runs in a few seconds, prints plain words, and writes a before and an after picture.

## Run them

From the folder that holds `demo/` (tested with Python 3.12 on Windows and Linux):

```
python -m venv .venv
.venv/bin/python -m pip install cadquery==2.8.0 cadquery-ocp==7.9.3.1.1 manifold3d==3.5.5 matplotlib==3.11.2
.venv/bin/python demo/clean_step.py
.venv/bin/python demo/inside_out.py
```

On Windows use `.venv\Scripts\python` instead of `.venv/bin/python`. Add `--no-png` to skip the
pictures, or `--out FOLDER` to write them somewhere else (the default is `demo/shots/`). Each script
exits with 0 when everything it prints was measured as stated, and 1 otherwise. No network is needed
once the packages are installed.

## Demo 1: `clean_step.py`, a union that comes back as one small piece

A tube with a ring on top. Step 1 fuses ring and tube with CadQuery's default `clean=True`; step 2
fuses the ring onto that body again. The ring is already inside, so nothing should change. OCCT
returns a valid solid of 85.171 mm3: the ring alone. The right volume, 1,555.436 mm3, comes from two
independent sources (manifold3d, a mesh engine that shares no code with OCCT, and a closed-form
formula). With `clean=False` on step 1 the part is right. That avoids the bug; it does not fix it.

Pictures: `shots/clean_step_before.png` (the ring alone) and `shots/clean_step_after.png` (the whole part).

## Demo 2: `inside_out.py`, a thickened square that is inside out

A flat 10 x 10 mm square thickened by 0.2 mm with OCCT's `MakeThickSolidBySimple`. OCCT returns a
solid it calls valid, with volume -20 mm3: every face points into the solid. `safe_thicken()` (in
`safe_thicken.py` next to the script) runs the same build, refuses it at its gate, tries repairs in
order and returns the first one that passes every check: valid, one solid, volume +20 mm3 (the closed
form and manifold3d agree), a point at mid-thickness inside, a point past the top outside, and a box
common of the same volume. The script also reads the mesh of each result and counts the triangles
whose normal points into the solid.

Pictures: `shots/inside_out_before.png` (every triangle red: facing inward) and
`shots/inside_out_after.png` (none red). The height is drawn 10 times larger so the sides show.

## What was measured

The numbers above are from runs on CadQuery 2.8.0 with cadquery-ocp 7.9.3.1 (OCCT 7.9.3). Each
script prints the versions it ran on. On another OCCT version the scripts still check every claim
before printing it, and exit with 1 when a claim does not hold.
