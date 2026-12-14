"""Case 3: pump housing flange bolt holes that graze the flange fillet by 1 um.

Plain CadQuery 2.8 / OCP 7.9.3. Pump housing body d90 x 70 fused to a
mounting flange ring (d130 / d82 x 10), R4 casting fillet in the
flange-to-body corner only. Six d9 bolt holes on the pitch circle. A PCD
radius of 49 + 4.5 = 53.5 makes the holes just clear the fillet foot
(r = 45 + 4 = 49). At 53.499 the hole edge enters the fillet foot by 1 um
radially. Because the fillet is nearly tangent to the flange there, the
material inside the tool is only a sliver 1.25e-7 mm high, about
Precision::Confusion. So "touching" or "tiny sliver" would both be fair
answers. Instead, each of the six cuts reports success and lowers the volume
by 699.79 mm3, 63.6 mm3 more than the 636.17 the hole holds. The result
carries two phantom d9 disks per hole (z = 10 and z = 11), and its hole wall
is 11 mm tall. The part volume reads 381.7 mm3 low, and BRepCheck says
valid. Fuzzy 1e-6 and 1e-5 do not help; fuzzy 1e-4 makes it worse, and the
cut then returns an empty shape. Failing radial overlaps: about 0.62 to 1.36
um. Outside that band, and at 53.5, results are correct. Tested on OCCT 7.9.3
(Windows, Linux) and 8.0.1 with identical output.
Runs in about 3 s. --export writes the bad shape as STEP.
"""
import math
import os
import sys

import cadquery as cq
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps


def vol(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s.wrapped, g, 1e-9, True)
    return g.Mass()


def run(pcd_r, export=None):
    body = cq.Workplane("XY").circle(45).extrude(70)
    ring = cq.Workplane("XY").circle(65).circle(41).extrude(10)
    part = body.union(ring)
    # boundingbox=True: select only edges lying wholly in the box (the r45 corner
    # circle). Without it BoxSelector tests edge centres and would also round the
    # r65 flange rim, whose centre (0, 0, 10) is inside the box.
    part = part.edges(cq.selectors.BoxSelector((-46, -46, 9.9), (46, 46, 10.1), boundingbox=True)).fillet(4)
    removed = []
    for k in range(6):
        a = math.radians(30 + 60 * k)
        hole = cq.Workplane("XY").workplane(offset=-1).center(pcd_r * math.cos(a), pcd_r * math.sin(a)) \
            .circle(4.5).extrude(12)
        before = vol(part.val())
        part = part.cut(hole)
        removed.append(before - vol(part.val()))
    s = part.val()
    print(f"PCD r{pcd_r!r}: removed per hole {[round(r, 2) for r in removed]} mm3 "
          f"(a d9 x 10 hole holds {math.pi * 4.5 ** 2 * 10:.2f}); volume {vol(s):.3f}; "
          f"valid {BRepCheck_Analyzer(s.wrapped).IsValid()}; solids {len(s.Solids())}")
    if export:
        cq.exporters.export(part, export)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    run(53.5)
    run(53.499, export=os.path.join(here, "case3_bolt_holes_grazing_fillet.step") if "--export" in sys.argv else None)
