# Testing klayout-tools

The tests run in the pinned iic-osic-tools 2026.11 image, which has KLayout, Magic, netgen, ngspice, xschem,
kpex and the open PDKs. One command runs them from a clean clone on any Linux machine with Docker and git.

## Run the tests

```sh
git clone https://github.com/uoftasic/klayout-tools.git && cd klayout-tools
scripts/test_in_docker.sh              # the fast tier: about a minute
scripts/test_in_docker.sh full         # every suite, then tests/verify
scripts/test_in_docker.sh gui sim      # named suites (folders under tests/, and verify)
scripts/test_in_docker.sh -j 2 full    # two test modules at a time instead of four
```

`scripts/test_in_docker.sh`:

- runs the image by its digest (`hpretl/iic-osic-tools@sha256:bc8a36ad…`, set in `scripts/in_image.sh`), as your
  user, with the repository mounted at `/repo`;
- uses klayout-magic-pcells from `KMP_REPO`, or a `../klayout-magic-pcells` checkout of the version `grain.xml`
  pins, or else clones that version into `out/kmp-<version>`;
- writes each run's module logs to `out/logs/check.*` (the folder is created when missing; the logs of modules
  that pass are removed) and a JUnit summary to `out/logs/junit.xml` (`KT_JUNIT` sets another path inside the
  repository);
- exits non-zero if any module failed.

A full run took 35 minutes on 6 cores with four modules side by side, and 72 minutes on the same machine while
other jobs kept it busy. Each module runs in its own process with its own `TMPDIR`; a module that takes longer than
an hour is stopped and counted as failed.

Inside the image (or any machine with the same tools), `scripts/check.sh` takes the same arguments, and
`scripts/check.sh --junit FILE` writes the summary. `scripts/check.sh times` runs every module alone and lists
them slowest first, to revise the fast tier.

**Read the skip list.** The output ends with every skipped test and the reason. A suite can pass while skipping
what matters: GUI tests skip without `xvfb-run`, Magic and netgen tests without the tools, the gf180mcuD cases
without that PDK, and the experimental Rust checks without `rustdrc` and `rustlvs`.

### The experimental Rust checks

RustDRC and RustLVS are not in the image. Build them with `scripts/install.sh --with-rust` (it needs Rust 1.100,
Cargo and Python 3.11 or newer), then point the tests at the two binaries:

```sh
src=~/.local/share/klayout-tools-src/RustEDA-rust-verify/.work/target
mkdir -p ~/rusteda-bin && cp "$src/RustDRC/release/rustdrc" "$src/RustLVS/release/rustlvs" ~/rusteda-bin/
RUSTEDA_BIN=~/rusteda-bin scripts/test_in_docker.sh lvs gui
```

`RUSTEDA_BIN` is one folder holding both binaries (copies, not links: the folder is mounted read-only in the
image and put on `PATH`). Without it, `tests.lvs.test_rust_vs_signoff` and the Live RustDRC GUI test skip.

### GUI tests

`tests/gui` drives KLayout under `xvfb-run` from a macro started on a timer. Each test runs KLayout with a KLayout
home of its own (`klayout_env` in `tests/gui/__init__.py`) whose Salt folder holds only klayout-tools and
klayout-magic-pcells. Other Salt packages stay out: the image bundles LayerShortcutsPlugin, which opens a modal
"Shortcut Conflict" box on sky130A views and would stop a timer-driven test until it times out.
`tests.gui.test_klayout_env` fails if a test starts the KLayout GUI without `klayout_env`.

The modules that start an X server run one at a time, beside the others.

## What the suites cover

