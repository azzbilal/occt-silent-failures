"""Own case: clean S again, as Shape.clean() does. Silently wrong (invalid, volume grows)."""
from slots import build_s

result = build_s().clean()
