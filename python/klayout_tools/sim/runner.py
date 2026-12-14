"""A batch of ngspice runs (roadmap SIM-6), shared by ``sim.power_stage``'s sweeps and SIM-4's.

``run_many(decks)`` runs decks that are already written, side by side, and returns one ``Outcome`` per deck in
their order:

* **Smoke run.** Before the batch, the first deck that has to run is tried cut short: a transient analysis
  stops 1 ns after its first stored point (``tran``'s start time), in a copy next to the deck. If ngspice fails
  on it (a missing model, a bad include, a singular matrix at the start), the batch stops there with
  ``SmokeFailed``, rather than every job failing the same way after its full run. A deck with no transient
  analysis (AC, DC, an operating point) is quick: it runs in full, first and alone, as the smoke run.
* **One thread each, a memory cap.** Every run gets one ngspice thread (``sim.config.simulate``'s
  ``threads``) and ``memory_gb`` of address space (``RLIMIT_AS``, 3 GB by default), so one runaway deck fails
  alone.
* **Resume.** A deck whose last run record (``sim.record``) says it succeeded on the same deck and inputs is not
  run again: its measurements come from the record (``Outcome.resumed``). Resume matters most for
  extract-then-simulate sweeps, where kpex is the slow step and the decks stay the same.

A failing run does not stop the others; its ``Outcome.error`` says why, and its record has the ngspice lines.

    from klayout_tools.sim import runner
    outcomes = runner.run_many(decks, parallel=4)
    failed = [o for o in outcomes if not o.ok]
"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from klayout_tools.core.threads import tool_threads

from . import config as configs
from . import record

SMOKE_SPAN = 1e-9          # s: how long the smoke run's transient runs after its first stored point
MEMORY_GB = 3.0


class SmokeFailed(RuntimeError):
    pass


@dataclass
class Outcome:
    deck: str
    results: dict = field(default_factory=dict)
    error: str = None
    resumed: bool = False

    @property
    def ok(self):
        return self.error is None


_SCALE = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "k": 1e3, "meg": 1e6, "g": 1e9, "t": 1e12}
_NUM = re.compile(r"^([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(meg|[fpnumkgt])?[a-z]*$", re.I)


def spice_number(text):
    """A SPICE number with its scale suffix (``1n``, ``2.5meg``, ``10us``) as a float; ValueError otherwise."""
    m = _NUM.match(text.strip())
    if not m:
        raise ValueError("not a SPICE number: %r" % text)
    return float(m.group(1)) * _SCALE.get((m.group(2) or "").lower(), 1.0)


_TRAN = re.compile(r"^(\s*\.?tran\s+)(\S+)\s+(\S+)(.*)$", re.I)


def smoke_deck(deck, span=SMOKE_SPAN):
    """A copy of ``deck`` next to it whose transient analyses stop ``span`` after their first stored point, and
    whose measurements are dropped (they would fail on the short run): its path, or None when the deck has no
    transient analysis."""
    with open(deck) as f:
        lines = f.read().splitlines()
    out, cut = [], False
    for line in lines:
        m = _TRAN.match(line)
        if m:
            rest = m.group(4).split()
            start = 0.0
            if rest and not rest[0].lower().startswith("uic"):
                try:
                    start = spice_number(rest[0])
                except ValueError:
                    start = 0.0
            stop = spice_number(m.group(3))
            new_stop = min(stop, start + span)
            step = spice_number(m.group(2))
            line = "%s%s %s%s" % (m.group(1), "%.6g" % min(step, new_stop / 10), "%.6g" % new_stop, m.group(4))
            cut = True
        elif re.match(r"^\s*\.?meas(ure)?\b", line, re.I):
            continue
        out.append(line)
    if not cut:
        return None
    root, ext = os.path.splitext(deck)
    path = root + ".smoke" + (ext or ".spice")
    with open(path, "w") as f:
        f.write("\n".join(out) + "\n")
    return path


def _run(deck, timeout, memory_gb, require_results=True, before_run=None, failed_measures="error"):
    if before_run is not None:
        try:
            before_run(deck)
        except OSError as e:            # e.g. an old raw file that can't be removed: this run fails, the batch goes on
            return Outcome(deck, error="before the run: %s" % e)
    try:
        return Outcome(deck, configs.simulate(deck, timeout=timeout, threads=1, memory_gb=memory_gb,
                                              require_results=require_results, failed_measures=failed_measures))
    except RuntimeError as e:
        return Outcome(deck, error=str(e))


def run_many(decks, parallel=None, smoke=True, resume=True, memory_gb=MEMORY_GB, timeout=3600,
             require_results=True, before_run=None, failed_measures="error"):
    """Run ``decks`` (paths) as described above: [Outcome], in the order of ``decks``. Raises SmokeFailed when
    the smoke run fails (nothing else has run then). ``require_results=False`` accepts a run that measures
    nothing (a testbench whose output is its raw file). ``before_run(deck)`` is called just before each deck's
    full run (not for a resumed deck), e.g. to remove output files an earlier run left. ``failed_measures="drop"``
    leaves a failed ``meas`` out of a run's results instead of failing the run (``sim.config.simulate``)."""
    decks = [os.path.abspath(d) for d in decks]
    outcomes = [None] * len(decks)
    todo = []
    for i, deck in enumerate(decks):
        r = record.current(deck) if resume else None
        if r is not None:
            outcomes[i] = Outcome(deck, dict(r.get("results") or {}), resumed=True)
        else:
            todo.append(i)
    if todo and smoke:
        first = decks[todo[0]]
        short = smoke_deck(first)
        if short is None:                  # no transient: the full run is the smoke run
            o = _run(first, timeout, memory_gb, require_results, before_run, failed_measures)
            if not o.ok:
                raise SmokeFailed("the first run failed, so the batch stopped: %s" % o.error)
            outcomes[todo.pop(0)] = o
        else:
            try:
                configs.simulate(short, timeout=timeout, threads=1, memory_gb=memory_gb, record=False,
                                 require_results=False)
            except RuntimeError as e:
                raise SmokeFailed("the smoke run of %s failed, so the batch stopped: %s"
                                  % (os.path.basename(first), e)) from e
            finally:
                for p in (short, short + ".log"):
                    if os.path.exists(p):
                        os.remove(p)
    if todo:
        cores = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else (os.cpu_count() or 4)
        workers = min(len(todo), parallel or tool_threads(max(1, cores // 4)))      # KT_DECK_THREADS caps it
        with ThreadPoolExecutor(workers) as pool:
            def one(i):
                return _run(decks[i], timeout, memory_gb, require_results, before_run, failed_measures)
            for i, o in zip(todo, pool.map(one, todo)):
                outcomes[i] = o
    return outcomes
