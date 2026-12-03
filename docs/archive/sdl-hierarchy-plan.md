# Plan: xschem schematics, hierarchy, rooms and blocks in `sdl`

Four steps that make schematic-driven layout take a real xschem design as it is drawn:

1. the `.sch` file itself, netlisted by xschem behind the scenes;
2. schematics built from your own blocks, flattened into one layout cell;
3. rooms, after PCB tools: each block instance's devices kept together, and one instance's layout repeated onto
   the others;
4. blocks that already have a layout, kept as cells.

Roadmap Phase 3 (its extras) and the start of Phase 9. About 2–2½ weeks for one person. Steps 1–3 keep the
layout one flat cell, so the connectivity check, flight lines, the router and LVS work on it unchanged; step 4
adds hierarchy.

## Netlist baseline (Nov 26, 2026)

`sdl` imports the netlist xschem writes in LVS mode (`set lvs_netlist 1; set top_is_subckt 1`) and reads one
subcircuit from it. Checked on a two-level schematic, an inverter block `inv` with its own symbol used twice in
`top`, netlisted the way `designs/build.py` does it:

```spice
.subckt top A Y VDD VSS
x1 A MID VDD VSS inv WN=1
x2 MID Y VDD VSS inv WN=3
.ends

.subckt inv in out vdd vss  WN=1
XM1 out in vss vss sky130_fd_pr__nfet_01v8 L=0.15 W=WN nf=1
XM2 out in vdd vdd sky130_fd_pr__pfet_01v8 L=0.15 W=2 nf=1
.ends
```

| What xschem writes | What `sdl` does with it today | So |
|---|---|---|
| The top subcircuit **first**, the blocks after it | `netlist.read` takes the **last** subcircuit by default | A hierarchical netlist is imported as its last block (`inv`), not the top: a bug, fixed first and on its own (step 2.1) |
| A block instance: an `x` line whose model is a subcircuit of the same file | An unmapped device (`x1 (inv)`) | The block's devices never reach the layout |
| A block's parameters: defaults on its `.subckt` line (`WN=1`), overrides on the instance (`WN=3`), used by name inside (`W=WN`) | `W=WN` isn't a number: the device is unmapped (`no w`) | Values must be substituted per instance |

Two things that need no change: instance links are strings (`sdl:<name>`, user property 1; copies are already
named `#1`, `#2`), so path names such as `x2/XM1` fit the link and the sidecar; and both PDKs' KLayout LVS decks
call `align` while netgen flattens unmatched subcells, so a flat layout is compared against the hierarchical
netlist as it is.

---

## Step 1: import the `.sch` itself (½–1 day) · **done** (Nov 27)

Built as planned (`sdl/xschem.py`, `tests/sdl/test_xschem.py`). Found on the way: the PDKs' xschemrc files find
their own files through `$PDK`, so xschem runs with `PDK` set to the layout's PDK (gf180mcuD's xschemrc read
sky130A's menu file under `PDK=sky130A`); and xschem writes a netlist even when a symbol is missing (the device
becomes a `IS MISSING` comment), so such a netlist is refused with xschem's message. The menu item is now
"Import schematic..."; "Check connectivity" says when the linked schematic changed since the last import.

Import and ECO run xschem in batch to get the LVS netlist, so the layout follows the schematic as saved.

1. **`sdl/xschem.py`:** `netlist(sch, pdk, out_dir)` runs
   `xschem --rcfile $PDK_ROOT/<pdk>/libs.tech/xschem/xschemrc -q -x -r -n -o <out_dir> --tcl "set lvs_netlist 1;
   set top_is_subckt 1; append XSCHEM_LIBRARY_PATH :<sch dir>" <sch>` from the schematic's folder and returns
   the `.spice` path; a 60 s timeout; on failure a `RuntimeError` with the tail of xschem's log.
   - The schematic's folder goes on the library path, so its local symbols (the blocks) are found.
   - The netlist goes to a work folder next to the layout (`<layout>.sdl/`), or a temporary one while the layout
     has no file yet; never next to the schematic.
2. **`importer.import_file` / `eco`:** a `.sch` path is netlisted first, then read as now. The sidecar's
   `source` keeps the `.sch` path and its hash and the netlist's hash. "Is the layout up to date" compares the
   `.sch` hash, and from step 2 on the hashes of every block's `.sch` (listed in the sidecar).
