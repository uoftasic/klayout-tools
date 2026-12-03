"""Signoff receipts and the health table (roadmap VER-8), with the signoff runs replaced by fakes."""

import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from tests.power._util import REPO

from klayout_tools.verify import receipt as rc
from klayout_tools.verify import signoff


def _audit():
    spec = importlib.util.spec_from_file_location("audit", os.path.join(REPO, "tools", "verify", "audit.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CLEAN_LVS = {"klayout": {"matched": True, "circuits": {"top": "Match"}}, "netgen": {"matched": True}}
CLEAN_DRC = {"klayout": rc.drc_result({}), "magic": rc.drc_result({})}


class TestReceipt(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="receipts_")))
        self.gds = self.root / "top.gds"
        self.gds.write_bytes(b"gds bytes")
        self.sch = self.root / "top.spice"
        self.sch.write_text(".subckt top a b\n.ends\n")

    def build(self, drc=CLEAN_DRC, lvs=CLEAN_LVS):
        return rc.build("d", "sky130A", "top", str(self.gds), str(self.sch), drc, lvs, root=str(self.root))

    def test_inputs_are_hashed_relative_to_the_root(self):
        r = self.build()
        self.assertEqual(r["inputs"]["gds"], {"path": "top.gds", "size": 9, "sha256": rc.sha256(self.gds)})
        self.assertEqual(r["inputs"]["schematic"]["path"], "top.spice")
        self.assertEqual(rc.rel("/elsewhere/x.gds", str(self.root)), "/elsewhere/x.gds")
        self.assertTrue(r["passed"])
        self.assertEqual(set(r["versions"]), {"klayout_tools", "git", "klayout", "magic", "netgen", "image"})

    def test_passed(self):
        self.assertFalse(self.build(drc={**CLEAN_DRC, "magic": rc.drc_result({"m1.2": 3})})["passed"])
        self.assertFalse(self.build(lvs={**CLEAN_LVS, "netgen": {"matched": False}})["passed"])
        self.assertFalse(self.build(lvs={**CLEAN_LVS, "netgen": {"error": "RuntimeError: no report"}})["passed"])
        self.assertFalse(self.build(lvs={"klayout": CLEAN_LVS["klayout"]})["passed"])      # an engine missing
        self.assertTrue(self.build(lvs={**CLEAN_LVS, "netgen": {"skipped": "why"}})["passed"])

    def test_write_and_read(self):
        path = self.root / "sub" / "top.signoff.json"
        rc.write(str(path), self.build())
        self.assertEqual(rc.read(str(path))["top"], "top")
        self.assertEqual([p.name for p in path.parent.iterdir()], ["top.signoff.json"])   # no temporary left
        path.write_text(json.dumps({"schema": 99}))
        with self.assertRaises(ValueError):
            rc.read(str(path))

    def test_cells(self):
        self.assertEqual(rc.cell(rc.drc_result({}), "drc"), "clean")
        self.assertEqual(rc.cell(rc.drc_result({"a": 1, "b": 4, "c": 2}), "drc"), "7 (b x4, c x2)")
        self.assertEqual(rc.cell({"matched": False}, "lvs"), "mismatch")
        self.assertEqual(rc.cell({"error": "x"}, "lvs"), "error")
        self.assertEqual(rc.cell({"skipped": "x"}, "lvs"), "skipped")
        self.assertEqual(rc.cell(None, "drc"), "—")

    def test_signoff_records_each_engine_and_survives_a_failing_one(self):
        def netgen_fails(*a, **k):
            raise RuntimeError("netgen wrote no successful report")

        with mock.patch.object(signoff, "klayout_drc", return_value={}), \
                mock.patch.object(signoff, "magic_drc", return_value={"m2.1": 2}), \
                mock.patch.object(signoff, "klayout_lvs", return_value=(True, {"circuits": {"top": "Match"}})) as kl, \
                mock.patch.object(signoff, "netgen_compare", side_effect=netgen_fails):
            out = self.root / "top.signoff.json"
            r = rc.signoff(str(self.gds), "top", str(self.sch), str(self.root / "work"), blackboxes=("macro",),
                           out=str(out), root=str(self.root))
        self.assertEqual(kl.call_args.kwargs["blackboxes"], ("macro",))
        self.assertEqual(r["drc"]["magic"], {"violations": 2, "rules": {"m2.1": 2}})
        self.assertEqual(r["lvs"]["klayout"]["matched"], True)
        self.assertIn("no successful report", r["lvs"]["netgen"]["error"])
        self.assertFalse(r["passed"])
        self.assertEqual(rc.read(str(out))["blackboxes"], ["macro"])

    def test_signoff_skips_an_engine(self):
        with mock.patch.object(signoff, "klayout_drc", return_value={}), \
                mock.patch.object(signoff, "magic_drc", return_value={}), \
                mock.patch.object(signoff, "klayout_lvs", return_value=(True, {"circuits": {}})), \
                mock.patch.object(signoff, "netgen_compare") as ng:
            r = rc.signoff(str(self.gds), "top", str(self.sch), str(self.root / "work"),
                           skip={"netgen": "dummies"}, root=str(self.root))
        ng.assert_not_called()
        self.assertEqual(r["lvs"]["netgen"], {"skipped": "dummies"})
        self.assertTrue(r["passed"])
        with self.assertRaises(ValueError):
            rc.signoff(str(self.gds), "top", str(self.sch), str(self.root), skip={"calibre": "x"})


