# Power ERC

DRC checks shapes and LVS checks connections. The power ERC checks what neither does: latch-up distance on any
layout, wells nothing ties, gates nothing drives, and devices that see more voltage than they are rated for, from the
nets' DC voltages or over a simulation. This is roadmap item PWR-5.

**klayout-tools > More tools > Verify > Power ERC** runs it on the active cell and opens the findings in KLayout's
marker browser (`<layout>.kt/erc.lyrdb`). **Power ERC with a simulation...** asks for an ngspice raw file and checks
its waveforms too. From the command line:

```sh
python3 -m klayout_tools.power erc designs/ota5t/sky130A/ota5t.gds [--rdb erc.lyrdb]
python3 -m klayout_tools.power erc designs/buck/sky130A/buck.gds --raw tb_buck.raw [--testbench tb_buck.spice]
```

The exit status is 1 when there are findings. The list of nets without a voltage is information only and
doesn't count.

## On the layout

| Check | What is reported |
|---|---|
| Latch-up (sky130A LU.2, LU.3; gf180mcuD DF.14, DF.13) | Any n-diffusion too far from a p-tap in the same p-well (the substrate, or an isolated p-well in a deep n-well), and any p-diffusion too far from an n-tap in the same n-well. The box is the part of the diffusion that is too far |
| Floating well | An n-well with no n-tap in it |

The distances are the rule table's: `lu_max`, 15 µm on sky130A and 20 µm on gf180mcuD, and `lu_max_mv`, 15 µm, for
gf180mcuD diffusions under DUALGATE. A tap's reach is measured inside its well, around the edges of other wells and not
across them, and it is the same in every direction. On gf180mcuD a substrate tap reaches across n-wells, as the
deck's DF.14 measures it. Compared with the PDKs' own checks:

- Magic's sky130A rules measure a square, so they accept a tap up to 21 µm away on the diagonal; the ERC doesn't.
- gf180mcuD's KLayout deck passes a diffusion when any part of it is near enough; the ERC reports the part that isn't.
  On the PDK's own test layout for these rules the ERC finds every error the deck expects.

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

The ratings are a table in the ERC, not in the PDK's rule table. A device without a rating is reported as unchecked
("no rating for ..., its voltages are not checked"). gf180mcuD's MOS devices have none: its documentation gives
breakdown voltages but no operating limits.

## Over a simulation

DC voltages don't show overshoot, start-up or a switch node below ground. With an ngspice raw file, the ERC checks
every rated MOS at every time point (or sweep step) of every analysis in it, except AC and noise. A device is reported
once for each pair of terminals, at its worst:

```text
XMPH (pfet_01v8): |Vds| reaches 2.94 V at 23 ps, over its 1.95 V, for 205 ns of 4 us
  (SW -1.14 V, VIN 1.8 V; x1 of tb_buck.raw)
```

This is the reference buck at 1.8 V: while both switches are off, the inductor pulls the switch node below ground, and
the high-side switch sees the supply plus that. The voltages are those between nets; a rating is for DC, so the time
above it is given to judge a short spike by.

- **Saving the voltages.** `write tb.raw` in the testbench's control block, after the analysis, writes every node.
  Several analyses can share a file (`set appendwrite`). A `.save` that leaves out nets of the cell leaves their devices
  unchecked, and the report names the nets.
- **Finding the cell.** The nets are matched through the testbench's netlist: the one beside the raw file whose control
  block writes it, or `--testbench`. The cell can be inside other subcircuits, and every instance of it is checked.
  Without a netlist, the instance is found by the cell's inner nets and its ports by their own names.
- **Schematic view.** Simulate the cell's schematic for this check. An extracted view has its own names for the cell's
  inner nets, so only the voltages between ports would be checked.
- For the devices a simulation covers, the worst case above is left out. Voltages in the constraint file are still
  checked.

`power.erc.wave_checks(circuit, "tb.raw")` does it in Python; `sim.raw` reads the file.

## Spacing by voltage

A high-voltage net's spacing to everything else is its net class's `spacing`. The constraint checker
([constraints.md](constraints.md#the-checker-mat-2)) checks it on the net's own routing, layer by layer:

```yaml
net_classes:
  hv: {nets: [VHV], voltage: 10, spacing: 1.0}
```

## Reference designs

None of the reference layouts in `designs/`, on either PDK, has a latch-up or well finding. On the 5T OTA, VDD at 1.8
V leaves nothing; at 3.3 V every 1.8 V device is a worst-case finding.

## Not yet

- ESD clamp paths: the schematic import maps no ESD devices.
- SOA of gf180mcuD devices, which have no published operating limits.
