"""Lead from another session: two r4 spheres with centre offset d (OCP 7.9.3).

Expected: cut = sphere minus a lens (a thin crescent), common = the lens. For
d <= 1e-4 mm the cut comes back empty and the common returns the whole first
sphere, both reported done and valid. Runs in about 1.5 s.
"""
import math
from OCP.BRepPrimAPI import BRepPrimAPI_MakeSphere
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Common
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp
from OCP.gp import gp_Pnt
def V(s):
    g=GProp_GProps(); BRepGProp.VolumeProperties_s(s,g); return g.Mass()
def lens(r,d):  # two equal spheres, centre distance d
    return math.pi*(4*r+d)*(2*r-d)**2/12
r=4.0
for d in (1e-7,1e-6,1e-5,1e-4,1e-3,1e-2):
    a=BRepPrimAPI_MakeSphere(gp_Pnt(0,0,0),r).Shape(); b=BRepPrimAPI_MakeSphere(gp_Pnt(d,0,0),r).Shape()
    c=BRepAlgoAPI_Cut(a,b); m=BRepAlgoAPI_Common(a,b)
    L=lens(r,d); full=4/3*math.pi*r**3
    print(f"d={d:g}: cut done={c.IsDone()} valid={BRepCheck_Analyzer(c.Shape()).IsValid()} V={V(c.Shape()):.6f} exp={full-L:.6f} | common done={m.IsDone()} V={V(m.Shape()):.6f} exp={L:.6f}")
