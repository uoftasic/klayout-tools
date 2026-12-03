# RTL blocks: design

Roadmap: **RTL-1** to **RTL-12**, milestone **M5**; investigations **S-4** to **S-9** and **S-16**.
Status: the sky130A workflow is implemented and documented in [guide/rtl-blocks.md](../guide/rtl-blocks.md).
This file keeps the design reasoning, the measurements and the remaining design work. It merges the former
digital-box plan and RTL box UI plan.

Decided Nov 29, 2026: RTL blocks are a full workstream (mixed-signal designs need them), and a box's supplies are
explicit pins on its xschem symbol (RTL-1).
Open decisions: none; the open questions are the roadmap's investigations S-4 to S-9 and S-16.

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

Built on `sdl`'s rooms and blocks kept as cells ([schematic.md](../guide/schematic.md)). Items 1 to 5 are
implemented on sky130A; what remains is marked with its roadmap item.

1. **The box** is a room for an instance of a Verilog module: in the schematic, a symbol (or a subcircuit)
   whose model is a Verilog file (see "From an xschem RTL block to the box"). On import it gets a room like any block instance, which can be moved and resized like
   a box. The room and its pin plan are kept in the sidecar (PLT-5), not in the GDS.
2. **Pins:** a pin tool that places a pin only on the box's edge, on a layer allowed for I/O, snapped to the
   box's tracks, at the PDK's pin width and length, named from the module's ports (a list to pick from; missing
   or misspelled ports are shown, as the strict template check would fail on them). Power pins likewise, if the
   power comes in through the edge (RTL-1, RTL-6).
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

LibreLane places the PDK's standard cells and checks the resulting block. Live DRC covers the box's edge (RTL-5,
done Nov 30, 2026): the planned pins are real metal in the anchor cell, so the width and space checks and the PDK
deck already see them against the surrounding layout, and `rtl.edge.keepout` adds the box itself. On li to met4 it
flags every connected piece of layout from outside the block that lies inside the box (drawn metal and pin markers)
and touches none of the block's pins on that layer: the planned pins, and after hardening the block's pin shapes.
A wire landing on a pin, or a strap on the block's supply pin, passes (LVS judges it). Touching the block's other
metal is not a connection: that is how a wire or port marker left at a pin's old position shows up once the pins
moved and the block was hardened again (the tools never move the user's layout; the status bar counts such pieces
after pins are placed or moved and after a hardened block is accepted). The workbench adds the check to tier 0 through `verify.engine.EXTRA_CHECKS`, because it needs
the real hierarchy rather than the flat clip. On the mixed-signal example it flags the met3 wire that runs 5.8 µm
into the box to tap the block's VGND rail; an edge supply pin (RTL-1) is the way to connect it now.

## From an xschem RTL block to the box

The entry point is the schematic, the way a Virtuoso user starts from a symbol with a digital view. The designer
draws an xschem symbol for the RTL block, connects it to the analog circuit, and points it at a Verilog file. The
`sdl` importer then does for it what it does for other instances, with a third kind:

| Instance kind | Source | In the layout |
|---|---|---|
| `device` | A PDK primitive with a map entry | A PCell, terminals from geometry |
| `block` | A subcircuit of our own with a layout | A cell, pins from its port labels |
| `digital` | A symbol whose model is a Verilog file | A room (the box), pins on its edge, filled by LibreLane |

What xschem gives us (from its manual, symbol property syntax and netlisting pages) and what the importer does today:

- **The importer reads xschem's SPICE netlist.** SDL runs xschem with `lvs_netlist 1` and `top_is_subckt 1`
  and recognizes instance lines marked with `verilog=`. It uses Yosys to read the elaborated HDL ports and
  validates the symbol's ordered `rtl_ports` list against them.
- **`spice_ignore` is the wrong tool.** It removes the instance from the netlist, so its connections would vanish
  and the box would have no flight lines. (`spice_ignore=short` shorts all pins together, also wrong.)
- **Symbol marking.** Set `type=primitive` and `spice_primitive=true`. The symbol's format emits an instance
  line with explicit nodes, module name, `verilog=` and `rtl_ports=`. The powered example adds
  schematic-only `VPWR` and `VGND` ports to map the generated power straps onto top-level nets.
  [Powered symbol](../../designs/rtl_box/sky130A/thermometer_powered.sym)
