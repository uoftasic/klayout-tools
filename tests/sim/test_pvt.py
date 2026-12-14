"""The PVT grid for sweeps (roadmap SIM-7)."""

import os
import unittest

from tests.power._util import REPO

from klayout_tools.sim import pvt

DESIGNS = os.path.join(REPO, "designs")


class TestGrid(unittest.TestCase):
    def test_tags(self):
        self.assertEqual(pvt.Condition("ss", 1.62, -40).tag, "ss_v1620_t-40")
        self.assertEqual(pvt.Condition("tt", 3.3, 27).tag, "tt_v3300_t27")
        self.assertEqual(pvt.Condition("ff", 1.98, 27.5).tag, "ff_v1980_t27p5")

    def test_full_grid_extremes_first(self):
        g = pvt.grid("sky130A")
        self.assertEqual(len(g), 45)
        self.assertEqual(len({c.tag for c in g}), 45)
        self.assertEqual(g[0], pvt.Condition("ss", 1.62, 125))
        self.assertEqual(g[1], pvt.Condition("ff", 1.98, -40))
        self.assertEqual(g[-1], pvt.nominal("sky130A"))
        away = [(c.corner != "tt") + (c.vdd != 1.8) + (c.temp != 27) for c in g[2:]]
        self.assertEqual(away, sorted(away, reverse=True))
        self.assertEqual(sorted(g, key=lambda c: c.tag), sorted(pvt.grid("sky130A", order="grid"),
                                                                key=lambda c: c.tag))

    def test_subsets_and_errors(self):
        g = pvt.grid("gf180mcuD", corners=("tt", "ss"), temps=(27,))
        self.assertEqual([c.tag for c in g], ["ss_v2970_t27", "ss_v3630_t27", "tt_v2970_t27", "tt_v3630_t27",
                                              "ss_v3300_t27", "tt_v3300_t27"])
        with self.assertRaisesRegex(ValueError, "corner 'xx'"):
            pvt.grid("sky130A", corners=("xx",))
        with self.assertRaises(ValueError):
            pvt.grid("sky130A", order="random")

    def test_model_lines_per_pdk(self):
        self.assertEqual(pvt.Condition("tt", 1.8, 27).model_lines("sky130A", root="/p"),
                         [".lib /p/sky130A/libs.tech/ngspice/sky130.lib.spice tt"])
        lib = ".lib /p/gf180mcuD/libs.tech/ngspice/sm141064.ngspice "
        self.assertEqual(pvt.Condition("ss", 3.3, 27).model_lines("gf180mcuD", root="/p"),
                         [".include /p/gf180mcuD/libs.tech/ngspice/design.ngspice"]
                         + [lib + s for s in ("ss", "bjt_ss", "diode_ss", "res_typical", "mimcap_typical",
                                              "moscap_typical")])
        self.assertEqual(pvt.Condition("sf", 3.3, 27).model_lines("gf180mcuD", root="/p")[2:4],
                         [lib + "bjt_typical", lib + "diode_typical"])
        ihp = pvt.Condition("ff", 1.2, 27).model_lines("ihp-sg13g2", root="/p")
        self.assertEqual(ihp[0], ".control")
        self.assertEqual(ihp[1], "pre_osdi /p/ihp-sg13g2/libs.tech/ngspice/osdi/psp103.osdi")
        self.assertEqual(ihp[7], ".endc")
        self.assertIn(".lib /p/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib mos_ff", ihp)
        self.assertIn(".lib /p/ihp-sg13g2/libs.tech/ngspice/models/cornerDIO.lib dio_ff", ihp)
        self.assertIn(".lib /p/ihp-sg13g2/libs.tech/ngspice/models/cornerRES.lib res_typ", ihp)
        self.assertEqual(pvt.Condition("ss", 1.62, -40).spice("sky130A", root="/p")[1:],
                         [".temp -40", ".param vdd=1.62"])


