"""scripts/install.sh against two small local repositories in a temporary HOME (no network, no real Salt folder)."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, "scripts", "install.sh")
HAVE_TOOLS = shutil.which("bash") is not None and shutil.which("git") is not None


@unittest.skipUnless(HAVE_TOOLS, "needs bash and git")
class TestInstallScript(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="install_sh_")
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": self.home,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
                    "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}
        kt = self._repo("kt", {"grain.xml": "<salt-grain><depends><name>klayout-magic-pcells</name>"
                                            "<version>0.0.1</version></depends></salt-grain>\n"})
        kmp = self._repo("kmp", {"grain.xml": "<salt-grain/>\n"}, tag="v0.0.1")
        with open(SCRIPT) as f:
            text = f.read()
        text = text.replace("KT_URL=https://github.com/uoftasic/klayout-tools.git", "KT_URL=" + kt)
        text = text.replace("KMP_URL=https://github.com/uoftasic/klayout-magic-pcells.git", "KMP_URL=" + kmp)
        self.assertIn("KT_URL=" + kt, text)
        self.script = os.path.join(self.tmp, "install.sh")
        with open(self.script, "w") as f:
            f.write(text)
        self.salt = os.path.join(self.home, ".klayout", "salt")

    def _git(self, *args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True)

    def _repo(self, name, files, tag=None):
        path = os.path.join(self.tmp, "origin", name)
        os.makedirs(path)
        self._git("init", "-q", "-b", "main", cwd=path)
        for rel, body in files.items():
            with open(os.path.join(path, rel), "w") as f:
                f.write(body)
        self._git("add", ".", cwd=path)
        self._git("commit", "-q", "-m", "init", cwd=path)
        if tag:
            self._git("tag", tag, cwd=path)
        return path

    def run_script(self, *args, cwd=None, stdin=None):
        cmd = ["bash", "-s", "--", *args] if stdin is not None else ["bash", self.script, *args]
        return subprocess.run(cmd, cwd=cwd or self.tmp, env=self.env, input=stdin, capture_output=True, text=True,
                              timeout=120)

    def test_relative_dir_makes_working_links(self):
        p = self.run_script("--dir", "src")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        for name in ("klayout-tools", "klayout-magic-pcells"):
            link = os.path.join(self.salt, name)
            self.assertTrue(os.path.isabs(os.readlink(link)), os.readlink(link))
            self.assertTrue(os.path.isfile(os.path.join(link, "grain.xml")), name)
        self.assertFalse(Path(self.home, ".klayout", "klayout-tools", "rust-tools.json").exists())
        # run again: the links it made are replaced
        self.assertEqual(self.run_script("--dir", "src").returncode, 0)

    def test_link_to_another_checkout_is_left_alone(self):
        mine = os.path.join(self.tmp, "mydev", "klayout-tools")
        os.makedirs(mine)
        os.makedirs(self.salt)
        link = os.path.join(self.salt, "klayout-tools")
        os.symlink(mine, link)
        p = self.run_script()
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not into", p.stderr)
        self.assertEqual(os.readlink(link), mine)
        self.assertFalse(os.path.exists(os.path.join(self.home, ".local", "share", "klayout-tools-src")),
                         "a refused run cloned anyway")

    def test_old_relative_links_are_repaired(self):
        """Links an older install.sh made from a relative --dir (relative, dangling) are replaced, not refused."""
        os.makedirs(self.salt)
        for name in ("klayout-tools", "klayout-magic-pcells"):
            os.symlink(os.path.join("src", name), os.path.join(self.salt, name))
        p = self.run_script("--dir", "src")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertTrue(os.path.isfile(os.path.join(self.salt, "klayout-tools", "grain.xml")))

    def test_same_folder_written_another_way(self):
        self.assertEqual(self.run_script("--dir", "./src").returncode, 0)
        self.assertEqual(os.readlink(os.path.join(self.salt, "klayout-tools")), os.path.join(self.tmp, "src",
                                                                                            "klayout-tools"))
        os.symlink(os.path.join(self.tmp, "src"), os.path.join(self.tmp, "src2"))
        p = self.run_script("--dir", os.path.join(self.tmp, "src2"))       # the same folder through a link
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_help_when_piped(self):
        with open(self.script) as f:
            p = self.run_script("--help", stdin=f.read())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("--ref", p.stdout)
        self.assertIn("KLAYOUT_HOME", p.stdout)

    def test_register_existing_rust_build_without_touching_salt(self):
        checkout = Path(self.tmp, "RustEDA build")
        names = {"drc": ("RustDRC", "rustdrc"), "lvs": ("RustLVS", "rustlvs")}
        paths = {}
        for check, (crate, filename) in names.items():
            path = checkout / ".work" / "target" / crate / "release" / filename
            path.parent.mkdir(parents=True)
            path.write_text("#!/bin/sh\nexit 0\n")
            path.chmod(0o755)
            paths[check] = str(path)
        home = Path(self.tmp, "custom KLayout home")
        self.env["KLAYOUT_HOME"] = str(home)
        outcome = self.run_script("--rust-from", str(checkout))
        self.assertEqual(outcome.returncode, 0, outcome.stdout + outcome.stderr)
        config = home / "klayout-tools" / "rust-tools.json"
        self.assertEqual(json.loads(config.read_text()), paths)
        self.assertFalse((home / "salt").exists())
        self.assertFalse(Path(self.salt).exists())

        proc = subprocess.run(
            [sys.executable, "-c",
             "from klayout_tools.verify.rust import executable; print(executable('drc')); print(executable('lvs'))"],
            env={**self.env, "PYTHONPATH": str(Path(REPO, "python"))}, check=True, capture_output=True, text=True,
        )
        self.assertEqual(proc.stdout.splitlines(), list(paths.values()))

        Path(paths["lvs"]).chmod(0o644)
        failed = self.run_script("--rust-from", str(checkout))
        self.assertNotEqual(failed.returncode, 0)
        self.assertEqual(json.loads(config.read_text()), paths)

    def test_with_rust_refuses_python_older_than_3_11(self):
        bin_dir = Path(self.tmp, "bin")
        bin_dir.mkdir()
        for name, body in (("cargo", "exit 0"),
                           ("python3", 'if [ "$1" = -V ]; then echo "Python 3.10.12"; exit 0; fi\nexit 1')):
            Path(bin_dir, name).write_text("#!/bin/sh\n" + body + "\n")
            Path(bin_dir, name).chmod(0o755)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        outcome = self.run_script("--dir", "src", "--with-rust")
        self.assertNotEqual(outcome.returncode, 0)
        self.assertIn("needs Python 3.11 or newer; python3 is Python 3.10.12", outcome.stdout + outcome.stderr)
        self.assertFalse(Path(self.salt, "klayout-tools").exists())

    def test_with_rust_builds_pinned_modules_and_registers_both_tools(self):
        self.env["GIT_ALLOW_PROTOCOL"] = "file"
        build_script = """#!/bin/bash
