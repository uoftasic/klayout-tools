# Live checks that stay fast on large layouts

Roadmap: **VER-2**; investigation **S-3** (the open question at the end).

Status:

- **Step 1 done:** `dirty.fingerprint` gates both live ticks. The buck's idle tick went from about 400 ms to
  about 15 ms (SDL) and about 8 ms (Live DRC).
- **Step 2 done:** live connectivity checks right after an edit that KLayout or a tool tells of (`core/edits.py`), if
  the last check took up to 100 ms, else on the first quiet tick after it.
- **Step 3.1 done:** no merging up front in `extract`. The buck check went from about 430–540 ms to about
  250–350 ms, same results.
- **Step 3.2 dropped:** hierarchical extraction is unsafe; see below.
- **Step 3.3 done:** the check extracts over cached cell abstracts (`sdl/abstract.py`). The buck's
  extraction went from about 45k to 5k shapes and is about 5x faster; the check is about 190 ms on a busy
  machine, where the flat one took 0.5-0.9 s. Same results.
- **Next:** step 3.4 (cache terminals), then measure again before considering step 4.

Measured with `tools/schematic/bench_live.py` (headless, KLayout 0.30.12).

## Why

The hierarchical inverter and the 5T OTA feel instant; the buck converter is laggy with Live connectivity (and
Live DRC) on, **even when nothing is being edited**.

## What is slow

The buck holds 45k shapes, but only 309 are in the top cell (the wiring). The rest sit in the two power FETs
(`PWR_FINGER`, about 18k shapes) and the larger device PCells, and they are almost all contact and via arrays:
licon 10k, mcon 12k, via 9k, via2 7k.

| Step (buck) | Time | Runs |
|---|---:|---|
| `dirty.snapshot` (flattens and merges every layer of the whole cell) | ~235 ms | **every 150 ms tick** |
| `dirty.changed` (XOR of two snapshots), with no edit | ~160 ms | **every 150 ms tick** |
| `port_terminals`, `rooms.outlines`, `session.link`, `stale` | < 1 ms | every tick |
| `check`: `terminals` | ~23 ms | after an edit |
| `check`: `extract` (flat regions, `.merged()`, `LayoutToNetlist`) | ~600 ms | after an edit |
| `check` total | 650–1350 ms | after an edit |

For comparison, the whole OTA tick is 6 ms and its check is 10 ms.

The tick takes about **400 ms but runs every 150 ms**. The Qt event loop is never idle, so panning, zooming and
selection all stutter all the time (`sdl/ui.py` `_tick`). Live DRC has the same pattern (`klayout_tools.verify/ui.py`
`_tick`): it snapshots the visible area plus its halo on every tick. The buck is 234 um wide, under the 300 um
`MAX_VIEW_UM` limit, so at zoom-fit it flattens the whole design too. With both live modes on, the GUI does
roughly 0.8 s of work per 150 ms.

After an edit, a single check blocks the GUI for 0.6 to 1.3 s. A drag-and-drop edit sequence can start several of
them, one after another.

The cost grows with **flat shape count**, which is dominated by cut arrays inside device cells that the user never
edits.

## Plan, by return on effort

### 1. Cheap "did anything change?" gate before any snapshot (fixes idle lag)

Before `dirty.snapshot`, compute a fingerprint of the active cell. Only when the fingerprint changes, do the
existing snapshot and diff, or just run the check.

- The top cell's own shapes: a hash of every shape (309 on the buck; well under 1 ms, measured 0.3 ms for the
  regions).
- Its instances: `(cell_index, cplx_trans, na, nb, ...)`. This catches moves, rotations, PCell parameter changes
  (new variant cell), adds and deletes.
- Child cells: `(shape count, bbox)` per cell, cached by cell index. Generated device cells are replaced, not
  edited, when parameters change. Edit-in-place inside a big child cell that keeps its count and bbox would be
  missed. Close that gap by hashing children's shapes fully below a size limit (say 5k shapes), and/or after any
  undo-stack change (see open questions).

Measured: fingerprint 0.2 ms vs. 400 ms. Apply the same gate to the Live DRC tick, scoped to the viewed area. It
keeps its snapshot/`affected` path for finding *where* the edit was, but only runs it on a changed fingerprint.

Expected effect: no idle cost on any design size. This one is small, local to the two `_tick`s, and testable
headless.

