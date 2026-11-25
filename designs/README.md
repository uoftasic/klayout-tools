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

On sky130A the tail is L 2: with 2 µm fingers at L 1 the nfet falls into a model bin that ngspice rejects
(`Dsub = -0.197 is negative`).

Next: two-stage Miller OTA, LDO with a large pass device, buck power stage with gate driver, bandgap, 6-bit
capacitor DAC, mixed-signal top.
