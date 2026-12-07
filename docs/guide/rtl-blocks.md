# RTL blocks

An RTL block is a box in the analog layout that LibreLane fills with synthesized logic. The analog layout owns
the rectangle and the interface pins; LibreLane synthesizes a Verilog module, places and routes it inside exactly
that box, and the verified GDS comes back as a block cell that flight lines, the Route tool and LVS treat like any
other block. The default library is `sky130_fd_sc_hd` on sky130A. The design and the remaining work are in
[design/rtl.md](../design/rtl.md).

## In KLayout

Use the sky130A PDK with Yosys, LibreLane, and the `sky130_fd_sc_hd` standard-cell library. Open or create the analog layout and
import [rtl_box.sch](../../designs/rtl_box/sky130A/rtl_box.sch) with **klayout-tools > Import schematic…**.
The example contains one RTL room. Find the commands below under **klayout-tools > More tools > RTL block**.
Picking the room in the Layout sidebar's **Rooms** tab shows the same commands in its **RTL block** folder. To mark a symbol of your own, set `type=primitive` and
`spice_primitive=true`. In the symbol format name the pins with xschem's `@@pin` syntax, and supply their
matching RTL names as `rtl_ports`. Here is the relevant part of the bundled symbol:

```text
format="@name @@clk @@thermometer_in[14:0] @@code[3:0] @symname verilog=@verilog_file rtl_ports=@rtl_ports"
template="name=x1 verilog_file=thermometer.v rtl_ports=clk,thermometer_in[14:0],code[3:0]"
```

The symbol name identifies the RTL module. `verilog_file` is absolute or relative to the imported schematic.
The comma-separated `rtl_ports` order maps positional nets to port bits. SDL checks the expanded names and net
count against the ports Yosys reads. The supplies are required pins of the symbol: `VPWR` and `VGND` at the end of
`rtl_ports`, wired in the schematic like any port, so the flight lines and both LVS engines check them. An RTL
symbol without them is refused at import. The import report warns when the block's `VPWR` net also feeds analog
devices: the digital supply should be a net of its own (a shared ground is fine). Without supply pins LibreLane
draws the block's power; with them (step 3, **Supply pins VPWR, VGND on the power straps…**) the supplies come in
through the box edge, on the straps, where analog routing can reach them.

1. Choose **Resize RTL room…**, then click and drag an edge or corner. Release to apply the previewed
   outline on the manufacturing grid, or set its four edges in **RTL block settings…**.
   Use **Select room** to move the room and its anchor together. The settings dialog also selects the
   library, timing, core margins, and power grid.
2. Optionally run **Estimate RTL fit and preview PDN…** before placing pins. The run panel reports mapped
   utilization and reserve, and the layout displays the core and nominal power grid. **Preview generated
   RTL PDN…** runs through PDN generation for an OpenROAD overlay. **Suggest RTL size…** previews a relative
   floorplan, which **Apply RTL size suggestion…** can apply.
3. Use **Place RTL pins…** to choose a port or an ordered group such as `thermometer_in[14:0],clk`. Use the
   opposite range for reverse order, and specify spacing in tracks. Hover for a preview, then click the edge.
   Left and right pins use met3, and top and bottom pins use met2. Choose a placed pin or group again to move it.
   To move a placed bus straight across the room, choose **Flip _bus_ to opposite edge** in the same picker.
   For part of a bus or a mixed group, choose **Flip placed ports or range to opposite edge…** and enter
   the names, for example `code[3:1],clk`. **Rotate _bus_ clockwise / counter-clockwise to the next edge** (and
   **Rotate placed ports or range to the next edge…**) moves a placed group round the corner instead (RTL-2): the
   order reads the same way round the room, the first pin keeps its share of the edge's length, the others keep
   their spacing in tracks, the layer becomes the new side's, and the group moves in from the corner where it
   would not fit. **Spread ports evenly along an edge…** puts ports whose position doesn't matter evenly over an
   edge's free tracks, clear of the pins already there, in the order given. **Save a named pin group…** keeps an
   ordered set of ports with the room (in the sidecar, saved with the design); the group then appears in the
   picker to place, flip and rotate as one, and its name can be typed where ports are asked for when spreading.
   A bus split over two edges is two ranges, each placed on its own edge. To bring the supplies in through the edge (RTL-6), choose
   **Supply pins VPWR, VGND on the power straps…**: the room's straps are shown as the power grid set-up has them,
   and VPWR and VGND follow the cursor onto the strap pair nearest it, at the nearest edge (met4 on the top and
   bottom; met5 on the sides, with multilayer straps). Click to place both in one undo step. Each pin is its
   strap's width, twice that deep; hardening extends the straps to the edge (`PDN_EXTEND_TO: boundary`), so each
   pin sits on its strap. In a layout with an RTL block, the router, the Route tool (key `4`), Route all, the flight lines
   and Unroute also use met4, so a wire reaches a supply pin or strap on the top or bottom edge; a pin on met5 (a
   side edge) needs a met4 landing drawn by hand. **Check RTL pins** reports a supply pin off its strap after the grid settings
   change (place them again), and the size search and **Shrink** move them with the straps. A core ring stops the
   straps inside the room, so supply pins are refused with it. **Remove supply pins** gives the supplies back to
   LibreLane. All selected pins must be on tracks on one edge. Each pin
   keeps its position along the edge, preserving bit order and spacing. A clearance conflict blocks
   the whole move. **Undo** restores the group in one step. Harden again to apply an edited plan to a hardened block.
   The pin geometry and labels travel with the layout and are usable by SDL connectivity and routing before the
   first hardening run.
