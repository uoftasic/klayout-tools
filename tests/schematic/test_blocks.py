"""Blocks kept as layout cells (SDL_HIERARCHY_PLAN.md step 4), sky130A.

* An inverter block laid out in its own cell ``inv`` (imported from its own
  schematic, routed, ports labelled), then a four-channel chain imported into
  ``top``: the instances drawn with the cell's parameters become instances of
  ``inv``, the one with another width is flattened and says why; block pins
  from the port labels; the router joins the blocks; DRC-clean in both decks
  and matching block by block in KLayout LVS and netgen.
* A forced flatten; a block whose ports have no labels is reported; a block
  that gains a port is reported at the top's update.
* "Make block from room": a flat import's room made into the cell ``inv``,
  placed for every room of the block; then the same checks.
* The link file holds one entry per cell (sdl2); a one-cell file stays sdl1.

    python3 -m unittest tests.schematic.test_blocks      (about a minute)
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC

from klayout_tools.core import sidecar  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")

INV = """.subckt inv in out vdd vss  WN=1
XM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=WN nf=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
.ends
"""
CHAIN = """.subckt top A Y VDD VSS
x1 A M1 VDD VSS inv
x2 M1 M2 VDD VSS inv WN=3
x3 M2 M3 VDD VSS inv
x4 M3 Y VDD VSS inv
.ends
""" + INV


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestBlocks(unittest.TestCase):
    def setUp(self):
        import klayout.db as db

        import klayout_magic_pcells as kmp
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.schematic.session import Session
        os.environ.setdefault("KMP_PDKS", "sky130A")
        kmp.register("sky130A")
        self.db = db
        self.T = pdk_rules.get("sky130A")
        self.work = tempfile.mkdtemp(prefix="sdl_blocks_")
        self.gds = os.path.join(self.work, "blk.gds")
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.s = Session()

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def write(self, name, text):
        p = os.path.join(self.work, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def finish(self, cell, label=True):
        """Route everything, label the ports, grow small metal."""
        from klayout_tools import route
        sc = self.s.link(self.ly, self.gds, cell)["sidecar"]
        done, failed = route.route_opens(self.ly, cell, sc, self.T)
        self.assertEqual(failed, [])
        self.assertEqual([r.violations for r in done if r.violations], [])
        if label:
            route.label_ports(route.Router(self.ly, cell, self.T), route.net_terminals(self.ly, cell, sc, self.T),
                              sc["ports"])
        route.fix_min_area(route.Router(self.ly, cell, self.T))
        return sc

    def block_cell(self, label=True):
        inv = self.ly.create_cell("inv")
        rep = self.s.import_netlist(self.ly, inv, self.write("inv.spice", INV), path=self.gds, pdk="sky130A")
        self.assertEqual((sorted(rep["added"]), rep["unmapped"]), (["XM1", "XM2"], []))
        self.finish(inv, label)
        self.assertTrue(self.s.check(self.ly, inv, self.gds).clean)
        return inv

    def verify(self, spice):
        from klayout_tools.verify import signoff as verify
        self.ly.write(self.gds)
        self.s.save(self.ly, self.gds)
        for d in ("drc", "mdrc", "lvs", "mlvs"):
            os.makedirs(os.path.join(self.work, d), exist_ok=True)
        self.assertEqual(verify.klayout_drc(self.gds, "top", os.path.join(self.work, "drc")), {})
        self.assertEqual(verify.magic_drc(self.gds, "top", os.path.join(self.work, "mdrc")), {})
        ok, info = verify.klayout_lvs(self.gds, "top", spice, os.path.join(self.work, "lvs"))
        self.assertTrue(ok, info["circuits"])
        self.assertEqual(info["circuits"].get("inv"), "Match")           # compared block by block
        if shutil.which("netgen"):
            w = os.path.join(self.work, "mlvs")
            ext, _ = verify.extract(self.gds, "top", w)
            out = os.path.join(w, "lvs.out")
            subprocess.run(["netgen", "-batch", "lvs", "%s top" % ext, "%s top" % spice,
                            os.path.join(PDK_ROOT, "sky130A", "libs.tech", "netgen", "sky130A_setup.tcl"), out],
                           capture_output=True, text=True, cwd=w, timeout=600)
            with open(out) as f:
                self.assertIn("Circuits match uniquely", f.read())

    def test_keep_blocks(self):
        from klayout_tools.schematic import importer
        self.block_cell()
        top = self.ly.create_cell("top")
        spice = self.write("chain.spice", CHAIN)
        rep = self.s.import_netlist(self.ly, top, spice, path=self.gds, pdk="sky130A")
        self.assertEqual(rep["kept"], {"x1": "inv", "x3": "inv", "x4": "inv"})
        self.assertEqual(list(rep["flattened_blocks"]), ["x2"])
        self.assertIn("wn=1", rep["flattened_blocks"]["x2"])
        self.assertIn("wn=3", rep["flattened_blocks"]["x2"])
        self.assertEqual(rep.get("unlabelled"), {})
        sc = self.s.link(self.ly, self.gds, top)["sidecar"]
        self.assertEqual(sc["instances"]["x1"]["kind"], "block")
        self.assertEqual(sc["instances"]["x1"]["terminals"], {"in": "A", "out": "M1", "vdd": "VDD", "vss": "VSS"})
        self.assertIn("x2/XM1", sc["instances"])
        res = self.s.check(self.ly, top, self.gds)
        self.assertFalse(res.clean)                                     # the blocks' pins still to be joined
        self.finish(top)
        self.assertTrue(self.s.check(self.ly, top, self.gds).clean)
        self.assertTrue(self.s.check(self.ly, self.ly.cell("inv"), self.gds).clean)   # each cell its own check
        self.verify(spice)
        # the link: one entry per cell, the top the default; a fresh session reads both back
        with open(sidecar.path(self.gds)) as f:
            self.assertEqual(json.load(f)["format"], "sdl2")
        self.assertEqual(importer.read_sidecar(sidecar.path(self.gds))["top"], "top")
        self.assertEqual(importer.read_sidecar(sidecar.path(self.gds), "inv")["top"], "inv")
        from klayout_tools.schematic.session import Session
        again = Session()
        self.assertIsNotNone(again.link(self.ly, self.gds, "inv"))
        self.assertTrue(again.check(self.ly, top, self.gds).clean)

    def test_flatten_asked(self):
        self.block_cell()
        top = self.ly.create_cell("top")
        rep = self.s.import_netlist(self.ly, top, self.write("chain.spice", CHAIN), path=self.gds, pdk="sky130A",
                                    flatten=("x1",))
        self.assertEqual(rep["kept"], {"x3": "inv", "x4": "inv"})
        self.assertEqual(rep["flattened_blocks"]["x1"], "flattened as asked")

    def test_unlabelled(self):
        self.block_cell(label=False)
        top = self.ly.create_cell("top")
        rep = self.s.import_netlist(self.ly, top, self.write("chain.spice", CHAIN), path=self.gds, pdk="sky130A")
        self.assertEqual(rep["unlabelled"], {"inv": ["in", "out", "vdd", "vss"]})

    def test_block_port_changed(self):
        """The block gains a port (a separate well tie): its cell updates on its own, the top's update says which
        instances of it changed ports."""
        inv = self.block_cell()
        top = self.ly.create_cell("top")
        self.s.import_netlist(self.ly, top, self.write("chain.spice", CHAIN), path=self.gds, pdk="sky130A")
        inv2 = INV.replace(".subckt inv in out vdd vss  WN=1", ".subckt inv in out vdd vss nw  WN=1").replace(
            "XM2 out in vdd vdd", "XM2 out in vdd nw")
        self.s.update(self.ly, inv, self.write("inv2.spice", inv2), self.gds)
        self.assertEqual(self.s.link(self.ly, self.gds, inv)["sidecar"]["ports"], ["in", "out", "vdd", "vss", "nw"])
        chain2 = CHAIN.replace(INV, inv2).replace(" VDD VSS inv", " VDD VSS VDD inv")
        rep = self.s.update(self.ly, top, self.write("chain2.spice", chain2), self.gds)
        self.assertEqual(rep["block_ports_changed"], ["x1", "x3", "x4"])

    def test_make_block_from_room(self):
        from klayout_tools import route
        from klayout_tools.schematic import check, rooms
        top = self.ly.create_cell("top")
        spice = self.write("chain.spice", CHAIN.replace(" WN=3", ""))
        self.s.import_netlist(self.ly, top, spice, path=self.gds, pdk="sky130A")
        sc = self.s.link(self.ly, self.gds, top)["sidecar"]
        rt = route.Router(self.ly, top, self.T)
        for net, pairs in check.check(self.ly, top, sc, self.T).pairs.items():
            for a, b in pairs:
                if a.instance.startswith("x1/") and b.instance.startswith("x1/"):
                    rt.route(a, b, net, insert=True)
        for d in ("x2", "x3", "x4"):
            rooms.copy(self.ly, top, sc, self.T, "x1", d)
        # SCH-5: the copied copper keeps the Route tool's tags, each room's as branches of its own
        branches = self.branches_by_room(top, sc)
        self.assertEqual(sorted(branches), ["x1", "x2", "x3", "x4"])
        self.assertEqual({len(b) for b in branches.values()}, {len(branches["x1"])})
        for d in ("x2", "x3", "x4"):
            self.assertFalse(branches[d] & branches["x1"], d)
        rep = self.s.make_block(self.ly, top, "x1", self.gds)
        self.assertEqual((rep["cell"], rep["replaced"], rep["kept"]), ("inv", ["x1", "x2", "x3", "x4"], {}))
        sc = self.s.link(self.ly, self.gds, top)["sidecar"]
        self.assertEqual(sorted((n, s["kind"]) for n, s in sc["instances"].items()),
                         [(p, "block") for p in ("x1", "x2", "x3", "x4")])
        self.assertEqual(rooms.read(self.ly, top), {})
        self.assertTrue(self.tagged(self.ly.cell("inv")), "the block cell's copper lost its Route tags")
        self.assertTrue(self.s.check(self.ly, self.ly.cell("inv"), self.gds).clean)
        self.finish(top)
        self.assertTrue(self.s.check(self.ly, top, self.gds).clean)
        self.verify(spice)

    def test_make_block_bent_wires(self):
        """A bent wire of a room (one L-shaped polygon, as the router and boolean edits leave them) goes into the
        block: the net was probed at the centre of each shape's box, which for an L is off the metal, so the wire
        was left behind and the block had an open the top's check could not see. An open inside a block is now a
        finding of the top's check."""
        from klayout_tools import route
        from klayout_tools.schematic import check, rooms
        db = self.db
        top = self.ly.create_cell("top")
        spice = self.write("chain.spice", CHAIN.replace(" WN=3", ""))
        self.s.import_netlist(self.ly, top, spice, path=self.gds, pdk="sky130A")
        sc = self.s.link(self.ly, self.gds, top)["sidecar"]
        rt = route.Router(self.ly, top, self.T)
        for net, pairs in check.check(self.ly, top, sc, self.T).pairs.items():
            for a, b in pairs:
                if a.instance.startswith("x1/") and b.instance.startswith("x1/"):
                    rt.route(a, b, net, insert=True)
        box = rooms.read(self.ly, top)["x1"]["box"]
        # an L of met1 from the corner of one of the room's met1 wires, inward: one polygon whose box centre is off
        # the metal
        name, wire = next((n, sh) for n, sh in rooms.wires(self.ly, top, sc, self.T, "x1") if n == "met1")
        b = wire.dbbox()
        w = 0.14
        sx = 1 if b.left - box.left < box.right - b.right else -1
        sy = 1 if b.bottom - box.bottom < box.top - b.top else -1
        x0, y0 = (b.left if sx > 0 else b.right), (b.bottom if sy > 0 else b.top)
        pts = [(x0, y0), (x0 + sx * 1.0, y0), (x0 + sx * 1.0, y0 + sy * w), (x0 + sx * w, y0 + sy * w),
               (x0 + sx * w, y0 + sy * 1.0), (x0, y0 + sy * 1.0)]
        ell = db.DPolygon([db.DPoint(x, y) for x, y in pts])
        self.assertFalse(ell.inside(ell.bbox().center()))
        li = self.ly.find_layer(*self.T.layer("met1"))
        shape = top.shapes(li).insert(ell)
        self.assertTrue(box.contains(ell.bbox().p1) and box.contains(ell.bbox().p2))
        self.assertIn(shape, [sh for n, sh in rooms.wires(self.ly, top, sc, self.T, "x1")])
        self.s.make_block(self.ly, top, "x1", self.gds)
        inv = self.ly.cell("inv")
        self.assertTrue(self.s.check(self.ly, inv, self.gds).clean, self.s.check(self.ly, inv, self.gds).summary())
        self.assertEqual(self.s.check(self.ly, top, self.gds).blocks, [])
        # an open inside the block: reported by the top's check, which is then not clean
        for name in ("li", "mcon", "met1", "via", "met2"):
            li = self.ly.find_layer(*self.T.layer(name))
            for sh in list(inv.shapes(li).each()) if li is not None else ():
                if not sh.is_text():
                    sh.delete()
        res = self.s.check(self.ly, top, self.gds)
        self.assertEqual([name for name, _ in res.blocks], ["inv"])
        self.assertFalse(res.clean)
        self.assertIn("block inv:", res.summary())

    def tagged(self, cell):
        from klayout_tools.route.branches import ownership
        return [(li, sh) for li in self.ly.layer_indexes() for sh in cell.shapes(li).each()
                if ownership(sh) is not None]

    def branches_by_room(self, top, sc):
        """{room: {branch uid}} of the Route-tagged shapes inside each room."""
        from klayout_tools.route.branches import ownership
        from klayout_tools.schematic import rooms
        out = {}
        for path, r in rooms.read(self.ly, top).items():
            box = r["box"].to_itype(self.ly.dbu)
            out[path] = {ownership(sh)[0][1] for _, sh in self.tagged(top) if sh.bbox().inside(box)}
        return out

    def test_make_block_refused(self):
        """A room whose devices differ from the block's own (x2: WN=3) can't be the block's cell."""
        top = self.ly.create_cell("top")
        self.s.import_netlist(self.ly, top, self.write("chain.spice", CHAIN), path=self.gds, pdk="sky130A")
        with self.assertRaises(ValueError):
            self.s.make_block(self.ly, top, "x2", self.gds)
        rep = self.s.make_block(self.ly, top, "x1", self.gds)
        self.assertIn("x2", rep["kept"])

    def test_one_cell_link_stays_sdl1(self):
        inv = self.block_cell()
        self.ly.write(self.gds)
        self.s.save(self.ly, self.gds)
        with open(sidecar.path(self.gds)) as f:
            self.assertEqual(json.load(f)["format"], "sdl1")
        self.assertTrue(self.s.check(self.ly, inv, self.gds).clean)


if __name__ == "__main__":
    unittest.main()
