"""Control: the same notch cut with clean=False. Right."""
import cadquery as cq
from slots import build_s, notch

result = cq.Workplane().add(build_s()).cut(notch(), clean=False)
