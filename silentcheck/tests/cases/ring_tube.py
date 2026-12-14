"""Own geometry: a tube with a ring on top whose two side tabs reach the tube's outer wall.

Built the way a CadQuery user would: body = ring.union(tube); part = ring.union(body). The ring
is already inside the body, so the part must equal the body. With clean=True (the default) on
the first union, the second union returns a valid solid with only the ring's volume.
Sizes (mm): tube inner radius, ring outer radius, tube outer radius (= tab reach), tab half width,
tube height, ring height.
"""
import math

import cadquery as cq

SIZES = {"S1": (10.0, 12.0, 14.0, 1.5, 20.0, 5.0),
         "S2": (30.0, 34.0, 40.0, 5.0, 40.0, 8.0),
         "S3": (5.0, 6.0, 8.0, 1.0, 12.0, 2.0)}


def ring(r_in, r_mid, r_out, t, h_tube, h_ring):
    m, o, pi = math.asin(t / r_mid), math.asin(t / r_out), math.pi

    def p(r, a):
        return (r * math.cos(a), r * math.sin(a))

    wp = cq.Workplane("XY").workplane(offset=h_tube)
    return (wp.moveTo(*p(r_mid, m))
            .threePointArc(p(r_mid, pi / 2), p(r_mid, pi - m))
            .lineTo(*p(r_out, pi - o))
            .threePointArc(p(r_out, pi), p(r_out, pi + o))
            .lineTo(*p(r_mid, pi + m))
            .threePointArc(p(r_mid, 3 * pi / 2), p(r_mid, 2 * pi - m))
            .lineTo(*p(r_out, 2 * pi - o))
            .threePointArc(p(r_out, 0.0), p(r_out, o))
            .close()
            .moveTo(0, 0).circle(r_in)
            .extrude(h_ring))


def part(size: str, clean_body: bool = True):
    r_in, r_mid, r_out, t, h_tube, h_ring = d = SIZES[size]
    tube = cq.Workplane("XY").circle(r_out).circle(r_in).extrude(h_tube)
    body = ring(*d).union(tube, clean=clean_body)
    return ring(*d).union(body)


def closed_form(size: str) -> float:
    r_in, r_mid, r_out, t, h_tube, h_ring = SIZES[size]

    def chord(r, y):  # integral of sqrt(r^2 - u^2) du over [-y, y]
        return y * math.sqrt(r * r - y * y) + r * r * math.asin(y / r)
    ring_area = math.pi * (r_mid ** 2 - r_in ** 2) + 2 * (chord(r_out, t) - chord(r_mid, t))
    return math.pi * (r_out ** 2 - r_in ** 2) * h_tube + ring_area * h_ring
