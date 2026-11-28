# Plan: digital boxes, synthesized logic filled in by LibreLane

Status: **plan only** (Nov 27, 2026), explored but nothing built. It changes roadmap Phase 9 step 2 ("top-level
assembly"): instead of hardening a digital block on its own and fitting the analog layout around it, the analog
layout decides where the digital block goes and where its pins are.

## The idea

In the analog layout, draw a box where some logic should go and place its pins on the box's edges. LibreLane
synthesizes a Verilog module and places and routes it inside exactly that box, with the pins where they were drawn.
The result comes back into the box as a cell, and the analog side connects to it like to any block.

```
KLayout: box + pins on its edges ──► DEF template (DIEAREA + PINS) + config.json
LibreLane: Verilog ──► synthesis, floorplan, PDN, placement, CTS, routing inside the box
KLayout: hardened GDS placed into the box ──► a block cell; flight lines, routing, DRC/LVS as for any block
```

It suits blocks where digital is mixed into analog: a flash ADC's encoder and output registers below its
comparator array, a SAR ADC's control logic beside its capacitor DAC, a power stage's dead-time and protection
logic beside the drivers. The analog-sensitive parts (comparator latches, the sampling clock tree, bubble
correction pitch-matched to the slices) stay hand-drawn or generated. The box gets what is plain digital after a
register stage. See "Where to cut" below.

## What LibreLane already does (checked in its source, librelane 3.0.17)

| Need | LibreLane | Notes |
|---|---|---|
| Pins at given places | `Odb.ApplyDEFTemplate` with `FP_DEF_TEMPLATE` | Copies each non-power pin's layer, rectangles and placement status from the template. `OpenROAD.IOPlacement` and `Odb.CustomIOPlacement` skip themselves when a template is set |
| Pin set must match the Verilog | `FP_TEMPLATE_MATCH_MODE`: `strict` (default) or `permissive` | Strict fails on any pin in one and not the other, which is a free check of the drawing against the module's ports |
| Power pins from the drawing | `FP_TEMPLATE_COPY_POWER_PINS` (default false) | Otherwise power and ground pins in the template are ignored |
| The box's size and place | `FP_SIZING: absolute` + `DIE_AREA` (+ `CORE_AREA` if the margins should be set exactly) | **The template does not set the die area**, despite the step's docstring: it only warns if the template's `DIEAREA` differs from the design's ("Pin placement may be incorrect"). The config must give the same `DIE_AREA` |
| Core margins | `BOTTOM/TOP_MARGIN_MULT` (default 4 rows), `LEFT/RIGHT_MARGIN_MULT` (default 12 sites) | Or `CORE_AREA` directly |
| Non-rectangular areas | `FP_OBSTRUCTIONS` (no sites there), `PL_SOFT_OBSTRUCTIONS` | An L-shaped box is a rectangle with an obstruction in one corner |
| Pins by side and order instead of exact positions | `IO_PIN_ORDER_CFG` (was `FP_PIN_ORDER_CFG`) | A looser alternative: the tool spaces them |
| Power grid for a macro | `PDN_MULTILAYER: false` (only the lower PDN layer, "useful when hardening a macro"), `PDN_CORE_RING`, `PDN_*` pitches and widths | `VDD_NETS` / `GND_NETS` name the supplies |

In the Classic flow the template is applied after floorplan and PDN, before global placement
(`Floorplan → … → GeneratePDN → … → IOPlacement → CustomIOPlacement → ApplyDEFTemplate → GlobalPlacement`).

The pin check in `apply_def_template` only tests the **manufacturing grid**, not routing tracks. The template's
assumptions: pins are rectangles on metal layers (not vias), with unique names matching the template's net names.

## Trusting LibreLane for the flow

Genus is only the synthesizer in Cadence's chain; the physical side is Innovus. LibreLane covers both halves
(Yosys + ABC for synthesis, OpenROAD for floorplan, placement, CTS and routing, then Magic, KLayout and netgen for
signoff), and it is mature and widely taped out on sky130 and gf180mcu. So the box tool does not second-guess it:
it supplies what LibreLane cannot know (the box, the pins, the supplies, the constraints from the analog side),
runs the stock Classic flow, and reports what comes back.

| Stage | Cadence tool | LibreLane |
|---|---|---|
| Synthesis | Genus | `Yosys.Synthesis` (+ ABC) |
| Floorplan, pins, power, placement, CTS, routing | Innovus | OpenROAD steps, with `FP_DEF_TEMPLATE` and `DIE_AREA` for the drawn box and pins |
| Timing signoff | Tempus | OpenSTA |
| DRC, LVS | Pegasus / Calibre | Magic, KLayout, netgen |

Consequences for the tool:

- **Defaults stay defaults.** Synthesis strategy, placement density, CTS and repair steps are left alone. The
  tool exposes only a free-form field for extra LibreLane variables.
- **Constraints come from the analog side.** The SDC (clock period, port delays) and the supplies are the real
  inputs, as in "Power, timing and noise".
- **Fit is checked early.** The box is fixed first, so synthesis area against core area is shown as a utilization
  before placement, with a warning when it cannot fit.
- **Keep the box off the top metal.** Cap `RT_MAX_LAYER` (name to be checked) so the box does not use routing the
  analog side needs over it.
- **No live database, no MMMC.** LibreLane runs steps to a folder; a moved pin is a re-run from the floorplan
  ("Re-run"). Timing-critical datapaths are hand-built or generated, not boxed.
- **Virtuoso comparison.** It replaces the mixed-signal digital-block round trip (black box, pin file, Innovus,
  abstract back). The analog layout owns the floorplan and pins, and the digital tool never moves them. The OA
  round trip becomes a DEF out and a GDS back, with the sidecar recording Verilog, settings and run.

## Grid

The grid is the block's own, so it barely constrains the drawing:

- **Box size:** anything. OpenROAD fits whole rows and sites into the core; the rest (under one site or one row)
  stays empty. Snapping the size to the site (sky130 `hd`: 0.46 × 2.72 µm) only avoids that sliver.
- **Box position:** anywhere on the manufacturing grid (5 nm on sky130). Rows and tracks start from the block's
  own origin.
- **Pins:** the one place it matters. Pins should sit on the routing tracks of their layer, counted from the
  box's corner (pitch and offset from the PDK's tracks file, `FP_TRACKS_INFO`). Off-track pins usually still
  route, but that is where pin-access failures and DRC errors at the edge come from, and the template step does
  not check it. The pin tool snaps to these tracks.
