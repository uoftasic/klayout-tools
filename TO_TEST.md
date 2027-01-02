# To test by hand

Features that pass their automated tests but still need a person in KLayout. Tick an item when it works, or note
what went wrong next to it; remove it once its findings are fixed. Ideas for new tools go in
[docs/ROADMAP.md](docs/ROADMAP.md).

## Routing and editing

- [ ] **A 2 µm route of the Miller OTA's VOUT** (Unroute branch on the cap's VOUT wire, Route width 2, Ctrl+click
  the flight line): KLayout DRC has no `via2.2` between the route's via arrays, and the
  Ctrl-hover preview, which stops at the hover search limit, says so in the status bar (RTE-11).
- [ ] **Net rules…** (RTE-7, More tools > Route): give the supplies of a placed cell a 2 µm class with 4 cuts, save, and
  Route all: the supplies should be wide and narrow only at the pins, and the status bar should say how much is under the
  rule. Look at the steps at the pins: are they where you would put them? Then start a supply wire by hand, and move a
  device with its wires. Lead: `maze.TAPER` and `TAPER_COST` for the steps and the way round.
- [ ] **Trunk with taps** (RTE-7, More tools > Route): in a placed cell, draw a VDD trunk above and a VSS trunk below, one
  of them on metal 4 or 5, then Route all. Is the metal it picks by direction the one you want, are the taps where you
  would put them, and does the preview keep up in a large cell? Lead: `trunk.Trunk.layer_for`, `trunk_ui.preview`.
- [ ] **Shield a net…** (RTE-7, More tools > Route): in a routed cell, select a wire of a sensitive net and shield it with
  VSS. Is the metal where you would put it, are the ties sensible, and is the coverage in the status bar believable? Then
  move a wire and run it again. Lead: `shield._pieces` for the shapes, `shield.LEAST` for how short a piece may be.
- [ ] **RES_STRING from a schematic** (MAT-7): in the LDO, select XRT, XRB1 and XRB2 and choose **Make matched array from
  selection**. Does the dialog say what you expect (one unit against two, taps VOUT, FB and VSS)? Open the block with
  `Q`, try an order by hand and more dummies, then Route all. Lead: `matching/res_arrays.py`.
- [ ] **Reconnect changed devices** (RTE-4, More tools > Route): in a routed cell, change a transistor's W, L or fingers in
  its dialog and run it with nothing selected: the wires at that device are drawn again, the others stay, the status
  bar reads well, one Undo takes it back. Try a device moved with KLayout's own Move, one that grows into its neighbour
  (refused by name), and a wire drawn by hand. Lead: `route/refit.py`, `changed` for the wrong device, `_cut` for too
  much taken away.
- [ ] **Spacing halos in Route** (RTE-1): start a wire on met1 in the 5T OTA. Other nets' met1 is shaded red with round
  corners, the wire's own net isn't; `2` shades met2 instead, `]` up to 4 µm widens the shading, right click and Esc
  clear it. Push the wire against another net: the gap line and its label (`met1 space 0.14 (min 0.14)`) are readable on
  a light and a dark background. Is the red too strong or too weak over a dense layout such as the buck, and does the
  cursor keep up there? Leads: `LIGHT` and `DARK` in `route/shade.py`, `route/halo.py`.
- [ ] **See-through shading** (RTE-23): draw wires on the 5T OTA and the buck with **See-through shading** (More tools >
  Route) on and off, on your usual background and screen. Which one do you want as the default? Is the tint strong
  enough over dense metal? Zoom and pan with a wire started: the tint stays on its shapes and doesn't flicker or lag.
  Leads: `LIGHT`, `DARK` and `Pane` in `route/shade.py`.
- [ ] **Wires beside a wide plate** (RTE-24): the block of met4 that joins a via to its own capacitor's plate looks right.
  Still to look at: beside another net's plate the shading is wider than beside a wire (0.28 instead of 0.14 µm on met1).
  Leads: `_near_wide` in `route/maze.py`, `wide_part` in `route/halo.py`.
