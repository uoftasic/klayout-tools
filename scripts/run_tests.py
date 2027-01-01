#!/usr/bin/env python3
"""Run test modules side by side and print one line per suite: the runner behind scripts/check.sh.

    scripts/check.sh [-j N] [fast | full | times | <suite>...]

* Each test module (tests/<suite>/test_*.py, or an entry of the fast tier) runs in its own process, ``-j`` at a
  time (default 4, or $KT_JOBS; -j 1 runs them one after another). The slowest modules of the last run start first.
* Modules that start an X server (``xvfb-run``) run one at a time, beside the others: two ``xvfb-run -a`` starting
  together can pick the same display.
* With more than one job, each PDK deck, kpex, ngspice or CACE run gets ``KT_DECK_THREADS`` threads or parallel
  jobs (default 2, ``core.threads``), so a run uses about jobs x 2 cores, not every core per job.
* Each module gets its own TMPDIR inside the run's folder, removed after the run (kept for failed modules); its
  process group is killed when it ends, so a KLayout, Xvfb or Magic it left running does not stay behind.
* A module that runs longer than ``--timeout`` seconds (default 3600) is killed and fails.
* The skipped tests are listed by name with their reasons.
* ``--junit FILE`` also writes a JUnit XML summary: one testsuite per module, one testcase per test, with the
  failure text from the module's log (CI shows it; tests/verify/run.py, a script, is one testcase).

Exits non-zero if any module failed.
"""

import argparse
import concurrent.futures as cf
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from xml.etree import ElementTree as ET

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SUITES = "docs core pdk schematic rtl route designs gui power matching gen lvs pex sim".split()
TIMES = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "klayout-tools",
                     "test-times.json")

# The fast tier: modules that run in seconds with nothing skipped (check.sh times). The rest build devices through
# Magic, run the PDK decks, netgen, ngspice, xschem or LibreLane, or drive the GUI: full or the named suite covers
# them (tests.sim.test_pvt, tests.sim.test_runner and tests.designs.test_receipts run ngspice or signoff: 150-300 s
# each). Re-time when a module grows.
FAST = """
tests.docs.test_docs tests.docs.test_contract_xschem
tests.core.test_core tests.core.test_overlay_store tests.gui.test_klayout_env tests.core.test_imports
tests.core.test_install_script tests.core.test_run_tests
tests.pdk.test_tables tests.pdk.test_lyp
tests.schematic.test_sdl tests.schematic.test_session tests.schematic.test_props tests.schematic.test_eco
tests.schematic.test_overrides tests.schematic.test_passives tests.schematic.test_stdcells tests.schematic.test_xschem
tests.rtl.test_rtl tests.rtl.test_pin_editing tests.rtl.test_supply_pins tests.rtl.test_digital tests.rtl.test_history
tests.schematic.test_template tests.schematic.test_template_check tests.schematic.test_abstract
tests.schematic.test_net_tracer tests.schematic.test_constraints
tests.route.test_maze tests.route.test_retry tests.route.test_limits tests.route.test_move tests.route.test_nets
tests.matching.test_pattern tests.matching.test_checker
tests.power.test_unit tests.power.test_ron tests.power.test_gate tests.power.test_erc
tests.pex.test_pex.TestNetlist tests.sim.test_config.TestAssemble tests.sim.test_target tests.sim.test_testbench
tests.sim.test_power_stage.TestTemplate tests.verify.test_tinytapeout
tests.lvs.test_open_ports tests.lvs.test_dummies.TestDrop
tests.lvs.test_signoff_results.TestNetgenMatched tests.lvs.test_signoff_results.TestTclWord tests.lvs.test_rust_results
tests.designs.test_density tests.designs.test_magic_logs.TestMagicFailureLines
""".split()

