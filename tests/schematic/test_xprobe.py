"""Cross-probing to xschem (roadmap SCH-1, ``schematic.xprobe``): a real xschem, under Xvfb, listening on a free
port with the 5T OTA's schematic open; the layout's device and net names are found there. Also the net a wire of
the routed OTA carries (``route.nets.nets_at_point``), which the GUI action sends.

    python3 -m unittest tests.schematic.test_xprobe
"""

import os
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from tests.power._util import REPO

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")
RC = os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A", "libs.tech", "xschem", "xschemrc")


def _free_port():
    s = socket.socket()
    s.bind(("localhost", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class TestNames(unittest.TestCase):
    def test_candidates(self):
        from klayout_tools.schematic import xprobe
        self.assertEqual(xprobe.candidates("XM1"), ["XM1", "M1"])
        self.assertEqual(xprobe.candidates("x2/XM1"), ["x2"])
        self.assertEqual(xprobe.candidates("XMP#3"), ["XMP", "MP"])
        self.assertEqual(xprobe.candidates("R1"), ["R1"])

    def test_no_xschem(self):
        from klayout_tools.schematic import xprobe
        with self.assertRaisesRegex(xprobe.XschemUnavailable, "xschem_listen_port"):
            xprobe.show_net("VOUT", _free_port())


@unittest.skipUnless(shutil.which("xschem") and shutil.which("xvfb-run") and os.path.isfile(RC),
                     "needs xschem, xvfb-run and the sky130A xschemrc")
class TestXschem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from klayout_tools.schematic import xprobe
        cls.work = tempfile.mkdtemp(prefix="kt_xprobe_")
        shutil.copy(os.path.join(OTA, "ota5t.sch"), cls.work)
        cls.port = _free_port()
        # its own process group, so that tearDown stops this xschem and nothing else
        cls.proc = subprocess.Popen(["xvfb-run", "-a", "xschem", "--rcfile", RC, "--tcl",
                                     "set xschem_listen_port %d" % cls.port, "ota5t.sch"],
                                    cwd=cls.work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    start_new_session=True)
        deadline = time.monotonic() + 30
        while True:
            try:
                if xprobe.send("xschem get current_name", cls.port) == "ota5t.sch":
                    break
            except OSError:
                pass
            if time.monotonic() > deadline:
                raise RuntimeError("xschem did not start listening")
            time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        os.killpg(cls.proc.pid, signal.SIGTERM)
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.work, ignore_errors=True)

    def test_device(self):
        from klayout_tools.schematic import xprobe
        self.assertTrue(xprobe.show_instance("XM1", self.port))
        self.assertEqual(xprobe.send("xschem selected_set", self.port), "{M1}")
        self.assertFalse(xprobe.show_instance("XM9", self.port))

    def test_net(self):
        from klayout_tools.schematic import xprobe
        self.assertTrue(xprobe.show_net("VOUT", self.port))
        self.assertFalse(xprobe.show_net("NO_SUCH_NET", self.port))

    def test_sheet_written(self):
        """Devices added to the sheet xschem shows (``schematic.sheet``, GEN-3): it reloads the sheet; with unsaved
        changes there the file is left alone, as it is while another tab is in front."""
        from klayout_tools.schematic import sheet, xprobe, xschem
        sch = os.path.join(self.work, "ota5t.sch")
        with open(sch) as f:
            was = f.read()

        def ask(command):
            return xprobe.send(command, self.port)

        def add():
            a = sheet.Addition(sch, "sky130A", [sheet.Device("sky130_fd_pr__cap_mim_m3_1", {"W": 10, "L": 10, "m": 2},
                                                             ("VDD", "VSS"))])
            a.verify()
            return a
        with mock.patch.dict(os.environ, KT_XSCHEM_PORT=str(self.port)):
            n = int(ask("xschem get instances"))
            a = add()
            self.assertTrue(a.write(os.path.join(self.work, "w"))["reloaded"])
            self.assertEqual((int(ask("xschem get instances")), ask("xschem get modified")), (n + 3, "0"))
            self.assertTrue(a.undo())
            self.assertEqual(int(ask("xschem get instances")), n)
            a = add()
            other = os.path.join(self.work, "other.sch")
            shutil.copy(sch, other)
            ask("xschem load_new_window %s" % other)
            with self.assertRaisesRegex(xschem.XschemError, "another tab"):
                a.write(self.work)
            ask("xschem new_schematic switch .drw")
            ask("xschem unselect_all")
            ask("xschem select instance M1")
            ask("xschem delete")
            with self.assertRaisesRegex(xschem.XschemError, "unsaved changes"):
                a.write(self.work)
            ask("xschem undo")
            ask("xschem reload")
        with open(sch) as f:
            self.assertEqual(f.read(), was)


class TestNetOfAWire(unittest.TestCase):
    def test_routed_ota(self):
        import klayout.db as db
        from klayout_tools import pdk as pdk_rules
        from klayout_tools.route import nets
        from klayout_tools.schematic import check, importer
        from klayout_tools.schematic.terminals import inside_point
        gds = os.path.join(OTA, "ota5t.gds")
        ly = db.Layout()
        ly.read(gds)
        top = ly.cell("ota5t")
        sc = importer.read_sidecar(gds + ".kt.json")
        T = pdk_rules.get("sky130A")
        label = next(t for t in check.port_terminals(ly, top, {"VOUT"}, T))
        li = ly.find_layer(*T.layer(label.layer))
        wire = next(s for s in top.shapes(li).each() if not s.is_text() and s.polygon.inside(
            db.Point.from_dpoint(label.at * (1 / ly.dbu))))
        self.assertEqual(nets.nets_at_point(ly, top, sc, T, label.layer, inside_point(wire.polygon, ly.dbu)),
                         ["VOUT"])


if __name__ == "__main__":
    unittest.main()