class TestWithoutSupply(unittest.TestCase):
    def test_tag_and_grid(self):
        self.assertEqual(pvt.Condition("ss", None, 125).tag, "ss_t125")
        g = pvt.grid("sky130A", corners=("tt", "ss", "ff"), supplies=(None,), temps=(-40, 27, 125))
        self.assertEqual(len(g), 9)
        self.assertEqual(g[-1].tag, "tt_t27")
        self.assertTrue(all(c.vdd is None for c in g))
        self.assertNotIn(".param vdd", " ".join(pvt.Condition("tt", None, 27).spice("sky130A", root="/p")))

    def test_apply_leaves_the_supply(self):
        text = ".lib /x/sky130A/libs.tech/ngspice/sky130.lib.spice tt\nVDD vdd 0 1.8\n.end\n"
        out = pvt.apply(text, pvt.Condition("ss", None, 125), "sky130A")
        self.assertIn("VDD vdd 0 1.8\n", out)
        with self.assertRaisesRegex(ValueError, "no supply value"):
            pvt.apply(text, pvt.Condition("ss", None, 125), "sky130A", supply="VDD")


class TestRawFiles(unittest.TestCase):
    def test_rename_raw_in_control_blocks_only(self):
        text = ("* write tb.raw\n.control\nop\nwrite tb.raw\nset appendwrite\ntran 1n 10n\nWRITE tb.raw v(out)\n"
                "write 'out dir/tb.raw'\n.endc\nwrite tb.raw\n.end\n")
        out = pvt.rename_raw(text, "ss_t125")
        self.assertEqual(out.splitlines()[3], "write tb.ss_t125.raw")
        self.assertEqual(out.splitlines()[6], "WRITE tb.ss_t125.raw v(out)")
        self.assertEqual(out.splitlines()[7], "write 'out dir/tb.ss_t125.raw'")
        self.assertEqual(out.splitlines()[0], "* write tb.raw")
        self.assertEqual(out.splitlines()[9], "write tb.raw")             # outside a control block
        self.assertEqual(pvt.raw_files(out), ["tb.ss_t125.raw", "out dir/tb.ss_t125.raw"])


class TestApply(unittest.TestCase):
    def read(self, design, pdk):
        with open(os.path.join(DESIGNS, design, pdk, "tb_%s.spice" % design)) as f:
            return f.read()

    def test_reference_testbenches(self):
        for pdk, section, vdd in (("sky130A", "ss", 1.62), ("gf180mcuD", "ss", 2.97)):
            text = self.read("ota5t", pdk)
            out = pvt.apply(text, pvt.Condition("ss", vdd, 125), pdk, supply="VDD")
            lines = out.splitlines()
            lib = [ln for ln in lines if ln.lower().startswith(".lib")]
            self.assertEqual(len(lib), 1)
            self.assertTrue(lib[0].endswith(" " + section), lib)
            self.assertIn("VDD VDD 0 %g" % vdd, lines)
            self.assertEqual(lines.index(".temp 125") + 1, lines.index(".control"))
            self.assertEqual(len(lines), len(text.splitlines()) + 1)

    def test_temp_replaced_and_source_forms(self):
        text = (".lib /x/sky130A/libs.tech/ngspice/sky130.lib.spice tt\n.temp 27\n"
                "VDD vdd 0 DC 1.8 AC 1\nVA a 0 1.8\nVP p 0 PULSE(0 1.8 0 1n 1n 5n 10n)\n.end\n")
        c = pvt.Condition("ff", 1.98, -40)
        out = pvt.apply(text, c, "sky130A", supply="VDD")
        self.assertIn(".temp -40\n", out)
        self.assertEqual(out.count(".temp"), 1)
        self.assertIn("VDD vdd 0 DC 1.98 AC 1\n", out)
        self.assertIn("VA a 0 1.8\n", out)                    # other sources untouched
        self.assertIn("VA a 0 1.98", pvt.apply(text, c, "sky130A", supply="VA"))
        self.assertIn("VP p 0 DC 1.98 PULSE(", pvt.apply(text, c, "sky130A", supply="VP"))

    def test_every_family_line_follows_the_corner(self):
        """A gf180mcuD deck with several of its model libraries: each line gets its family's section; families
        the deck doesn't load are not added, and other lines of the same file are left alone."""
        lib = ".lib /x/gf180mcuD/libs.tech/ngspice/sm141064.ngspice "
        text = "\n".join([lib + "typical", lib + "diode_typical", lib + "res_typical", lib + "res_statistical",
                          "VDD vdd 0 3.3", ".end"]) + "\n"
        out = pvt.apply(text, pvt.Condition("ff", 3.63, 27), "gf180mcuD").splitlines()
        self.assertEqual(out[:4], [lib + "ff", lib + "diode_ff", lib + "res_typical", lib + "res_statistical"])
        self.assertEqual(sum(ln.startswith(".lib") for ln in out), 4)

    def test_ihp_grid_without_a_rule_table(self):
        self.assertTrue(pvt.Condition("ss", 1.2, 27).model_lines("ihp-sg13g2"))
        g = pvt.grid("ihp-sg13g2")
        self.assertEqual(len(g), 45)
        self.assertEqual(g[0], pvt.Condition("ss", 1.08, 125))
        self.assertEqual(g[-1], pvt.Condition("tt", 1.2, 27))
        with self.assertRaisesRegex(ValueError, "no PVT table for xx"):
            pvt.table("xx")
        with self.assertRaisesRegex(ValueError, "no model lines for xx"):
            pvt.Condition("tt", 1, 27).model_lines("xx")

    def test_errors(self):
        c = pvt.Condition("tt", 1.8, 27)
        with self.assertRaisesRegex(ValueError, "no .lib line"):
            pvt.apply("VDD a 0 1.8\n.end\n", c, "sky130A")
        with self.assertRaisesRegex(ValueError, "no voltage source VX"):
            pvt.apply(self.read("ota5t", "sky130A"), c, "sky130A", supply="VX")


