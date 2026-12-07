# Power ERC

DRC checks shapes and LVS checks connections. The power ERC checks what neither does: latch-up distance on any
layout, wells nothing ties, gates nothing drives, and devices that would see more voltage than they are rated
for. This is roadmap item PWR-5.

**klayout-tools > More tools > Verify > Power ERC** runs it on the active cell and opens the findings in KLayout's marker
browser (`<layout>.kt/erc.lyrdb`). From the command line:

```sh
python3 -m klayout_tools.power erc designs/ota5t/sky130A/ota5t.gds [--rdb erc.lyrdb]
```

The exit status is 1 when there are findings. The list of nets without a voltage is information only and
doesn't count.

## On the layout

| Check | What is reported |
|---|---|
| Latch-up (sky130A LU.2, LU.3) | Any n-diffusion outside the n-wells further than `lu_max` (15 µm) from a p-tap, and any p-diffusion in an n-well further than that from an n-tap in the same well. The box is the uncovered diffusion |
| Floating well | An n-well with no n-tap in it |

They need a tap layer and implants, so they run on sky130A only. gf180mcuD has neither a tap layer nor a
latch-up distance in its rule table.

## On the schematic

The schematic is the one the layout is linked to. Net voltages come from its constraint file: a net class's
`voltage`, in V ([constraints.md](constraints.md)).

```yaml
net_classes:
  supply: {nets: [VDD], voltage: 1.8}
  ground: {nets: [VSS], voltage: 0}
```

| Check | What is reported |
|---|---|
| Floating gate | A net that reaches only gates, with no port |
| SOA | A MOS whose \|Vgs\|, \|Vds\|, \|Vgd\| or \|Vbs\| exceeds its rating, on nets with a voltage |
| SOA (worst case) | The same, with every net without a voltage taken anywhere between the lowest and highest given voltage. A 1.8 V device on a 3.3 V rail is one, whatever its other nets do |

The ratings are in `power.erc.RATINGS`, taken from SkyWater's sky130 device documentation:

| Device | Rating |
|---|---|
| 1.8 V devices | 1.95 V |
| `nfet_03v3_nvt` | 3.6 V |
| `nfet_05v0_nvt` | 5.5 V |
| `g5v0d10v5` | 5.5 V across the gate, 10.5 V drain to source |
| `g5v0d16v0` (n and p) | 5.5 V across the gate, 16 V drain to source, 2.0 V body to source |

They are a table in the ERC, not in the PDK's rule table. A device without a rating is reported as unchecked
("no rating for ..., its voltages are not checked"). gf180mcuD's MOS devices have none: its documentation gives
breakdown voltages but no operating limits.

## Spacing by voltage

A high-voltage net's spacing to everything else is its net class's `spacing`. The constraint checker
([constraints.md](constraints.md#the-checker-mat-2)) checks it on the net's own routing, layer by layer:

```yaml
net_classes:
  hv: {nets: [VHV], voltage: 10, spacing: 1.0}
```

## Reference designs

The five sky130A references (5T OTA, Miller OTA, LDO, bandgap, buck) have no latch-up or well findings. Their
layouts pass Magic's DRC, whose latch-up rules cover the same ground. On the 5T OTA, VDD at 1.8 V leaves
nothing; at 3.3 V every 1.8 V device is a worst-case finding.

## Not yet

- ESD clamp paths: the schematic import maps no ESD devices.
- SOA from a simulation's waveforms rather than DC net voltages.
- Latch-up on gf180mcuD.