4. After a resize or a change of cell library, use **Check RTL pins…** to review ready, unplaced, off-edge and
   off-track pins. Choose the affected edge, for example **Move the top edge's pins onto its tracks (4)**. Orange
   shows the current pin positions and green shows the proposal. **Apply** moves that edge's pins in one undo
   step: after a resize they keep their order and spacing; after a library change, whose track grid has another
   pitch, each pin goes to the nearest track of the new grid, in order and on a track of its own. The check verifies track alignment, fit and clearance to other
   pins. Pins on other edges and existing analog wiring stay in place. Select a flagged pin to re-place
   it individually. The check walks you through: after an edge is applied (or cancelled) it opens again at
   once, and after a flagged pin is placed with a click it opens again, until every pin is ready; close the
   list or press Esc in the pin tool to stop. Started by **Harden** or **Find verified RTL size**, it offers to
   go on (**Harden now**) once the last pin is fixed. On an older pin plan, batch repair is available once SDL identifies the original
   edge, either during pin placement or before resizing with the RTL tool.
5. Use **Harden RTL block…** to set the clock port, period, I/O delays in ns, and optional LibreLane
   settings. A delay is one value or `min:max`. **Output load** (pF) and **Input slew** (ns) apply to every data
   port; **Port timing overrides** take one line per port, bit or bus, such as
   `code[3:0] output_delay=1:3 load=0.02` or `clk slew=0.05` (keys `input_delay`, `output_delay`, `load`,
   `slew`; later lines win). **Expert P&R SDC file** and **Expert signoff SDC file** replace the generated SDC
   for that stage; each must create the clock on the clock port, and the run keeps a copy. **Preview SDC** shows
   the effective constraints. Pin preflight runs before LibreLane starts. A failed run opens an error dialog that says what went wrong in
   plain words and what to do, with LibreLane's own message and the log under **Show Details**: for example
   "The logic does not fit: it needs 122% of the room's core area" (make the room bigger), cells that cannot be
   placed legally, a cell or the power straps that do not fit, too many pins for the edges, routing congestion,
   setup or hold violations, DRC or LVS errors, a Verilog error. When no candidate of **Find verified RTL size**
   passes, the dialog lists each size with its reason. **RTL hardening status** shows progress,
   the active step, initial utilization, and **View log**. When the original cell is active, KLayout
   checks the GDS boundary, signal pin geometry and labels, power labels, routing, DRC, and LVS before
   replacing the macro. The existing macro stays in place while you edit its proposed room and pins.
   Recheck analog connectivity after replacement. **RTL run history…** lists the room's runs, newest first:
   hardening, estimates, PDN previews and size-search candidates, each with its outcome, headline metrics and
   folder. With two or more runs it compares the last two, or two you number: changed settings, box and pins,
   then area, utilization, slack, wire length and the DRC, LVS and power-grid counts side by side. Runs are
   kept in the layout's work folder (`<layout>.kt/rtl_*`); delete a folder to drop it from the history.
6. After changing the RTL port list, update the schematic symbol and use **Update from schematic (ECO)…**.
   Unchanged pin plans stay in place. Place any new pins and harden again. Saving the layout writes the link
   beside it.

After placing pins, **Find verified RTL size…** can try up to five candidate sizes, from smallest to largest.
The search keeps its runs separate and stops at the first candidate that passes timing, geometry and signoff.
Applying the suggestion edits the proposed rectangle and pins. Harden that plan to replace the current macro.

