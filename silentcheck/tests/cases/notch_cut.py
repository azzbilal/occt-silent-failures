"""Own case: the next Workplane.cut on S (a small notch), clean on (the default). Silently wrong."""
import cadquery as cq
from slots import build_s, notch

result = cq.Workplane().add(build_s()).cut(notch())