**Done.** `klayout_tools.verify/dirty.py` `fingerprint` hashes every shape and instance of the polled cell (up to 20k
shapes). It also hashes called cells up to 500 shapes; larger ones get per-layer counts and bounds. Hashing the
whole buck took 195 ms, too slow for every tick. The fingerprint now takes 11 ms on the buck and 2 ms on the OTA.

- `sdl/ui.py` compares fingerprints and no longer takes any snapshot.
- `klayout_tools.verify/ui.py` keeps its snapshot of the last settled view. While you pan it takes none, and it takes a
  new one one tick after the view settles. An edit made before the view settles checks the whole view.
  Measured with a headless harness (stub `pya`, fake view) on the buck: idle, edit, pan, edit before settle,
  pan back, settle, edit outside view, edit in view.

Known gap: an edit inside a called cell over 500 shapes is missed if it keeps that cell's per-layer shape count
and bounds. That needs editing in place inside a generated device.

### 2. Debounce the check (fewer checks per edit sequence)

Run the connectivity check after one quiet tick (no fingerprint change since the last tick), the way Live DRC
already defers its deck. Tier 0 DRC can stay "first changed tick" if it stays cheap; measure it on the buck view
first. Ticks during an interactive move need no special case: the layout does not change until the move ends
(see the answered questions below).

**Done.** `SdlUI._tick` sets `settling` on a change and checks on the next unchanged tick. A new cell, view or
link is still checked at once. `tests/gui/sdl_gui.py` ticks twice (`settle()`) after its edits.

Tier 0 stays on the first changed tick. It checks only the changed area plus its halo, at least 5 um across:
about 56 ms for a 20 um window on the buck. It checks the whole view (about 490 ms on the buck) only for an edit
made before a pan settled.

### 3. Make `check` itself cheaper (edit latency)

Measured on the buck, same result in every case (111 terminals, 10 nets, clean):

| Variant of `check.extract` | Check total |
|---|---:|
| today | 595–680 ms |
| no `.merged()` before `register` (`LayoutToNetlist` clusters overlaps anyway) | 370–445 ms |
| hierarchical (deep) `LayoutToNetlist` (`make_polygon_layer` from a `RecursiveShapeIterator`, derived layers registered under their own names) | ~355 ms |

Steps, in order:

1. **Drop `.merged()`** on conductor and cut regions in `extract`. Keep it only where a boolean needs it
   (`sd = diff - poly`, `cut_out`). This is a one-line change. `endpoints` uses `shapes_of_net(...)` and
   `_wire_fit_boxes` merges per polygon anyway. Confirm the test suite gives the same opens, shorts and
   flight lines.
   **Done**, with identical results to the old check (terminals, opens, flight lines and their ends, shorts,
   floating, no access) on the OTA (sky130A and gf180mcuD), the LDO and the buck. Each design was tested as is
   and with a half or a third of a metal or cut layer's top-level shapes removed.
2. ~~**Hierarchical extraction.**~~ **Dropped.** In deep mode `probe_net` returns the net inside the device
   cell, so two unconnected copies of one cell give the same net (verified: two copies of a cell, 5 um apart,
   both probe to `DEV` net 1). `check`, the router and `rooms.wires` group terminals by that net, so opens
   between copies would disappear. Making it safe needs the subcircuit path from `probe_net`, which every
   consumer would have to carry; item 3 gives more and keeps flat semantics.
