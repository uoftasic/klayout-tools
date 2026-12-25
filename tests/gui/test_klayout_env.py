"""The GUI tests' KLayout home (tests/gui/__init__.py): only the packages under test in its Salt folder, and the user's
home replaced by it in KLAYOUT_PATH, so other installed Salt packages are not loaded.

    python3 -m unittest tests.gui.test_klayout_env
"""

import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests.gui import klayout_env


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