**Where the hardened block lives.** An accepted run's block is kept as its own file next to the layout,
`<layout>.blocks/<module>.gds` (versioned with the design), and placed in the room as a library cell of that
file: the layout refers to it, and the link stores the block and the run folder relative to the layout. When the
layout opens, the block's library is registered and the cell binds to it. The saved GDS still carries a copy of
the block's shapes, so DRC, LVS and the tapeout GDS read it anywhere, even without the block file. Previews,
estimates, size searches and runs stay in the work folder (`<layout>.kt/`, not versioned) and touch the layout
only when a run is accepted. The library is named after the file's content, so a block file changed elsewhere is
not bound silently: accept or re-harden to take it. An unsaved layout gets the block copied in, as before.
Older layouts with a copied-in block are converted by `python3 tools/rtl/externalize_blocks.py <layout.gds>`.

**Set up RTL power grid…** is the simple way to the power grid: pick vertical straps, straps both ways or a core
ring and straps, then the strap width, pair spacing, pitch and first-strap offset (both directions share them),
the ring's width, spacing and offset, and the core margins (in placement sites and rows). The room is drawn as
you change them: its outline, the core area (green), the straps and ring (amber met4, orange met5) and the pins
(blue met2, red met3), with warnings in plain words (no strap fits in the core, the ring runs past the room,
straps crossing pins). **PDK defaults** puts the PDK's values back; **Save** keeps only what differs from them,
as the room's LibreLane settings. The drawing is nominal (as the PDN preview); **Preview generated RTL PDN…**
shows what OpenROAD makes of it.

**Open hardened block in OpenROAD** opens the room's accepted run in the OpenROAD GUI (its final database), to
inspect placement, routing, the power grid or timing; it is a separate window, nothing comes back.

