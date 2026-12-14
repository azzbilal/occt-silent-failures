"""Own geometry: a flat 10 x 10 mm square face in z = 0 (normal +Z) thickened by 0.2 mm with
OCCT's MakeThickSolidBySimple. The exact volume is 20 mm3 either way. With a positive offset the
result passes OCCT's validity check but is inside out: its volume is -20.
"""
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
from OCP.gp import gp_Pln
from OCP.TopoDS import TopoDS_Shape


def thick_square(offset: float) -> TopoDS_Shape:
    face = BRepBuilderAPI_MakeFace(gp_Pln(), 0.0, 10.0, 0.0, 10.0).Face()
    m = BRepOffsetAPI_MakeThickSolid()
    m.MakeThickSolidBySimple(face, offset)
    return m.Shape()
