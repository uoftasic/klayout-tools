"""Phase 0.9: does KLayout's net tracer work with each PDK's shipped tech file?

Traces every net of the routed 5T OTA from its top-metal track with the PDK's
own .lyt connectivity (KLayout's Tools > Trace Net), and checks the traced
metal against sdl's extraction: every net reached in full, nothing of another
net picked up. The tech files trace metal only (sky130A: licon joins poly and
li, not diff/tap; gf180mcuD: the contact joins Poly2 and Metal1, not COMP),
which is enough here because every OTA net is joined in metal. Net names
differ: sky130A's tracer takes Magic's device labels (S1, D0) for internal
nets; gf180mcuD cells have no labels.

    python3 -m unittest tests.schematic.test_net_tracer
"""

import os
import unittest

import klayout.db as db

from tests.power._util import REPO  # puts python/ on sys.path

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.schematic import check  # noqa: E402

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
LYT = {"sky130A": "sky130A/libs.tech/klayout/tech/sky130A.lyt",
       "gf180mcuD": "gf180mcuD/libs.tech/klayout/tech/gf180mcu.lyt"}


def trace_all(pdk):
    """{sdl net name: (tracer net name, {metal: coverage fraction}, {metal: um2 of other nets})}."""
    T = pdk_rules.get(pdk)
    tech_name = "net_tracer_test_" + pdk
    if not db.Technology.has_technology(tech_name):
        tech = db.Technology.create_technology(tech_name)
        tech.load(os.path.join(PDK_ROOT, LYT[pdk]))
        tech.name = tech_name
    ly = db.Layout()
    ly.read(os.path.join(REPO, "designs", "ota5t", pdk, "ota5t.gds"))
    top = ly.cell("ota5t")
    l2n, regions = check.extract(ly, top, T)
    metals = [m for m in T.conductors if m in regions and not regions[m].is_empty()
              and m not in ("sd", "tap", T.gate[1]) and not m.startswith("diff")]
    tm = metals[-1]
    starts = {}
    for poly in regions[tm].each():
        net = l2n.probe_net(regions[tm], poly.bbox().center())
        if net is not None:
            starts.setdefault(net.expanded_name(), (net, poly.bbox().center()))
    out = {}
    for name, (net, p) in starts.items():
        tr = db.NetTracer()
        tr.trace(tech_name, ly, top, p, ly.find_layer(*T.layer(tm)))
        # the tracer reports its derived layers (e.g. li = 67/20+67/5-...) under its own ids: map each to its metal
        by_id = {}
        for e in tr.each_element():
            by_id.setdefault(e.layer(), db.Region()).insert(e.shape().polygon.transformed(e.trans()))
        got = {m: db.Region() for m in metals}
        for r in by_id.values():
            best = max(metals, key=lambda m: (r & regions[m]).area())
            if (r & regions[best]).area() > 0.9 * r.merged().area():
                got[best] += r
        cov, leak = {}, {}
        for m in metals:
            have = got[m].merged()
            want = l2n.shapes_of_net(net, regions[m], True).merged()
            cov[m] = (want & have).area() / want.area() if want.area() else 1.0
            leak[m] = (have & (regions[m] - want)).area() * ly.dbu ** 2
        out[str(net.name or name)] = (tr.name(), cov, leak)
    return out


class _Tracer(unittest.TestCase):
    PDK = None

    def test_tracer_matches_sdl(self):
        res = trace_all(self.PDK)
        self.assertEqual(len(res), 8)
        for net, (_, cov, leak) in res.items():
            for m in cov:
                self.assertAlmostEqual(cov[m], 1.0, 6, "%s %s: tracer reached %.0f%%" % (net, m, 100 * cov[m]))
                self.assertEqual(leak[m], 0.0, "%s %s: tracer picked up other nets" % (net, m))


@unittest.skipUnless(os.path.isfile(os.path.join(PDK_ROOT, LYT["sky130A"])), "needs sky130A")
class TestSky130(_Tracer):
    PDK = "sky130A"


@unittest.skipUnless(os.path.isfile(os.path.join(PDK_ROOT, LYT["gf180mcuD"])), "needs gf180mcuD")
class TestGf180(_Tracer):
    PDK = "gf180mcuD"


del _Tracer


if __name__ == "__main__":
    unittest.main()
