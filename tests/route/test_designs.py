"""Click-and-route's exit test (roadmap Phase 5.3): the reference designs
routed from their placements by the engine alone, one connection at a time,
as clicks would: every flight line (``route.route_opens``), each guard ring
that is not a schematic device tied to the nearest piece of its net
(``Router.route_to``, as a click on the ring would), the ports labelled
(``route.label_ports``). No tracks, no hand-set landings: the placement comes
from each design's ``layout.py``, its script router switched off.

Each result must have no opens or shorts, be clean in the PDK's KLayout deck
and Magic, and match the schematic in KLayout LVS and netgen.

    python3 -m unittest tests.route.test_designs     (about three minutes)
"""

import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO

from klayout_tools.core import sidecar  # noqa: E402

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import check, importer  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
HAVE_GF = HAVE_MAGIC and os.path.isdir(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "magic"))
HAVE_NETGEN = shutil.which("netgen") is not None


def _module(design):
    sys.path.insert(0, os.path.join(REPO, "designs", "ota5t"))      # the LDO and buck import the OTA's scheme
    spec = importlib.util.spec_from_file_location("%s_layout" % design,
                                                  os.path.join(REPO, "designs", design, "layout.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def route_from_placement(design, pdk, gds):
    """``design`` placed by its layout.py and routed by ``route``; written to ``gds``. Returns
    (layout, cell, sidecar, [Route], failures)."""
    import klayout.db as db

    from klayout_tools import route
    from klayout_tools.schematic.terminals import Terminal
    mod = _module(design)
    cls = next(v for k, v in vars(mod).items() if isinstance(v, type) and k.endswith("Layout") and k != "Layout"
               and v.__module__ == mod.__name__) if design != "ota5t" else mod.Layout

    class Placed(cls):
        def route(self):
            pass

    lay = Placed(pdk).build(os.path.join(REPO, "designs", design, pdk, design + ".spice"))
    T = pdk_rules.get(pdk)
    done, failed = route.route_opens(lay.ly, lay.top, lay.sidecar, T)
    terms = route.net_terminals(lay.ly, lay.top, lay.sidecar, T)
    router = route.Router(lay.ly, lay.top, T)
    rings = list(lay.rings) + ([lay.res_ring] if hasattr(lay, "res_ring") else [])
    m1 = lay.P["layers"]["m1"]
    for net, outer, width in rings:
        at = db.DPoint(outer.center().x, outer.bottom + width / 2)
        try:
            done.append(router.route_to(Terminal("ring", net, m1, at, db.DBox(at, at)), terms[net], net,
                                        insert=True))
        except route.NoRoute as e:
            failed.append((net, str(e)))
    route.label_ports(router, terms, lay.PORTS)
    lay.ly.write(gds)
    importer.write_sidecar(lay.sidecar, sidecar.path(gds))
    return lay.ly, lay.top, lay.sidecar, done, failed


class _Routed:
    DESIGN = PDK = None
    NETS = None

    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("KMP_PDKS", cls.PDK)
        cls.work = tempfile.mkdtemp(prefix="route_%s_" % cls.DESIGN)
        cls.gds = os.path.join(cls.work, cls.DESIGN + ".gds")
        cls.spice = os.path.join(REPO, "designs", cls.DESIGN, cls.PDK, cls.DESIGN + ".spice")
        cls.ly, cls.top, cls.sidecar, cls.routes, cls.failed = route_from_placement(cls.DESIGN, cls.PDK, cls.gds)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def dir(self, name):
        d = os.path.join(self.work, name)
        os.makedirs(d, exist_ok=True)
        return d

    def test_routed(self):
        self.assertEqual(self.failed, [])
        self.assertTrue(self.routes)
        self.assertEqual([(r.net, r.violations) for r in self.routes if r.violations], [])

    def test_connectivity(self):
        r = check.check(self.ly, self.top, self.sidecar, pdk_rules.get(self.PDK))
        self.assertTrue(r.clean, r.summary())
        self.assertEqual(r.nets, self.NETS)

    def test_drc(self):
        from klayout_tools.verify import signoff as verify
        if self.PDK == "sky130A":
            kl = verify.klayout_drc(self.gds, self.DESIGN, self.dir("drc"))
        else:
            from tests.kmp import helper
            w = self.dir("drc")
            kl = helper("tests/parity/drc.py").run_klayout_drc(self.gds, self.DESIGN, os.path.join(w, "kl.lyrdb"),
                                                               os.path.join(w, "kl.log"), pdk=self.PDK)
        self.assertFalse(kl, kl)
        self.assertEqual(verify.magic_drc(self.gds, self.DESIGN, self.dir("mdrc"), pdk=self.PDK), {})

    def test_lvs_klayout(self):
        from klayout_tools.verify import signoff as verify
        ok, info = verify.klayout_lvs(self.gds, self.DESIGN, self.spice, self.dir("lvs"), pdk=self.PDK)
        self.assertTrue(ok, info["circuits"])

    @unittest.skipUnless(HAVE_NETGEN, "needs netgen")
    def test_lvs_netgen(self):
        from klayout_tools.verify import signoff as verify
        w = self.dir("mlvs")
        spice, _ = verify.extract(self.gds, self.DESIGN, w, pdk=self.PDK)
        out = os.path.join(w, "lvs.out")
        subprocess.run(["netgen", "-batch", "lvs", "%s %s" % (spice, self.DESIGN), "%s %s" % (self.spice, self.DESIGN),
                        os.path.join(PDK_ROOT, self.PDK, "libs.tech", "netgen", self.PDK + "_setup.tcl"), out],
                       capture_output=True, text=True, cwd=w, timeout=900)
        with open(out) as f:
            self.assertIn("Circuits match uniquely", f.read())


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestOtaSky130(_Routed, unittest.TestCase):
    DESIGN, PDK, NETS = "ota5t", "sky130A", 8


@unittest.skipUnless(HAVE_GF, "needs klayout, Magic and gf180mcuD")
class TestOtaGf180(_Routed, unittest.TestCase):
    DESIGN, PDK, NETS = "ota5t", "gf180mcuD", 8


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestLdoSky130(_Routed, unittest.TestCase):
    DESIGN, PDK, NETS = "ldo", "sky130A", 10


@unittest.skipUnless(HAVE_MAGIC, "needs klayout, Magic and sky130A")
class TestBuckSky130(_Routed, unittest.TestCase):
    DESIGN, PDK, NETS = "buck", "sky130A", 10


if __name__ == "__main__":
    unittest.main()
