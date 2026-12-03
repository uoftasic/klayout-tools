# Capacitor-array routing: prior art and how CC_ARRAY compares (MAT-3)

A literature and open-source survey of how capacitor DAC / matched capacitor arrays are routed, set against
`matching/cap_router.py` as of `3b5e3e4`. Written for the next MAT-3 step and REF-3 (6-bit capacitor DAC).

## 1. What the literature agrees on

**Which plate is common.** In a charge-scaling or SAR capacitor DAC the *top* plates are the common node (to the
opamp or comparator, high impedance) and each bit's *bottom* plates go to its own switch/driver (low impedance).
Karmokar et al. (DATE 2022) state the reasoning plainly, with three parasitics per bit *i*:

| Parasitic | Where | Effect |
|---|---|---|
| C_TS,i: top-plate wiring to ground | common node | gain error (attenuates the DAC); keep the common net short |
| C_TB,i: top-plate wiring to bit *i*'s bottom-plate wiring | in parallel with C_i | **ratio error, so INL/DNL**; must be ~0 or proportional to C_i |
| C_BS,i / C_BB: bottom-plate wiring to ground or to other bits | driven nets | no effect on linearity; only load, power and settling |

For a MIM cap the bottom plate carries the larger parasitic to the substrate (the top plate is shielded by it),
which is the other reason the bottom plate goes on the driven side.

**Routing topology** (Karmokar DATE 2022 / TCAD 2023, Lin TCAD 2017, the AnaGlobe patent US10635771):

- *Branch wires* join a bit's adjacent units directly (found with a BFS over same-bit neighbours, every branch
  mirrored to the point-symmetric unit, so the routing itself is common-centroid).
- *Trunk wires* run in vertical channels between columns, only for groups that cannot reach each other by
  branches; groups sharing a channel span share one track. Tracks per channel = bits that need it, usually 1-2 for
  spiral placement, ~5 for a full chessboard at 8 bits.
- *Bridge wires* join a bit's trunks at the array edge nearest the switches (below the array).
- The common top-plate net is a minimum spanning tree: each column strapped, then columns joined.
- Top-plate and bottom-plate wires are kept from overlapping ("non-overlapped routing"), which makes C_TB
  negligible. Where overlap can't be avoided, the older line of work matches it instead: Ho et al. TCAD 2014
  (coupling-aware *length-ratio* matching: each bit's wire length proportional to its weight), PASTEL (Ding TCAD
  2019, parasitic-matching place and route for general ratios), and shielding-based patterns (Lin TCAD 2017,
  US10635771) that put a grounded or bottom-plate shield between top-plate wires and everything else.
- Parallel wires on the critical (MSB) bit to cut R; mainly a FinFET concern, less so for sky130 MIM.

**Placement vs routing.** Chessboard placement (Burcea TCAD 2015) has the best dispersion (lowest random-mismatch
INL/DNL) but the most wire and vias; *spiral* placement (Karmokar) puts most of a bit's units in shared rows and
columns so they connect by branches alone, with the best wiring parasitics and slightly worse INL/DNL; *block
chessboard* (chessboard core for the LSBs, blocks for the MSBs) sits between. The LSBs' matching matters most;
the MSBs set the speed and parasitics.

## 2. What open-source sky130 SAR ADCs do

- **JKU SKY130_SAR-ADC** (Moser/Pretl, 12-bit, github.com/w32agobot/SKY130_SAR-ADC): no per-bit routing at all.
  Each array cell (`adc_array_circuit_{1,2,4,8}`) holds a custom MOM "waffle" cap (0.447 fF unit) *and* its own
  bottom-plate driver and row/column decoder; the only array-wide nets are the common top plate, `vcom`, the
  sample clocks and row/column selects. A thermometer-coded matrix makes every cell alike. Custom MOM, not MIM:
  MIM units are too large for 12 bits.
- **UAH sky130-10-bit-SAR-ADC** and others (Purdue 16-bit, the MPW-6 10-bit with 1024 units per side) use split
  MSBs and switching-order tricks (correlated reverse switching) to cancel gradients at the switching level rather
  than only in placement.
- Neither leans on a generic router; the cap array is a hand- or script-built regular matrix.

## 3. How `cap_router.py` compares

| | Literature / practice | CC_ARRAY now |
|---|---|---|
| Common plate | top plate (comparator side) | **bottom plate**: one met3 sheet, pin `BOT` |
| Per-device plate | bottom plate, to switches | top plate, met4 tab → met5 trunk → met4 bus |
| Same-device neighbours | joined by branches, no trunk | each unit tabs to its column trunk separately |
| Trunks | only where groups can't meet; tracks shared | one per device per column, always |
| Exit side | toward the switches (one edge) | buses above the array |
| C_TB (per-device net ↔ common net) | avoided (non-overlap) or made ∝ C_i | tabs and trunks run over the met3 `BOT` sheet: not reported |
| Reported coupling | C_TB, C_TS (and C_BB for speed) | device ↔ device crossings (`over_other_nets_um2`): the C_BB kind |
| Placements | spiral, chessboard, block chessboard | interdigitated, checkerboard, symmetric, optimized |

What follows from that:

1. **The plate roles are reversed for a DAC.** With `BOT` as the comparator node, the comparator sees the whole
   met3 sheet's parasitic to the substrate (C_TS, gain loss) plus every device's tab and trunk area over the sheet
   (C_TB, adding to each C_i). This is fine for a matched pair whose common node is driven, but not the topology a
   SAR CDAC wants.
