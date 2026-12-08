"""scripts/install.sh against two small local repositories in a temporary HOME (no network, no real Salt folder)."""

import os
import shutil
import subprocess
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


if __name__ == "__main__":
    unittest.main()