VERIFY = "verify"          # tests/verify/run.py, a script rather than a unittest module
SKIP_LINE = re.compile(r"""^(\w+) \(([\w.]+)\)(?:\n.*?)? \.\.\. skipped (?:'(.*)'|"(.*)")$""", re.M)
# unittest -v: "test_x (tests.a.b.Class.test_x) ... ok". A docstring line may come before the " ... "; output the
# test prints goes after it, and the outcome then starts a line of its own.
_OUTCOME = r"""ok|FAIL|ERROR|skipped '[^\n]*'|skipped "[^\n]*"|expected failure|unexpected success"""
TEST_LINE = re.compile(r"^(\w+) \(([\w.]+\.\1)\)(?:\n[^\n]*)? \.\.\. (?:(%s)|.*?\n(%s))$" % (_OUTCOME, _OUTCOME),
                       re.M | re.S)
FAILURE = re.compile(r"^(FAIL|ERROR): (\w+) \(([\w.]+)\)\n(.*?)(?=^={20,}$|^-{20,}\nRan )", re.M | re.S)


def modules(suite):
    folder = os.path.join(REPO, "tests", suite)
    return sorted("tests.%s.%s" % (suite, f[:-3]) for f in os.listdir(folder)
                  if f.startswith("test_") and f.endswith(".py"))


def uses_x(target):
    """True when the module (or the module of a class entry) starts an X server."""
    if target == VERIFY:
        return False
    parts = target.split(".")
    while parts:
        path = os.path.join(REPO, *parts) + ".py"
        if os.path.isfile(path):
            with open(path, errors="replace") as f:
                return "xvfb-run" in f.read() or parts[:2] == ["tests", "gui"] and parts[-1] != "test_klayout_env"
        parts.pop()
    return False


def group_pids(pgid):
    out = []
    for p in os.listdir("/proc"):
        if p.isdigit():
            try:
                with open("/proc/%s/stat" % p) as f:
                    fields = f.read().rsplit(")", 1)[1].split()
            except OSError:
                continue
            if int(fields[2]) == pgid and fields[0] != "Z":
                out.append(int(p))
    return out


class Job:
    def __init__(self, label, target):
        self.label, self.target = label, target
        self.x = uses_x(target)
        self.secs = 0.0
        self.result, self.ok, self.ran, self.skips, self.leftover = "", False, 0, [], 0
        self.log = self.tmp = None

    def run(self, run_dir, timeout, env):
        name = self.target.replace("/", "_")
        self.log = os.path.join(run_dir, name + ".log")
        self.tmp = os.path.join(run_dir, "tmp", name)
        os.makedirs(self.tmp, exist_ok=True)
        cmd = ([sys.executable, "tests/verify/run.py"] if self.target == VERIFY
               else [sys.executable, "-m", "unittest", "-v", self.target])
        t0 = time.monotonic()
        with open(self.log, "w") as log:
            p = subprocess.Popen(cmd, cwd=REPO, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                                 env=dict(env, TMPDIR=self.tmp))
            try:
                rc = p.wait(timeout=timeout)
                timed_out = False
            except subprocess.TimeoutExpired:
                timed_out, rc = True, None
            self.leftover = len(group_pids(p.pid))
            try:
                os.killpg(p.pid, signal.SIGKILL)       # the module's process group: KLayout, Xvfb, Magic it left
            except ProcessLookupError:
                pass
            if timed_out:
                p.wait()
        self.secs = time.monotonic() - t0
        with open(self.log, errors="replace") as f:
            text = f.read()
        summary = re.findall(r"^(OK.*|FAILED.*)$", text, re.M)
        ran = re.findall(r"^Ran (\d+) tests?", text, re.M)
        self.ran = int(ran[-1]) if ran else 0
        self.skips = [(m.group(2), m.group(3) if m.group(3) is not None else m.group(4)) for m in SKIP_LINE.finditer(text)]
        if timed_out:
            self.result, self.ok = "timed out after %ds" % timeout, False
        else:
            self.ok = rc == 0
            self.result = summary[-1] if summary else ("OK" if self.ok else "rc=%s (no unittest summary)" % rc)
        if self.ok:
            shutil.rmtree(self.tmp, ignore_errors=True)
        return self