2. **The parasitic report measures the harmless coupling.** Device-to-device crossings are between two driven
   nets in a DAC. The number that sets INL/DNL is each device net's coupling to the common net, divided by its
   unit count: equal per unit means no ratio error. In the current topology that is tab + trunk area over the
   met3 sheet. The tabs scale with unit count (good); the trunks don't (one per column per device, length set by
   the lowest unit), so a 1:2:4:8 array gets per-unit parasitics that differ by device. Worth checking whether the
   first column's channel lies outside the sheet, which would make it unlike the others; kpex settles both.
3. **Trunk count limits the patterns.** `min_pitch` grows 3.2 um per device per channel, so a chessboard-like
   binary array pays a wide channel in every column. Branch connections between same-device neighbours and shared
   tracks (Karmokar's Algorithm 1) would cut that, and spiral placement would let most units need no trunk.

## 4. Suggested direction

**Status (Dec 3, 2026):** the common-top-plate mode, the per-device report and the spiral and block-chessboard
patterns are built ([centroid.md](../guide/centroid.md#routing-mim-capacitor-arrays-mat-3)). The dummy option is
`dummy_tie` in both modes. Not done: branch wires between same-device neighbours (in the top-plate mode they would
cross under the common trunk; the column trunks under the units take their place), and a kpex check. REF-3
(`designs/cdac6`) on Magic's extraction with capacitance: gain 0.9933, DNL 0.025 LSB, INL 0.016 LSB.

- **Add a "common top plate" mode for DACs** (keep the current mode for matched pairs). Top plates joined on a
  met5 mesh over the plates (via4 on the met4 tabs, as now); bottom plates per device on met3, same-device
  neighbours abutted or bridged on met3, trunks on met3/met2 in the channels, exiting at the bottom edge toward
  the switch bank. Keep the met5 mesh off the met3 trunks (non-overlap), so C_TB stays near zero.
- **Report per device:** coupling to the common net (and per unit), common net to substrate, and device-to-device
  only as a speed/load figure. Then `kpex` on REF-3 to check the estimate.
- **Add spiral and block-chessboard patterns** to the pattern core, scored by dispersion as the others are, and
  route with branches first, trunks only between groups.
- **Dummies** in a top-plate-common DAC: bottom plates to a fixed potential, top plates either grounded or on the
  common net for an even edge environment (the latter adds to C_TS); make it an option, as `dummy_tie` is now.
- Longer term, a cell with its switch built in (the JKU approach) avoids per-bit routing entirely for
  thermometer-coded arrays; that is a different generator, not a router option.

## Sources

- N. Karmokar et al., "Constructive Common-Centroid Placement and Routing for Binary-Weighted Capacitor Arrays,"
  DATE 2022 ([pdf](https://past.date-conference.com/proceedings-archive/2022/pdf/0504.pdf)); journal version
  TCAD 2023, adds split DACs ([UMN](https://experts.umn.edu/en/publications/constructive-placement-and-routing-for-common-centroid-capacitor-/)).
- N. Karmokar et al., minimum unit capacitance under mismatch and noise, DATE 2023
  ([pdf](https://past.date-conference.com/proceedings-archive/2023/DATA/911.pdf)); thesis "Automated layout of
  analog arrays in advanced technology nodes," UMN 2024
  ([link](https://conservancy.umn.edu/items/8e120072-3764-41dd-ae92-6ced8ad7c793)).
- M. P.-H. Lin et al., "Parasitic-Aware Common-Centroid Binary-Weighted Capacitor Layout Generation Integrating
  Placement, Routing, and Unit Capacitor Sizing," TCAD 2017; and "Parasitic-aware sizing and detailed routing for
  binary-weighted capacitors in charge-scaling DAC," DAC 2014
  ([NYCU](https://scholar.nycu.edu.tw/en/publications/parasitic-aware-sizing-and-detailed-routing-for-binary-weighted-c/)).
- US10635771B2, "Method for parasitic-aware capacitor sizing and layout generation"
  ([Google Patents](https://patents.google.com/patent/US10635771)).
- K.-H. Ho et al., "Coupling-Aware Length-Ratio-Matching Routing for Capacitor Arrays," TCAD 2014.
- Y. X. Ding et al., "PASTEL: Parasitic Matching-Driven Placement and Routing of Capacitor Arrays with
  Generalized Ratios in Charge-Redistribution SAR-ADCs," TCAD 2019.
- F. Burcea et al., "A New Chessboard Placement and Sizing Method for Capacitors in a Charge-Scaling DAC," TCAD 2015.
- V. Tripathi and B. Murmann, "Mismatch Characterization of Small Metal Fringe Capacitors," TCAS-I 2014.
- JKU 12-bit SAR ADC: [github.com/w32agobot/SKY130_SAR-ADC](https://github.com/w32agobot/SKY130_SAR-ADC);
  UAH 10-bit: [github.com/UAH-IC-Design-Team/sky130-10-bit-SAR-ADC](https://github.com/UAH-IC-Design-Team/sky130-10-bit-SAR-ADC).

Lin 2013/2017, Ho, PASTEL and Burcea are summarised from how Karmokar cites them and from abstracts; only the
DATE 2022 paper was read in full.
