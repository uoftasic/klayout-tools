"""Signoff results that must not read as clean when they are not (roadmap VER-7): netgen's property errors, a
KLayout DRC run that failed, outputs left from an earlier run, and work folders whose paths hold spaces.

    python3 -m unittest tests.lvs.test_signoff_results
"""

import os
import shutil
import stat
import tempfile
import unittest

from tests.power._util import HAVE_KLAYOUT, HAVE_MAGIC, PDK_ROOT, REPO, needs_klayout, needs_magic

from klayout_tools.verify import signoff

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")
HAVE_NETGEN = shutil.which("netgen") is not None and os.path.isdir(os.path.join(PDK_ROOT, "sky130A", "libs.tech",
                                                                                "netgen"))
HAVE_DECK = HAVE_KLAYOUT and shutil.which("klayout") is not None and os.path.isdir(
    os.path.join(PDK_ROOT, "sky130A", "libs.tech", "klayout"))

# The end of netgen's report (sky130A setup, iic-osic-tools 2026.08) for one device of W = 1 against a schematic of W = 2.
PROPERTY_ERRORS = """Cell pin lists are equivalent.
Device classes HW_FET and HW_FET are equivalent.

Final result: Circuits match uniquely.
Property errors were found.

The following cells had property errors:
 HW_FET
"""


class TestNetgenMatched(unittest.TestCase):
    def test_property_errors_are_not_a_match(self):
        self.assertFalse(signoff.netgen_matched(PROPERTY_ERRORS))
        self.assertTrue(signoff.netgen_matched("Device classes T and T are equivalent.\n\n"
                                               "Final result: Circuits match uniquely.\n"))
        self.assertFalse(signoff.netgen_matched("Netlists do not match.\n\nFinal result: Netlists do not match.\n"))
        self.assertFalse(signoff.netgen_matched("Circuits match uniquely.\n"))     # no final result

    def test_property_errors_in_a_subcell_are_not_a_match(self):
        # a resized device inside a placed cell: no "Property errors were found." line, only the cell list
        self.assertFalse(signoff.netgen_matched("Final result: Circuits match uniquely.\n.\n\n"
                                                "The following cells had property errors:\n my_inv\n"))


class TestTclWord(unittest.TestCase):
    def test_one_word(self):
        self.assertEqual(signoff.tcl_word("/a/dir with space/x.gds"), "{/a/dir with space/x.gds}")
        self.assertEqual(signoff.tcl_word("/w/$x [y]"), "{/w/$x [y]}")
        self.assertEqual(signoff.tcl_word("a}b{"), "a\\}b\\{")
        self.assertEqual(signoff.tcl_word("a\\b c"), "a\\\\b\\ c")
        self.assertEqual(signoff.tcl_word(""), "{}")

    def test_magic_scripts_take_the_quoted_values(self):
        text = signoff.MAGIC_DRC.format(gds=signoff.tcl_word("/p q/x.gds"), top=signoff.tcl_word("T"),
                                        out=signoff.tcl_word("/p q/o.txt"))
        self.assertIn("gds read {/p q/x.gds}\n", text)
        self.assertIn("set fh [open {/p q/o.txt} w]\n", text)
        self.assertIn('[string map {\\t { } \\n { }} $why]', text)


def _dirty_and_clean(path):
    """DIRTY: a met1 wire 0.1 um wide (m1.1); CLEAN: one 1 um wide."""
    import klayout.db as db
    ly = db.Layout()
    ly.dbu = 0.001
    m1 = ly.layer(68, 20)
    ly.create_cell("DIRTY").shapes(m1).insert(db.Box(0, 0, 100, 5000))
    ly.create_cell("CLEAN").shapes(m1).insert(db.Box(0, 0, 1000, 5000))
    ly.write(path)
    return path


