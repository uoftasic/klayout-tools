# Note: Virtuoso features the roadmap misses

Status: **note only** (Nov 27, 2026). Kept apart from [ROADMAP.md](ROADMAP.md) until we decide what to adopt. It
covers Virtuoso / Layout XL features that are not in the roadmap's feature tables, or appear there only as a
detail of another item, and that no open tool provides. For each: what a designer would do with it, how it
would be built on what is here, what makes it hard, and whether it is realistic. Effort is in the roadmap's
units (weeks for one contributor at about 8 h/week).

## Summary

| # | Feature | Virtuoso analogue | Realistic? | Effort | Depends on |
|---|---|---|---|---|---|
| 1 | Abutment, chaining, folding of MOS devices | Layout XL abutment, chain / fold | **Yes**, in two stages: abutting Magic's cells first, then our own multi-gate MOS row | 2 + 5 | — |
| 2 | Wells, implants and taps generated for a group of devices | Layout XL well / implant generation, tap insertion | **Yes** | 3 | GUARD_RING (done) |
| 3 | Electrically aware editing: live R and C while routing, matched-net report, current-aware widths | EAD | **R and C estimates: yes. EM signoff: no**, the open PDKs publish no EM limits | 4 + 3 | `ron.Mesh`, kpex, simulation (Phase 7) |
| 4 | Moving a layout to another PDK | Layout migration | **Placement and re-routing: yes, for small blocks. Shape-by-shape migration: no** | 4 | Placement legaliser ([PLACEMENT_PLAN.md](PLACEMENT_PLAN.md)) |
| 5 | Parasitics and operating points shown on the schematic | ADE parasitic estimation / back-annotation | **Partly**: op points exist in xschem; per-net C is feasible; editing the `.sch` is the risky part | 3 | kpex, LVS cross-reference |
| 6 | Router rules per net: width, spacing, shields, via count; pin-to-trunk | VSR / Constraint Manager routing rules | **Width, spacing, vias, trunks: yes. Shields: partly** | 4 | Constraint file (Phase 6) |
| 7 | Move a device and its wires stretch with it | Stretch with connectivity | **Routed moves implemented.** Validation deferred. Segment stretching is a proposal for owned routes. | 3 for segment stretching | Branch ownership and endpoint geometry ([route.md](route.md#move-routed)) |
| 8 | Stretch handles on PCells; parameter sync from layout to schematic | PCell stretch handles; "Update Schematic" | **Handles: yes on our PCells, slow on Magic's. Sync: yes, with care** | 2 + 2 | klayout-magic-pcells for handles on its cells |
| 9 | Standard cells in schematic-driven layout | Layout XL places standard cells like any instance | **Yes** | 2 | — |

Suggested order: **2 → 9 → 1 (stage A) → 6 → 7 → 3 (R and C) → 1 (stage B) → 5 → 4 → 8.** Items 2 and 1A change
every layout's area and DRC count and are small; 9 is small and unblocks drivers and mixed analog/digital slices;
6 and 7 remove most of the hand work left after the router; 3 is the feature nobody else has, but needs 6's net
classes to be useful; 4 needs the placement work first.

Generators that could join the current ones are listed after item 9 ([Generators](#generators-not-on-the-roadmap)).

---

## 1. Abutment, chaining and folding

### In use

- **Abut.** Select two MOS devices that share a net on an end source/drain strip, Tools > Schematic-driven layout >
  Abut (or drag one next to the other: within a snap distance, it snaps so the strips coincide). The two devices
  now share that diffusion; the flight line between them disappears.
- **Chain.** Select several devices of one type (a cascode stack, a mirror and its reference, the transistors of
  a series stack) and Chain: they are lined up in one row in the order that shares the most diffusion, flipped
  where needed so shared strips meet. A report lists the breaks (where no order could share).
- **Fold.** At import, or for a selection: give a maximum device height (a row height) and each wide device is
  split into fingers to fit (even `nf` preferred, so the source is on both ends and can be shared).

### How it would be built

Magic's MOS PCells (sky130A manifest: `w l nf m diffcov polycov rlcov tbcov poverlap doverlap topc botc conn_gates
guard full_metal glc grc gtc gbc viasrc viadrn viagate ...`) have **no per-side contact option**: every S/D strip
is contacted, or (with `diffcov`) all strips are thinned alike. That decides the two stages.

**Stage A: abut Magic's cells as they are (about 2 weeks).** Overlap two instances so their end strips coincide
exactly: the contact columns land on each other and the union is one contacted shared strip, as in a
multi-finger device. Conditions, all readable from the instance: same device type and implant, same `w`, guard
ring off (`guard=0`, then rings per group, item 2), and orientations such that the end strips face each other.
`sdl.terminals.mos_terminals` already finds the strips from geometry per instance (strip 0 a drain, alternating),
so which end carries which net is known; a device with even `nf` has the same terminal on both ends and can be
mirrored freely, odd `nf` cannot.

- Chaining is the classic diffusion-sharing problem: devices are edges of a graph whose nodes are S/D nets; an
  Euler trail through each connected component is a chain with no breaks, and the minimum number of trails is
  the minimum number of breaks (Uehara and van Cleemput, 1981). The graph is small (one chain is a handful of
  devices), so an exact search with matching constraints (a matched pair stays symmetric about the chain's
  centre) is affordable.
- Folding is only parameter changes the device maps can already express (`w = W / nf`); the work is the
  dialog and choosing `nf`.
- Bookkeeping: an abutment is recorded in the sidecar (`abut: [[XM1, "S", XM2, "S"], ...]`) so that moving one
  device of a chain offers to move the chain, and an ECO that changes one device's `w` reports the broken
  abutment instead of leaving an overlap that is now a DRC error.

**Stage B: our own multi-gate MOS row (about 5 weeks).** What stage A cannot do: a shared strip **without** a
contact (series stacks, the usual way to make a long-L or stacked device small), different widths in one
diffusion, and dropping the duplicated contact column when it is not wanted. That needs a PCell drawn from the
rule table, as `PWR_FINGER` draws its metal: one diffusion, a list of gates (each with its own net), per strip
contacted or not, pin labels per device terminal (like PWR_FINGER's S/D/G/B labels) so `sdl` can find each
schematic device inside it. The link changes from one instance per device to several devices per instance;
the sidecar gets a `group` entry and `sdl.check` probes the labels.

### What makes it hard

- **Extraction of overlapping cells.** Magic flattens the overlap of subcells when extracting, and KLayout's
  deck works on the flat layout, so both should see two devices sharing a strip, with the shared strip's area
  split between them (AS/AD). Not yet tested; the sky130A cells' own terminal labels (`D0`, `S1` on li) would
  coincide on the shared strip with different names, which may confuse one of the engines. This is the first
  thing to test, on two abutted `nfet_01v8`, in both engines.
- **Stage B redraws Magic's device** for each PDK (sky130A, gf180mcuD, later IHP), with probes against the decks
  as for every rule-table generator. It is the same amount of work as PWR_FINGER's first version, per PDK.
- **Device parameters for simulation.** Shared diffusion lowers AS/AD/PS/PD; the post-layout netlist gets them
  from extraction, so the schematic's estimates and the layout differ (expected; item 5 would show it).

**Realistic:** stage A yes, once the extraction test passes; stage B yes, but it is a generator per PDK.

## 2. Wells, implants and taps for a group

### In use

Select devices or a room, then **Merge wells**: one n-well (and one implant region per type) around all of
them, the gaps between neighbouring devices filled, so two pMOS placed 0.5 um apart are no longer a well-spacing
error. **Taps**: shows where diffusion is further from a tap than the latch-up distance (sky130A `lu_max`
15 um, LU.2/LU.3) and adds tap strips or a ring there. **Ring group** puts a GUARD_RING around the group's
outline. The import dialog gets a choice: rings per device (Magic's `guard=1`, today) or per group (`guard=0`
and a ring around each row or room). The gf180mcuD OTA already does the second by hand in
`designs/ota5t/layout.py` (`PROFILE["rings"]`), because Magic's gf180 rings break NP.12.

### How it would be built

- Well: the union of the members' n-wells, closed (sized up and back down by half the n-well spacing, 1.27 um
  on sky130A) so gaps narrower than the spacing are filled, and kept away from other n-wells and from n-diffusion
  of other groups (`ndiff_nwell_s*`). Implants the same way, per type, never across a p/n boundary. All from the
  rule table; `klayout.db.Region` does the geometry.
- The generated shapes live in a cell of their own per group (like rooms, owned by `sdl`), not in the devices,
  so they can be thrown away and rebuilt when a member moves. The live check marks the group stale when a
  member's box changes (the dirty-area snapshots in `live_verify.dirty` already detect it).
- Taps: diffusion minus the taps sized by `lu_max` is what is uncovered; propose a tap strip along the group's
  nearest free edge, or a GUARD_RING (`klayout_gen`) around the outline. PWR_FINGER's tile logic (`tiles=0`
  picks tiles to keep `lu_max`) is the same calculation for one device.
- A **latch-up view** in the Verify tab: uncovered diffusion as markers. This generalises "Latch-up / guard-ring
  rules" in roadmap §1f.

**Realistic:** yes; geometry only. The work is in the edge cases (deep n-well, HV wells with larger spacing,
devices of two groups in one well) and in keeping generated shapes in step with moves.

## 3. Electrically aware editing (EAD)

### In use

- While routing with the Route tool, the sidebar shows the wire being drawn and its net: **resistance** from a
  chosen driver terminal to each other terminal, **capacitance** to ground and to the nearest neighbours, both
  as estimates, updated on each commit. A wire narrower than its net class needs turns amber.
- **Matched nets**: pick nets that must match (the two legs of a diff pair, the outputs of a mirror); a table
  shows each net's R and C and the mismatch, and the difference is marked on the layout.
- **With simulated currents** (after a simulation run): each segment coloured by current density, and the
  Route tool proposes the width a net's current needs.

### How it would be built

- **R**: `klayout_power_pcells.ron` already rasterises metals and cuts into a conductance mesh and solves it
  (`ron.Mesh`, `ron.solve`), with Magic's sheet and cut resistances for sky130A. Generalise it: take a net's
  shapes from `sdl.check`'s extraction instead of a HW_FET cell, read sheet and cut values per PDK into the rule
  table (gf180mcuD from its Magic tech file), inject at one terminal and ground the others. For a quick figure
  while dragging, a path estimate (length / width x sheet R, plus vias) is enough; the mesh runs on commit.
- **C**: per-layer area, perimeter and sidewall coefficients from the same Magic tech files' extract section
  (what Magic itself uses), applied to the net's shapes and their neighbours within a distance. This is an
  estimate, not a field solve: validate it against kpex on the reference designs and show the error we
  measured next to the number.
- **Currents**: from an ngspice run of the testbench (raw file, device terminal currents), mapped to layout
  terminals by instance name through the sidecar; then distributed over the net by the same mesh solve
  (`want_currents=True` already returns branch currents). This waits for the simulation work (Phase 7, CACE).
- **Limits**: none to compare against. The open PDKs publish no EM current limits (`EM_MA_PER_CUT` is empty in
  both rule tables: sky130A names the guideline only, x.4). Limits would be user-entered per PDK and shown as
  "guideline", never as a pass.

### What makes it hard, and what is not realistic

- **EM signoff is not realistic**: Cadence's EAD checks against the foundry's EM tech file; without published
  limits, ours is a guide. Say so in the UI.
- **Speed**: the mesh solve is fine for one net at 0.1 um pixels; nets the size of the buck's power nets need
  a coarser pixel or the path estimate while editing.
- **C accuracy**: Magic-style coefficients are good to tens of percent on simple geometry; the matched-net
  comparison (differences between nearly identical nets) is less sensitive to that than absolute values.

**Realistic:** R and C estimates and the matched-net table, yes (about 4 weeks). Current-aware colouring and
widths, yes after Phase 7 (about 3 more). Signoff, no.

## 4. Moving a layout to another PDK

### In use

Open the sky130A layout, Tools > Schematic-driven layout > Migrate to... gf180mcuD, pick the gf180mcuD schematic.
The result: a new layout where every device is placed in the same arrangement (same rows, order, orientation,
rooms, abutments), the well/tap groups regenerated, everything re-routed by the router, ports labelled, and a
report of what did not route or did not fit.

### How it would be built

- **Correspondence**: devices by instance name, with a normalisation for the PDKs' naming (xschem writes `XM3`
  on sky130A and `M3` on gf180mcuD, as `designs/ota5t/layout.py` notes); unmatched devices are parked and
  reported, as in an ECO.
- **Placement**: not coordinates (devices change size: gf180's minimum L is 0.28 at 3.3 V against 0.15) but
  relations: who is left of / above whom, alignments, symmetry axes. Extract that constraint graph from the
  source layout, then legalise with the new sizes (longest path in each direction, the usual compaction step).
  This is the legaliser [PLACEMENT_PLAN.md](PLACEMENT_PLAN.md) needs anyway.
- **Routing**: re-run the router. Every reference design routes from its placement by the router alone
  (`tests/route`), so this works for blocks of their size. Hand-drawn routing is not carried over; layer and
  track choices could be kept as hints later.

### What is not realistic

Virtuoso-style migration that moves every shape to satisfy the new rules (a constraint-based compactor over
every rule of both decks, keeping the hand-drawn wiring's topology) is a research-sized project: the rule decks
differ in kind, not just in numbers (gf180's gate contact and ring rules that already forced a different OTA
layout), and a compactor must model all of them. Out of scope; the "re-place and re-route" form above gets most
of the benefit for analog blocks, where placement is the part worth keeping.

**Realistic:** yes in the re-place and re-route form, after the legaliser (about 4 weeks on top of it). It
directly saves the second drawing of each reference design on gf180mcuD (and later IHP).

## 5. Parasitics and operating points on the schematic

### In use

After a post-layout run, the xschem schematic shows each net's extracted capacitance next to the net (and,
optionally, the resistance between two chosen terminals), and each device's operating point; a table compares
pre- and post-layout per net. Before layout, the designer can put an **estimated** capacitance on a net (an
attribute, or the constraint file), and the pre-layout simulation includes it.

### How it would be built

- **Operating points**: xschem already annotates them from an ngspice raw file. Adopt it, do not build it.
- **Per-net C**: from kpex (adoption planned, Phase 4) or Magic's extraction, totals per net; mapped to
  schematic nets through the LVS cross-reference (KLayout's LVS database pairs layout and schematic nets) and
  the sidecar's port names; written to a per-net table next to the layout.
- **Showing it in xschem**: at run time through xschem's Tcl interface (highlight a net, place a temporary
  text), not by rewriting the user's `.sch`. Which commands xschem offers for this is to be checked.
- **Estimates before layout**: a generated include file with a capacitor per estimated net, added to the
  testbench; values from the constraint file. The same table then shows estimate vs extracted.

### What makes it hard

The cross-reference from extracted nets to schematic nets for internal nets of a flattened hierarchy (names by
instance path), and xschem's limited facilities for drawing extra information without changing the file.

**Realistic:** partly. Op points are free; per-net C and the comparison table are realistic once kpex and the
LVS cross-reference are in place (about 3 weeks); drawing it nicely inside xschem depends on its Tcl API.

## 6. Router rules per net, and pin-to-trunk routing

### In use

A **net class** table in the sidebar (stored with the constraint file): for example `power` (VDD, VSS: 1.0 um on
met2 and above, two cuts per via), `sensitive` (VINP, VINN: double spacing, shielded by VSS on both sides where
there is room), `default`. The Route tool and Route all follow them. **Trunk**: select a net, draw a trunk line
with the Route tool, and every terminal of the net is tapped onto it with the shortest legal branch.

### How it would be built

- `route.maze` draws a wire as a square of the layer's minimum width moved from node to node and grows
  obstacles by half the wire plus the spacing (wide-metal spacing already handled). Width per net means growing
  by the class's half width instead; extra spacing per net means growing that class's neighbours by more. Vias
  of a wide wire become arrays (`klayout_gen` VIA_STACK sizing). route.md's "Not yet" already lists widths per
  net class.
- Trunks: `Router.route_to(a, targets, ...)` already routes a terminal to the nearest of several targets; a
  trunk is a target. Taps are routed shortest-first, each one an obstacle for the next.
- Shields: after routing the net, try a same-layer wire of the shield net on each side at minimum spacing, tied
  down by vias at intervals; report the fraction of the length that is shielded. Shields above and below
  (on adjacent metals) are the same with a different layer.

### What makes it hard

Wide wires on a 0.05 um grid make the free-node masks expensive over large windows (the buck's 66 connections
already take 32 s); a coarser grid for wide classes helps. Shields are the weak part: a maze router routes one
net at a time, so a shield either fits after the fact or not; full shielding needs both routed together.

**Realistic:** width, spacing, via count and trunks yes (about 3 weeks); shields partly (about 1 more, with a
coverage report rather than a guarantee).

## 7. Moving a device and its wires stretch with it

### In use

**Move Routed** can nudge or drag one linked device. It previews extending an attached route and can replace
removable leaf branches while preserving shared trunks. A blocked drop leaves the edit pending. Placement and
route changes share one undo step. Verification on working layouts is deferred. See the
[current workflow](route.md#move-routed).

### Proposed segment stretching

[Branch ownership](route.md#unroute-branch) survives save and reopen. The tags group routed wires, via cuts and
pads. To stretch individual segments, record their endpoint and junction relationships so the tool can identify
the run attached to the device. A small move could shift that run, extend or shorten the adjacent run, or add
a jog for a diagonal displacement. Check the resulting geometry before committing it, and use the existing
reroute path when stretching fails.

**Feasible scope:** routes whose segment and endpoint relationships are recorded. Older and imported polygons
can still be edited with KLayout's native tools. Revisit the stretch proposal after validating Move Routed on
working layouts.

## 8. Smaller items

- **Stretch handles on PCells** (drag an edge to change W, nf, the number of CC columns). KLayout PCells can
  expose shape parameters as handles. On our own PCells (CC_ARRAY, GUARD_RING, VIA_STACK, PWR_FINGER) this is
  realistic (about 2 weeks). On Magic's cells it needs a change in klayout-magic-pcells and each drag step is a
  Magic run, so the handle would feel slow; leave those to the parameter form.
- **Parameter sync from layout to schematic** (roadmap §1c, "Partial"): collect the layout's device parameters
  that differ from the sidecar (`w`, `l`, `nf` changed in the layout), show the list, and apply the accepted
  ones to the `.sch` through xschem (undoable there) rather than editing the file directly. Realistic (about 2
  weeks); the care is in never overwriting a schematic expression (`W=2*Wunit`) with a number.

## 9. Standard cells in schematic-driven layout

### In use

A schematic that uses the PDK's standard cells (`sky130_fd_sc_hd__inv_4`, `sky130_fd_sc_hd__dfxtp_1`, the
`gf180mcu_fd_sc` cells) imports like any other: each cell is placed from the PDK's GDS, linked to its schematic
instance, and gets flight lines to its pins. **Place in row** lines up a selection of cells on the library's
site grid, alternate rows flipped so they share power rails and wells, with tap cells added where the library
needs them. Typical uses: the small front stages of a gate driver (see the driver item below), the latch and
bubble-correction gate of each flash ADC slice placed at the slice pitch ([DIGITAL_BOX_PLAN.md](DIGITAL_BOX_PLAN.md)),
level shifters, a few gates of glue logic next to analog blocks. Anything larger is synthesized logic and belongs
in a digital box.

### How it would be built

- **Device maps**: a `stdcell` kind, one entry per library (by prefix) rather than per cell: the cell name is the
  subcircuit name, the terminals are the subcircuit's ports in netlist order, no parameters.
- **Placing**: the cells are fixed GDS, not PCells. Load the library GDS once (from `$PDK_ROOT/<pdk>/libs.ref/
  <lib>/gds/`) and copy the used cells into the layout, or register it as a KLayout library so instances stay
  references. The sidecar records library and cell as for PCells.
- **Terminals**: from the cells' pin labels; `sdl.terminals` already has a `pinlabels` finder (used for the
  sky130A MOM capacitors). The sky130 cells' VPB/VNB pins are on the wells, not on metal, so they are checked as
  body terminals are today (left out unless tied).
- **Rows**: the site width and row height from the library's LEF (sky130 `hd`: 0.46 x 2.72 um). sky130's `hd`
  cells have no taps of their own, so **Place in row** adds `tapvpwrvgnd` cells at the latch-up spacing (`lu_max`,
  item 2's calculation) and ends rows with the library's end caps if it has them.
- **LVS**: the schematic netlist instantiates the cells as subcircuits; both engines need the library's SPICE/CDL
  netlist included (netgen's PDK setup already knows the standard cells; KLayout's deck gets the CDL as an
  include). Test on a two-cell chain in both engines first.

### What makes it hard

The cells are DRC-clean on their own grid. Placement alongside analog devices needs grid and spacing checks.
Use the existing [flight-line pin access](route.md#flight-lines-to-pin-access) when testing landings on narrow
metal1 standard-cell pins.

**Realistic:** yes, about 2 weeks including rows and taps.

## Generators not on the roadmap

The roadmap already lists METAL_MESH, the capacitor DAC, a custom MOM capacitor, spiral inductors, pad/ESD/seal
ring cells, series and stacked devices, the analog building blocks, the sense FET and the segmented HW_FET. These
would be new. The via wall and the decoupling-capacitor filler are worked out below; the rest are **preliminary**:
an idea and a likely approach, each with what has to be checked before it becomes a plan.

### Via wall (`VIA_WALL`)

#### In use

From the `sky130_gen` / `gf180mcu_gen` library, like GUARD_RING: give an outline (a box, or any Manhattan polygon,
or "around the selection / this room"), the metals the wall spans (for example li to met4), the net it ties to
(usually a quiet ground), and openings where signals must cross. The result is a closed fence of stacked metal and
vias around the block, sitting on a substrate tap ring, so lateral coupling on the metals is caught by a grounded
conductor and substrate current is collected at the base. Typical places: around a reference or a comparator
next to a switching power stage, between the buck's switch node and its control, around an RF block.

Parameters: outline, bottom and top metal, rows of vias (1, or 2 staggered so the gaps of one row are covered by
the other), wall width, tie net and label, openings (a list of (layer, position) where a wire may pass: the wall
is cut on that layer and the via levels above and below it at that place), with or without the tap ring at the
base (and its type: p-tap, or n-tap with optional deep n-well, as GUARD_RING already offers).

#### How it would be built

- **Outline and base**: GUARD_RING's geometry (`klayout_gen.guard_ring.ring`) already follows any Manhattan
  outline and places contacts along the centre line at minimum pitch with corner checks; the wall is that ring
  carried up the stack.
- **Each level**: a metal ring of the chosen width on every metal in range, and on every via layer between them
  a row of square cuts along the centre line. The cuts are fixed size in both PDKs (sky130A `via` 0.15, `via2`
  0.20, `via4` 0.80, "exact" rules in the rule table), so a wall is rows of cuts at the minimum spacing, not a
  bar. Enclosures from the rule table's `STACK` (the same table VIA_STACK uses); the ring width is the larger of
  the metal's minimum width and what the cuts' enclosure needs. A second, staggered row narrows the gaps by half
  a pitch, which matters at high frequency; the default is one row.
- **Openings**: on a crossing layer, the metal ring is cut for the crossing wire's width plus spacing on both
  sides, the vias touching that layer are removed for the same span, and the layers above and below stay
  whole, so the wall stays a closed loop on every other level. The opening is a parameter, and also offered
  from the Route tool when a route would cross a wall.
- **Corners and notches**: the same check GUARD_RING does for its contacts (each cut enclosed and spaced), per via
  layer; a concave corner may drop a cut.
- **Big metals**: on met5 (sky130A minimum width and space 1.60, via4 0.80) the wall is coarse; usually stop at
  met4. The default range is li (or metal1) to the highest metal the block uses.
- **Report**: length, cut count per level, the tie net's resistance around the loop (`ron` on the wall itself),
  and a warning when the wall is open on a level it should close (an opening, or a corner that dropped cuts).
- **LVS**: the wall is a wire of its tie net; it needs a label (as VIA_STACK and GUARD_RING take one) and the net
  must exist in the schematic. A wall tied to nothing would be floating metal: refuse that.

#### What makes it hard, and what to check

- **What it buys**: a grounded wall shields capacitive coupling between metals at the same height and gives the
  substrate a collection ring; it does little for magnetic coupling at low frequency, and for substrate noise the
  tap ring at the base does most of the work. Measure the effect before claiming it: kpex coupling capacitance
  between a victim and an aggressor net with and without the wall, on a small test case.
- **Density**: a wall on every metal is a lot of metal in a thin ring; check the gf180mcuD deck's density rules on a
  long wall (sky130A's deck has no density check in KLayout).
- **Openings weaken it**: report the fraction of each level that is closed.

**Realistic:** yes, about 2 weeks. It is GUARD_RING plus VIA_STACK's stack table along an outline.

### Decoupling-capacitor filler (`DECAP_FILL`)

#### In use

Give an outline (a box, a Manhattan polygon, or "the free space in this room"), the two supply nets, and what to
stack: MOS capacitors only, MIM only, or both. The filler tiles the area with units, ties them to the supplies
with a strap mesh, and reports the total capacitance, an ESR estimate and the number of units. Typical places:
next to the buck's drivers and switches, on the LDO's output and supply, around the digital box's supply pins,
in any space left after placement. Re-run it after the room changes; it is regenerated, not edited by hand.

#### How it would be built

- **Free space**: the outline minus everything already there, each layer grown by its spacing (diffusion, poly,
  the metals the units and straps use), and minus the wells of other devices grown by the well spacing. What is
  left is split into rectangles for tiling (`Region.decompose_trapezoids` / boxes), small slivers dropped.
- **MOS layer**: thin-oxide nMOS units with gate to one supply and source, drain and body to the other, on a
  grid; neighbouring units share diffusion (one long multi-finger device per row is simplest, as Magic's own
  MOS PCell with `nf` many fingers). Short L lowers ESR, long L raises density per contact; offer L as a
  parameter and report both. A pMOS variant (in n-well) for when the space is already in an n-well. For supplies
  above the thin oxide's rating, the thick-oxide devices (sky130A `g5v0d10v5`, gf180mcuD 5 V devices) at lower
  density. The standard-cell libraries' decap cells tie the gate through a tie-off cell instead of directly to
  the supply, for ESD robustness; offer that as an option.
- **MIM layer**: MIM units (sky130A `cap_mim_m3_1` on met3 / capm, `cap_mim_m3_2` on met4 / cap2m, both can be
  stacked; gf180mcuD's MIM on its PDK's chosen metal) over the MOS units, using the Magic PCells as the SDL
  maps already do, tiled at the PDK's MIM spacing (sky130A capm 0.84, bottom plates 1.2 apart), top plates to
  one supply, bottom plates to the other.
- **Straps**: a mesh on two metals (for example met1 rows over the units, met2 columns), with vias at the
  crossings; this is METAL_MESH's job once it exists, a simple grid until then.
- **Report**: capacitance from the units' sizes and the PDK's model values (gate capacitance per area, MIM per
  area), then the extracted value once kpex is adopted; ESR from `ron` on the straps plus the channel resistance
  of the MOS units; gate leakage at the supply voltage from the model, which matters for large thin-oxide areas.
- **LVS**: every unit is a real device and appears in the extracted netlist, so the schematic must have it.
  The fill is therefore one block with an equivalent in the schematic, below.

#### One block, with its equivalent back in the schematic

Each fill is **its own cell**: one hierarchical block holding all of its units and straps, with two pins (the
supplies), placed once in the layout. That makes it a block like the ones `sdl` already keeps as cells (kind
`block`, pins from its labels, LVS compared block by block), and gives it a readout: the **equivalent device**,
which goes back to the schematic as one symbol instead of hundreds of units.

- **Readout**: the fill's cell reports what it holds, collapsed the way LVS collapses parallel devices: per
  device type, the total (MOS: total W at the unit L, number of fingers; MIM: total area and perimeter, or the
  unit size and count), and the derived figures (C total, ESR, leakage). Units cut to a different size by the
  tiling are listed apart, or summed where the LVS engines sum them (KLayout combines parallel MOS of equal L by
  adding W, and parallel capacitors; netgen merges parallel devices too; both to confirm for MIMs of different
  sizes).
- **Back to the schematic**: "Send to schematic" writes a subcircuit for the fill (`decap_<name>`: the MOS and
  MIM devices with their totals or `m` counts, ports VDD and VSS) and an xschem symbol for it, and places or
  updates one instance in the schematic, through xschem (so it is undoable there), never by rewriting the
  `.sch` behind the user's back. The symbol shows the readout (C, ESR, units) as attributes.
- **Simulation**: the subcircuit holds the real devices, so pre- and post-layout simulation use the same thing
  and LVS compares like with like. An optional second view, an ideal C with its ESR in series, is there for fast
  system-level runs.
- **Both directions**: the designer may place the decap symbol in the schematic first, with a target capacitance;
  the import then creates the block with that target, the filler fills its room, and the report shows target
  against achieved. After a change (the room grew, a device moved in), the fill is regenerated and the schematic
  instance updated, as an ECO in reverse (item 8's layout-to-schematic sync, for one well-defined case).
- **The link**: the sidecar records the fill's cell, its parameters and the schematic instance it belongs to, so
  regenerating it keeps the same instance name and LVS keeps matching.

This is also the easiest first case for item 8 in general: the layout owns the fill's contents and the schematic
only mirrors them, so there is no question of which side wins.

#### What makes it hard, and what to check

- **Model values**: capacitance per area for thin and thick oxide and for each MIM option, from the PDKs' models
  and docs, per PDK; not in the rule table today.
- **Rules for MIM over active devices and over metal below**: allowed in sky130A as far as we know (capm sits
  over met3); check both decks with a filled test area, and any maximum MIM unit size.
- **Antenna**: large poly areas tied directly to a supply are fine; gates tied only through long metal before
  the diffusion connection may trip antenna checks on gf180mcuD (whose deck checks antenna).
- **Supply noise is a system question**: the report says how much C was placed, not whether it is enough.

#### Writing to the schematic through xschem

Checked in xschem's source (`src/scheduler.c`, `src/xschem.tcl`, master branch, Nov 27, 2026; not yet run, since
xschem is not in this container: try it in the IIC-OSIC-TOOLS image, whose xschem version may differ).

**What the filler writes** (no xschem needed):

- `decap_<name>.spice`: the subcircuit with the real devices (ports VDD, VSS).
- `decap_<name>.sym`: an xschem symbol of `type=subcircuit` whose `spice_sym_def` attribute includes that file
  (for example `spice_sym_def="tcleval(.include [abs_sym_path decap_<name>.spice])"`). With `spice_sym_def` set,
  xschem's netlister uses the included subcircuit instead of looking for a schematic, and takes the port order from
  it. The readout (C, ESR, units) goes in as attributes shown on the symbol.

**Talking to a running xschem.** xschem has a TCP command server: started with `--tcp_port <n>` on the command line
or `set xschem_listen_port <n>` in the xschemrc (0 picks a free port). A client connects, sends Tcl, and gets the
result back; the server runs it at global scope and closes the connection. The commands needed:

| Step | Command (from `scheduler.c`) | Notes |
|---|---|---|
| Is the instance there? | `xschem instance_pos <name>` | Its index, or -1 |
| Place it the first time | `xschem instance <sym> <x> <y> <rot> <flip> {<props>}` | Pushes an undo step and marks the schematic modified |
| Find free space for it | `xschem get bbox` | The schematic's bounding box; place just right of it |
| Update the readout | `xschem setprop instance <name> <tok> <val>` | Undoable unless `-fast` is given |
| Symbol file changed | `xschem reload_symbols` | Rereads every used symbol from disk |
| Show which nets it ties | `xschem hilight_netname <net>` | Optional |

The schematic is only changed in memory, with undo, and the user saves it. Nothing writes the `.sch` behind their
back.

**Caveats found in the source:**

- **The server runs any Tcl it receives**, and `setup_tcp_xschem` opens the socket with `socket -server` without
  `-myaddr`, so it listens on all interfaces, not only localhost. Anyone who can reach the port can run commands
  as the user. Use it only inside the container or behind a firewall; never turn it on by default.
- **A port has to be set up first**: by default `xschem_listen_port` is empty and no server runs. KLayout cannot
  turn it on in an xschem that is already running.
- **Not tested**: whether `instance` keeps the name given in the properties or renames on a clash, and how a
  schematic open in the GUI reacts if it is changed on disk instead (the reason not to use batch mode on it).

**Fallback: by hand.** Without a listening xschem, the filler writes the `.spice` and `.sym` files, and the user
places the symbol once with xschem's own Insert Symbol. Later regenerations rewrite both files with the same
name, so a reload in xschem picks up the new readout. The live path is an option on top of this, not a
requirement.

**Realistic:** yes, about 3 weeks for MOS and MIM with a simple strap grid, plus about 1 for the block, its
readout and the schematic symbol (by hand), plus a few days for the xschem socket path once it has been tried in
the image.

### Preliminary, to check

Each item: the idea, the likely approach, and what must be checked first.

| Generator | Idea and likely approach | To check |
|---|---|---|
| **Metal shunt resistor with Kelvin taps** | Serpentine or wide metal strip sized for a target R and current, sense taps at the ends of the measured length; `ron.solve` verifies the drawn value, taps included | Sheet-resistance spread and temperature coefficient per metal (a metal shunt drifts about 0.4 %/K); whether the PDKs publish them; EM limits for the current (none published, item 3) |
| **Temperature-sense diode in a power FET** | A diode or BJT in a gap of PWR_FINGER or HW_FET at the expected hot spot, routed out with Kelvin connections | Where the hot spot is (needs the thermal work); how much the gap costs in Ron; whether the diodes' models give a usable temperature coefficient |
| **Driver output stage** | The end of a gate driver only. The small front stages are better as standard cells (item 9). The final one or two stages usually are not: **size** (sky130 `hd`'s largest inverter, `inv_16`, has about 16 um of pMOS; the buck's last stage is already 72 um for a 2 mm switch, and a switch of tens of millimetres needs hundreds of um, dozens of cells in parallel with a thin rail between them), **placement** (it must sit against the switch's gate pad and share its wide, low-inductance supply and ground metal; standard cells bring a fixed row height and logic-sized rails), **voltage** (the core libraries are 1.8 V on sky130 `hd`, 3.3/5 V on gf180; 5 V or LDMOS switches, or high-side drivers on a bootstrap supply, need devices the libraries may not have; sky130 `hvl` is 5 V with few cells). So: a pMOS/nMOS pair of multi-finger devices with the output strapped on wide metal, against the gate pad. That is PWR_FINGER drawn as a CMOS inverter, an extension rather than a new generator | Whether drivers keep being drawn by hand (the buck's, up to 72 um, are fine as Magic devices today); shoot-through and dead time are circuit questions, not the generator's |
| **Bandgap BJT array** | 1:N PNPs, e.g. 3 x 3 with the unit in the centre and 8 around it, dummies outside, balanced routing; a CC_ARRAY pattern with BJT terminals (the `rings` finder) | sky130's PNPs come in fixed sizes: which ones, and their spacing rules when arrayed; gf180mcuD's BJT options; routing three terminals per unit without breaking symmetry |
| **Tapped resistor string** | Unit resistors with end dummies and a contact at every tap, optionally in common-centroid order: reference ladders, trims, resistor DACs | Contact resistance at each tap versus the unit value (matters for low-value units); the LDO's abutted units (merged implant) as the starting point; LVS of many series units |
| **Edge dummies around any block** | A row of dummy poly or devices around an existing array or room, tied off | What the PDKs' decks or models expect (some need dummies of the same device type, some only poly); overlap with CC_ARRAY's own dummies |
| **Matched-length bus** | N parallel wires routed together, lengths equalised with serpentines, optional shields between them | Overlap with item 6 and with differential routing; matching length is not matching R and C when neighbours differ (item 3's matched-net table measures that) |
| **Contact and via chains** | N cuts in series with Kelvin pads, for resistance per cut, compared with the rule table's values | Pad frame and probe pitch on the shuttle; the number of cuts that gives a measurable value |
| **Kelvin resistors, van der Pauw** | Sheet resistance and matching of the resistors actually used | Which resistor types the designs use; layouts are standard, the work is the pad frame |
| **Matched-pair test structures** | CC_ARRAY layouts brought out to pads, to measure the mismatch the CC_ARRAY report (and the planned Pelgrom estimate) predicts | Measurement setup available to us; how many pairs give a useful statistic |
| **Probe pads** | DC and GSG pads at standard pitches, the frame for the test structures | The shuttle's pad rules and whether its pad cells can be reused (roadmap: evaluate the PDKs' IO libraries first) |

Suggested first: the via wall and the decoupling-capacitor filler (both worked out above, both reuse GUARD_RING,
VIA_STACK and the Magic devices), then the bandgap BJT array and the tapped resistor string once they are checked
(they finish planned reference designs).

## Not planned, and why

- **EM and IR signoff** in the foundry's sense: no published limits for the open PDKs (item 3).
- **Shape-level process migration**: needs a general compactor (item 4).
- **Field-solver extraction while editing** (Quantus in EAD): our live figures are estimates; accurate C comes
  from kpex in batch.
- **OpenAccess-style design database, multi-user locking**: GDS/OASIS plus git and the sidecar cover what the
  flow needs.