# One FET, resistor, capacitor and diode (and ihp-sg13g2's HV FET and HBT) per PDK, as its xschem symbols netlist
# them: a corner whose model lines miss a device family fails in ngspice.
DEVICES = {
    "sky130A": ["XM1 d g 0 0 sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1 m=1",
                "XR1 d r 0 sky130_fd_pr__res_xhigh_po_0p35 L=10 mult=1 m=1",
                "XC1 r 0 sky130_fd_pr__cap_mim_m3_1 W=10 L=10 MF=1 m=1",
                "D1 0 r sky130_fd_pr__diode_pw2nd_05v5 area=1e12 perim=4e6"],
    "gf180mcuD": ["XM1 d g 0 0 nfet_03v3 L=0.28u W=1u nf=1 m=1",
                  "XR1 d r 0 ppolyf_u_1k r_width=1e-6 r_length=10e-6 m=1",
                  "XC1 r 0 cap_mim_2f0_m2m3_noshield c_width=10e-6 c_length=10e-6 m=1",
                  "D1 0 r diode_nd2ps_03v3 area=1e-12 pj=4e-6 m=1"],
    "ihp-sg13g2": ["XM1 d g 0 0 sg13_lv_nmos w=1u l=0.13u ng=1 m=1",
                   "XM2 d g 0 0 sg13_hv_nmos w=1u l=0.45u ng=1 m=1",
                   "XR1 d r 0 rppd w=0.5e-6 l=5e-6 m=1 b=0",
                   "XC1 r 0 cap_cmim w=5e-6 l=5e-6 m=1",
                   "XD1 0 r dantenna l=780n w=780n",
                   "XQ1 d g 0 0 npn13G2 Nx=1"],
}


class TestModelsInNgspice(unittest.TestCase):
    """Every PDK at every corner: the model lines load every device family, and the FET current orders
    ss < tt < ff."""

    def run_deck(self, pdk, corner, folder):
        import subprocess
        deck = ["* %s %s" % (pdk, corner)] + pvt.Condition(corner, 1.0, 27).model_lines(pdk) + [
            "V1 d 0 1", "V2 g 0 0.8"] + DEVICES[pdk] + [".control", "op", "print i(V1)", ".endc", ".end"]
        with open(os.path.join(folder, "t.spice"), "w") as f:
            f.write("\n".join(deck) + "\n")
        # HOME is the folder: no ~/.spiceinit, so the deck has to load everything itself
        r = subprocess.run(["ngspice", "-b", "t.spice"], cwd=folder, capture_output=True, text=True, timeout=600,
                           env={**os.environ, "HOME": folder, "SPICE_USERINIT_DIR": folder})
        out = r.stdout + r.stderr
        errors = [ln for ln in out.splitlines() if "rror" in ln]
        self.assertFalse(errors, "%s %s: %s" % (pdk, corner, errors[:3]))
        current = [ln for ln in out.splitlines() if ln.startswith("i(v1)")]
        self.assertTrue(current, "%s %s: no result\n%s" % (pdk, corner, out[-800:]))
        return -float(current[0].split("=")[1])

    def test_every_pdk_and_corner(self):
        import shutil
        import tempfile
        if not shutil.which("ngspice"):
            self.skipTest("ngspice not installed")
        for pdk in pvt.MODELS:
            if not os.path.isdir(os.path.join(pvt._pdk_root(), pdk)):
                self.skipTest("%s not installed" % pdk)
            i = {}
            for corner in pvt.CORNERS:
                with tempfile.TemporaryDirectory() as d:
                    i[corner] = self.run_deck(pdk, corner, d)
            self.assertLess(i["ss"], i["tt"], pdk)
            self.assertLess(i["tt"], i["ff"], pdk)