@needs_klayout
class TestKlayoutDrcFailure(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_drc_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def test_a_killed_run_raises_and_the_old_report_is_gone(self):
        gds = _dirty_and_clean(os.path.join(self.work, "t.gds"))
        report = os.path.join(self.work, "klayout.lyrdb")
        with open(report, "w") as f:                     # a clean report from an earlier run
            f.write("<?xml version='1.0' encoding='utf-8'?>\n<report-database/>\n")
        bin_dir = os.path.join(self.work, "bin")
        os.makedirs(bin_dir)
        fake = os.path.join(bin_dir, "klayout")
        with open(fake, "w") as f:
            f.write("#!/bin/sh\nexit 137\n")
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        old = os.environ["PATH"]
        os.environ["PATH"] = bin_dir + os.pathsep + old
        try:
            with self.assertRaisesRegex(RuntimeError, "status 137"):
                signoff.klayout_drc(gds, "DIRTY", self.work)
        finally:
            os.environ["PATH"] = old
        self.assertFalse(os.path.exists(report))

    @unittest.skipUnless(HAVE_DECK, "needs the klayout binary and sky130A's KLayout deck")
    def test_clean_then_dirty_in_one_folder(self):
        gds = _dirty_and_clean(os.path.join(self.work, "t.gds"))
        self.assertEqual(signoff.klayout_drc(gds, "CLEAN", self.work), {})
        self.assertIn("m1.1", signoff.klayout_drc(gds, "DIRTY", self.work))
        with self.assertRaises(RuntimeError):            # an unreadable GDS after a clean run
            signoff.klayout_drc(os.path.join(self.work, "missing.gds"), "CLEAN", self.work)


@unittest.skipUnless(HAVE_NETGEN, "needs netgen and sky130A")
class TestNetgenProperties(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_netgen_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def lvs(self, w):
        spice = os.path.join(self.work, "ext.spice")
        with open(spice, "w") as f:
            f.write(".subckt HW_FET S D G B\nX0 D G S B sky130_fd_pr__nfet_01v8 w=%g l=0.15\n.ends\n" % w)
        return signoff.netgen_lvs(spice, "HW_FET", "sky130_fd_pr__nfet_01v8", 2.0, 0.15, self.work)

    def test_a_width_error_is_not_a_match(self):
        ok, text = self.lvs(2.0)
        self.assertTrue(ok, text[-500:])
        ok, text = self.lvs(1.0)
        self.assertIn("Property errors were found", text)
        self.assertFalse(ok)


@needs_magic
class TestPathsWithSpaces(unittest.TestCase):
    """Magic runs in a work folder, on a GDS, whose paths hold spaces."""

    def setUp(self):
        self.work = os.path.join(tempfile.mkdtemp(prefix="kt_spaces_"), "a dir with spaces")
        os.makedirs(self.work)
        self.addCleanup(shutil.rmtree, os.path.dirname(self.work), True)

    def test_magic_drc(self):
        gds = _dirty_and_clean(os.path.join(self.work, "t t.gds"))
        rules = signoff.magic_drc(gds, "DIRTY", self.work)
        self.assertTrue(rules)
        self.assertEqual(signoff.magic_drc(gds, "CLEAN", self.work), {})    # the DIRTY run's output is gone

    def test_extraction(self):
        gds = os.path.join(self.work, "ota 5t.gds")
        shutil.copy(OTA, gds)
        spice, devs = signoff.extract(gds, "ota5t", self.work)
        self.assertEqual(len(devs), 8)
        self.assertEqual(os.path.dirname(spice), self.work)
        spice_c = signoff.extract_c(gds, "ota5t", self.work)
        with open(spice_c) as f:
            self.assertIn("VSUBS", f.read())

    def test_extraction_leaves_no_stale_netlist(self):
        gds = os.path.join(self.work, "ota 5t.gds")
        shutil.copy(OTA, gds)
        with open(os.path.join(self.work, "nope.spice"), "w") as f:
            f.write(".subckt nope\n.ends\n")
        with self.assertRaises(RuntimeError):
            signoff.extract(gds, "nope", self.work)
        self.assertFalse(os.path.exists(os.path.join(self.work, "nope.spice")))

    def test_antenna(self):
        from klayout_tools.verify import antenna
        self.assertTrue(antenna.check(OTA, "ota5t", os.path.join(self.work, "ant run")).ok)

    def test_fill(self):
        import klayout.db as db
        from klayout_tools import pdk as P
        from klayout_tools.verify import fill
        T = P.get("sky130A")
        ly = db.Layout()
        ly.dbu = 0.001
        top = ly.create_cell("blk")
        top.shapes(ly.layer(*T.layer("met1"))).insert(db.DBox(20, 10, 45, 50))
        top.shapes(ly.layer(235, 4)).insert(db.DBox(0, 0, 60, 60))
        gds = os.path.join(self.work, "b l k.gds")
        ly.write(gds)
        run = os.path.join(self.work, "fill run")
        os.makedirs(run)
        stale = os.path.join(run, "fill_5_5.gds")
        open(stale, "w").close()
        result = fill.generate(gds, "blk", run, out=os.path.join(self.work, "f f.gds"))
        self.assertTrue(sum(result.shapes.values()) > 0, result.shapes)
        self.assertFalse(os.path.exists(stale))


if __name__ == "__main__":
    unittest.main()
