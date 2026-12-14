"""Run records (roadmap SIM-6): every ngspice run writes ``<deck>.run.json`` next to its deck.

A record holds what is needed to trust a result later, or to tell that it is stale:

* ``status`` (``ok`` or ``failed``), ``exit_code``, ``seconds``, the UTC ``date`` and, when it failed, ``error``
  (the ngspice lines that say why);
* ``results``: the measurements (``{name: value}``), so a resumed batch can reuse them without running again;
* ``deck``: its path, size and SHA-256, and ``inputs``: the same for every file the deck and its cells file
  include (``.include``, ``.lib``, ``.inc``), so a changed model library or netlist shows;
* ``views``: the view each cell instance was simulated in (``{instance path: view}``, from ``sim.config``'s
  header line), which is what SIM-1 makes variable;
* ``versions``: ngspice, kpex (when a view is extracted), klayout-tools, git and the image, as signoff receipts
  record them (``verify.receipt``).

Records are written atomically (a temporary file, then ``os.replace``), so a batch that is killed never leaves a
half-written one that ``sim.runner`` would take for a finished run.
"""

import datetime
import functools
import json
import os
import re

import klayout_tools
from klayout_tools.verify import receipt as rc

SCHEMA = 1
SUFFIX = ".run.json"
_INCLUDE = re.compile(r"^\s*\.(?:include|inc|lib)\s+(\"[^\"]+\"|'[^']+'|\S+)", re.I | re.M)
VIEWS_PREFIX = "* views: "


def path_of(deck):
    return deck + SUFFIX


def includes(deck):
    """The files ``deck`` includes, and those its included files of the same run include (one level: the
    ``sim.config`` cells file next to the deck), as absolute paths that exist."""
    out, seen = [], set()
    todo = [(os.path.abspath(deck), 0)]
    while todo:
        path, depth = todo.pop(0)
        try:
            with open(path, errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        for m in _INCLUDE.finditer(text):
            inc = m.group(1).strip("\"'")
            inc = inc if os.path.isabs(inc) else os.path.join(os.path.dirname(path), inc)
            inc = os.path.normpath(inc)
            if inc in seen or not os.path.isfile(inc):
                continue
            seen.add(inc)
            out.append(inc)
            if depth == 0 and os.path.dirname(inc) == os.path.dirname(os.path.abspath(deck)):
                todo.append((inc, 1))
    return out


def views(deck):
    """{instance path: view} from the header ``sim.config.assemble`` writes, or {} for a deck written by hand."""
    try:
        with open(deck, errors="replace") as f:
            for _, line in zip(range(10), f):         # the header: title, config, cells include, views
                if line.startswith(VIEWS_PREFIX):
                    return json.loads(line[len(VIEWS_PREFIX):])
    except (OSError, ValueError):
        pass
    return {}


@functools.lru_cache(maxsize=None)
def _tools(extracted):
    out = {"ngspice": rc._first_line(["ngspice", "-v"], r"ngspice-(\S+)")}
    if extracted:
        out["kpex"] = rc._first_line(["kpex", "--version"], r"(\d+\.\d+(?:\.\d+)?\S*)")
    return out


def versions(extracted=False):
    """Tool versions (ngspice, and kpex when ``extracted``; looked up once per process), klayout-tools, the git
    revision and the image."""
    out = dict(_tools(bool(extracted)))
    out.update(klayout_tools=klayout_tools.__version__, git=rc.git_revision(),
               image=os.environ.get("KMP_IMAGE") or os.environ.get("IIC_OSIC_TOOLS_VERSION"))
    return out


def build(deck, results, exit_code, seconds, error=None, root=rc.REPO, measure_errors=()):
    """A record of one run of ``deck``. ``measure_errors``: ngspice's lines for each ``meas`` that failed in a run
    that left failed measurements out (``sim.config.simulate``)."""
    seen = views(deck)
    return {
        "schema": SCHEMA,
        "status": "ok" if error is None else "failed",
        "exit_code": exit_code,
        "checked_measure_errors": True,
        "seconds": round(seconds, 3),
        "date": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "error": error,
        "results": results,
        "measure_errors": list(measure_errors),
        "deck": rc.file_record(deck, root),
        "inputs": [rc.file_record(p, root) for p in includes(deck)],
        "views": seen,
        "versions": versions(extracted=any(v != "schematic" for v in seen.values())),
    }


def write(deck, record):
    return rc.write(path_of(deck), record)


def read(deck):
    """The record of ``deck``'s last run, or None (none, unreadable, or another schema)."""
    try:
        with open(path_of(deck)) as f:
            r = json.load(f)
    except (OSError, ValueError):
        return None
    return r if r.get("schema") == SCHEMA else None


def current(deck):
    """The record of ``deck``'s last run when that run succeeded on the deck and inputs as they are now, else
    None: what ``sim.runner`` resumes from."""
    r = read(deck)
    if r is None or not r.get("checked_measure_errors") or r.get("status") != "ok" or not os.path.isfile(deck):
        return None
    if rc.sha256(deck) != r["deck"]["sha256"]:
        return None
    for inp in r.get("inputs", []):
        path = inp["path"] if os.path.isabs(inp["path"]) else os.path.join(rc.REPO, inp["path"])
        if not os.path.isfile(path) or rc.sha256(path) != inp["sha256"]:
            return None
    return r
