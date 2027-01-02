# Constraint file

What must match, what is symmetric, and how nets are routed live in one file next to the schematic:
`<design>.constraints.yaml` (`ota5t.sch` → `ota5t.constraints.yaml`). You write it by hand, or start from what
`detect` finds in the netlist. The constraint checker (MAT-2) reads it with every connectivity check; the power
ERC (PWR-5) reads the voltages, and the router the widths, spacings and vias
([Net rules](routing.md#net-rules), a dialog for them). This is roadmap item MAT-1.

Names are the schematic's own, compared without case as in SPICE: devices as in the netlist (`XM1`), nets as
wired. In a hierarchical design each schematic has its own file, in its own names: `miller_input.sch` has
`miller_input.constraints.yaml` for XM1 to XM5.

## The format

```yaml
version: 1
match:                          # devices that must match
  - name: input_pair
    devices: [XM1, XM2]
    style: common_centroid      # common_centroid | interdigitated | adjacent (the default)
    ratio: [1, 1]               # optional: the intended size ratio, one number per device
    dummies: true               # optional
symmetry:                       # mirror-symmetric placement
  - name: core
    axis: vertical              # vertical | horizontal
    pairs: [[XM1, XM2], [XM3, XM4]]
    self: [XM5]                 # devices on the axis
net_classes:                    # routing rules by net
  power: {nets: [VDD, VSS], width: 1.0, vias: 2}
  inputs: {nets: [VINP, VINN], match_length: 0.05}
shield:                         # a net shielded by another
  - {net: VOUT, with: VSS, layers: [met2]}
```

Any entry may have a `note`. A net class can set:

| Key | Meaning |
|---|---|
| `width`, `spacing` | Minimum width and spacing, in µm |
| `vias` | Cuts per via |
| `match_length` | The largest relative length difference between the class's nets |
| `max_resistance` | In ohms, from the pad to the devices ([power-analysis.md](power-analysis.md#any-net-pad-to-devices-pwr-3)) |
| `voltage` | The nets' DC level in V, for the power ERC's SOA check ([erc.md](erc.md)); 0 is allowed |

A device can be in only one match group, and a net in only one class.

## Detection

```sh
python3 -m klayout_tools.schematic.constraints detect designs/ota5t/sky130A/ota5t.sch           # print
python3 -m klayout_tools.schematic.constraints detect designs/ota5t/sky130A/ota5t.sch --write   # write the file
python3 -m klayout_tools.schematic.constraints check designs/ota5t/sky130A/ota5t.sch            # check the file
```

`detect` reads the schematic's own level (an xschem `.sch` is netlisted first) and finds:

- **Differential pairs:** two MOS of the same model and size, with their sources on one net and their gates
  and drains on different nets. They become a common-centroid match and a symmetric pair.
- **Current mirrors:** MOS of one model with their gates and sources on one net, one of them diode-connected.
  They become a common-centroid match when the devices are equal, otherwise an interdigitated one with the size
  ratio (W·m/L). A mirror of two equal devices is also a symmetric pair.
- **Tails:** a device whose drain is a differential pair's common source goes on the symmetry axis.
- **Power nets:** the nets the transistor bodies are on, as class `power`; the pairs' gate nets as `inputs`.

Each found entry carries a `note` saying why. It is a first draft: check every entry, and add what detection
can't know, such as widths, shields and ratios you intend.
`designs/ota5t/sky130A/ota5t.constraints.yaml` is the 5T OTA's, as detected.

## Checking

`check`, and every tool that loads the file (`constraints.load(path, circuit)`), reports every problem at once,
each with where it is: unknown keys, a device or net not in the schematic, a style or axis that doesn't exist,
a ratio without one number per device, a device in two match groups, a net in two classes, and values that
aren't positive.

## The checker (MAT-2)

**Check connectivity** (Schematic menu, sidebar or live) also checks the layout against the constraint file of
the linked schematic, when it has one. The findings are listed under **Constraints** in the sidebar's Verify
tab, with the rest, and as "constraint ..." categories in the marker database. A file that doesn't load is a
finding too, one per problem. `matching.checker.check(layout, top, sidecar, table, constraints)` does the same
from Python.

Each device is measured by its gates (diffusion under poly), in the top cell's coordinates: their
area-weighted centroid, their total area, their box and the direction of their stripes.

| Constraint | Checked |
|---|---|
| `match`, every style | The gate stripes run the same way; `ratio` (or equal sizes, without one) holds within 1 % of gate area |
| `common_centroid` | Every device's centroid within 0.05 µm of the group's |
| `interdigitated` | The devices' gate boxes overlap: their fingers interleave |
| `adjacent` | Each device within 2 µm of another of the group |
| `symmetry` | The axis is the mean of the pairs' midpoints and the `self` devices' centres; each pair's midpoint on it, the two devices level and the same size; each `self` device centred on it (0.05 µm) |
| `width` | The net's own routing (the top cell's shapes) no narrower, where it runs as a wire: landing pads and via metal don't count |
| `spacing` | The net's routing at least that far from any other net on the same layer: voltage-aware spacing for a high-voltage class |
| `vias` | Every via of the net's routing has at least that many cuts |
| `match_length` | The class's nets' routed lengths within that fraction of each other |
| `max_resistance` | Pad to devices ([power-analysis.md](power-analysis.md#any-net-pad-to-devices-pwr-3)), for nets with a port label |
| `shield` | At least 60 % of a 0.6 µm band around the net's routing, on the given layers, is the shield net. The band starts at the net's spacing rule when it has one. [Shield a net…](routing.md#shields) draws it |

On the 5T OTA with its detected file, the checker finds:
- **Matching:** the input pair and the load mirror are side by side, not common-centroid (3.0 and 3.5 µm off).
  That is right: the reference is a simple layout.
- **Symmetry:** nothing to report. Both pairs are mirrored about x = 0 and the tail is centred.
- **Stricter rules:** a power class of 1 µm with 2-cut vias flags its thin power routing and single-cut vias.
  An input class matched to 5 % finds VINP 3.93 µm and VINN 3.13 µm of wire.

`tests/matching/test_checker.py` covers each check both broken and kept.

Not yet:
- markers for symmetry pairs on the layout beyond the boxes;
- per-net length matching that follows the wire's centre line (the length here is the long side of each wire
  piece, summed).

## From Python

```python
from klayout_tools.schematic import constraints, netlist
circuit = netlist.read_file("ota5t.spice", "ota5t")
c = constraints.load(constraints.path_for("ota5t.sch"), circuit)
c.matched_with("XM1")         # the match groups of a device
c.net_class("VDD")            # ("power", {...})
constraints.for_layout(sidecar, "ota5t.gds")      # a linked layout's constraint file, or None
```

Converting to and from Undine's design-intent format is left for later.