- **Outside the box:** no grid. The analog side wires to the pins wherever they are.

## In KLayout

Built on `sdl`'s rooms and blocks kept as cells ([sdl.md](sdl.md)):

1. **The box** is a room for an instance of a Verilog module: in the schematic, a symbol (or a subcircuit)
   whose model is a Verilog file (see "From an xschem RTL block to the box"). On import it gets a room like any block instance, drawn on 255/20, which can be
   moved and resized like a box.
2. **Pins:** a pin tool that places a pin only on the box's edge, on a layer allowed for I/O, snapped to the
   box's tracks, at the PDK's pin width and length, named from the module's ports (a list to pick from; missing
   or misspelled ports are shown, as the strict template check would fail on them). Power pins likewise, if the
   power comes in through the edge.
3. **Harden:** writes `<module>.def` (`DIEAREA`, one `PINS` entry per pin with layer, rectangle and `PLACED`
   location; KLayout reads DEF but does not write it, so a small writer) and `config.json` (`DESIGN_NAME`,
   `VERILOG_FILES`, `CLOCK_PORT`, the SDC, `FP_SIZING: absolute`, `DIE_AREA` = the box, `FP_DEF_TEMPLATE`,
   `PDN_MULTILAYER: false`, supplies), runs LibreLane in the background, and shows its progress and its
   timing, DRC and LVS summaries.
