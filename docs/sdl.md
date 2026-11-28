# Schematic-driven layout (`python/sdl`)

Roadmap Phase 3, first slice. Import an xschem netlist as Magic-backed PCells, keep the link to the schematic,
update the layout when the schematic changes, and report opens (with flight lines), shorts and floating terminals.
sky130A and gf180mcuD, MOS devices so far.

```python
import klayout.db as db, klayout_magic_pcells as kmp, pdk_rules
from sdl import importer, check
kmp.register("sky130A")
ly = db.Layout(); top = ly.create_cell("ota5t")
report, sidecar = importer.import_file(ly, top, "designs/ota5t/sky130A/ota5t.spice", "sky130A")
ly.write("ota5t.gds"); importer.write_sidecar(sidecar, importer.sidecar_path("ota5t.gds"))
res = check.check(ly, top, sidecar, pdk_rules.get("sky130A"))
print(res.summary())          # 30 terminals on 8 nets: 8 open (22 flight lines), 0 short, 0 floating
check.to_rdb(res, "ota5t")    # open/short/floating categories with flight-line edges, for the marker browser
```

## Pieces

| Module | Does |
|---|---|
| `netlist.py` | Reads the top `.subckt` of an xschem netlist (LVS mode): ports, devices, parameters as written |
| `devmap.py` + `maps/<pdk>.json` | Netlist model → library and PCell, with **expressions** (`"w": "W / nf"`) and **units**: lengths are turned into um first (`W=4u`, or a bare `W=4` in the PDK's netlist scale, 1e-6 on sky130A). Maps are generated from klayout-magic-pcells' manifests by `tools/sdl/build_maps.py` |
| `importer.py` | Places new devices in rows below the cell (p, n, other), tags each instance with **user property 1 = `sdl:<name>`**, writes the sidecar `<layout>.sdl.json` (schematic path and SHA-256, ports, per instance: model, PCell, parameters, net per terminal). On update: changed parameters are applied in place, new devices parked, removed ones reported and kept |
| `terminals.py` | MOS terminals from geometry: S/D strips = diffusion − poly touching a gate, numbered from the left/bottom, D on even strips (Magic's convention, checked against the sky130A labels); G = each poly shape over diffusion, probed on the channel; B = the cell's tap when it has one |
| `check.py` | `LayoutToNetlist` over the conductors and cuts in `pdk_rules` (`CONDUCTORS`, `CONNECT`, `TOUCH`; diffusion cut by poly), each terminal probed; open = a net in several clusters (MST flight lines), short = a cluster holding several nets, floating = on no conductor. Top-level texts naming a port, on a metal's label layer, are terminals too |

## The Phase 3 exit: the routed 5T OTA

`designs/ota5t/layout.py <pdk>` imports the OTA with `importer`, sets Magic's options per PDK, places the devices
and routes every terminal on metal2/metal3 (see [designs/README.md](../designs/README.md) for the sky130A /
gf180mcuD differences). Results, both PDKs (`tests/sdl/test_ota_layout.py`): `sdl.check` no open or short
(8 nets); KLayout DRC and Magic DRC clean; LVS **match** with the PDK's KLayout deck (`verify.klayout_lvs`) and
with Magic extraction + netgen ("Circuits match uniquely").

## ECO: a changed schematic on a routed layout

```python
report, new_sidecar = importer.eco(ly, top, old_sidecar, "ota5t_v2.spice", "sky130A")
res = check.check(ly, top, new_sidecar, pdk_rules.get("sky130A"))   # what the change broke
importer.write_sidecar(new_sidecar, importer.sidecar_path("ota5t.gds"))
```

Placement and routing stay. Matched instances keep their position and only get the changed parameters (straps
and other options set by hand survive); new devices are parked below the cell; removed ones are reported, never
deleted. The report adds `changed_params` ({instance: {param: (old, new)}}), `renamed` (nets whose terminals all
moved to one new name: the layout needs no change) and `rewired` ((instance, terminal, old net, new net)).

On the routed sky130A OTA (`tests/sdl/test_eco.py`): re-importing the same schematic changes nothing; renaming N1
is reported as a rename and the check stays clean; widening the input pair (W 4 → 6) resizes XM1/XM2 in place and
the check shows what that broke (their gate bars and rings moved: VINP, VINN and VSS open, old pads now on other
nets); moving XM2's source to VSS is reported as rewired and shows up as a TAIL/VSS short until rerouted; an
added device is parked below with its nets open; a removed one stays in the layout.

## Overrides: another cell for one device

`importer.plan`/`import_file`/`eco` take `overrides`, per netlist device, an entry that replaces the map's. The
LDO's pass device, drawn in the schematic as 8 parallel pfets (`W=50 nf=10 m=8`, so the sky130 models bin), goes
into the layout as one `PWR_FINGER` of W 400 um:

```python
{"XMP": {"library": "sky130_power", "cell": "PWR_FINGER", "kind": "labels", "terminals": ["D", "G", "S", "B"],
         "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"},
         "fixed": {"device": "pfet_01v8", "bus_metals": "met2,met3"}}}
```

`params` are expressions over the netlist values as in the maps, `fixed` values are copied as they are, and an
entry without `count` gives one instance. Kind `labels` reads the terminals from the cell's own pin texts
(`PWR_FINGER` labels S, D, G, B). The overrides are stored in the sidecar, so an ECO applies them again: changing
the schematic's `m` from 8 to 10 changes the one PWR_FINGER's W from 400 to 500 um (`tests/sdl/test_overrides.py`).

## In KLayout: Tools > Schematic-driven layout

`pymacros/sdl.lym` installs the menu (`python/sdl/ui.py`; the steps themselves are `sdl.session`, which runs
headless):

| Item | What it does |
|---|---|
| Import schematic... | Places the schematic's devices into the current cell (parked below it; already linked instances only get new parameters) and links the layout to the schematic. Takes the xschem `.sch` itself (netlisted by xschem in batch, with the PDK's xschemrc and the schematic's folder on the symbol path, into `<layout>.sdl/`) or its LVS netlist. The PDK comes from the layout's technology (`sky130A`, `gf180mcu`), else `$PDK`. |
| Check connectivity (Ctrl+Alt+K) | Yellow flight lines join routing metal on disconnected pieces. An orange box marks a terminal probe used when the piece has no routing access candidate. Red outlines bound the terminals involved in each short, and magenta boxes mark floating terminals. Results appear in the SDL connectivity marker browser and the sidebar's Verify tab. |
| Live connectivity | Refreshes after the first 150 ms poll that sees a committed edit. For cells wider or taller than 2 mm, live checks run up to a budget of 2,000 shapes and instances counted through the hierarchy. Use Check connectivity for a larger manual check. |
| Update from schematic (ECO)... | Re-imports a changed netlist (by default the linked one) onto the placed layout and shows what changed. A linked `.sch` is netlisted again first; "Check connectivity" says when the schematic changed since the last import or update. |
| Save schematic link | Writes `<layout>.sdl.json` once the layout has a file name. An import into an unsaved layout keeps the link in the session until then; a check on a saved layout writes it too. |
| Clear flight lines | |
| Route all flight lines (Ctrl+Alt+R), Label ports; the Route tool in the toolbar | Wiring by hand (the wire follows the cursor) and routing flight lines: see [route.md](route.md). |

The **Layout sidebar** header compares the linked source with the last import or update. It shows
**Schematic changed** when the file differs and **Source unavailable** when the saved source cannot be read.
In **Verify**, choose **All**, **Connectivity**, or **DRC**, then select a result to zoom to its location.

`tests/sdl/test_session.py` covers the steps headless, and `tests/gui/test_sdl_gui.py` runs the menu in KLayout
under Xvfb: on the routed OTA the check is clean; after every metal3 track is cut, five nets are open and flight
lines are drawn; a Ctrl+click with the Route tool routes one of them, undo takes it back, a wire drawn by hand closes
a cut, Route all closes them all.

## Why not JKU's importer as it is

[prior-art-sdl.md](prior-art-sdl.md) picked JKU's NetlistImport as the base. Trying it on these PDKs showed three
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

**Try it.** In a layout with the matching PDK, choose **Tools > Schematic-driven layout > Import schematic...**
and open the inverter chain's [sky130A top.sch](../designs/hier_inv/sky130A/top.sch) or
[gf180mcuD top.sch](../designs/hier_inv/gf180mcuD/top.sch). Keep `inv.sch` and `inv.sym` beside `top.sch`.
The import parks four transistors in two rooms, `x1` and `x2`. The second inverter has three times the transistor
width of the first, so you can inspect the per-instance parameter substitution in the layout.

LVS needs nothing more: both PDKs' KLayout decks (`align`) and netgen flatten the schematic's hierarchy for a flat
layout.

### Rooms

After PCB tools' rooms (Altium's rooms and Copy Room Formats, KiCad's multichannel tool), each top-level block
instance gets a **room** at import (`sdl/rooms.py`): a rectangle on the annotation layer 255/20 (no mask or marker
layer of either PDK; the decks don't read it) round its devices, with a text naming it (`x1 (inv)`). The
rectangle in the layout is the room: move or resize it like any box.

| | |
|---|---|
| Import / ECO | A room per new top-level instance; devices an update adds to an instance are moved into its room (the room grows) |
| Check connectivity | Also lists, in a "placement" category, devices outside their own room and devices inside another room (a warning: "clean" stays about connectivity) |
| Show room outlines | Toggles a live outline around each room’s placed components. The outline updates after each move, even with Live connectivity turned off. Available in the Schematic tab of the layout sidebar as well. |
| Select room | Select a member or the room annotation and invoke this command, then use KLayout's Move. The selection includes the rectangle, its name, the member devices and their wires wholly inside the room. |
| Copy room... | One room's placement and wires repeated onto one, several or all rooms of the same block, as is or mirrored left to right: devices matched by their path inside the block (`x1/XM1` is `x2/XM1`, so nothing has to be guessed), the target's own wires replaced, wires cut at the room's edge, the room resized; one undo step, then the check. Devices that no longer fit (an instance with other parameters) are reported, never forced |

Cross-boundary wire shapes stay in place
and may need reconnection. KLayout moves the individual selected objects together. The existing 255/20
annotation stores the saved boundary and text, and schematic instance paths identify the members.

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
   checks only its pins. An update of the parent reports instances of blocks whose ports changed.
4. LVS compares block by block: the cells are named like the subcircuits (both engines).

Or from a flat import: **Make block from room** turns a laid-out room into the block's cell (its own link made
from the block's subcircuit, its ports labelled) and places it for every room of the block with the same
parameters; rooms whose devices differ stay rooms, reported.

The link file holds one entry per cell (format `sdl2`) once there is more than one; a layout with one linked cell
keeps the `sdl1` file it always had. `tests/sdl/test_blocks.py`. `tests/sdl/test_rooms.py`: a four-channel inverter chain, one
room routed and copied onto the others (one mirrored), no flight line left inside any room, then routed between
rooms: DRC-clean and LVS-matched in both engines. `tests/sdl/test_hierarchy.py`; the plan for rooms and blocks kept as cells is
[SDL_HIERARCHY_PLAN.md](SDL_HIERARCHY_PLAN.md).

## Limits

- Devices: MOS, the precision poly resistors (sky130 `res_high_po_*`/`res_xhigh_po_*`, gf180mcuD
  `ppolyf_*`/`npolyf_*`) and the MIM capacitors (sky130 `cap_mim_m3_1/2`, gf180mcuD `cap_mim_2f0fF` →
  Magic's `cap_mim_2p0fF`). Resistor terminals are the contact heads (P at the far end of the body, M at the
  near end, as xschem orders `M P B`), capacitor terminals the top-plate metal (P) and the strip down to the
  bottom plate (M); on sky130A both match Magic's labels (`tests/sdl/test_passives.py`). Extraction subtracts
  the device bodies listed in the rule table's `CUT_OUT` (resistor poly, cuts on a MIM top plate), so the ends
  and plates stay apart.
- Diodes, bipolar transistors and MOM capacitors (`tests/sdl/test_devices.py`):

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
  rewrites and these limits are findings 26-31 in [upstream-findings.md](upstream-findings.md). A device whose
  netlist line lacks a parameter its map needs (a diode without `perim`) is reported as unmapped with the reason.
  Not mapped: photodiodes, inductors, ESD devices.
- gf180mcuD transistors are imported with the guard ring's metal1 only where it has contacts (Magic's default,
  `full_metal 1`, rings the device in metal1, so no route can reach its gate contacts) and one gate contact
  (top) where that is clean in the KLayout deck; `pfet_03v3` keeps both (one alone breaks NP.12/PP.3cii), and
  the dss/nvt/asym variants keep Magic's defaults (they fail the deck on their own). The values are the
  `fixed` entries of `maps/gf180mcuD.json`. At the minimum L (0.28) Magic's gate pad itself is 0.21 um from the
  source and drain metal (M1.2a 0.23): finding 32 in [upstream-findings.md](upstream-findings.md); L 0.35 and
  up are clean.
- Bulk terminals only where the cell has a tap; a tapless unit's body is not checked.
- Live mode re-checks the whole cell after a committed edit. A short marker shows the extent of the affected
  terminals. Locating the exact metal bridge requires further inspection.
- Placement is parking, not floorplanning.

Tests: `python3 -m unittest discover -s tests/sdl -t .` (the OTA on both PDKs: units, GDS round trip, update,
terminals vs Magic's labels, a planted connection and short, port labels).