- [ ] **`V` and Shift+`V` in Route** (RTE-18): `V` works. Still to try: Shift+`V` comes back down; Backspace takes the leg
  and its via; over another net's met2 it is refused and the status bar says why. Lead: `RoutePlugin.key_event` and `via`
  in `route/ui.py`.
- [ ] **45° bends in Route** (RTE-20): `A` and `/` work on met1. Still to try: on li the wire keeps right angles, the next
  wire has the same bends, and it is clear why a leg falls back to right angles next to other metal. Then run Live DRC and
  Verify > DRC visible area on what you drew. Leads: `KEY_BENDS` in `route/ui.py`, `Wiring._slanted_leg` in
  `route/interactive.py`.
- [ ] **Spacing in KLayout's own tools** (RTE-21): the shading and the gap line work with Box. Still to try: move a shape
  towards another, and stretch one with Partial. Is it a help or in the way when you draw a lot, and does the mouse keep
  up on your own layouts? Move a transistor of the 5T OTA with KLayout's Move: with flight lines on the screen they
  follow it, and Esc puts them back.
  **Show spacing while editing** (More tools > Route) switches it off. Leads: `route/native_ui.py` (`SLOW_MS`, `LINES`),
  `route/clearance.py`.
- [ ] **Along a wall in Route** (RTE-22): on the 5T OTA, draw a met2 wire onto the shading of another wire and click:
  the label says `met2 space 0.14 (min 0.14)`. Go on upwards beside it, then away. Does the wire lie where you expect,
  and is the pull to the wall in the way when you want to stop a little before it? Run Verify > DRC visible area on it.
  Then drag that run with Drag route segment. Lead: `Wiring._to_wall` in `route/interactive.py`.
- [ ] **Move with routing inside a block** (XM6 in `miller_output`, edited inside `ota_miller`): refused with a
  message naming `ota_miller` and the nets its wiring lands on; a device nothing above lands on (XM3 in
  `miller_input`) still moves and the top cell stays clean (RTE-3).
- [ ] **Move Routed of the Miller OTA's cap up 1 to 3 µm** is refused ("would open an existing connection on VX"):
  the 0.33 µm met4 run into the top plate is not extended. Down, left and right plan. Lead: `route/move.py`, the
  extension of an owned branch on met4.
- [ ] **Move Routed: pick, Ctrl+Z, then Esc** (RTE-3): Esc must not undo anything more (the edit before the pick
  stays). Lead: `route/move_ui.py` `_undo_adoption`, which treats the adoption being the last transaction as it
  still being applied.
- [ ] **Drag Segment and Move Routed previews** (RTE-10): the pick box is an outline now; the green or red of the
  new wire shows at normal zoom. A run whose corner has a 50 nm backtrack (a hand-routed leg ending on a pin
  centre) drags.
- [ ] **Bends with Drag Segment** (RTE-10): on a routed 5T OTA drag a run that ends on a pin: a jog appears and the pin
  stays joined. Double click twice inside a long run and drag the part between the two crosses. Press `/` with the cursor
  on a corner: it flips. Drag a run near the line through another corner of its wire: it is pulled there, with a dashed
  line; with Ctrl it isn't. Does the pull start too early or too late, and is a corner easy enough to hit when zoomed
  out? A port label goes with its wire. One Undo takes each edit back. Leads: `SNAP_PX`, `SNAP_MAX` and `DOUBLE_CLICK` in
  `route/drag_ui.py`.
- [ ] **Drag Segment on a trunk of a reference design** (RTE-10): dragging the trunk that joins the input pair's sources in
  `ota5t` works on both PDKs, with its wires, a red refusal and one undo. Still to try: drag a stub at a trunk's end
  sideways, the trunk's end goes along. Leads: `carried` and `_free` in `route/drag.py`, `_show_plan` in `route/drag_ui.py`.