**Shrink hardened RTL room…** starts from a hardened room and tries smaller ones (percentages of each side,
default 60, 70, 80, 90), each a full LibreLane run, smallest first. The pins move inwards along their edges:
**proportionally** (their positions scaled with the side), or **packed** at the minimum track pitch around
their old centre, closer together than placed (the block's internal routing changes more). Pins stay on the
track grid, in order, a track apart at least. The smallest size that passes is offered with **Apply**: the room is
resized, the pin plan moved and that run's verified block imported (no second harden). Port labels that Label
ports put at a moved pin are labelled again on their net; the analog wires to the moved pins are left open:
**Route all** reconnects them. On the buck's PWM controller, 50 → 45 µm with proportional pins passes, and the
top is clean in both DRC decks and LVS in both engines after Route all (`tests/rtl/test_shrink.py`, run with
`KT_LIBRELANE=1`). Re-hardening a hardened room keeps the module's cell name, so top-level black-box LVS finds
it.

This workflow supports rectangular, unrotated rooms, one clock, fixed signal and supply pins, and LibreLane-generated
power geometry. The mixed-signal reference exercises top-level black-box LVS in both engines. Supply pins placed
by the tool harden clean on the top and bottom edges: DRC in three engines, LVS and the power grid
(`tests/rtl/test_supply_pins.py`, the LibreLane run with `KT_LIBRELANE=1`); the sides (met5) are not yet run
through LibreLane. Pin groups that follow a mirrored room, and a picker that stays open with multiple selections (RTL-2), are
on the [roadmap](../ROADMAP.md).

Live DRC keeps analog layout out of the box. A marker **RTL box keep-out: met2** (or li to met4) is a piece of
layout inside the box, drawn metal or a pin marker, that touches none of the block's pins on that layer. Wires
landing on a pin and straps on the block's supply pins pass; touching the hardened block's other metal does not.
The planned pins are metal, so live DRC's width and space checks see them against nearby analog shapes.

Your own wires and port markers stay where you drew them when pins move: the tools move the pin plan and, after
hardening, the block, never your layout. A wire or port marker left at a pin's old position is flagged. After you
place or move pins, or accept a hardened block, the status bar says how many such pieces the room has.

## Compare standard-cell libraries

**Compare RTL library fit…** runs synthesis and floorplanning for each available SKY130A or GF180MCU-D standard-cell
library on the same room outline, with the same RTL and timing constraints. No pins are needed. It reports
mapped cell area, usable core area, initial utilization (cell area divided by core area), placement site, and
the library's default timing corner. Libraries with missing views and failed estimates appear alongside the
results, with missing files or the run log listed below. **RTL run status** shows the active library and lets
you cancel the comparison. The comparison uses a copy of the room's settings. Choose a library in
**RTL block settings…** before placing pins.

The comparison lists all seven [SkyWater libraries](https://skywater-pdk.readthedocs.io/en/main/contents/libraries/foundry-provided.html).
For a Ciel-managed PDK, add the optional views to the active `sky130A` revision with:

```sh
sky130_revision=$(ciel output --pdk-root "$PDK_ROOT" --pdk-family sky130)
ciel fetch --pdk-root "$PDK_ROOT" --pdk-family sky130 \
  -l sky130_fd_sc_hdll -l sky130_fd_sc_hs -l sky130_fd_sc_hvl \
  -l sky130_fd_sc_ls -l sky130_fd_sc_ms -l sky130_fd_sc_lp "$sky130_revision"
```

If the comparison reports missing `.lib.gz` files and the corresponding `.lib` files are present, the installed
LibreLane Tcl config expects compressed timing views. Use `gzip -n -k PATH.lib` for each missing copy.
The Ciel revision `1689ac3f2dc763876eaf967227c7dfe831b031ae` ships LP physical views and fast and slow timing
corners. LP still needs a LibreLane library config, track grid, and a supported default timing corner.

The 77 × 75 µm encoder passed fixed-pin hardening with HD, HDLL, HS, LS and MS. HVL completed floorplanning
and had Magic signoff errors in the full flow. Check the library's supply against the surrounding analog
power domain and place pins on its track grid. [Measured library results](../design/rtl.md#standard-cell-comparison-across-pdks)

Use the headless comparison for SKY130A, GF180MCU-D or IHP SG13G2. The default room is 77 × 75 µm,
with a 20 ns clock period and 2 ns input and output delays. Pass `--size WIDTH HEIGHT` or `--help` to change
the settings. The comparison stops after floorplanning. Fixed-pin hardening and GDS import are available on SKY130A.

```sh
python3 tools/rtl/compare_libraries.py ihp-sg13g2 \
  designs/rtl_box/sky130A/thermometer.v thermometer "$(mktemp -d)"
```

## Headless workflow

With KLayout's Python module, LibreLane, OpenROAD and the installed sky130A PDK, from the repository root:

```sh
demo="$(mktemp -d)"
python3 tools/rtl/digital_box.py "$demo"
librelane --manual-pdk --pdk-root "$PDK_ROOT" --pdk sky130A --scl sky130_fd_sc_hd \
  --run-tag demo "$demo/config.json"

RTL_TEMPLATE="$demo/thermometer.def" \
RTL_TECH_LEF="$PDK_ROOT/sky130A/libs.ref/sky130_fd_sc_hd/techlef/sky130_fd_sc_hd__nom.tlef" \
  openroad -no_init -exit -db "$demo/runs/demo/final/odb/thermometer.odb" tools/rtl/check_digital_pins.tcl
```

Use the same OpenROAD build as LibreLane to read its database. In IIC-OSIC-TOOLS that executable is
`openroad-librelane`. Run in separate directories with `--off-track` to offset the signal pins by 0.10 µm
along their edges, `--uncapped` for PDK-default signal routing layers, or `--power ring` for a met4/met5
PDN ring. `--power edge` draws the supply pins on the bottom edge; it hardens with strict pin matching.
For another installed SKY130 library, give `digital_box.py --library LIBRARY` and use the same library in the
LibreLane command and technology LEF path. The demo snaps the signal pins to the selected library's tracks.

To export an existing layout in Python with `python/` on the module path, use
`rtl.digital.room_geometry(layout, top, table, path, directions)`. It reads an existing SDL room (from the
layout's overlay, loaded with the schematic link),
and matches port labels in that room to rectangles on the corresponding PDK pin layers. Supply a mapping from
port name (one entry per bus bit) to `INPUT`, `OUTPUT` or `INOUT`. Pass the returned box and pins to
`rtl.digital.write_inputs`, with the module name, Verilog sources, `table.grid`, clock, period, I/O delays
and supply names. Timing values are in ns. Export to a dedicated run directory. The exporter checks that
pins are on the manufacturing grid, touch the room edge from inside, and are separate on each metal layer.
The DEF and `DIE_AREA` share an origin at the room's lower-left corner, so a hardened cell returned at
(0, 0) can be placed there. LibreLane checks that the exported pin set matches the RTL.

To estimate utilization before placement, stop the flow with `--to OpenROAD.Floorplan` and pass the
`state_out.json` files from `Yosys.Synthesis` and `OpenROAD.Floorplan` to
`rtl.digital.initial_utilization`. The result is synthesized cell area divided by the actual core area,
before physical cells and timing repairs consume space.

The measured runs behind these defaults are in [design/rtl.md](../design/rtl.md#sky130a-results).
