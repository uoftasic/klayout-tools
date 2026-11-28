# Reference designs

The circuits every phase is checked on (roadmap §1i). Each design has a schematic, an LVS netlist and a
testbench per PDK:

```
designs/<design>/<pdk>/<design>.sch       xschem schematic (written by build.py)
designs/<design>/<pdk>/<design>.spice     LVS netlist, as xschem writes it (lvs_netlist mode)
designs/<design>/<pdk>/tb_<design>.spice  ngspice testbench (paths assume PDK_ROOT=/foss/pdks)
```

`python3 designs/build.py --netlist` rewrites the schematics and netlists from the device lists in `build.py`
(every pin tied to its net by a label, no wires). Edit the list there, not the `.sch`.

| Design | sky130A (tt, 1.8 V, 1 pF) | gf180mcuD (typical, 3.3 V, 1 pF) |
|---|---|---|
| `ota5t`: 5T OTA, nMOS pair W 4 / L 0.5, pMOS mirror W 2 / L 1, tail W 4 / L 2 (nf 2 each) | A0 38.0 dB, UGBW 15.4 MHz, 11.1 µA | A0 43.0 dB, UGBW 10.1 MHz, 7.9 µA |

| Design | sky130A (tt, VIN 1.8 V, VREF 0.9 V) | gf180mcuD (typical, VIN 3.3 V, VREF 1.6 V) |
|---|---|---|
| `ldo`: the 5T OTA (mirror W 8 / L 0.5) driving a pMOS pass device, 400 µm at L min (W 50, nf 10, m 8); feedback through three equal poly units (sky130 `res_xhigh_po_0p35` L 20, gf180 `ppolyf_u_1k` W 1 L 20), one above the tap and two below: VOUT = 1.5 VREF; 1 µF load cap | 1.354 V at 1 mA, 1.348 V at 10 mA (0.69 mV/mA); 4.8 mV/V from VIN 1.7 to 1.98 V; 1 → 10 mA step: 7 mV dip | 2.400 V at 1 mA, 2.393 V at 10 mA (0.69 mV/mA); 1.4 mV/V from VIN 3.0 to 3.6 V; 9 mV dip |

| Design | sky130A (tt, 1.8 V) | gf180mcuD (typical, 3.3 V) |
|---|---|---|
| `buck`: power stage, pMOS high side 2000 µm and nMOS low side 1000 µm at L min (W 100, nf 20, m 20 / m 10), 3- and 2-stage tapered drivers; testbench 5 MHz, D 0.5, about 5 ns dead time, 1 µH / 1 µF, about 100 mA | 0.76 V out, 84 % efficient (drivers included) | 1.43 V out, 88 % efficient |

`build.py` writes the passives with the PDKs' own symbols: kind `r` is the high-resistance poly resistor
(sky130 `res_xhigh_po_0p35`, 2 kΩ/sq, width fixed by the model; gf180 `ppolyf_u_1k`, 1 kΩ/sq), kind `c` the
MIM capacitor. gf180's resistor models are in the `res_typical` section of `sm141064.ngspice`. In the buck stage the gap to D x VIN is the dead time (SW sits about 0.95 V below
ground on the low side's body diode) plus the switch resistance: the baseline HW_FET and `PWR_FINGER` get
compared on. `tests/designs` checks that the schematics match `build.py`, that `sdl` maps every device, and that
every testbench stays in range.

**Layout.** `ota5t/layout.py <pdk>` builds the routed layout (`ota5t/<pdk>/ota5t.gds`, with its
`ota5t.gds.sdl.json` link) from the schematic through `python/sdl`, for sky130A and gf180mcuD: three rows (pMOS
mirror in one n-well, input pair, tail), every terminal reached by a metal2 stub on a metal3 track per net, ports
as metal3 labels. The router picks, per gate and body contact, the first landing whose stub keeps the metal2
spacing to other nets. Both layouts have no opens or shorts (`sdl.check`), are clean in the PDK's KLayout deck and
Magic DRC, and match the schematic in the KLayout LVS deck and in Magic + netgen (`tests/sdl/test_ota_layout.py`).

Where the PDKs differ (`PROFILE` in `layout.py`):