- **Reuse xschem's own Verilog properties where they exist.** `verilog_sym_def` with an `` `include `` of a `.v`
  file is xschem's mechanism for Verilog co-simulation; a symbol that already carries it can point at the same file,
  so one symbol serves both xschem's Verilog netlist and the box. The importer may read the file name from there as
  a fallback. `verilog_extra` / `verilog_extra_dir` (port directions, default inout) are not used for the box:
  directions come from the module.
- **Ports from the module, pins from the ports.** The module declaration gives names, directions and widths. A bus
  `q[3:0]` becomes four pins `q[0]`…`q[3]`. The symbol's own pins are checked against it (a missing or extra pin is
  reported, as the strict template check would fail anyway). Direction feeds the SDC and the pin's I/O type. The
  xschem trial expanded a symbol pin named `code[3:0]` into four positional net names, in descending order.
  The netlist carries the connected net names without the corresponding symbol port names. The symbol's
  `rtl_ports` mapping defines the order, and the importer validates the expanded names against the RTL.
- **No flattening.** A digital instance is never expanded to devices. In the netlist it is a call with no
  `.subckt`, which the importer and both LVS engines treat as a black box at the top.
- **Supplies (decided Nov 29, 2026; RTL-1).** The supplies are explicit pins on the RTL symbol, wired in the
  schematic and listed in `rtl_ports` like any port, so SDL, the flight lines and both LVS engines see them as
  ordinary nets, and a block can have several supply domains. Done (RTL-1, Nov 30, 2026): they are required
  (`rtl.blocks.SUPPLIES`, `VPWR`/`VGND` on sky130A, the only PDK the RTL flow runs on so far) and an import
  report warns when the digital supply also feeds analog devices (`rtl.blocks.shared_supplies`). Considered and rejected: hidden pins through xschem's `extra` and
  `verilog_extra`, and supplies added by the tool from the room settings; both hide a connection that LVS has
  to check.
- **ECO.** A changed symbol or Verilog port list is reported like a block whose ports changed; pins already placed
  keep their positions when their ports are unchanged, and ports that disappeared or appeared are listed.

### Defining the pins

The pins are the main hand-drawn part, so the tool needs more than "place a pin on the edge". Implemented:
placing from the port list, placing and reversing a group at a pitch, moving a pin or group, and the checks
(pin preflight with edge repair), and flipping placed pins straight across to the opposite edge.
Rotating a group to an adjacent edge, persistent named groups and spreading are built (RTL-2, Dec 2, 2026);
splitting is placing two ranges. Groups that follow a mirrored box are what is left.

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
   *As built:* the tool spaces them itself and plans them as exact pins (`rtl.spread_pins`). With a DEF template
   set, LibreLane skips its own pin placement (`OpenROAD.IOPlacement` and `Odb.CustomIOPlacement`, table above),
   so ports left to `IO_PIN_ORDER_CFG` next to template pins would not be placed at all; exact pins also show and
   route before the first run.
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
  supply should be its own net, apart from the comparators' or references' analog supply. Straps and a ring
  work with strict signal-pin matching, and so do edge supply pins: the DEF template lists them as `USE SIGNAL`
  with `FP_TEMPLATE_COPY_POWER_PINS`, which gets past a LibreLane matching bug (answered below; upstream
  finding 36).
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

The [sky130A mixed-signal example](../../designs/README.md) connects a CMOS input stage to the encoder, routes the
shared ground and extends a generated digital power strap to an external landing. Both DRC decks check the
full GDS. Both LVS engines extract the full layout, then compare the encoder by its 22 named interface pins
using the [top-level LVS reference](../../designs/rtl_box/sky130A/mixed_top_lvs.spice).

## Where to cut (flash ADC example)

A slice is ladder tap → preamp → comparator latch → bubble-correction gate → encoder. Up to the latch, matching,
kickback and sampling-clock skew matter, so it is drawn by hand or generated as an array of identical slices, with
the latch's flip-flop and the bubble-correction gate as standard cells placed at the slice pitch. After a
register stage the signals are plain digital with relaxed timing: that part (encoder, error correction, output
logic) is the box, with its inputs on the edge facing the slices, one pin per slice output at the slice pitch.