- [ ] **Move Routed on the buck:** plans measured at a median 1.8 s (12 plans, load 6 on 6 cores), a drop 2.9 s.
  Re-time on an idle machine.
- [ ] **Route to an RTL block's power** in `buck_ctrl` (RTL-6): works (Ctrl-hover, Ctrl+click, key `4`, Unroute,
  hand route; signoff clean). Found: the committed DVDD met4 extension has no branch tag, so Unroute ignores it
  and Make wiring editable does not adopt it. Leads: `route/branches.py` `adopt` (its metal list),
  `tools/route/adopt_designs.py`. The Route status hint "1-3: layer (0: li)" does not mention `4`.

## Live DRC (VER-1)

- [ ] **A diagonal gap** (VER-1): with Live DRC on, move a met1 square so that only its corner comes near another's, 0.07
  um away in x and in y: the marker appears at once (tier 0) and stays when the deck has run. Lead:
  `verify/tier0.py`.
- [ ] **At once after an edit** (VER-1): with Live DRC and Live connectivity on, on the 5T OTA, draw, move, nudge with the
  arrow keys, delete, undo and redo by their keys. Markers and flight lines change without a visible wait, and nudging
  stays smooth. On the buck, is nudging still bearable? Leads: `core/edits.py`, `QUICK_MS` in `schematic/ui.py`.
- [ ] **Measured values** (VER-1): zoomed in, the label beside that marker says `met1 space 0.099 (min 0.14)`, and so
  does its entry in the Marker Browser (Info box), under the category `T0 met1 space < 0.14`. Crowded labels should still be
  readable where many markers are close together. Lead: `results.describe`, `ui.LiveDRC._draw_labels`.

- [ ] **What the marks say** (VER-1): in a layout with a few violations, draw a wire too close to another. Its two edges are
  bold red, the older violations stay thin, and zoomed in a dashed line shows where the drawn edge would have to be: move
  it there with Partial, and the marks go. Is new against old clear enough on your layer colours, and is the dashed line
  a help or clutter? Leads: `verify/marks.py`, `WIDTH`, `NEW_WIDTH` and `TARGET_MIN_PX` in `verify/ui.py`.

## Placement (PLC-1, PLC-2, PLC-3, SCH-4)

- [ ] **Standard cells** (SCH-4): import an xschem schematic that uses `sky130_fd_sc_hd` cells next to a few
  transistors; the cells are placed with flight lines to their pins. Select some, **Rooms > Place standard cells in
  rows…**, pick 2 rows: rows abut on the site grid, taps at the ends, one Undo restores. Run it again with 3 rows:
  the old taps go. Move the rows next to analog devices: live DRC should flag a gap that is too small.

- [ ] **Rooms > Place again…** with "Use schematic positions" on a schematic whose instance name holds a pasted
  symbol file: refused with the instance and the name to restore, also when Place again reads symbol
  positions. Place again and its undo work on the Miller OTA.
- [ ] **"Working..." popups:** seen within 0.1 s, and gone at the end, for import, update, check, Place again,
  Route all and copy room. Still to check: Device setup's OK (not seen when XMLN2 became a finger), ERC, metal
  mesh, a step that fails, and the wait cursor.
- [ ] **Abut and Chain, then undo** (PLC-3): after one undo, Check connectivity lists no broken abutment (the
  record is on the instances and goes with the undo); moving an abutted device away still lists it.
- [ ] **Fold transistors to a height** (PLC-3): the dialog and status bar read well; on an imported amplifier, fold all
  devices to about 6 um, then Place again, Route all and LVS. One undo each takes the steps back.
- [ ] **Drag a transistor beside another** (PLC-3, Move Routed): the pull onto a shared strip (14 pixels, at most 1 um)
  is neither too weak nor in the way when placing a device close by on purpose, and the green strip is easy to see.
  Leads: `SNAP_PX` and `SNAP_MAX` in `route/move_ui.py`. Taking a row along by default, with Shift for one device,
  feels right.
