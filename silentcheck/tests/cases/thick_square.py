"""Own case: the flat square thickened by +0.2 mm. Valid per OCCT, inside out (volume -20)."""
from thick import thick_square

show_object(thick_square(0.2))  # noqa: F821  (show_object is given by the checker)
