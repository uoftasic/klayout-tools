# Tapeout checks and run records

Roadmap items: PLT-6 (fill and antenna; density is done), VER-8 (receipts and the table are built), SIM-6 and SIM-7 (done). MAT-5's statistics come from
the same review.

These items come from a review of [serdes_sky130](https://github.com/whitedeerpro-arch/serdes_sky130) (commit
`6b55602`, Dec 1, 2026), which has working versions of each. The review kept the pieces that fill gaps here and
skipped the ones that duplicate something klayout-tools already does better (its `.mag` parsers, grid router and
tool-path resolution). Each section names the SerDes file to read first. Port the ideas onto this package's data
model and rule table; don't copy their constants.

Open decisions are listed at the end.

## PLT-6: density, fill and antenna

**Reference:** `src/serdes_flow/layout/cmp_fill.py`, three commands driving Magic.

- **Density.** Magic's `cif ostyle density` from the PDK's `sky130A-GDS.tech`, with `cif list cover` per layer
  (FOM, POLY, LI1, MET1–MET5) over 70 µm tiles.
- **Fill.** `cif ostyle wafflefill(tiled)` over 700 µm tiles, written as a separate fill GDS. Keepouts are drawn
  on the PDK's fill-block layers (67/98, 68/98 and up), and a KLayout pass checks that no fill landed in one.
- **Antenna.** `extract all` and `antennacheck`, with the log parsed into a count and the offending nets.

SerDes calls Magic directly because the PDK's `generate_fill.py` and `check_density.py` failed in their
environment. Check whether they run in the pinned image before choosing.

**Gap in the reference.** SerDes compares only the area-weighted average over the whole layout against
SkyWater's limits (for example MET1–MET4 35–60 %, MET5 45–76 %). Those limits apply to every 700 µm window,
stepped by 70 µm. A port must combine the 70 µm tile covers into each 10 × 10 window and check every window, as
the PDK's `check_density.py` does. Report the global average as well, since there are global limits too.

