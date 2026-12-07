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

    def test_unlinked_klayout_magic_pcells_without_a_checkout(self):
        # klayout-magic-pcells importable (pip, PYTHONPATH) but no checkout found and not in KLayout: the fix is named
        salt = os.path.join(os.environ.get("TMPDIR", "/tmp"), "kt_doctor_nokmp_%d" % os.getpid())
        os.makedirs(os.path.join(salt, "salt"), exist_ok=True)
        try:
            import klayout_magic_pcells  # noqa: F401
        except ImportError:
            self.skipTest("needs klayout_magic_pcells importable")
        try:
            with mock.patch.dict(os.environ, {"KLAYOUT_HOME": salt, "PDK": "none"}), \
                    mock.patch.object(doctor, "_kmp_python", return_value=None):
                found = doctor.checks()
            fails = [(w, d) for level, w, d in found if level == "fail"]
            self.assertTrue(any("klayout-magic-pcells is not installed" in w and "ln -sfn" in d for w, d in fails), fails)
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


class TestDoctorXschem(unittest.TestCase):
    """PLT-9: the xschem side, against the contract's xschemrc fixtures (environment.md)."""
    FIX = os.path.join(REPO, "docs", "contracts", "xschem", "fixtures", "xschemrc")

    def test_fixtures(self):
        import json
        from klayout_tools import doctor_xschem
        with open(os.path.join(self.FIX, "expected.json")) as f:
            expected = json.load(f)
        for name, problems in expected.items():
            if name == "description":
                continue
            self.assertEqual(doctor_xschem.rc_problems(os.path.join(self.FIX, name, "xschemrc")), problems, name)

    def _checks(self, tools, project, env=None):
        from klayout_tools import doctor_xschem
        found = []
        with mock.patch.dict(os.environ, dict({"XSCHEM_TOOLS": tools}, **(env or {}))), \
                mock.patch.object(doctor_xschem.subprocess, "run",
                                  return_value=mock.Mock(stdout="XSCHEM V3.4.8RC\n", stderr="")):
            doctor_xschem.checks(lambda level, what, detail="": found.append((level, what, detail)), project,
                                 designs=self.FIX)
        return found

    def test_checks(self):
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp(prefix="kt_doctor_xs_")
        try:
            tools = os.path.join(tmp, "xschem-tools")
            os.makedirs(os.path.join(tools, "contract"))
            open(os.path.join(tools, "xschemrc.snippet"), "w").close()
            with open(os.path.join(tools, "contract", "VERSION"), "w") as f:
                f.write("1.0.0\n")
            found = self._checks(tools, os.path.join(self.FIX, "unhooked"), {"KT_LAYOUT_PORT": "x"})
            by = {what: (level, detail) for level, what, detail in found}
            self.assertEqual(by["xschem 3.4.8RC"][0], "ok")
            self.assertEqual([lv for w, (lv, _) in by.items() if w.startswith("xschem contract")], ["warn"])
            unhooked = os.path.join(self.FIX, "unhooked", "xschemrc")
            self.assertEqual(by["xschem-tools not hooked in %s" % unhooked][0], "warn")
            self.assertIn("hook-xschemrc.sh %s" % unhooked, by["xschem-tools not hooked in %s" % unhooked][1])
            early = os.path.join(self.FIX, "hooked-before-pdk", "xschemrc")
            self.assertEqual(by["xschem-tools hooked before the PDK setup in %s" % early][0], "warn")
            self.assertEqual(by["%s: hooked" % os.path.join(self.FIX, "hooked", "xschemrc")][0], "info")
            self.assertEqual(by["KT_LAYOUT_PORT=x is not a port"][0], "warn")
            # no snippet: one warning, nothing about hooks
            found = self._checks(os.path.join(tmp, "missing"), tmp)
            self.assertEqual([f[1] for f in found if f[0] == "warn"], ["xschem-tools not found"])
            # a folder with no xschemrc: the hint creates one
            with mock.patch.dict(os.environ, {"HOME": tmp}):
                found = self._checks(tools, tmp)
            hint = [d for level, what, d in found if what.startswith("no xschemrc")]
            self.assertIn("--create %s" % os.path.join(tmp, "xschemrc"), hint[0])
        finally:
            shutil.rmtree(tmp)

    def test_project_rcs_depth(self):
        from klayout_tools import doctor_xschem
        found = doctor_xschem.project_rcs(self.FIX, depth=4)
        self.assertEqual(len(found), 4)
        self.assertEqual(doctor_xschem.project_rcs(self.FIX, depth=0), [])


if __name__ == "__main__":
    unittest.main()
