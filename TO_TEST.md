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
- [ ] **Route to an RTL block's power** in `buck_ctrl`: start or end a route on the block's VPWR/VGND pins or
  its PDN straps. Found (bug): the Route tool cannot touch them (RTL-6). Leads: the router's metal range
  (`pdk.ROUTING_LAYERS`) against the strap metals (met4/met5), and how the cached cell abstracts
  (`schematic/abstract.py`) treat a hardened library block's supply nets.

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
- [ ] **Generators > Metal mesh over selection...** over part of a placed design: no DRC errors against the
  devices' metal; undo removes it. (Placing it works.)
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
- [ ] **CC_ARRAY near common centroid**: Devices `1:1:2:4:8:16:32`, style block: the array draws and the Report
  line ends with the warning (A and B half a pitch off the centre); the warning is readable in the form. Common
  centroid "exact only" turns it into the CC_ERROR marker. Same with an override such as `AABB`.

## Schematic and RTL

- [ ] **Schematic > Device setup…** on the OTA: Detect, edit a group, OK; the constraint file is written and
  **Place again** keeps each group in a row. **Show in layout** selects a row's devices. On the buck: a switch
  to finger and to waffle and back; the width warning for the 2000 µm high side as a waffle.
- [ ] **Schematic > Show connectivity** off with Live connectivity on: edits stay free of flight lines, the
  status bar still reports; on again shows them.
- [ ] **Generators > Metal mesh...** with a mesh selected: the form comes filled in; change the pitch, OK; one
  undo restores it. Save and reopen the GDS, then edit again.
- [ ] **Schematic > Show device names**: each device's name on it, readable at any zoom you would work at;
  follows a moved device; off removes it.
- [ ] **Follow xschem selection** (SCH-1): select a device or net in xschem, see it in KLayout.
- [ ] **RTL supply pins** (RTL-6) and pin rotate, spread and groups (RTL-2) in the GUI.
- [ ] **Check RTL pins after changing the cell library** (`rtl/ui.py` `_pin_preflight`): the pins the new
  library's track grid displaces are listed to re-place one at a time. Found (bug): it only comes out right when
  the displaced pins are placed from the bottom of the list up; working down the list goes wrong. Also slow: every
  pin is moved on its own (quick fix for many pins: RTL-2).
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