The mixed-signal reference top (RTL-12, milestone M5) is the power stage with a small digital controller: the buck
stage driven by a PWM and dead-time block, both kept as cells, signed off at the top in both DRC decks and both LVS
engines ([designs/README.md](../../designs/README.md)). A flash ADC on this pattern is still a good second example.

## Controls

The "First version" column is implemented. The "Later" column is RTL-2 (pins), RTL-3 (timing), RTL-7
(libraries), RTL-4 (floorplan) and RTL-8 (run history).

| Control | First version | Later |
|---|---|---|
| Port placement | Dropdown with name, direction and placed status. Offer bus groups, individual bits and ordered ranges. Flip placed groups to the opposite edge. Pin preflight can move an affected edge's placed pins with a preview and undo. | Persistent named groups, a picker that stays open and advances, multiple selections, rotation to adjacent edges and splitting. |
| Timing | Scalar input clock selector, period in ns, input delay and output delay. Preserve the existing default values for the demo. Validate the clock against the RTL directions and reject a nonpositive period. | Per-port and per-bus overrides, separate min/max delays, output load, input drive or slew, and separate expert P&R and signoff SDC files. |
| Standard-cell library | Dropdown of installed libraries, with unavailable choices listed. Defaults to `sky130_fd_sc_hd`. Compare mapped area and utilization on the same room with each installed library. | Additional verified PDK/library pairs. |
| Floorplan | Core margins in rows/sites or explicit dimensions, PDN preset and adjustable parameters, and a suggested reserve for repair/clock-tree cells. | User-drawn placement exclusion regions, layer-specific routing obstructions and validated buffer placement reserves. |
| Run status | Nonmodal panel with the current stage, progress bar, elapsed time, utilization when available, and **View log**. Keep the latest result visible after completion. | Per-stage history and comparison between runs for the same room. |

The "Later" timing controls are done (RTL-3, Nov 30, 2026): `rtl.digital._constraints` takes min:max delays,
a default load and slew, and per-port or per-bus override lines (`parse_port_timing`), and rejects a key that
does not fit the port's direction, a delay on the clock or a pattern that matches nothing. `sdc_files` copies
expert P&R and signoff SDC files into the run folder; each must create the clock on the clock port.
Checked on the encoder box (LibreLane in IIC-OSIC-TOOLS 2026.11) with input delays 1:2 (0.5:3 on the top
seven bits), output delays 1:4, loads 0.01 and 0.05 pF and slews 0.05 to 0.4 ns: OpenSTA read every command,
setup slack went from +16.76 to +14.50 ns, hold slack was +0.32 ns, and routing, both DRCs and LVS were clean
with no slew or capacitance violations.

Use a typed timing model to generate the SDC and the matching `CLOCK_PORT` and `CLOCK_PERIOD` values
from the same fields. Initial input delays apply to data inputs and output delays to data outputs,
including bus bits, with the existing inout handling. A zero delay is valid and should be shown as
an explicit value. Provide an SDC preview. If advanced overrides are enabled, show the effective
values and prevent them from overriding the fixed outline or pin template. Clock-tree timing, setup
and hold results belong in the run summary, alongside the flow's physical verification results.

## Library selection and floorplanning preview

Use LibreLane's resolved PDK/library settings, including the placement site from the technology LEF,
I/O layers and routing track offsets and pitches from `FP_TRACKS_INFO`. Resolve those in a helper
running under LibreLane's Python environment rather than parsing arbitrary Tcl in the KLayout process.
Check that the library can load its tech LEF, cell LEFs, timing libraries, mapping files and stream-out
views. A library directory or a `config.tcl` alone is insufficient. Show the nominal timing corner
and supply domain so a designer can check compatibility with the analog interface. Pass the selected
library as `--scl` for both the estimate and hardening. When it changes, recheck the pin layer and
track grid and mark the current estimates stale. Preserve any existing pin positions that remain valid.

Draw the preview with temporary KLayout markers that follow the room. Include a short legend and toggles
for the following layers of information.