set -e
[ "$*" = "build RustDRC RustLVS --release --timeout 900" ]
for module in RustDRC RustLVS RustRCX RustLayout RustEDA-Common; do
  [ -f "modules/$module/README" ]
done
for module in RustDRC RustLVS; do
  out=".work/target/$module/release"
  mkdir -p "$out"
  printf '#!/bin/sh\\nexit 0\\n' > "$out/${module,,}"
  chmod +x "$out/${module,,}"
done
"""
        rusteda = self._repo("RustEDA", {"dev": build_script})
        Path(rusteda, "dev").chmod(0o755)
        dependency = self._repo("module", {"README": "Dependency\n"})
        for name in ("RustDRC", "RustLVS", "RustRCX", "RustLayout", "RustEDA-Common"):
            self._git("submodule", "add", "--quiet", dependency, f"modules/{name}", cwd=rusteda)
        self._git("add", "dev", cwd=rusteda)
        self._git("commit", "-qm", "build and submodules", cwd=rusteda)
        revision = subprocess.check_output(["git", "-C", rusteda, "rev-parse", "HEAD"], text=True).strip()
        self._git("tag", "test-pin", revision, cwd=rusteda)
        Path(rusteda, "dev").write_text("#!/bin/sh\nexit 47\n")
        self._git("commit", "-qam", "newer upstream revision", cwd=rusteda)
        installer = Path(self.script)
        text = installer.read_text().replace("RUSTEDA_URL=https://github.com/lab-emi/RustEDA.git",
                                             "RUSTEDA_URL=" + rusteda)
        text = text.replace("RUSTEDA_REF=a8486dd6094b1da79d9f58bc1180390ed9304109", "RUSTEDA_REF=" + revision)
        installer.write_text(text)
        bin_dir = Path(self.tmp, "bin")
        bin_dir.mkdir()
        cargo = bin_dir / "cargo"
        cargo.write_text("#!/bin/sh\nexit 0\n")
        cargo.chmod(0o755)
        self.env["PATH"] = f"{bin_dir}:{self.env['PATH']}"
        outcome = self.run_script("--dir", "src", "--with-rust")
        self.assertEqual(outcome.returncode, 0, outcome.stdout + outcome.stderr)
        config = Path(self.home, ".klayout", "klayout-tools", "rust-tools.json")
        drc, lvs = json.loads(config.read_text()).values()
        self.assertTrue(os.access(drc, os.X_OK))
        self.assertTrue(os.access(lvs, os.X_OK))
        self.assertTrue(Path(self.salt, "klayout-tools").is_symlink())


if __name__ == "__main__":
    unittest.main()
