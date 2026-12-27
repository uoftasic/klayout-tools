# Live verify

Live DRC for KLayout, in this package
(`python/klayout_tools/verify`, autorun macro `pymacros/klayout_tools.lym`).

## Use

klayout-tools > More tools > Verify (Live DRC is also in the top-level menu):

| Entry | Key | What it does |
|---|---|---|
| DRC visible area | Ctrl+Alt+D | Checks the view. Tier 0 (in-process width/space) at once, then the PDK's KLayout deck in the background. Opens the Marker Browser on "Live DRC" |
| Live DRC | Ctrl+Alt+L | On/off. Tier 0 checks the changed area right after an edit made in KLayout or with a tool of this package, and at the latest on the next look at the visible geometry, every 150 ms. The deck waits for one quiet poll. The checked area is at least 5 um across, plus a 2 um halo. Markers elsewhere stay |
| Clear live DRC markers | | Clears the overlays and Live DRC entries in the Marker Browser. Discards checks already in flight. |

Live updates replace markers near the changed geometry. When a move spans several devices, the old and new
positions each get a check halo, and markers between them stay as they were. **DRC visible area** checks the
whole viewport, including pads away from the edit.

Violations are drawn in red on the canvas: the two edges that are too close, or the outline of the shape where a rule
reports one. Those that an edit brought have bold edges, until the first edit after the deck has reported them; the
others have thin ones. Zoom in for the details:

- a label with the measured and the smallest allowed value for tier 0 (`met1 space 0.10 (min 0.14)`), or the short rule
  name and the measured value for the deck (`m1.2 0.10`). Where labels would overlap, new violations get theirs first;
- for tier 0, a dashed line, black or white against the background, where one of the two edges would have to be: the one
  that was drawn or moved last. It is the nearest place that satisfies this rule between these two edges, and says
  nothing about other shapes near it. A corner-to-corner gap has none, since there are many ways out.

The Marker Browser shows the results with categories `T0 <layer> width/space < x` and `T1 <deck rule>`. A tier-0 entry
also has the measured value; its category stays the same from check to check. The PDK is the layout's technology, then
`$PDK`: sky130A (`sky130A_mr.drc`) and gf180mcuD (`gf180mcu.drc`, decks=all,-density, variant D).

The Layout sidebar's **Verify** tab shows when the deck is queued, running, or running in a fresh
process. If the deck is unavailable, its process fails, or its report is missing or unreadable,
Verify shows the reason alongside the available results.
The last completed deck results remain available during a refresh. When refreshed results still
contain the selected violation, the sidebar keeps it selected without changing the viewport.

![Two met2 boxes too close to the wiring of the 5T OTA: the right one was just drawn](../img/live_drc.png)

## Layout limits

A shared tapeout often keeps the top metals for itself or rules out some devices. **klayout-tools > More tools >
Verify > Layout limits...** sets both for the open layout: the highest metal it may use, and cell names that are not
allowed (separated by commas, `*` and `?` as wildcards, any case: `*cap_mim*, HW_FET`). A MIM capacitor whose top plate
is contacted above the highest metal is outside the limits too: with met3 as the highest metal, sky130A's
`cap_mim_m3_1`, which needs met4.

| Tool | With limits set |
|---|---|
| Route tool, Route all, Move with routing and the other routing tools | Stop at the highest metal |
| Flight lines | End on metals up to the highest one; a terminal only above it is listed as having no routing access |
| VIA_STACK, VIA_WALL | The form shows the error icon on a top metal above the limit. The cell is still drawn |
| Via wall around selection, Metal mesh | The wall goes up to the highest metal or its usual top, whichever is lower; a mesh layer above the limit is refused |
| Place cell | Leaves out generator cells that are not allowed |
| Import, Update from schematic | Place a device that is not allowed, and list it in the report |
| Live DRC, DRC visible area | Mark shapes above the highest metal, the cuts leading to them, and devices that are not allowed (`T0 limits: ...`) |

The limits are one undo step and are saved with the layout, under `limits` in its sidecar (`<layout>.kt.json`), which is
also written for a layout without a schematic. RTL hardening does not read them: the straps of a hardened block above
the highest metal are marked like any other shape. From Python:

