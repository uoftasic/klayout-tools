"""RTL-8: run records, the room's history and a comparison between two runs."""

import json
from pathlib import Path
import tempfile
import unittest

from klayout_tools.rtl import history


class TestHistory(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.parent = Path(work.name)

    def run_dir(self, name, metrics=None, final=True):
        work = self.parent / name
        if metrics is not None:
            folder = work / "runs" / "harden" / ("final" if final else "30-openroad-floorplan")
            folder.mkdir(parents=True)
            target = folder / ("metrics.json" if final else "state_out.json")
            target.write_text(json.dumps(metrics if final else {"metrics": metrics}))
        else:
            work.mkdir()
        return work

    def test_history_and_comparison(self):
        signature = ("thermometer", "/x/thermometer.v", "abc", "(0,0;77,75)",
                     [("clk", "met3", "(0,47.11;0.8,47.41)", "INPUT"), ("q", "met2", "(28,74;28.2,75)", "OUTPUT")])
        a = self.run_dir("rtl_a", {"timing__setup__ws": 16.76, "route__drc_errors": 0, "design__core__area": 3399.5})
        history.start(a, "x1", "harden", {"period": 20}, signature, now=1000)
        history.finish(a, "accepted", now=1600)
        moved = (signature[:4] + ([("clk", "met3", "(0,45;0.8,45.3)", "INPUT"), signature[4][1]],))
        b = self.run_dir("rtl_b", {"timing__setup__ws": 6.5, "route__drc_errors": 2, "design__core__area": 3399.5})
        history.start(b, "x1", "harden", {"period": 10}, moved, now=2000)
        history.finish(b, "failed", "LibreLane did not verify route__drc_errors as zero", now=2600)
        estimate = self.run_dir("rtl_c", {"design__core__area": 2275.9}, final=False)
        history.start(estimate, "x1", "estimate", {"period": 10},
                      ("/x/thermometer.v", "thermometer", "abc", 60.0, 60.0, "{}"), now=3000)
        other = self.run_dir("rtl_d")
        history.start(other, "x2", "harden", {}, signature, now=4000)
        history.start(self.run_dir("rtl_e"), "x1", "pdn", {}, signature, now=3500)    # still running

        runs = history.runs(self.parent, "x1")
        self.assertEqual([r["purpose"] for r in runs], ["pdn", "estimate", "harden", "harden"])
        self.assertEqual(runs[0]["outcome"], "running or stopped")
        self.assertEqual(runs[1]["size"], "60 × 60")
        self.assertEqual(runs[1]["metrics"], {"design__core__area": 2275.9})   # a step's metrics before final
        text = history.table(runs)
        self.assertIn("LibreLane did not verify route__drc_errors", text)
        self.assertIn("(10 min)", text)

        diff = history.compare(runs[3], runs[2])
        self.assertIn("setting period: 20 → 10", diff)
        self.assertIn("pins changed: clk", diff)
        self.assertRegex(diff, r"setup slack ns\s+16\.760\s+6\.500  \(-10\.26\)")
        self.assertRegex(diff, r"routing DRC\s+0\s+2  \(\+2\)")
        self.assertRegex(diff, r"core area µm²\s+3399\.5\s+3399\.5\n")
        self.assertIn("same inputs", history.compare(runs[3], runs[3]))
        self.assertEqual(history.table([]), "No runs recorded for this room.")


if __name__ == "__main__":
    unittest.main()
