# Schematic import: remaining gaps and room follow-ups

Roadmap: **SCH-3** (importer gaps, about ½ day plus device checks) and **SCH-5** (room follow-ups, after the
rooms move to the sidecar in PLT-5). Status: SCH-3 parts 1 and 2 are done, part 3 is done for the poly and diffusion resistors (see below). The finished hierarchy work this builds on is in
[archive/sdl-hierarchy-plan.md](../archive/sdl-hierarchy-plan.md); the user docs are in
[guide/schematic.md](../guide/schematic.md).
Open decisions: none.

## SCH-3: what efabless's sky130 importer does that `sdl` doesn't

The sky130A PDK ships its own netlist import (efabless, `libs.tech/klayout/pymacros/sky130_import_netlist.lym`,
"experimental"): one regular expression per device type, placing efabless's `skywater130` PCells in a single row.
It keeps no link to the schematic (no instance names, no nets), so nothing can be checked, updated or routed after
it; a MOS line without all of L, W, nf and m is skipped without a word (the buck's drivers have no `m=`); in a
hierarchy it places the blocks' devices but handles neither their parameters nor their nets (a `TODO` in its code).
`sdl` covers all of that. Three things it does that `sdl` doesn't yet:

1. **Global `.param` values.** It substitutes `.param NAME=value` into `{NAME}`. `sdl` reads a subcircuit's own
   defaults and instance parameters, not top-level `.param` lines, which xschem writes when a schematic uses a
   parameter symbol. Plan: read `.param` (and `.param` inside a subcircuit, as local defaults) into the scope
   `flatten` and the top's substitution already use; expressions over other params allowed, as now; a test with
   xschem's parameter symbol.
2. **`.include`.** It follows included files (relative to the netlist). Plan: the same in `netlist.read_file`,
   with a guard against include loops; included subcircuits join the file's.
3. **More sky130 devices.** It maps photodiodes, metal and generic resistors and varactors. klayout-magic-pcells
   draws them: `sky130_fd_pr__cap_var`, `_lvt`, `_hvt` (MOS-like: w, l, nf; terminal finder kind `mos` or rings,
   to be checked against Magic's labels), `sky130_fd_pr__res_generic_*` (`l1`, `m1`–`m5`, `po`, `nd`, `pd` and
   their `__hv`, `res_iso_pw`: w, l, nx; terminals like the poly resistors', on the body layer's ends) and
   `sky130_fd_pr__photodiode` (nx, ny; rings). Plan: map entries in `maps/sky130A.json`, terminals checked
   against Magic's labels, and the deck-side LVS of each, as for diodes and BJTs (`tests/schematic/test_devices.py`);
   what an LVS deck can't read goes into [upstream-findings.md](../reference/upstream-findings.md).

**Done (Nov 29, 2026):** `.param` (global and subcircuit-local) and `.include` in `schematic.netlist`
(`tests/schematic/test_hierarchy.py`); the generic poly, diffusion and isolated-pwell resistors, listed with their
limits in [schematic.md](../guide/schematic.md#limits), with their resistor-body markers added to the rule
table's `CUT_OUT`. **Done (Dec 1, 2026):** the li and metal resistors (Magic's R1/R2 labels) and the varactors
(kind `rings`: the gate, the n-tap, the p-tap ring), matching in the KLayout deck (varactors written as C
elements with gate area and perimeter); in netgen neither matches (it pairs the resistors' pins as
`end_a|end_b` against the schematic's `1|2`), and routes onto the metal resistors can break Magic DRC with
overlap and met1.7 hole errors. **Left:** the photodiode (no labels, three pieces for two pins: which is which
needs Magic's extraction).

## SCH-5: room follow-ups

Show room outlines draws the edges of the current component bounds after each move; the translucent overlay is
shelved because it did not reliably follow edits. The sidebar's room list calls Select room using the schematic
instance path. It selects the saved outline and label, the linked devices, and the room wires contained within
the boundary, so KLayout's native Move can move them as a group.

Still to check, on hierarchical layouts and after the rooms move into the sidecar (PLT-5):

- hidden annotations, native Move and Undo of a room selection;
- reconnecting wires that cross the room boundary;
- Route branch tags on copied copper: Copy room and Make block from room write clipped or transformed copper as
  new shapes without tags, so Unroute and Move Routed (RTE-3) don't recognise them. Copy the tags with the
  shapes.

A dedicated room-pick mode is in the roadmap's backlog.
