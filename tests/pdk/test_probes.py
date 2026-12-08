"""Rule probes: every rule of the shared table with a probe kind passes the
PDK's KLayout DRC deck at its value and fails one grid step under it.
TestMagicProbes runs the same probes through Magic's drc(full) and pins
which rules Magic catches (docs/reference/rule-table.md, "Magic").

    python3 -m unittest tests.pdk.test_probes      (about a minute per PDK)
"""

import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "python"))

from klayout_tools import pdk as pdk_rules  # noqa: E402

try:
    import klayout.db  # noqa: F401
    HAVE_KLAYOUT = shutil.which("klayout") is not None
except ImportError:  # pragma: no cover
    HAVE_KLAYOUT = False
PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


def _have(pdk):
    return HAVE_KLAYOUT and os.path.isfile(os.path.join(PDK_ROOT, pdk, pdk_rules.get(pdk).drc_deck[0]))


class TestProbes(unittest.TestCase):
    def check(self, pdk):
        from klayout_tools.pdk import probe
        work = tempfile.mkdtemp(prefix="probe_")
        try:
            res = probe.probe(pdk, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        self.assertEqual(set(res), set(pdk_rules.get(pdk).probed()))
        bad = {k: v for k, v in res.items() if v[0] != "ok"}
        self.assertEqual(bad, {})

    @unittest.skipUnless(_have("sky130A"), "needs klayout and sky130A")
    def test_sky130A(self):
        self.check("sky130A")

    @unittest.skipUnless(_have("gf180mcuD"), "needs klayout and gf180mcuD")
    def test_gf180mcuD(self):
        self.check("gf180mcuD")


# Rules Magic does not catch one grid step under, and why (everything else probed must be "ok").
# masked: the pass probe already has a violation Magic reports under a combined message
# silent: Magic reads lone implant/marker shapes and bare cuts into other types or none, merges cut arrays,
#         or (gf180 M4.3) uses another value
MAGIC_MISSES = {
    "sky130A": {
        "masked": {"mcon_s", "via4_enc_lo", "via_enc"},
        "silent": {"cap2m_s", "capm_s", "hvi_s", "hvi_w", "hvntm_s", "hvntm_w", "hvtp_s", "licon", "licon_s",
                   "lvtn_s", "npc_s", "npc_w", "nsdm_s", "psdm_s", "rpm_s", "tap_s", "tap_w", "urpm_s"},
    },
    "gf180mcuD": {
        "masked": {"via1_s", "via2_s", "via3_s"},
        "silent": {"comp_s", "comp_w", "contact", "contact_s", "dualgate_s", "metal4_area", "nplus_s",
                   "nwell_s_diff", "pplus_s", "sab_s", "via1_s_array", "via2_s_array", "via3_s_array"},
    },
}


def _have_magic(pdk):
    return _have(pdk) and shutil.which("magic") is not None and os.path.isfile(
        os.path.join(PDK_ROOT, pdk, "libs.tech", "magic", pdk + ".magicrc"))


class TestMagicProbes(unittest.TestCase):
    def check(self, pdk):
        from klayout_tools.pdk import probe
        work = tempfile.mkdtemp(prefix="mprobe_")
        try:
            res = probe.probe_magic(pdk, work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        got = {st: {k for k, (s, _) in res.items() if s == st} for st in ("masked", "silent")}
        self.assertEqual(got, MAGIC_MISSES[pdk])

    @unittest.skipUnless(_have_magic("sky130A"), "needs klayout, Magic and sky130A")
    def test_sky130A(self):
        self.check("sky130A")

    @unittest.skipUnless(_have_magic("gf180mcuD"), "needs klayout, Magic and gf180mcuD")
    def test_gf180mcuD(self):
        self.check("gf180mcuD")


if __name__ == "__main__":
    unittest.main()