3. **GUI:** the file dialogs take `*.sch` as well as SPICE; "Update from schematic" defaults to the linked
   `.sch`; xschem's message is shown when it fails.
4. **Tests** (`tests/sdl/test_xschem.py`, skipped without xschem): the reference designs' `.sch` files import to
   the same devices and nets as their `.spice` files (OTA on both PDKs, LDO, buck); a broken `.sch` gives a
   readable error; an ECO from an edited `.sch` (one W changed) updates that device.

*Exit:* the 5T OTA is built and updated from `ota5t.sch` directly, in KLayout and headless.

---

## Step 2: flatten your own blocks (2–3 days) · **done** (Nov 27)

Built as planned (`netlist.flatten`, `importer.instance_renames`, parking by block; `tests/sdl/test_hierarchy.py`).
Differences: a renamed instance keeps its placement (its devices' links are renamed before the update), not only
reported. The end-to-end check (a two-level schematic from its `.sch`, routed, both LVS engines against xschem's
hierarchical netlist) passes on sky130A and on gf180mcuD (L 0.5; after the router's spacing became Euclidean and
gf180's imported transistors got a reachable gate contact, see sdl.md). At gf180mcuD's minimum L, 0.28, Magic's
own gate pad breaks M1.2a in the device cell (upstream finding 32). The two-stage Miller OTA as a hierarchical
reference design moves to Track R.

The importer expands every instance of a subcircuit defined in the netlist, recursively, into the one layout
cell.

1. **Pick the right top** (`netlist.read`): read every subcircuit; by default the top is the one no other
   instantiates, and of several such the first in the file (xschem's top). An explicit `subckt=` still wins.
   This also fixes flat netlists with helper subcircuits. Ships first, as its own change.
2. **Expand** (`netlist.flatten(circuits, top)` → one flat `Circuit`):
   - **Names:** a device inside instance `x2` is `x2/XM1`; nested, `x3/x1/XM1`. The `/` is checked against the
     sidecar, the GDS property and KLayout's net names; it never reaches the LVS netlists, which stay xschem's.
   - **Nets:** a block's port nets take the parent's net (`x2`'s `out` is `Y`); its other nets get the path
     (`x2/n1`), so two instances never short their insides. Node `0` and nets named in `.GLOBAL` stay global;
     otherwise SPICE's rule: a net inside a block that isn't a port is local, even if it is called `vdd`.
   - **Parameters:** per instance, the block's `.subckt` defaults overlaid by the instance's values. Device
     parameters that are expressions over them (`W=WN`, `W={WN*2}`, `W='WN/2'`) are evaluated with the existing
     expression code (`devmap._eval` and SPICE numbers); values passed down from an enclosing block
     (`x1 … inv WN=WP`) included. A name with no value anywhere: the device is reported unmapped with the reason,
     as a missing map parameter is.
   - **Multipliers:** an instance with `m=2` gives two copies of its contents (`x1#1/XM1`, `x1#2/XM1`); a
     device's own `m` inside multiplies as now.
   - **Unknown models stay unmapped**, with their path (`x2/XU1 (my_opamp)` when a block isn't in the file).
   - **Guards:** a depth limit; a subcircuit that instantiates itself is an error.
3. **Sidecar:** instances keep their path names; a new `hierarchy` entry maps each instance path to its block
   (`{"x1": "inv", "x2": "inv"}`), for the GUI and steps 3–4. Still format `sdl1` (the entry is additive).
4. **Parking by block:** new devices are parked in groups, one per top-level instance (all of `x1`'s together,
   p-type above n-type within it), left to right, not all p-type in one row. Step 3 turns each group into a room.
5. **ECO with paths:** works on path names as now: a device moved between blocks is a removal plus an addition;
   a renamed instance (`x2` → `x3`) is reported as renamed when every device under it matches one to one (the
   rule the net-rename detection uses).
6. **Tests:**
   - `tests/sdl/test_hierarchy.py`, no PDK needed: the netlist above (names, nets, `WN=3` reaching `x2/XM1`'s
     W), three levels, a value passed down two levels, `m=2` on an instance, `.GLOBAL`, a block missing from the
     file, self-instantiation.
   - The inverter-chain fixture ([sky130A](../../designs/hier_inv/sky130A/top.sch) and
     [gf180mcuD](../../designs/hier_inv/gf180mcuD/top.sch)) through xschem,
     imported, routed (`route.route_opens`), ports labelled, then KLayout LVS and netgen against the
     hierarchical netlist, on sky130A and (with its symbols) gf180mcuD.

*Exit:* a two-level schematic imports from its `.sch`, routes, and matches its hierarchical netlist in both LVS
engines on both PDKs. The reference design for it is the **two-stage Miller OTA** (`designs/ota2`), drawn in
`build.py` as an input-stage block and an output-stage block: also Track R's next layout, done with the Route
tool.

---

## Step 3: rooms and repeated layout (2–3 days) · **done** (Nov 27)

Built as planned (`sdl/rooms.py`, Select room and Copy room... in the menu; `tests/sdl/test_rooms.py`, `tests/gui`),
with the room layer at 255/20. Not done: rooms for nested instances (only top-level instances get one), and
rotation in a copy (as is or mirrored left to right).

What PCB tools do with hierarchical schematics, applied to a flat analog layout.

- **Altium:** a schematic sheet (or component class) gets a **room**, a region its parts are kept in.
  *Copy Room Formats* repeats one room's placement, routing and room shape onto the other rooms of the same
  channel class; connections between rooms are left to the designer.
- **KiCad 9/10:** the *Multichannel* tool generates placement rule areas from hierarchical sheets, and *Repeat
  Layout* copies one area's layout onto the others. Its users' most common failure is a "topology mismatch"
  between source and target (a channel split over two sheets; external nets).

Here a room is one block instance from step 2, and devices are matched by path inside one block definition:
every instance of `inv` has the same devices under the same relative names (`x1/XM1` ↔ `x2/XM1`), because they
come from the same subcircuit. There is no topology to guess.

1. **Rooms at import.** One room per top-level block instance, and per nested instance on request (`x3/x1`
   inside `x3`'s room). A room is a rectangle on an annotation layer, with the instance path and block name as
   its text, and an entry in the sidecar (`rooms: {"x1": {"block": "inv", "box": [...]}}`).
   - The layer: one the rule table names for rooms, checked against both PDKs' layer maps so it is no mask or
     marker layer (proposed 255/20; 255/0 is already the PCells' error layer). The DRC decks don't read it;
     a tapeout export can leave it out.
   - New devices are parked inside their instance's room; a new room is sized from its devices plus a margin,
     next to the others. The top's own devices have no room.
   - **ECO:** a device added to an existing instance is parked inside that instance's room (growing it if it
     must); a new instance gets a new room; a removed instance's room is reported, like its devices.
2. **Rooms as a placement rule.** The connectivity check (and its live mode) also reports, in a "placement"
   category with markers, devices outside their own room and devices inside a room that isn't theirs. A warning,
   not an error.
3. **Moving a room.** Tools > Schematic-driven layout > "Select room" resolves a selected device or annotation
   to its room, or prompts for a room. It selects the rectangle, the name text, the placed devices and their
   wires contained in the room, so KLayout's own Move can move them together. The rectangle and name travel
   together so the saved room can still be identified. Cross-boundary wires stay in place for reconnection.
4. **A room's wires** are the routing-layer shapes inside its rectangle that belong to the room's nets: its
   internal nets (`x1/…`) and, cut at the rectangle's edge, its port nets. Wires of other nets that pass through
   the room (another block's, the top's) are not the room's: they are left alone by Select room and by the copy.
5. **Repeat layout** ("Copy room": source room → one, several or all rooms of the same block):
   - **Placement:** each target device gets its source device's position and orientation relative to the room
     (`x2/XM1` placed where `x1/XM1` is in `x1`'s room). Per target: as is, mirrored or rotated (the two halves
     of a symmetric circuit, drawn as two instances of one block).
   - **Wires:** the source room's wires and vias are copied the same way, with their nets mapped through the
     paths: `x1/n1` → `x2/n1`; a port net (`x1`'s `out`, `MID` at the top) → what the target's port is bound to
     (`x2`'s `out`, `Y`). Between rooms stays the router's job, as in Altium.
   - **The room itself:** the target room takes the source room's size and shape.
   - **Instances that differ** (`x2` has `WN=3`): placement is still copied, origins kept; overlaps and wires
     that no longer land on their terminals are reported per device and net, never forced. (KiCad's lesson: a
     specific message, not "topology mismatch".)
   - One undo step; then the connectivity check: a correct copy leaves flight lines only between rooms.
6. **Tests** (`tests/sdl/test_rooms.py`): the inverter chain imports with two rooms, devices parked inside
   them; a device dragged out is reported; a top-level wire crossing `x1`'s room is not part of it; `x1` placed
   and routed, copied onto `x2`: the same relative placement, `x2`'s insides connected with no flight line left
   inside either room, DRC clean, the copied wires on `x2`'s nets; a mirrored copy; `WN=3` reports its overlap;
   the chain (copy, then the router between rooms) matches in both LVS engines; four instances of one block,
   "copy to all"; an ECO adding a device to `x1` parks it in `x1`'s room.

*Exit:* a block used four times (four channels) laid out once and repeated; a symmetric pair of instances laid
out once and mirrored; both DRC-clean and LVS-matched.

Rooms or blocks: rooms keep the layout flat, so instances may differ in parameters and matching across instances
stays visible to the checker and the router; blocks (step 4) give real hierarchy, one cell for every use. A room
can become a block later ("Make block from room", step 4), when all its block's instances have the same
parameters.

---

### Live room overlays

The translucent overlay is shelved because it did not reliably follow edits. Show room outlines draws the edges of the current component bounds after each move. The editable room boundary and label are saved on layer 255/20.

The sidebar's room list calls Select room using the schematic instance path. It selects the saved outline
and label, the linked devices, and the room wires contained within the boundary. KLayout's native Move can
move that selection as a group. A dedicated room-pick mode is a possible follow-up.

Continue testing hidden annotations, native Move and Undo, and reconnecting boundary-crossing wires on
hierarchical layouts. Copy room and Make block from room write clipped or transformed copper as new shapes.
That rewritten copper lacks Route branch tags. [Move Routed](../guide/routing.md#move-routed) is an individual-device
tool, with verification on working layouts deferred.

## Step 4: keep laid-out blocks as cells (about a week) · **done** (Nov 27)

Implemented and tested on sky130A with `importer.block_rule`, kind `block` terminals, per-cell links in
`Session`, and Make block from room. An instance whose parameters differ from the block cell's is flattened
and the import report gives the reason. Make block from room requires devices that match the block's own
parameters. Follow-ups include a GUI chooser for per-instance flattening and the gf180mcuD end-to-end test.

Once a block has its own layout, the level above places that cell instead of flattening the block, as Virtuoso
places a layout view.

1. **Blocks in the same layout file.** A block is a cell named like its subcircuit (`inv`), imported and laid out
   from its own schematic like any top. The sidecar becomes per cell: `cells: {"inv": {source, ports,
   instances}, "top": {…}}` (format `sdl2`; an `sdl1` file reads as one cell). Import, check and ECO act on the
   current cell's entry.
2. **Keep or flatten, per block.** Import reuses a linked cell with the subcircuit's name and matching
   parameters as kind `block`. Missing cells and parameter mismatches use the flat import from step 2.
   The API accepts `flatten=("x1",)` to flatten a particular instance.
3. **Block terminals.** A block's pins are its port labels, the ones Route > Label ports places (texts on a
   metal label layer in the block cell itself, named like its `.subckt` ports): terminal finder kind `block`, the
   existing `labelled_terminals` with the block's port names. A port with no label is reported at import ("label
   the ports of `inv` first"). Flight lines, the Route tool and Route all then work between block pins and
   devices as they are.
4. **Check per level.** `sdl.check` on the top counts block pins as terminals and leaves a block's insides to the
   block's own check: nets inside a block cell that aren't its pins are not opens or shorts at the top.
5. **ECO across levels.** "Update from schematic" on a block cell updates that cell, and every use of it follows;
   on the top it updates the top's devices and block instances: a block that gained or lost a port is reported
   with its instances, a new instance is parked, a removed one is reported, never deleted.
6. **Make block from room** (with step 3): moves a room's devices and wires into a new block cell, and replaces
   every room of that block with an instance of the cell; refused while the instances' parameters differ.
7. **LVS:** the layout is hierarchical with cell names equal to subcircuit names, so both engines compare block by
   block (KLayout circuit by circuit, netgen cell by cell) instead of flattening. Tested both ways.
8. **GUI:** the import report lists the blocks kept and flattened; "Check connectivity" checks the current cell,
   so descending into a block (KLayout's Descend) and checking there checks the block.
9. **Tests** (`tests/sdl/test_blocks.py`): lay out `inv`, label its ports, then import and route a mixed top
   with three reused `inv` instances and a flattened `x2` whose `WN` differs. Both LVS engines compare the kept
   cell hierarchically. Separate tests cover forced flattening, block-port changes, Make block from room,
   and loading a one-cell `sdl1` sidecar.

*Exit reached on sky130A.* The [Miller OTA](../../designs/README.md) places two routed stage cells and their
top-level MIM compensation capacitor. Magic and KLayout DRC pass, and both LVS engines match hierarchically.
The bandgap and LDO assembled as blocks of one top are follow-up work.

---

## Follow-up: what efabless's sky130 importer does that `sdl` doesn't (planned, about ½ day)

The sky130A PDK ships its own netlist import (efabless, `libs.tech/klayout/pymacros/sky130_import_netlist.lym`,
"experimental"): one regular expression per device type, placing efabless's `skywater130` PCells in a single row.
It keeps no link to the schematic (no instance names, no nets), so nothing can be checked, updated or routed after
it; a MOS line without all of L, W, nf and m is skipped without a word (the buck's drivers have no `m=`); in a
hierarchy it places the blocks' devices but handles neither their parameters nor their nets (a `TODO` in its code).
`sdl` covers all of that (both PDKs, Magic's devices, the link, the check, ECO, routing, hierarchy and blocks).
Three things it does that `sdl` doesn't yet:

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
   against Magic's labels, and the deck-side LVS of each, as for diodes and BJTs (`tests/sdl/test_devices.py`);
   what an LVS deck can't read goes into `upstream-findings.md`.

## Order, effort, risks

| Step | Effort | Depends on |
|---|---|---|
| 1 `.sch` import | ½–1 day, **done** | xschem in the image (it is) |
| 2 flatten | 2–3 days, **done** | 1 for the end-to-end tests |
| 3 rooms | 2–3 days, **done** | 2 (paths, parking by block) |
| 4 blocks | about a week, **done** | 2; Route > Label ports for block pins; 3 only for "Make block from room" |

Risks:
- **xschem netlist variants:** symbols with `spice_sym_def`, `schematic=` overrides, or a `spiceprefix` other than
  X change what the lines look like. The fixtures cover xschem's default subcircuit symbol; each variant met
  later gets a fixture, not a guess.
- **Parameter expressions** beyond arithmetic (`if`, functions of the models) can't be evaluated: those devices
  are reported, never imported wrong.
- **Large flattened designs** slow the live check and the router (both work on the whole cell today); step 4 is
  the answer for big tops.
- **The sidecar's format change (step 4):** old links must keep loading; `sdl1` reads as a one-cell `sdl2`.
- **Repeating onto differing instances (step 3):** a copied placement can overlap or miss; reported per device,
  never forced.
- **The room layer** must stay out of tapeout GDS and out of every deck's layer map on both PDKs; checked when the
  layer is chosen, and by a test that the decks report nothing on it.

Not in this plan: cross-probing with xschem and layout-to-schematic parameter sync (the other Phase 3 extras), and
placing devices automatically inside a room (rooms constrain and repeat placement; placing stays by hand).

Sources for step 3: Altium, [Confirm Channel Format Copy](https://altium.com/documentation/altium-designer/pcb-dlg-channelformatcopierformconfirm-channel-format-copy-ad?version=21),
[multi-channel design with a flat project](https://resources.altium.com/de/p/multi-channel-design-with-a-flat-project),
[source and destination rooms in different channel classes](https://www.altium.com/documentation/knowledge-base/altium-designer/resolving-the-error-the-source-and-destination-rooms-are-members-of-different-channel-classes);
KiCad, [repeat layout and topology mismatch](https://forum.kicad.info/t/topology-mismatch-not-allowing-reapeat-layout-function/59209),
[external nets blocking a repeat](https://forum.kicad.info/t/kicad-10-repeat-multichannel-layout-fails-with-no-compatible-component-found-when-hierarchical-sheet-pins-are-connected-to-different-external-nets/70177).