```python
from klayout_tools import pdk
from klayout_tools.schematic.session import Session
from klayout_tools.verify import limits

table = pdk.get("sky130A")
Session().set_limits(layout, table, "met3", ["*cap_mim*"], path="top.gds")     # writes top.gds.kt.json
limits.check(layout, cell, table)                                              # [(rule, shape)], the whole cell
```

## How a check works

1. **Clip.** `clip.py` flattens the area plus the halo into a temporary
   cell.
2. **Tier 0.** `tier0.py` runs Region width/space checks, in a few
   milliseconds. They measure as both decks do, corner to corner too
   (Euclidian): two squares diagonally apart, or a neck between two inner
   corners.
3. **Tier 1.** The GUI writes the clip as GDS and sends it to one persistent
   `klayout -b` process per PDK. Each request runs the PDK deck from scratch
   inside that process. If the worker fails, the GUI retries with a fresh
   process and uses that path for subsequent checks in the session.
4. **Filter.** `results.py` keeps markers that touch the area and drops
   those within half a halo of the clip's edge, because cutting the
   layout causes those.
5. **Dirty area.** `core/dirty.py` XORs the view's geometry against the
   previous snapshot. KLayout has no "layout changed" event, so polling
   the geometry catches every kind of edit. `core/edits.py` saves the wait
   for most of them: KLayout's editor hooks tell of a box, path, polygon or
   instance drawn, moved or partially edited, its Edit menu of undo, delete,
   paste and the like, and the tools of this package of their own edits.
   Scripts are left to the polling.

## Design rules

- All external processes run asynchronously (QProcess); never block the GUI thread.
- Write temporary GDS inside the container file system, not on Windows mounts.
- Results go to one report database, tagged by tier (0 = in-process Region, 1 = PDK KLayout deck, 2 = Magic).
- For tier 2: one long-lived Magic per PDK (`magic -dnull -noconsole`) fed Tcl on stdin, never one per check.

## Tests

```
klayout -b -r tests/verify/run.py    # or python3 tests/verify/run.py
tools/verify/gui_check.sh            # the GUI under Xvfb (uses tools/screenshots/qtdrive.py)
```

## Performance and remaining work

The remaining live DRC work is VER-1 in the [roadmap](../ROADMAP.md); large layouts are VER-2.

Baseline before the 150 ms polling change, measured on the 5T OTA (sky130A):

| Step | Time |
|---|---|
| Waiting for the edit to settle (1 s polling, then one more look with no change) | 1–2 s |
| Tier 1: starting a fresh `klayout -b` | 1.45 s |
| Tier 1: the deck itself on a 6 x 6 um clip | about 0.5 s |
| Tier 0: in-process width/space | 3 ms |
| Change detection (snapshot) | about 1 ms |

**Reach target: 0.2 s from a committed edit to visible DRC feedback, with updates at 5 Hz during repeated edits.**
On the routed OTA, introduce and remove a metal spacing error. Measure from each edit to the marker appearing
or clearing. Repeat at five edits per second and report the 95th-percentile latency and the actual update rate.
Time each engine separately to see which checks can sustain that rate.

1. **Tier 0 at once (implemented).** Tier 0 runs when an edit is told of, and a 150 ms poll leaves time for clipping,
   checking and painting within the 200 ms target for the others. It runs while the deck is busy and prepares its clip
   in memory.
2. **A persistent deck worker (implemented).** The GUI keeps a `klayout -b` process per PDK and submits one
   clip at a time. On both PDKs, the same process reproduced the fresh-process reports for a gap,
   its repair and the reopened gap.
3. **Evaluate Magic alongside KLayout.** The same sequence also passed in one Magic process on both PDKs
   using the dependency's DRC setup. Extend the comparison to via enclosure, contact spacing, minimum area
   and clips with interacting geometry across the edge before choosing which live checks Magic should run.
4. **Only the part of the deck that matters.** The decks have switches by layer group (feol, beol, offgrid):
   when only metal changed, run beol.
5. **A wider tier 0.** More in-process checks from the rule table (`klayout_tools.pdk`): via and contact enclosure,
   minimum area, notches, the wide-metal spacing; so the everyday mistakes show at once and the deck confirms.

### Worker and responsiveness benchmark

