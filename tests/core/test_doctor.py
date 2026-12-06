"""python3 -m klayout_tools doctor: the installation check.

    python3 -m unittest tests.core.test_doctor
"""

import os
import subprocess
import sys
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PY = os.path.join(REPO, "python")
if PY not in sys.path:
    sys.path.insert(0, PY)

import klayout_tools  # noqa: E402
from klayout_tools import doctor  # noqa: E402
from klayout_tools import power  # noqa: E402


class TestDoctor(unittest.TestCase):
    def test_versions_agree(self):
        g = doctor.grain()
        self.assertEqual(g["version"], klayout_tools.__version__)
        self.assertEqual(g["version"], power.__version__)
        self.assertRegex(g["kmp"], r"^\d+\.\d+\.\d+$")

    def test_unsupported_pdk_stops_the_flow(self):
        with mock.patch.dict(os.environ, {"PDK": "ihp-sg13g2"}):
            found = doctor.checks()
        self.assertEqual(found[-1][0], "fail")
        self.assertIn("no supported PDK", found[-1][1])
        self.assertIn("FAIL", doctor.text(found))

    def test_old_packages_are_named(self):
        salt = os.path.join(os.environ.get("TMPDIR", "/tmp"), "kt_doctor_salt_%d" % os.getpid())
        os.makedirs(os.path.join(salt, "salt", "klayout-live-verify"), exist_ok=True)
        try:
            with mock.patch.dict(os.environ, {"KLAYOUT_HOME": salt, "PDK": "none"}):
                found = doctor.checks()
            whats = [w for level, w, _ in found if level == "fail"]
            self.assertTrue(any("klayout-tools is not installed" in w for w in whats), whats)
            self.assertTrue(any("klayout-live-verify" in w for w in whats), whats)
        finally:
            import shutil
            shutil.rmtree(salt, ignore_errors=True)

    def test_missing_python_packages(self):
        real = __import__

        def no_numpy_or_yaml(name, *args, **kwargs):
            if name in ("numpy", "yaml"):
                raise ImportError(name)
            return real(name, *args, **kwargs)

        with mock.patch.dict(os.environ, {"PDK": "none"}), mock.patch("builtins.__import__", no_numpy_or_yaml):
            found = doctor.checks()
        levels = {what: level for level, what, _ in found}
        self.assertEqual(levels.get("numpy not installed"), "fail", found)
        self.assertEqual(levels.get("PyYAML not installed"), "warn", found)

    @unittest.skipUnless(os.path.isdir(os.path.join(os.environ.get("PDK_ROOT", "/foss/pdks"), "sky130A")),
                         "needs sky130A")
    def test_cli(self):
        p = subprocess.run([sys.executable, "-m", "klayout_tools", "doctor", "--pdk", "sky130A"], cwd=REPO,
                           env=dict(os.environ, PYTHONPATH=PY), capture_output=True, text=True, timeout=120)
        self.assertIn("klayout-tools %s" % klayout_tools.__version__, p.stdout)
        self.assertIn("PDK sky130A", p.stdout)
        self.assertEqual(p.returncode, 1 if " FAIL " in p.stdout else 0, p.stdout)


if __name__ == "__main__":
    unittest.main()