**Built (Dec 2, 2026):** density, in KLayout rather than Magic: `verify/fill.py` reads the rule table's `DENSITY`
(layers with their pin and fill datatypes, limits, window and step) and checks every window and the whole-layout
average. It matched `check_density.py` on a test layout. User text in
[schematic.md](../guide/schematic.md#overlays-and-the-tapeout-gds).

**Built (Dec 2, 2026):** the antenna check, `verify/antenna.py`: Magic's `antennacheck` (both PDKs), run in debug mode because a plain run prints nothing about a violation, with Magic's marker count as a cross-check; every reference layout passes, a gate under a 1.5 mm met1 plate fails. **Verify > Tapeout checks** runs density and the antenna check on the active cell's tapeout copy and loads both into the marker browser.

Fill, `fill.generate` and `fill.merge`: Magic's `wafflefill(tiled)` driven by our own script. The PDK's `generate_fill.py` wrote an empty fill in the pinned image: it paints each tile on `COMMENT`, which Magic 8.3.706 calls `comment`, and the tiled style fills only there; it also caps tiles at the layout's width and height rather than its right and top edges. Tiles are assembled in KLayout (each fill shape once, in the tile that holds its centre), keepouts drop the shapes touching them, and fill is thinned per 70 µm tile to 5 points under each maximum, since Magic fills every gap. Magic DRC checks the result; the KLayout deck does not see fill datatypes at all.

gf180mcuD (Dec 2, 2026): density over the whole die only, as the PDK's `density.rb` (COMP 25–70 %, Poly2 ≥ 14 %, metals > 30 %), and fill with the PDK's KLayout `fill_all.rb`, its dummies (xx/4) gathered into the same `<top>_FILL` cell. A keepout is drawn on NDMY for the script and kept in the fill cell, since DCF.1a flags any unfilled gap of 20 µm or more that is not marked. On a thin test block the PDK's own fill leaves DCF.1a gaps; the merged result is checked to add none beyond them.

Keepouts are drawn in the design on an overlay of their own, 255/40 (**Draw fill keepout**), not moved into the sidecar as rooms are: the sidecar's overlay is saved only for a layout linked to a schematic, and fill is for chip tops that often are not, so an unlinked layout would lose them on save. Save tapeout GDS strips them with the other overlays; a Magic round trip drops them.

**Save tapeout GDS with fill…** runs `fill.job` (the engine's command, then `finish` to assemble) in a background process and merges the result into the tapeout copy.

Seal ring, `verify/sealring.py`: the PDK's generators (sky130A's Magic `sky130_gen_sealring.py`, gf180mcuD's LibreLane `sealring.py`) sized to the outline and moved into place: 6 µm outside it on sky130A, 26 µm on gf180mcuD (the opening is 16 µm in and GR.2 wants 10 µm more). DRC is the same with and without the ring.

The target, `verify.tapeout.build` (`python3 -m klayout_tools.verify.tapeout`): the tapeout copy, the ring, fill up to it, then density, antenna, the KLayout deck (sky130A with `seal`) and Magic DRC on sky130A. The ring comes before fill, as in the PDKs' own flows: with fill first, gf180mcuD's DCF.1a flagged the empty band inside the ring. Magic checks the filled layout without the ring, since its tech reads the ring's layers as plain diffusion (tens of thousands of errors on a 500 µm ring). sky130A's generator needs a chip of at least 20 µm a side.

## VER-8: signoff receipts and the health table

**Reference:** `runner.py` (`write_receipt`) writes each result as JSON with the path, size and SHA-256 of every
input and output; `layout/audit.py` collects all of them into one table, and CI runs it with `--strict`.

**Here:**

- `signoff.verify()` and both LVS calls take an optional `receipt=` path.
- `tests/designs` writes `designs/<design>/<pdk>/<design>.signoff.json`: DRC counts and LVS results for both
  engines, the GDS and schematic SHA-256, the package version and the image tag.
- `tools/verify/audit.py` reads the receipts and writes a table into `designs/README.md`: design × PDK × KLayout
  DRC, Magic DRC, KLayout LVS, netgen LVS, and whether the GDS changed since its last receipt. PLT-8 can post it on
  pull requests next to the XOR diff.

**Built (Dec 2, 2026):** `verify/receipt.py` rather than a `receipt=` argument on each helper: `signoff()` runs
both DRCs and both LVS engines, records a failing run as an error without stopping the others, and writes
`<top>.signoff.json` atomically (inputs as paths relative to the repository, with size and SHA-256; klayout-tools,
git, KLayout, Magic and netgen versions; the image from `KMP_IMAGE`). An engine can be left out with a reason
(`ota5t_cc`'s netgen run, since only the KLayout deck drops its dummies). `tools/verify/audit.py run` signs off
every reference layout; `audit.py` writes the table between the `signoff` markers in `designs/README.md`, `--check`
keeps it in step with the receipts (in the fast tests), `--strict` fails on a missing, failed or stale receipt.

The first receipts (Dec 2, 2026, pinned image: KLayout 0.30.14, Magic 8.3.706, netgen 1.5.332): all ten
layouts pass. The first run caught a wrong target, `buck_hw.gds`'s top cell is `buck`, through VER-7's check;
targets now name the GDS file and the top cell separately.

CI runs `audit.py --check --strict` (`.github/workflows/signoff.yml`, no image: it reads the receipts and hashes the
inputs) on every pull request that touches `designs/`, so a changed layout or schematic needs a fresh receipt.

## SIM-6: run records and the batch runner

**Reference:** `src/serdes_flow/spice.py`.

- `run` makes a fresh run folder, runs ngspice, scans the log for failures and writes `execution.json`
  atomically (a temporary file, then `os.replace`): exit code, time, ngspice path, model library, git revision,
  and the SHA-256 of the deck and each input.
- `run_many` runs job 0 first as a smoke test, cut to 1 ns after its first stored point, and stops the batch if it
  fails. Each child gets `RLIMIT_AS` (3 GB) and one ngspice thread. `mc.py` resumes a batch by finding each job's
  newest successful attempt.

**Here:**

- `sim.config.simulate()` writes `<deck>.run.json`. Besides the SerDes fields, record the view each cell used
  (schematic, kpex RC or C only) and the kpex version, which is what SIM-1 makes variable. Use the image tag in
  place of their PDK installation ID.
- A small `sim/runner.py`, shared by `sim/power_stage.py` (which already runs in parallel, one thread each) and
  SIM-4's sweeps, adds the smoke run, the memory cap and resume. Resume matters most for extract-then-simulate
  sweeps, where kpex is the slow step.

**Built (Dec 2, 2026):** `sim/record.py` and `sim/runner.py`. `simulate()` writes the record; `assemble` puts
the view of each instance in the deck's header, where the record reads it. The smoke run drops the deck's
measurements, which would fail on the short run, and counts only ngspice's exit code. Resume keys on the SHA-256
of the deck and its includes, not a run folder per attempt. `sim/power_stage.py`'s sweeps assemble every deck
first (an extraction once) and run them through the runner. User text in
[simulation.md](../guide/simulation.md#run-records-and-batches).

## SIM-7: PVT grid

**Reference:** `src/serdes_flow/corners.py`: a condition (corner, supply, temperature) with a tag such as
`ss_v1650_t-40`, a 5 × 3 × 3 grid, and an order that runs the extremes first so a failing sweep fails early.

**Here:** the grid for SIM-4's sweeps, with supply values per PDK. CACE keeps the corners for datasheets
(SIM-2).

**Built (Dec 2, 2026):** `sim/pvt.py`, with each PDK's corner sections, supply and temperatures in its rule
table (`PVT`). The order ranks SerDes' two worst cases first, then by axes off nominal. `apply` rewrites an
existing testbench; the power-stage template takes `corner` and `temp` on both PDKs. User text in
[simulation.md](../guide/simulation.md#corners-supply-and-temperature).

## MAT-5: variation statistics

**Reference:** `src/serdes_flow/stats.py`: summary statistics, the two-sided normal tolerance factor (3.28 rather
than 3 for 200 samples at 3σ and 95 % confidence), a Clopper–Pearson yield interval, a Pelgrom fit of σ = A/√(WL)
and an RSS budget.

**Here:** add them to `matching/variation.py`, next to the existing pair-based Pelgrom estimates. The constraint
checker can then state offset with a confidence, and a Pelgrom fit from a CACE Monte Carlo run can stand in for a
PDK that publishes no coefficients (S-11).

## Open decisions

- Settled (Dec 2, 2026): fill through Magic's `cif ostyle wafflefill(tiled)` directly, as SerDes does, not the
  PDK's `generate_fill.py`. Density is checked in KLayout from the rule table.
- Settled (Dec 2, 2026): receipts are committed next to each design, so the health table and its "changed
  since" column read from the repository alone. CI can still write fresh ones as artifacts.
