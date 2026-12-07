# To test by hand

Features that pass their automated tests but still need a person in KLayout. Tick an item when it works, or note
what went wrong next to it; remove it once its findings are fixed. Ideas for new tools go in
[docs/ROADMAP.md](docs/ROADMAP.md).

## Routing and editing

- [ ] **Move Routed with a wide (2 µm) branch:** dragging stays smooth and the preview appears once the cursor
  rests. Note how long the drop takes (about 1.6 s on the Miller OTA headless). DRC and LVS clean afterwards
  (RTE-11). Found: routes 1 um wide would not move (thinner ones do); left for later.
- [ ] **Drag Segment** (RTE-10): route a connection with the Route tool round something, so it has a run
  between two bends; hover it (outlined), drag it sideways: the preview turns green or red once the cursor
  rests, the drop is one undo step, a red drop stays picked. Check the feel on the Miller OTA (each plan copies
  the layout and extracts it twice), and that DRC and LVS stay clean after a few drags.
- [ ] **Move Routed on the buck:** plans about 4× faster than before (router extraction on cell abstracts, RTE-13).
- [ ] **Route tool hover** over a spot with no valid path, without Ctrl: no lag (RTE-13).
- [ ] **Route to an RTL block's power** in `buck_ctrl` (RTL-6): start or end a route on the block's VPWR/VGND
  pins or its met4 PDN straps; key `4` switches the wire to met4; Ctrl+click on the supply's flight line routes it;
  Unroute takes a met4 leg back. (Fixed by adding met4 to the router's metals when the link holds an RTL block;
  side-edge pins on met5 still need a hand-drawn met4 landing.)

## Placement (PLC-1, PLC-2, PLC-3)

- [ ] **Rooms > Place again…** on the Miller OTA (hierarchical inverter: works). A schematic whose instance
  name holds a pasted symbol file (as happens after fixing a symbol that did not show) is now refused with the
  instance and the name to restore.
- [ ] **"Working..." popups** on import, update, check, Place again, Route all, copy room, Device setup, ERC and
  metal mesh: the popup and the wait cursor appear at once and go when the step ends (also when it fails).
- [ ] **Rooms > Fit room to devices** after Place again overflowed a room, and on every room (nothing
  selected): each room fits its devices plus the margin; one undo restores them.
- [ ] **Rooms > Abut selected transistors** and **Chain selected transistors in a row** on a current mirror
  and a series stack (guard off): the moved device lands on the shared strip, the flight line on that net goes,
  one undo restores it. Then move one device away: Check connectivity lists the abutment as broken (PLC-3).

## Generators

- [ ] **METAL_MESH** from the library browser, then resize its outline: the result line follows; Convert To
  PCell from a drawn polygon.
- [ ] **Generators > Via wall around selection...**: an opening (Q) where a route crosses; DRC clean, LVS sees
  the wall as the net. (Drawing it works.)
- [ ] **PWR_FINGER rows and grid** (PWR-14): place `sky130_tools` > `PWR_FINGER` with W 400, finger width 20,
  rows 4, grid stripe width 2: the form's result line names the rows and the grid; the cell shows the met3
  stripes across the fingers and the met4 stripes along them; changing rows redraws it; a grid width of 4 shows
  the error text. DRC and LVS clean from the Verify menu.
- [ ] **PWR_FINGER on gf180mcuD** (PWR-7): in a gf180mcuD layout, place `gf180mcu_tools` > `PWR_FINGER` from the
  library browser; the Instance browser offers the 3.3 V devices (the 5 V ones appear with their L minimum), buses
  `metal2` or `metal2,metal3`, and refuses an L under the device's minimum with a message. Change W or the body
  option and look at the result line; one undo restores it. Routed examples: `designs/ldo/gf180mcuD/ldo.gds`
  (pass device) and `designs/buck/gf180mcuD/buck.gds` (both switches).

- [ ] **CC_ARRAY** with Routing on, Guard ring auto and Trunks "left of the array, guard ring round the units
  only": the ring hugs the units, the trunks are outside it; route to a trunk from the left.
- [ ] **CC_ARRAY with a MIM unit**, Routing "common bottom plate + met5 top-plate trunks": the buses carry A, B
  and BOT is the met3 sheet; route to them; change the devices to 1:2:4:8 and see the columns widen.
