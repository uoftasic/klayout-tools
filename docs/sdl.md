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

## Limits

- MOS only: resistors, capacitors and diodes need terminal rules of their own (sky130A labels them, gf180mcuD
  doesn't).
- Bulk terminals only where the cell has a tap; a tapless unit's body is not checked.
- The checker is batch; a live mode on live_verify's dirty-area machinery is next, then ratsnest drawing in the view.
- Placement is parking, not floorplanning.

Tests: `python3 -m unittest discover -s tests/sdl -t .` (the OTA on both PDKs: units, GDS round trip, update,
terminals vs Magic's labels, a planted connection and short, port labels).
