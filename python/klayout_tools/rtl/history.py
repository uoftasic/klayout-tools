"""Run history and comparison for an RTL room (roadmap RTL-8).

Every LibreLane run the RTL tools start has its own folder in the layout's work folder (``<layout>.kt/rtl_*``).
``start`` writes ``kt_run.json`` there with what the run was for: room path, purpose (harden, estimate, pdn,
suggest, search), settings, box and pins. ``finish`` adds the outcome. ``runs`` lists a room's runs, newest first,
with the headline metrics LibreLane wrote, and ``compare`` lines two runs up: what changed in the inputs and how
the results moved. The folders stay where they are; deleting one removes it from the history.
"""

import json
import time
from pathlib import Path

RECORD = "kt_run.json"
# headline metrics, in the order shown: (key in LibreLane's metrics.json, label, format)
METRICS = (
    ("design__instance__area", "cell area µm²", "%.1f"),
    ("design__core__area", "core area µm²", "%.1f"),
    ("design__instance__utilization", "utilization", "%.3f"),
    ("timing__setup__ws", "setup slack ns", "%.3f"),
    ("timing__hold__ws", "hold slack ns", "%.3f"),
    ("route__wirelength", "wire length µm", "%.0f"),
    ("route__drc_errors", "routing DRC", "%d"),
    ("magic__drc_error__count", "Magic DRC", "%d"),
    ("klayout__drc_error__count", "KLayout DRC", "%d"),
    ("design__lvs_error__count", "LVS errors", "%d"),
    ("design__power_grid_violation__count", "power-grid violations", "%d"),
)


def _inputs(signature, size=None):
    """The box (or its size) and pins out of a run signature (``rtl.blocks._snapshot`` or ``estimate_key``)."""
    out = {}
    numbers = []
    if isinstance(signature, (list, tuple)):
        for item in signature:
            if isinstance(item, str) and item.startswith("(") and item.count(";") == 1:
                out.setdefault("box", item)
            elif isinstance(item, (int, float)) and not isinstance(item, bool):
                numbers.append(item)
            elif isinstance(item, (list, tuple)) and item and isinstance(item[0], (list, tuple)):
                out["pins"] = ["%s %s %s" % tuple(p[:3]) for p in item]
    if size is None and len(numbers) == 2:
        size = numbers
    if size is not None:
        out["size"] = "%g × %g" % tuple(size)
    return out


def start(work, path, purpose, settings, signature, size=None, now=None):
    """Record a run as it starts. ``size`` (w, h in µm) when the run's box differs from the room's (a search)."""
    record = dict(path=path, purpose=purpose, settings=settings, started=now if now is not None else time.time(),
                  **_inputs(signature, size))
    Path(work, RECORD).write_text(json.dumps(record, indent=1, default=str))
    return record


def finish(work, outcome, message="", now=None):
    """``outcome``: "accepted", "previewed", "failed" or "cancelled"."""
    file = Path(work, RECORD)
    record = json.loads(file.read_text()) if file.is_file() else {}
    record.update(outcome=outcome, message=message, finished=now if now is not None else time.time())
    file.write_text(json.dumps(record, indent=1, default=str))
    return record


def metrics(work):
    """LibreLane's metrics for the run: the final ones, else those of the last step that wrote any."""
    runs = Path(work, "runs")
    final = sorted(runs.glob("*/final/metrics.json"))
    files = final or sorted(runs.glob("*/*/state_out.json"))
    for file in reversed(files):
        try:
            data = json.loads(file.read_text())
        except (OSError, ValueError):
            continue
        data = data.get("metrics", data)
        if isinstance(data, dict) and data:
            return data
    return {}


def runs(parent, path):
    """[record] of the room's runs in ``parent``, newest first; each has "work" and "metrics" added."""
    out = []
    for file in Path(parent).glob("rtl_*/" + RECORD):
        try:
            record = json.loads(file.read_text())
        except (OSError, ValueError):
            continue
        if record.get("path") != path:
            continue
        record["work"] = str(file.parent)
        record["metrics"] = metrics(file.parent)
        if "outcome" not in record:
            record["outcome"] = "running or stopped"
        out.append(record)
    return sorted(out, key=lambda r: r.get("started", 0), reverse=True)


def _when(t):
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(t)) if isinstance(t, (int, float)) else "?"


def _value(m, key, fmt):
    v = m.get(key)
    return fmt % v if isinstance(v, (int, float)) else "—"


def table(records):
    """Text: one line per run, newest first."""
    lines = []
    for r in records:
        m = r["metrics"]
        took = r.get("finished", 0) - r.get("started", 0) if "finished" in r else None
        lines.append("%s  %-8s %-18s %s%s" % (
            _when(r.get("started")), r.get("purpose", "?"), r.get("outcome", "?"),
            "  ".join("%s %s" % (label, _value(m, key, fmt)) for key, label, fmt in METRICS[:4] if key in m),
            "  (%.0f min)" % (took / 60) if took else ""))
        if r.get("message"):
            lines.append("    " + r["message"])
        lines.append("    " + r["work"])
    return "\n".join(lines) or "No runs recorded for this room."


def compare(a, b):
    """Text comparing run ``a`` (older) with run ``b`` (newer): changed inputs, then the metrics side by side."""
    lines = ["%s %s  →  %s %s" % (_when(a.get("started")), a.get("purpose"), _when(b.get("started")),
                                  b.get("purpose"))]
    sa, sb = a.get("settings") or {}, b.get("settings") or {}
    for k in sorted(set(sa) | set(sb)):
        if sa.get(k) != sb.get(k):
            lines.append("setting %s: %s → %s" % (k, sa.get(k, "—"), sb.get(k, "—")))
    for k in ("box", "size"):
        if a.get(k) != b.get(k):
            lines.append("%s: %s → %s" % (k, a.get(k, "—"), b.get(k, "—")))
    pa, pb = set(a.get("pins") or []), set(b.get("pins") or [])
    if pa != pb:
        moved = sorted({p.split(" ")[0] for p in pa ^ pb})
        lines.append("pins changed: " + ", ".join(moved[:12]) + (" ..." if len(moved) > 12 else ""))
    if len(lines) == 1:
        lines.append("same inputs")
    ma, mb = a["metrics"], b["metrics"]
    for key, label, fmt in METRICS:
        if key in ma or key in mb:
            va, vb = ma.get(key), mb.get(key)
            delta = ""
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)) and va != vb:
                delta = "  (%+g)" % float(fmt % (vb - va)) if "d" not in fmt else "  (%+d)" % (vb - va)
            lines.append("%-22s %12s %12s%s" % (label, _value(ma, key, fmt), _value(mb, key, fmt), delta))
    return "\n".join(lines)
