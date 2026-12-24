# Reference designs

The circuits every roadmap milestone is checked on (the REF items in the [roadmap](../docs/ROADMAP.md)). Each one
is built by a script the way a user would build it in KLayout (import the schematic, place, route, check), and the
test suites sign each one off: KLayout and Magic DRC, and LVS in the KLayout deck and in Magic with netgen.

| Design | PDKs | What it shows | Picture |
|---|---|---|---|
| [`ota5t_cc`](#5t-ota-with-matched-arrays-ota5t_cc) | sky130A | **Matched arrays** from the schematic: the input pair and the mirror each one common-centroid CC_ARRAY, with trunks over the units; the constraint checker; LVS with the dummies filtered | [ota5t_cc](../docs/img/designs/ota5t_cc.png) |
| [`ota5t`](#5t-ota-ota5t) | sky130A, gf180mcuD | Schematic import, a routed layout on two PDKs, `GUARD_RING` PCells (gf180mcuD), wiring adopted for Move with routing | [sky130A](../docs/img/designs/ota5t_sky130A.png), [gf180mcuD](../docs/img/designs/ota5t_gf180mcuD.png) |
| [`ldo`](#ldo-ldo) | sky130A (layout) | A `PWR_FINGER` pass device through an override, merged poly resistor units | [ldo](../docs/img/designs/ldo.png) |
| [`buck`](#buck-power-stage-buck) | sky130A, gf180mcuD (layout) | `PWR_FINGER` and `HW_FET` switches, tapered drivers, extracted-layout simulation | [buck](../docs/img/designs/buck.png), [buck_hw](../docs/img/designs/buck_hw.png) |
| [`ota_miller`](#two-stage-miller-ota-ota_miller) | sky130A | Hierarchy: each stage its own cell, a MIM compensation capacitor | [ota_miller](../docs/img/designs/ota_miller.png) |
| [`cdac6`](#6-bit-capacitor-dac-cdac6) | sky130A | A **capacitor DAC**: one MIM CC_ARRAY with a common top plate, block-chessboard pattern, linearity on the extracted layout | [cdac6](../docs/img/designs/cdac6.png) |
| [`bandgap`](#bandgap-reference-bandgap) | sky130A | Hierarchy, common-centroid resistor strings, vertical PNPs | [bandgap](../docs/img/designs/bandgap.png) |
| [`twophase`](#two-phase-non-overlapping-clock-twophase) | sky130A | **Standard cells** from the schematic (`sky130_fd_sc_hd`) placed in a row with their taps next to transistor drivers, routed by the maze router, LVS with the library's netlist | [twophase](../docs/img/designs/twophase.png) |
| [`rtl_box`](#rtl-box-and-the-mixed-signal-top-rtl_box) | sky130A | An **RTL block** hardened by LibreLane and kept as its own file, an analog input stage, separate supplies | [mixed_top](../docs/img/designs/mixed_top.png) |
| [`buck_ctrl`](#buck-with-its-controller-buck_ctrl) | sky130A | The buck stage driven by a hardened PWM controller (milestone M5) | [buck_ctrl](../docs/img/designs/buck_ctrl.png) |

## Signoff health

Each layout's last signoff, read from its receipt (`<top>.signoff.json` next to the GDS, written by
`klayout_tools.verify.receipt`; roadmap VER-8). **Inputs** says whether the GDS or the LVS schematic changed since
that receipt. Refresh the receipts in the pinned image with `scripts/in_image.sh 'python3 tools/verify/audit.py run'`
(about half an hour for all of them; name `design/pdk` to run fewer), then `python3 tools/verify/audit.py` rewrites
this table. `--strict` fails unless every layout has a passing receipt for its current GDS and schematic; CI runs
it on every pull request that touches `designs/`.

<!-- signoff:begin (written by tools/verify/audit.py) -->
| Layout | PDK | KLayout DRC | Magic DRC | KLayout LVS | netgen LVS | Inputs | Signed off |
|---|---|---|---|---|---|---|---|
| `ota5t` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `ota5t` | gf180mcuD | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `ota5t_cc` | sky130A | clean | clean | match | skipped | unchanged | 2026-12-02 `09b35c3e` |
| `ldo` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `ldo` | gf180mcuD | clean | clean | match | match | unchanged | 2026-12-03 `704c0f82` |
| `buck` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `buck` | gf180mcuD | clean | clean | match | match | unchanged | 2026-12-03 `3a454166` |
| `buck_hw` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `7406fa05` |
| `ota_miller` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `bandgap` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `cdac6` | sky130A | clean | clean | match | match | unchanged | 2026-12-03 `7c62f6b1` |
| `twophase` | sky130A | clean | clean | match | match | unchanged | 2026-12-07 `8f8123fe` |
| `mixed_top` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
| `buck_ctrl` | sky130A | clean | clean | match | match | unchanged | 2026-12-02 `09b35c3e` |
<!-- signoff:end -->

The generated analog designs have a schematic, an LVS netlist and a testbench per PDK:

```
designs/<design>/<pdk>/<design>.sch       xschem schematic (written by build.py)
designs/<design>/<pdk>/<design>.spice     LVS netlist, as xschem writes it (lvs_netlist mode)
designs/<design>/<pdk>/tb_<design>.spice  ngspice testbench (paths assume PDK_ROOT=/foss/pdks)
```

`python3 designs/build.py --netlist` rewrites the generated analog schematics and netlists from the device lists in
`build.py` (every pin tied to its net by a label, no wires). Edit those lists to change the generated circuits; a
design may name its PDKs (`"pdks"`, as `ota5t_cc` does). After regenerating a layout with its `layout.py`, run
`python3 tools/route/adopt_designs.py` so its wiring is editable with the routing tools (branch tags only; the
geometry is checked unchanged). The pictures are made by `tools/screenshots/designs_shots.py` (layouts) and
`tools/screenshots/arrays_shots.sh` (KLayout, under Xvfb).

## Simulated performance

| Design | sky130A (tt, 1.8 V, 1 pF) | gf180mcuD (typical, 3.3 V, 1 pF) |
|---|---|---|
| `ota5t`: 5T OTA, nMOS pair W 4 / L 0.5, pMOS mirror W 2 / L 1, tail W 4 / L 2 (nf 2 each) | A0 38.0 dB, UGBW 15.4 MHz, 11.1 µA | A0 43.0 dB, UGBW 10.1 MHz, 7.9 µA |
| `ota5t_cc`: the same circuit with the mirror at W 4 / L 1 | A0 38.5 dB, UGBW 15.5 MHz, 11.2 µA | — |
| `ota_miller`: two-stage Miller OTA | A0 73.9 dB, UGBW 8.51 MHz, PM 66.1° | — |

| Design | sky130A (tt, VIN 1.8 V, VREF 0.9 V) | gf180mcuD (typical, VIN 3.3 V, VREF 1.6 V) |
|---|---|---|
| `ldo`: the 5T OTA (mirror W 8 / L 0.5) driving a pMOS pass device, 400 µm at L min (W 50, nf 10, m 8); feedback through three equal poly units (sky130 `res_xhigh_po_0p35` L 20, gf180 `ppolyf_u_1k` W 1 L 20), one above the tap and two below: VOUT = 1.5 VREF; 1 µF load cap | 1.354 V at 1 mA, 1.348 V at 10 mA (0.69 mV/mA); 4.8 mV/V from VIN 1.7 to 1.98 V; 1 → 10 mA step: 7 mV dip | 2.400 V at 1 mA, 2.393 V at 10 mA (0.69 mV/mA); 1.4 mV/V from VIN 3.0 to 3.6 V; 9 mV dip |

| Design | sky130A (tt, 1.8 V) | gf180mcuD (typical, 3.3 V) |
|---|---|---|
| `buck`: power stage, pMOS high side 2000 µm and nMOS low side 1000 µm at L min (W 100, nf 20, m 20 / m 10), 3- and 2-stage tapered drivers; testbench 5 MHz, D 0.5, about 5 ns dead time, 1 µH / 1 µF, about 100 mA | 0.76 V out, 84 % efficient (drivers included) | 1.44 V out, 88 % efficient (38 mV ripple; drivers at L 0.5) |
| `cdac6`: 6-bit binary capacitor DAC, 63 MIM units of 5 × 5 µm; all 64 codes, VREF 1 V | gain 1.000, DNL and INL below 1e-5 LSB (schematic); extracted layout: gain 0.9933, DNL 0.025 LSB, INL 0.016 LSB (Magic), gain 0.9924, DNL 0.024 LSB, INL 0.015 LSB (kpex) | — |
| `twophase`: two-phase non-overlapping clock, standard cells and transistor drivers; 10 MHz clock, 200 fF per phase | dead time 0.49 ns each way, overlap below 0.4 mV | — |
| `bandgap` | 1.192 V at 25 °C; 5.9 mV peak to peak from −40 to 125 °C | — |

`build.py` writes the passives with the PDKs' own symbols: kind `r` is the high-resistance poly resistor
(sky130 `res_xhigh_po_0p35`, 2 kΩ/sq, width fixed by the model; gf180 `ppolyf_u_1k`, 1 kΩ/sq), kind `c` the
MIM capacitor. gf180's resistor models are in the `res_typical` section of `sm141064.ngspice`. In the buck stage
the gap to D x VIN is the dead time (SW sits about 0.95 V below ground on the low side's body diode) plus the switch
resistance: the baseline HW_FET and `PWR_FINGER` get compared on. `tests/designs` checks that the schematics match
`build.py`, that `sdl` maps every device, and that every testbench stays in range.

sky130A model bins:

* The OTA tail is L 2: with 2 µm fingers at L 1, the nfet falls into a model bin that ngspice rejects
  (`Dsub = -0.197 is negative`).
* The ngspice models bin on the total W of an instance, up to 100 µm. Larger devices are W ≤ 100 with `m`
  (`build.py` takes an optional seventh field).
* The nfet bin for W 7–100 at L 0.15 rejects 4.5 µm fingers (`Pclm < 0`). The driver's last stage uses 6 µm.

## 5T OTA with matched arrays (`ota5t_cc`)

![The matched 5T OTA: the mirror array on top, the input-pair array, the tail](../docs/img/designs/ota5t_cc.png)

The 5T OTA with its two matched pairs laid out as common-centroid arrays: the pMOS mirror (XM3, XM4) on top, the
nMOS input pair (XM1, XM2) under it, the tail (XM5) at the bottom. Each array is a routed CC_ARRAY with a ring of
dummy units and a guard ring, its met3 trunks over the units. The router joins the arrays' trunks and the tail.
The mirror is W 4 rather than the plain OTA's W 2: an array's unit fingers must be at least about 1.2 µm wide for
its routing tracks, and W 2 can't be cut into two such units per device.

**Built as a user would.** `designs/ota5t_cc/layout.py` follows the same steps you take in KLayout
([centroid.md](../docs/guide/centroid.md#in-a-schematic-driven-layout-matched-arrays)):

1. **Import schematic** places the five transistors as Magic PCells. Select the input pair and choose **Make
   matched array from selection** (klayout-tools > More tools > Matched arrays, or the sidebar's folder of that
   name):

   ![The imported OTA, XM1 and XM2 selected, the sidebar's Matched arrays folder open](../docs/img/designs/arrays-select.png)

2. A dialog says what the array will be before anything changes: units sized so each device is a whole number of
   them (W 4 = two units of W 2), the common-centroid pattern (`ABBA`), the trunks over the units, and the array's
   pins on the schematic's nets:

   ![Make matched array: the proposal](../docs/img/designs/arrays-dialog.png)

3. **Make matched arrays from constraints** makes the rest from `ota5t_cc.constraints.yaml` (written by
   `constraints detect`: the pair and the mirror are its `common_centroid` groups). Place the arrays and the tail,
   then **Route all** and **Label ports**. The check is clean, and the sidebar lists each array as one device:

   ![Both arrays made, placed, routed: Check connectivity clean](../docs/img/designs/arrays-made.png)

Each step is one undo step, and **Split matched array** puts a pair back as its two transistors.

**Trunks over the units.** CC_ARRAY's met3 trunks can run left of the array (left, 13.8 x 11.0 µm with its guard
ring) or over the units themselves (right, 9.95 x 11.0 µm). Matched arrays use the second when the array is wide
enough for one trunk per net:

![The input-pair array with its trunks left of the units, and over them](../docs/img/designs/cc_trunks.png)

**Checked.** No opens or shorts. KLayout DRC and Magic DRC are clean, and KLayout LVS matches the schematic, which
has no dummies: before comparing, the deck drops every transistor whose source, gate and drain are on one net
([lvs.md](../docs/guide/lvs.md)). The constraint checker finds nothing: each device is measured by its own letter's
units, so the pair and the mirror are common-centroid, and their symmetry about the column's axis holds. Move with
routing moves an array with its wiring (`tests/matching/test_arrays.py`; the GUI steps in
`tests/gui/test_arrays_gui.py`).

## 5T OTA (`ota5t`)

| sky130A | gf180mcuD |
|---|---|
| ![The routed 5T OTA, sky130A](../docs/img/designs/ota5t_sky130A.png) | ![The routed 5T OTA, gf180mcuD](../docs/img/designs/ota5t_gf180mcuD.png) |

`ota5t/layout.py <pdk>` builds the routed layout (`ota5t/<pdk>/ota5t.gds`, with its `ota5t.gds.kt.json` link) from
the schematic through `python/klayout_tools/schematic`, for sky130A and gf180mcuD: three rows (pMOS mirror in one
n-well, input pair, tail), every terminal reached by a metal2 stub on a metal3 track per net, ports as metal3
labels. The router picks, per gate and body contact, the first landing whose stub keeps the metal2 spacing to other
nets. Both layouts have no opens or shorts (`schematic.check`), are clean in the PDK's KLayout deck and Magic DRC,
and match the schematic in the KLayout LVS deck and in Magic + netgen (`tests/schematic/test_ota_layout.py`). The
wiring carries the Route tool's branch tags (`tools/route/adopt_designs.py`), so Move with routing, Unroute branch
and Remove stubs work on it; on gf180mcuD, Move with routing picks a device together with its guard ring. The
[tutorial](../docs/guide/tutorial-ota5t.md) builds the sky130A layout step by step in KLayout.

Where the PDKs differ (`PROFILE` in `layout.py`):

| | sky130A | gf180mcuD |
|---|---|---|
| Gates | Magic joins them (`conn_gates`) with a met1 bar on top | each gate keeps its own pad; devices are turned 180° so gate stubs run down and S/D stubs up |
| Body | Magic's guard ring (li), an mcon + met1 pad on it | Magic's ring off; one `GUARD_RING` PCell (klayout_tools.gen) per group: around the pMOS pair (n-tap, in the n-well), the input pair and the tail (p-tap). Select one and press Q to resize it |
| Via pads | 0.32 squares (0.085 around via1) | 0.38 x 0.28 (0.01 around via1, 0.06 at line ends); gate pads 0.34 tall for the metal1 area |

Why not Magic's gf180 guard ring: inside it, a via1 pad on an L 0.5 gate contact can't meet metal1 width,
spacing and area at once, and the pMOS ring breaks NP.12 / PP.3cii in the KLayout deck (Magic's DRC doesn't
check those). Magic's `botc=1` is no way out either: its gf180 cells then put the gate pad 0.226 um from the
source strip (M1.2a 0.23) - hence the 180° turn.

## LDO (`ldo`)

![The LDO, sky130A](../docs/img/designs/ldo.png)

`ldo/layout.py` builds `ldo/sky130A/ldo.gds` (42 x 38 um) on the OTA's routing scheme
(`ota5t/layout.py`'s `Layout`, subclassed): the pass device is one `PWR_FINGER` (W 400 um, 80 fingers, buses on
met2 + met3, body tied to the source) through an sdl override of the schematic's m = 8 pfets; its drain bus is
the VOUT track and a metal3 strap brings VIN down to the amplifier. The three resistor units stand 0.75 um apart
without Magic's own guard rings, so their urpm merges (a lone `res_xhigh_po_0p35` fails rpm.1 / urpm.1a, finding
25 of [upstream-findings.md](../docs/reference/upstream-findings.md)), with one p-tap ring round the group. No opens or
shorts, clean in the KLayout deck and Magic, matching in both LVS engines (`tests/schematic/test_ldo_layout.py`).

## Buck power stage (`buck`)

![The buck power stage, sky130A](../docs/img/designs/buck.png)

`buck/layout.py` builds `buck/sky130A/buck.gds` (234 x 24 um) on the same
routing scheme. Each switch is one `PWR_FINGER` through an sdl override (5 um fingers, as in the schematic; buses on
met2 + met3, body tied to the source): the high side, 2000 um in 400 fingers, on top; the low side, 1000 um in 200
fingers, under it and mirrored, so the two drain buses face each other and are joined across a 1 um gap as SW. The
drivers stand left of the switches, one column per inverter (pMOS in one n-well above, nMOS below), with every
signal track between the rows. VIN and PGND run along the switches' source buses and end on them; the gate pads drop
on metal2 to the PGH and NGL tracks. The single-finger devices have source and drain 0.44 um apart, so the via pads
are 0.26 x 0.32 and the stubs 0.28. No opens or shorts, clean in the KLayout deck and Magic, matching in both LVS
engines (`tests/schematic/test_buck_layout.py`).

**On gf180mcuD (REF-2).** `buck/layout.py --pdk gf180mcuD` builds `buck/gf180mcuD/buck.gds` (392 x 28 um) from
`gf180mcuD/buck.spice`. The switches are gf180mcu_tools' `PWR_FINGER` (nfet_03v3 / pfet_03v3 at L 0.28, buses on
metal2 + metal3). The drivers are drawn at L 0.5 instead of the minimum: Magic's gf180 cell at 0.28 has metal1
corners 0.21 um apart (M1.2a). A gf180 gate pad sits 0.43 um from the source and drain contacts, so a metal2
stub from it would break the 0.28 spacing to theirs; each driver's gate pads are joined by a metal1 bar that runs
out past the device's side (the profile's `gate: ext`) and lands there. The pMOS drivers are rotated so their gates
face the signal tracks, the nMOS drivers are not, and each inverter's nMOS is shifted so the two drain stubs of
the output net line up. GUARD_RING PCells go round the pMOS row (VIN) and the nMOS row (PGND), 1.4 um clear of
the devices for the bars. No opens or shorts, clean in the KLayout deck and Magic, matching in both LVS engines.

**With an HW_FET low side (REF-1).**

![The buck stage with an HW_FET low side](../docs/img/designs/buck_hw.png)

`buck/layout.py --waffle` builds `buck/sky130A/buck_hw.gds`. The high
side is the same PWR_FINGER; the low side is one 12 x 13 HW_FET (`power.choice.override`, 999.35 um of gate).
The waffle is mirrored, so its D bus (met3 and met4, at the top) faces the high side's drain bus and joins it on
met3 as SW. Its S bus runs along the bottom, where the PGND track ends. It stands 5 um below the high side, so the
NGL track to its gate pin passes above it. `buck_hw.spice` is `buck.spice` with XMNL at 999.35 um, the W the
waffle draws, because KLayout's LVS deck compares MOS W exactly. The variant has no opens or shorts, is clean in
the KLayout deck and Magic, and matches in both LVS engines (`tests/schematic/test_buck_layout.py`).

Both stages through the power-stage testbench (`sim.power_stage`, [simulation.md](../docs/guide/simulation.md)),
from the schematic and from kpex's C extraction of the layout (Nov 30, 2026):

| Load | Finger: schematic | Finger: layout (C) | Waffle: schematic | Waffle: layout (C) |
|---|---|---|---|---|
| 36 ohm | 88.7 % | 88.3 % | 88.7 % | 88.7 % |
| 9 ohm | 84.2 % | 84.0 % | 84.2 % | 84.3 % |
| 3 ohm | 66.5 % | 66.7 % | 66.5 % | 66.9 % |

The layout's capacitance moves the efficiency by under half a point, and the switch node's edges stay under
0.25 ns. The C view has no resistance, so the metal and contact resistance of the two switch styles, where they
differ, is not in it.

**The RC view.** kpex's RC extraction of the whole stage does not finish: 0.11.1 (the image's) and 0.13.0 (the
PyPI release) both finish LVS, resistance and capacitance extraction in about a minute and then run for more than
30 minutes without writing the netlist (upstream finding 37). Magic's R-C extraction, the one CACE's `--source rcx`
uses, does finish on the whole stage. Through the CACE datasheet (`buck/sky130A/cace/buck.yaml`, tt, 27 °C, 9 ohm,
5 MHz) the schematic and that view give:

| Supply | VOUT: schematic / layout | Ripple: schematic / layout | Efficiency: schematic / layout |
|---|---|---|---|
| 1.62 V | 0.659 / 0.553 V | 4.0 / 62.6 mV | 0.807 / 0.787 |
| 1.8 V | 0.751 / 0.618 V | 6.0 / 43.4 mV | 0.824 / 0.739 |
| 1.98 V | 0.838 / 0.682 V | 4.2 / 28.0 mV | 0.842 / 0.709 |

The extracted resistances (metal, contacts and what Magic sees of the diffusion) cost 2 to 13 points of efficiency,
more at the higher supply, where the current is higher: the C view above, which has no resistance, moves it by under half
a point. The switch node stays above -1.32 V. Left: kpex's RC view (REF-1 stays Partial for it), from the switches
extracted one at a time (VER-5 measured those: PWR_FINGER within 5 % of `ron`, HW_FET within 9 %).

## Two-stage Miller OTA (`ota_miller`)

![The two-stage Miller OTA, sky130A](../docs/img/designs/ota_miller.png)

Open the [top schematic](ota_miller/sky130A/ota_miller.sch) or the
[routed layout](ota_miller/sky130A/ota_miller.gds). SDL keeps the input and common-source output stages as
separate cells. Route connects both stages and the 30 × 30 µm MIM compensation capacitor. The top and both
stages have clean SDL connectivity. The whole layout passes Magic and KLayout DRC and hierarchical LVS
in netgen and KLayout. The [ngspice testbench](ota_miller/sky130A/tb_ota_miller.spice) measures 73.9 dB
DC gain, 8.51 MHz unity-gain bandwidth, and 66.1° phase margin at TT, 1.8 V and a 1 pF load before extraction.

## Bandgap reference (`bandgap`)

![The bandgap reference, sky130A](../docs/img/designs/bandgap.png)

The [top schematic](bandgap/sky130A/bandgap.sch) keeps the 5T amplifier and
the bandgap core as separate layout cells. The core uses vertical PNPs, a 2:1 PMOS output mirror and two
common-centroid strings of identical precision poly resistors in a 6:2 ratio. A startup circuit pulls on the
mirror gate until the output rises. A top-level MIM capacitor compensates the loop.

The [routed layout](bandgap/sky130A/bandgap.gds) passes full-layout Magic and KLayout DRC and hierarchical LVS
in netgen and KLayout. The resistor strings share a guard ring and implant fill.

The [ngspice testbench](bandgap/sky130A/tb_bandgap.spice) gives 1.192 V at 25 °C, with a 5.9 mV peak-to-peak
span from −40 to 125 °C at TT and 1.8 V. It reaches the same operating point after a 10 µs supply ramp into
a 1 pF load. These are schematic simulations.

## 6-bit capacitor DAC (`cdac6`)

![The 6-bit capacitor DAC, sky130A](../docs/img/designs/cdac6.png)

The [schematic](cdac6/sky130A/cdac6.sch) (written by `build.py`) has one `cap_mim_m3_1` of 5 × 5 µm per bit with
`m` = 1, 2, 4 ... 32: 63 units, top plates on `TOP` (to a comparator), each bit's bottom plates on its own pin
`B0` to `B5` (to its switch). There is no termination unit, so full scale is 63/63 of the reference.

[`layout.py`](cdac6/layout.py) draws it as one CC_ARRAY ([centroid.md](../docs/guide/centroid.md)) in the
`block` style with Routing "common top plate": a 9 × 7 grid with every bit's centroid at the centre and at most
four bits in a column. The top plates go on one met5 trunk per channel to a met5 bus above; each bit's bottom
plates go down on met2 trunks under the units to its met3 bus below. CC_ARRAY names its devices A to F, so the
script renames the buses to `B0` to `B5`. The array is drawn flat into the top cell (the units stay Magic's cells)
rather than through Make matched array, which takes MOS devices only. No dummy units: a shorted dummy is a device
the schematic does not have. The [layout](cdac6/sky130A/cdac6.gds) passes Magic and KLayout DRC and LVS in both
engines.

The router's report gives every bit the same coupling to `TOP` per unit (0.92 µm², each unit's own tab over its
own bottom plate). The [testbench](cdac6/sky130A/tb_cdac6.spice) steps the bottom plates through all 64 codes
(10 ns each, 0 or 1 V) and reads `TOP` at the end of each: gain (code 63 over VREF), DNL and INL in LSB. The
schematic is ideal (gain 1.000). `tests/designs/test_cdac6.py` runs the same testbench on Magic's extraction of
the layout with the wiring's capacitance (`verify.signoff.extract_c`): `TOP`'s 24 fF to the substrate lowers the
gain to 0.9933, and the bits' fringe capacitance to `TOP` (3.66 to 3.86 fF per unit) gives DNL 0.025 LSB and
INL 0.016 LSB. kpex (CC mode) on the same layout agrees: it folds each MIM capacitor into the coupling between
its plates' nets, 55.23 to 55.40 fF per unit from each bit to `TOP`, and `TOP` has 26.8 fF to the substrate; the
same testbench gives gain 0.9924, DNL 0.024 LSB and INL 0.015 LSB. The bits' coupling to each other agrees with
Magic's within a few percent. Mismatch between units is not modelled.

## Two-phase non-overlapping clock (`twophase`)

![The two-phase non-overlapping clock, sky130A](../docs/img/designs/twophase.png)

The [schematic](twophase/sky130A/twophase.sch) (written by `build.py`) makes two clock phases that are never high
together from one clock `CLK`, with standard cells of `sky130_fd_sc_hd`: an inverter for `CLKB`, two cross-coupled
`nor2_1` gates, each fed back through a `dlygate4sd3_1` delay gate, and an `inv_2` after each NOR. Each `inv_2`
drives a transistor inverter (pMOS 8 µm in 4 fingers, nMOS 4 µm in 2, minimum L) onto `PH1` or `PH2`. `PH1` is
high while `CLK` is low and `PH2` while it is high. sky130A only: gf180mcuD's xschem has no symbols for its
standard cells.

[`layout.py`](twophase/layout.py) follows the steps in KLayout: import the schematic (the cells come in as cells of
the library, the transistors as Magic PCells), **Place standard cells in rows** (one row, with a tap at each
end), the four transistors in a row under it, route every open with the maze router (the two feedback nets
first), label the ports. The [layout](twophase/sky130A/twophase.gds) passes Magic and KLayout DRC and LVS in both
engines; signoff gives both engines the cells' transistors from the library's SPICE
([schematic.md](../docs/guide/schematic.md#standard-cells)).

The [testbench](twophase/sky130A/tb_twophase.spice) runs a 10 MHz clock into 200 fF on each phase: the dead time
between one phase falling and the other rising is 0.49 ns both ways (`gap12`, `gap21`), and the lower of the two
phases never rises above 0.35 mV (`overlap`).

## RTL box and the mixed-signal top (`rtl_box`)

![The mixed-signal top: the hardened encoder (left) fed by a CMOS input stage](../docs/img/designs/mixed_top.png)

**RTL box.** This example uses a registered 15-to-4 thermometer encoder to demonstrate importing an
xschem RTL instance, placing its pins and hardening it in KLayout. Import the [schematic](rtl_box/sky130A/rtl_box.sch)
or its [SDL netlist](rtl_box/sky130A/rtl_box.spice). Keep the [symbol](rtl_box/sky130A/thermometer.sym) and
[Verilog source](rtl_box/sky130A/thermometer.v) beside the schematic. For the default room size, place
`thermometer_in[14:0],clk` on the left edge starting 16.66 µm above the bottom at a pitch of 3 tracks.
Place `code[3:0]` on the top edge starting 28.75 µm from the left at a pitch of 4 tracks. Harden with a
20 ns clock and 2 ns input and output delays. To try batch repair, drag the top edge up by 2 µm and choose
**Check RTL pins… → Move pins to resized top edge (4)**: the check walks you through each fix in turn. A
LibreLane failure such as too high a utilization is reported in plain words, and **Shrink hardened RTL room...**,
**Set up RTL power grid...** and **Open hardened block in OpenROAD** work on the hardened block. [RTL blocks guide](../docs/guide/rtl-blocks.md)

**Mixed-signal integration example.** The [schematic](rtl_box/sky130A/mixed_top.sch) feeds the
encoder's least significant input from a two-transistor CMOS input stage. The [routed layout](rtl_box/sky130A/mixed_top.gds)
uses separate analog and digital supplies and a common ground. The digital supply lands on a top-level
met4 extension of a generated macro strap. The hardened encoder is not copied into the layout: it is its own file,
`mixed_top.blocks/thermometer.gds`, placed as a KLayout library cell, and the link names it by a path relative to
the layout. Previews and hardening runs stay in `mixed_top.gds.kt/` until a run is accepted. The whole layout
passes Magic and KLayout DRC, and both LVS engines match the top using the encoder's 22 named signal and supply
pins. LibreLane signs off the encoder internals during hardening.

## Buck with its controller (`buck_ctrl`)

![The buck stage with its hardened PWM controller (left)](../docs/img/designs/buck_ctrl.png)

Milestone M5 (RTL-12). The [schematic](buck/sky130A/buck_ctrl.sch) drives the buck
stage (`buck.sch`, through `buck.sym`) from an RTL block, [`pwm_dt.v`](buck/sky130A/pwm_dt.v): a 4-bit counter
compared with a duty code, and the two gate-drive enables registered so that one turns on a clock cycle after the
other turned off. `buck/buck_ctrl.py` builds [the layout](buck/sky130A/buck_ctrl.gds) in about 3 minutes of CPU:
- the stage is drawn by `buck/layout.py` and kept as its own cell;
- the controller's room stands left of the drivers, with its outputs facing their HSON and LSON tracks, and
  LibreLane hardens it; the block is its own file, `buck_ctrl.blocks/pwm_dt.gds`, placed as a library cell;
- the Route tool's engine wires the top, and DVDD lands on a met4 extension of the macro's supply strap.

The top is clean in Magic and the KLayout deck. Both LVS engines match it against `buck_ctrl_lvs.spice`, with
the stage as its own circuit and the controller as a black box by its pins. With the controller's two outputs
swapped in the schematic, LVS fails, as it should. The stage's drivers run from VIN, so the controller's 1.8 V
outputs suit VIN at 1.8 V; a higher VIN needs level shifters.

## Other ways in

**Routed by the router from placement.** The single-cell layouts above use a script router per design (hand-set
tracks). The same placements also route with the Route tool's engine alone (`python/klayout_tools/route`,
[routing.md](../docs/guide/routing.md)): every flight line routed, the guard rings that aren't schematic devices
tied with one `route_to` each, ports labelled; the OTA on both PDKs, the LDO and the buck stage come out DRC-clean
and LVS-matched in both engines (`tests/route/test_designs.py`), and the sky130A OTA also when wired click by click
as a person would (`tests/route/test_wiring.py`). `ota5t_cc` and the hierarchical designs are routed this way.

**From the `.sch`.** Each design's `.sch` imports directly (klayout-tools > Import schematic...,
xschem netlists it in batch) to the same devices and nets as its `.spice` (`tests/schematic/test_xschem.py`).

## Regenerating

From the repository root, with the sky130A toolchain:

```sh
python3 designs/ota5t_cc/layout.py
python3 designs/ota_miller/layout.py /tmp/ota_miller.gds
python3 designs/bandgap/layout.py /tmp/bandgap.gds
python3 designs/cdac6/layout.py                        # designs/cdac6/sky130A/cdac6.gds
python3 designs/rtl_box/mixed_top.py /tmp/mixed_top.gds
python3 designs/buck/buck_ctrl.py /tmp/buck_ctrl.gds
python3 tools/route/adopt_designs.py                  # branch tags on the regenerated wiring
(cd designs/ota_miller/sky130A && ngspice -b tb_ota_miller.spice)
(cd designs/bandgap/sky130A && ngspice -b tb_bandgap.spice)
(cd designs/cdac6/sky130A && ngspice -b tb_cdac6.spice)
python3 -m unittest tests.designs.test_cdac6          # the same testbench on the extracted layout
python3 -m unittest tests.designs.test_hierarchical_signoff tests.matching.test_arrays
python3 tools/screenshots/designs_shots.py            # the pictures in this file
tools/screenshots/arrays_shots.sh
```

## CACE datasheets (roadmap SIM-2)

[CACE](https://cace.readthedocs.io/) (2.13, in the image) characterizes the sky130A designs from their schematics
and, with `--source rcx`, from Magic's R-C extraction of their layouts:

```sh
cd designs/ota5t/sky130A && cace cace/ota5t.yaml --source schematic
cd designs/ota_miller/sky130A && cace cace/ota_miller.yaml --source schematic
cd designs/bandgap/sky130A && cace cace/bandgap.yaml --source schematic
cd designs/ldo/sky130A && cace cace/ldo.yaml --source schematic
cd designs/buck/sky130A && cace cace/buck.yaml --source schematic
cd designs/rtl_box/sky130A && cace cace/mixed_top.yaml --source schematic
```

Each `cace/templates/*.sch` is an xschem testbench placing the design's symbol (`<design>.sym`, generated by
xschem from the schematic's pins); the setup and measurement blocks follow the CACE ota-5t example (Apache-2.0)
in the image. Conditions are the PDK's PVT table (`klayout_tools.sim.pvt`, SIM-7): corners `ss`, `tt`, `ff` (the
bandgap also `sf`, `fs`), 1.62 / 1.8 / 1.98 V, -40 / 27 / 125 °C; `tests/sim/test_datasheets.py` fails when a
datasheet drifts from the table. The Monte Carlo parameters use the `combined` model library (`*_mc.sch`), because
the `ngspice` library's `mc` section loads no device models; the two libraries disagree on the bandgap (upstream
finding 35). The 15-bit encoder in `mixed_top` has no Monte Carlo parameter: that library has no model for its
W 0.36 nfet, so ngspice stops. Its schematic view simulates a gate-level netlist (`rtl_box/sky130A/thermometer_gl.spice`,
the same logic synthesised by yosys with `tools/sim/verilog_gates.py`), because the hardened block has no
schematic of its own.

Results (Dec 3, 2026). The schematic columns cover the full grid, every limit passes; the layout columns run a
reduced grid (`tools/sim/cace_reduced.py`: typical corner, 27 °C, the three supplies; the full grid on a
Magic-extracted netlist takes hours) and the shorter Monte Carlo:

| Design | Parameter | Schematic (min to max) | Layout, Magic R-C |
|---|---|---|---|
| `ota5t` | gain, UGF, PM | 38.8 to 128.6 V/V, 12.1 to 21.7 MHz, 88.4 to 89.4° | 44.6 to 109.8 V/V, 16.1 to 16.7 MHz, 87.8 to 88.7° |
| `ota_miller` | gain, UGF, PM | 2484 to 9235 V/V, 6.7 to 12.1 MHz, 62.1 to 66.4° | 3111 to 7276 V/V, 8.5 to 8.9 MHz, 60.6 to 61.4° |
| `bandgap` | VREF, ripple | 1.165 to 1.209 V, under 4 nV | 1.189 to 1.193 V (Magic C only, below) |
| `ldo` | VOUT, load and line regulation, Iq | 1.346 to 1.350 V, 5.1 to 8.7 mV, 1.9 to 5.3 mV, 12.8 to 38.2 µA | 1.337 V, 16.5 mV, 4.8 mV, 20.1 µA |
| `ldo` | load step 1 to 10 mA: dip, settled | 5.2 to 10.8 mV, 4.6 to 10.8 mV | 15.7 to 20.2 mV, 15.7 to 20.3 mV |
| `buck` | VOUT, ripple, efficiency, SW minimum | 0.63 to 0.87 V, 2.8 to 11.3 mV, 0.79 to 0.87, -1.12 to -0.96 V | 0.55 to 0.68 V, 28 to 63 mV, 0.71 to 0.79, -1.32 to -1.20 V |
| `mixed_top` | errors, clock to output, DVDD current | 0, 0.16 to 0.55 ns, 8.8 to 12.8 µA | 0, 0.64 to 0.91 ns, 45 to 56 µA |

The datasheets' limits are placeholders for a design target. Two were set from the layout runs: the buck's
(ripple 70 mV, efficiency 0.7, against 11 mV and 0.79 for the schematic: the layout's metal resistance costs
about 8 points of efficiency at 9 ohm, which the C view in the table above cannot show) and the encoder's DVDD
current (100 µA: the hardened netlist has its clock tree and buffers, the gate-level one does not). The
Monte Carlo parameters run 20 iterations on the schematic and 5 on the layout; their results are in each run's `parameters/*_mc` folder.

What does not run on the layout:

- `bandgap --source rcx`: Magic segfaults in `extract do resistance` on the bandgap (upstream finding 38; fixed in
  Magic 8.3.719, which the pinned image does not have yet). The layout column is `--source pex`, Magic's extraction
  with capacitance only.
- The Magic-extracted `mixed_top` lists its ports with `AIN` last where the schematic has it first, and CACE's
  testbench connects them by position, so it ran with the clock and the input swapped (15 errors). After CACE's first
  extraction, `tools/sim/subckt_order.py designs/rtl_box/sky130A/cace_netlist/rcx/mixed_top.spice
  designs/rtl_box/sky130A/cace_netlist/schematic/mixed_top.spice mixed_top` gives it the schematic's order, and
  the second CACE run (which skips the extraction while the netlist is newer than the layout) simulates it right.
- The buck's extracted netlist (3572 capacitors and 13833 resistors) needs about 4 GB per ngspice run; use `-j 1`
  on a 16 GB machine. Its two parameters took 1 h 51 min.

The typical rows match the `tb_*.spice` testbenches. The bandgap is measured after start-up rather than with a
DC temperature sweep: the sweep lands on a different DC solution at some temperatures depending on ngspice's
settings, so it is not a reliable measurement of this circuit. `tests/designs/test_cace.py` runs the 5T OTA's AC
parameter and the LDO's regulation parameter. CACE's `runs/`, `cace_netlist/` and `cace_docs/` are generated and
ignored by git.

The signoff suite checks the bundled layouts. The next reference design is the 6-bit capacitor DAC (REF-3).