| | sky130A | gf180mcuD |
|---|---|---|
| Gates | Magic joins them (`conn_gates`) with a met1 bar on top | each gate keeps its own pad; devices are turned 180° so gate stubs run down and S/D stubs up |
| Body | Magic's guard ring (li), an mcon + met1 pad on it | Magic's ring off; one `GUARD_RING` (klayout_gen) per group: around the pMOS pair (n-tap, in the n-well), the input pair and the tail (p-tap) |
| Via pads | 0.32 squares (0.085 around via1) | 0.38 x 0.28 (0.01 around via1, 0.06 at line ends); gate pads 0.34 tall for the metal1 area |

Why not Magic's gf180 guard ring: inside it, a via1 pad on an L 0.5 gate contact can't meet metal1 width,
spacing and area at once, and the pMOS ring breaks NP.12 / PP.3cii in the KLayout deck (Magic's DRC doesn't
check those). Magic's `botc=1` is no way out either: its gf180 cells then put the gate pad 0.226 um from the
source strip (M1.2a 0.23) - hence the 180° turn.

sky130A model bins:

* The OTA tail is L 2: with 2 µm fingers at L 1, the nfet falls into a model bin that ngspice rejects
  (`Dsub = -0.197 is negative`).
* The ngspice models bin on the total W of an instance, up to 100 µm. Larger devices are W ≤ 100 with `m`
  (`build.py` takes an optional seventh field).
* The nfet bin for W 7–100 at L 0.15 rejects 4.5 µm fingers (`Pclm < 0`). The driver's last stage uses 6 µm.

**LDO layout (sky130A).** `ldo/layout.py` builds `ldo/sky130A/ldo.gds` (42 x 38 um) on the OTA's routing scheme
(`ota5t/layout.py`'s `Layout`, subclassed): the pass device is one `PWR_FINGER` (W 400 um, 80 fingers, buses on
met2 + met3, body tied to the source) through an sdl override of the schematic's m = 8 pfets; its drain bus is
the VOUT track and a metal3 strap brings VIN down to the amplifier. The three resistor units stand 0.75 um apart
without Magic's own guard rings, so their urpm merges (a lone `res_xhigh_po_0p35` fails rpm.1 / urpm.1a, finding
25 of [upstream-findings.md](../docs/upstream-findings.md)), with one p-tap ring round the group. No opens or
shorts, clean in the KLayout deck and Magic, matching in both LVS engines (`tests/sdl/test_ldo_layout.py`).

**Buck power-stage layout (sky130A).** `buck/layout.py` builds `buck/sky130A/buck.gds` (234 x 24 um) on the same
routing scheme. Each switch is one `PWR_FINGER` through an sdl override (5 um fingers, as in the schematic; buses on
met2 + met3, body tied to the source): the high side, 2000 um in 400 fingers, on top; the low side, 1000 um in 200
fingers, under it and mirrored, so the two drain buses face each other and are joined across a 1 um gap as SW. The
drivers stand left of the switches, one column per inverter (pMOS in one n-well above, nMOS below), with every
signal track between the rows. VIN and PGND run along the switches' source buses and end on them; the gate pads drop
on metal2 to the PGH and NGL tracks. The single-finger devices have source and drain 0.44 um apart, so the via pads
are 0.26 x 0.32 and the stubs 0.28. No opens or shorts, clean in the KLayout deck and Magic, matching in both LVS
engines (`tests/sdl/test_buck_layout.py`). Left: an HW_FET variant and the switching testbench on the extracted
layout.

**Routed by the router from placement.** The layouts above use a script router per design (hand-set tracks). The
same placements also route with the Route tool's engine alone (`python/route`, [route.md](../docs/route.md)): every
flight line routed, the guard rings that aren't schematic devices tied with one `route_to` each, ports labelled; the OTA on both PDKs,
the LDO and the buck stage come out DRC-clean and LVS-matched in both engines (`tests/route/test_designs.py`), and
the sky130A OTA also when wired click by click as a person would (`tests/route/test_wiring.py`).

**From the `.sch`.** Each design's `.sch` imports directly (Tools > Schematic-driven layout > Import schematic...,
xschem netlists it in batch) to the same devices and nets as its `.spice` (`tests/sdl/test_xschem.py`).

Next: the two-stage Miller OTA (drawn hierarchically, as an input-stage and an output-stage block, and laid out
with the Route tool), bandgap, 6-bit capacitor DAC and mixed-signal top.
