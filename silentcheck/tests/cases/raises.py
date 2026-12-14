"""A script whose CadQuery call raises: a fillet larger than the box. Refused."""
import cadquery as cq

result = cq.Workplane().box(10, 10, 10).edges().fillet(20)
