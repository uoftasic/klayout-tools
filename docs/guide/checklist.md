# Checklist: trying the flow

A short round through the tools, in about two hours, for a first look or a test round on a new install. Tick
what works; for what does not, write what you did and what happened next to the item, then file it with the bug
form (it asks for `python3 -m klayout_tools doctor`'s output). [Limits and workarounds](limits.md) lists the known
problems first, so check there before reporting.

## 1. Install and the tutorial (sky130A, about an hour)

- [ ] `python3 -m klayout_tools doctor` shows no FAIL (a WARN about a version can be fine; note it).
- [ ] The [5T OTA tutorial](tutorial-ota5t.md) end to end: import, place, route, verify, save, sign off in both
      engines (Verify > Sign off runs Magic DRC and netgen LVS). Note any step whose text does not match what you see.
- [ ] The sidebar: every tool you expect is there; a greyed tool's tooltip says what it needs.

## 2. Editing a routed layout

- [ ] Move a routed device (Move with routing): the routes follow, one undo takes it back.
- [ ] KLayout's Box tool on a metal beside a wire: the wire's surroundings are shaded, and a box too close shows the gap.
- [ ] Drag Segment on a route with a run: the segment moves, its neighbours stretch; a run that ends on a pin gets a jog;
  wires that land on the segment go along.
- [ ] Unroute a connection and route it again with Ctrl+click on its flight line.
- [ ] Change a W in the schematic, then Schematic > Update from schematic: the device changes, the report lists
      it, one undo takes it back.

## 3. xschem (with the xschem-tools add-on)

- [ ] `python3 -m klayout_tools doctor --project <your xschem folder>`: the xschem lines are OK, or name the
      command that fixes them.
- [ ] In xschem, Layout > Check KLayout connection answers.
- [ ] Select two devices in xschem, Layout > Show selection in layout (Ctrl+Shift+L): KLayout selects and zooms
      to them.
- [ ] Change a W in xschem, save, Layout > Push to layout: the update report appears in KLayout.
- [ ] A simulation from xschem-tools' dialog runs and its waveforms load.

## 4. Generators and arrays

- [ ] CC_ARRAY from Generators > Place cell…: a 1:1 MOS pair with routing on; edit it with **Q**.
- [ ] CC_ARRAY with MIM or poly resistor units.
- [ ] A guard ring and a via stack; Generators > Metal mesh on a wide met1 rectangle.
- [ ] Everything above is DRC clean (Live DRC in the sidebar, then Verify > DRC visible area).

## 5. Your own circuit (either PDK)

- [ ] Import a small schematic of your own on sky130A or gf180mcuD, place, route and verify it as in the
      tutorial. Note what took longest and what you had to do by hand.
- [ ] Optional, sky130A: an RTL block from a Verilog file ([rtl-blocks.md](rtl-blocks.md)), hardened, with its
      supply pins routed on met4.
