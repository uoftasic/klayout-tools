"""Devices added to an xschem sheet (``schematic.sheet``, GEN-3): the sheet's own text untouched, the new devices in
xschem's netlist on the nets asked for, nothing else in it changed; what would change it, or lose somebody's edits,
refused. A real xschem netlists; what a running one answers is played by the test (and checked against a real one
where there is a display).

    python3 -m unittest tests.schematic.test_sheet      (about 10 s)
"""

import glob
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.power._util import REPO
from tests.schematic.test_xprobe import _free_port

from klayout_tools.schematic import importer, sheet, xprobe, xschem  # noqa: E402

PDKS = {"sky130A": [sheet.Device("sky130_fd_pr__nfet_01v8", {"W": 12.55, "L": 4, "m": 24},
                                 ("VSS", "VDD", "VSS", "VSS")),
                    sheet.Device("sky130_fd_pr__pfet_g5v0d10v5", {"W": 9, "L": 0.5, "m": 2},
                                 ("VDD", "VSS", "VDD", "VDD")),
                    sheet.Device("sky130_fd_pr__cap_mim_m3_1", {"W": 10, "L": 12.5, "m": 6}, ("VDD", "VSS"))],
        "gf180mcuD": [sheet.Device("pfet_03v3", {"W": 12.55, "L": 4, "m": 24}, ("VDD", "VSS", "VDD", "VDD")),
                      sheet.Device("nfet_06v0", {"W": 5, "L": 4, "m": 3}, ("VSS", "VDD", "VSS", "VSS")),
                      sheet.Device("cap_mim_2f0fF", {"W": 10, "L": 12.5, "m": 6}, ("VDD", "VSS"))]}


def have(pdk):
    return shutil.which("xschem") is not None and os.path.isfile(xschem.xschemrc(pdk))


def read(path):
    with open(path, "rb") as f:
        return f.read()


class _Folder(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="kt_sheet_test_")
        self.addCleanup(shutil.rmtree, self.work, True)
        patch = mock.patch.dict(os.environ, KT_XSCHEM_PORT=str(_free_port()))      # nobody's xschem
        patch.start()
        self.addCleanup(patch.stop)

    def copy(self, design, pdk):
        folder = os.path.join(self.work, design + "_" + pdk)
        os.makedirs(folder)
        for f in glob.glob(os.path.join(REPO, "designs", design, pdk, "*.s[cy]*")):
            shutil.copy(f, folder)
        return folder


