"""The GUI tests' KLayout home (tests/gui/__init__.py): only the packages under test in its Salt folder, and the user's
home replaced by it in KLAYOUT_PATH, so other installed Salt packages are not loaded.

    python3 -m unittest tests.gui.test_klayout_env
"""

import glob
import os
import re
import shutil
import tempfile
import unittest
from unittest import mock

from tests.gui import klayout_env


REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# a test that starts the KLayout GUI: klayout with options other than batch mode (-b), or a screenshot script that does
STARTS_KLAYOUT = re.compile(r"""["']klayout["'],\s*["']-(?!b["'])|tools["'],\s*["']screenshots["'],\s*["']\w+\.sh""")


class TestEveryGuiTestIsIsolated(unittest.TestCase):
    def test_klayout_runs_in_its_own_home(self):
        # tests/gui/test_stdcell_rows_gui.py ran KLayout with the user's Salt packages after klayout_env came in;
        # any test that starts the KLayout GUI must use klayout_env
        found, bare = [], []
        for path in sorted(glob.glob(os.path.join(REPO, "tests", "**", "test_*.py"), recursive=True)):
            with open(path) as f:
                text = f.read()
            if STARTS_KLAYOUT.search(text):
                found.append(path)
                if "klayout_env(" not in text:
                    bare.append(os.path.relpath(path, REPO))
        self.assertGreater(len(found), 10)
        self.assertEqual(bare, [])


class TestKlayoutEnv(unittest.TestCase):
    def test_only_the_packages_under_test(self):
        root = tempfile.mkdtemp(prefix="kt_env_")
        self.addCleanup(shutil.rmtree, root, True)
        home, work, pdk = (os.path.join(root, n) for n in ("home", "work", "pdk"))
        for name in ("klayout-tools", "klayout-magic-pcells", "LayerShortcutsPlugin", "klayout_em_export"):
            os.makedirs(os.path.join(home, "salt", name))
        os.makedirs(work)
        with mock.patch.dict(os.environ, {"KLAYOUT_HOME": home, "KLAYOUT_PATH": os.pathsep.join([home, pdk]),
                                          "SESSION_MANAGER": "local/desktop"}):
            env = klayout_env(work, PDK="sky130A")
        self.assertNotIn("SESSION_MANAGER", env)
        self.assertEqual(env["KT_LAYOUT_PORT"], "0")                        # not the one an open KLayout has
        self.assertEqual(klayout_env(work, KT_LAYOUT_PORT="2999")["KT_LAYOUT_PORT"], "2999")
        isolated = os.path.join(work, "klayout_home")
        self.assertEqual(env["KLAYOUT_HOME"], isolated)
        self.assertEqual(env["KLAYOUT_PATH"], os.pathsep.join([isolated, pdk]))
        self.assertEqual(env["PDK"], "sky130A")
        self.assertEqual(sorted(os.listdir(os.path.join(isolated, "salt"))), ["klayout-magic-pcells", "klayout-tools"])
        self.assertEqual(os.path.realpath(os.path.join(isolated, "salt", "klayout-tools")),
                         os.path.realpath(os.path.join(home, "salt", "klayout-tools")))

    def test_path_without_the_user_home(self):
        root = tempfile.mkdtemp(prefix="kt_env_")
        self.addCleanup(shutil.rmtree, root, True)
        home, work, pdk = (os.path.join(root, n) for n in ("home", "work", "pdk"))
        os.makedirs(os.path.join(home, "salt", "klayout-tools"))
        os.makedirs(work)
        env = klayout_env(work, {"KLAYOUT_HOME": home, "KLAYOUT_PATH": pdk}, OUT="x")
        isolated = os.path.join(work, "klayout_home")
        self.assertEqual(env["KLAYOUT_PATH"], os.pathsep.join([isolated, pdk]))
        self.assertEqual(env["OUT"], "x")
        self.assertEqual(os.listdir(os.path.join(isolated, "salt")), ["klayout-tools"])


if __name__ == "__main__":
    unittest.main()
