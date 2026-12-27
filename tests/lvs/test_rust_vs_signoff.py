"""The experimental Rust checks (verify.rust) against Magic DRC and netgen LVS on every reference design.

Every committed signoff receipt (designs/<design>/<pdk>/<layout>.signoff.json) records Magic DRC clean and LVS matched
(netgen, or the KLayout deck alone for ota5t_cc, whose dummy devices only that deck drops). RustDRC must agree: clean on every layout. RustDRC must also find the seeded errors Magic finds, under the
same rule. RustLVS agrees with netgen on three designs; KNOWN_LVS lists each design's verdict and why the others differ,
so a change in either direction (a design that starts to match, or a new kind of failure) fails here until the table is
updated.

Skips without rustdrc and rustlvs (``scripts/install.sh --with-rust``; ``RUSTEDA_BIN`` for scripts/test_in_docker.sh).

    python3 -m unittest tests.lvs.test_rust_vs_signoff
"""

import glob
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from klayout_tools.verify import rust

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RECEIPTS = sorted(glob.glob(os.path.join(REPO, "designs", "*", "*", "*.signoff.json")))


def _have_rust():
    try:
        rust.executable("drc")
        rust.executable("lvs")
        return True
    except ValueError:
        return False


HAVE_RUST = _have_rust()

# RustLVS against the netlist netgen matches, as of RustEDA a8486dd (RustLVS 54e2948), through verify.rust, which
# gives it W and L with units and per finger (rust.reference_netlist): "pass", "fail" (a mismatch it reports) or
# "unverified" (it cannot read the reference). Where it does not match, the cause is on RustLVS's side:
KNOWN_LVS = {
    "bandgap/sky130A": "unverified",   # no model for sky130_fd_pr__res_xhigh_po_0p35
    "buck/gf180mcuD": "fail",          # each nfet's body is a net of its own (no substrate connection)
    "buck/sky130A": "pass",
    "buck_ctrl/sky130A": "fail",       # no black box: it extracts the hardened pwm_dt macro's transistors
    "buck_hw/sky130A": "fail",         # SW and PGND extracted as one net through the HW_FET waffle
    "cdac6/sky130A": "fail",           # the MIM capacitors are not extracted; their plates become one net
    "ldo/gf180mcuD": "unverified",     # no model for ppolyf_u_1k
    "ldo/sky130A": "unverified",       # no model for sky130_fd_pr__res_xhigh_po_0p35
    "mixed_top/sky130A": "fail",       # no black box: it extracts the hardened thermometer macro's transistors
    "ota5t/gf180mcuD": "fail",         # each nfet's body is a net of its own
    "ota5t/sky130A": "pass",
    "ota5t_cc/sky130A": "fail",        # keeps the dummy devices (netgen is not run on it either; the KLayout deck drops them)
    "ota_miller/sky130A": "fail",      # the MIM compensation capacitor is not extracted; VX and VOUT become one net
    "twophase/sky130A": "pass",        # standard cells from the PDK's CDL (--cell-cdl)
}

# seeded errors next to the 5T OTA (sky130A): (layer, datatype) and boxes in um, and the rule both engines name.
# Magic writes "met1.2" where RustDRC and the KLayout deck write "m1.2".
SEEDED = {
    "met1 spacing": ([((68, 20), (0, 0, 1, 1)), ((68, 20), (1.07, 0, 2.07, 1))], "met1.2"),
    "met1 width": ([((68, 20), (0, 0, 0.10, 2))], "met1.1"),
    "li spacing": ([((67, 20), (0, 0, 1, 1)), ((67, 20), (1.1, 0, 2.1, 1))], "li.3"),
    "poly width": ([((66, 20), (0, 0, 0.10, 2))], "poly.1a"),
    "met2 spacing": ([((69, 20), (0, 0, 1, 1)), ((69, 20), (1.1, 0, 2.1, 1))], "met2.2"),
    "nwell width": ([((64, 20), (0, 0, 0.5, 3))], "nwell.1"),
}


def _magic_name(rule):
    return "met" + rule[1:] if rule[:1] == "m" and rule[1:2].isdigit() else rule


def _run(check, gds, top, pdk, work, schematic=None):
    cmd = rust.command(check, gds, top, pdk, work, schematic)
    p = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=900)
    return p.returncode, json.loads(p.stdout)


