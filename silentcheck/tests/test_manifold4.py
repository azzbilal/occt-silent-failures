"""to_manifold under manifold3d 3.x and 4.x: 4.0 merges into a new mesh (merge() returns it instead
of merging in place) and raises ManifoldError where 3.x set a status. Both must give the same solid,
and a mesh that is not a closed solid must be a MeshError on both."""
from __future__ import annotations

from test_silentcheck import Base


class ToManifold(Base):
    def test_box_volume(self):
        import cadquery as cq

        from silentcheck.check import to_manifold
        solid, mesh_vol = to_manifold(cq.Workplane().box(10, 10, 10).val().wrapped)
        self.assertAlmostEqual(solid.volume(), 1000.0, places=6)
        self.assertAlmostEqual(mesh_vol, 1000.0, places=6)

    def test_open_face_is_a_mesh_error(self):
        import cadquery as cq

        from silentcheck.check import MeshError, to_manifold
        with self.assertRaises(MeshError) as ctx:
            to_manifold(cq.Face.makePlane(10, 10).wrapped)
        # the step's reason must read the same on both versions (blind review: "Not manifold" on 4.x)
        self.assertEqual(str(ctx.exception), "mesh is not a closed solid (NotManifold)")
