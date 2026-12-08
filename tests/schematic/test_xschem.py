"""Importing the xschem schematic (.sch) itself (SDL_HIERARCHY_PLAN.md step 1):
xschem netlists it in batch, and the import, the link and the ECO work on the
.sch as they do on its netlist.

* every reference design's .sch gives the devices and nets of its committed
  .spice (5T OTA on both PDKs, LDO, buck);
* a schematic with a missing symbol is refused with xschem's message, not
  imported without the device;
* a layout imported from a .sch records the .sch as its schematic, keeps the
  netlist in <layout>.kt/, notices when the .sch changes (``stale``) and
  takes the change with "Update from schematic".

    python3 -m unittest tests.schematic.test_xschem      (about 20 s)
"""

import os
import shutil
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools.schematic import importer, xschem  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_XSCHEM = shutil.which("xschem") is not None
DESIGNS = [("ota5t", "sky130A"), ("ota5t", "gf180mcuD"), ("ldo", "sky130A"), ("buck", "sky130A")]


def _rc(pdk):
    return os.path.isfile(xschem.xschemrc(pdk))


@unittest.skipUnless(HAVE_XSCHEM and _rc("sky130A"), "needs xschem and the sky130A xschemrc")
class TestNetlisting(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="sdl_xs_")

    def tearDown(self):
        shutil.rmtree(self.work, ignore_errors=True)

    def test_reference_designs(self):
        """Each design's .sch, netlisted here, plans to the devices, parameters and nets its .spice does."""
        done = 0
        for design, pdk in DESIGNS:
            if not _rc(pdk):
                continue
            folder = os.path.join(REPO, "designs", design, pdk)
            from_sch, _ = importer._read(os.path.join(folder, design + ".sch"), pdk, None,
                                         os.path.join(self.work, design + "_" + pdk))
            from_spice, _ = importer._read(os.path.join(folder, design + ".spice"), pdk, None, None)
            a, ua = importer.plan(from_sch, pdk)
            b, ub = importer.plan(from_spice, pdk)
            self.assertEqual(a, b, "%s %s" % (design, pdk))
            self.assertEqual(ua, ub)
            self.assertEqual(from_sch.ports, from_spice.ports)
            done += 1
        self.assertGreaterEqual(done, 3)

    def test_missing_symbol(self):
        """xschem writes a netlist without a device whose symbol is missing; that netlist is refused."""
        src = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.sch")
        bad = os.path.join(self.work, "bad.sch")
        with open(src) as f:
            text = f.read()
        with open(bad, "w") as f:
            f.write(text.replace("{sky130_fd_pr/nfet_01v8.sym}", "{no_such_symbol.sym}", 1))
        with self.assertRaises(xschem.XschemError) as cm:
            xschem.netlist(bad, "sky130A", os.path.join(self.work, "out"))
        self.assertIn("no_such_symbol.sym", str(cm.exception))

    def test_not_a_schematic(self):
        with self.assertRaises(xschem.XschemError):
            xschem.netlist(os.path.join(self.work, "nothing.sch"), "sky130A", self.work)


@unittest.skipUnless(HAVE_XSCHEM and HAVE_MAGIC and _rc("sky130A"), "needs xschem, klayout, Magic and sky130A")
class TestSessionFromSch(unittest.TestCase):
    """The OTA imported from its .sch into a saved layout, the .sch edited, the layout updated."""

    def test_import_stale_update(self):
        import klayout.db as db
        import klayout_magic_pcells as kmp

        from klayout_tools.schematic.session import Session
        os.environ.setdefault("KMP_PDKS", "sky130A")
        self.assertIsNotNone(kmp.register("sky130A"))
        work = tempfile.mkdtemp(prefix="sdl_xs_")
        try:
            sch = os.path.join(work, "ota5t.sch")
            shutil.copy(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.sch"), sch)
            gds = os.path.join(work, "ota5t.gds")
            ly = db.Layout()
            ly.dbu = 0.001
            top = ly.create_cell("ota5t")
            s = Session()
            rep = s.import_netlist(ly, top, sch, path=gds, pdk="sky130A")
            self.assertEqual(sorted(rep["added"]), ["XM1", "XM2", "XM3", "XM4", "XM5"])
            self.assertEqual(rep["unmapped"], [])
            self.assertTrue(os.path.isfile(os.path.join(sidecar.work_dir(gds), "ota5t.spice")))     # the netlist's place
            sc = importer.read_sidecar(sidecar.path(gds))
            self.assertEqual(sc["source"]["path"], os.path.abspath(sch))
            self.assertEqual(sidecar.read(sidecar.path(gds))["source"]["path"], "ota5t.sch")    # relative on disk
            self.assertIn("netlist_sha256", sc["source"])
            self.assertEqual(s.schematic(ly, gds), sch)
            self.assertFalse(s.stale(ly, gds))
            self.assertTrue(s.check(ly, top, gds).opens)                  # parked, nothing routed yet
            # the tail transistor's W changed in the schematic
            with open(sch) as f:
                text = f.read()
            i = text.index("name=M5")
            j = text.index("W=4", i)
            with open(sch, "w") as f:
                f.write(text[:j] + "W=6" + text[j + 3:])
            self.assertTrue(s.stale(ly, gds))
            rep = s.update(ly, top, path=gds)                             # the linked .sch, netlisted again
            self.assertEqual(list(rep["changed_params"]), ["XM5"])
            self.assertEqual(rep["added"], [])
            self.assertFalse(s.stale(ly, gds))
        finally:
            shutil.rmtree(work, ignore_errors=True)


class TestDamaged(unittest.TestCase):
    """A symbol file's text pasted into an instance's name (the Miller OTA after a symbol did not show in xschem)
    is refused with the instance and the name it had, before xschem makes a voltage source of it."""

    def test_pasted_symbol(self):
        work = tempfile.mkdtemp(prefix="sdl_dmg_")
        try:
            src = os.path.join(REPO, "designs", "ota_miller", "sky130A")
            for f in ("miller_input.sym", "miller_output.sym"):
                shutil.copy(os.path.join(src, f), work)
            with open(os.path.join(src, "ota_miller.sch")) as f:
                text = f.read()
            self.assertEqual(xschem.damaged(os.path.join(src, "ota_miller.sch")), [])
            with open(os.path.join(src, "miller_input.sym")) as f:
                sym = f.read().replace("{", "\\{").replace("}", "\\}")
            sch = os.path.join(work, "ota_miller.sch")
            with open(sch, "w") as f:
                f.write(text.replace("{name=xinput}", "{name=v " + sym + "xinput}"))
            self.assertEqual(xschem.damaged(sch), [("miller_input.sym", 0.0, 0.0, "xinput")])
            # Place again reads the symbol positions: refused there too, not "left in place"
            with self.assertRaisesRegex(xschem.XschemError, "name=xinput"):
                xschem.schematic_positions(sch)
            self.assertIn("xinput", xschem.schematic_positions(os.path.join(src, "ota_miller.sch")))
            if HAVE_XSCHEM and _rc("sky130A"):
                with self.assertRaises(xschem.XschemError) as cm:
                    xschem.netlist(sch, "sky130A", work)
                self.assertIn("name=xinput", str(cm.exception))
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