- [ ] **Snapping in Move Routed** (RTE-19): drag XM1 of the 5T OTA slowly past XM5 and along XM2. It stops at the
  smallest spacing and in line with its neighbours, with a green line and its text; the pull helps and is not in the way,
  on a mouse and on a touchpad. Ctrl held while dragging: no snapping, also with the button let go. Leads: `PULL_PX`,
  `HOLD_PX`, `BETTER_PX` and `NEIGHBOURS` in `route/guides.py`.
- [ ] **What a dragged device shows** (RTE-19): its shapes and flight lines keep up with the mouse on the Miller OTA and
  the buck (measured under Xvfb: 6 to 8 ms a step on the Miller OTA), and the yellow outline is easy to see over the
  layout, on a dark background too. Zoom with the wheel while dragging: the snapping still fits what is on the screen.

## Generators

- [ ] **CC_ARRAY connections** (MAT-10): in the CC_ARRAY form with Routing "met2 row tracks + met3 trunks", pick each
  **Connections preset** (diff pair, current mirror, common gate / cascode, diode-connected). Picking one fills
  Sources, Gates, Diode-connected devices and Dummies, then the preset shows "custom" again; the array redraws
  with the pins `S`, `A_D`, `B_D` (mirror: no `A_G`, `B_G`, every gate on `A_D`) or `G` (cascode). Two diode
  devices on a common gate show the error icon on the field. Edit the fields by hand after a preset. Changing
  Devices after picking the mirror does not move the diode device; retype it. Make array on `ota5t_cc`'s
  XM3 and XM4 picks the mirror connections by itself (pins `A_D`, `B_D`, `S`, `B`; Route to `A_D` reaches the gate).
- [ ] **CC_ARRAY guard rings** (MAT-11): with a unit that has its own guard ring (`guard=1`) and both gaps 0, turn on
  **Overlap individual guard rings on axes with zero gap**; the rings become one grid of shared rails. Set Gap y to
  0.5: the rows come apart, the columns stay joined. Turn on **Metal1 over individual guard rings** (sky130A): metal1
  with contacts follows every rail. A unit without a guard ring shows the reason on the array.
- [ ] **Metal mesh undo** (GEN-1): draw a metal mesh over a box, edit it, then undo twice; the mesh is gone.
  Found: `tests.gui.test_sdl_gui.TestSdlGui.test_menu_and_check` fails about one run in three with the mesh still
  there after the second undo, and passes when run again. Lead: the live check after an edit records its own
  undo step, so the second undo takes that step instead of the mesh.

- [ ] **Drag Segment test on a busy machine** (RTE-10): `tests.gui.test_drag_gui` fails now and then with `16 != 2` at
  "line shown", on main too, and passes when run again. Cause: the drag's preview is drawn by a timer once the mouse
  rests, and on a slow machine it is there before the test counts the markers. The tool is right; the test should count
  the run and the line only. Also found, before RTE-7 as well: KLayout now and then hangs in it until the 180 s limit
  while other suites run beside it (3 of 12 runs). Cause not known.
- [ ] **Generators > Via wall around selection...**: the opening and DRC work; LVS was only checked on a cell
  without devices. Found: without a top-level label the wall's VSS label is not a port (expected; worth a line
  in the guide).
- [ ] **DECAP** (GEN-3): place `DECAP` with Place cell…, change the device to a MIM capacitor and back, set rows, and
  type an L under the device's minimum: the result line gives the size and the capacitance, or the reason, with the
  error icon on the parameter to blame.
- [ ] **Device setup… with decaps** (GEN-3): pick a MIM capacitor or a transistor wired as a decap, press Suggest a
  shape, then change Rows and W : H and read the last column; OK draws it where the copies were. The dialog's columns
  should all be readable without widening it.
- [ ] **Fill area with decaps…** (GEN-3): with the sheet open in xschem, draw a ruler over an empty area of its layout
  and open the dialog; change the capacitor and the capacitance and watch the green boxes. Add: xschem should show the
  new symbols below the drawing by itself, and the layout the blocks with flight lines to the supplies. Then move a
  symbol in xschem without saving and try again: it should refuse and say why.
