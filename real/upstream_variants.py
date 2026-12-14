"""Run one dumped boolean from BREP files under option variants, with OCP only (7.9.3 or 8.x).

    python upstream_variants.py DIR KIND     # DIR holds a.brep, b.brep (from upstream_dump.py)
"""
import sys, pathlib  # noqa: E401
sys.path.append(str(pathlib.Path(__file__).resolve().parents[1]))
try:
    import nopopup  # noqa: E402
    nopopup.on()  # L05
except ImportError:
    pass

from OCP.BRep import BRep_Builder
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.BRepGProp import BRepGProp
from OCP.BRepTools import BRepTools
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS_Shape
try:
    from OCP.TopTools import TopTools_ListOfShape
except ImportError:  # L20: OCP 8
    from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape  # type: ignore

d = pathlib.Path(sys.argv[1])
kind = sys.argv[2]


def read(n):
    s = TopoDS_Shape()
    BRepTools.Read_s(s, str(d / n), BRep_Builder())
    return s


def vol(s):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(s, g)
    return g.Mass()


def nsol(s):
    ex, n = TopExp_Explorer(s, TopAbs_SOLID), 0
    while ex.More():
        n += 1
        ex.Next()
    return n


a, b = read("a.brep"), read("b.brep")
print(f"a: valid {BRepCheck_Analyzer(a).IsValid()} V {vol(a):.3f}; b: valid {BRepCheck_Analyzer(b).IsValid()} V {vol(b):.3f}")
cls = {"fuse": BRepAlgoAPI_Fuse, "cut": BRepAlgoAPI_Cut, "common": BRepAlgoAPI_Common}[kind]
for par in (True, False):
    for fuzzy in (0.0, 1e-6, 1e-4):
        # L25: a boolean raises its operands' tolerances in place (a fuzzy 1e-4 run took a from
        # 1.5e-7 to 5e-5 mm), so every variant gets operands freshly read from the files.
        a, b = read("a.brep"), read("b.brep")
        op = cls()
        la, lb = TopTools_ListOfShape(), TopTools_ListOfShape()
        la.Append(a)
        lb.Append(b)
        op.SetArguments(la)
        op.SetTools(lb)
        op.SetRunParallel(par)
        if fuzzy:
            op.SetFuzzyValue(fuzzy)
        op.Build()
        r = op.Shape()
        print(f"parallel {par!s:5} fuzzy {fuzzy:g}: IsDone {op.IsDone()} solids {nsol(r)} V {vol(r):.3f} valid {BRepCheck_Analyzer(r).IsValid()}")
a, b = read("a.brep"), read("b.brep")
r = cls(a, b).Shape()
print(f"two-argument constructor: solids {nsol(r)} V {vol(r):.3f}")
