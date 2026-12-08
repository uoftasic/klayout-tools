"""The reference designs (designs/, roadmap §1i): schematics up to date, every
device mapped by sdl, and each testbench inside its expected range.

    python3 -m unittest discover -s tests/designs -t .     (about two minutes: six ngspice runs)
"""

import importlib.util
import os
import re
import shutil
import subprocess
import unittest

from tests.power._util import REPO

from klayout_tools.schematic import importer, netlist  # noqa: E402

DESIGNS = os.path.join(REPO, "designs")
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
PDKS = [p for p in ("sky130A", "gf180mcuD") if os.path.isdir(os.path.join(PDK_ROOT, p))]

# measured values (ngspice "name = value" lines) and the range each must fall in
EXPECT = {
    ("ota5t", "sky130A"): {"a0": (35, 41), "ugbw": (10e6, 20e6)},
    ("ota5t", "gf180mcuD"): {"a0": (40, 46), "ugbw": (7e6, 14e6)},
    ("ota5t_cc", "sky130A"): {"a0": (35, 43), "ugbw": (10e6, 20e6)},
    ("ota_miller", "sky130A"): {"a0": (70, 78), "ugbw": (7e6, 10e6), "phase_margin": (60, 72)},
    ("cdac6", "sky130A"): {"gain": (0.999, 1.001), "dnl": (0, 0.001), "inl": (0, 0.001)},
    # dead time 0.49 ns each way (Dec 8, 2026)
    ("twophase", "sky130A"): {"gap12": (0.35e-9, 0.7e-9), "gap21": (0.35e-9, 0.7e-9), "overlap": (0, 0.01)},
    ("bandgap", "sky130A"): {"vnom": (1.16, 1.22), "span": (0, 0.01),
                             "vsettled": (1.16, 1.22), "settled_span": (0, 0.001)},
    ("ldo", "sky130A"): {"vout_1m": (1.33, 1.37), "vout_10m": (1.33, 1.37), "load_reg_mv_per_ma": (0, 1.5),
                         "line_reg_mv_per_v": (-20, 20), "undershoot": (1.32, 1.37)},
    ("ldo", "gf180mcuD"): {"vout_1m": (2.37, 2.43), "vout_10m": (2.37, 2.43), "load_reg_mv_per_ma": (0, 1.5),
                           "line_reg_mv_per_v": (-10, 10), "undershoot": (2.36, 2.43)},
    ("buck", "sky130A"): {"vout_avg": (0.7, 0.85), "eff": (0.8, 0.95)},
    ("buck", "gf180mcuD"): {"vout_avg": (1.35, 1.6), "eff": (0.82, 0.95)},
}


def _build():
    spec = importlib.util.spec_from_file_location("designs_build", os.path.join(DESIGNS, "build.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def measure(design, pdk):
    folder = os.path.join(DESIGNS, design, pdk)
    out = subprocess.run(["ngspice", "-b", "tb_%s.spice" % design], capture_output=True, text=True,
                         cwd=folder, timeout=900).stdout
    return {k.lower(): float(v) for k, v in re.findall(r"^(\w+)\s*=\s*([-+\d.eE]+)", out, re.M)}


class TestDesigns(unittest.TestCase):
    def test_schematics_up_to_date(self):
        b = _build()
        for design in b.DESIGNS:
            for pdk in b.pdks(design):
                with open(os.path.join(DESIGNS, design, pdk, design + ".sch")) as f:
                    self.assertEqual(f.read(), b.schematic(design, pdk), "%s/%s: run designs/build.py" % (design, pdk))

    def test_sdl_maps_every_device(self):
        b = _build()
        for design in b.DESIGNS:
            for pdk in b.pdks(design):
                c = netlist.read_file(os.path.join(DESIGNS, design, pdk, design + ".spice"))
                c = c[design] if isinstance(c, dict) else c
                inst, unmapped = importer.plan(c, pdk)
                self.assertEqual(unmapped, [], "%s/%s" % (design, pdk))
                want = sum(d[6] if len(d) > 6 else 1 for d in b.DESIGNS[design]["devices"])
                self.assertEqual(len(inst), want, "%s/%s: one instance per device and copy (m)" % (design, pdk))

    @unittest.skipUnless(shutil.which("ngspice") and PDKS, "needs ngspice and a PDK")
    def test_testbenches(self):
        for (design, pdk), ranges in EXPECT.items():
            if pdk not in PDKS:
                continue
            with self.subTest(design=design, pdk=pdk):
                got = measure(design, pdk)
                for name, (lo, hi) in ranges.items():
                    self.assertIn(name, got, "%s/%s: no %s in the ngspice output" % (design, pdk, name))
                    self.assertTrue(lo <= got[name] <= hi, "%s/%s: %s = %g, want %g..%g"
                                    % (design, pdk, name, got[name], lo, hi))


if __name__ == "__main__":
    unittest.main()