# A testbench as xschem netlists it with the contract's SIMCMD and SIMMODELS blocks: a sky130A inverter driven by
# a pulse, op and tran written to one raw file, two measurements.
TB_INV = """** sch_path: tb_inv.sch
.lib {root}/sky130A/libs.tech/ngspice/sky130.lib.spice tt
.temp 27
VDD vdd 0 1.8
VIN in 0 PULSE(0 1.8 1n 50p 50p 2n 4n)
XM1 out in 0 0 sky130_fd_pr__nfet_01v8 L=0.15 W=1 nf=1 m=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1 m=1
C1 out 0 5f
* kt-sim-config tb_inv.sim.json sha256=0
.control
save all
op
write tb_inv.raw
set appendwrite
tran 10p 6n
write tb_inv.raw
meas tran tpd_HL trig v(in) val=0.9 rise=1 targ v(out) val=0.9 fall=1
meas tran tpd_lh trig v(in) val=0.9 fall=1 targ v(out) val=0.9 rise=1
.endc
.end
"""

CONFIG = {"version": "0.8.0", "models": {"pdk": "sky130A", "corner": "tt"},
          "analyses": [{"type": "op"}, {"type": "tran", "step": "10p", "stop": "6n"}]}


class TestCommandLine(unittest.TestCase):
    def test_negative_values_after_their_option(self):
        """``--temps -40,27,125`` as pvt-results.md writes it: the value is not taken for an option."""
        import io
        from contextlib import redirect_stderr
        from unittest import mock
        seen = {}

        def fake(testbench, config, work, **kw):
            seen.update(kw)
            raise pvt.BatchError("stop")
        err = io.StringIO()
        with mock.patch.object(pvt, "run_batch", fake), redirect_stderr(err):
            code = pvt.main(["tb.spice", "--config", "c.json", "--temps", "-40,27,125", "--supply", "VDD",
                             "--supplies", "-1.8"])
        self.assertEqual(code, 2, err.getvalue())
        self.assertEqual(seen["temps"], [-40.0, 27.0, 125.0])
        self.assertEqual(seen["supplies"], [-1.8])
        with mock.patch.object(pvt, "run_batch", fake), redirect_stderr(io.StringIO()):
            pvt.main(["tb.spice", "--config=c.json", "--temps=-40"])
        self.assertEqual(seen["temps"], [-40.0])


