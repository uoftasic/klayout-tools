"""Compare fresh and persistent KLayout and Magic on identical OTA edit clips."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import perf_counter

import klayout.db as db

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(REPO / "python"))

from klayout_tools.verify import deck, engine, pdk, results  # noqa: E402


def run(command, env=None, payload=None):
    start = perf_counter()
    proc = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          input=payload, text=True, timeout=120, check=True)
    rows = [line.split()[1:] for line in proc.stdout.splitlines() if line.startswith("LV_RESULT ")]
    return perf_counter() - start, rows


def make_jobs(pdk_name, work):
    layout = db.Layout()
    layout.read(str(REPO / "designs" / "ota5t" / pdk_name / "ota5t.gds"))
    top = layout.top_cell()
    metal = (68, 20) if pdk_name == "sky130A" else (34, 0)
    shapes = top.shapes(layout.layer(*metal))
    x = top.dbbox().right + 3
    shapes.insert(db.DBox(x, 0, x + 1, 1))
    shapes.insert(db.DBox(x + 1.1, 0, x + 2, 1))
    # The clean wire crosses the clip boundary.
    shapes.insert(db.DBox(x - 4, 3, x + 8, 4))
    window = db.DBox(x - 1, -1, x + 4, 5)
    jobs = []
    for state in ("gap", "repaired", "gap_again"):
        if state == "repaired":
            bridge = shapes.insert(db.DBox(x + 0.9, 0, x + 1.2, 1))
        if state == "gap_again":
            bridge.delete()
        folder = work / state
        folder.mkdir()
        jobs.append(engine.prepare(layout, top, window, pdk_name, str(folder), tiers=(1,)))
    return jobs


def signature(markers):
    return sorted((name, str(shape)) for name, shape in markers)


def magic_reports(jobs, rows):
    reports = []
    for job, (elapsed, scale) in zip(jobs, rows, strict=True):
        markers = []
        for line in (Path(job["work"]) / "magic.tsv").read_text().splitlines():
            rule, *coordinates = line.split("\t")
            markers.append((rule, db.DBox(*(int(v) * float(scale) for v in coordinates))))
        reports.append((float(elapsed), results.keep(markers, job["window"], job["cbox"], job["band"])))
    return reports


def benchmark(pdk_name, work):
    jobs = make_jobs(pdk_name, work)
    fresh_times, fresh_reports = [], []
    for job in jobs:
        elapsed, _ = run(job["cmd"])
        fresh_times.append(elapsed)
        fresh_reports.append(signature(deck.read_report(job["report"])))
        Path(job["report"]).unlink()
    payload = "".join(json.dumps(deck.worker_request(job)) + "\n" for job in jobs)
    total, rows = run(["klayout", "-b", "-r", deck.WORKER_PATH], payload=payload)
    for job, fresh, (code, _) in zip(jobs, fresh_reports, rows, strict=True):
        if code != "0" or signature(deck.read_report(job["report"])) != fresh:
            raise RuntimeError("Persistent KLayout report differs from fresh run")
    klayout = [engine.finish(job)[1] for job in jobs]
    if not klayout[0] or klayout[1] or signature(klayout[0]) != signature(klayout[2]):
        raise RuntimeError("KLayout did not detect, clear, and detect the seeded gap")

    kmp = Path(os.environ.get("KMP_REPO", REPO.parent / "klayout-magic-pcells")).resolve()
    rc = Path(pdk.PDK_ROOT) / pdk_name / "libs.tech" / "magic" / (pdk_name + ".magicrc")
    env = dict(os.environ, KMP_TCL_DIR=str(kmp / "python/klayout_magic_pcells/tcl"),
               PDK=pdk_name, PDKPATH=str(rc.parents[2]), PDK_ROOT=pdk.PDK_ROOT)
    magic_command = ["magic", "-dnull", "-noconsole", "-rcfile", str(rc), str(HERE / "bench_magic.tcl")]
    magic_fresh_times, magic_fresh_reports = [], []
    for job in jobs:
        elapsed, fresh = run(magic_command, dict(env, LV_DIRS=job["work"]))
        magic_fresh_times.append(elapsed)
        magic_fresh_reports.extend(magic_reports([job], fresh))
        (Path(job["work"]) / "magic.tsv").unlink()
    magic_total, rows_magic = run(magic_command, dict(env, LV_DIRS="\n".join(job["work"] for job in jobs)))
    magic = magic_reports(jobs, rows_magic)
    if [signature(m) for _, m in magic] != [signature(m) for _, m in magic_fresh_reports]:
        raise RuntimeError("Persistent Magic report differs from fresh run")
    if not magic[0][1] or magic[1][1] or signature(magic[0][1]) != signature(magic[2][1]):
        raise RuntimeError("Magic did not detect, clear, and detect the seeded gap")
    return {
        "pdk": pdk_name,
        "states": [Path(job["work"]).name for job in jobs],
        "klayout": {"fresh_seconds": fresh_times, "in_process_seconds": [float(row[1]) for row in rows],
                    "batch_seconds": total, "rules": [sorted({name for name, _ in ms}) for ms in klayout]},
        "magic": {"fresh_seconds": magic_fresh_times, "in_process_seconds": [t for t, _ in magic],
                  "batch_seconds": magic_total, "rules": [sorted({name for name, _ in ms}) for _, ms in magic]},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdk", choices=("sky130A", "gf180mcuD"))
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="live_drc_bench_") as folder:
        print(json.dumps(benchmark(options.pdk, Path(folder)), indent=2))