- **Die and core.** Show the drawn outline, placement core, rows/sites and the edge margin on each side.
  Default margins come from the selected floorplan. Use `CORE_AREA` for explicit margins, with
  `DIE_AREA` remaining the drawn rectangle. Show where a row or site snaps away from the requested edge.
- **Power grid.** Start with the supported vertical straps and a multilayer ring preset. Show strap
  pairs and their layer, width, separation, pitch, and offset. For rings, draw widths, offsets, and
  clearances on both axes. A signal routing cap does not cap the PDN, so show the highest metal used
  by each. Report when a ring, stripe pair, or requested margin cannot fit, or when a planned signal
  pin intersects same-layer power in the preview.
- **Buffer space (RTL-4).** Show discretionary usable area reserved in the estimate for buffers, clock-tree
  cells, and placement growth. Use a separate margin overlay for clearance or a user-drawn keepout.
  LibreLane normally inserts buffers where timing and fanout require them. A hard placement obstruction
  removes sites, including for buffers. A soft placement obstruction is a candidate for keeping an area
  free during initial placement. Verify which later stages can use that area before exposing it as a
  buffer reservation. Keep this experimental option separate from a simple area allowance.

The first preview can draw nominal geometry from resolved settings. Label it **Estimated** and show
which layers are included. Add **Preview generated PDN** later as a partial Classic run through
`OpenROAD.GeneratePDN`, then read the actual OpenDB shape coordinates. Compare that result with
the nominal preview to check offsets, clipping, margins and via connections. The preview should
update when parameters change. Partial runs can be done on demand and cached.

## Sizing strategy

Implemented: the mapped-area estimate, the nominal and generated PDN previews, the relative size suggestion
and the bounded verified-size search.

### Estimate the rectangle the user drew

Run mapped Yosys synthesis via Classic through `--to Yosys.Synthesis`. This estimator needs the HDL,
library, synthesis settings and timing inputs. It can run before ports are placed using a compatible
clock/netlist constraint setup. Read `design__instance__area` in µm². Use the selected library's
site size, actual complete rows, core margins, hard obstructions and any supported placement padding
to estimate usable area. For an exact core with rows reported by OpenROAD, run through
`--to OpenROAD.Floorplan` and read the reported core bounds and area. A partial estimate should have
its own run directory and may use a template-free configuration.

Show mapped area, geometric die and core areas, estimated usable site area, and mapped utilization.
Report the assumed reserve separately. Give an actionable result such as required additional core
area, a pin group that cannot fit its edge, or a PDN preset that needs wider margins. A mapped area
larger than the available sites is a clear failure under the current mapping. Utilization below
100% alone leaves uncertainty from tap/endcap cells, buffering, clock trees, pin access and routing.
Keep published utilization recommendations adjustable and calibrate them on real runs. A whole
metal stripe's footprint should only be subtracted from placement area if it also removes sites.

Cache the mapped estimate by HDL and included dependencies, top module, LibreLane/PDK/library
revision, and synthesis-affecting settings. Recompute the geometric calculation after each resize
or margin change. Invalidate or recompute a cached estimate when an input cannot be verified.
An area estimate can appear quickly during room editing after the initial background synthesis.

### Suggest a size before placing ports

Offer **Suggest size** using mapped area and a selectable target utilization. Start from the current
aspect ratio or a user-selected ratio. Convert the implied core size to complete rows/sites, include
margins and PDN fit, and check available pin tracks. Draw the proposed outline over the layout and
show the dimensions. Applying it is an explicit, undoable edit. With fixed pins, flag any that need
moving before application.

LibreLane also supports a relative floorplan using `FP_SIZING=relative`, `FP_CORE_UTIL` and
`FP_ASPECT_RATIO`. Offer this as a way to produce a candidate outline in a separate partial run.
The aspect ratio applies to the core. Hardening still exports the accepted outline using
`FP_SIZING=absolute`, `DIE_AREA` and the strict DEF template. Keep the size suggestion's target
utilization separate from `PL_TARGET_DENSITY_PCT`, which tunes placement inside the chosen core.

### Find the smallest tested candidate