@unittest.skipUnless(have("sky130A"), "needs xschem and the sky130A xschemrc")
class TestAddition(_Folder):
    def test_added(self):
        """On a flat and on a hierarchical sheet (whose own symbols are next to it), on each PDK."""
        for design, cell in (("ota5t", "ota5t"), ("hier_inv", "top")):
            for pdk, devices in PDKS.items():
                if not have(pdk):
                    continue
                with self.subTest(design=design, pdk=pdk):
                    sch = os.path.join(self.copy(design, pdk), cell + ".sch")
                    was, files = read(sch), sorted(os.listdir(os.path.dirname(sch)))
                    before, _ = importer._read(sch, pdk, None, self.work)
                    a = sheet.Addition(sch, pdk, devices, title="Decoupling {capacitors}")
                    a.verify(os.path.join(self.work, "w"))
                    self.assertEqual(read(sch), was)                            # only looked so far
                    done = a.write(os.path.join(self.work, "w"))
                    self.assertFalse(done["reloaded"])
                    self.assertEqual(read(done["backup"]), was)
                    self.assertTrue(read(sch).startswith(was))                  # the sheet's own text as it was
                    self.assertEqual(sorted(os.listdir(os.path.dirname(sch))), files)
                    after, _ = importer._read(sch, pdk, None, self.work)
                    got = {d.name: d for d in after.devices}
                    self.assertEqual(set(got) - {d.name for d in before.devices}, set(a.names))
                    for d in before.devices:
                        self.assertEqual((got[d.name].nodes, got[d.name].params), (d.nodes, d.params))
                    for name, dev in zip(a.names, devices):
                        self.assertEqual(tuple(got[name].nodes), dev.nets)
                    # a second addition takes the next names and goes below the first
                    b = sheet.Addition(sch, pdk, devices[:1])
                    b.verify()
                    self.assertFalse(set(b.names) & set(a.names))
                    self.assertTrue(a.undo())
                    self.assertEqual(read(sch), was)

    def test_line_ends_and_odd_bytes_stay(self):
        """A sheet with Windows line ends, a byte that is no UTF-8 and no newline at its end keeps them."""
        sch = os.path.join(self.copy("ota5t", "sky130A"), "ota5t.sch")
        text = read(sch).rstrip(b"\n").replace(b"\n", b"\r\n") + b"\r\nT {caf\xe9} 0 -300 0 0 0.2 0.2 {}"
        with open(sch, "wb") as f:
            f.write(text)
        a = sheet.Addition(sch, "sky130A", PDKS["sky130A"][:1])
        a.verify()
        a.write(self.work)
        self.assertTrue(read(sch).startswith(text + b"\n"))

    def test_proof_refuses(self):
        """Whatever would make the new sheet more than the old one plus the devices is refused, the file untouched."""
        sch = os.path.join(self.copy("ota5t", "sky130A"), "ota5t.sch")
        was = read(sch)
        tail = was.decode()
        cases = {"another device": "C {sky130_fd_pr/cap_mim_m3_1.sym} 5000 5000 0 0 {name=C9\nmodel=cap_mim_m3_1\nW=5\n"
                                   "L=5\nMF=1\nspiceprefix=X\n}\n",
                 "a port": "C {iopin.sym} 5000 5000 0 0 {name=p99 lab=NEW}\n"}
        for what, more in cases.items():
            with self.subTest(what):
                a = sheet.Addition(sch, "sky130A", PDKS["sky130A"][:1])
                a.text += more
                with self.assertRaisesRegex(xschem.XschemError, "was not changed"):
                    a.verify()
                with self.assertRaises(RuntimeError):
                    a.write(self.work)
        for what, old, new in (("an old net renamed", "lab=TAIL}", "lab=T2}"), ("an old device resized", "W=4", "W=5")):
            with self.subTest(what):
                a = sheet.Addition(sch, "sky130A", PDKS["sky130A"][:1])
                self.assertIn(old, tail)
                a.text = a.text.replace(old, new, 1)
                with self.assertRaisesRegex(xschem.XschemError, "was not changed.*XM1 differently"):
                    a.verify()
        for what, old, new in (("the wrong net", "lab=VDD}", "lab=VBIAS}"), ("the wrong size", "W=12.55", "W=12.5"),
                               ("the wrong count", "mult=24", "mult=23")):
            with self.subTest(what):
                a = sheet.Addition(sch, "sky130A", PDKS["sky130A"][:1])
                added = a.text[len(tail):]
                self.assertIn(old, added)
                a.text = tail + added.replace(old, new)
                with self.assertRaisesRegex(xschem.XschemError, "was not changed.*XMdecap1"):
                    a.verify()
        self.assertEqual(read(sch), was)

    def test_changed_meanwhile(self):
        sch = os.path.join(self.copy("ota5t", "sky130A"), "ota5t.sch")
        a = sheet.Addition(sch, "sky130A", PDKS["sky130A"][:1])
        a.verify()
        with open(sch, "a") as f:
            f.write("T {mine} 0 0 0 0 0.2 0.2 {}\n")
        mine = read(sch)
        with self.assertRaisesRegex(xschem.XschemError, "changed in the meantime"):
            a.write(self.work)
        self.assertEqual(read(sch), mine)

    def test_no_symbol(self):
        with self.assertRaisesRegex(LookupError, "nfet_99v9"):
            sheet.symbol("sky130A", "sky130_fd_pr__nfet_99v9")


class TestOpenInXschem(unittest.TestCase):
    """What a running xschem says decides whether the file may be written."""
    SCH = "/work/amp.sch"

    def ask(self, answer):
        with mock.patch.object(xprobe, "send", return_value=answer):
            return sheet.open_in_xschem(self.SCH)

    def test_answers(self):
        tab = "\r\n.drw {%s}"
        self.assertTrue(self.ask("/work/amp.sch\n0\n" + tab % "/work/amp.sch"))
        self.assertTrue(self.ask("0/work/amp.sch\r\n0\r\n"))                        # a stray character in front
        self.assertFalse(self.ask("/work/other.sch\n1\n" + tab % "/work/other.sch"))
        self.assertFalse(self.ask("\n0\n"))
        for answer, why in (("/work/amp.sch\n1\n", "unsaved changes"),
                            ("/work/amp.sch", "unsaved changes"),                   # not said: not assumed
                            ("/work/inv.sch\n0\n#up\t/work/amp.sch\n", "inside amp.sch"),
                            ("/work/b.sch\n0\n" + tab % "/work/b.sch" + "\r\n.x1.drw {/work/amp.sch}", "another tab"),
                            ("/work/b.sch\n0\n.x1.drw /work/amp.sch", "another tab")):
            with self.subTest(why), self.assertRaisesRegex(xschem.XschemError, why):
                self.ask(answer)
        with mock.patch.object(xprobe, "send", side_effect=OSError):
            self.assertFalse(sheet.open_in_xschem(self.SCH))


if __name__ == "__main__":
    unittest.main()