On a routed sky130A OTA with a seeded metal1 gap, the 150 ms polling baseline observed all 40 marker
appear/clear transitions at 5.04 Hz. Tier 0 p95 was 145 ms, with a 181 ms maximum from the geometric edit to
marker publication in the offscreen GUI.
With the worker enabled, all 40 updates arrived at 4.97 Hz, with 155 ms p95 and a 218 ms maximum.

From the click that ends a box drawn with KLayout's Box tool, or from Edit > Undo, to the tier-0 markers and to the end
of the connectivity check, in the GUI under Xvfb (40 edits each, median and 95th percentile, Dec 26, 2026, KLayout
0.30.14):

| | Polling only | Told of the edit |
|---|---|---|
| 5T OTA, tier 0 | 91 ms, 155 ms | 42 ms, 55 ms |
| 5T OTA, tier 0 after Undo | 96 ms, 155 ms | 55 ms, 68 ms |
| 5T OTA, connectivity | 250 ms, 300 ms | 33 ms, 41 ms |
| Buck, tier 0 | 352 ms, 432 ms | 379 ms, 581 ms |
| Buck, connectivity | 455 ms, 542 ms | 108 ms, 764 ms |

On the buck, finding out where the edit was takes about 250 ms of this, because the whole visible layout is flattened
for it (VER-2); the connectivity check now comes first. A connectivity check that takes longer than 100 ms still waits
for a quiet poll, so that a burst of edits costs one check.

| PDK | KLayout fresh, including startup | KLayout warm, deck and report | Magic warm, read/check/report |
|---|---|---|---|
| sky130A | 3.1–4.4 s | 0.86–0.90 s | 2–3 ms |
| gf180mcuD | 5.4–5.6 s | 2.94–2.99 s | 1.4–1.5 ms |

These timings cover one short sequence per PDK. The warm measurements exclude process startup and GUI
overhead. Both engines caught the same seeded spacing error and cleared it on repair. The clipped clean wire
produced no retained markers in this test. Rule coverage still needs a broader comparison.

```sh
python3 tools/verify/benchmark_decks.py sky130A
python3 tools/verify/benchmark_decks.py gf180mcuD
QT_QPA_PLATFORM=offscreen PDK=sky130A LV_BENCH_OUT=/tmp/live-drc-timing.json \
  klayout -e -rm pymacros/klayout_tools.lym -rm tools/verify/benchmark_gui.py
```

**Markers.** Red stays the only colour, because the layers already use most of them. What a marker says beyond its place
is in the line width (new or old), the dashed line and the label; `verify/marks.py` has the geometry.

