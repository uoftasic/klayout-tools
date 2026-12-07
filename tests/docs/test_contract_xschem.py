"""The xschem contract (docs/contracts/xschem) is consistent with itself and with klayout-tools.

* the fixtures pass or fail their schemas as their folder says (valid/, invalid/), and each valid message is
  one line;
* VERSION is the newest changelog entry, and the fixture configs carry a version of the same major;
* the testbench fixture's SIMCMD and SIMMODELS markers carry its config's SHA-256;
* the schemas' views, corners and PDKs, sim-config.md's model-line table and pvt-results.md's PVT tables match
  sim.config, sim.pvt and the PDKs' PVT tables;
* the PVT results fixtures pass or fail pvt-results.schema.json and carry VERSION's major.

Plain Python and jsonschema; no KLayout, xschem or PDK files.

    python3 -m unittest tests.docs.test_contract_xschem
"""

import glob
import hashlib
import json
import os
import re
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(REPO, "python")
if PY not in sys.path:
    sys.path.insert(0, PY)

from klayout_tools.sim import config as sim_config  # noqa: E402
from klayout_tools.sim import pvt  # noqa: E402

try:
    import jsonschema
except ImportError:                       # outside the container
    jsonschema = None

HERE = os.path.join(REPO, "docs", "contracts", "xschem")
FIX = os.path.join(HERE, "fixtures")


def _read(*parts):
    with open(os.path.join(HERE, *parts), encoding="utf-8") as f:
        return f.read()


def _json(*parts):
    return json.loads(_read(*parts))


@unittest.skipUnless(jsonschema, "needs jsonschema")
class Fixtures(unittest.TestCase):
    def _check(self, schema_file, folder, one_line):
        schema = _json(schema_file)
        jsonschema.Draft202012Validator.check_schema(schema)
        v = jsonschema.Draft202012Validator(schema)
        wrong = []
        for kind in ("valid", "invalid"):
            files = sorted(glob.glob(os.path.join(FIX, folder, kind, "*")))
            self.assertTrue(files, "no fixtures in %s/%s" % (folder, kind))
            for path in files:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
                try:
                    if one_line and (text.count("\n") != 1 or not text.endswith("\n")):
                        raise ValueError("not exactly one line")
                    errors = [e.message for e in v.iter_errors(json.loads(text))]
                except ValueError as e:
                    errors = [str(e)]
                if (kind == "valid") != (not errors):
                    wrong.append("%s/%s/%s: %s" % (folder, kind, os.path.basename(path),
                                                   errors[:1] if errors else "passes the schema"))
        self.assertEqual(wrong, [], "\n".join(wrong))

    def test_messages(self):
        self._check("messages.schema.json", "messages", one_line=True)

    def test_sim_configs(self):
        self._check("sim-config.schema.json", "sim-config", one_line=False)

    def test_pvt_results(self):
        self._check("pvt-results.schema.json", "pvt-results", one_line=False)

    def test_testbench_config_is_valid(self):
        v = jsonschema.Draft202012Validator(_json("sim-config.schema.json"))
        self.assertEqual([e.message for e in v.iter_errors(_json("fixtures", "sch", "tb_inv.sim.json"))], [])


class Version(unittest.TestCase):
    def test_version_is_the_newest_changelog_entry(self):
        version = _read("VERSION").strip()
        self.assertRegex(version, r"^\d+\.\d+\.\d+$")
        entries = re.findall(r"^### (\d+\.\d+\.\d+)\s*$", _read("README.md"), re.M)
        self.assertEqual(entries[:1], [version], "README.md's changelog must start with VERSION")

    def test_fixture_configs_have_its_major(self):
        major = _read("VERSION").split(".")[0]
        for path in glob.glob(os.path.join(FIX, "sim-config", "valid", "*.json")) + \
                [os.path.join(FIX, "sch", "tb_inv.sim.json")]:
            with open(path) as f:
                self.assertEqual(json.load(f)["version"].split(".")[0], major, path)

    def test_pvt_results_fixtures_have_its_major(self):
        major = _read("VERSION").split(".")[0]
        for path in glob.glob(os.path.join(FIX, "pvt-results", "valid", "*.json")):
            with open(path) as f:
                self.assertEqual(json.load(f)["version"].split(".")[0], major, path)


class Testbench(unittest.TestCase):
    def test_blocks_carry_the_config_hash(self):
        with open(os.path.join(FIX, "sch", "tb_inv.sim.json"), "rb") as f:
            digest = hashlib.sha256(f.read()).hexdigest()
        sch = _read("fixtures", "sch", "tb_inv.sch")
        for block in ("SIMCMD", "SIMMODELS"):
            m = re.search(r"name=%s\b.*?kt-sim-config (\S+) sha256=([0-9a-f]{64})" % block, sch, re.S)
            self.assertIsNotNone(m, "%s block without its marker line" % block)
            self.assertEqual(m.group(1), "tb_inv.sim.json")
            self.assertEqual(m.group(2), digest, "%s: run sha256sum tb_inv.sim.json and update the marker" % block)


