# Schematic-driven layout (`python/klayout_tools/schematic`)

Import an xschem schematic (`.sch`) or its netlist as Magic-backed PCells, keep the link to the schematic,
update the layout when the schematic changes, and report opens (with flight lines), shorts and floating terminals.
Hierarchical schematics, rooms and blocks kept as cells are covered below. sky130A and gf180mcuD; MOS devices,
poly resistors, MIM and MOM capacitors, diodes, BJTs and the PDK's standard cells ([Limits](#limits) lists them).

```python
import klayout.db as db, klayout_magic_pcells as kmp, klayout_tools.pdk
from klayout_tools.schematic import importer, check
kmp.register("sky130A")
ly = db.Layout(); top = ly.create_cell("ota5t")
report, sidecar = importer.import_file(ly, top, "designs/ota5t/sky130A/ota5t.spice", "sky130A")
ly.write("ota5t.gds"); importer.write_sidecar(sidecar, importer.sidecar_path("ota5t.gds"))
res = check.check(ly, top, sidecar, klayout_tools.pdk.get("sky130A"))
print(res.summary())          # 30 terminals on 8 nets: 8 open (22 flight lines), 0 short, 0 floating
check.to_rdb(res, "ota5t")    # open/short/floating categories with flight-line edges, for the marker browser
```

## Pieces

