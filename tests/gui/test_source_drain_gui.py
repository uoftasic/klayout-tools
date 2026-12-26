"""A transistor wired with source and drain swapped, in the GUI under Xvfb (SCH-12, tests/gui/source_drain_gui.py):
on a NAND gate without wires, in both PDKs, the drain strip of the lower n-channel device is tied to its own guard
ring with a box drawn by the mouse. No short shows, the flight line of its other net goes to the other strip, Undo and
Redo switch between the two, and the Route tool and Route all finish the cell. It is then clean in both DRC decks and
matches in both LVS engines.

    python3 -m unittest tests.gui.test_source_drain_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.gui import klayout_env
from tests.schematic.test_devices import HAVE_GF, HAVE_MAGIC, HAVE_NETGEN

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")
NAND = """.subckt t A B Y VDD VSS
{x}M1 Y A X VSS {n} L={l} W={w} nf=1
{x}M2 X B VSS VSS {n} L={l} W={w} nf=1
{x}M3 Y A VDD VDD {p} L={l} W={w} nf=1
{x}M4 Y B VDD VDD {p} L={l} W={w} nf=1
.ends
"""
KINDS = {"sky130A": dict(x="X", n="sky130_fd_pr__nfet_01v8", p="sky130_fd_pr__pfet_01v8", l="0.15", w="1"),
         "gf180mcuD": dict(x="", n="nfet_03v3", p="pfet_03v3", l="0.5u", w="2u")}


def fixture(work, pdk):
    """The gate's four transistors placed in ``work``/<pdk>.gds with their link, no wires."""
    import klayout.db as db

    import klayout_magic_pcells as kmp
    from klayout_tools.schematic import importer
    from klayout_tools.schematic.session import Session
    kmp.register(pdk)
    spice, gds = os.path.join(work, pdk + ".spice"), os.path.join(work, pdk + ".gds")
    with open(spice, "w") as f:
        f.write(NAND.format(**KINDS[pdk]))
    ly = db.Layout()
    ly.dbu = 0.001
    top = ly.create_cell("t")
    s = Session()
    s.import_netlist(ly, top, spice, path=gds, pdk=pdk)
    for k, (_, inst) in enumerate(sorted(importer.instances_by_name(top).items())):
        b = inst.dbbox()
        inst.transform(db.DTrans(8 * (k % 2) - b.left, 10 * (k // 2) - b.bottom))
    ly.write(gds)
    s.save(ly, gds)


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestSourceDrainGui(unittest.TestCase):
    def signoff(self, work, pdk):
        import klayout.db as db

        from klayout_tools.verify import signoff
        ly = db.Layout()
        ly.read(os.path.join(work, pdk + "_routed.gds"))
        for k, cell in enumerate(c for c in ly.each_cell() if c.name != "t"):
            cell.name = "DEVICE%d" % k          # KLayout names them like the model, which netgen can't tell apart
        gds, w = os.path.join(work, pdk + "_signoff.gds"), os.path.join(work, "w_" + pdk)
        options = db.SaveLayoutOptions()
        options.write_context_info = False
        ly.write(gds, options)
        os.makedirs(os.path.join(w, "ng"))
        self.assertEqual(signoff.klayout_drc(gds, "t", w, pdk), {})
        self.assertEqual(signoff.magic_drc(gds, "t", w, pdk), {})
        spice = os.path.join(work, pdk + ".spice")
        self.assertTrue(signoff.klayout_lvs(gds, "t", spice, os.path.join(w, "kl"), pdk)[0])
        if HAVE_NETGEN:
            self.assertTrue(signoff.netgen_compare(gds, "t", spice, os.path.join(w, "ng"), pdk)[0])

    def test_tied_to_its_ring(self):
        pdks = ["sky130A"] + (["gf180mcuD"] if HAVE_GF else [])
        work = tempfile.mkdtemp(prefix="kt_source_drain_gui_")
        self.addCleanup(shutil.rmtree, work, ignore_errors=True)
        for pdk in pdks:
            fixture(work, pdk)
        out = os.path.join(work, "notes.json")
        env = klayout_env(work, SD_OUT=out, SD_DIR=work, SD_PDKS=",".join(pdks), PDK="sky130A")
        p = subprocess.run(["xvfb-run", "-a", "-s", "-screen 0 1600x1000x24", "klayout", "-nc", "-e", "-rm",
                            os.path.join(HERE, "source_drain_gui.py")],
                           env=env, capture_output=True, text=True, timeout=400)
        self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-1500:])
        with open(out) as f:
            notes = json.load(f)
        self.assertNotIn("error", notes, notes.get("error"))
        for pdk in pdks:
            with self.subTest(pdk):
                got, name = notes[pdk], KINDS[pdk]["x"] + "M2"
                for step in ("start", "undone"):        # X at the drain on the left, VSS at the source on the right
                    self.assertEqual((got[step]["ends"], got[step]["swapped"]), ({"X": [0], "VSS": [1]}, []), step)
                for step in ("tied", "again"):          # VSS through the ring, X on the right
                    self.assertEqual((got[step]["ends"], got[step]["swapped"]), ({"X": [1], "VSS": []}, [name]), step)
                self.assertEqual(len(got["shapes"]), 1)
                self.assertEqual((got["wire's net"], got["wire done"], got["wired"]["ends"]["X"]), ("X", True, []))
                self.assertTrue(got["routed"]["clean"], got["routed"]["text"])
                self.assertIn(name + " wired with source and drain swapped", got["routed"]["text"])
                self.assertEqual([got[s]["shorts"] for s in got if isinstance(got[s], dict)], [[]] * 6)
                self.signoff(work, pdk)


if __name__ == "__main__":
    unittest.main()