class Xschemrc(unittest.TestCase):
    """The hook block in environment.md is the fixture's, and the fixture projects are what the rules say."""
    START, END = "# >>> xschem-tools >>>", "# <<< xschem-tools <<<"

    def setUp(self):
        self.block = _read("fixtures", "xschemrc", "hook-block.txt")
        self.rc = {name: _read("fixtures", "xschemrc", name, "xschemrc")
                   for name in ("unhooked", "hooked", "hooked-before-pdk", "created")}

    def test_block_in_the_doc_is_the_fixture(self):
        m = re.search(r"## The hook block.*?```tcl\n(.*?)```", _read("environment.md"), re.S)
        self.assertEqual(m.group(1), self.block)
        lines = self.block.splitlines()
        self.assertEqual((lines[0], lines[-1]), (self.START, self.END))
        self.assertIn("xschemrc.snippet", self.block)

    def test_hooked_is_unhooked_plus_the_block(self):
        self.assertEqual(self.rc["hooked"], self.rc["unhooked"] + "\n" + self.block)
        self.assertNotIn(self.START, self.rc["unhooked"])

    def test_created_is_a_pdk_rc_plus_the_block(self):
        head, sep, tail = self.rc["created"].partition(self.START)
        self.assertEqual(sep + tail, self.block)
        self.assertTrue(head.endswith("source $env(PDK_ROOT)/$env(PDK)/libs.tech/xschem/xschemrc\n\n"))

    def _order(self, text):
        lines = text.splitlines()
        pdk = max(i for i, ln in enumerate(lines) if re.match(r"\s*source\s.*libs\.tech/xschem/xschemrc", ln))
        return pdk < lines.index(self.START)

    def test_expected_findings(self):
        expected = _json("fixtures", "xschemrc", "expected.json")
        for name, text in self.rc.items():
            found = []
            if self.START not in text:
                found.append("no_hook_block")
            elif not self._order(text):
                found.append("hook_before_pdk_rc")
            self.assertEqual(found, expected[name], name)


class MatchesKlayoutTools(unittest.TestCase):
    def setUp(self):
        self.schema = _json("sim-config.schema.json")

    def test_views(self):
        self.assertEqual(tuple(self.schema["$defs"]["view"]["enum"]), sim_config.VIEWS)

    def test_view_keys_are_sim1s(self):
        """The SIM-1 keys the contract documents are the ones Config.load knows."""
        sim1 = {"default", "cells", "instances", "layouts", "substrate", "views"}
        self.assertTrue(sim1 <= set(self.schema["properties"]))

    def test_corners_and_pdks(self):
        models = self.schema["properties"]["models"]["properties"]
        self.assertEqual(tuple(models["corner"]["enum"]), pvt.CORNERS)
        self.assertEqual(tuple(models["pdk"]["enum"]), tuple(pvt.MODELS))

    def test_pvt_tables(self):
        """pvt-results.md's PVT tables are the ones sim.pvt uses, for every PDK with model lines."""
        text = " ".join(_read("pvt-results.md").split())
        m = re.search(r"PVT tables \(supply low, nominal, high; temperatures\): (.*?); all (.*?) °C", text)
        self.assertIsNotNone(m)
        doc = dict((p, tuple(float(x) for x in v.split(", "))) for p, v in
                   re.findall(r"([\w-]+) ([\d.]+, [\d.]+, [\d.]+) V", m.group(1)))
        self.assertEqual(set(doc), set(pvt.MODELS))
        temps = tuple(float(t.replace("\u2212", "-")) for t in m.group(2).split(", "))
        for name in pvt.MODELS:
            self.assertEqual(doc[name], tuple(pvt.table(name)["supply"]), name)
            self.assertEqual(temps, tuple(pvt.table(name)["temps"]), name)

    def test_pvt_results_corners_and_pdks(self):
        schema = _json("pvt-results.schema.json")
        self.assertEqual(tuple(schema["$defs"]["corner"]["enum"]), pvt.CORNERS)
        self.assertEqual(tuple(schema["properties"]["pdk"]["enum"]), tuple(pvt.MODELS))

    def test_model_line_table(self):
        """sim-config.md's table of model lines is sim.pvt.MODELS, row for row, in the order they are written."""
        text = _read("sim-config.md")
        for name, m in pvt.MODELS.items():
            want = [("pre_osdi $PDK_ROOT/%s/%s" % (name, o), ["", "", "", "", ""]) for o in m["osdi"]]
            want += [(".include $PDK_ROOT/%s/%s" % (name, i), ["", "", "", "", ""]) for i in m["include"]]
            want += [(".lib $PDK_ROOT/%s/%s <section>" % (name, f), [s[c] for c in pvt.CORNERS])
                     for f, s in m["lib"]]
            rows = []
            for ln in text.splitlines():
                if ln.startswith("| %s |" % name):
                    cells = [c.strip().strip("`") for c in ln.strip().strip("|").split("|")]
                    rows.append((cells[1], cells[2:]))
            self.assertEqual(rows, want, name)


if __name__ == "__main__":
    unittest.main()