def junit(path, jobs):
    """Write the JUnit XML summary of ``jobs`` to ``path``."""
    root = ET.Element("testsuites")
    for j in sorted(jobs, key=lambda j: j.target):
        try:
            with open(j.log, errors="replace") as f:
                text = f.read()
        except (OSError, TypeError):     # no log: the module could not start
            text = ""
        suite = ET.SubElement(root, "testsuite", name=j.target, time="%.1f" % j.secs)
        details = {(m.group(3), m.group(2)): (m.group(1), m.group(4).strip()) for m in FAILURE.finditer(text)}
        cases = [(name, ident, first or later) for name, ident, first, later in TEST_LINE.findall(text)]
        if not cases:                       # a script (tests/verify/run.py) or a module that did not start
            cases = [("run", j.target, "ok" if j.ok else "ERROR")]
            if not j.ok:
                details[(j.target, "run")] = ("ERROR", "%s\n%s" % (j.result, text[-4000:]))
        counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
        for name, ident, outcome in cases:
            case = ET.SubElement(suite, "testcase", name=name, classname=ident.rsplit(".", 1)[0])
            counts["tests"] += 1
            if outcome.startswith("skipped"):
                ET.SubElement(case, "skipped", message=outcome[9:-1])
                counts["skipped"] += 1
            elif outcome in ("FAIL", "ERROR", "unexpected success"):
                kind, body = details.get((ident, name), (outcome, outcome))
                tag = "failure" if kind == "FAIL" or outcome == "unexpected success" else "error"
                ET.SubElement(case, tag, message=body.splitlines()[-1] if body else kind).text = body
                counts["failures" if tag == "failure" else "errors"] += 1
        if j.result.startswith("timed out"):
            ET.SubElement(ET.SubElement(suite, "testcase", name="timeout", classname=j.target), "error",
                          message=j.result)
            counts["tests"] += 1
            counts["errors"] += 1
        for k, v in counts.items():
            suite.set(k, str(v))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def plan(mode, args):
    """[(label, [targets])]."""
    if mode == "fast":
        return [("fast", FAST)]
    if mode == "full":
        return [("tests/" + s, modules(s)) for s in SUITES] + [(VERIFY, [VERIFY])]
    if mode == "times":
        return [(m, [m]) for s in SUITES for m in modules(s)] + [(VERIFY, [VERIFY])]
    out = []
    for s in args:
        if s == VERIFY:
            out.append((VERIFY, [VERIFY]))
        elif os.path.isdir(os.path.join(REPO, "tests", s)):
            out.append(("tests/" + s, modules(s)))
        else:
            sys.exit("unknown suite: %s (have: %s verify)" % (s, " ".join(SUITES)))
    return out


