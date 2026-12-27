"""Run records and the batch runner (roadmap SIM-6), with a stand-in ``ngspice`` on PATH: smoke runs, resume,
a failing job among others, the record's fields and its staleness checks.

    python3 -m unittest tests.sim.test_runner
"""

import json
import os
import shutil
import stat
import sys
import tempfile
import unittest

from tests.power._util import PY

if PY not in sys.path:
    sys.path.insert(0, PY)

# A stand-in for ngspice -b: logs each deck it is given, fails on a deck that says FAIL (or, for the smoke run,
# SMOKEFAIL when the transient is short), and prints one measurement per "* MEAS name value" line.
FAKE = r"""#!/usr/bin/env python3
import os, re, sys
if sys.argv[1:2] == ["-v"]:
    print("ngspice-99 : fake"); sys.exit(0)
deck = sys.argv[-1]
with open(os.environ["FAKE_NGSPICE_LOG"], "a") as f:
    f.write(os.path.basename(deck) + "\n")
text = open(deck).read()
short = ".smoke" in deck
if "FAIL" in text.replace("SMOKEFAIL", "") or (short and "SMOKEFAIL" in text):
    print("Error: no such model"); sys.exit(1)
if not short:
    if "* MISSED EDGE" in text:
        print("Error: measure lock trig(TARG) : out of interval")
    for name, value in re.findall(r"^\* MEAS (\w+) (\S+)", text, re.M):
        print("%s = %s" % (name, value))
"""


def deck_text(meas=("a0", "38.5"), tran="tran 1n 2u 1u uic", extra=""):
    return ("* bench\n.include models.spice\nV1 a 0 1\n* MEAS %s %s\n%s\n.control\n%s\nmeas tran x avg v(a)\n"
            ".endc\n.end\n" % (meas[0], meas[1], extra, tran))


