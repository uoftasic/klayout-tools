"""scripts/run_tests.py reads unittest -v output: a skip whose reason holds an apostrophe is printed with double
quotes, and still counts as a skip with its reason."""

import importlib.util
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = importlib.util.spec_from_file_location("run_tests", os.path.join(REPO, "scripts", "run_tests.py"))
run_tests = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_tests)

OUTPUT = """test_a (tests.x.T.test_a) ... skipped 'needs magic'
test_b (tests.x.T.test_b) ... skipped "needs gf180mcuD's DRC test layouts"
test_c (tests.x.T.test_c) ... ok
"""


class TestSkipLines(unittest.TestCase):
    def test_both_quote_styles_are_skips(self):
        found = [(m.group(1), m.group(3) if m.group(3) is not None else m.group(4))
                 for m in run_tests.SKIP_LINE.finditer(OUTPUT)]
        self.assertEqual(found, [("test_a", "needs magic"), ("test_b", "needs gf180mcuD's DRC test layouts")])

    def test_outcomes(self):
        outcomes = [first or later for _, _, first, later in run_tests.TEST_LINE.findall(OUTPUT)]
        self.assertEqual(outcomes, ["skipped 'needs magic'", "skipped \"needs gf180mcuD's DRC test layouts\"", "ok"])


if __name__ == "__main__":
    unittest.main()
