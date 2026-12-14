"""Regression tests for the eleven findings of the first outside review; each fails on the code
before the fixes."""
from __future__ import annotations

import tempfile
import textwrap
from pathlib import Path
from unittest import mock

from test_silentcheck import Base, report, run


def box(dx, dy, dz, x=0.0, y=0.0, z=0.0):
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Pnt
    return BRepPrimAPI_MakeBox(gp_Pnt(x, y, z), dx, dy, dz).Shape()


def occt_bool(cls, args, tools):
    try:
        from OCP.TopTools import TopTools_ListOfShape
    except ImportError:  # OCP 8
        from OCP.collections import List_TopoDS_Shape as TopTools_ListOfShape
    la, lt = TopTools_ListOfShape(), TopTools_ListOfShape()
    for s in args:
        la.Append(s)
    for s in tools:
        lt.Append(s)
    op = cls()
    op.SetArguments(la)
    op.SetTools(lt)
    op.Build()
    return op.Shape()


class Scripts(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.tmp.cleanup()

    def script(self, body: str) -> Path:
        p = Path(self.tmp.name) / "case.py"
        p.write_text(textwrap.dedent(body))
        return p


class R1(Scripts):
    def test_1_object_and_tool_groups_kept(self):
        """Two 8 mm3 boxes as objects, a 1 mm3 cutter: OCCT gives 15, which is right."""
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from silentcheck.check import check_boolean
        a, b, t = box(2, 2, 2), box(2, 2, 2, x=5), box(1, 1, 1)
        res = occt_bool(BRepAlgoAPI_Cut, [a, b], [t])
        step = check_boolean(1, "cut", [a, b], [t], res)
        self.assertAlmostEqual(step.occt_volume, 15.0, places=6)
        self.assertEqual(step.verdict, "OK", step.reason)
        self.assertAlmostEqual(step.engine_volume, 15.0, places=4)

    def test_2_invalid_result_flagged_when_engine_cannot_run(self):
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
        from silentcheck import check
        a, t = box(2, 2, 2).Reversed(), box(1, 1, 1)   # operand with negative volume: engine off
        res = occt_bool(BRepAlgoAPI_Cut, [a], [t])
        real = check.occt_valid
        with mock.patch.object(check, "occt_valid", lambda s: False if s.IsSame(res) else real(s)):
            step = check.check_boolean(1, "cut", [a], [t], res)
        self.assertEqual(step.verdict, "SILENTLY WRONG")
        self.assertTrue(step.engine.startswith("none"))

    def test_3_each_final_solid_checked(self):
        p = self.script("""
            import cadquery as cq
            big = cq.Solid.makeBox(2, 2, 2)
            small = cq.Solid(cq.Solid.makeBox(1, 1, 1, cq.Vector(5, 0, 0)).wrapped.Reversed())
            result = cq.Compound.makeCompound([big, small])
        """)
        code, rep = report(p)
        self.assertEqual((code, rep["verdict"]), (1, "SILENTLY WRONG"), rep["reason"])
        self.assertIn("inside out", rep["reason"])

    def test_4_far_from_origin(self):
        from silentcheck.check import check_lone
        step = check_lone(1, "result", box(0.1, 0.1, 0.1, 1e4, 1e4, 1e4))
        self.assertEqual(step.verdict, "OK", step.reason)
        self.assertAlmostEqual(step.engine_volume, 1e-3, places=9)

    def test_5_partial_step_transfer_refused(self):
        import OCP.STEPControl as sc
        from OCP.IFSelect import IFSelect_RetDone
        from silentcheck.check import check_step

        class Reader:
            def ReadFile(self, path):
                return IFSelect_RetDone

            def NbRootsForTransfer(self):
                return 2

            def TransferRoots(self):
                return 1

            def OneShape(self):
                return box(1, 1, 1)

        p = Path(self.tmp.name) / "two.step"
        p.write_text("stand-in\n")
        with mock.patch.object(sc, "STEPControl_Reader", Reader):
            rep = check_step(p)
        self.assertEqual(rep.verdict, "REFUSED")
        self.assertIn("1 of 2", rep.reason)

    def test_6_result_used_when_shown_objects_hold_no_shape(self):
        p = self.script("""
            import cadquery as cq
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
            from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
            from OCP.gp import gp_Pln
            show_object(cq.Vector(1, 2, 3))  # noqa: F821
            m = BRepOffsetAPI_MakeThickSolid()
            m.MakeThickSolidBySimple(BRepBuilderAPI_MakeFace(gp_Pln(), 0.0, 10.0, 0.0, 10.0).Face(), 0.2)
            result = m.Shape()
        """)
        code, rep = report(p)
        self.assertEqual((code, rep["verdict"]), (1, "SILENTLY WRONG"), rep["reason"])

    def test_7_boolean_with_a_non_solid_operand_recorded(self):
        p = self.script("""
            import cadquery as cq
            comp = cq.Compound.makeCompound([cq.Solid.makeBox(2, 2, 2), cq.Face.makePlane(1, 1, cq.Vector(10, 0, 0))])
            result = comp.cut(cq.Solid.makeBox(1, 1, 1))
        """)
        code, rep = report(p)
        cuts = [s for s in rep["steps"] if s["op"] == "cut"]
        self.assertEqual(len(cuts), 1, rep["steps"])
        self.assertTrue(cuts[0]["engine"].startswith("none"))
        self.assertIn("OCCT checks only", rep["reason"])

    def test_8_own_mesh_never_called_second_engine(self):
        from silentcheck.check import OK, OWN_MESH, Step, compare
        step = Step(1, "result", OK, "")
        compare(step, 2.0, 1.0, 0.0, "result volume", source=OWN_MESH)
        self.assertEqual(step.verdict, "SILENTLY WRONG")
        self.assertNotIn("manifold3d", step.reason)
        self.assertNotIn("second engine", step.reason)

    def test_9_one_mesh_per_operand(self):
        from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse
        from silentcheck import check
        a, t = box(2, 2, 2), box(2, 2, 2, x=1)
        res = occt_bool(BRepAlgoAPI_Fuse, [a], [t])
        with mock.patch.object(check, "mesh_arrays", wraps=check.mesh_arrays) as spy:
            step = check.check_boolean(1, "fuse", [a], [t], res)
        self.assertEqual(step.verdict, "OK", step.reason)
        self.assertEqual(spy.call_count, 2)

    def test_10_error_reported_for_an_invalid_result(self):
        from test_silentcheck import CASES, first_wrong
        code, rep = report(CASES / "clean_slots.py")
        s = first_wrong(rep)
        self.assertFalse(s["valid"])
        self.assertIsNotNone(s["error"])
        self.assertGreater(s["error"], 4.0)

    def test_11_bad_command_line_is_64(self):
        code, _, err = run(Path("x.py"), "--no-such-option")
        self.assertEqual(code, 64, err)