Treat this as a later, bounded exploration. Try a small set of candidate sizes at specified aspect
ratios, with a user-set run budget and search limits. Reject candidates that cannot fit the core,
pins, or power geometry, and progressively evaluate placement, routing, timing and verification.
Use Classic for final pass/fail. Retain the smallest **verified candidate tested** and show its
criteria, results, and effect on the drawn outline. Placement and route success can change
non-monotonically as rows, pin tracks and strap positions change. LibreLane's built-in Optimizing
flow is useful prior art for synthesis exploration and placement trials. Its installed step list
ends at global placement, so a result needs a full Classic verification run.

## Run lifecycle

Implemented. Run history and comparison (RTL-8, Nov 30, 2026): each run's folder holds `kt_run.json` with its
room, purpose, settings, box and pins and, once it ends, its outcome; `rtl.history` lists a room's runs with
LibreLane's headline metrics and compares two.

Use the existing background subprocess and per-run directory. Replace transient status messages
with a persistent panel backed by per-job state. Start with major milestones from the actual step
IDs (synthesis, floorplan and PDN, placement and CTS, routing, signoff, import). Advance based on
completed stages and label the current step. Show indeterminate progress when a step has no
observable completion count. A later structured event wrapper can make this independent of log
format. The progress fraction should describe completed work items rather than predict elapsed time.

Store the settings and pin/geometry snapshot used by each run. If the layout changes mid-run, keep
the previous cell and label the result stale when relevant inputs differ. Preserve partial logs on
failure or cancellation. A cancel action should terminate the process group so OpenROAD and Magic do
not keep running in the background. Closing the panel should leave a job running. Stage the candidate
GDS, check the boundary and fixed pins, then perform in-place replacement in one layout transaction.
Display the signoff summary and any skipped checks.

## Measurements

### sky130A results

LibreLane v3.1.0.dev6, Classic flow, `sky130_fd_sc_hd`, 77 × 75 µm die, 20 ns clock and 2 ns I/O
delays. The encoder uses 560.54 µm² of synthesized cells. All four completed runs preserved the die area
and all 20 pin rectangles, including the layer of each pin, in the final OpenDB database. Detailed
routing, Magic DRC, KLayout DRC and netgen LVS all reported zero errors on the hardened encoder.
SDL's existing block terminal finder found all 22 labels over conductor geometry in the final GDS.

| Pins and power | Max signal routing layer | Core area (µm²) | Initial utilization | Worst setup slack (ns) |
|---|---|---:|---:|---:|
| On-track, met4 straps | met4 | 3399.51 | 16.49% | +16.760 |
| Off-track, met4 straps | met4 | 3399.51 | 16.49% | +16.764 |
| On-track, met4/met5 ring | met4 | 2275.93 | 24.63% | +16.760 |
| On-track, met4 straps | PDK default (met5) | 3399.51 | 16.49% | +16.760 |

The encoder's signals stayed at met4 or below even with the PDK-default limit. The ring required
`PDN_MULTILAYER: true` and wider core margins, and used met5 for power with a met4 signal routing limit.
In strict edge-power mode, `Odb.ApplyDEFTemplate` failed on VPWR and VGND.
The tested version excludes supply pins from the template pin set even when it includes them in the
design pin set. Straps and ring use the supply geometry generated by OpenROAD and keep strict matching
for signals. In a separate edge-power experiment with LibreLane's
`--override-config FP_TEMPLATE_MATCH_MODE=permissive`, the met4 supply pads intersected the PDN straps.
The run finished with zero power-grid, DRC and LVS errors, and the OpenDB comparison matched all 22
template pins. This comparison checks for missing, extra or moved signal pins after the run. Tool-generated
configs keep strict matching.

**Supply pins through the edge, answered (Nov 30, 2026, LibreLane in IIC-OSIC-TOOLS 2026.11).** The strict failure is LibreLane's:
`relocate_pins` drops `USE POWER`/`USE GROUND` pins from the template's pin set but keeps them in the design's
when power pins are copied (upstream finding 36). With the supplies written as `USE SIGNAL` in the template,
strict matching passes, the template step places them where they are drawn, and the final DEF has them as the
design's special POWER and GROUND pins (VPWR at 13.52 um and VGND at 16.82 um on the bottom edge, met4, as
drawn). The `--power edge` box finished with zero routing, Magic and KLayout DRC errors, zero LVS errors, zero
power-grid violations and no disconnected pins (setup slack +16.76 ns). `rtl.digital` writes templates this way.