class _Fake(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sim_runner_")
        self.addCleanup(shutil.rmtree, self.dir, True)
        bin_dir = os.path.join(self.dir, "bin")
        os.makedirs(bin_dir)
        fake = os.path.join(bin_dir, "ngspice")
        with open(fake, "w") as f:
            f.write(FAKE)
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IEXEC)
        self.log = os.path.join(self.dir, "runs.log")
        old_path, old_log = os.environ.get("PATH", ""), os.environ.get("FAKE_NGSPICE_LOG")
        os.environ["PATH"] = bin_dir + os.pathsep + old_path
        os.environ["FAKE_NGSPICE_LOG"] = self.log

        def restore():
            os.environ["PATH"] = old_path
            if old_log is None:
                os.environ.pop("FAKE_NGSPICE_LOG", None)
            else:
                os.environ["FAKE_NGSPICE_LOG"] = old_log
        self.addCleanup(restore)
        from klayout_tools.sim import record
        record._tools.cache_clear()                   # tool versions are looked up once per process
        self.addCleanup(record._tools.cache_clear)
        with open(os.path.join(self.dir, "models.spice"), "w") as f:
            f.write("* models\n")

    def deck(self, name, text):
        path = os.path.join(self.dir, name)
        with open(path, "w") as f:
            f.write(text)
        return path

    def runs(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return f.read().split()


class TestSmokeDeck(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sim_smoke_")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def smoke(self, text):
        from klayout_tools.sim import runner
        deck = os.path.join(self.dir, "tb.spice")
        with open(deck, "w") as f:
            f.write(text)
        short = runner.smoke_deck(deck)
        if short is None:
            return None
        with open(short) as f:
            return f.read()

    def test_numbers(self):
        from klayout_tools.sim.runner import spice_number
        self.assertAlmostEqual(spice_number("1n"), 1e-9)
        self.assertAlmostEqual(spice_number("2.5meg"), 2.5e6)
        self.assertAlmostEqual(spice_number("10us"), 1e-5)
        self.assertAlmostEqual(spice_number("3e-6"), 3e-6)
        with self.assertRaises(ValueError):
            spice_number("abc")

    def test_transient_cut_after_its_first_stored_point(self):
        text = self.smoke(deck_text(tran="tran 1n 2u 1u uic"))
        self.assertIn("tran 1e-09 1.001e-06 1u uic", text)      # the step kept: under a tenth of the run
        self.assertNotIn("meas", text)
        self.assertIn("tran 1e-10 1e-09 uic", self.smoke(deck_text(tran="tran 1n 2u uic")))
        self.assertIn(".tran 1e-10 1e-09", self.smoke(deck_text(tran=".tran 1n 5u")))

    def test_no_transient(self):
        self.assertIsNone(self.smoke(deck_text(tran="ac dec 10 1 1g")))


class TestRecords(_Fake):
    def test_success_and_failure_are_recorded(self):
        from klayout_tools.sim import config, record
        ok = self.deck("ok.spice", deck_text())
        self.assertEqual(config.simulate(ok), {"a0": 38.5})
        r = record.read(ok)
        self.assertEqual((r["status"], r["exit_code"], r["results"], r["error"]), ("ok", 0, {"a0": 38.5}, None))
        self.assertEqual(r["deck"]["sha256"], record.rc.sha256(ok))
        self.assertEqual([os.path.basename(i["path"]) for i in r["inputs"]], ["models.spice"])
        self.assertEqual(r["versions"]["ngspice"], "99")
        self.assertNotIn("kpex", r["versions"])
        bad = self.deck("bad.spice", deck_text(extra="* FAIL"))
        with self.assertRaises(RuntimeError):
            config.simulate(bad)
        r = record.read(bad)
        self.assertEqual((r["status"], r["exit_code"]), ("failed", 1))
        self.assertIn("no such model", r["error"])
        self.assertIsNone(record.current(bad))

    def test_failed_measure_with_valid_results(self):
        from klayout_tools.sim import config, record
        deck = self.deck("partial.spice", deck_text(extra="* MISSED EDGE"))
        with self.assertRaisesRegex(RuntimeError, "measure lock"):
            config.simulate(deck, require_results=False)
        receipt = record.read(deck)
        self.assertEqual((receipt["status"], receipt["exit_code"]), ("failed", 0))
        self.assertIsNone(record.current(deck))

    def test_failed_measure_dropped(self):
        """``failed_measures="drop"`` (PVT batches): the run is ok without the failed measurement, the record
        names it, and the run is resumed from the record."""
        from klayout_tools.sim import config, record, runner
        deck = self.deck("partial.spice", deck_text(extra="* MISSED EDGE"))
        [o] = runner.run_many([deck], smoke=False, failed_measures="drop")
        self.assertEqual((o.ok, o.results), (True, {"a0": 38.5}))
        receipt = record.read(deck)
        self.assertEqual((receipt["status"], receipt["error"]), ("ok", None))
        self.assertEqual(receipt["measure_errors"], ["Error: measure lock trig(TARG) : out of interval"])
        self.assertIsNotNone(record.current(deck))
        [o] = runner.run_many([deck], smoke=False, failed_measures="drop")
        self.assertTrue(o.resumed)
        self.assertEqual(config.simulate(deck, record=False, failed_measures="drop"), {"a0": 38.5})

    def test_current_follows_the_deck_and_its_inputs(self):
        from klayout_tools.sim import config, record
        deck = self.deck("tb.spice", deck_text())
        config.simulate(deck)
        self.assertIsNotNone(record.current(deck))
        with open(os.path.join(self.dir, "models.spice"), "a") as f:
            f.write("* changed\n")
        self.assertIsNone(record.current(deck))           # an input changed
        config.simulate(deck)
        self.assertIsNotNone(record.current(deck))
        with open(deck, "a") as f:
            f.write("* edited\n")
        self.assertIsNone(record.current(deck))           # the deck changed

    def test_views_from_an_assembled_deck(self):
        from klayout_tools.sim import config, record
        cells = self.deck("cells.spice", ".subckt amp A B\nR1 A B 1k\n.ends\n")
        tb = self.deck("tb2.spice", "* bench\n.include %s\nX1 a b amp\nX2 a c amp\n.end\n" % os.path.basename(cells))
        deck, _ = config.assemble(tb, config.Config(instances={}), os.path.join(self.dir, "work"))
        self.assertEqual(record.views(deck), {"X1": "schematic", "X2": "schematic"})
        self.assertEqual(record.views(tb), {})


class TestRunMany(_Fake):
    def test_batch_smoke_then_all(self):
        from klayout_tools.sim import runner
        decks = [self.deck("p%d.spice" % i, deck_text(meas=("eff", "0.8%d" % i))) for i in range(3)]
        out = runner.run_many(decks, parallel=2)
        self.assertEqual([o.results for o in out], [{"eff": 0.80}, {"eff": 0.81}, {"eff": 0.82}])
        self.assertTrue(all(o.ok and not o.resumed for o in out))
        runs = self.runs()
        self.assertEqual(runs[0], "p0.smoke.spice")       # the smoke run first, then every deck once
        self.assertEqual(sorted(runs[1:]), ["p0.spice", "p1.spice", "p2.spice"])
        self.assertFalse(os.path.exists(os.path.join(self.dir, "p0.smoke.spice")))

    def test_resume(self):
        from klayout_tools.sim import runner
        decks = [self.deck("p%d.spice" % i, deck_text(meas=("eff", "0.8%d" % i))) for i in range(3)]
        runner.run_many(decks)
        open(self.log, "w").close()
        out = runner.run_many(decks)
        self.assertEqual(self.runs(), [])                 # nothing ran again
        self.assertTrue(all(o.resumed for o in out))
        self.assertEqual(out[2].results, {"eff": 0.82})
        with open(decks[1], "a") as f:
            f.write("* changed\n")
        out = runner.run_many(decks)
        self.assertEqual(self.runs(), ["p1.smoke.spice", "p1.spice"])
        self.assertEqual([o.resumed for o in out], [True, False, True])

    def test_smoke_failure_stops_the_batch(self):
        from klayout_tools.sim import runner
        decks = [self.deck("p%d.spice" % i, deck_text(extra="* SMOKEFAIL")) for i in range(3)]
        with self.assertRaises(runner.SmokeFailed):
            runner.run_many(decks)
        self.assertEqual(self.runs(), ["p0.smoke.spice"])

    def test_without_transient_the_first_run_is_the_smoke_run(self):
        from klayout_tools.sim import runner
        decks = [self.deck("a%d.spice" % i, deck_text(tran="ac dec 10 1 1g", extra="* FAIL" if i == 0 else ""))
                 for i in range(2)]
        with self.assertRaises(runner.SmokeFailed):
            runner.run_many(decks)
        self.assertEqual(self.runs(), ["a0.spice"])
        good = [self.deck("g%d.spice" % i, deck_text(tran="ac dec 10 1 1g")) for i in range(2)]
        open(self.log, "w").close()
        self.assertTrue(all(o.ok for o in runner.run_many(good)))
        self.assertEqual(self.runs(), ["g0.spice", "g1.spice"])

    def test_a_failing_job_does_not_stop_the_others(self):
        from klayout_tools.sim import record, runner
        decks = [self.deck("p%d.spice" % i, deck_text(extra="* FAIL" if i == 1 else "")) for i in range(3)]
        out = runner.run_many(decks, parallel=3)
        self.assertEqual([o.ok for o in out], [True, False, True])
        self.assertIn("no such model", out[1].error)
        self.assertEqual(record.read(decks[1])["status"], "failed")
        with open(record.path_of(decks[0])) as f:
            self.assertEqual(json.load(f)["status"], "ok")

    def test_before_run_on_full_runs_only(self):
        from klayout_tools.sim import runner
        decks = [self.deck("p%d.spice" % i, deck_text()) for i in range(2)]
        seen = []
        runner.run_many(decks, before_run=lambda d: seen.append(os.path.basename(d)))
        self.assertEqual(sorted(seen), ["p0.spice", "p1.spice"])        # not the smoke copy
        seen.clear()
        runner.run_many(decks, before_run=seen.append)
        self.assertEqual(seen, [])                                      # both resumed

    def test_before_run_error_fails_that_run_only(self):
        """A raw file that can't be removed before a run fails that run; the other runs of the batch go on."""
        from klayout_tools.sim import runner
        decks = [self.deck("q%d.spice" % i, deck_text()) for i in range(2)]

        def remove(d):
            if d.endswith("q0.spice"):
                raise PermissionError("q0.raw is read-only")
        out = runner.run_many(decks, before_run=remove)
        self.assertEqual([o.ok for o in out], [False, True])
        self.assertIn("read-only", out[0].error)


# A real ngspice run: one measurement found, one whose WHEN is never reached. ngspice 45 prints
# "Error: measure  tbad  when(WHEN) : out of interval" and exits 0.
REAL = """* measure failure
V1 a 0 PULSE(0 1 1n 1n 1n 5n 10n)
R1 a b 1k
C1 b 0 1p
.tran 0.1n 20n
.meas tran tgood WHEN v(b)=0.5 RISE=1
%s
.end
"""


@unittest.skipUnless(shutil.which("ngspice"), "needs ngspice")
class TestRealNgspiceMeasures(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="sim_meas_")
        self.addCleanup(shutil.rmtree, self.dir, True)

    def deck(self, extra):
        path = os.path.join(self.dir, "tb.spice")
        with open(path, "w") as f:
            f.write(REAL % extra)
        return path

    def test_all_measures_found(self):
        from klayout_tools.sim import config, record
        deck = self.deck("")
        got = config.simulate(deck)
        self.assertAlmostEqual(got["tgood"], 2.235e-9, delta=0.05e-9)
        self.assertIsNotNone(record.current(deck))

    def test_failed_measure_fails_the_run(self):
        from klayout_tools.sim import config, record
        for extra in (".meas tran tbad WHEN v(b)=5 RISE=1",
                      ".meas tran tbad TRIG v(a) VAL=0.5 RISE=1 TARG v(b) VAL=3 RISE=1"):
            with self.subTest(extra):
                deck = self.deck(extra)
                with self.assertRaisesRegex(RuntimeError, "measure +tbad"):
                    config.simulate(deck, require_results=False)
                r = record.read(deck)
                self.assertEqual((r["status"], r["exit_code"]), ("failed", 0))
                self.assertIsNone(record.current(deck))


if __name__ == "__main__":
    unittest.main()