3. **Cached device-cell abstracts** (the big one, target < 100 ms on the buck). For each child cell, keyed by
   cell index plus its fingerprint from step 1, compute once:
   - its merged conductor geometry per layer;
   - its cut layers reduced to **one representative cut per pair of connected lower and upper pieces**, so the
     10k-via arrays become tens of shapes.

   Extraction then runs on the top's shapes plus transformed abstracts. Connectivity is unchanged: every
   conductor shape is kept and only redundant parallel cuts go. Top-level shapes on any layer still connect
   as before. Needs tests for shorts inside a cell and for a top-level via landing on a device's metal.

   **Done** in `sdl/abstract.py`; `check.check` uses it, while the router, `rooms` and `terminals` keep the
   flat `check.extract`. The router needs every via for its spacing checks.

   Built as planned, with these choices:
   - **One cut per connected part of (lower & upper)** instead of per pair of pieces. Each part lies in exactly
     one pair, and finding it takes one point lookup per cut.
   - **Which cuts may go:** only cuts wholly inside both pieces that touch no other layer their cut layer
     connects. A licon over diffusion that also touches poly is kept.
   - **Merge cuts once:** the cut layers are merged once before querying. Unmerged, every query merged them
     again; that took the buck's first build from 7.4 s to 1.5 s, together with the per-part lookup.
   - **Gates and cut-outs once for the whole layout:** `diff - poly` and `layer - marker` are applied once at the
     top. This equals the flat result while nothing outside a cell cuts into its pieces. If a top-level shape
     or another cell's poly or marker does (a gate drawn in the top across a device's diffusion, a MIM plate
     over a cell's via3), that check is extracted flat.
   - **Cache validation:** abstracts are cached per cell and checked against the cell's content on each check.
     PCell variants and library cells (`is_proxy`) can't be edited in place, so their shape counts and bounds
     per layer are enough. Other cells are hashed shape by shape up to 5000 shapes.
     **Gap:** a plain cell over 5000 shapes edited in place without changing any layer's count or bounds keeps a
     stale abstract.

   Measured on the buck, on a machine running about 1.8x slow:

   | | Time |
   |---|---:|
   | first check (abstracts built) | 1.5 s |
   | flat extraction | 730 ms |
   | extraction over abstracts | 137 ms |
   | whole check | 189 ms |

   LDO: 47 ms to 14 ms. Tests: `tests/schematic/test_abstract.py` checks the reference layouts against the flat check
   (as is, cut, shorted) and drawn cases: copies of one cell, a wire touching a pad away from its contacts, a
   wire across two pads, a top-level via on device metal, an edit inside the cell, a top-level gate and MIM
   marker (flat fallback), a contact touching another layer, and a moved instance that reuses the cache.
4. **Cache `terminals`** per instance, keyed by `(cell_index, trans)` (23 ms → about 0 when only wires changed).

### 4. If still not enough: incremental or off-thread

- **Incremental:** keep the previous `LayoutToNetlist` and re-extract only clusters touching the changed area.
  This is harder, because KLayout has no incremental L2N, so it would need a union-find of its own over cached
  per-cell clusters. Only worth it if step 3 falls short.
- **Off the GUI thread:** run the check in a worker process like the DRC deck (`klayout_tools.verify/worker.py`). The
  layout has to be shipped over (write the top cell plus abstracts, or a clip), and stale results dropped. The
  GUI never blocks, but results arrive later.

### 5. Small items

- The sidebar `refresh` (200 ms) rebuilds the issue lists and calls `rooms.read` every time. Gate it on a
  result-version counter bumped by `_publish` and by Live DRC. It is cheap today, but it scales with marker
  count.
- `_draw` makes one `pya.Marker` per flight line, short and floating terminal. Fine at tens. If a large design
  shows hundreds of opens, cap the on-canvas markers and keep the full list in the marker browser.
- `_small_hierarchy` exists to pause live mode on large cells, but the buck stays under its 2000 um / 2000
  object limits. Once step 1 lands, the pause can be raised or dropped.

## Measuring

`python tools/schematic/bench_live.py <layout.gds> [--profile]` prints each tick and check step. Add a scaled case to
track the trend: the buck with its power FETs at 4× fingers, or the decap filler. Targets:

| | Today (buck) | Target |
|---|---:|---:|
| idle tick | ~400 ms; now 8–15 ms | < 2 ms |
| check after an edit | 0.6–1.3 s; now ~0.19 s (busy machine), 1.5 s the first time | < 100 ms |

## Open questions

- Tier 0 DRC (`klayout_tools.verify/tier0.py`) flattens and merges each checked layer of the clipped cell. Measure it on
  the buck before deciding whether it needs the same abstracts. Cut layers are likely not in tier 0.

## Answered (Nov 29, 2026, KLayout 0.30.14 under Xvfb)

- **No undo or change counter is reachable from Python.** The `Manager` (`MainWindow.manager()`) offers only
  `has_undo`/`has_redo` and `transaction_for_undo()`, which returns the description (two moves in a row both
  read "Move"). `Layout.update_needed()` stayed False through every edit, and `CellView.is_dirty()` stays True
  after undoing back to the saved state. The fingerprint stays the change detector.
- **`LayoutView.is_transacting()` is true only inside klayout-tools' own `view.transaction` blocks.** During KLayout's
  interactive move (Move mode: click, move, click) the layout is not touched until the second click, which
  commits one "Move" transaction, so a tick mid-move sees the old geometry and no change. Not reproduced: a
  press-drag-release move in Select mode, which synthetic mouse events did not start.
