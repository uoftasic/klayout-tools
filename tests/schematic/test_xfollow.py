"""Following xschem's selection in the layout (roadmap SCH-1, ``schematic.xfollow``): the answer parsed, xschem's
names mapped onto a linked layout's, and the query against a real xschem under Xvfb with the 5T OTA open.

    python3 -m unittest tests.schematic.test_xfollow
"""

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from tests.power._util import REPO
from tests.schematic.test_xprobe import RC, _free_port

from klayout_tools.schematic import xfollow, xprobe

OTA = os.path.join(REPO, "designs", "ota5t", "sky130A")


def _ota_sidecar():
    with open(os.path.join(OTA, "ota5t.gds.kt.json")) as f:
        return json.load(f)


class TestParse(unittest.TestCase):
    def test_answer(self):
        sel = xfollow.parse(".\r\n#h\tVOUT,N1\r\nl2\tVINP\r\nM3")
        self.assertEqual(sel, xfollow.Selection((), (("M3", ""), ("l2", "VINP")), ("VOUT", "N1")))
        self.assertEqual(xfollow.parse("0.x1.xota.\n#h\t").path, ("x1", "xota"))      # a stray character first
        self.assertTrue(xfollow.parse(".\n#h\t").empty)


class TestTargets(unittest.TestCase):
    def setUp(self):
        self.sc = _ota_sidecar()
        self.inst, self.nets = self.sc["instances"], xfollow.schematic_nets(self.sc)

    def targets(self, path=(), instances=(), hilights=()):
        return xfollow.targets(xfollow.Selection(path, tuple(instances), tuple(hilights)), self.inst, self.nets)

    def test_devices(self):
        self.assertEqual(self.targets(instances=[("M1", ""), ("M3", "")]), ("devices", ["XM1", "XM3"]))
        self.assertEqual(self.targets(instances=[("M9", "")]), (None, "M9 not in the layout"))

    def test_copies_and_arrays(self):
        inst = {"XMP#1": {}, "XMP#2": {}, "CC1": {"devices": {"A": "XMN"}}}
        sel = xfollow.Selection((), (("MP", ""), ("MN", "")))
        self.assertEqual(xfollow.targets(sel, inst), ("devices", ["XMP#1", "XMP#2", "CC1"]))

    def test_inside_a_block(self):
        inst = {"x1": {"kind": "block"}, "x1/XM2": {}}
        self.assertEqual(xfollow.targets(xfollow.Selection(("x1",), (("M2", ""),)), inst), ("devices", ["x1/XM2"]))
        self.assertEqual(xfollow.targets(xfollow.Selection(("x1",), (("M7", ""),)), inst), ("devices", ["x1"]))

    def test_nets(self):
        self.assertEqual(self.targets(instances=[("M1", ""), ("l2", "VINP")]), ("net", "VINP"))   # a label wins
        self.assertEqual(self.targets(hilights=["VDD", "VOUT"]), ("net", "VOUT"))                  # the latest
        self.assertEqual(self.targets(), (None, "nothing selected in xschem"))
        self.assertIn("VOUT", self.nets)


class TestNoXschem(unittest.TestCase):
    def test_unavailable(self):
        with self.assertRaises(xprobe.XschemUnavailable):
            xfollow.poll(_free_port())


@unittest.skipUnless(shutil.which("xschem") and shutil.which("xvfb-run") and os.path.isfile(RC),
                     "needs xschem, xvfb-run and the sky130A xschemrc")
class TestXschem(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="kt_xfollow_")
        shutil.copy(os.path.join(OTA, "ota5t.sch"), cls.work)
        cls.port = _free_port()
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
        cls.sc = _ota_sidecar()

    @classmethod
    def tearDownClass(cls):
        os.killpg(cls.proc.pid, signal.SIGTERM)
        cls.proc.wait(timeout=10)
        shutil.rmtree(cls.work, ignore_errors=True)

    def send(self, command):
        return xprobe.send(command, self.port)

    def follow(self):
        sel = xfollow.poll(self.port, timeout=2.0)
        return sel, xfollow.targets(sel, self.sc["instances"], xfollow.schematic_nets(self.sc))

    def setUp(self):
        self.send("xschem unselect_all")
        self.send("xschem unhilight_all")

    def test_selected_devices(self):
        self.send("xschem select instance M3")
        self.send("xschem select instance M4")
        sel, got = self.follow()
        self.assertEqual(sel.path, ())
        self.assertEqual(got, ("devices", ["XM3", "XM4"]))

    def test_selected_label(self):
        label = next(n for n in self.send("xschem instance_list").replace("\r", "").split("\n")
                     if n.split()[1:2] == ["{lab_pin.sym}"]).split()[0].strip("{}")
        net = self.send("xschem getprop instance %s lab" % label)
        self.send("xschem select instance %s" % label)
        self.assertEqual(self.follow()[1], ("net", net))

    def test_highlighted_net(self):
        self.send("xschem hilight_netname TAIL")
        self.assertEqual(self.follow()[1], ("net", "TAIL"))

    def test_nothing(self):
        sel, got = self.follow()
        self.assertTrue(sel.empty)
        self.assertEqual(got[0], None)

    def test_a_poll_is_quick(self):
        t0 = time.monotonic()
        for _ in range(10):
            xfollow.poll(self.port)
        self.assertLess((time.monotonic() - t0) / 10, 0.1)


if __name__ == "__main__":
    unittest.main()