- [ ] **PWR_FINGER rows and grid** (PWR-14): drawing, redraw and the grid error are right. The form's result
  line names the rows and the grid ("20 fingers of 20.000 um and 4 rows, met3/met4 grid of 2 um, …"); check
  it in the form.
- [ ] **PWR_FINGER on gf180mcuD** (PWR-7): in a gf180mcuD layout, place `gf180mcu_tools` > `PWR_FINGER` from the
  library browser; the Instance browser offers the 3.3 V devices (the 5 V ones appear with their L minimum), buses
  `metal2` or `metal2,metal3`, and refuses an L under the device's minimum with a message. Change W or the body
  option and look at the result line; one undo restores it. Routed examples: `designs/ldo/gf180mcuD/ldo.gds`
  (pass device) and `designs/buck/gf180mcuD/buck.gds` (both switches).

- [ ] **CC_ARRAY Report with a dummy ring:** trunks beside the ring work, but the Report says "8 units + 0
  dummies" with 24 units drawn (dummies=ring). Lead: `matching/pcell.py` (the summary is computed on the pattern
  before the ring is added).
- [ ] **CC_ARRAY with a MIM unit**, Routing "common bottom plate + met5 top-plate trunks": builds and widens for
  1:2:4:8 (checked by script). Still to do: route to the buses, and look at the form. Open question: the A/B trunk
  labels are on met4, not met5.
- [ ] **CC_ARRAY with poly resistor units** (MAT-3): series and parallel build and the refusals read clearly
  (checked by script). Still to do: route to a trunk (needs a linked schematic). The one-column refusal gives the
  remedy but not the cause.
- [ ] **CC_ARRAY near common centroid**: the warning and the CC_ERROR cases are right (checked by script); look at
  how the long warning wraps in the form.

## Schematic and RTL

- [ ] **Source and drain swapped** (SCH-12): in a layout with flight lines and few wires, tie the left strip of a single
  transistor whose source is ground to its guard ring with KLayout's Box on li (metal1). No short appears, the status
  bar says `wired with source and drain swapped, which LVS accepts`, and the drain's flight line jumps to the right strip.
  Finish the net with Route, then run LVS. Is it clear what happened, or does the turned flight line surprise? Try one
  of a matched pair as well: that one is a short, as before. Lead: `schematic/source_drain.py`, `matched` for what is
  left out.
- [ ] **Schematic > Device setup…** on the buck: waffle for the 2000 µm high side shows its width warning at
  once; OK builds it under the "Working..." popup. Then finger → waffle → back
  to standard for XMLN2. Found: Show in layout zooms to the devices under the modal dialog.
- [ ] **Schematic > Show device names**: names shown and follow a move; check turning it off and readability across
  zooms.
- [ ] **Follow xschem selection** (SCH-1): select a device or net in xschem, see it in KLayout.
- [ ] **xschem-tools' Layout menu** (SCH-9, SCH-10): import an xschem `.sch`, or its netlist with the `.sch`
  next to it, and start xschem with the add-on on that `.sch`. **Check KLayout connection** answers; **Show selection in layout**
  (Ctrl+Shift+L) on two devices selects and zooms to them, and names any not in the layout; change a W in
  xschem, **Push to layout**: the update report appears in KLayout and one undo takes it back. With a second
  KLayout already running, the second one says the port is taken in its log. The KLayout side
  answers ping, select and the error cases as the contract says.
- [ ] **RTL supply pins lost once** (RTL-6): after Redo of the supply pins, Unroute clicks, Make wiring editable,
  a deleted met4 extension, a Ctrl+click route and File > Save, the saved sidecar had no VPWR/VGND; not
  reproduced. Leads: `core/overlay_store.py` (overlay re-sync), `rtl/blocks.py` (supply pins in the sidecar).