**While moving.** The native KLayout Move commits its geometry on release, and Live DRC checks it then. [Move Routed](routing.md#move-routed) previews a linked device and route changes on a copy of the layout
using local routing checks. On commit, live DRC checks the edited areas as usual. Verification of Move Routed
on working layouts is deferred.

## Further

- An on-demand LVS panel: extract, netgen, and a mismatch list that
  cross-highlights nets.
- **IHP SG13G2 live DRC (PDK-1; SG13CMOS5L is in the backlog).** For each PDK, map the KLayout technology name, add
  tier-0 widths and spacings to the shared rule table, and configure the KLayout deck and clip halo. Exercise the
  Magic worker experiment on each PDK too. Verify a seeded metal spacing error appears and clears after repair,
  compare clipped results to a whole-cell run of the same engine, and record latency for each PDK.

## Experimental Rust checks

Install the optional checkers with `scripts/install.sh --with-rust`, or register a built RustEDA checkout
with `scripts/install.sh --rust-from /path/to/RustEDA`. The installer records both executable paths in
`${KLAYOUT_HOME:-~/.klayout}/klayout-tools/rust-tools.json`. Without this file the actions look for the
executables on `PATH`.

Open **klayout-tools → More tools → Verify → Experimental Rust**. The Layout sidebar has the same group under
**Verify**, or under **Manual layout** in Manual mode. **Run RustDRC** and **Run RustLVS…** each run once
in the background on a copy of the active cell. The regular verification actions keep their existing engines.

For automatic checks, turn on **Live RustDRC** in **Experimental Rust**. It replaces
the standard live mode until you turn it off or select **Live DRC** again. It checks the full active cell
hierarchy after edits settle, so rules have the surrounding geometry. Pan and zoom alone do not trigger a
check. Results appear in the Live DRC marker database and the sidebar's DRC filter under **RustDRC**.
The mode keeps the last successful markers if a check fails and discards results if the cell changed while
the check was running. **DRC visible area** and sign-off still use their regular engines.

The live Rust mode uses the existing geometry polling. An in-place edit in a large cell can go undetected
if it preserves that cell's per-layer shape counts and bounds. Toggle the mode off and on to check again.
Snapshot export still runs in KLayout. RustDRC checks the snapshot in a background process, so export time
and the size of the layout matter for interactive responsiveness.

RustDRC runs its native main rule suite and opens violations in KLayout's Marker Browser. RustLVS compares
against the linked schematic, or prompts for a SPICE/CDL reference in Manual mode. It uses its own PDK setup
for device extraction and comparison. The status bar reports the outcome, elapsed time, and run directory.
That directory holds the JSON report, stderr log and, for DRC, the marker database.

RustLVS reads a reference netlist differently from netgen and the KLayout decks: a W or L without a unit is in
metres, and W is the width of one finger. The PDK netlists give microns without a unit and W as the total of all
fingers. So RustLVS gets a converted copy in its run directory (`rustlvs_reference.spice`), for a linked schematic, a
netlist picked in Manual mode and the command below alike:

- W and L get their units, from `.option scale` when the netlist sets one, and W is divided by `nf`. Expressions are
  worked out; one that names parameters is passed on in the same terms.
- Transistors keep W, L, `nf` and `m` only. A block's own W is left alone.
- Files the reference includes are copied in.
- When the reference uses standard cells it does not define, the PDK's CDL for their library goes along, converted
  the same way (`stdcells.cdl`, passed as `--cell-cdl`).

The reference itself is not changed. A netlist that already gives W per finger is not recognised as such and would be
divided again. A parameter in microns where others have a unit (`WN=4` beside `WN=4u`) stops the run with the device's
name. IHP netlists are passed on as they are.

The checks run with the layout's own technology. RustLVS refuses a layout whose technology differs from its linked
schematic's.

On the reference designs (RustEDA a8486dd), RustLVS agrees with netgen on `ota5t` and `buck` (sky130A) and on
`twophase` (standard cells). It does not on the others, for reasons in RustLVS:

| Design | RustLVS | Why |
|---|---|---|
| `bandgap`, `ldo` (sky130A) | unverified | no model for `sky130_fd_pr__res_xhigh_po_0p35` |
| `ldo` (gf180mcuD) | unverified | no model for `ppolyf_u_1k` |
| `ota5t`, `buck` (gf180mcuD) | mismatch | each nfet's body is extracted as a net of its own, not the substrate |
| `ota_miller`, `cdac6` | mismatch | the MIM capacitors are not extracted, and their two plates become one net |
| `buck_hw` | mismatch | SW and PGND are extracted as one net through the HW_FET waffle |
| `buck_ctrl`, `mixed_top` | mismatch | no black boxes: it extracts the hardened RTL macro's transistors, which the reference leaves as an empty subcircuit |
| `ota5t_cc` | mismatch | it keeps the dummy devices, which only the KLayout deck drops |

Run the SKY130 OTA examples from the repository root:

```sh
PYTHONPATH=python python3 -m klayout_tools.verify.rust drc designs/ota5t/sky130A/ota5t.gds \
  --top ota5t --pdk sky130A
PYTHONPATH=python python3 -m klayout_tools.verify.rust lvs designs/ota5t/sky130A/ota5t.gds \
  --top ota5t --pdk sky130A --schematic designs/ota5t/sky130A/ota5t.spice
```

Use `--work DIR` to place the run directory under a specific parent. The command returns 0 for clean or matched,
1 for violations or a mismatch, and 2 for an unverified run or tool error. [RustDRC CLI](https://lab-emi.github.io/RustEDA/modules/rustdrc/cli/) · [RustLVS CLI](https://lab-emi.github.io/RustEDA/modules/rustlvs/cli/)

In seven sequential rounds on this SKY130 OTA, RustDRC took a median of 0.125 s (range 0.083–0.271 s)
and RustLVS took 0.183 s (range 0.097–0.281 s). Magic DRC took 1.095 s and Magic extraction plus Netgen
took 0.619 s. The runs used the same GDS and included process startup and report handling. RustDRC's rule
coverage differs from the sign-off decks.