| Suite | What it checks | Needs |
|---|---|---|
| `docs` | Relative links resolve, design docs cited from the roadmap, item IDs unique, the xschem contract's examples and fixtures | — |
| `core` | Action registry (no module reaches a menu item by path), overlay store, sidecars, the one-way import rule, `scripts/install.sh` (including `--with-rust` and `--rust-from` against stand-in repositories) | — |
| `pdk` | The rule tables against the PDKs' files, the layer properties | PDKs |
| `schematic` | xschem and SPICE import, connectivity, ECO, rooms, standard cells in rows, the xschem listener (message size cap at the boundary, the cap equal to the contract's) | Magic, xschem for some |
| `route` | The router and Move with routing on every reference design | Magic, netgen |
| `designs` | Reference designs: receipts, hierarchical signoff, CACE, fill, seal ring | Magic, netgen, ngspice |
| `gui` | Menus, sidebar and every action in KLayout; undo of each GUI edit (moves, arrays, rooms, Flatten selected instances in Manual mode); Run LVS against netlist in Manual mode; Live RustDRC | xvfb-run; RustDRC for one test |
| `power`, `matching`, `gen` | PWR_FINGER, HW_FET and their analysis; CC_ARRAY; GUARD_RING, VIA_STACK, METAL_MESH, VIA_WALL; DECAP | Magic, netgen |
| `lvs` | Both KLayout LVS decks, netgen result parsing (property errors read as a mismatch), RustDRC and RustLVS output parsing, and RustDRC and RustLVS against Magic DRC and netgen LVS on every reference design | Magic, netgen; RustDRC and RustLVS for one module |
| `pex` | kpex netlists | kpex |
| `sim` | Testbench configs (bindings, nested and extracted views, quoted includes, port case), the batch runner and its run records, failed `.meas` lines from a real ngspice run | ngspice for some |
| `verify` (`tests/verify/run.py`) | Live DRC clipping, tier 0 and the PDK deck as tier 1 | PDKs |

The fast tier (`FAST` in `scripts/run_tests.py`) is the modules that run in seconds with nothing skipped.

### Rust checks against the signoff engines

`tests.lvs.test_rust_vs_signoff` runs RustDRC and RustLVS on every layout with a committed signoff receipt
(`designs/<design>/<pdk>/<layout>.signoff.json`), all of them Magic DRC clean and LVS matched (by netgen, or for
`ota5t_cc` by the KLayout deck alone):

- RustDRC must be clean on each one, and must report the same rule as Magic for six errors seeded next to the 5T
  OTA (metal 1, metal 2 and li spacing, metal 1 and poly width, n-well width).
- RustLVS matches netgen on three reference designs (`ota5t` and `buck` on sky130A, `twophase`). `KNOWN_LVS`
  records each design's verdict and why the others differ, so a change either way fails the test until the table
  is updated.

## CI

`.github/workflows/plugins.yml` runs `scripts/test_in_docker.sh` in two jobs:

- **fast** on every push and pull request;
- **full** nightly, on manual dispatch, and on a pull request labelled `full-tests`.

Both upload their JUnit summary; a failed job also uploads the logs of the modules that failed.
`.github/workflows/signoff.yml` checks the committed signoff receipts on pull requests that touch designs.

## Add a test

1. Put it in the suite that matches the package: `tests/<suite>/test_<topic>.py`, a `unittest` module that runs
   alone with `python3 -m unittest tests.<suite>.test_<topic>`.
2. Skip, with a reason, when a tool or PDK is missing (`@unittest.skipUnless(shutil.which("magic"), "needs
   Magic")`), never pass silently.
3. Write temporary files under `tempfile.mkdtemp()` and remove them in `addCleanup`. The runner gives each module
   its own `TMPDIR`.
4. For GUI behaviour, write a macro `tests/gui/<topic>_gui.py` that does the work from a `QTimer`, writes its
   findings as JSON and ends with `os._exit`, and a `tests/gui/test_<topic>_gui.py` that runs it with
   `xvfb-run -a klayout -nc -e -rm <macro>` and `env=klayout_env(work, ...)`, then asserts on the JSON. A GUI
   edit is one undo step: assert that one `cm_undo()` restores the layout and leaves no undo step.
5. A reference design is a fixture: a test that fails on one points at a bug in the code, not at the design.
6. If the module runs in seconds with nothing skipped in the image, add it to `FAST` in `scripts/run_tests.py`.
7. Run it, then the fast tier: `scripts/test_in_docker.sh <suite>` and `scripts/test_in_docker.sh`.