4. **Back into the layout:** the hardened GDS becomes the module's cell, placed at the box's origin, so the room
   becomes a block kept as a cell (kind `block`, pins from its labels). Flight lines, the Route tool and Route all
   work on its pins.
5. **Re-run** after a pin moves, the box changes size or the Verilog changes, like an ECO: the cell is replaced
   in place, and wires to pins that moved show up as opens.

The PDK's standard cells are what LibreLane places. The box's contents are its business: our live DRC skips
inside it (it is checked by LibreLane), and only its edge and pins are checked against the surroundings.

## From an xschem RTL block to the box

The entry point is the schematic, the way a Virtuoso user starts from a symbol with a digital view. The designer
draws an xschem symbol for the RTL block, connects it to the analog circuit, and points it at a Verilog file. The
`sdl` importer then does for it what it does for other instances, with a third kind:

| Instance kind | Source | In the layout |
|---|---|---|
| `device` | A PDK primitive with a map entry | A PCell, terminals from geometry |
| `block` | A subcircuit of our own with a layout | A cell, pins from its port labels |
| `digital` (new) | A symbol whose model is a Verilog file | A room (the box), pins on its edge, filled by LibreLane |

What xschem gives us (from its manual, symbol property syntax and netlisting pages) and what the importer does today:

- **The importer reads xschem's SPICE netlist**, not the symbol: `sdl/xschem.py` runs xschem with `lvs_netlist 1` and
  `top_is_subckt 1` on the `.sch`. Any instance with no device-map entry is reported "not placed (no device map
  entry)". So today an RTL symbol is dropped with that message; it is not an error in the importer's logic but the
  `digital` kind does not exist yet.
- **`spice_ignore` is the wrong tool.** It removes the instance from the netlist, so its connections would vanish
  and the box would have no flight lines. (`spice_ignore=short` shorts all pins together, also wrong.)
- **Proposed marking.** A symbol with `type=primitive`, `spice_primitive=true` (the manual: only the format
  string is dumped, no `.subckt`) and a format that carries the Verilog file as a parameter, e.g.
  `format="@name @pinlist @symname verilog=@verilog_file"`, with `verilog_file` a symbol property. The netlist
  then has an ordinary instance line the importer already parses, plus the file name. The importer treats an
  instance with a `verilog=` parameter as kind `digital`. To be tested on a real symbol: that `@verilog_file`
  substitutes as expected, and that `type=primitive` leaves xschem's netlister silent.
- **Reuse xschem's own Verilog properties where they exist.** `verilog_sym_def` with an `` `include `` of a `.v`
  file is xschem's mechanism for Verilog co-simulation; a symbol that already carries it can point at the same file,
  so one symbol serves both xschem's Verilog netlist and the box. The importer may read the file name from there as
  a fallback. `verilog_extra` / `verilog_extra_dir` (port directions, default inout) are not used for the box:
  directions come from the module.
- **Ports from the module, pins from the ports.** The module declaration gives names, directions and widths. A bus
  `q[3:0]` becomes four pins `q[0]`…`q[3]`. The symbol's own pins are checked against it (a missing or extra pin is
  reported, as the strict template check would fail anyway). Direction feeds the SDC and the pin's I/O type. The
  manual's pages on symbols do not say whether a symbol pin can be a bus (`q[3:0]`) or how the netlist splits it
  (net labels and instance names are documented with `[3:0]`; pins are not). To be tested; if it fails, the symbol
  carries one pin per bit.
- **No flattening.** A digital instance is never expanded to devices. In the netlist it is a call with no
  `.subckt`, which the importer and both LVS engines treat as a black box at the top.
- **Supplies.** RTL symbols rarely show power pins. Two routes in xschem: hidden pins through `extra`
  (`extra="VPWR VGND"`, with `verilog_extra="VPWR VGND"` so the Verilog netlist is unaffected), or global nets.
  The tool adds the digital supply and ground from the PDK's names (`VPWR`/`VGND` on sky130) if the symbol has
  none, on their own nets apart from the analog supply. Whether xschem treats those names as global on its own is
  not stated in the manual; assume not.