class TestAudit(unittest.TestCase):
    def setUp(self):
        self.audit = _audit()
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="audit_")))
        self.target = ("amp", "sky130A", "amp", "amp", "amp.spice", (), {})
        folder = self.root / "designs" / "amp" / "sky130A"
        folder.mkdir(parents=True)
        self.gds, self.sch, self.out = (Path(p) for p in self.audit.paths(self.target, str(self.root)))
        self.gds.write_bytes(b"layout")
        self.sch.write_text(".subckt amp\n.ends\n")

    def receipt(self, **kw):
        r = rc.build("amp", "sky130A", "amp", str(self.gds), str(self.sch), kw.get("drc", CLEAN_DRC),
                     kw.get("lvs", CLEAN_LVS), root=str(self.root))
        rc.write(str(self.out), r)
        return r

    def status(self):
        return self.audit.status(self.target, str(self.root))[1]

    def test_status(self):
        self.assertEqual(self.status(), "no receipt")
        self.receipt()
        self.assertIsNone(self.status())
        self.gds.write_bytes(b"layout, edited")
        self.assertEqual(self.status(), "GDS changed since")
        self.sch.write_text("changed")
        self.assertEqual(self.status(), "GDS and schematic changed since")
        self.receipt(lvs={**CLEAN_LVS, "klayout": {"matched": False, "circuits": {}}})
        self.assertEqual(self.status(), "failed")

    def test_table_rows(self):
        self.assertIn("| `amp` | sky130A | — | — | — | — | no receipt | — |",
                      self.audit.table([self.target], str(self.root)))
        r = self.receipt(drc={**CLEAN_DRC, "klayout": rc.drc_result({"met1.2": 1})})
        row = self.audit.table([self.target], str(self.root)).splitlines()[-1]
        cells = [c.strip() for c in row.strip("|").split("|")]
        self.assertEqual(cells[:7], ["`amp`", "sky130A", "1 (met1.2 x1)", "clean", "match", "match", "unchanged"])
        self.assertTrue(cells[7].startswith(r["date"][:10]))

    def test_select(self):
        both = [t for t in self.audit.TARGETS if t[0] == "buck" and t[1] == "sky130A"]
        self.assertEqual(self.audit.select(["buck/sky130A"]), both)
        self.assertEqual([t[1] for t in self.audit.select(["buck/gf180mcuD"])], ["gf180mcuD"])
        self.assertEqual([t[2] for t in self.audit.select(["buck_hw/sky130A"])], ["buck_hw"])
        with self.assertRaises(SystemExit):
            self.audit.select(["nope/sky130A"])

    def test_splice(self):
        a = self.audit
        text = "x\n%s\nold\n%s\ny\n" % (a.BEGIN, a.END)
        self.assertEqual(a.splice(text, "new\n"), "x\n%s\nnew\n%s\ny\n" % (a.BEGIN, a.END))
        with self.assertRaises(SystemExit):
            a.splice("no markers", "new\n")

    def test_every_target_has_its_files(self):
        for t in self.audit.TARGETS:
            gds, sch, _ = self.audit.paths(t)
            self.assertTrue(os.path.isfile(gds), gds)
            self.assertTrue(os.path.isfile(sch), sch)

    def test_readme_table_up_to_date(self):
        self.assertEqual(self.audit.main(["--check"]), 0, "run python3 tools/verify/audit.py")


if __name__ == "__main__":
    unittest.main()