- [ ] **CC_ARRAY > Diffusion between units: shared**: the units abut on their source stripes; the refusal
  messages for separate sources and for nf=3 read clearly.
- [ ] **CC_ARRAY with poly resistor units** (MAT-3): unit `res_xhigh_po_0p35` with `l=5 guard=0` on sky130A
  (or `ppolyf_u_1k` with `w=1 l=5 guard=1` on gf180mcuD), Devices `A:4,B:4`, Routing "in series per device",
  then "in parallel per device": the met4 trunks on the left carry `A_P`, `A_N`, `B_P`, `B_N` and `B`; the
  refusal messages (array guard ring set, one column of narrow sky130A units) read clearly; route to a trunk.
- [ ] **Metal mesh on a selected metal polygon** (GEN-1): a wide met1 rectangle with a via and a label on it;
  the default `met1 plane` slots it only as the width rule needs, keeps metal round the via and label, one undo
  restores the rectangle. Select the mesh and run the command again to edit it.
- [ ] **CC_ARRAY near common centroid**: Devices `1:1:2:4:8:16:32`, style block: the array draws and the Report
  line ends with the warning (A and B half a pitch off the centre); the warning is readable in the form. Common
  centroid "exact only" turns it into the CC_ERROR marker. Same with an override such as `AABB`.

## Schematic and RTL

- [ ] **Schematic > Device setup…** on the OTA: Detect, edit a group, OK; the constraint file is written and
  **Place again** keeps each group in a row. **Show in layout** selects a row's devices. On the buck: a switch
  to finger and to waffle and back; the width warning for the 2000 µm high side as a waffle.
- [ ] **Schematic > Show connectivity** off with Live connectivity on: edits stay free of flight lines, the
  status bar still reports; on again shows them.
- [ ] **Schematic > Show device names**: each device's name on it, readable at any zoom you would work at;
  follows a moved device; off removes it.
- [ ] **Follow xschem selection** (SCH-1): select a device or net in xschem, see it in KLayout.
- [ ] **xschem-tools' Layout menu** (SCH-9, SCH-10): import an xschem `.sch`, or its netlist with the `.sch`
  next to it, and start xschem with the add-on on that `.sch`. **Check KLayout connection** answers; **Show selection in layout**
  (Ctrl+Shift+L) on two devices selects and zooms to them, and names any not in the layout; change a W in
  xschem, **Push to layout**: the update report appears in KLayout and one undo takes it back. With a second
  KLayout already running, the second one says the port is taken.
- [ ] **RTL supply pins** (RTL-6) and pin rotate, spread and groups (RTL-2) in the GUI.
- [ ] **Check RTL pins after changing the cell library** (`rtl/ui.py` `_pin_preflight`): pick the edge entry
  ("Move the left edge's pins onto its tracks"); the proposal puts each pin on the new library's track grid in
  order, and Apply moves them in one undo step. (Fixes the earlier finding that placing displaced pins one at a
  time only worked from the bottom of the list up.)
- [ ] **Pin-plan overlay after a re-harden:** move a hardened block's pins, harden again; the dashed grey "RTL
  pin plans" outlines (255/21) follow the new pins. Found (bug): they still show the old positions (RTL-2).
  Leads: the pin-plan shift in `rtl/blocks.py` `accept_run` (instance origin vs room origin), and
  `core/overlay_store.py` `sync_instances` not replacing a stale placement.
- [ ] **Compare library fit** on a gf180mcuD layout (RTL-9): one row per installed library.

## Tapeout (PLT-6)

- [ ] **Verify > Tapeout checks (density, antenna):** Density and Antenna appear in the marker browser.
- [ ] **Draw fill keepout**, then **Save tapeout GDS with fill…**: no fill inside the keepout; the saved GDS has
  a `<top>_FILL` cell and no keepout layer.
- [ ] **Fill on a chip-sized layout:**
  `python3 -m klayout_tools.verify.fill chip.gds --fill chip_fill.gds --merge chip_filled.gds`
  (add `--pdk gf180mcuD` there); open the merged GDS and look at the fill.