def load_times():
    try:
        with open(TIMES) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_times(times, jobs):
    for j in jobs:
        if j.ok:
            times[j.target] = round(j.secs, 1)
    try:
        os.makedirs(os.path.dirname(TIMES), exist_ok=True)
        with open(TIMES, "w") as f:
            json.dump(times, f, indent=0, sort_keys=True)
    except OSError:
        pass


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-j", "--jobs", type=int, default=None)
    ap.add_argument("--timeout", type=int, default=3600)
    ap.add_argument("--junit", metavar="FILE", help="also write a JUnit XML summary to FILE")
    ap.add_argument("mode", nargs="*", default=["fast"])
    a = ap.parse_args()
    mode = a.mode[0] if a.mode and a.mode[0] in ("fast", "full", "times") else "suites"
    if mode == "times" and a.jobs is None:
        a.jobs = 1                                 # times are measured alone, not under load
    jobs_n = max(1, a.jobs or int(os.environ.get("KT_JOBS") or 4))
    env = dict(os.environ)
    env["GIT_OPTIONAL_LOCKS"] = "0"     # modules side by side run git status in this repo: no index.lock for reads
    # each module on its own: one that does not put the package on the path itself must still import it
    env["PYTHONPATH"] = os.pathsep.join([os.path.join(REPO, "python")] + [
        p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p])
    if jobs_n > 1:
        env.setdefault("KT_DECK_THREADS", "2")
        env.setdefault("OMP_NUM_THREADS", env["KT_DECK_THREADS"])     # other OpenMP tools
        # ngspice asks for the 8 threads its spinit sets, which side by side is many times slower than 2: a hard limit
        env.setdefault("OMP_THREAD_LIMIT", env["KT_DECK_THREADS"])
    run_dir = tempfile.mkdtemp(prefix="check.", dir=os.environ.get("TMPDIR") or "/tmp")
    groups = plan(mode, a.mode)
    times = load_times()
    jobs = [Job(label, t) for label, targets in groups for t in targets]
    order = sorted(jobs, key=lambda j: -times.get(j.target, 60.0))      # unknown modules count as a minute
    print("%d modules, %d at a time%s; logs in %s" % (
        len(jobs), jobs_n, ", %s deck threads each" % env["KT_DECK_THREADS"] if jobs_n > 1 else "", run_dir),
        flush=True)

    x_lane = threading.Semaphore(1)
    pending = {label: len(targets) for label, targets in groups}
    lock = threading.Lock()
    t_start = time.monotonic()

    def work(job):
        try:
            if job.x:
                with x_lane:
                    job.run(run_dir, a.timeout, env)
            else:
                job.run(run_dir, a.timeout, env)
        except OSError as e:             # a full disk, say: this module fails, the others still run
            job.ok, job.result = False, "could not run: %s" % e
        with lock:
            pending[job.label] -= 1
            if not job.ok:
                print("  FAILED %-40s %5.0fs  %s  -> %s" % (job.target, job.secs, job.result, job.log), flush=True)
            if pending[job.label] == 0 and mode != "times":
                print(line(job.label, [j for j in jobs if j.label == job.label], time.monotonic() - t_start),
                      flush=True)
        return job

    # X modules wait on one lane; start them first so they do not end up last behind it
    order.sort(key=lambda j: not j.x)
    with cf.ThreadPoolExecutor(jobs_n) as pool:
        list(pool.map(work, order))
    wall = time.monotonic() - t_start
    save_times(times, jobs)
    if a.junit:
        junit(a.junit, jobs)

    print("--")
    if mode == "times":
        for j in sorted(jobs, key=lambda j: -j.secs):
            print("%-44s %5.0fs  %s" % (j.target, j.secs, j.result))
    elif len(groups) > 1:
        for label, _ in groups:
            print(line(label, [j for j in jobs if j.label == label]))
    skips = [s for j in jobs for s in j.skips]
    if skips:
        print("-- skipped (%d)" % len(skips))
        for name, why in skips:
            print("  %s: %s" % (name, why))
    left = sum(j.leftover for j in jobs)
    if left:
        print("-- killed %d process(es) the modules left running: %s" % (
            left, ", ".join(j.target for j in jobs if j.leftover)))
    failed = [j for j in jobs if not j.ok]
    print("-- %.0fs wall, %.0fs of module time" % (wall, sum(j.secs for j in jobs)))
    if failed:
        print("FAILED (logs in %s)" % run_dir)
        return 1
    shutil.rmtree(run_dir, ignore_errors=True)
    print("passed")
    return 0


def line(label, jobs, _now=None):
    ran = sum(j.ran for j in jobs)
    skipped = sum(len(j.skips) for j in jobs)
    bad = [j for j in jobs if not j.ok]
    secs = sum(j.secs for j in jobs)
    result = ("FAILED (%d of %d modules)" % (len(bad), len(jobs)) if bad else "OK") + \
        " %d tests%s" % (ran, ", skipped=%d" % skipped if skipped else "")
    return "%-34s %5.0fs  %s" % (label, secs, result)


if __name__ == "__main__":
    sys.exit(main())