- [ ] **RTL block settings mark the layout modified:** changing the cell library left no [+] in the title and the
  sidecar on disk unchanged, so closing KLayout loses it. Lead: `rtl/ui.py` `settings_dialog` / `configure`.
  Also: Harden RTL block… opens the settings with a Save button that starts the harden.
- [ ] **Pin-plan overlay after a re-harden:** follows the new pins in `buck_ctrl`, where the room origin is the
  instance origin; the earlier finding (old positions) needs a room whose block lands elsewhere. Leads:
  `rtl/blocks.py` `accept_run` (instance origin vs room origin), `core/overlay_store.py` `sync_instances`.
- [ ] **Compare library fit** on a gf180mcuD layout (RTL-9): one row per installed library.

## Manual mode and experimental Rust checks (PLT-11, VER-10)

- [ ] **Manual mode** (PLT-11): check it, restart KLayout: still checked, the sidebar shows **Manual layout** and
  hides the Rooms and Opens tabs. Place a GUARD_RING with **Place cell…**, edit it with **Q**, flatten it with
  **Flatten selected instances**, then one Undo. **Run LVS against netlist…** on a hand-drawn inverter with a CDL
  reference whose top has another name. Uncheck: the schematic-driven menu comes back unchanged.
- [ ] **Live RustDRC on a large layout** (VER-10): on `buck_hw` (5.6 MB GDS) edit metal for a minute with Live RustDRC
  on; KLayout stays responsive (the snapshot write measures 26 ms, RustDRC 1.2 s in the background), markers appear
  after a seeded spacing error and clear after the fix. Switch to **Live DRC**: the RustDRC markers go.
- [ ] **Run RustLVS** with a linked schematic (VER-10): a match on `ota5t` (sky130A), a mismatch on `ota_miller`; check
  the status bar names the run folder, the folder holds `rustlvs_reference.spice`, and the Marker Browser stays closed.

## Tapeout (PLT-6, TPO-1 to TPO-4)

- [ ] **Verify > Layout limits...** (TPO-1): on a sky130A layout set met3 and `*cap_mim*`. The Route tool refuses key `4`,
  Live DRC marks a met4 box drawn by hand, and the `Q` form of a VIA_STACK shows the error icon for a top metal of met4.
  Undo takes the limits back; saving and opening the layout again keeps them.
- [ ] **Schematic > New layout from template...** (TPO-2): with `tests/schematic/templates/example_sky130.yaml` copied to a
  folder of its own. The new view shows an 80 × 50 µm outline, five met2 pins and two met3 bars with labels, and
  `example_analog_cell.sym` appears beside the file. Open the symbol in xschem: the names are readable and don't overlap,
  and Symbol > Make schematic from symbol gives the seven ports. Import a schematic with those ports: flight lines run
  to the pins.
- [ ] **Tiny Tapeout export** (TPO-4): push an exported project to a repository made from Tiny Tapeout's analog template and
  see its `gds` and `precheck` actions pass; only the precheck scripts were run, locally.
- [ ] **Verify > Check against template...** (TPO-3): on that new layout it lists the seven unconnected pins and pads
  without asking for a file. Click a finding: KLayout zooms to it. Move a device over the outline's edge and run it again:
  the device is listed; undo and run it once more: it is gone.
- [ ] **Route > Fix antennas with jumps** (RTE-14): on a cell with a long hand-routed met1 wire on a gate, run Verify >
  Tapeout checks, then this; the jump appears next to the gate and the status bar names it, one Undo takes it back. Select
  another wire first: only its net changes.
- [ ] **Fill on a chip-sized layout:**
  `python3 -m klayout_tools.verify.fill chip.gds --fill chip_fill.gds --merge chip_filled.gds` and the same with `--pdk gf180mcuD`; open the merged GDS and look at the fill.
  From Python, a 1000 × 900 µm chip of 48 bucks filled in 305 s within every density limit.
- [ ] **File > Save lists the hidden overlay layout** next to the design. Lead: `core/overlay_store.py`.
