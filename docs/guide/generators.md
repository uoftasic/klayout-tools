# sky130_tools / gf180mcu_tools: supporting generators

`python/klayout_tools/gen` registers one KLayout library per PDK, `sky130_tools`
and `gf180mcu_tools` (autorun macro `pymacros/klayout_tools.lym`). Its generators draw from raw layers and
need nothing but KLayout, except [DECAP](#decap), which is built from Magic's device cells
(`python/klayout_tools/power/decap.py`).

To place one, use **klayout-tools > Place cell…** with **Manual mode** checked, or open **More tools >
Generators > Place cell…**. The picker lists the layout's PDK library, or both libraries if the PDK is
unknown. Choose a cell to arm KLayout's Instance tool, then click in the layout to place it. Select the
instance and press **Q** to edit its parameters. You can also pick cells from the Instance tool's Library field.

To edit the generated shapes directly, select the instance and use **Flatten selected instances** in
Manual mode. It flattens all levels as one undo step. The flattened geometry is editable in the parent
cell. Keep a PCell instance to continue editing its generator parameters.

## GUARD_RING

A tap ring that follows any Manhattan outline: a box, a polygon (L, U,
with notches) or a path. The tap ring sits outside the outline at
**Clearance**.

| Parameter | Meaning |
|---|---|
| Outline to enclose | box, polygon or path; or select a drawn shape and use Edit > Selection > Convert To PCell. KLayout's parameter form has no field for it: drag its handles with the Partial tool, or use the next two |
| Inside width, Inside height | the outline's size as numbers; typing one resizes a box outline about its centre, dragging the outline updates them (a polygon or path outline only shows its bounding box here) |
| Tap | `ptap` (psdm; around nfets, ties the substrate) or `ntap` (nsdm and an n-well ring at least 0.84 um wide; a hole or notch in it narrower than the n-well spacing (sky130A 1.27 um, gf180mcuD 0.6 um) is filled) |
| Ring width | 0 = 0.41 um, the narrowest that holds a licon with 0.12 um enclosure |
| Clearance | from the outline to the ring's inside edge |
| met1 | mcon and met1 over the ring (otherwise li only) |
| Deep n-well | `ntap` only: a dnwell under the inside, with the n-well ring 0.4 um past its edge and 1.03 um inside (nwell.5a, nwell.6). The p-well inside is isolated. Round a small outline the ring moves out until the dnwell is 3 um wide (dnwell.1) and the p-well hole in the n-well 1.27 um (nwell.2a) |
| Pin name | li/met1 pin and label (`B`) |

The reference designs place their rings as GUARD_RING instances too (`guard_ring.place`), so a ring there is
resized the same way. Resizing doesn't move the wire that ties the ring to its net. **Check connectivity**
(and Live connectivity, after every edit) reports a guard ring whose metal reaches no schematic net as a
*floating guard ring*, outlined in dashed magenta and listed in the sidebar's Issues tab with the net it
belongs on: the body net of the devices inside it. **klayout-tools > More tools > Route > Reconnect floating
rings** routes each one back to that net, removes what the old tie left dangling and grows pieces left under
the minimum area, in one undo step. A ring around devices with different body nets is reported without a net
and is tied by hand. Checked on the gf180mcuD OTA: M5's ring made 2 um taller is reported floating on VSS,
and once reconnected is clean in both DRC decks and LVS (`tests/route/test_rings.py`).

Contacts sit on the ring's centre line at the minimum pitch. Each is
checked for enclosure by the tap and for spacing from the others, so
inside and outside corners stay clean.

Checked by `tests/gen/test_guard_ring.py`:

- **DRC.** Boxes, an L, a U, a path, an `ntap` U with a 0.6 um ring, an
  li-only ring and a deep n-well ring are all clean in the PDK's KLayout
  deck and in Magic's DRC.
- **As a body tap.** A tapless `sky130_magic` nfet inside a p-tap ring is
  Magic-DRC clean, so the ring satisfies the latch-up rules. Magic
  extracts both fingers with body `B`.

Limits: shapes must be Manhattan (tap is 0/90 degrees only in both PDKs).
Deep n-well rings are sky130A only.

## VIA_STACK

A via stack from any metal to any higher one (li, met1 to met5).

| Parameter | Meaning |
|---|---|
| Bottom metal, Top metal | the span, e.g. li to met5 |
| Width, Height | the stack's size, rounded up to an even number of grid steps so the sides of a stack centred on its origin stay on the grid; 0 = the smallest that holds one cut of every layer and meets every metal's width and area (met5: 1.6 um, 4 um²) |
| DC current | 0 = no EM sizing; otherwise every cut layer gets at least ceil(I / I_cut) cuts, and a stack of size 0 grows until it has them |
| EM limit per cut | I_cut in mA |
| Label | text on the bottom and top metals |

- **Shape.** Every metal is one rectangle. Every cut layer is the largest
  centred array that fits, using the larger of its two metals'
  enclosures on all sides.
- **EM limits.** sky130A has no EM table here. The open PDK publishes the
  guideline (rule x.4) but no numbers, so a current needs **EM limit per
  cut**. The table `EM_MA_PER_CUT` in `python/klayout_tools/pdk/sky130A.py` is
  where the foundry's values go.
- **Result line.** It shows the size and every cut array.

Checked by `tests/gen/test_via_stack.py`: li–met1, met1–met2, li–met5, a
4 x 1.5 um met1–met3 stack and a met2–met4 stack sized for 3 mA at
0.25 mA per cut are all clean in the KLayout deck and Magic DRC.

## METAL_MESH

Use **Metal mesh over selection** on a metal polygon to cut only where the metal-width rule calls for
slotting. The default `met1 plane` tries narrow, widely spaced slits first and verifies the width of the
remaining metal. A polygon within the layer's width limit stays solid. The tool keeps a rim around the
outline and preserves metal around vias and net labels. Choose **Automatic slotting** for a plane in
the PCell. Use `met1 plane 0.4 1.2` or **Slotted plane with fixed pitch** to set the web and pitch directly.

A non-metal outline can define a new plane or a via-connected strip grid. The report includes density over
the outline. Whether the layer meets foundry density limits depends on the surrounding layout and is checked
in the tapeout density windows.

| Parameter | Meaning |
|---|---|
| Outline | any box or Manhattan polygon (or convert a drawn shape: Edit > Selection > Convert To PCell) |
| First metal pattern | automatic slotting, a fixed-pitch slotted plane, horizontal or vertical strips |
| Width, pitch | for a fixed-pitch plane, web width and pitch across the slits in µm. For strips, the gap (pitch − width) must meet the metal's spacing (its wide spacing for strips past the PDK's wide threshold) |
| Second metal | used for strip patterns only, with strips the other way; "none" for one layer. Not a neighbour of the first: pads on the metals in between carry the vias up |
| Offset | the first strip's distance from the outline's lower left corner |
| Slot strips wider than | 0 = no slots; otherwise a wider strip is drawn as parallel strips no wider than this, the wide spacing apart, so the mesh has no wide metal |
| Net | its label, on every layer of the mesh (LVS sees the mesh as that net's wire) |

- **Clipping.** Strips are clipped to the outline; what is left narrower than the metal's minimum width or
  smaller than its minimum area is dropped. Where the outline has a notch narrower than the metal's spacing,
  the metal keeps half that spacing from each side of it.
- **Vias.** At each crossing, the largest centred array of the PDK's fixed-size cuts with both metals'
  enclosures; gf180mcuD's larger spacing for arrays of 4 × 4 and more. A pad on a metal in between is grown to
  that metal's minimum area and merged with pads closer than its spacing; when that still breaks its width,
  spacing or area, or comes too close to what is already on it, the mesh is refused: give coarser pitches.
- **Floating pieces.** A piece no via joins to the rest is dropped and counted in the result.
- **Density.** The result line gives each layer's density over the outline and says when it is above the
  PDK's maximum (sky130A 60 %, met5 76 %), which fill cannot lower.

In **klayout-tools > More tools > Generators > Metal mesh over selection (or edit selected mesh)**, select a
box or polygon in the current cell. A metal selection supplies the layer and keeps edge connections by default.
For a non-metal outline, the tool defaults to met1 and keeps clear of existing metal. Use
`met1 h 1 4, met2 v 1 4` for a via-connected strip grid. The tool replaces the selected shape with a
`MESH_<net>` cell in one undo step. Select the cell and run the same command to edit the cut pattern. The
settings and original outline, including any holes, are stored in the GDS.

Scripts can call `gen.metal_mesh.mesh(outline, layers, keepouts=...)` or
`workbench.generators.edit_mesh(view, instance, layers=...)`.

`tests/gen/test_metal_mesh.py` checks single-layer planes and multilayer strip grids with the PDK's
KLayout deck, Magic DRC, and net extraction. The GF180 standalone plane test excludes the chip-level
dummy active fill rule DCF.1a.

## VIA_WALL

A fence of stacked metal and vias along an outline, on a tap ring, tied to a quiet net: around a reference or a
comparator next to a switching stage, between the buck's switch node and its control. Lateral coupling on the
metals ends on a grounded conductor, and the tap ring at its base collects substrate current.

| Parameter | Meaning |
|---|---|
| Outline | any box or Manhattan polygon to fence (Convert To PCell works from a drawn shape) |
| Top metal | the wall goes up to here (default met4 on sky130A: met5's 1.6 µm rules make a coarse wall) |
| Tap ring at the base | p-tap, n-tap in n-well (with an optional deep n-well inside), or none |
| Bottom metal | where the wall starts without a tap; with one, it starts at the ring's metal (li on sky130A, Metal1 on gf180mcuD) |
| Wall width | 0 = the narrowest that holds every level's cuts (and the tap's contacts) |
| Clearance | from the outline to the wall |
| Rows of cuts | one, or two side by side for a denser fence |
| Openings | where a signal crosses: `met2 10 -5 11 2; ...` (metal, then the wire's box: left bottom right top, µm). That metal's ring is cut for the box plus its spacing, and the cuts just below and above it there; every other level stays closed |
| Net | its label on the bottom and top metals: LVS sees the wall as a wire of that net, which must be in the schematic |

The result line gives the width, the centre line's length, the cuts per level and, with openings, how much of
each opened level is still closed. Two rows are kept a grid step further apart than the cut spacing, because
Magic reads cuts by merging those at the minimum spacing.

**klayout-tools > More tools > Generators > Via wall around selection...** puts one around the selected box or
polygon (and removes it) or the selected instances' outline, on a p-tap, tied to the net asked for; edit it
later with Q.

Checked by `tests/gen/test_via_wall.py`: p-tap li–met4 around an L, n-tap with two rows to met3, openings on
met2 and met3, met2–met5 without a tap on sky130A, and a p-tap wall and a two-row wall with an opening on
gf180mcuD, all clean in the PDK's KLayout deck and Magic DRC and one net. Not measured yet: how much coupling it
removes (kpex between a victim and an aggressor with and without the wall), and the Route tool does not offer
an opening when a route would cross a wall.

## DECAP

One decoupling capacitor of the schematic, with all its `m` copies and its supply straps, as one block with two
pins. Draw the decap in the schematic as usual: a transistor with its gate on one supply and its source, drain and
body on the other, or a MIM capacitor, with `m` copies. The block holds exactly those devices, so LVS compares them
with the schematic as it is.

| Parameter | Meaning |
|---|---|
| Device | sky130A: the 1.8 V and 5 V transistors, `cap_mim_m3_1`, `cap_mim_m3_2`; gf180mcuD: the 3.3 V and 6 V transistors, `cap_mim_2p0fF` |
| W, L, Copies (m) | as in the schematic; a transistor's W over all its fingers |
| Rows | 0 = as many as bring the block closest to the next parameter |
| Width over height | the shape aimed at: 1 is square, 4 wide, 0.25 tall |
| Finger width | transistors: about this (0 = about 10 µm) |
| Strap width, Bus width | the metal; wider straps lower the metal's share of the series resistance, which is small |

- **Transistors.** LVS adds up the W of parallel transistors of one L, so the fingers are cut anew: the total W is
  kept exactly (in Magic's 10 nm steps), L as it is. Rows of Magic's multi-finger cell share their guard rings. The
  pins are `G` and `S` (source, drain and body), a comb on the second metal. Nothing is drawn above it, so a MIM
  block can go right over a transistor block.
- **MIM capacitors.** LVS compares each unit, so the units stay as the schematic has them and only their
  arrangement changes; the last row may be short. The bottom plates are one sheet (on gf180mcuD one per 10 000 µm²
  of capacitor, as the PDK asks). The pins are `P` (top plate) and `M`, on the metal above the capacitor.
- **Result line.** Rows, size and typical capacitance, e.g. *5 rows of 10 fingers, 10 x 4 um each, 44.5 x 56.7 um,
  15.8 pF (6.28 fF/um2)*.

In a linked layout, choose **decap** for the device in
[**Schematic > Device setup… > Device types**](schematic.md#device-setup-groups-and-power-cells); the import report
points there when it drew 20 or more separate copies. From a script:

```python
from klayout_tools.schematic.device_setup import Setup
setup = Setup(session, layout, cell, path)
setup.kinds["XCD"] = "decap"                    # setup.shapes["XCD"] = {"rows": 2} or {"aspect": 4}
setup.apply()
```

An update from the schematic draws the block again with the new W, L or m; the straps set on the block stay, and its
rows and shape unless Device setup has set them. A device the schematic no longer wires as a decap is reported, not
drawn.

What to choose, 2000 µm² of each (`decap.esr(layout, cell, block, pdk)` estimates the series resistance, without
the wires to the block):

| Device | W × L, m | Block | C | C per area | Series resistance |
|---|---|---|---|---|---|
| sky130A `nfet_01v8` | 5 × 4, 100 | 44 × 57 µm | 15.8 pF | 6.3 fF/µm² | 3.9 Ω (2.3 of it the channel) |
| sky130A `nfet_01v8` | 5 × 1, 400 | 53 × 57 µm | 16.3 pF | 5.4 fF/µm² | 1.6 Ω |
| sky130A `nfet_g5v0d10v5` | 5 × 4, 100 | 45 × 59 µm | 6.0 pF | 2.3 fF/µm² | 3.4 Ω |
| sky130A `cap_mim_m3_1` | 20 × 20, 5 | 44 × 67 µm | 4.1 pF | 1.4 fF/µm² | 0.17 Ω |
| gf180mcuD `nfet_03v3` | 5 × 4, 100 | 47 × 57 µm | 8.1 pF | 3.0 fF/µm² | 2.9 Ω |
| gf180mcuD `nfet_06v0` | 5 × 4, 100 | 48 × 59 µm | 4.4 pF | 1.6 fF/µm² | 2.6 Ω |
| gf180mcuD `cap_mim_2p0fF` | 20 × 20, 5 | 45 × 68 µm | 4.1 pF | 1.3 fF/µm² | 0.21 Ω |

- **L trades density for series resistance:** the channel's share falls with about the square of L.
- **A transistor needs its channel on.** The capacitance is the one at the full supply. At 0.9 V the sky130A
  `pfet_01v8` and `pfet_01v8_hvt` have less than half of it left; the nFETs and `pfet_01v8_lvt` keep over 90 %.

Limits: whether the capacitance is enough, and gate leakage, are not reported. gf180mcuD's 5 V transistors are left
out because Magic draws them at L 0.7 or 0.55 µm at most; use the 6 V ones.

Checked by `tests/power/test_decap.py`: 15 blocks on sky130A and 10 on gf180mcuD clean in the PDK's KLayout deck and
in Magic DRC (gf180mcuD's chip-level dummy active rule DCF.1a aside), nine of them and a MIM block over a transistor
block on each PDK matching in the KLayout deck and netgen, the capacitance within 2 % of ngspice, and an import with
an update from the schematic.

### Filling an empty area

**Schematic > Fill area with decaps…** goes the other way round: you have room left in a layout linked to an xschem
sheet, and want decaps there without drawing them first. It fills the room with DECAP blocks and adds the same devices
to the schematic, so simulation, the check and LVS all see them.

1. Draw a ruler across the area (its two ends are the corners), or select something in a room. Without either the
   dialog starts with the cell's outline; the window and every room are in the list too.
2. Open the dialog. It looks for space at once and shows the blocks it would add, as a list and as green boxes in the
   layout: size, place, capacitance and the schematic device. Supply and ground start as the nets most pFETs and nFETs
   have their bodies on. It looks again after every change.
3. Press **Add to schematic and layout**. Nothing is written before that.

| Field | Meaning |
|---|---|
| Capacitor | the devices of the table above that the [layout's limits](live-drc.md#layout-limits) allow. A MIM block only needs its two metals free, so it can go over devices |
| L, Largest unit | transistors: the gate length (4 µm); a longer one stores more per area and answers slower. MIM: the largest side of one capacitor (20 µm) |
| Extra spacing | kept free round each block for wires, on top of the spacing rules (1 µm) |
| Capacitance | stop when there is this much; empty: as much as fits |
| Largest side, Blocks at most | an area larger than 100 µm gets several blocks; each is one device of the schematic |

**What happens to the schematic.** The new symbols go in rows below everything drawn, under a title, each pin with a
net label; the rest of the file stays as it is, byte for byte. Before the file is written, xschem netlists a copy, and
the result must be the old devices, nets and ports plus exactly the new devices, or nothing is written. A copy of the
sheet as it was is kept in the layout's `.kt` folder (the message gives its path). A running xschem that shows the sheet
reloads it. If it has unsaved changes there, shows a block inside the sheet, or has the sheet in a tab that is not in
front, the dialog says so and writes nothing.

**Afterwards.** The blocks' pins are not wired: flight lines show what to connect. Save the layout, as its link holds
which devices are drawn as blocks. Undo takes the blocks out of the layout only; to take one out for good, delete its
symbol in xschem, **Update from schematic**, and delete its block. To fill an area again after it changed, do the same
and open the dialog again.

It needs the sheet itself: a layout linked to a netlist is linked to its `.sch` with **Update from schematic**, and a
sheet edited since the last update has to be updated from first. From a script:

```python
from klayout_tools.power.fill import Fill
fill = Fill(session, layout, cell, path)
blocks = fill.plan(db.DBox(0, 0, 200, 120), "nfet_01v8", target=50)     # only looks; pF
report = fill.apply(blocks, "VDD", "VSS")                               # report["added"], report["backup"]
```

Checked by `tests/power/test_fill.py` and `tests/schematic/test_sheet.py`: cells of random devices, capacitors and wires
filled without any extra spacing have no new finding in the KLayout deck or Magic on either PDK (gf180mcuD's DCF.1a
aside), a filled cell matches its own sheet in the KLayout deck and netgen, the OTA and a hierarchical sheet on both
PDKs stay in step with their layouts, and the cases above where nothing may be written.

## gf180mcuD

`gf180mcu_tools` has the same two PCells:

- **Rules.** They are in the shared table `python/klayout_tools/pdk/gf180mcuD.py`: COMP 0.22/0.28,
  Contact 0.22 at 0.25 with 0.07 COMP enclosure, Nplus/Pplus 0.16 around
  COMP, n-well 0.12 around an n-tap and at least 0.86 wide, Metal1-5 and
  Via1-4.
- **No li.** The ring's contacts land on Metal1 directly, so the ring
  always has Metal1.
- **Via stacks.** They span met1 to met5 (gf180mcuD has five metals).

`tests/gen/test_gf180.py` runs every case through the PDK's
`gf180mcu.drc` (decks=all,-density, variant D) and Magic's gf180mcuD
DRC: p-tap, n-tap and L-shaped rings, and met1-met2, met1-met4, met1-met5 and a
3 x 1.2 um met1-met3 stack are clean in both. A negative control (a
0.1 um Metal1 wire) fails M1.1 in both, which shows the deck runs.