| Module | Does |
|---|---|
| `netlist.py` | Reads the top `.subckt` of an xschem netlist (LVS mode): ports, devices, parameters as written; `.param` values (global at file level, local inside a subcircuit, as xschem's parameter symbol writes them) are substituted, and `.include` files are followed relative to the including file; CDL netlists (Virtuoso, Calibre) read too |
| `xschem.py` | Netlists an xschem `.sch` in batch with the PDK's xschemrc, in LVS mode with `lvs_ignore 1`: an instance marked `lvs_ignore` (xschem-tools' stimulus sources, a testbench's supplies) is left out, as LVS leaves it out. Also reads the symbols' positions for **Use schematic positions** |
| `devmap.py` + `maps/<pdk>.json` | Netlist model → library and PCell, with **expressions** (`"w": "W / nf"`) and **units**: lengths are turned into um first (`W=4u`, or a bare `W=4` in the PDK's netlist scale, 1e-6 on sky130A). Maps are generated from klayout-magic-pcells' manifests by `tools/schematic/build_maps.py` |
| `importer.py` | Places new devices below existing geometry, in rows (p, n, other) or by xschem symbol position. Tags each instance with **user property 1 = `sdl:<name>`**, writes the sidecar `<layout>.kt.json` (schematic path and SHA-256, ports, per instance: model, PCell, parameters, net per terminal). On update: changed parameters are applied in place, new devices parked, removed ones reported and kept |
| `terminals.py` | MOS terminals from geometry: S/D strips = diffusion − poly touching a gate, numbered from the left/bottom, D on even strips (Magic's convention, checked against the sky130A labels); G = each poly shape over diffusion, probed on the channel; B = the cell's tap when it has one; a device wired the other way round has S on the even strips ([Source and drain swapped](#source-and-drain-swapped)). Drain-extended transistors: every strip beside a gate is a source, the bars in the drift wells are the drains |
| `template.py` | Reads and checks a cell template, draws its outline, pins and pads, and writes the matching xschem symbol ([Cell templates](#cell-templates)) |
| `source_drain.py` | Which transistors are wired with source and drain swapped, read from the wiring ([Source and drain swapped](#source-and-drain-swapped)) |
| `check.py` | `LayoutToNetlist` over the conductors and cuts in `klayout_tools.pdk` (`CONDUCTORS`, `CONNECT`, `TOUCH`; diffusion cut by poly), each terminal probed; open = a net in several clusters (MST flight lines), short = a cluster holding several nets, floating = on no conductor. Top-level texts naming a port, on a metal's label layer, are terminals too |

## Cell templates

A shared chip gives every cell the same outline, pins, power pads and limits. A template puts them in one YAML file, and
**klayout-tools > More tools > Schematic > New layout from template...** opens a new layout with them drawn. Mistakes
in the file (a pin outside the outline, metal under its minimum width or closer than its spacing) are listed together
before anything is opened.

```yaml
format: 1
name: example_analog_cell
pdk: sky130A
size: [80, 50]                 # um; the outline's lower left corner is (0, 0)

limits:                        # as Verify > Layout limits
  top_metal: met3              # met4 and met5 belong to the chip
  forbid: ["*cap_mim*"]

# at: the pin's centre along its edge, from the lower left corner; size: [along the edge, into the cell] (um)
pins:
  - {name: VINP,  edge: left,   at: 35, layer: met2, size: [1, 2], role: input}
  - {name: VINN,  edge: left,   at: 25, layer: met2, size: [1, 2], role: input}
  - {name: EN,    edge: left,   at: 10, layer: met2, size: [1, 2], role: enable}
  - {name: IBIAS, edge: bottom, at: 40, layer: met2, size: [1, 2], role: bias}
  - {name: VOUT,  edge: right,  at: 30, layer: met2, size: [1, 2], role: output}

# box: [left, bottom, right, top] (um)
power:
  - {name: VDD, layer: met3, box: [5, 45, 75, 48], role: supply}
  - {name: VSS, layer: met3, box: [5, 2, 75, 5],   role: ground}
```

| Key | Meaning |
|---|---|
| `format` | The version of this format, 1 |
| `name`, `pdk`, `size` | The cell's name, `sky130A` or `gf180mcuD`, and [width, height] in um from (0, 0) |
| `limits` | Optional: `top_metal` and `forbid`, set as the layout's [limits](live-drc.md#layout-limits). Pins and pads have to be within them |
| `pins` | On an `edge` (`left`, `right`, `bottom`, `top`); `role` is `input`, `enable`, `bias`, `output`, `inout` (the default) or `unused` |
| `matched_arrays` | Optional, `true` or `false` (the default): [the check](#check-a-cell-against-its-template) also wants each matched group in one CC_ARRAY |
| `testbench` | Optional: the voltages, currents and limits for [the cell's testbenches](simulation.md#testbenches-from-a-cell-template) |
| `power` | Pads anywhere inside the outline, for the chip's straps to land on; `role` is `supply` or `ground`. A net may have several |

The outline is drawn on the PDK's boundary layer (`prBoundary` on sky130A, `PR_bndry` on gf180mcuD). Every pin and pad
has its metal, pin shape and label, so once a schematic whose ports have the same names is imported into the cell,
flight lines run to them. **Import schematic...** places the devices below the outline; move them inside.

The xschem symbol `<name>.sym` is written next to the template with the same pins in the same order; an existing symbol
that differs is replaced only after asking. xschem's **Symbol > Make schematic from symbol** starts a schematic with
those ports. The limits are saved in the layout's sidecar with its first save. Without KLayout's window:

```sh
python3 -m klayout_tools.schematic.template cell.yaml                                   # check the file
python3 -m klayout_tools.schematic.template cell.yaml --gds cell.gds --sym cell.sym     # and write both
```

### Check a cell against its template

**klayout-tools > More tools > Verify > Check against template...** checks the open cell and lists what does not fit in
the marker browser. It takes the template the layout was started from, or the only one beside the layout file with this
cell's name, and asks for the file otherwise.

| Checked | What is reported |
|---|---|
| Name and outline | Another cell name; no outline, or one of another size or place |
| Inside | Each device or shape that reaches over the outline. The tools' own layers (rooms, labels) don't count |
| Limits | Metals above the template's `top_metal` and devices it forbids, even when the layout's own limits were changed |
| Pins and power pads | Missing metal, pin shape or label; not connected to a device (except pins with the role `unused`); connected to another pin; pads of one supply not connected to each other; metal, cuts or a MIM capacitor over a power pad |
| Matched devices | With `matched_arrays: true`: a matched group of the schematic's [constraint file](constraints.md) that is not in one placed CC_ARRAY |

It does not replace DRC and LVS. In a script, and in a signoff receipt, which then passes only when the cell fits:

```sh
python3 -m klayout_tools.verify.template cell.yaml cell.gds --rdb template.lyrdb          # exits 1 with findings
python3 -m klayout_tools.verify.receipt cell.gds my_cell cell.spice --template cell.yaml
```

## The routed 5T OTA

`designs/ota5t/layout.py <pdk>` imports the OTA with `importer`, sets Magic's options per PDK, places the devices
and routes every terminal on metal2/metal3 (see [designs/README.md](../../designs/README.md) for the sky130A /
gf180mcuD differences). Results, both PDKs (`tests/schematic/test_ota_layout.py`): `schematic.check` no open or short
(8 nets); KLayout DRC and Magic DRC clean; LVS **match** with the PDK's KLayout deck (`verify.klayout_lvs`) and
with Magic extraction + netgen ("Circuits match uniquely").

## ECO: a changed schematic on a routed layout

```python
report, new_sidecar = importer.eco(ly, top, old_sidecar, "ota5t_v2.spice", "sky130A")
res = check.check(ly, top, new_sidecar, klayout_tools.pdk.get("sky130A"))   # what the change broke
importer.write_sidecar(new_sidecar, importer.sidecar_path("ota5t.gds"))
```

Placement and routing stay. Matched instances keep their position and only get the changed parameters (straps
and other options set by hand survive); new devices are parked below the cell; removed ones are reported, never
deleted. The report adds `changed_params` ({instance: {param: (old, new)}}), `renamed` (nets whose terminals all
moved to one new name: the layout needs no change) and `rewired` ((instance, terminal, old net, new net)).

On the routed sky130A OTA (`tests/schematic/test_eco.py`): re-importing the same schematic changes nothing; renaming N1
is reported as a rename and the check stays clean; widening the input pair (W 4 → 6) resizes XM1/XM2 in place and
the check shows what that broke (their gate bars and rings moved: VINP, VINN and VSS open, old pads now on other
nets); moving XM2's source to VSS is reported as rewired and shows up as a TAIL/VSS short until rerouted; an
added device is parked below with its nets open; a removed one stays in the layout.

## Overrides: another cell for one device

`importer.plan`/`import_file`/`eco` take `overrides`, per netlist device, an entry that replaces the map's. The
LDO's pass device, drawn in the schematic as 8 parallel pfets (`W=50 nf=10 m=8`, so the sky130 models bin), goes
into the layout as one `PWR_FINGER` of W 400 um:

```python
{"XMP": {"library": "sky130_tools", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
         "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"},
         "fixed": {"device": "pfet_01v8", "bus_metals": "met2,met3"}}}
```

`params` are expressions over the netlist values as in the maps, `fixed` values are copied as they are, and an
entry without `count` gives one instance. Kind `labels` reads the terminals from the cell's own pin texts
(`PWR_FINGER` labels S, D, G, B). The overrides are stored in the sidecar, so an ECO applies them again: changing
the schematic's `m` from 8 to 10 changes the one PWR_FINGER's W from 400 to 500 um (`tests/schematic/test_overrides.py`).

Names must match the netlist's exactly, upper and lower case included. An override that names no device (a typing slip, or
a device the schematic renamed since) changes nothing, and the report says so: "device choices not used (no device of that
name in the schematic): xmp (did you mean XMP?)", `overrides_unused` in the report's dict.

An override whose cell has one pin where the schematic now has two nets (a decap rewired since, or a waffle whose body is
no longer on its source) is not drawn: the report names the device and both nets, and Device setup changes it back.

## Device setup: groups and power cells

**klayout-tools > More tools > Schematic > Device setup…** edits two things for the linked cell:

* **Pairs and groups.** One row per matched group (`XM1, XM2`, with a style: adjacent, interdigitated or
  common centroid) or set of symmetric pairs (`XM1=XM2, XM3=XM4`, with an axis). **Detect** adds the
  differential pairs and mirrors the netlist shows; **Add from selection** makes a group of the selected
  devices. OK writes them to the schematic's constraint file (`<design>.constraints.yaml`, next to it), which
  the import and **Place again** read: each group goes side by side in one row. Without a file the import uses
  the detected pairs. **Show in layout** selects the devices of the row you are on and zooms to them.
* **Device types.** Each device another cell can draw. A FET (sky130A): standard (the map's Magic MOS, its m copies),
  finger (one PWR_FINGER) or waffle (one HW_FET). A decoupling capacitor (both PDKs), which is a MIM capacitor or a
  FET with its source, drain and body on one net and its gate on another: standard, or decap (one
  [DECAP](generators.md#decap) with the m copies and their supply straps). A finger cell has three more columns: the length of a finger
  (empty: the schematic's W / nf), the rows of fingers on top of each other, and the width of a
  [met3/met4 grid](pwr-finger.md#long-fingers-rows-and-the-met3met4-grid) over them (0: none). **Suggest a shape** fills them in for
  the row you are on so that the cell is about square: fingers of 5 to 20 µm, as many rows as that takes, and a 2 µm
  grid once a whole finger is longer than 20 µm. It doesn't know where the pads are, so edit it to suit. For a
  decap it chooses the block, about square. A decap's columns are the finger length (empty: about 10 µm; a MIM
  capacitor has none), the rows, and the block's width over its height (W : H), which sets the rows when those are
  empty. Another shape changes the cell where it is. The last column shows what is drawn, a finger cell's size and a decap's size and capacitance included, and warns when the drawn
  W differs from the schematic's: a waffle draws whole squares, and KLayout's LVS compares W exactly. The waffle
  size and its W come from its diffusion and poly alone, so the column answers at once even for a 2000 µm switch;
  OK builds the full cell (about 30 s for 14 × 22 squares, under the "Working..." popup), stores
  the choice as an override and updates the layout; the device is replaced where it was, and a device changed
  back goes where it last was as that cell. Wires stay where they are.

After an import or update, the report names the devices just drawn as 20 or more separate copies that one such cell
could draw (`many_copies`).

`schematic.device_setup.Setup` is the same without the dialog.

**Schematic > Fill area with decaps…** fills an empty part of the layout with decoupling capacitors and adds them to the
xschem sheet: [Filling an empty area](generators.md#filling-an-empty-area). It is the one tool that writes to a
schematic.

**Schematic > Show device names** (a toggle) writes each linked device's schematic name (`x1/XM3`) on it, sized
to the device, and keeps it there as devices move. It is a marker, not a shape: nothing goes in the layout.

## In KLayout: the klayout-tools menu

The link (`<layout>.kt.json`) is written whenever the layout is saved; an import into a layout with no file yet keeps it in the session until the first save.

`pymacros/klayout_tools.lym` installs the menu (`python/klayout_tools/schematic/ui.py`; the steps themselves are `schematic.session`, which runs
headless):

| Item | What it does |
|---|---|
| Import schematic... | Places new devices and links the layout to the schematic. Choose **Park in rows**, **Use schematic positions** (an xschem `.sch`, flat or hierarchical) or **Place by connectivity** (any source: devices that share nets end up close, starting from the symbol positions of a `.sch`). Already-linked instances keep their placement. The PDK comes from the layout's technology (`sky130A`, `gf180mcu`), else `$PDK`. [Placement details](../design/placement.md#modes) |
| Check connectivity (Ctrl+Alt+K) | Yellow flight lines join routing metal on disconnected pieces, each with its net's name at its middle (the same size on screen at any zoom). An orange box marks a terminal probe used when the piece has no routing access candidate. Red outlines bound the terminals involved in each short, and magenta boxes mark floating terminals. A guard ring whose metal reaches no schematic net is a *floating guard ring* (dashed magenta outline; see [generators.md](generators.md#guard_ring)). Results appear in the SDL connectivity marker browser and the sidebar's Issues tab. Devices drawn with other parameters than the schematic's (a W changed in the PCell dialog) are listed too, under "parameter", as a warning that leaves "clean" alone; Update from schematic puts them back. |
| Locate open | Outlines each separately connected piece of an open net in a colour of its own and zooms to the net, so a net split into many pieces shows which metal belongs where; the message lists each piece's terminals. With several open nets it asks which; also in the sidebar's Verify folder (`schematic.debug.open_pieces`) |
| Locate short | Where a short is: walks the shorted net's shapes (as drawn, joined where they touch and through cuts) from a terminal of one net to a terminal of the other, outlines the shortest way in light blue and zooms to it. The bridge is on that path. With several shorts it asks which; also in the sidebar's Verify folder (`schematic.debug.short_path`, `tests/route/test_nets.py`) |
| Live connectivity | Refreshes right after an edit made in KLayout or with a tool of this package; a 150 ms poll finds the others. For cells wider or taller than 2 mm, live checks run up to a budget of 2,000 shapes and instances counted through the hierarchy. Use Check connectivity for a larger manual check. |
| Update from schematic (ECO)... | Re-imports a changed netlist (by default the linked one) onto the placed layout and shows what changed. A linked `.sch` is netlisted again first; "Check connectivity" says when the schematic changed since the last import or update. Wires that no longer fit a changed device: [Reconnect changed devices](routing.md#reconnect-changed-devices). |
| Show connectivity | On by default. Off hides the flight lines, short and floating markers; the check and Live connectivity keep running (the marker browser and status bar still report). On again draws the last result. Clear flight lines only clears them until the next check |
| Clear flight lines | |
| Show selection in xschem | The selected device (or a matched array's first device), or the net of the selected wire, selected and zoomed to (a device) or highlighted (a net) in a running xschem. xschem listens when the xschem-tools add-on is hooked into its xschemrc (on `127.0.0.1` only), or when the xschemrc sets `set xschem_listen_port 2021` (xschem's own server, on every interface; the PDKs' xschemrc have the line commented out). `$KT_XSCHEM_PORT` picks another port ([contract](../contracts/xschem/messages.md#transport)). A device inside a block instance shows as the block instance on the top schematic (`schematic.xprobe`, `tests/schematic/test_xprobe.py`). |
| Follow xschem selection | On by default (checkable). The other direction: what you select in xschem is shown in the layout. A device (`M1` is the layout's `XM1`, with every copy of an `m > 1` device and the matched array holding it) is selected and zoomed to; a net label or pin, or a net highlighted in xschem (`k`, which is also how to follow a wire's net: xschem gives a selected wire no net name), has its metal outlined. KLayout asks xschem a few times a second while it answers (every 3 s while it doesn't), only for a layout with a schematic link, and holds off while a tool other than Select is in use; what Show selection in xschem sent isn't shown back. Same set-up as above: the xschem-tools add-on, or `set xschem_listen_port 2021`, in the xschemrc (`schematic.xfollow`, `tests/schematic/test_xfollow.py`, `tests/gui/test_xfollow_gui.py`). |
| Make matched array from selection, Make matched arrays from constraints, Split matched array | Two or more imported transistors (a pair, a mirror) replaced by one routed common-centroid CC_ARRAY that the check, router and LVS take as one device; from the selection, or each `common_centroid` group of the constraint file; split back. More tools > Matched arrays, and the sidebar: see [centroid.md](centroid.md#in-a-schematic-driven-layout-matched-arrays). |
| Route all flight lines (Ctrl+Alt+R), Label ports; the Route tool in the toolbar | Wiring by hand (the wire follows the cursor) and routing flight lines: see [routing.md](routing.md). |

### From xschem: Show in layout and Push to layout

With the xschem-tools add-on loaded in xschem, its **Layout**
menu reaches this KLayout directly. klayout-tools listens on `127.0.0.1`, port `$KT_LAYOUT_PORT` (2023 when
unset), from when it loads until KLayout exits; if the port is taken, the status bar and KLayout's log say so once
and nothing listens. Messages are handled between GUI events, so a long step in KLayout delays the answer.

* **Show selection in layout** selects and zooms to the devices of the instances selected in xschem, with the
  same name rules as Follow xschem selection. A flattened block instance selects every device inside it. The
  status bar lists what was not found in the layout.
* **Push to layout** runs Update from schematic on the layout linked to that `.sch`, without the file dialog, as
  one undo step; the report and Check connectivity follow as from the menu.

The layout is the active view's cell when it is linked to that schematic, else the one open layout linked to it.
A layout imported from a netlist (`ota5t.spice`) also answers for the `.sch` of the same name next to it
(`ota5t.sch`), and Push to layout then updates it from that `.sch`, which links it to the `.sch` from then on. The
protocol is in the [xschem contract](../contracts/xschem/messages.md#2-xschem--klayout);
`tests/schematic/test_listener.py` covers it headless, `tests/gui/test_sdl_gui.py` on the routed OTA.

The **Layout sidebar** header compares the linked source with the last import or update. It shows
**Schematic changed** when the file differs and **Source unavailable** when the saved source cannot be read.
In **Verify**, choose **All**, **Connectivity**, or **DRC**, then select a result to zoom to its location.

Use **More tools → Rooms → Generate shared well and taps…** for a selection of core MOS devices or a room
with one polarity and one body net. The group replaces the individual body taps with one contacted ring and
exposes it to Route all. Choices **with shared taps** also try compatible groups on import. [Shared wells and taps](../design/layout-features.md#2-wells-implants-and-taps-for-a-group)

`tests/schematic/test_session.py` covers the steps headless, and `tests/gui/test_sdl_gui.py` runs the menu in KLayout
under Xvfb: on the routed OTA the check is clean; after every metal3 track is cut, five nets are open and flight
lines are drawn; a Ctrl+click with the Route tool routes one of them, undo takes it back, a wire drawn by hand closes
a cut, Route all closes them all.

## Why not JKU's importer as it is

[prior-art-sdl.md](../archive/prior-art-sdl.md) picked JKU's NetlistImport as the base. Trying it on these PDKs showed three
blockers, which `sdl` avoids:

1. **Its parameter mapping can only copy a value or set a constant.** Magic's MOS `w` is the width *per finger*
   while xschem's `W` is the total, so every multi-finger device would come out nf times too wide.
2. **No unit handling.** gf180mcuD netlists write `W=4u`, which arrives as 4e-6 where `gf180mcu_magic` expects um.
3. **Its links are string-keyed properties, which GDS drops** (checked: OASIS keeps them, GDS keeps only
   integer keys). `sdl` uses integer key 1 plus the sidecar, so a GDS round trip keeps the link.

It also only reads maps from its own installation folder. The device maps here could be exported to its format
once it supports expressions; that would be the contribution to propose.

## Hierarchical schematics

A schematic built from your own blocks (symbols with their own schematics) is flattened at import
(`netlist.flatten`): xschem's LVS netlist has the top first and every block's subcircuit after it, and the top is
the subcircuit nothing instantiates.

| | |
|---|---|
| Device names | the instance path: `x2/XM1`, nested `x3/x1/XM1`; an instance with `m=2` gives `x3#1/...`, `x3#2/...` |
| Nets | a block's port nets are the parent's (`x2`'s `out` is `Y`); its other nets get the path (`x2/n1`); node `0` and `.GLOBAL` nets stay global |
| Parameters | per instance: the block's `.subckt` defaults, overridden by the instance's values; expressions over them (`W=WN`, `{WN*2}`, `'WP/2'`, passed down any depth) are substituted keeping units (`WN=1u` stays SI) |
| Errors | a block instantiating itself, or an instance with the wrong number of nodes, stops the import; a model that is neither mapped nor a subcircuit of the file is reported unmapped with its path |
| Placement | new devices are parked in one group per top-level block instance, side by side |
| Link | the sidecar's `hierarchy` maps each instance path to its block |
| ECO | a block instance renamed in the schematic (`x2` → `x7`, same devices and parameters) keeps its placement: its devices' links are renamed first, and the report says so |
| Blocks | an instance of a block that already has a layout cell is placed as that cell (below) |

**Try it.** In a layout with the matching PDK, choose **klayout-tools > Import schematic...**
and open the inverter chain's [sky130A top.sch](../../designs/hier_inv/sky130A/top.sch) or
[gf180mcuD top.sch](../../designs/hier_inv/gf180mcuD/top.sch). Keep `inv.sch` and `inv.sym` beside `top.sch`.
The import parks four transistors in two rooms, `x1` and `x2`. The second inverter has three times the transistor
width of the first, so you can inspect the per-instance parameter substitution in the layout.

LVS needs nothing more: both PDKs' KLayout decks (`align`) and netgen flatten the schematic's hierarchy for a flat
layout.

### Rooms

After PCB tools' rooms (Altium's rooms and Copy Room Formats, KiCad's multichannel tool), each top-level block
instance gets a **room** at import (`schematic/rooms.py`): a rectangle round its devices on the annotation layer
255/20, with a text naming it (`x1 (inv)`). Rooms are not part of the design: they are kept in the sidecar
(`<layout>.kt.json`) and shown from a second layout in the same view (see
[Overlays](#overlays-and-the-tapeout-gds)), so the GDS never contains them. Move or resize a room like any box.

| | |
|---|---|
| Import / ECO | A room per new top-level instance; devices an update adds to an instance are moved into its room (the room grows) |
| Check connectivity | Also lists, in a "placement" category, devices outside their own room and devices inside another room (a warning: "clean" stays about connectivity) |
| Show room outlines | Toggles a live outline around each room’s placed components (the gray dashed box: it follows the devices, not the room's rectangle, so it shows how much of the room they use). The outline updates after each move, even with Live connectivity turned off. Also in the layout sidebar's Rooms folder. |
| Select room | Select a member or the room annotation and invoke this command, then use KLayout's Move (drag, or Edit > Selection > Move by). The selection includes the rectangle, its name, the member devices and their wires wholly inside the room; they move together, also with the room layer hidden, and one Undo puts them all back. It also notes which nets are joined across the room's edge, for Reconnect room |
| Reconnect room after a move | After a room was moved: the wires that crossed its edge stayed where they were. This routes each flight line between the room and the rest of the cell again, only on the nets that were joined across the edge when the room was selected, at the Route tool's width, and removes the router's wires left hanging near the room (as Remove dead ends does). One undo step, then the check |
| Place again… | The selected linked devices, or the room the selection is in (else one asked for), placed again by connectivity, schematic positions or in rows: one undo step, then the check. Each keeps its orientation. A room's devices go to its top left corner (the status bar says when they no longer fit it); a selection stays where it was, or goes below the cell when that would overlap other instances. Wires stay where they are, and the check shows the opens. Shared wells and taps whose devices all moved are generated again |
| Fit room to devices | The room the selection is in, else every room, resized to its devices plus the margin: one undo step. Use it after **Place again** left a room too small, or to shrink one drawn too large. The status bar names rooms with no placed device (left as they were) and rooms that now overlap |
| Copy room... | One room's placement and wires repeated onto one, several or all rooms of the same block, as is or mirrored left to right: devices matched by their path inside the block (`x1/XM1` is `x2/XM1`, so nothing has to be guessed), the target's own wires replaced, wires cut at the room's edge, the room resized; one undo step, then the check. Devices that no longer fit (an instance with other parameters) are reported, never forced. Routed copper keeps its Route tags, each source branch copied as a new branch, so Unroute and Move Routed work on the copy and leave the source alone (Make block from room keeps them too) |

KLayout moves the individual selected objects together; wires that cross the room's edge stay where they are,
and Reconnect room joins them again. The room's rectangle and text store its boundary, and schematic instance
paths identify the members.

### Source and drain swapped

A MOS transistor's source and drain are drawn alike, and both LVS engines accept them swapped. The schematic names
them, and Magic's cells start with the drain on the left. So a strip can be tied to the net next to it, whichever of the
two the schematic calls it: the source's net to the left strip, when that is where the guard ring or the rail is.

Draw such a wire with KLayout's own tools (a box from the strip to the ring). The check then takes the device as swapped
instead of reporting a short: its flight lines go to the other strip, and the Route tool, Route all, Move Routed and
Reconnect changed devices follow. The status bar names it: `XM2 wired with source and drain swapped, which LVS accepts`.
Nothing is stored. The wiring alone says so, and without that wire the device is as the schematic has it again. The Route
tool itself keeps to the nets the strips have at that moment, so the first wire that turns a device round is not drawn
with it.

A transistor that got more fingers can look the same: its old wires land on strips that would fit the other way round.
[Reconnect changed devices](routing.md#reconnect-changed-devices) therefore keeps a swap only where source and drain are
wired completely. With one of them still open it draws the device's wires again as the schematic has them.

What decides (`schematic/source_drain.py`) is the metal whose net is known: port labels, gates, bodies, resistors, blocks.
A device with a strip on another net's metal, where all its strips would be right the other way round, is swapped. Its
strips then tell the nets of the metal they are on, which can decide the next device in a stack. A device that is wrong
either way is a short, as before: its source tied to its drain, or both strips on one net. Where no known net is
reached yet, the schematic's orientation stays, and a wire between two such devices can show as a short until one of
their nets has a label or a gate on it.

These keep the schematic's orientation:

- matched devices, where the current has to flow the same way: the match groups and symmetric pairs of the
  [constraint file](constraints.md), or, without a file, the current mirrors and differential pairs that are found in the
  schematic (not two transistors that only share a supply). To allow a swap there, write a constraint file without
  that group;
- abutted transistors, whose shared strip fixes it, and CC_ARRAY;
- power cells (PWR_FINGER, HW_FET) and models whose drain is drawn differently from the source: sky130A
  `g5v0d16v0`, gf180mcuD `10v0_asym` and `_dss` (`ONE_WAY` in the rule table).

Tested on every other MOS model of both PDKs with one to three fingers, and with one of two copies swapped: KLayout and
netgen LVS match (`tests/schematic/test_source_drain.py`). A NAND gate drawn this way with the mouse is clean in both DRC
decks and matches in both LVS engines (`tests/gui/test_source_drain_gui.py`).

### Abutment (PLC-3)

Two linked transistors that share a net on an end source/drain strip can share that diffusion
(`schematic/abut.py`): the second device moves so its end strip lands on the first one's, as CC_ARRAY's shared
sources do. Both cells keep their contact column there, so the shared strip is contacted (Magic's cells have no
per-side contact option). The flight line on the shared net disappears. Both commands are in klayout-tools >
More tools > Rooms and the layout sidebar's Rooms folder.

| | |
|---|---|
| Abut selected transistors | Select two. The second moves to the first, on whichever side and mirroring moves it least. A device with an even number of fingers has its drain on both ends, so it is swapped (property `MOS_SWAP`, source on the ends) when the shared net is its source. A device that is wired with source and drain swapped is abutted by the nets its strips have, and keeps them. One undo step, then the check. It refuses, and says why, when no end net is shared, when the end contacts differ in size (give them the same width), when the device would land on another instance, or when the two cells together break a spacing rule: on sky130A, one-finger devices at L 0.15 um have facing gate contacts 0.20 um apart (poly.2 wants 0.21), so use L 0.35 or more, or an even number of fingers |
| Chain selected transistors in a row | Lines up two or more in the order that shares the most diffusion: each device is an edge between its source and drain nets, and an Euler trail through each connected group is a row with no break. The first device of the order stays where it is; each next one is abutted to the one before. Where no order can share, the next run starts 1 um to the right. The status bar gives the number of breaks and any pair that could not be abutted. One undo step |

[Move Routed](routing.md#move-routed) does both by hand: a transistor dragged next to one it can share a strip with
jumps onto it, and a row moves as one. KLayout's own Move does neither, and leaves a broken abutment when it moves one
device of a row.

Each abutment is recorded on both instances (property `ABUT`, a JSON list `[[a, terminal, b, terminal], ...]`), so an
undo of Abut or Chain takes the record back too. Copy room and Make block from room take the abutments along: the
swapped source and drain, the record and the implant fill (`tests/schematic/test_room_abut.py`). The sidecar's older
`abut` list is read for layouts that have no such property yet. Check connectivity lists, as a warning, abutments that
no longer hold: a device moved away, or an update from the schematic changed one width. Where the two cells' implants
or wells leave a notch beside the shared strip (gf180mcuD's n+ stops 0.06 um short at each end, NP.2 wants 0.4), abut
fills it in a small cell `ABUT_FILL_<a>_<b>` next to the devices.
The devices must be MOS of the same cell with the same width, with `guard=0` (rings per group: Generate shared well
and taps), and with gates running up and down. Tested on sky130A and gf180mcuD n- and p-channel pairs, one and two
fingers: no DRC finding beyond what the cells show apart, and both LVS engines match
(`tests/schematic/test_abut.py`; dragged together, moved as a row and taken apart: `tests/route/test_snap.py`).

### Fold to a height (PLC-3)

**Fold transistors to a height...** (klayout-tools > More tools > Rooms, and the sidebar) redraws linked transistors
with more fingers, so that each fits a height such as a row's. It takes the selected ones, or every linked transistor
of the cell with none selected, asks for the maximum height of a device, guard ring included, and is one undo step.

- **What changes:** the number of fingers and the width of each; the total width and the length stay the schematic's.
  A device gets the smallest even number of fingers that fits: both its ends are then the same terminal, so either can
  [abut](#abutment-plc-3). It gets an odd number only where no even one gives a width in steps of 0.01 um, the steps
  Magic draws. One that fits as the schematic has it is left, or drawn that way again, so folding to a larger height
  unfolds.
- **What stays:** each device's position (the middle of its cell) and all wires. In a routed cell, [Reconnect
  changed devices](routing.md#reconnect-changed-devices) repairs those that no longer fit; the status bar names
  devices that now overlap, and Place again makes room. A shared well and tap ring around a folded device has to be
  generated again, as the check then says.
- **Left alone, with the reason in the status bar:** devices too high at any number of fingers, and the drain-extended
  ones (`g5v0d16v0`, `10v0_asym`), which Magic does not draw in plain fingers.

The schematic keeps its `nf`, so a simulation of it doesn't see the folded device's smaller drain. The number of
fingers is on the instance (property `FOLD`), and Undo takes it back too. An update from the schematic keeps it and
draws the new width in as many fingers; where that isn't possible the device is drawn as in the schematic and listed.
Copy room and Make block from room take folds along. Tested on sky130A and gf180mcuD (`tests/schematic/test_fold.py`):
a buffer of 1.26 to 20 um wide one-finger devices folded to 5.5 um, placed again and routed, is clean in both DRC
decks and matches the one-finger schematic in KLayout LVS and netgen.

### Standard cells

A schematic that uses the PDK's standard cells imports them like any other device (`schematic/stdcells.py`). An
instance of a subcircuit named after a cell of one of the libraries in the rule table's `STDCELLS`
(`pdk/<pdk>.py`, read by `pdk/stdcells.py`; sky130A `sky130_fd_sc_hd`, `_hdll`, `_hs`, `_hvl`, `_lp`, `_ls`, `_ms`; gf180mcuD
`gf180mcu_fd_sc_mcu7t5v0`, `_mcu9t5v0`), such as `sky130_fd_sc_hd__inv_4`, is placed as that cell, copied into the
layout from `$PDK_ROOT/<pdk>/libs.ref/<library>/gds/`, and linked like a PCell instance.

- **Terminals** are the ports of the library's SPICE subcircuit, in that order (the order xschem's
  `sky130_stdcells` symbols write). The pins are the cell's labels on metal. The well pins (sky130A's VPB and
  VNB, gf180mcuD's VNW and VPW) are labelled on the wells, so like a tapless MOS body they are not checked.
  Instead, Check connectivity lists a cell whose row has no well-tap cell ("standard cell in a row without a well
  tap"; the row is the cells and taps abutting it side by side) and the cell is then not clean: its wells would
  float and LVS fail on the well pins. Place standard cells in rows adds the taps.
- A netlist that includes the library's SPICE keeps the cells as cells; they are not flattened into transistors.
- A cell changed in the schematic (`inv_2` to `inv_1`) is replaced where the old one was on the next update.

**Rooms > Place standard cells in rows…** lines up linked standard cells (the selected ones, or every one in the
cell when none is selected) on their library's site grid, in the number of rows asked for or about square. The
site and each cell's width come from the library's LEF. The cells keep their order (top row first, left to
right), rows abut, and every other row is flipped so neighbouring rows share a power rail and a well. Each row
gets the library's well-tap cell at both ends and wherever a cell would otherwise be more than the latch-up
distance from one (the rule table's `lu_max`, 15 um on sky130A; `lu_max_mv`, 15 um, for gf180mcuD's 5 V cells),
and gf180mcuD's rows start and end with the library's end cap. Taps and end caps carry property `STDCELL_FILL`;
placing the same cells again replaces them. The cells must be of one library. One undo step, then the check. The
rows are ordinary instances afterwards: move them like any others. Rows of `sky130_fd_sc_hd` and
`gf180mcu_fd_sc_mcu7t5v0` inverters are clean in the KLayout deck and in Magic.

**LVS:** the layout holds the cells' transistors, so signoff (`verify.signoff`, both engines) appends the
definitions of the cells the schematic uses, and of the cells inside them, from the library's SPICE to a copy
of the schematic; for the gf180mcuD KLayout deck the cells' transistors are written as `M` elements. A
three-cell chain placed in a row and routed by the maze router is clean in both DRCs and matches in KLayout LVS
and netgen on sky130A and gf180mcuD (`tests/schematic/test_stdcell_signoff.py`). The reference design
[`twophase`](../../designs/README.md#two-phase-non-overlapping-clock-twophase) uses them next to transistors.

### Blocks kept as cells

Once a block has its own layout, the level above places that cell instead of flattening it:

1. Create a cell named like the block's subcircuit (`inv`), import the block's schematic into it, lay it out,
   Label ports (its pins), and check it like any top.
2. Import the parent's schematic into its own cell: each instance of `inv` becomes an instance of the cell
   (kind `block`), its pins found from the cell's port labels; flight lines, the Route tool and Route all work
   between block pins as between devices. Instances are flattened instead when their parameters differ from
   those the cell was drawn with (the report says which and why: "cell inv is drawn with wn=1; this instance has
   wn=3") or when asked (`flatten=`); blocks whose ports have no label are reported.
3. Each cell keeps its own link, check and update: a block's insides are its own cell's business, the parent
   checks only its pins. The parent's Check connectivity also checks each placed block's cell and lists, as
   "block inv: …", a block whose own check is not clean (an open inside it would otherwise show only at LVS); the
   parent is then not clean. An update of the parent reports instances of blocks whose ports changed.
4. LVS compares block by block: the cells are named like the subcircuits (both engines).

Or from a flat import: **Make block from room** turns a laid-out room into the block's cell (its own link made
from the block's subcircuit, its ports labelled) and places it for every room of the block with the same
parameters; rooms whose devices differ stay rooms, reported. Vias across the room's edge stay in the parent, joining
the block's wires to the ones outside.

The link file holds one entry per cell (format `sdl2`) once there is more than one; a layout with one linked cell
keeps the `sdl1` file it always had. `tests/schematic/test_blocks.py`. `tests/schematic/test_rooms.py`: a four-channel inverter chain, one
room routed and copied onto the others (one mirrored), no flight line left inside any room, then routed between
rooms: DRC-clean and LVS-matched in both engines. `tests/schematic/test_hierarchy.py`; the plan for rooms and blocks kept as cells is
[sdl-hierarchy-plan.md](../archive/sdl-hierarchy-plan.md) (archived). `tests/schematic/test_rooms.py` also moves a room and
reconnects it, and `tests/gui/test_room_move_gui.py` does it with KLayout's own Move and Undo.

## Overlays and the tapeout GDS

Rooms (255/20), RTL pin plans (255/21), CC_ARRAY unit labels (255/30) and the error markers of PCells that
could not draw (255/0) are overlays: annotation that is never fabricated. The layer panel shows them in one group
at the end, **Overlays: not fabricated** ("Rooms  255/20", "RTL pin plans  255/21"), as grey dashed outlines;
collapse or hide the group to hide them all. The PDKs' layer files list every layer and purpose (429 entries on
sky130A), so the first sky130A or gf180mcuD layout of a session also switches on the panel's **Hide Empty
Layers** (right-click in the panel to switch it off again).

Rooms and RTL pin plans are not in the design at all. They are stored in the sidecar and, in KLayout, live in an
**overlay layout**: a second layout in the design's view, without the PDK's layers, so they draw over the design,
can be selected together with devices (**Select room**) and moved or resized with KLayout's own tools, and
undo like any edit. The design stays the active layout. Editing a room marks the design as modified, and saving
the design writes the sidecar with it: the sidecar is written only when the design is saved, so the two files on
disk always belong together. A layout from before this change has its 255/20 and 255/21 shapes moved into the
sidecar when it is opened; save it once to finish. A Magic round trip therefore cannot lose rooms any more.
**Check connectivity** still warns about rooms the link lists without an outline ("rooms x2, x4 missing from the
layout"), which only an older layout or a hand-edited sidecar can cause. In Python the same data is in
`klayout_tools.core.overlay_store`, one overlay layout per design layout; `schematic.session.Session` loads it
with the link and writes it with `save`.

For a tapeout, **klayout-tools > Save tapeout GDS…** (also in the sidebar's Extract and save folder) writes a copy of
the active cell and the cells it calls without the overlay layers, and without KLayout's PCell context. On
sky130A it also drops the CC_ARRAY unit labels (text on 81/79; polygons on 81/79 are kept). It says what it
removed, and it refuses while any PCell under the cell failed to draw, listing each one, because that PCell's
devices are missing. The open layout is not changed. `tests/designs/test_hierarchical_signoff.py` checks that
the tapeout copy of `mixed_top` passes both DRCs and both LVS engines.

Signoff catches failed PCells too: `klayout_tools.verify.signoff.klayout_drc` and `magic_drc` report them as the
rule `pcell_error`, which no PDK deck checks on its own. Magic signoff also fails when Magic could not read its
input (a misspelt top cell, a missing GDS): Magic still exits with 0 then and would otherwise report no errors.

**klayout-tools > More tools > Verify > Tapeout checks (density, antenna)** runs both checks below on the active cell, written as the tapeout GDS would be (into the layout's work folder): density at once, the antenna check in Magic in the background. The results open in the marker browser as **Density** and **Antenna**, and the status bar sums them up. On a block smaller than one 700 µm window it only reports the whole-block density, as said below.

Pattern density and fill for a chip (sky130A per 700 µm window; gf180mcuD over the whole die, as its `density.rb` checks: COMP 25–70 %, Poly2 at least 14 %, every metal over 30 %):

```sh
python3 -m klayout_tools.verify.fill chip.gds [--top CELL] [--rdb density.lyrdb]
```

It measures each layer's cover (drawn, pin and fill shapes) per 70 µm tile and averages it over every 700 µm
window stepped by 70 µm and over the whole layout, as the PDK's `check_density.py` does, with the limits from the
rule table: FOM 33–57 %, LI and MET1–MET4 35–60 %, MET5 45–76 % (POLY is reported without a limit). Windows start
at the prBoundary's lower left corner (235/4), or the bounding box's. It exits 1 on a violation, and `--rdb`
writes the failing windows for KLayout's marker browser. On a test layout it matched the PDK script's 143
violations window for window. A block smaller than 700 µm has no windows, so only its whole-layout average is
reported; the limits apply to the chip, so check the chip.

```sh
python3 -m klayout_tools.verify.fill chip.gds --fill chip_fill.gds --merge chip_filled.gds
```

generates fill with Magic's `wafflefill` over the prBoundary (or the bounding box), 700 µm tiles at a time, into a GDS of its own holding one cell, `<top>_FILL`; `--merge` places that cell in a copy of the layout and checks the density of the result. The working layout never carries fill. Magic fills every gap whatever the design's own density, so fill is thinned evenly per 70 µm tile to 5 points under each layer's maximum. **klayout-tools > More tools > Extract and save > Save tapeout GDS with fill…** does the same from KLayout: it writes the active cell's tapeout copy, runs the fill in the background, places the fill cell in the copy at the path you chose, and shows the filled layout's density in the marker browser. All of it in one go, from the working layout to the GDS for the foundry:

```sh
python3 -m klayout_tools.verify.tapeout chip.gds -o chip_final.gds [--pdk sky130A] [--report report.json]
```

writes the tapeout copy (overlays out), adds the seal ring, fills up to it (keeping out of the keepouts drawn in the layout), then checks the result: density, the antenna check, the PDK's KLayout DRC deck (on sky130A with its seal ring checks) and, on sky130A, Magic DRC on the filled layout without the ring (Magic is the only one that sees fill, and its tech misreads the ring's layers). It exits 1 if a check fails; `--no-fill`, `--no-seal-ring` and `--no-drc` leave steps out, `--work DIR` keeps the intermediate files.

A seal ring from the PDK's own generator, sized to the outline (prBoundary on sky130A, else the bounding box):

```sh
python3 -m klayout_tools.verify.sealring chip.gds [--pdk sky130A] -o chip_ring.gds --merge chip_sealed.gds
```

On sky130A the ring (Magic's `sky130_gen_sealring.py`) sits 6 µm outside the outline; on gf180mcuD (the LibreLane `sealring.py`) 26 µm, since its opening starts 16 µm in and GR.2 keeps die metal 10 µm from it. Like fill, it is a cell of its own (`<top>_SEALRING`), placed only in the copy. On sky130A the chip must be at least 20 µm a side, or the generator's corners collide. The ring adds no DRC error on either PDK (sky130A with the deck's seal checks on).

To keep fill out of an area (an inductor, a sensitive node, a pad), draw it on the fill-keepout overlay: **klayout-tools > More tools > Verify > Draw fill keepout** adds that layer (255/40, in the Overlays group), selects it and starts the box tool. Fill leaves out every fill shape touching a keepout, and Save tapeout GDS leaves the keepouts out like the other overlays. In Python, `fill.generate(..., keepouts=[DBox, ...])` adds more. On a 1 × 0.9 mm test chip of 15 % stripes it took 90 s and brought all 175 failing windows within the limits. On gf180mcuD the fill is the PDK's own KLayout script (`fill_all.rb`, run with `--pdk gf180mcuD`); keepouts are also drawn on NDMY (111/5), so the script fills around them and its DCF.1a rule (every gap of 20 µm or more needs dummy COMP) excepts them. On sky130A, check filled layouts with Magic DRC: the PDK's KLayout deck reads only the drawing datatypes, so fill (xx/28) passes it unchecked.

The antenna check, on sky130A and gf180mcuD:

```sh
python3 -m klayout_tools.verify.antenna chip.gds [--top CELL] [--pdk sky130A] [--rdb antenna.lyrdb]
```

Magic extracts the cell and runs `antennacheck` against the PDK's antenna rules, as the PDK's `check_antenna.py`, and each violation is listed with its layer, effective ratio and limit, and the gate and the antenna it reaches (both as markers with `--rdb`). It exits 1 on a violation. Magic prints the violations only in its debug mode, so a plain run looks clean; the check counts Magic's markers too and stops with an error if they disagree with what it read.

Magic checks each net from one of its gates. A second gate that only a higher metal joins to the first is left out, whatever hangs on its lower metals. So the check also measures every gate itself, from poly up, against the same limits (`schematic.antennas`; the two agree within 0.1 % on li to met4 and within 0.6 % on met5). A violation that either finds counts, and the list says when only one of them did. Some that only Magic reports are not real, because it includes the metal above: a jump on top of a via stack (sky130A li, gf180mcuD metal3), any gate wire on gf180mcuD metal4 that continues on metal5, and on sky130A a gate that reaches met5 through a via4 ([upstream findings](../reference/upstream-findings.md), entry 41). Every reference layout passes. **Route > Fix antennas with jumps** repairs them ([routing.md](routing.md#fix-antennas)).

While editing, Live DRC and **DRC visible area** mark
each failed PCell on the canvas ("PCell failed: <its message>"), and the sidebar's Issues tab lists it with the
other quick-check results; click the row to zoom to it.

## Limits

- Devices: MOS, the precision poly resistors (sky130 `res_high_po_*`/`res_xhigh_po_*`, gf180mcuD
  `ppolyf_*`/`npolyf_*`) and the MIM capacitors (sky130 `cap_mim_m3_1/2`, gf180mcuD `cap_mim_2f0fF` →
  Magic's `cap_mim_2p0fF`). Resistor terminals are the contact heads (P at the far end of the body, M at the
  near end, as xschem orders `M P B`), capacitor terminals the top-plate metal (P) and the strip down to the
  bottom plate (M); on sky130A both match Magic's labels (`tests/schematic/test_passives.py`). Extraction subtracts
  the device bodies listed in the rule table's `CUT_OUT` (resistor poly, diffusion, li and metal; cuts on a MIM
  top plate), so the ends and plates stay apart.
- sky130A generic resistors (kind `pinlabels`, terminals from Magic's `R1`/`R2`/`B` labels): `res_generic_po`
  (M P), `res_generic_nd`, `_pd` (M P B) are clean in both DRCs and match in both LVS engines;
  `res_generic_nd__hv`, `_pd__hv` and `res_iso_pw` (M P B) are clean and match in Magic + netgen only (the
  KLayout deck: upstream findings 33 and 34). The li and metal resistors (`res_generic_l1`, `_m1` to `_m5`,
  M P) match in the KLayout deck only: netgen pairs their pins differently from the schematic, and routing onto
  them can break Magic DRC (overlap, met1.7 holes).
- sky130A varactors (`cap_var`, `_lvt`, `_hvt`, C0 C1 B as xschem orders them): terminals from geometry (kind
  `rings`), the cell's pieces smallest first: the gate, the n-tap, the p-tap ring. `cap_var_lvt` and `_hvt`
  match in the KLayout deck, which reads them as capacitors compared by gate area and perimeter (`verify.signoff`
  writes xschem's W and L that way); netgen doesn't match them (`tests/schematic/test_passives.py`).
- Diodes, bipolar transistors and MOM capacitors (`tests/schematic/test_devices.py`):

  | | sky130A | gf180mcuD |
  |---|---|---|
  | Diodes | `diode_pw2nd_*`, `diode_pd2nw_*` (5 V, 11 V, lvt/hvt/nvt): W and L from xschem's `area`/`perim` (1e-12 um², 1e-6 um) | `diode_nd2ps_*`, `diode_pd2nw_*` (3.3 V, 6 V): W and L from `area`/`pj` (m², m; `D` lines with quoted expressions) |
  | BJTs | `pnp_05v5_*` (C B E), `npn_05v5_*`, `npn_11v0_*` (C B E S) | `npn_*` (C B E S), `pnp_*` (C B E) |
  | MOM capacitors | `cap_vpp_*` (the four klayout-magic-pcells has: C0 C1 B) | none in klayout-magic-pcells |

  Diodes and BJTs are found from geometry (kind `rings`): Magic draws them as concentric pieces, so the cell's
  separately connected pieces, ordered by outline, are the terminals, innermost first (a diode's diffusion, then
  its well tap ring; a BJT's emitter, base, collector, substrate); they agree with Magic's own labels. The pins on
  the substrate itself (a pw2nd/nd2ps diode's anode, a pnp's collector, the npn's S) are one net with every other
  substrate tie in the silicon, so tie them to ground in the schematic; an npn's S and a MOM capacitor's bulk
  have no terminal of their own (no ring), like a tapless MOS body. MOM capacitors are found from their `C0`/`C1`
  pin labels (kind `pinlabels`).
  LVS: diodes and BJTs match in both engines on sky130A; on gf180mcuD in the KLayout deck, and in netgen except
  the pnps other than `pnp_10p00x00p42` (Magic extracts them all as that one). MOM capacitors match in neither
  engine (Magic doesn't extract the cell; the KLayout deck leaves its bulk off the substrate). The deck-side
  rewrites and these limits are findings 26-31 in [upstream-findings.md](../reference/upstream-findings.md). A device whose
  netlist line lacks a parameter its map needs (a diode without `perim`) is reported as unmapped with the reason.
  Not mapped: inductors, ESD devices.
- A MIM capacitor outside the size range of the PDK's cell (sky130A 2 to 30 µm a side, gf180mcuD 5 to 100 µm) is not
  placed: Magic would draw it at the nearest size it allows. The import report gives the equal units to use instead,
  for example 4 units of 25 × 25 µm for 50 × 50 µm. Enter them in the schematic (`W=25 L=25 MF=4` on sky130A's
  symbol): both LVS engines compare the size of each unit, so 4 units in the layout don't match one large capacitor in
  the schematic.
- The sky130A photodiode (`photodiode.sym`, pins A K as xschem orders them; one size, 3 × 3 µm, whatever `area` and
  `perim` say): K is the tap in the middle, A the outermost p-tap ring, which is the substrate. The ring between them is
  the cell's deep n-well guard ring. The symbol has no pin for it and the check does not mention it; wire it to a quiet
  supply by hand. It matches in both LVS engines (`verify.signoff` gives Magic's extracted model xschem's name, and
  writes `m` copies out). The KLayout deck joins parallel photodiodes and compares no size, so only netgen notices a
  missing one. The cell fails both DRC decks on its own, on `dnwell.2` (KLayout) and `nwell.5a, 7` (Magic): finding 42 in
  [upstream-findings.md](../reference/upstream-findings.md).
- Drain-extended transistors. The import names the devices whose PDK cell has a problem:
  - sky130A `nfet_g5v0d16v0`: DRC-clean, and matches in netgen (the KLayout deck doesn't know it, finding 24). Draw
    several as copies (`m`), not fingers: Magic extracts every second finger as a `g5v0d10v5`
    ([why](hw-fet.md#magic-extracts-extended-drain-devices-one-way-round-only)).
  - sky130A `pfet_g5v0d16v0`: the cell's drain lies in the substrate, so it only fits where the drain is on ground
    (finding 43). For any other net choose HW_FET in Device setup; it puts a deep n-well under the drains.
  - gf180mcuD `nfet_10v0_asym`, `pfet_10v0_asym`: Magic draws the drain without contacts, so nothing can be wired to it
    and Route all reports the net (finding 44).
- Standard cells: the libraries in [Standard cells](#standard-cells); on gf180mcuD xschem has no symbols for
  them, so the schematic is a netlist.
- gf180mcuD transistors are imported with the guard ring's metal1 only where it has contacts (Magic's default,
  `full_metal 1`, rings the device in metal1, so no route can reach its gate contacts) and one gate contact
  (top) where that is clean in the KLayout deck; `pfet_03v3` keeps both (one alone breaks NP.12/PP.3cii), and
  the dss/nvt/asym variants keep Magic's defaults (they fail the deck on their own). The values are the
  `fixed` entries of `maps/gf180mcuD.json`. At the minimum L (0.28) Magic's gate pad itself is 0.21 um from the
  source and drain metal (M1.2a 0.23): finding 32 in [upstream-findings.md](../reference/upstream-findings.md); L 0.35 and
  up are clean.
- Bulk terminals only where the cell has a tap; a tapless unit's body is not checked.
- Live mode re-checks the whole cell after a committed edit. A short marker shows the extent of the affected
  terminals. Locating the exact metal bridge requires further inspection.
- Initial placement is a first draft to edit: obvious matched pairs are not yet kept together, and an ECO's
  new devices are still parked ([placement.md](../design/placement.md#whats-left)).

Tests: `python3 -m unittest discover -s tests/schematic -t .` (the OTA on both PDKs: units, GDS round trip, update,
terminals vs Magic's labels, a planted connection and short, port labels).
