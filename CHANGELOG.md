# Changelog

What klayout-tools can do now, what is still to come, and what each version added.

- **Available now:** the table in [Where things stand](docs/ROADMAP.md#where-things-stand) lists each area, the
  PDKs it works on and its guide.
- **Still to come:** the [roadmap](docs/ROADMAP.md#workstreams) lists every item by workstream; rows marked
  *Partial* say what is done and what is left, rows marked *Planned* are not started.
  [Order](docs/ROADMAP.md#order) says what comes next.
- **Needs checking by hand:** [TO_TEST.md](TO_TEST.md).

Item IDs (RTE-10, PWR-7) are the roadmap's. `git log --grep RTE-10` finds the work on one item.

## Unreleased

- **Manual mode** puts generator placement, native instance flattening, DRC, extraction, and LVS
  against a SPICE or CDL reference in the dropdown and Layout sidebar. Open a layout and start drawing
  without a schematic import. [Manual layout guide](README.md#manual-layout)
- **Experimental Rust verification** adds background RustDRC and RustLVS under More tools > Verify > Experimental Rust.
  Install the optional checkers with `scripts/install.sh --with-rust` or register an existing build with
  `--rust-from`. The existing DRC, LVS, and sign-off actions keep their usual engines.
  [Rust verification guide](docs/guide/live-drc.md#experimental-rust-checks)
- **Live RustDRC** rechecks the active cell in the background after edits settle.
  RustDRC markers appear in the Live DRC database and the sidebar. [Live DRC guide](docs/guide/live-drc.md#experimental-rust-checks)
- **Net rules…** gives nets a width, a spacing to other nets and a number of cuts per via, by class, kept in the
  schematic's constraint file; Route all, Ctrl+click, Shift+click and the reconnect commands follow them (RTE-7). A wide
  wire now gets narrower where it does not fit, mostly at device pins, instead of failing: 2 µm supplies route on the
  reference OTA, LDO and buck. ([guide](docs/guide/routing.md#net-rules))
- **Trunk with taps** draws a supply line in two clicks, on any metal up to the top one, and joins every pin of its net to
  it in the same undo step; Shift+click does that for a wire that is there (RTE-7).
  ([guide](docs/guide/routing.md#trunks))
- **Shield a net…** fills the free space beside a sensitive net's wires with metal of a quiet net and ties it, for one net
  or every `shield` entry of the constraint file, and says how much of the wire is covered (RTE-7).
  ([guide](docs/guide/routing.md#shields))
- **RES_STRING** draws resistor ladders, dividers and matched resistor strings with a tap wherever one is wanted, in string
  order, out and back or common centroid, on sky130A and gf180mcuD (MAT-7). **Make matched array from selection** now takes resistors
  too and reads the strings and taps from their nets. The constraint checker measures resistors in matching groups.
  The common-centroid order also cancels bowed gradients where the counts allow (ABBABAAB), and the form says what a
  gradient leaves and, on sky130A, how well one unit matches.
  ([guide](docs/guide/centroid.md#tapped-resistor-strings-res_string-mat-7))
- **Route all** is about four times faster on larger cells: the reference buck's 66 connections take 7 s instead of 30 s
  (RTE-6).
- LVS in KLayout on gf180mcuD counts the copies of a multiplied high-value resistor (`m=2`); it read them as one.
- The router keeps sky130A's spacing between narrow metal next to a wide shape (Magic's met1.3a, met2.3a, met3.3c and
  met4.5a), which two wide wires side by side could break (RTE-24).
- **Move with routing** moves devices on wide wires, which it mostly refused (RTE-11).
- **DECAP** draws a decoupling capacitor of the schematic, `m` transistors or MIM capacitors, as one block with its
  supply straps and two pins, in the shape asked for, on sky130A and gf180mcuD (GEN-3). It matches the schematic as it
  is, a MIM block can go over a transistor block, and the form shows the capacitance. **Device setup… > Device types**
  offers it for MIM capacitors and for transistors wired as decaps, with the block's rows and shape.
  ([guide](docs/guide/generators.md#decap))
- **Fill area with decaps…** fills the free part of an area, drawn with a ruler, or of a room with decoupling capacitors
  and adds the same devices to the xschem sheet, on sky130A and gf180mcuD (GEN-3). It shows the blocks and their
  capacitance first and writes nothing until told. The sheet only gains symbols below what is drawn: xschem's netlist of
  a copy must show that nothing else changes, the old sheet is kept, and a sheet with unsaved changes in xschem is left
  alone. ([guide](docs/guide/generators.md#filling-an-empty-area))
- Routing on gf180mcuD up to the top metal works again: since DECAP was added, the Route tool, Route all flight lines and
  Maze to destination failed there with an error.
- LVS on gf180mcuD reads a MIM capacitor whose sizes have a unit (`c_width=17.6u`); before, it was reported as a
  mismatch in the KLayout deck.
- A device drawn as a cell with one pin where the schematic has two nets (a decap rewired since, a waffle whose body is
  not its source) is reported and not drawn; before, one of the nets was dropped without a word (SCH-2).
  ([guide](docs/guide/schematic.md#device-setup-groups-and-power-cells))
- **Flatten selected instances** in Manual mode flattens all levels as one undo step, without a dialog.
- A testbench config whose cell binding is reached only inside an extracted parent (as `sim.config.compare` does
  with a cell kept on its schematic) assembles again instead of failing with "cell bindings not used".
- A RustDRC run that cannot verify the layout (a top cell the GDS lacks) says why in the status bar.
- `scripts/install.sh --with-rust` stops before cloning anything when python3 is older than 3.11, which RustEDA's
  build script needs, instead of failing in the build.
- RustLVS gets the reference netlist with units on W and L and W per finger, as it reads them: `.option scale`,
  expressions, parameters and included files are taken care of, and the PDK's standard-cell CDL goes along when the
  reference uses standard cells. It now matches netgen on `ota5t` and `buck` (sky130A) and `twophase`, where it
  matched none before; [the guide](docs/guide/live-drc.md#experimental-rust-checks) lists why the others differ.
- The Rust checks run with the layout's own technology, IHP included, and Live RustDRC checks again when the
  technology or the database unit changes.
- CC_ARRAY has one common gate, diode-connected devices, and presets for a differential pair, a current mirror, a
  common gate and diodes. Make matched array reads them from the schematic (MAT-10).
  ([guide](docs/guide/centroid.md#routing))
- CC_ARRAY can overlap the units' own guard rings into shared rails and put metal1 over them (MAT-11).
  ([guide](docs/guide/centroid.md#placement-and-drc))
- A MIM capacitor larger or smaller than the PDK's cell can draw (over 30 µm a side on sky130A) is refused at import,
  with the equal units to enter in the schematic; before, it was drawn at the nearest size without a word in the
  report (SCH-13). ([guide](docs/guide/schematic.md#limits))
- Importing or updating from the schematic reports a device choice (an override such as one PWR_FINGER for a wide
  switch) whose name matches no device, and the name it may mean when only upper and lower case differ. Before, the
  device was drawn as its separate copies without a word in the report (SCH-2).
  ([guide](docs/guide/schematic.md#overrides-another-cell-for-one-device))
- Device setup sets the shape of a switch drawn as one PWR_FINGER: finger length, rows and the met3/met4 grid, with the
  cell's size shown before it is drawn, and **Suggest a shape** for one about as wide as it is high. Before, it was always
  one row of the schematic's fingers. The import report names devices drawn as 20 or more separate copies (SCH-2).
  ([guide](docs/guide/schematic.md#device-setup-groups-and-power-cells))
- **Tests:** `scripts/test_in_docker.sh [fast|full|<suite>...]` runs the suites in the pinned image from a clean
  clone and writes a JUnit summary; CI runs the fast tier on every push and the full suite nightly and on the
  `full-tests` label. New tests compare RustDRC and RustLVS with Magic DRC and netgen LVS on every reference design,
  and cover Manual mode, failed ngspice measurements, the listener's size cap and GUI test isolation.
  [TESTING.md](TESTING.md)

## 0.16.1 (2026-12-08)

- KLayout LVS on sky130A reads a transistor whose instance name starts with C, R, D or Q (`XCP1`, a charge-pump
  device) as the device its model names, instead of stopping on it (VER-4).
  ([guide](docs/guide/lvs.md#settings-the-decks-need))
- KLayout LVS on gf180mcuD extracts MIM capacitors and compares their size, and runs on the 5-metal stack with
  the 11K top metal and MIM option B that the layouts use; before, a missing or resized MIM cap could match
  (VER-4, PDK-4). VIA_STACK on gf180mcuD reaches metal5 (PDK-4).
- The router uses the metals up to the top plate of the MIM caps in the layout and the metal an RTL block's
  pins are on, so their connections route (TPO-1). ([guide](docs/guide/routing.md#in-klayout))
- Make block from room keeps wires with bends and the vias that cross the room's edge, so the block and its
  parent stay connected; Check connectivity on the parent lists each placed block whose own check is not clean
  (SCH-5). ([guide](docs/guide/schematic.md#blocks-kept-as-cells))
- Check connectivity lists a standard cell whose row has no well tap: its wells would float and LVS fail on the
  well pins (SCH-4). ([guide](docs/guide/schematic.md#standard-cells))
- `scripts/check.sh` runs test modules four at a time (`-j`), caps the threads of the PDK decks, kpex, ngspice
  and CACE while it does, names the skipped tests, stops processes a test left running and removes what the
  tests leave in `/tmp`; the fast tier runs in about a minute and a half.

## 0.16.0 (2026-12-08)

- Standard cells in schematic-driven layout: a schematic instance of a library cell (sky130A `sky130_fd_sc_*`,
  gf180mcuD `gf180mcu_fd_sc_mcu7t5v0` and `mcu9t5v0`) imports as that cell. **Rooms > Place standard cells in
  rows…** lines them up on the library's site grid, every other row flipped, with well taps at the latch-up
  distance and gf180mcuD's end caps. Signoff LVS reads the library's netlist for them in KLayout and netgen
  (SCH-4). ([guide](docs/guide/schematic.md#standard-cells))
- New reference design `twophase` (sky130A): a two-phase non-overlapping clock from standard cells and
  transistor drivers. ([designs](designs/README.md#two-phase-non-overlapping-clock-twophase))
- netgen LVS with W or L differences, or a resized device inside a subcell, reports a mismatch; signoff runs
  take paths with spaces (VER-7).
- gf180mcuD resistor arrays without a guard ring (MAT-3), VIA_STACK of any size, GUARD_RING n-tap rings round
  small outlines and METAL_MESH pads between non-neighbour metals or on notched outlines (GEN-1) are DRC-clean.
- A Move Routed pick and its move are one undo step, and Esc leaves nothing behind; Move with routing inside a
  block refuses a move that would open wiring drawn above it (RTE-3). Unroute connection grows only the pieces
  it left behind (RTE-12). Wide routes keep the cut spacing between their own via arrays (RTE-11). Drag Segment
  takes a corner with a small backtrack (RTE-10).
- Undo of Abut or Chain takes the abutment record back too (PLC-3); Place again refuses a schematic whose
  instance name holds a pasted symbol (PLC-1).
- SPICE import reads tab-separated `.param`, `mil` and port names in any case (SCH-3); Update from schematic
  reports new and text parameters, and a failed update leaves the layout as it was (SCH-10); Device setup's
  waffle preview answers at once (SCH-2); the xschem listener keeps serving after malformed lines and a taken
  port is reported in the log (SCH-9); saving a linked layout to another folder keeps its link (PLT-5).
- PWR_FINGER refuses settings it can't draw as reported and its form names the rows and grid (PWR-14); Ron, Qg
  and the gate RC of the 5 V gate devices use their own gate drive and oxide (PWR-13); the SOA check covers
  `nfet_g5v0d16v0` and lists unrated devices as unchecked (PWR-5).
- PVT batches report only the raw files the run wrote, refuse clashing tags, and go on when one run can't
  start (SIM-9). The fill command line runs (PLT-6). `install.sh` works with a relative `--dir` and repairs
  the links older versions made from one (TPO-7).

## 0.15.0 (2026-12-07)

- PWR_FINGER draws long fingers for a switch between two pads: **rows** cuts each finger into segments with
  their own gate bars, and **grid_w** adds a met3/met4 source/drain grid over the fingers, in the PCell and in
  `power gate --finger` (PWR-14, sky130A). ([guide](docs/guide/pwr-finger.md#long-fingers-rows-and-the-met3met4-grid))
- How wide PWR_FINGER and HW_FET compare when drawn between two pads: area for the same Ron, Ron·Qg and gate
  speed at fingers of 50 to 200 um (S-18). ([guide](docs/guide/power-analysis.md#long-fingers-between-two-pads-s-18))
- **PVT batches for xschem-tools:** `python3 -m klayout_tools.sim.pvt <netlist> --config <tb>.sim.json` runs
  the corner × supply × temperature grid on a testbench with its config's views, writes one raw file per
  condition and a `results.json` that xschem-tools shows in xschem. ihp-sg13g2 has a PVT table
  (1.08, 1.2, 1.32 V). Contract xschem 0.8.1 (SIM-9).
  ([guide](docs/guide/simulation.md#pvt-batches-from-the-command-line))

## 0.14.0 (2026-12-07)

- **Show in layout** and **Push to layout** from xschem with the xschem-tools add-on: KLayout listens on
  `127.0.0.1:2023`, selects and zooms to the devices selected in xschem, and updates the layout from a saved
  schematic as one undo step; a layout imported from a netlist answers for the `.sch` next to it (SCH-9, SCH-10).
  ([guide](docs/guide/schematic.md#from-xschem-show-in-layout-and-push-to-layout))
- `python3 -m klayout_tools doctor --project <folder>` checks the xschem side: xschem's version, the add-on and
  its hook in the project's xschemrc, the contract version, the port (PLT-9). **Check installation…** works
  inside KLayout again.
- **Verify > Sign off (Magic DRC, netgen LVS)** runs Magic's DRC and netgen's LVS of the cell in the background
  and lists what fails in the Issues tab (VER-9). ([guide](docs/guide/lvs.md#on-demand-in-klayout))
- **Generators > Place cell…** picks a generator cell (CC_ARRAY, GUARD_RING, VIA_STACK, PWR_FINGER, …) for the
  next click. ([guide](docs/guide/generators.md))
- The Route tool, Route all and Unroute reach an RTL block's met4 supply pins and straps (RTL-6); Check RTL pins
  after a library change moves an edge's pins onto the new tracks in one step (RTL-2).
  ([guide](docs/guide/rtl-blocks.md))
- CC_ARRAY routes poly resistor arrays, in series or in parallel per device (MAT-3); the metal mesh slots a
  metal polygon only as far as the width rule needs (GEN-1). ([guide](docs/guide/centroid.md#routing-poly-resistor-arrays-mat-3))
- Simulation reads xschem-tools' `<testbench>.sim.json`, and `--deck-only` writes the deck without running it
  (SIM-8); an import leaves out the add-on's stimulus sources (SCH-11); a device drawn as `XM9` keeps its
  schematic position. ([guide](docs/guide/simulation.md#configs))
- The sidebar offers Metal mesh, Via wall and PEX on a layout without a schematic link, and a greyed tool says
  what it needs; every action says why when it can't run.
- New pages: [Limits and workarounds](docs/guide/limits.md) and a [checklist](docs/guide/checklist.md) for a
  first round through the tools; the bug form asks for `doctor`'s output.

## 0.13.1 (2026-12-07)

- Drag Segment picks wires on layers that are not in the layer list (a layout made by a script); only layers hidden
  in the layer list are skipped.
- The Miller OTA schematic's two blocks have their instance names back (`xinput`, `xoutput`) after a paste had
  saved a symbol file into them.
- This changelog.

## 0.13.0 (2026-12-07)

- **Drag Segment** (RTE-10, first phase): drag a straight run of a routed wire sideways; its neighbours stretch,
  the wire is redrawn and checked like a routed one, one undo step. Every routed leg now records its centreline.
  ([guide](docs/guide/routing.md#drag-segment))
- **Install script:** `scripts/install.sh` clones both packages, links them into KLayout and runs the
  installation check, until Salt Mine lists them (TPO-7). ([README](README.md#install))

## 0.12.0 (2026-12-06)

- Published at [uoftasic/klayout-tools](https://github.com/uoftasic/klayout-tools), next to klayout-magic-pcells,
  with docs for a public repository (TPO-7).
- Depends on klayout-magic-pcells 0.6.4.
- `schematic` imports nothing above it (PLT-3).

## 0.11.4 (2026-12-03)

- PWR_FINGER on gf180mcuD, and the gf180mcuD LDO and buck stage, signed off in both engines (PWR-7, REF-2).
- CACE datasheets for the LDO, buck, Miller OTA, bandgap and mixed-signal top (SIM-2).
- Abut and chain linked transistors (PLC-3); move a room with KLayout's Move and reconnect it (SCH-5).
- A 6-bit MIM capacitor DAC with a common top plate (MAT-3, REF-3); kpex gate-wiring capacitance (PWR-13).

## 0.11.3 (2026-12-02)

- **One package:** the `klayout_tools` namespace, one KLayout library per PDK, one menu, the `.kt.json` sidecar for
  rooms and pin plans, a shared core (PLT-1 to PLT-5).
- **Routing:** Move Routed leaves no dead ends and works on gf180mcuD (RTE-3), unroute a net or a connection
  (RTE-5, RTE-12), wire width per route (RTE-11), small pads grown to minimum area (RTE-8), faster searches (RTE-13).
- **Verification:** on-demand LVS (VER-4), Locate short (VER-3), kpex extraction (VER-5), signoff receipts
  (VER-8), Save tapeout GDS with density checks (PLT-4, PLT-6).
- **Power:** gate RC, net resistance, EM and IR from simulated currents, power ERC (PWR-2 to PWR-5).
- **RTL blocks:** supply pins, timing constraints, library comparison, run history; the buck with its PWM
  controller (RTL-1 to RTL-12).
- **Matching:** constraint files next to the schematic and their checker (MAT-1, MAT-2).
- **Schematic:** CDL netlists, `.param` and `.include`, following xschem's selection (SCH-1, SCH-3, SCH-6).
- **Simulation:** testbench configs with kpex views, power-stage templates, PVT grids, run records (SIM-1 to SIM-7).
- `python3 -m klayout_tools doctor` checks an installation (DOC-1); scripting API docs (DOC-3).

## 0.11.2 (2026-11-29)

- RTL blocks hardened with LibreLane inside an analog layout: floorplanning, pin preflight and edge repair.
- sky130A reference layouts; CC_ARRAY tools improved.

## 0.11.1 (2026-11-27)

- Import an xschem `.sch` directly, hierarchical schematics flattened at import.
- Rooms and repeated layout; blocks kept as layout cells.
- The Layout sidebar; live room overlays; live connectivity on cached device abstracts; maze routing in the Route
  tool.
- PWR_FINGER tiles sharing tap runners.

## 0.11.0 (2026-11-26)

- PWR_FINGER power FET.
- Click-and-route: the Route tool's hand wiring that follows the cursor.
- Poly resistors, MIM and MOM capacitors, diodes and bipolar transistors in schematic-driven layout.
- Routed LDO and buck power stage on sky130A.

## 0.10.0 (2026-11-25)

- First version as its own package, on top of klayout-magic-pcells: schematic-driven layout with ECO re-import,
  live DRC, the shared rule table, HW_FET and the finger-FET baseline, common-centroid arrays.
- The 5T OTA reference design, routed and signed off on sky130A and gf180mcuD.