### Local exploration

The installed LibreLane v3.1.0.dev6 exposes `--scl`, `--to`, relative sizing and explicit core bounds.
The existing 77 × 75 µm sky130A HD encoder with straps completed signoff. It mapped to 560.54 µm² of
cells and had a 3,399.51 µm² core at 16.49% initial utilization. In a separate HD relative floorplan
at a 45% target and square core aspect ratio, OpenROAD reported a 46.335 × 57.055 µm die and a
1,141.09 µm² core, or about 49.1% mapped utilization after floorplanning. This partial run stopped at
floorplan. It provides a sizing candidate whose pin capacity, PDN fit, routing and signoff remain to
be tested. In a full encoder run with HVL tracks, placement and routing finished, but Magic stream-out
rejected GDS `NODE` records in two unused HVL cells. A diagnostic run resumed signoff using a scratch copy
with only those records removed. KLayout DRC and netgen LVS passed, while Magic reported 223 `hvi.5`
spacing markers. HVL remains experimental for hardening.

The implemented generated-PDN preview read 62 power rectangles from the demo's OpenDB checkpoint.
A 92% linear-size candidate (70.84 × 69 µm) met the template pin and boundary checks with zero routing,
Magic DRC, KLayout DRC and netgen LVS errors. Worst setup slack was +16.782 ns and hold slack was
+0.325 ns in this run. That verifies one smaller candidate for this pin plan.

### Standard-cell comparison across PDKs

All measurements use the same encoder, a 77 × 75 µm die, a 20 ns clock and 2 ns I/O delays with
LibreLane v3.1.0.dev6. Initial utilization is synthesized cell area divided by the available core area.

| PDK | Library | Nominal corner voltage | Cell area (µm²) | Core area (µm²) | Utilization |
|---|---|---:|---:|---:|---:|
| SKY130A | HD | 1.8 V | 560.54 | 3,399.51 | 16.5% |
| SKY130A | HDLL | 1.8 V | 773.24 | 3,399.51 | 22.7% |
| SKY130A | HS | 1.8 V | 733.67 | 3,043.35 | 24.1% |
| SKY130A | LS | 1.8 V | 752.85 | 3,043.35 | 24.7% |
| SKY130A | MS | 1.8 V | 736.86 | 3,043.35 | 24.2% |
| SKY130A | HVL | 3.3 V | 1,334.31 | 2,656.90 | 50.2% |
| GF180MCU-D | `gf180mcu_as_sc_mcu7t3v3` | 3.3 V | 1,727.62 | 2,728.63 | 63.3% |
| GF180MCU-D | `gf180mcu_fd_sc_mcu7t5v0` | 5.0 V | 1,898.85 | 2,728.63 | 69.6% |
| GF180MCU-D | `gf180mcu_fd_sc_mcu9t5v0` | 5.0 V | 2,314.37 | 1,913.59 | 120.9% |
| IHP SG13G2 | `sg13g2_stdcell` | 1.2 V | 1,302.74 | 2,714.34 | 48.0% |
| IHP SG13G2 | `sg13g2_stdcell_hv` | 3.3 V | 3,735.65 | 932.20 | 400.7% |

HDLL, HS, LS and MS also completed fixed-pin hardening with the shipped PDK views. The GDS and OpenDB
matched the die and all 20 signal pins. Detailed routing, Magic DRC, KLayout DRC, netgen LVS and
power-grid verification reported zero errors. Worst setup slack across these runs was +16.44 ns and
worst hold slack was +0.21 ns. HD remains the default. HVL passed the fit estimate and still has the
Magic signoff issues above. The LP package contains fast and slow timing views and lacks a LibreLane config,
track grid and default timing view for the installed SKY130 PDK.

The GF180 and IHP runs stopped after floorplanning. For this room, the GF180 7-track 3.3 V library and
IHP's 1.2 V library leave the most core area relative to the synthesized cells on their respective PDKs.
The GF180 OSU 9-track and 12-track 3.3 V packages ship a nominal technology LEF only. The base GF180
config tries to load min and max tech LEFs before the per-library config can select its nominal-only corner.
