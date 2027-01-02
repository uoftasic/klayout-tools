# Roadmap

The goal is a schematic-driven custom IC layout flow built on KLayout for the open PDKs: sky130A, gf180mcuD and IHP
SG13G2. It should carry a whole analog, mixed-signal or power block from an xschem schematic to a clean,
signed-off GDS, reusing mature tools where they exist. New work goes where existing open tools leave gaps: power
devices and power-aware signoff, matching and constraints, schematic-driven layout and routing, RTL blocks inside
an analog layout, and the editing details that make these usable.

This file is **the only plan**. [archive/README.md](archive/README.md) maps the phase numbers of earlier plans to
the items below.

**Who it is for:**

| User | Needs most |
|---|---|
| Analog/mixed-signal designer on an open PDK (university, shuttle) | SDL, matched generators, live DRC/LVS, PEX, corners, RTL blocks next to analog |
| Power IC designer | Power FET generators, Ron/EM/IR, SOA, latch-up and voltage-aware checks |
| Researcher comparing layout styles | Parameterised generators, scripted sweeps, extract-and-simulate loops |
| Teacher / student | Tutorials, reference designs, forgiving feedback in the editor |
| Tool developer | A clean Python API and a shared rule table |

**Effort** is a relative size, in part-time weeks for one person; it compares items and is not a schedule. See
[Effort](#effort) for the totals.

## How this plan works

- **Status is recorded only here.** [guide/](guide/) describes what exists, in the present tense.
  [design/](design/) holds designs for planned items, [reference/](reference/) holds the rule table, the
  survey and upstream findings, and [archive/](archive/) holds finished plans and specs.
- **Every item has a stable ID** (`RTE-3`). Commits, design docs and guides cite the ID, never a position in
  this file.
- **Every design doc names its roadmap items** in its first lines and lists any decisions that are still open.
- **When an item ships,** its user-facing text moves into a guide, its row here becomes *Done* (or is removed
  once it is in the status table), and its design doc moves to `archive/` or is deleted, all in the same commit.
- **Investigations** (`S-n`) are questions answered by an experiment. They sit right before the item that needs
  the answer.
- **Session notes belong in commit messages and pull requests,** not in `docs/`.
- `tests/docs` checks that relative links resolve and that every design doc is cited here.

**Status:** *Done*, *Partial* (some exists), *Planned*, *Blocked* (waits on an investigation or another item).
**Priority:** *Must* (the core path, never cut), *Should* (cut only under time pressure), *Could* (first to cut).

## Where things stand

Package version 0.16.1. GitHub CI runs every suite on pull requests that touch code, designs, tests or CI, in
the pinned iic-osic-tools 2026.11 image.

| Area | What exists | PDKs | Guide |
|---|---|---|---|
| Device libraries (dependency) | Magic-backed PCells for every device; Magic DRC, extraction and netgen LVS from a Magic menu | sky130A, gf180mcuD, IHP | [klayout-magic-pcells](https://github.com/uoftasic/klayout-magic-pcells) 0.6.5 |
| Shared rule table | `klayout_tools.pdk`: layers, rules, conductor stack, device bodies, gLayout export, probes against the KLayout decks (63/63, 35/35) and Magic | sky130A, gf180mcuD | [rule-table.md](reference/rule-table.md) |
| Schematic-driven layout | `.sch` or netlist import, hierarchy flattened, rooms and repeated layout, laid-out blocks kept as cells, GDS-safe link, terminals from geometry, opens/shorts/flight lines (live), ECO; MOS, poly resistors, MIM/MOM caps, diodes, BJTs | sky130A, gf180mcuD | [schematic.md](guide/schematic.md) |
| Routing | Hand wiring that follows the cursor, maze routing by flight line or to a locked destination, Route all, Label ports, Unroute branch, Move Routed, Drag Segment | sky130A, gf180mcuD | [routing.md](guide/routing.md) |
| Live DRC | Tier-0 width and spacing in-process (155 ms p95 on the OTA), persistent KLayout deck worker on edited areas | sky130A, gf180mcuD | [live-drc.md](guide/live-drc.md) |
| Signoff | KLayout and Magic DRC; KLayout-deck and Magic/netgen LVS on every structure and reference design | sky130A, gf180mcuD | [lvs.md](guide/lvs.md) |
| Parasitic extraction | kpex 2.5D (RC, C, CC) from the menu or Python, port-to-device resistance and per-net capacitance, matched-net comparison; checked against `ron` on PWR_FINGER and HW_FET | sky130A (kpex also has gf180mcuD, IHP) | [extraction.md](guide/extraction.md) |
| Menus and sidebar | Toolbar: the Route tool only. Top menu: the everyday steps, then More tools in folders. Layout sidebar: the same folders as a tree, live-check switches, Rooms / Opens / Issues tabs with click-to-zoom; Check installation (`python3 -m klayout_tools doctor`) | — | [tutorial-ota5t.md](guide/tutorial-ota5t.md) |
| RTL blocks | xschem RTL symbol imported as a room; resize, settings, fit and PDN previews, size suggestion and verified-size search, track-snapped pins and groups, pin preflight and edge repair, background LibreLane hardening, verified GDS placed back; top-level black-box LVS in both engines | sky130A | [rtl-blocks.md](guide/rtl-blocks.md) |
| PWR_FINGER | Metallised multi-finger power FET, buses, gate pad, body tie, tiles sharing tap runners, long fingers between two pads with rows and a met3/met4 grid (tiles, rows and grid on sky130A only); DRC/LVS-clean in both engines | sky130A, gf180mcuD | [pwr-finger.md](guide/pwr-finger.md) |
| HW_FET | Hybrid-waffle power FET: 1.8 V, 5 V, 16 V LDMOS, three runner styles | sky130A | [hw-fet.md](guide/hw-fet.md) |
| Power analysis | `ron` (metal network, current density), `gate` (gate RC → SPICE), `sweep`; HW_FET vs PWR_FINGER comparison (provisional, see PWR-1) | sky130A | [power-analysis.md](guide/power-analysis.md) |
| CC_ARRAY | Common-centroid arrays of any Magic device, dummies, report with mismatch estimate, balanced MOS router | sky130A; gf180mcuD spacing | [centroid.md](guide/centroid.md) |
| RES_STRING | Resistor ladders, dividers and matched strings with taps, by hand or from the schematic | sky130A, gf180mcuD | [centroid.md](guide/centroid.md#tapped-resistor-strings-res_string-mat-7) |
| GUARD_RING, VIA_STACK | Ring along any Manhattan outline; via stack sized by area or current | sky130A, gf180mcuD | [generators.md](guide/generators.md) |
| Reference designs | 5T OTA (both PDKs), LDO, buck stage, Miller OTA, bandgap, mixed-signal top (sky130A); all DRC-clean and LVS-matched in both engines | sky130A, gf180mcuD | [designs/README.md](../designs/README.md) |
| Shared core | `klayout_tools.core`: PDK lookup, overlay-layer and property-key registries, menu actions by ID, sidecar paths and I/O; every package uses it (PLT-1) | — | [unification.md](archive/unification.md#core) |
| Adopted tools | JKU productivity suite (in the image), mwolodzk instance browser and freeze (`scripts/third_party.sh`), KLayout's net tracer | — | — |

## Decisions

- **One package.** The Python code lives under one namespace, `klayout_tools`. Each PDK gets one library
  (`sky130_tools`, `gf180mcu_tools`, `sg13g2_tools`) holding all of klayout-tools' cells for that PDK. There is
  one autorun macro and one top-level menu. Details: [archive/unification.md](archive/unification.md).
- **Rooms and RTL pin plans leave the GDS.** One sidecar, `<layout>.kt.json`, holds the schematic link, rooms,
  pin plans and run state ([archive/overlays.md](archive/overlays.md)).
- **RTL blocks are a full workstream**, since mixed-signal designs need them. A digital box's supplies are
  explicit pins on its xschem symbol.
- **Three PDKs.** sky130A, gf180mcuD and IHP SG13G2 are all in scope. Where an item is hard, it is done on
  sky130A first and the other PDKs become follow-up items. SG13CMOS5L stays in the backlog.
- **HW_FET is ported with full functionality** to every PDK, including the rotated 45° waffle that gf180mcuD and
  IHP allow. The finding that HW_FET loses 2.2–3.6× on Ron·area (metal and contacts counted on both devices) is
  provisional until `ron` is validated (PWR-1).
- **Further layout-editor features** ([design/layout-features.md](design/layout-features.md)): wells and taps for a
  group, standard cells in SDL and dragging route segments (RTE-10) are done, MOS abutment (stage A) partly;
  per-net router rules and updating the schematic's device parameters from the layout (SCH-8) are planned. Live
  R and C while routing and a native multi-gate MOS row are in the backlog. PDK migration and stretch handles are
  not planned.
- **New generators:** VIA_WALL, DECAP_FILL, the tapped resistor string (done) and the bandgap BJT array.
- **Initial placement aims at a good first draft** ([design/placement.md](design/placement.md)).
- **Upstream findings stay on hold:** they are recorded with repros, not filed.

## Milestones

| ID | Milestone | Exit check |
|---|---|---|
| M1 | HW_FET on sky130A | **Reached** |
| M2 | Schematic-driven layout | **Reached:** the 5T OTA imports from its schematic, is routed, is clean in both DRC decks and matches in both LVS engines on both PDKs; an ECO keeps its placement |
| U | Unified package | **Reached:** PLT-1 to PLT-3 done; every suite and every reference design's DRC/LVS signoff passes after the rename |
| M3 | Validated power comparison | PWR-1 and PWR-2 done; the HW_FET vs PWR_FINGER comparison rerun with validated Ron and gate RC on both devices |
| E | Editing | The buck stage is laid out with click-and-route; every DRC/LVS issue shows up before saving; a deliberately introduced short is located on the layout in one click |
| M4 | Power signoff | The buck stage passes DRC, LVS, ERC, EM/IR and SOA; the two-stage OTA passes the constraint checker |
| M5 | Mixed-signal top | **Reached:** `buck_ctrl` (RTL-12) is clean in both DRC decks and matches in both LVS engines. The power stage with a small digital controller (an RTL block) passes top-level DRC and LVS in both engines |
| T | Three PDKs | The reference designs that exist on sky130A pass DRC and LVS on gf180mcuD and IHP SG13G2 |
| S | Simulation | One click runs a pre- vs post-layout corner comparison of the power stage; a sweep over CC_ARRAY patterns ranks them by post-layout offset |
| M6 | First tutorial | A new user installs the flow and finishes the 5T OTA tutorial in an afternoon (tutorial and its GUI test done; left: a new user trying it) |

At least one end-to-end tutorial ships with each milestone (DOC-1).

## Order

- **Done:** the sidecar (PLT-4 → PLT-5; the unification PLT-1 to PLT-3) before more room
  or RTL features are built on the current storage. In parallel: Ron validation (PWR-1) and RTL supply pins
  (RTL-1).
- **Next:** first the signoff and simulation groundwork found in the serdes_sky130 review (VER-8 and PLT-6
  done): more SIM-4 sweeps on SIM-6's runner and SIM-7's grid (both done). Then the IHP base (PDK-1) and the power FET ports (PWR-7, PWR-8). Editing milestone E (its
  items RTE-3 and VER-3 are done; left: the buck stage laid out by click-and-route as its check, now that wire
  widths per route, RTE-11, which its power nets need, are built). RTL on
  gf180mcuD (RTL-9).
- **Layer options:** sky130A's (PDK-3) before gf180mcuD's metal stacks (PDK-4).
- **Shared tapeout programs (TPO):** TPO-7 (small) is left. The others are done; the cell
  templates are still to be tried on ASIC Zoo's own.
- **Later:** everything else, in the cut order below.

## Workstreams

### SCH: Schematic to layout

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| SCH-1 | Cross-probing with xschem: select a device or net on one side, see it on the other (done: KLayout to xschem, Show selection in xschem; xschem to KLayout, Follow xschem selection, polled, on by default) | Done | Should | — | — | [schematic.md](guide/schematic.md#in-klayout-the-klayout-tools-menu) |
| SCH-2 | Per-instance power device choice: map each schematic FET to PWR_FINGER or HW_FET from the Schematic tab; exit on the buck with one switch of each kind (done: Schematic > Device setup… > Device types, replaced in place and restored when changed back, Ron per choice, a warning when a waffle's W differs from the schematic's, a finger cell's length, rows and grid with its size shown and a suggested shape; left: Ron in the dialog, undo of the stored choice) | Partial | Should | 1–1.5 | PLT-2 | [power-device-choice.md](design/power-device-choice.md) |
| SCH-3 | Importer gaps: `.param`, `.include`, more sky130 devices (varactors, generic resistors, photodiodes, drain-extended transistors; varactors and li/metal resistors match in the KLayout deck, not in netgen) | Done | Should | — | — | [schematic.md](guide/schematic.md#limits) |
| SCH-4 | Standard cells in schematic-driven layout: imported as the library's cells, Place standard cells in rows with taps and end caps, LVS with the library's netlist in both engines | Done | Should | — | — | [schematic.md](guide/schematic.md#standard-cells) |
| SCH-5 | Room follow-ups: native Move and Undo of a room selection (also with the room layer hidden), Reconnect room for the wires crossing its edge, Route branch tags kept by Copy room and Make block from room | Done | Should | — | — | [schematic.md](guide/schematic.md#rooms) |
| SCH-6 | CDL import | Done | Could | — | — | [schematic.md](guide/schematic.md#pieces) |
| SCH-7 | Flight lines labelled with their net name (in the view, readable at any zoom) | Done | Should | — | — | [schematic.md](guide/schematic.md#in-klayout-the-klayout-tools-menu) |
| SCH-8 | Update schematic from layout: the devices whose W, L, nf or copies (m) differ from the link, as a checklist; the accepted values written into the open schematic through xschem's Tcl server (undoable there), never over an expression, copies of an m > 1 device as one change | Planned | Should | 2 | SCH-1 | [layout-features.md §8](design/layout-features.md#update-schematic-from-layout-sch-8) |
| SCH-9 | xschem-tools to KLayout: a listener on 127.0.0.1 (`KT_LAYOUT_PORT`, 2023) for the xschem contract's newline-delimited JSON messages; ping/pong, and select_instances answered with ack (found, missing), next to the polled Follow xschem selection | Done | Should | — | SCH-1 | [schematic.md](guide/schematic.md#from-xschem-show-in-layout-and-push-to-layout), [contract](contracts/xschem/messages.md) |
| SCH-10 | Push to layout from xschem: push_to_layout runs Update from schematic on the layout linked to that schematic, without the file dialog, as one undo step; not_linked, ambiguous and busy answered as errors | Done | Should | — | SCH-9 | [schematic.md](guide/schematic.md#from-xschem-show-in-layout-and-push-to-layout), [contract](contracts/xschem/messages.md) |
| SCH-11 | Testbench sources left out of an import: `lvs_ignore 1` when a schematic is netlisted, so stimulus symbols with `lvs_ignore=open` are not reported as unmapped | Done | Should | — | — | [schematic.md](guide/schematic.md#pieces), [contract](contracts/xschem/symbols.md) |
| SCH-12 | Transistors wired with source and drain swapped, as LVS accepts them: read from the wiring instead of reported as a short, with the flight lines, the Route tool, Route all, Move Routed, Abut and Reconnect changed devices following. Matched and abutted devices, arrays, power cells and models with a different drain keep the schematic's orientation | Done | Could | — | — | [schematic.md](guide/schematic.md#source-and-drain-swapped) |
| SCH-13 | MIM capacitors outside the size range of the PDK's cell refused at import, with the equal units to enter in the schematic, instead of drawn at the nearest size the cell allows | Done | Should | — | — | [schematic.md](guide/schematic.md#limits) |

### PLC: Placement

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| PLC-1 | Initial placement on import, and Place again for a selection or room: `park`, `schematic` (flat and hierarchical xschem sheets) and `connectivity` (springs, annealing, a constraint-graph legaliser), on sky130A and gf180mcuD. Connectivity gives the shortest wiring on all seven reference designs. Matched groups and pairs (constraint file, or detected) placed as one row; edited in Schematic > Device setup…; Rooms > Fit room to devices after an overflow. Left: connectivity for an ECO's new devices | Partial | Should | 1 | — | [placement.md](design/placement.md#whats-left) |
| PLC-2 | Shared wells, implant fill and a contacted tap ring for linked core MOS groups. Supports a selection, a room or opt-in import on sky130A and gf180mcuD. Member changes are flagged for regeneration | Done | Should | — | — | [layout-features.md §2](design/layout-features.md#2-wells-implants-and-taps-for-a-group) |
| PLC-3 | Abutment of Magic's MOS cells (stage A): Abut and Chain for linked transistors on sky130A and gf180mcuD, with broken abutments in the check ([guide](guide/schematic.md#abutment-plc-3)), and Fold, which chooses `nf` for a row height ([guide](guide/schematic.md#fold-to-a-height-plc-3)). Move Routed snaps a dragged transistor onto a strip it can share and moves a row as one ([guide](guide/routing.md#move-routed)) | Done | Should | — | — | [layout-features.md §1](design/layout-features.md#1-abutment-chaining-and-folding) |
| PLC-4 | Symmetric editing: edits on one side mirrored about an axis (from the constraint file); Chain keeping matched pairs symmetric about the row's centre | Planned | Should | 1 | MAT-1 | — |
| PLC-5 | Floorplanning aids: place by hierarchy or constraint group, rows, regions | Planned | Could | 1 | MAT-1 | — |

### RTE: Routing and editing

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| RTE-1 | Spacing halos in the Route tool: while a wire is drawn, the area its metal may not enter on the active layer is shaded, from the same obstacles and distances as the router (wide metal and MIM capacitors too); a wire stopped by a wall shows the gap and the minimum | Done | Should | — | — | [routing.md](guide/routing.md#in-klayout) |
| RTE-2 | Maze workflow refinements after hands-on use: locking the destination, waypoints, finishing; preference for fewer bends or vias | Partial | Should | 0.5 | — | [routing.md](guide/routing.md#maze-routing-to-a-destination) |
| RTE-3 | Move Routed: validate on working layouts (moves, blocked moves, Undo, DRC and LVS on both PDKs) and reconnect the dangling branches a move leaves (dead ends removed after a move and by Remove stubs, port labels on the device move with it, cut-and-rejoin of the device's own routing, guard-ring ties kept, base-layer checks; every sky130A OTA device and 20 of 30 small gf180mcuD moves clean in KLayout and Magic DRC and LVS, the rest refused with the reason; blocked moves and Undo checked in the GUI) | Done | Must | — | — | [routing.md](guide/routing.md#move-routed) |
| RTE-4 | Keep routing after a PCell's contacts change: reconnect affected branches to valid contacts on the same net, flag what needs manual repair | Done | Should | — | — | [routing.md](guide/routing.md#reconnect-changed-devices) |
| RTE-5 | Whole-net unroute and ECO rip-up | Done | Should | — | — | [routing.md](guide/routing.md#unroute-a-whole-net-and-the-rip-up-after-an-eco) |
| RTE-6 | VIA_STACK arrays for wide wires; a faster grid for long connections (done: the arrays came with RTE-11 and RTE-7's cuts per via; long searches follow a coarse map of the obstacles and Route all no longer extracts after every wire, so the buck's 66 connections take 7 s instead of 30 s and the LDO's 24 take 2.3 s instead of 8 s) | Done | Should | — | — | [routing.md](guide/routing.md#how-it-routes) |
| RTE-7 | Per-net router rules: width, spacing, via count, pin-to-trunk and shields (done: width, spacing to other nets and cuts per via from the constraint file's net classes, edited in Route > Net rules, followed by Route all and every other routed connection; a wire steps down to the minimum only where it does not fit, such as at device pins; clean in both decks on both PDKs; Trunk with taps draws a supply line in two clicks, on any metal, and joins every pin of its net to it; Shield a net fills the room beside a net's wires with a quiet net's metal, tied, and says how much is covered) | Done | Should | — | — | [routing.md](guide/routing.md#net-rules), [layout-features.md §6](design/layout-features.md#6-router-rules-per-net-and-pin-to-trunk-routing) |
| RTE-8 | Minimum area on unrouted gate pads | Done | Should | — | — | [routing.md](guide/routing.md#small-metal) |
| RTE-9 | Paired and differential routing with length matching | Planned | Could | 1–2 | RTE-7 | — |
| RTE-10 | Drag route segments: move a straight run of a routed wire across itself with its neighbours stretching, end jogs, lining up and merging with a parallel run, corner flip, splitting a run; the wires that land on it and the port labels go along; redrawn through the router's clean-up and checks from the centreline recorded with each leg, or read from the shapes of a wire without a record | Done | Should | — | — | [routing.md](guide/routing.md#drag-segment) |
| RTE-11 | Wire width per route (first step before RTE-7): a width for the leg being drawn in the Route tool (`[` / `]` or a width field, snapped to the grid, never below the minimum) and a `width` argument to the maze router and Route all; clearances, dressing and checks sized from that width instead of the layer's minimum; a layer change on a wide wire gets a via array sized to the wire (the VIA_STACK cut rules); the width kept in the branch record so Move Routed, Unroute and RTE-10 keep it (done: the engine, `[` `]` and Route width in the Route tool, via arrays with gf180mcuD's array spacing, the width kept on the branch, clean in both decks on both PDKs; the keys checked under Xvfb, every route suite passing; Move with routing on wide branches steps down at the pins, RTE-7) | Done | Should | — | — | [routing.md](guide/routing.md#wire-width) |
| RTE-12 | Unroute connection: click a wire and remove only the stretch between the two nearest junctions (a tee, a via stack to other routing, or a device or block pin), whatever order the branches were drawn in; Unroute branch refuses or takes too much when a later branch landed on the one clicked. Junctions from the routed metal's connectivity, not from branch tags; what is left dangling goes the way Remove stubs takes it; one undo step | Done | Should | — | — | [routing.md](guide/routing.md#unroute-a-connection) |
| RTE-13 | Faster editing on mid-size designs: lag in the Route tool and while routing on designs as small as the Miller OTA. The fixes S-17 points to (likely: incremental extraction after a route instead of the whole cell, connectivity re-checked only around what changed, previews built on a cached grid) (done: bounded searches with a shared budget, byte-sized grid masks and an exact 3D heuristic, a second, longer search in Route all for the nets that reached the limit, the hover grid no longer rebuilt on every move, capped Ctrl-hover previews, Remove stubs on cached cell abstracts (V. Prajapati); a hover over a spot no wire can reach fails at once: on the Miller OTA such previews took 63 ms on average and up to 272 ms, now 1 ms and 6 ms; Move Routed previews wait for the cursor to rest (twice the last plan's time, up to 0.8 s) and are kept per offset, so a drag no longer stalls on a plan per grid step (0.22 s per plan on the Miller OTA, 0.51 s with 2 um wires). the router's extraction now runs on the placed cells' cached abstracts (Move Routed plans share them with their scratch copy): a plan on the buck 5.0 s on average to 1.2 s, on the Miller OTA with 2 um wires 0.51 s to 0.34 s. Left: the maze search and grid build per reconnecting wire, which now dominate) | Partial | Should | 0.75–1.5 | S-17 | — |
| RTE-14 | Fix antennas: a jump to the metal above next to each gate whose antenna ratio is too high, in the wires the router drew, DRC-checked, in one undo step; every gate of a net measured, in the antenna check too (Magic checks one). Where no jump fits, the PDK's antenna diode goes in through the schematic | Done | Should | — | — | [routing.md](guide/routing.md#fix-antennas) |
| RTE-15 | Routing order: priority groups of nets (set like a layer list in Route > Routing order...) that Route all routes first, group by group, then the rest; stored in the link | Done | Should | — | — | [routing.md](guide/routing.md#routing-order) |
| RTE-16 | Wiring keeps clear of MIM capacitors: the router, the Route tool, Drag Segment, Move Routed and Grow small metal know the distances of cuts and of the bottom plate's metal to a capacitor, on both PDKs | Done | Must | — | — | [routing.md](guide/routing.md#how-it-routes) |
| RTE-17 | Route all finishes what a wire drawn earlier closed in: the wires around a failed connection taken out and routed again in other orders, away from other nets' contacts, kept only when fewer connections stay open; joints at narrow gate pads widened away from the metal beside them. Every sky130A transistor and inverter of a sweep over L and number of fingers routes, on which 56 of 216 ended with an open | Done | Must | — | — | [routing.md](guide/routing.md#a-connection-that-fails) |
| RTE-18 | `V` in the Route tool: the leg to the cursor, a via there and on one metal up (Shift+`V`: down), as one undo step; refused with the reason where there is no such layer or the via would break a rule | Done | Should | — | — | [routing.md](guide/routing.md#in-klayout) |
| RTE-19 | Feedback while a device is dragged with Move Routed: its shapes and the ends of its flight lines follow the cursor, and it snaps to the smallest spacing, to a line with a neighbour or to a strip it can share, with the active snap drawn and named; Ctrl turns snapping off | Done | Should | — | — | [routing.md](guide/routing.md#move-routed) |
| RTE-20 | 45° bends for wires drawn by hand in the Route tool: `A` switches between them and right angles, with the same live checks; li on sky130A stays at right angles. The router, Drag Segment and Unroute connection draw or take none | Done | Could | — | — | [routing.md](guide/routing.md#45-bends) |
| RTE-21 | Spacing feedback in KLayout's own Box, Polygon, Path, Instance, Move and Partial tools: the places a shape may not go are shaded and gaps that are too small are shown with their value and the minimum, by the Route tool's rules; the flight lines of a moved device follow it; a menu item switches it off | Done | Should | — | — | [routing.md](guide/routing.md#spacing-in-klayouts-own-tools) |
| RTE-22 | Wires at the exact minimum spacing in the Route tool: beside a wall a leg leaves the 0.05 µm steps and lies where the spacing is just kept, on the manufacturing grid, over its whole run and with 45° bends too; the next leg goes on from there, and Drag Segment takes such runs. Vias and the maze route stay on the steps | Done | Could | — | — | [routing.md](guide/routing.md#in-klayout) |
| RTE-23 | See-through shading of the places where metal may not go, in the Route tool and KLayout's own tools, so the layout under it stays readable; a menu item switches back to the pattern, which also takes over where the tint can't be drawn | Done | Could | — | — | [routing.md](guide/routing.md#in-klayout) |
| RTE-24 | Spacing beside wide metal and small holes: the wide-metal spacing from the width where the decks start to ask for it, judged on the whole shape, on gf180mcuD's metal4 and metal5 too; gaps under it in a net's own metal, and holes under the minimum area, are filled by the router's clean-up or reported by its check | Done | Should | — | — | [routing.md](guide/routing.md#how-it-routes) |

### VER: Verification and extraction

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| VER-1 | Live DRC, the quick checks and the deck (done: tier 0 finds corner-to-corner gaps and necks as the decks do, its labels and entries give the measured value, an edit is checked when it is made instead of on the next poll, and the markers show the two edges, where one would be legal, and which violations are new; left: Magic rule comparison beyond spacing, deck groups by changed layer, more tier-0 rules (enclosure, area, notch, wide spacing)) | Partial | Should | 1–2 | — | [live-drc.md](guide/live-drc.md#performance-and-remaining-work) |
| VER-2 | Live checks on large layouts: cache terminals, measure, then incremental or off-thread checks if needed | Partial | Should | 0.5–1 | S-3 | [live-performance.md](design/live-performance.md) |
| VER-3 | LVS debug aids: short locator (shortest path between two nets), open locator, per-device parameter differences on the layout (against the schematic link) | Done | Should | — | — | [schematic.md](guide/schematic.md#in-klayout-the-klayout-tools-menu) |
| VER-4 | On-demand LVS in the Verify tab, with a mismatch list that cross-highlights nets | Done | Should | — | — | [lvs.md](guide/lvs.md#on-demand-in-klayout) |
| VER-5 | kpex RC extraction on HW_FET, PWR_FINGER and a CC array | Done | Must | — | — | [extraction.md](guide/extraction.md) |
| VER-6 | Overlap C and loop L with Palace through klayout_em_export | Planned | Could | 1 | — | — |
| VER-7 | Magic signoff runs fail on errors in their log (a failed GDS read, a missing cell), not only on a missing end marker | Done | Should | — | — | [schematic.md](guide/schematic.md#overlays-and-the-tapeout-gds) |
| VER-8 | Signoff receipts: signoff writes a JSON record per design (DRC and LVS per engine, GDS and schematic SHA-256, package and image versions); one health table over every reference design, read from the receipts (done: `verify.receipt` and `tools/verify/audit.py`, the table in [designs/README.md](../designs/README.md#signoff-health); receipts for all ten reference layouts, all passing; `audit.py --check --strict` in CI) | Done | Should | — | — | [tapeout-checks.md](design/tapeout-checks.md#ver-8-signoff-receipts-and-the-health-table) |
| VER-9 | Sign off from the menu: Magic DRC and netgen LVS of the active cell in the background, the result in a message and the Issues tab | Done | Should | — | VER-4 | [lvs.md](guide/lvs.md#on-demand-in-klayout) |
| VER-10 | Experimental RustDRC and RustLVS (RustEDA, built from a pinned revision by `install.sh --with-rust`): one-shot runs and Live RustDRC under More tools > Verify > Experimental Rust (done: RustDRC clean on every reference design and naming Magic's rule on seeded errors; RustLVS gets the reference with units and per-finger widths, its included files and the standard cells' CDL, and agrees with netgen on 3 of 14 reference designs; left, in RustLVS: PDK resistor models, the gf180mcuD substrate, MIM capacitors, the HW_FET waffle, black boxes and dummy devices) | Partial | Could | 0.5 | — | [live-drc.md](guide/live-drc.md#experimental-rust-checks) |

### MAT: Matching and constraints

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| MAT-1 | Constraint file (YAML next to the schematic): matching groups, symmetry axes, net classes, shielding; pre-filled by MAGICAL/ALIGN-style detection; compatible with Undine's intent format (left: the Undine converter) | Done | Must | — | — | [constraints.md](guide/constraints.md) |
| MAT-2 | Constraint checker: centroid, symmetry, net-class width, via count; diffusion sharing and an array guard ring in CC_ARRAY (done: the checker, the array guard ring round the whole array or round the units with the trunks beside it, sources shared between neighbouring units) | Done | Must | — | — | [constraints.md](guide/constraints.md#the-checker-mat-2) |
| MAT-3 | CC_ARRAY routing for MIM capacitors and poly resistors. Capacitors support common-plate routing, dummies and a parasitic report. Resistor units support series strings or parallel banks per device with a shared body connection. Both PDKs have KLayout and Magic DRC and Netgen LVS coverage | Done | Should | — | — | [Resistor routing](guide/centroid.md#routing-poly-resistor-arrays-mat-3), [MIM routing](guide/centroid.md#routing-mim-capacitor-arrays-mat-3), [capacitor routing design](archive/cap-routing-prior-art.md) |
| MAT-4 | Analog building blocks (diff pair, ratioed mirror, cascode, cross-coupled pair) with their own constraint entries; shielding and isolation structures | Planned | Should | 2 | MAT-2 | — |
| MAT-5 | Mismatch estimates in the constraint checker, with variation statistics: tolerance factors, yield confidence intervals, RSS budgets, and a Pelgrom fit from a CACE Monte Carlo run where a PDK publishes no coefficients (S-11) | Partial | Should | 0.75 | MAT-2 | [centroid.md](guide/centroid.md#local-process-mismatch) |
| MAT-6 | Bandgap BJT array: 1:N PNPs in common centroid with dummies and balanced routing | Planned | Should | 2 | — | [layout-features.md](design/layout-features.md#preliminary-to-check) |
| MAT-7 | Tapped resistor string (RES_STRING): equal units with a tap between any of them, dummies, a ring, in string order over several rows or in common centroid, one or several matched strings; a schematic's resistors made into one from their nets | Done | Should | — | MAT-3 | [centroid.md](guide/centroid.md#tapped-resistor-strings-res_string-mat-7) |
| MAT-8 | CC_ARRAY polish: trunks over the FET area as an option, readable multi-line errors, labels on every PDK | Done | Could | — | PLT-4 | [centroid.md](guide/centroid.md#routing) |
| MAT-9 | Matched arrays from the schematic: imported transistors (selection, or the constraint file's common-centroid groups; a multiplied device, m > 1, as one letter with all its copies) replaced by one routed CC_ARRAY that the check, router, Move and LVS (dummies filtered) take as one device; split back; kept through schematic updates. sky130A, where CC_ARRAY routes; left: gf180mcuD and IHP once CC_ARRAY routes there | Done | Must | — | — | [centroid.md](guide/centroid.md#in-a-schematic-driven-layout-matched-arrays) |
| MAT-10 | CC_ARRAY connections: one common gate, diode-connected devices, and presets for a differential pair, a current mirror, a common gate and diodes; Make matched array reads them from the schematic's nets, and an update reports an array whose connections changed | Done | Should | — | MAT-9 | [centroid.md](guide/centroid.md#routing) |
| MAT-11 | CC_ARRAY units with guard rings of their own: neighbouring rings overlapped into one rail, and metal1 with contacts over the rings (both PDKs) | Done | Could | — | — | [centroid.md](guide/centroid.md#placement-and-drc) |
| MAT-12 | Resistor DAC blocks on RES_STRING: an R-2R ladder from equal units, and a string drawn twice in opposite directions with its taps joined, which cancels a straight gradient in a ladder of 64 steps or more | Planned | Could | 1 | MAT-7 | — |

### GEN: Structure generators

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| GEN-1 | METAL_MESH: staggered slits inside a single metal polygon with edge and via connections preserved, or strips joined by vias across metals. The selection tool saves editable settings in the GDS. KLayout and Magic metal checks and net extraction cover both PDKs | Done | Should | — | — | [generators.md](guide/generators.md#metal_mesh) |
| GEN-2 | VIA_WALL along an outline (done: the PCell in both libraries on a p-tap or n-tap ring or none, one or two rows, openings per metal, Generators > Via wall around selection; DRC-clean in both decks on both PDKs; left: measuring the coupling it removes with kpex, and openings offered by the Route tool) | Partial | Should | 0.5 | — | [layout-features.md](design/layout-features.md#via-wall-via_wall) |
| GEN-3 | DECAP_FILL as one block, with its equivalent device written back to the schematic: DECAP, a transistor or MIM decap of the schematic with its m copies and straps as one block on both PDKs, clean in both decks, matching in both LVS engines, chosen in Schematic > Device setup; Schematic > Fill area with decaps fills the free part of an area or a room and adds the devices to the xschem sheet, proven by xschem's netlist before it is written | Done | Should | — | — | [generators.md](guide/generators.md#filling-an-empty-area), [layout-features.md](design/layout-features.md#decoupling-capacitor-filler-decap_fill) |

### PWR: Power devices and analysis

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| PWR-1 | Validate `ron` and `finger.ron_metal` against Magic `extresist` (small array) and Elmer (3×3); add the diffusion under the squares and current crowding if the error is large; rerun the HW_FET vs PWR_FINGER comparison (done: diffusion added, finger FETs to W 200 agree with `extresist` within -7 to +18 %, kpex confirms metal and contacts within 4–14 %, and the comparison is rerun with the diffusion on both devices, HW_FET still 2.5–3.7× worse on Ron·A. Left, blocked: Elmer is not in the 2026.11 image, so HW_FET's diffusion (27–49 % below `extresist` on the 4x4) has no independent check and its figures stay a lower bound) | Partial | Must | 1–1.5 | — | [power-analysis.md](guide/power-analysis.md) |
| PWR-2 | Gate RC for PWR_FINGER, so Ron·Qg compares generator against generator | Done | Should | — | — | [power-analysis.md](guide/power-analysis.md#the-same-for-pwr_finger-gate---finger) |
| PWR-3 | `ron` and `gate` for any net or device (pad to device), with the same heatmap | Done | Should | — | — | [power-analysis.md](guide/power-analysis.md#any-net-pad-to-devices-pwr-3) |
| PWR-4 | EM/IR from simulated currents (CACE/ngspice branch currents mapped onto nets, `ron.Mesh` for density and IR); limits as inputs flagged unverified | Done | Must | — | — | [power-analysis.md](guide/power-analysis.md#em-and-ir-from-simulated-currents-pwr-4) |
| PWR-5 | Power and general ERC: voltage-aware spacing, latch-up for any layout, SOA, ESD clamp path, floating gates and wells, missing taps (left: ESD clamp paths) | Partial | Should | 0.25 | — | [erc.md](guide/erc.md) |
| PWR-6 | Average power and power density from a transient simulation, mapped onto the layout | Done | Should | — | — | [power-analysis.md](guide/power-analysis.md#where-the-power-goes-loss-pwr-6) |
| PWR-7 | PWR_FINGER on gf180mcuD (`nfet_03v3`, `pfet_03v3`, `nfet_05v0`, `pfet_05v0`; metal2 or metal2+metal3 buses, body tied to the source or its own B pin; one tile): DRC-clean in KLayout and Magic, LVS-matched in KLayout and netgen; Ron, Ron·area and Ron·Qg from `finger.point` with gf180's resistances and models | Done | Should | — | — | [pwr-finger.md](guide/pwr-finger.md#on-gf180mcud) |
| PWR-12 | PWR_FINGER on IHP SG13G2 (split from PWR-7 so the gf180mcuD part does not wait on PDK-1) | Planned | Should | 0.5–1 | PDK-1 | — |
| PWR-13 | Qg with the gate wiring: the gate net's capacitance from kpex added to the model's charge, in `finger.point` and `sweep.point` on both PDKs, and HW_FET compared with PWR_FINGER again | Done | Should | — | — | [power-analysis.md](guide/power-analysis.md#qg-with-the-gate-wiring-pwr-13) |
| PWR-14 | PWR_FINGER with long fingers, for a switch drawn between two pads: `rows` cuts each finger into poly segments with their own gate bars, `grid_w` adds a met3/met4 S/D grid over the fingers (sky130A); DRC-clean in both decks and one device in both LVS engines, in the PCell; the metal and contacts agree with kpex within 5 %, rows without the grid with `extresist` within 3–11 % (on a grid device `extresist` reads 1.8× the model, unexplained) | Done | Should | — | — | [pwr-finger.md](guide/pwr-finger.md#long-fingers-rows-and-the-met3met4-grid) |
| PWR-8 | HW_FET on gf180mcuD and IHP SG13G2 with full functionality, including the rotated 45° waffle | Planned | Should | 3–4 | PDK-1, PWR-12 | [hw-fet.md](guide/hw-fet.md#limits) |
| PWR-9 | HV devices in both power generators (gf180mcuD 10 V LDMOS, IHP HV) | Planned | Could | 1 | S-12, PWR-8 | — |
| PWR-10 | Redo the gate-resistance figures of `tools/power/gate_resistance.py` for the current HW_FET | Done | Could | — | — | [hw-fet.md](guide/hw-fet.md#limits) |
| PWR-11 | Sense FET in PWR_FINGER: a unit string (`20A:3B:20A`) splits the drains into main and sense with an exact ratio, a separate sense drain bus re-joined on met3, Kelvin taps; DRC and LVS clean as two devices sharing G, S, B | Planned | Could | 1–1.5 | — | [sense-fet.md](design/sense-fet.md) |

### RTL: Mixed-signal and RTL blocks

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| RTL-1 | Supply pins as explicit pins on the RTL symbol; edge supply pins with strict signal-pin matching | Done | Must | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-2 | Pin editing: placed buses and port ranges flip to the opposite edge or rotate to an adjacent one in one undo step; named pin groups kept with the room; ports spread evenly over an edge (done: rotation, named groups, spreading, and a one-step fix in the pin check for an edge's displaced pins after a library change, each to the nearest track of the new grid, previewed, one undo step; splitting is two ranges). Left: groups that follow a mirrored room, a picker that stays open with multiple selections; found (bug): after pins are moved and the block is hardened again, the pin-plan overlay (255/21, dashed grey) still shows the old pin positions | Partial | Should | 0.5 | — | [rtl.md](design/rtl.md#defining-the-pins) |
| RTL-3 | Timing: per-port and per-bus overrides, min/max delays, load and slew, expert SDC files | Done | Should | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-4 | Floorplan: user-drawn exclusion regions, routing obstructions, validated buffer reservations | Planned | Could | 1–2 | S-4, S-5, S-6 | [rtl.md](design/rtl.md#library-selection-and-floorplanning-preview) |
| RTL-5 | Live DRC at the box edge and its pins against the surrounding layout | Done | Should | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-6 | Interactive power pins: VPWR and VGND placed as a pair on the strap pair nearest a click, at the room edge; kept through the pin check, Shrink and the size search; straps extended to the edge at harden (done: hardened clean by LibreLane on the top and bottom edges; left: a side-edge (met5) run; the Route tool and Route all reach met4 supply pins and straps in a layout with an RTL block) | Partial | Should | 0.25 | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-7 | Compare standard-cell library estimates on the same room. HD, HDLL, HS, LS, MS and HVL estimates verified. HD, HDLL, HS, LS and MS passed fixed-pin hardening. LP needs a LibreLane config, track grid and default timing view. HVL hardening has Magic signoff issues | Partial | Could | 1 | — | [Compare RTL library fit](guide/rtl-blocks.md#compare-standard-cell-libraries) |
| RTL-8 | Run history and comparison between runs for the same room | Done | Could | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-9 | The RTL flow on gf180mcuD, then IHP SG13G2. Library fit comparison works in KLayout for gf180mcuD and headless on both PDKs. Fixed-pin hardening and GDS import remain | Partial | Should | 2–3 | S-7, S-16 | [Library results](design/rtl.md#standard-cell-comparison-across-pdks) |
| RTL-10 | Block abstracts: LEF (pins, obstructions, antenna) plus GDS, checked in a LibreLane macro-placement run | Planned | Should | 1 | S-9 | — |
| RTL-11 | Pads and ESD: evaluate the PDKs' IO libraries, add cells only where missing | Planned | Could | 1 | — | — |
| RTL-12 | Mixed-signal reference top: the power stage with a small digital controller (milestone M5) | Done | Must | — | — | [designs/README.md](../designs/README.md) |
| RTL-13 | Shrink a hardened room: smaller sizes verified by LibreLane, pins moved inwards (proportionally or packed), the smallest passing block applied without a second harden | Done | Should | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-14 | A simple PDN set-up dialog: outline, core area, pins and straps drawn as the settings change | Done | Should | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |
| RTL-15 | Open a hardened block in the OpenROAD GUI to inspect it | Done | Could | — | — | [rtl-blocks.md](guide/rtl-blocks.md) |

### SIM: Simulation

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| SIM-1 | Configs: a testbench switches each cell between schematic, kpex RC and C-only netlists (study OpenLayout's first) | Done | Must | — | — | [simulation.md](guide/simulation.md) |
| SIM-2 | CACE for corners, Monte Carlo and datasheets: datasheets for the 5T OTA, Miller OTA, bandgap, LDO, buck and mixed_top, schematic and Magic rcx views (done; `bandgap` has a Magic capacitance-only view, because Magic crashes on its resistance extraction, finding 38; kpex views are not used) | Done | Must | — | — | [designs/README.md](../designs/README.md#cace-datasheets-roadmap-sim-2) |
| SIM-3 | Power-stage testbench templates: switching loss, efficiency vs load, dead time, gate-drive energy | Done | Should | — | — | [simulation.md](guide/simulation.md#power-stages) |
| SIM-4 | Layout-in-the-loop sweeps: `sweep` over any PCell parameter set → extract → CACE → ranked table | Partial | Should | 1 | SIM-1 | — |
| SIM-5 | A thin front end with results history | Planned | Could | 1 | SIM-2 | — |
| SIM-6 | Run records and a shared batch runner: every ngspice run writes `<deck>.run.json` (the view of each cell, deck and input hashes, kpex version, image tag, git revision); batches run a smoke test first, cap each job's memory and resume | Done | Should | — | SIM-1 | [simulation.md](guide/simulation.md#run-records-and-batches) |
| SIM-7 | PVT grid for sweeps: MOS corner × supply × temperature, supplies per PDK, extremes run first | Done | Should | — | — | [simulation.md](guide/simulation.md#corners-supply-and-temperature) |
| SIM-8 | The xschem contract's sim config: `Config.load` accepts `version`, `models`, `analyses`, `output` and `control` next to the view keys; `--deck-only` writes the assembled deck for xschem-tools to run | Done | Should | — | SIM-1 | [simulation.md](guide/simulation.md#configs), [contract](contracts/xschem/sim-config.md) |
| SIM-9 | PVT batches for xschem-tools: `python3 -m klayout_tools.sim.pvt` runs SIM-7's grid on a testbench netlist with its sim config's views, one raw file per condition, and writes the contract's `results.json`; ihp-sg13g2 gets a PVT table | Done | Should | — | SIM-6, SIM-7, SIM-8 | [simulation.md](guide/simulation.md#pvt-batches-from-the-command-line), [contract](contracts/xschem/pvt-results.md) |

### PDK: PDK ports

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| PDK-1 | IHP SG13G2 base: rule table and probes, SDL maps and terminals, GUARD_RING, VIA_STACK, CC_ARRAY, KLayout-LVS settings, live DRC (tier 0 and deck, latency measured) | Planned | Should | 3–4 | PLT-2 | — |
| PDK-2 | Device-parameter translation layer: one neutral device description with an adapter per PDK; the SDL maps and the designs' `PROFILE`s move onto it | Planned | Should | 1–2 | — | [pdk-translation.md](design/pdk-translation.md) |
| PDK-3 | sky130A layer options, chosen per project: the RDL (thick copper above met5, 74/20; rdl.1 and rdl.2 10 µm width and spacing, rdl.3 and rdl.6 around pads) in the rule table, VIA_STACK, METAL_MESH and the power tools; a common-bottom-plate cap_mim_m3_2 array with RDL top-plate trunks; Magic DRC and extraction with it. The KLayout MR deck forbids RDL on the shuttles (MR_rdl.CON.1), so the option says which shuttles allow it, and the deck rule is left on otherwise. Then sky130B (ReRAM between met1 and met2), once the image has that PDK | Planned | Could | 1–1.5 | — | — |
| PDK-4 | gf180mcuD metal stacks: the deck's variants A to F (3 to 6 metal layers; top metal 6K, 9K, 11K or 30K; MIM option A, between metal2 and metal3, or B) chosen per project. Rule-table values that follow the variant (top-metal width and spacing, which metal is the top), the variant passed to DRC and LVS, and MIM routing for option A. Today everything assumes variant D (5 layers, 11K, MIM B) | Planned | Could | 1.5–2 | PDK-3 | — |

### PLT: Platform

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| PLT-1 | Shared `core`: one PDK lookup, overlay layer and property-key registries, action registry, sidecar I/O | Done | Must | — | — | [unification.md](archive/unification.md) |
| PLT-2 | The rename: `klayout_tools` namespace, one library per PDK, one autorun macro, one top-level menu, `grain.xml`; every reference design regenerated and signed off again; version 0.12 | Done | Must | — | — | [unification.md](archive/unification.md) |
| PLT-3 | RTL split out of `schematic`; sidebar and menus moved into `workbench`, so dependencies run one way | Done | Must | — | — | [unification.md](archive/unification.md) |
| PLT-4 | Overlays: layer-panel group, CC_ARRAY labels to 255/30, failed PCells fail signoff, Save tapeout GDS, lost-room warning | Done | Should | — | — | [overlays.md](archive/overlays.md) |
| PLT-5 | Rooms and RTL pin plans in `<layout>.kt.json`, edited through an overlay layout | Done | Should | — | — | [overlays.md](archive/overlays.md#part-c-as-built) |
| PLT-6 | Tapeout target: density per 700 µm window (from 70 µm tiles), fill as a separate cell with keepouts from the sidecar, Magic antenna check; then seal ring, merge and one "run everything" target (done: sky130A density, `python3 -m klayout_tools.verify.fill`; the antenna check with Magic on both PDKs, `verify.antenna`; Verify > Tapeout checks with both in the marker browser; fill with Magic as a cell of its own, thinned to the limits, merged for the foundry, Magic DRC clean; gf180mcuD density (whole die) and fill (the PDK's KLayout script, keepouts on NDMY); keepouts drawn on their own overlay (Draw fill keepout); Save tapeout GDS with fill in the background; the seal ring from each PDK's generator; one command from the working layout to the checked foundry GDS, `python3 -m klayout_tools.verify.tapeout`, on both PDKs) | Done | Should | — | PLT-4 | [tapeout-checks.md](design/tapeout-checks.md#plt-6-density-fill-and-antenna) |
| PLT-7 | GUI regression: switching cells with a deck job pending, tab and live-check settings kept when the dock collapses | Done | Should | — | PLT-3 | `tests/gui/test_regress_gui.py` |
| PLT-8 | Visual layout diff in pull requests (per-layer XOR). The comparison CLI writes an inspectable GDS with `--xor-gds diff.gds`; left: publish the diff on pull requests | Partial | Could | 1 | — | [compare_gds.py](../tools/compare_gds.py) |
| PLT-10 | Reproducible test runs: one Docker entry point from a clean clone (`scripts/test_in_docker.sh`), logs and a JUnit summary in `out/logs`, the fast tier on every push and the full suite nightly or on the `full-tests` label, every GUI test in a KLayout home of its own | Done | Should | — | PLT-7 | [TESTING.md](../TESTING.md) |
| PLT-11 | Manual mode: the menu and Layout sidebar switch to generators, Flatten selected instances (one undo step), DRC, extraction and LVS against a picked SPICE or CDL netlist, for layouts drawn without a schematic | Done | Should | — | VER-4 | [README.md](../README.md#manual-layout), [lvs.md](guide/lvs.md#lvs-in-manual-mode) |
| PLT-9 | `doctor` checks for the xschem side: the add-on's snippet, the hook block in project xschemrc files, the listen port set after the PDK rc, xschem and ngspice versions, contract versions; warnings only, nothing edited | Done | Could | — | — | [tutorial-ota5t.md](guide/tutorial-ota5t.md#1-check-the-installation), [contract](contracts/xschem/environment.md) |

### REF: Reference designs

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| REF-1 | Buck stage: an HW_FET switch variant, then the switching testbench on the extracted layout (done with the C view and with Magic's R-C view of the whole stage; left: kpex's RC view, which neither kpex 0.11.1 nor 0.13.0 finishes on the whole stage, upstream finding 37) | Partial | Must | 0.25 | — | [designs/README.md](../designs/README.md) |
| REF-2 | LDO and buck on gf180mcuD: both with PWR_FINGER switches, signed off in both engines and simulated | Done | Must | — | — | [designs/README.md](../designs/README.md) |
| REF-3 | 6-bit capacitor DAC: a MIM CC_ARRAY with a common top plate, signed off in both engines; DNL 0.025 LSB and INL 0.016 LSB on the extracted layout | Done | Should | — | MAT-3 | [designs/README.md](../designs/README.md#6-bit-capacitor-dac-cdac6) |
| REF-4 | Miller OTA and bandgap on gf180mcuD | Planned | Should | 1 | MAT-6 | — |
| REF-5 | The reference designs on IHP SG13G2 (milestone T) | Planned | Should | 2 | PDK-1, PWR-12 | — |
| REF-6 | Bandgap: general CC_ARRAY resistor routing and mismatch analysis | Partial | Should | 0.5 | MAT-7 | — |
| REF-7 | 5T OTA with matched arrays (`ota5t_cc`, sky130A): the input pair and the mirror as common-centroid CC_ARRAYs, routed, DRC (KLayout, Magic) and LVS clean | Done | Should | — | MAT-9 | [designs/README.md](../designs/README.md) |

### TPO: Shared tapeout programs

What a shared chip or a Tiny Tapeout program needs from klayout-tools, kept general: ASIC Zoo (80 × 50 µm analog
cells on a Tiny Tapeout tile) is the first user, and its specifics (the cell template, pin map, current limits,
tutorial, examples) live in a repository of its own that only fills these in. The rule for the split: if another
program would use it, it is here.

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| TPO-1 | Layer and device limits: a per-layout setting in the sidecar, the highest metal and any forbidden devices (sky130 MIM puts its top plate on met4); the routing tools stop at that metal, the generators' forms, Place cell and the import report follow it, live DRC marks any shape or device outside it | Done | Should | — | — | [live-drc.md](guide/live-drc.md#layout-limits) |
| TPO-2 | Cell templates: a YAML file with a cell's outline, pins (name, edge, layer, size, role), power pads and limits (TPO-1); New layout from template draws them, and an xschem symbol with the same pins is written, so an imported schematic links to them | Done | Should | — | — | [schematic.md](guide/schematic.md#cell-templates) |
| TPO-3 | Check against a template: under Verify, everything inside the outline, only allowed layers and devices, each pin present by name on its edge and connected, power pads clear and connected, optionally each matched group in a CC_ARRAY; results in the marker browser and the signoff receipt (VER-8) | Done | Should | — | — | [schematic.md](guide/schematic.md#check-a-cell-against-its-template) |
| TPO-4 | Tiny Tapeout analog export (sky130A): a file maps the cell's ports to the tile's pins; the cell is placed on the tile, wired, its unused outputs tied and the met4 power stripes drawn; writes `gds/<top>.gds`, `lef/<top>.lef`, `src/project.v` as a black box, `info.yaml` and `docs/info.md` | Done | Should | — | — | [tinytapeout.md](guide/tinytapeout.md) |
| TPO-5 | Testbenches from a template's ports: a CACE datasheet with a source or load on each pin by its role, the operating point and disabled current over the PDK's corners, supplies and temperatures, the supply current in Monte Carlo, and the limits from the template; runs on the schematic and, through a target (TPO-6), on kpex's netlist | Done | Should | — | SIM-2 | [simulation.md](guide/simulation.md#testbenches-from-a-cell-template) |
| TPO-6 | Run a target: one command running a list of steps from a file (export, DRC, LVS, template check, density, antenna, extraction, CACE), with each step's result in one JSON file and, if asked for, a signoff receipt; `verify.tapeout` stays the fixed foundry-GDS sequence for a chip | Done | Should | — | PLT-6 | [target.md](guide/target.md) |
| TPO-7 | Fix the install: publish klayout-tools at `uoftasic/klayout-tools`, beside klayout-magic-pcells, and point the README, `grain.xml` and the power-library guide there (done: published with tag v0.12.0; both grain URLs end in `.git` so Salt fetches them with git; `doctor` checks numpy, SciPy, Matplotlib and PyYAML; klayout-magic-pcells' grain names its `<url>` from v0.6.5); then DOC-2 (Salt Mine, IIC-OSIC-TOOLS) | Partial | Should | 0.1 | — | [README](../README.md#install) |
| TPO-8 | Check Tiny Tapeout accepts klayout-tools' GDS: its precheck passes on the 5T OTA's tapeout GDS and on exports of TPO-4, run locally; the GitHub action itself was not run | Done | Should | — | — | [tinytapeout.md](guide/tinytapeout.md#before-submitting) |

### DOC: Documentation and adoption

| ID | Item | Status | Priority | Effort | Needs | Details |
|---|---|---|---|---|---|---|
| DOC-1 | Tutorials on the reference designs, each ending in a signed-off GDS; the 5T OTA first (milestone M6) (done: `klayout_tools doctor`, the 5T OTA tutorial, run by `tests/gui/test_tutorial_gui.py`; left: the LDO and buck tutorials) | Partial | Should | 1.5 | PLT-2 | [tutorial-ota5t.md](guide/tutorial-ota5t.md) |
| DOC-2 | Distribution: Salt Mine listing, a PR to IIC-OSIC-TOOLS, pinned versions of adopted tools | Planned | Should | 0.5 | PLT-2 | — |
| DOC-3 | API docs for scripts (gdsfactory, gLayout, plain Python) | Done | Could | — | PLT-2 | [scripting.md](guide/scripting.md) |
| DOC-4 | Feedback: issue templates, a "used in a tapeout" list, a survey after a shuttle | Done | Could | — | — | [tapeouts.md](reference/tapeouts.md) |

## Investigations

| ID | Question | Blocks |
|---|---|---|
| S-3 | What does tier-0 DRC cost on the buck; does it need the cached cell abstracts too? | VER-2 |
| S-4 | How small a box LibreLane handles well (margins, tap cells and the PDN take a fixed share) | RTL-4 |
| S-5 | Is capping `RT_MAX_LAYER` enough to keep a box off the analog routing over it, or is an obstruction layer needed? | RTL-4 |
| S-6 | Does Yosys's synthesis area predict placed utilization well enough to reject a box early, and when does a box fail to route? | RTL-4 |
| S-7 | Does the CI image have the same LibreLane setup as the development container? | RTL-9 |
| S-9 | Does LibreLane's macro flow accept a KLayout-written LEF as is? | RTL-10 |
| S-10 | Do the PDKs' SPICE models read layout-dependent parameters (SA/SB, SCA) at all? | LDE extraction (backlog) |
| S-11 | Which mismatch parameters (Pelgrom A_VT, A_β; resistor and capacitor matching) each PDK publishes | MAT-5 |
| S-12 | Which HV devices each PDK offers with a usable model and DRC | PWR-9 |
| S-13 | Which placement encoding (coordinates, sequence pair, B*-tree). Answered: coordinates with a constraint-graph legaliser are enough for a first draft; sequence pairs when symmetry constraints come (PLC-4) | PLC-1 |
| S-14 | OpenOrchestrator's licence, if cross-probing uses it rather than xschem's Tcl server (moot: SCH-1 uses xschem's Tcl server) | SCH-1 |
| S-15 | Which reference designs already exist as open designs that could be reused rather than redrawn | REF |
| S-16 | GF180MCU-D and IHP SG13G2 library fit measured. For the encoder, the best fit on each PDK is the GF180 7-track 3.3 V library and IHP's 1.2 V library | RTL-9 |
| S-17 | Where the time goes when routing and editing mid-size designs (the Miller OTA, then the buck and the bandgap): a profile of hand wiring, Ctrl+click, Route all, Move with routing and live connectivity, separating extraction (`check.extract` runs on the whole cell after every inserted route), the connectivity check after each wire, the grid build, the A* search, clean-up and checks, and marker drawing; which of them grow with the design and not with the edit. First finding: plain hover over a blocked spot ran the detour search to its limit on every mouse move; second: what grows with the design is the router's flat whole-cell extraction, run after every wire a Move Routed plan adds (0.25 s each on the buck, 76 % of a 5 s plan; fixed with the cell abstracts). Then the maze search and grid build per wire (~30 ms each, more with wide wires) | RTE-13 |
| S-18 | How PWR_FINGER and HW_FET compare when they are wide: Ron (metal and diffusion), gate RC and Ron·Qg at W per finger of 100 to 200 um (PWR_FINGER, total W in the mm range) against an HW_FET of the same total W, on sky130A. Today's comparison stops at W 85 (HW_FET 4x4) and W 200 in total; long fingers add the strip's own metal drop and the gate's RC along the finger, which may change which generator wins. Needs PWR-1's open HW_FET diffusion gap kept in mind. Answered ([power-analysis.md](guide/power-analysis.md#long-fingers-between-two-pads-s-18)): drawn between two pads with rows and a met3/met4 grid (PWR-14), PWR_FINGER takes 1.7–3.4× less area for the same Ron with fingers up to 100 um and is about even at 150 um; Ron·Qg is about even at 50 um and HW_FET's by 1.2–1.4× from 100 um (gate wiring counted); HW_FET's gate is 20× faster or more. HW_FET's best pitch is about 3 um | — |

## Backlog

Not scheduled. An item moves into a workstream when it is needed.

- **Editing:** live R and C while routing ([§3](design/layout-features.md#3-electrically-aware-editing)), a native multi-gate
  MOS row with folding ([§1 stage B](design/layout-features.md#1-abutment-chaining-and-folding)), a dedicated
  room-pick mode, a translucent room fill (shelved), placing devices one by one with the current one highlighted in
  xschem.
- **Devices and generators:** a sense FET in HW_FET (PWR_FINGER's is PWR-11) and segmented FET (HW_FET and PWR_FINGER), capacitor DAC generator,
  custom MOM capacitor, series and stacked unit devices, spiral inductors and transformers, and the preliminary
  generators in [layout-features.md](design/layout-features.md#preliminary-to-check) (metal shunt with Kelvin taps,
  temperature-sense diode, driver output stage, edge dummies, matched-length bus, test structures, probe pads).
- **Analysis:** layout-dependent effects in extraction (after S-10), substrate-injection rules near switching
  nodes, Elmer thermal and self-heating.
- **PDKs:** IHP SG13CMOS5L (live DRC, maps, generators).
- **Automation:** scripted or AI control of KLayout over MCP (watch klink and Undine).

## Not planned

- **Parasitics and operating points on the schematic** ([layout-features.md §5](design/layout-features.md#5-parasitics-and-operating-points-on-the-schematic)).
- **Moving a layout to another PDK** shape by shape: it needs a general compactor
  ([§4](design/layout-features.md#4-moving-a-layout-to-another-pdk)). Re-placing and re-routing on another PDK is
  covered by PDK-2 and the generators.
- **PCell stretch handles and layout-to-schematic parameter sync** ([§8](design/layout-features.md#8-smaller-items)).
  The decap filler, which adds its devices to the schematic (GEN-3), is the one exception.
- **Foundry-grade EM signoff:** the open PDKs publish no EM limits. PWR-4 reports against limits given as
  inputs.
- **Field-solver extraction while editing:** live figures stay estimates, and accurate C comes from kpex.
- **An OpenAccess-style design database with multi-user locking:** GDS/OASIS, git and the sidecar cover what
  the flow needs.
- **Filing upstream findings** (on hold by decision); they stay recorded in
  [upstream-findings.md](reference/upstream-findings.md).

## Effort

Summed from the item rows above (backlog and investigations not included):

| Workstream | Remaining (weeks) | Must items |
|---|---|---|
| SCH | 3–3.5 | — |
| PLC | 3 | — |
| RTE | 2.25–4 | — |
| VER | 3–4.5 | — |
| MAT | 5.75 | — |
| GEN | 0.5 | — |
| PWR | 6.75–9.25 | PWR-1 |
| RTL | 6.75–8.75 | — |
| SIM | 2 | — |
| PDK | 6.5–9.5 | — |
| PLT | 1 | — |
| REF | 3.75 | REF-1 |
| TPO | 0.1 | — |
| DOC | 2 | — |
| **Total** | **about 46.35–57.6** | **1.25–1.75** |

The total includes the scope decisions above (IHP SG13G2 as a third PDK, HW_FET on every PDK, the RTL
workstream, the layout-editor features, the new generators and the TPO workstream). Besides the coding, the pace is set by
checks that need a person: hand testing in KLayout ([TO_TEST.md](../TO_TEST.md)), a new user trying the tutorial
(M6), and upstream blockers (kpex on the buck, REF-1; Elmer, PWR-1). The open Must items alone are 1.25–1.75 weeks.

## If time runs short, cut in this order

1. Visual layout diff (PLT-8)
2. Simulation front end (SIM-5); use the CACE GUI directly
3. Palace C/L (VER-6)
4. Floorplanning aids (PLC-5)
5. Paired and differential routing (RTE-9)
6. Pads and ESD (RTL-11); use the PDK IO libraries as they are
7. Symmetric editing (PLC-4); mirror by hand
8. IHP SG13G2 beyond the base (PWR-8 and RTL-9 on IHP, REF-5)

**Never cut** anything marked *Must*: CI, the shared rule table, click-and-route, Ron validation, EM/IR, the
RTL path to the mixed-signal top and the reference-design suite. Tutorials can slip, but one ships with each
milestone.

## Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Magic's generators or the PDK decks change | Terminal finders, maps or LVS settings break | CI pins the image and klayout-magic-pcells; the reference designs catch it on an upgrade, as the 2026.08 → 2026.11 move did |
| HW_FET has no regime where it wins | Less reason to use HW_FET over PWR_FINGER | PWR_FINGER, the analysis tools and the 45° waffle on gf180mcuD/IHP keep the work useful; publish the result either way |
| Open PDKs publish no EM limits or mismatch data | EM/IR and mismatch checks can't sign off | Limits as inputs, flagged unverified |
| LibreLane changes its template or PDN behaviour | RTL hardening breaks | Pin the LibreLane version with the image; the mixed-signal reference runs in CI |
| Undine or another environment absorbs the same features | Duplicate work | Re-survey every 3 months ([survey.md](reference/survey.md)); keep generators and checkers usable from other hosts |
| Scope: the decisions above more than doubled the plan | The core path slips | Must items tracked separately; the cut order above |
| Few contributors | Work stalls when one is away | Docs and tutorials per milestone; tests a newcomer can run |

## How to tell it works

- **Reference designs:** every design passes DRC, LVS and its own testbench on sky130A, then gf180mcuD and IHP
  SG13G2.
- **Time to first clean layout:** a new user finishes the 5T OTA tutorial in an afternoon (M6).
- **Live feedback:** every DRC/LVS issue introduced while editing a reference block shows up before saving.
- **Validated numbers:** `ron` within a stated error of an independent solver; gate RC within 10 % of ngspice on
  any device.
- **Adoption:** listed in Salt Mine and IIC-OSIC-TOOLS; at least one design by someone outside the project.

## Working with upstream projects

- **Findings first, filing on hold.** Problems in other projects go into
  [upstream-findings.md](reference/upstream-findings.md) with a repro.
- **Build where the existing tool can't be bent.** `sdl` replaced JKU's NetlistImport because its link does not
  survive GDS and its device map can't express Magic's per-finger width
  ([prior-art-sdl.md](archive/prior-art-sdl.md)).
- **Keep klayout-magic-pcells' parity guarantee.** klayout-tools' cells place its devices and add metal around them; they
  never edit its geometry.
- **Depend on a tool rather than copy its code,** and pin versions in CI.
- **Check the licence before copying code.** klayout-magic-pcells, klink, CACE and Undine are Apache-2.0; the JKU
  plugins and OpenLayout are GPL-3; Revolution EDA restricts resale.