class TestBatch(unittest.TestCase):
    """``python3 -m klayout_tools.sim.pvt`` on a sky130A testbench in ngspice: the results.json of the xschem
    contract (pvt-results.md), one raw file per condition, resume, and the exit codes."""

    def setUp(self):
        import json
        import shutil
        import tempfile
        if not shutil.which("ngspice"):
            self.skipTest("ngspice not installed")
        if not os.path.isdir(os.path.join(pvt._pdk_root(), "sky130A")):
            self.skipTest("sky130A not installed")
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.tb = os.path.join(self.dir, "tb_inv.spice")
        with open(self.tb, "w") as f:
            f.write(TB_INV.format(root=pvt._pdk_root()))
        self.cfg = os.path.join(self.dir, "tb_inv.sim.json")
        with open(self.cfg, "w") as f:
            json.dump(CONFIG, f)

    def schema_errors(self, doc):
        import json
        try:
            import jsonschema
        except ImportError:
            return []
        with open(os.path.join(REPO, "docs", "contracts", "xschem", "pvt-results.schema.json")) as f:
            v = jsonschema.Draft202012Validator(json.load(f))
        return [e.message for e in v.iter_errors(doc)]

    def test_grid_with_a_supply(self):
        import io
        import json
        from contextlib import redirect_stdout
        out = io.StringIO()
        with redirect_stdout(out):
            code = pvt.main([self.tb, "--config", self.cfg, "--corners", "tt,ss", "--supply", "VDD",
                             "--supplies", "1.62,1.8", "--temps", "27,125", "--parallel", "2"])
        self.assertEqual(code, 0, out.getvalue())
        path = out.getvalue().strip().splitlines()[-1]
        self.assertEqual(path, os.path.join(self.tb + ".kt", "pvt", "results.json"))
        with open(path) as f:
            doc = json.load(f)
        self.assertEqual(self.schema_errors(doc), [])
        from klayout_tools.schematic.listener import CONTRACT_VERSION
        self.assertEqual(doc["version"], CONTRACT_VERSION)
        self.assertEqual(doc["supply"], "VDD")
        self.assertEqual(doc["axes"], {"corner": ["tt", "ss"], "supply": [1.62, 1.8], "temperature": [27, 125]})
        self.assertEqual(doc["views"], {})
        conds = doc["conditions"]
        self.assertEqual(len(conds), 8)
        self.assertEqual(conds[0]["tag"], "ss_v1620_t125")
        self.assertEqual(conds[-1]["tag"], "tt_v1800_t27")
        folder = os.path.dirname(path)
        for c in conds:
            self.assertEqual(c["status"], "ok", c)
            self.assertEqual(sorted(c["results"]), ["tpd_hl", "tpd_lh"])
            self.assertEqual(c["raw"], "tb_inv.%s.raw" % c["tag"])
            self.assertTrue(os.path.isfile(os.path.join(folder, c["raw"])), c["raw"])
            self.assertTrue(os.path.isfile(os.path.join(folder, c["record"])))
            with open(os.path.join(folder, c["deck"])) as f:
                self.assertIn("VDD vdd 0 %g" % c["supply"], f.read())
        by = {c["tag"]: c["results"]["tpd_hl"] for c in conds}
        self.assertGreater(by["ss_v1620_t125"], by["tt_v1800_t27"])    # slow, low and hot is slower
        # a second run resumes every condition from its run record
        with redirect_stdout(io.StringIO()):
            self.assertEqual(pvt.main([self.tb, "--config", self.cfg, "--corners", "tt,ss", "--supply", "VDD",
                                       "--supplies", "1.62,1.8", "--temps", "27,125"]), 0)
        with open(path) as f:
            self.assertTrue(all(c["resumed"] for c in json.load(f)["conditions"]))

    def test_without_a_supply_and_without_measurements(self):
        import json
        with open(self.tb) as f:
            text = f.read()
        with open(self.tb, "w") as f:
            f.write("\n".join(ln for ln in text.splitlines() if not ln.startswith("meas")) + "\n")
        path, doc = pvt.run_batch(self.tb, self.cfg, work=os.path.join(self.dir, "w"), corners=["ff"],
                                  temps=[-40])
        self.assertEqual(self.schema_errors(doc), [])
        self.assertEqual(doc["supply"], None)
        self.assertEqual(doc["axes"]["supply"], [None])
        [c] = doc["conditions"]
        self.assertEqual((c["tag"], c["status"], c["results"], c["raw"]), ("ff_t-40", "ok", {}, "tb_inv.ff_t-40.raw"))
        with open(path) as f:
            self.assertEqual(json.load(f), doc)

    def test_nothing_ran(self):
        import io
        from contextlib import redirect_stderr
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(pvt.main([self.tb, "--config", self.cfg, "--supply", "VX", "--corners", "tt",
                                       "--temps", "27"]), 2)
            self.assertEqual(pvt.main([self.tb, "--config", self.cfg, "--supplies", "1.8"]), 2)
        self.assertIn("no voltage source VX", err.getvalue())
        self.assertFalse(os.path.exists(os.path.join(self.tb + ".kt", "pvt", "results.json")))

    def test_failed_measurement_is_left_out(self):
        """pvt-results.md: a measurement that failed is absent and the condition stays ok. The SIMCMD block puts
        each meas after its own analysis (sim-config.md, contract 0.9.0): ac, then tran."""
        with open(self.tb) as f:
            text = f.read()
        text = text.replace("tran 10p 6n\nwrite tb_inv.raw\n",
                            "ac dec 5 1k 1meg\nwrite tb_inv.raw\nmeas ac vout1k find vm(out) at=1k\n"
                            "tran 10p 6n\nwrite tb_inv.raw\n")
        text = text.replace(".endc", "meas tran never when v(out)=5 rise=1\n.endc")
        with open(self.tb, "w") as f:
            f.write(text)
        path, doc = pvt.run_batch(self.tb, self.cfg, work=os.path.join(self.dir, "w"), corners=["tt"], temps=[27])
        self.assertEqual(self.schema_errors(doc), [])
        [c] = doc["conditions"]
        self.assertEqual((c["status"], c["error"]), ("ok", None))
        self.assertEqual(sorted(c["results"]), ["tpd_hl", "tpd_lh", "vout1k"])
        from klayout_tools.sim import record
        r = record.read(os.path.join(os.path.dirname(path), c["deck"]))
        self.assertEqual(r["status"], "ok")
        self.assertTrue(any("never" in line for line in r["measure_errors"]), r["measure_errors"])
        with open(os.path.join(os.path.dirname(path), c["deck"])) as f:      # every write renamed, in order
            self.assertEqual(f.read().count("write tb_inv.tt_t27.raw"), 3)

    def test_a_failed_condition(self):
        from klayout_tools.sim import runner
        header, decks = pvt.write_decks(self.tb, self.cfg, self.dir, corners=["ss"], temps=[27])
        [(c, deck)] = decks
        entry = pvt.condition_entry(c, deck, runner.Outcome(deck, error="ngspice failed on it: Error: x"), self.dir)
        doc = dict(header, date="2026-12-07T18:00:00Z", conditions=[entry])
        self.assertEqual(self.schema_errors(doc), [])
        self.assertEqual((entry["status"], entry["error"], entry["results"], entry["raw"]),
                         ("failed", "ngspice failed on it: Error: x", {}, None))

    def test_raw_left_from_an_earlier_run_is_not_reported(self):
        from unittest import mock
        from klayout_tools.sim import runner
        work = os.path.join(self.dir, "w")
        _, decks = pvt.write_decks(self.tb, self.cfg, work, corners=["tt", "ss"], temps=[27])
        for _, deck in decks:                       # raw files of an earlier run of these conditions
            for p in pvt._raw_paths(deck):
                with open(p, "w") as f:
                    f.write("old")

        def ngspice_wrote_nothing(paths, before_run=None, **kw):
            for p in paths:
                before_run(p)
            return [runner.Outcome(p, error="ngspice failed") for p in paths]
        with mock.patch.object(runner, "run_many", ngspice_wrote_nothing):
            _, doc = pvt.run_batch(self.tb, self.cfg, work=work, corners=["tt", "ss"], temps=[27])
        self.assertEqual([c["raw"] for c in doc["conditions"]], [None, None])
        for _, deck in decks:
            self.assertEqual([p for p in pvt._raw_paths(deck) if os.path.exists(p)], [])

    def test_conditions_with_one_tag_are_refused(self):
        with self.assertRaisesRegex(pvt.BatchError, "share the tag tt_v1800_t27"):
            pvt.write_decks(self.tb, self.cfg, self.dir, corners=["tt"], supply="VDD", supplies=[1.8, 1.8004],
                            temps=[27])
        with self.assertRaisesRegex(pvt.BatchError, "share the tag tt_t27p0"):
            pvt.write_decks(self.tb, self.cfg, self.dir, corners=["tt"], temps=[27.03, 27.04])


class TestPowerStage(unittest.TestCase):
    def test_corner_and_temperature_on_both_pdks(self):
        try:
            from klayout_tools.sim import power_stage as ps
        except ImportError as e:
            self.skipTest("power_stage needs %s" % e.name)
        buck = os.path.join(DESIGNS, "buck", "sky130A", "buck.spice")
        st = ps.PowerStage("buck", buck, vin="VIN", gnd="PGND", sw="SW", hs="HSON", ls="LSON")
        text = ps.testbench(st, ps.Point(corner="ss", temp=125))
        self.assertIn("sky130.lib.spice ss\n", text)
        self.assertIn(".temp 125\n", text)
        self.assertNotIn(".temp", ps.testbench(st, ps.Point()))
        st.pdk = "gf180mcuD"
        text = ps.testbench(st, ps.Point(vin=3.3))
        self.assertIn("design.ngspice\n", text)
        self.assertIn("sm141064.ngspice typical\n", text)


if __name__ == "__main__":
    unittest.main()