- **ECO.** A changed symbol or Verilog port list is reported like a block whose ports changed; pins already placed
  keep their positions when their ports are unchanged, and ports that disappeared or appeared are listed.

### Defining the pins

The pins are the main hand-drawn part, so the tool needs more than "place a pin on the edge":

1. **Place from the port list.** A panel lists the module's ports with their direction and whether each is placed.
   Pick a port, click on a box edge, and the pin is put there, snapped to the edge's tracks, on a layer allowed for
   I/O on that side (horizontal layers on left and right, vertical on top and bottom, as the router would use).
2. **Place a group.** A multibit port (or any ordered selection of ports) is a **pin group**: one object that is
   placed, moved and flipped as a whole, and whose bits stay in index order.
   - *Place:* pick the port, click a start point on an edge, and the bits are laid along that edge at a pitch (a
     multiple of the track pitch, default one track, or the slice pitch for an array's outputs as in "Where to
     cut"), in index order from the start point. A preview shows the run before it is committed, and it is refused
     if it does not fit on the edge or runs past a corner.
   - *Flip along the edge (reverse):* the bit order is reversed, so `q[0]` and `q[3]` swap ends. This is what
     lines a bus up with the slices it connects to when the array is mirrored.
   - *Flip to another edge:* the group moves to the opposite edge (left to right, top to bottom) with its bit
     order kept relative to the outline's orientation, or to an adjacent edge by rotating, so the bit order
     reads the same way round the box (clockwise or counter-clockwise, as chosen). The layer changes to one
     allowed on the new side.
   - *Flip with the box:* when the box is mirrored or rotated (Copy room, a mirrored instance), its pin groups
     follow with their order, and the DEF template is written for the box in its own orientation.
   - *Edit:* drag the group along the edge, change the pitch or the start bit, or take one bit out of the group
     (it becomes a single pin, still named from its port). A group may be split over two edges by choosing the
     bit range for each part; the parts are shown as one group in the panel.
3. **Spread.** For ports where position does not matter, pick a side and the tool spaces them evenly. This
   writes `IO_PIN_ORDER_CFG` instead of exact positions, so LibreLane places them. Mixed use is allowed: exact for
   some, spread for the rest, which is the choice between `FP_DEF_TEMPLATE` and `IO_PIN_ORDER_CFG` per port.
4. **Move and check.** Dragging a pin along its edge keeps it on tracks. Live checks report ports with no pin, pins
   with no port, two pins closer than the PDK's spacing, a pin off the edge, and a pin on the wrong layer for its
   side. A moved pin is an edit to the box, so a re-run is needed (see "Re-run").
5. **Record.** The pins' name, layer, rectangle and side, and each group's port, start, pitch, direction along
   the edge and bit range, are stored in the sidecar next to the room, so a group can be edited or flipped later,
   not only its separate pins. The DEF
   template is written from them. The pins are drawn as shapes on the layout's pin layer with a label, so they are
   visible, routable and checked like other block pins before the box has ever been hardened.

Before the first run the box already behaves as a block: flight lines, the Route tool and Route all work to its
pins, so the analog side can be routed while the digital side is still being written. After the run, the same
pin names and positions come back from the hardened cell and are compared with the drawn ones; a mismatch is
reported, not accepted.

## Power, timing and noise

- **Power:** two ways in. Either pins on the edge (`FP_TEMPLATE_COPY_POWER_PINS`), straps that the analog side
  connects to, or a core ring around the box (`PDN_CORE_RING`) that the analog side straps to. The digital
  supply should be its own net, apart from the comparators' or references' analog supply. This is the part most
  likely to need a second try. Try it first.
- **Timing:** the SDC needs input and output delays that match what the analog side drives and receives, and the
  clock's source. Without them, LibreLane's timing results inside the box are meaningless. The tool writes a
  starting SDC from the pin directions and a clock period.
- **Keep-out:** a halo between the box and the analog layout, and a guard ring or deep n-well where the analog
  side is noise-sensitive. Both are drawn on the analog side, not by LibreLane.

## Verification

- **Inside the box:** LibreLane's own DRC (Magic and KLayout) and LVS (netgen against the powered Verilog).
- **At the top:** the box is a black box. KLayout LVS with `blank_circuit` for the module, netgen with the cell
  as a black box, and only its pins compared. A flat check is possible too: the powered netlist converted to
  SPICE plus the PDK's standard-cell CDL. It is slower but catches mistakes at the edge.
- **DRC at the edge:** the PDK deck over the whole top, since the halo and the pins' surroundings are where
  analog and digital meet.

## Where to cut (flash ADC example)

A slice is ladder tap → preamp → comparator latch → bubble-correction gate → encoder. Up to the latch, matching,
kickback and sampling-clock skew matter, so it is drawn by hand or generated as an array of identical slices, with
the latch's flip-flop and the bubble-correction gate as standard cells placed at the slice pitch. After a
register stage the signals are plain digital with relaxed timing: that part (encoder, error correction, output
logic) is the box, with its inputs on the edge facing the slices, one pin per slice output at the slice pitch.

## Steps

1. **By hand, no GUI:** a DEF template written by a script for a small module (a 15-to-4 thermometer encoder plus
   registers) in a box on sky130A. Run LibreLane with `FP_DEF_TEMPLATE` and `DIE_AREA`, check that the pins land
   exactly where the template put them, with and without pins on tracks, and with power through the edge versus
   a ring. This answers the open questions below.
   Also record, for the same module, synthesis area against core area, the worst setup slack, and a run with
   `RT_MAX_LAYER` capped one layer below the top, so the plan's utilization check and routing cap rest on numbers.
2. **DEF writer and config:** from a room and its pin shapes; the sidecar records the module, the Verilog file
   and the run's settings. Includes the starting SDC and the pre-placement utilization check (see "Trusting LibreLane for the flow").
3. **Harden from KLayout:** run, progress, results, the GDS placed into the box as a block cell.
4. **Pin tool:** edge-only, snapped to the box's tracks, names from the module's ports; port panel, group
   placement at a pitch, spread, live checks ("Defining the pins"). Together with the `digital` instance kind in
   the importer, so it starts from an xschem RTL symbol.
5. **Top-level checks:** black-box LVS in both engines, DRC over the edge.
6. **Reference design:** a small flash ADC (comparator array drawn, encoder in a box) or the mixed-signal top's
   controller (roadmap §1i), passing top-level DRC/LVS.

Exit: the reference design's box hardens from KLayout in one click, and the top is DRC-clean and LVS-matched in
both engines.

## Open questions

- Whether LibreLane's GDS carries pin labels that `sdl`'s block kind reads as is, or whether the tool labels the
  pins from the DEF/LEF after the run.
- Which power arrangement works first time for a small box: edge pins copied from the template, or a ring.
- Whether `ApplyDEFTemplate` + `DIE_AREA` keep pins at exactly the drawn coordinates through the whole flow (no
  later step moves them), including pins off the tracks.
- How small a box LibreLane handles well: margins (4 rows, 12 sites by default), tap cells and the PDN take a
  fixed share, so a box for a few dozen cells may need smaller margins or `CORE_AREA`.
- Whether the iic-osic-tools image that CI pins (2026.11) has LibreLane 3.x with these variables. Expected, but
  not checked.
- Which LibreLane step and variable names used above and in the plan exist under those names in 3.0.17
  (`RT_MAX_LAYER`, `--from` / `--to`); only the template, sizing and
  PDN rows were checked in the source.
- Whether synthesis area from Yosys's report predicts the placed utilization well enough to reject a box early,
  and at what threshold a box fails to route.
- Whether capping `RT_MAX_LAYER` is enough to keep the box from interfering with analog routing over it, or
  whether the box also needs an obstruction layer on the analog side.
- gf180mcuD: the same flow with its standard-cell library, after sky130A works.