class _Work(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.mkdtemp(prefix="rust_vs_signoff_")
        self.addCleanup(shutil.rmtree, self.work, True)

    def receipts(self):
        for path in RECEIPTS:
            with open(path) as f:
                r = json.load(f)
            name = "%s/%s" % (os.path.basename(path)[:-len(".signoff.json")], r["pdk"])
            yield name, r


@unittest.skipUnless(HAVE_RUST, "needs rustdrc and rustlvs (scripts/install.sh --with-rust, or RUSTEDA_BIN)")
class TestRustAgainstReceipts(_Work):
    def test_every_layout_has_a_known_verdict(self):
        self.assertEqual(sorted(n for n, _ in self.receipts()), sorted(KNOWN_LVS))

    def test_rustdrc_clean_where_magic_is_clean(self):
        for name, r in self.receipts():
            with self.subTest(name):
                self.assertEqual(r["drc"]["magic"]["violations"], 0)
                code, report = _run("drc", os.path.join(REPO, r["inputs"]["gds"]["path"]), r["top"], r["pdk"],
                                    tempfile.mkdtemp(dir=self.work))
                self.assertEqual((code, report.get("status")), (0, "clean"), report.get("rule_counts"))
                self.assertGreater(report["rules_evaluated"], 50)
                self.assertGreater(report["expanded_shapes"], 0)

    def test_rustlvs_against_netgen(self):
        got = {}
        for name, r in self.receipts():
            self.assertTrue(r["lvs"]["netgen"].get("matched") or r["lvs"]["klayout"]["matched"], name)
            _, report = _run("lvs", os.path.join(REPO, r["inputs"]["gds"]["path"]), r["top"], r["pdk"],
                             tempfile.mkdtemp(dir=self.work), os.path.join(REPO, r["inputs"]["schematic"]["path"]))
            got[name] = report.get("verdict")
        self.assertEqual(got, KNOWN_LVS)

    def test_the_same_reference_written_other_ways(self):
        """RustLVS matches the 5T OTA whichever way its netlist states the same sizes, and not with another size."""
        design = os.path.join(REPO, "designs", "ota5t", "sky130A")
        with open(os.path.join(design, "ota5t.spice")) as f:
            text = f.read()
        size = re.compile(r"\bL=(\S+) W=(\S+) nf=(\S+)")
        self.assertGreater(len({m[2] for m in size.findall(text)} - {"1"}), 0, "needs a device with fingers")

        def sizes(form):
            return size.sub(lambda m: form(float(m[1]), float(m[2]), m[3]), text)
        ways = {
            "as xschem writes it": (text, 0),
            "with .option scale": (".option scale=10n\n" + sizes(
                lambda l, w, nf: "L=%g W=%g nf=%s" % (l * 100, w * 100, nf)), 0),
            "in metres": (sizes(lambda l, w, nf: "L=%ge-6 W=%ge-6 nf=%s" % (l, w, nf)), 0),
            "expressions": (sizes(lambda l, w, nf: "L=%g W='%g * 2' nf='%s + 0'" % (l, w / 2, nf)), 0),
            "a simulation netlist's ad": (sizes(lambda l, w, nf: "L=%g W=%g nf=%s ad='int((nf+1)/2) * W/nf * 0.29' sa=0"
                                                % (l, w, nf)), 0),
            "parameters": (".param K=2\n" + sizes(lambda l, w, nf: "L=%g W='%g*K' nf=%s" % (l, w / 2, nf)), 0),
            "20 % wider": (sizes(lambda l, w, nf: "L=%g W=%g nf=%s" % (l, w * 1.2, nf)), 1)}
        for name, (netlist, want) in ways.items():
            with self.subTest(name):
                work = tempfile.mkdtemp(dir=self.work)
                ref = os.path.join(work, "ref.spice")
                with open(ref, "w") as f:
                    f.write(netlist)
                code, report = _run("lvs", os.path.join(design, "ota5t.gds"), "ota5t", "sky130A", work, ref)
                self.assertEqual(code, want, report.get("error") or report.get("verdict"))


@unittest.skipUnless(HAVE_RUST and shutil.which("magic"), "needs rustdrc and Magic")
class TestSeededErrors(_Work):
    def test_rustdrc_finds_what_magic_finds(self):
        import klayout.db as db

        from klayout_tools.verify import signoff
        src = os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds")
        for case, (shapes, rule) in SEEDED.items():
            with self.subTest(case):
                work = tempfile.mkdtemp(dir=self.work)
                ly = db.Layout()
                ly.read(src)
                top = ly.top_cell()
                x0 = top.dbbox().right + 5
                for (layer, datatype), (a, b, c, d) in shapes:
                    top.shapes(ly.layer(layer, datatype)).insert(db.DBox(x0 + a, b, x0 + c, d))
                gds = os.path.join(work, "seeded.gds")
                ly.write(gds)
                code, report = _run("drc", gds, top.name, "sky130A", work)
                self.assertEqual(code, 1, report)
                self.assertEqual({_magic_name(r) for r in report["rule_counts"]}, {rule})
                magic_work = os.path.join(work, "magic")
                os.makedirs(magic_work)
                self.assertIn(rule, signoff.magic_drc(gds, top.name, magic_work))


if __name__ == "__main__":
    unittest.main()
