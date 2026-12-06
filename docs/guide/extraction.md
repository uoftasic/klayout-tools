# Parasitic extraction (kpex)

klayout-tools extracts parasitics with [kpex](https://iic-jku.github.io/klayout-pex-website) (KLayout-PEX, in
IIC-OSIC-TOOLS), using its 2.5D engine. kpex runs its own KLayout LVS for the connectivity. It then writes a
SPICE subcircuit of the cell with resistor networks (li to met5, vias, contacts) and ground and coupling
capacitance. klayout-tools runs it, reads its result file, and reads the netlist back to report what the power
and matching tools need. This is roadmap item VER-5.

## In KLayout

**klayout-tools > More tools > Extract and save > Extract parasitics (kpex)...** asks for a mode and runs kpex in the background on a
copy of the active cell:

| Mode | What you get | Use it for |
|---|---|---|
| RC | Resistance networks and coupling capacitance | Simulation of power devices, gate drive and matched pairs |
| C | Each net's capacitance to ground, one node per net | A quick look at large layouts |
| CC | Coupling capacitance, one node per net | Crosstalk between nets without the R |

If the cell is linked to a schematic, kpex gets the schematic's netlist. The extracted netlist then follows the
schematic's port order and device names, and kpex checks the device totals and the pins against it.

The netlist is written to `<layout>.kt/pex/<cell>_<mode>.spice`, or to a temporary folder for an unsaved layout.
A summary window lists:

- each net's capacitance, with its ground part and its three largest couplings;
- for each port, the resistance to the device terminals on its net (RC mode);
- anything kpex warned about.

## From Python

```python
from klayout_tools.verify import pex
res = pex.run(gds, "FINGER", work, "sky130A", schematic=spice, mode="RC")
net = pex.Netlist(res["netlist"])
net.port_resistance("S")                 # ohm, port to its device terminals
net.net_capacitance()["G"]["total"]      # fF
pex.mismatch(net, "A_G", "B_G")          # two nets that should match
print(pex.report(net, pairs=[("A_D", "B_D")]))
```

`port_resistance` holds the port at 0 V and puts an equal share of 1 A into each device terminal on the net
(bulk terminals excluded). It returns the power-equivalent resistance, `sum I_k V_k / I^2`. That is how
`power.analysis.ron.ron_metal` and `power.finger.ron_metal` define a FET's metal and contact resistance, so the
two can be compared directly. `pex.job` gives the command, for running kpex in your own background process;
`pex.read` reads the result file kpex writes.

To simulate a testbench with a cell's extracted netlist in place of its schematic, see
[simulation.md](simulation.md).

## Checked against the built-in estimates

Measured on Nov 30, 2026 with kpex 0.11.1, sky130A, RC mode. The `ron` estimates count metal and contacts.

| Structure | kpex R_S + R_D | `ron_metal` estimate | Gate: kpex | Gate: `gate.py` R_eq |
|---|---|---|---|---|
| PWR_FINGER, nfet_01v8, W 40, 5 µm fingers | 7.38 Ω | 7.05 Ω (+5%) | 124 Ω | 98 Ω |
| HW_FET 3 × 3, nfet_01v8 | 1.24 Ω | 1.13 Ω (+9%) | 42 Ω | 27 Ω |

The source and drain resistance agrees within 10%. The test (`tests/pex`) holds it to 15%. The gate resistance
from kpex is 26% to 56% higher than the gate model's. kpex lumps each device's gate into one node, while
`gate.py` spreads it over the channel. Which one is closer is not settled yet: Ron validation (PWR-1) and the
simulation configs (SIM-1) will tell.

A routed CC_ARRAY differential pair (A:4, B:4, 2 × 4, `route=tracks`) extracts with matching resistance on its
A and B nets, within 3%. Its capacitance does not match as closely: the gates differ by 16% (A_G 9.3 fF against
B_G 11.0 fF) and the drains by 5%. The router's track assignment is not symmetric for the gate nets. That is
input for the constraint checker (MAT-2).

The 6-bit capacitor DAC (`designs/cdac6`, CC mode) extracts each MIM capacitor as coupling between its plates'
nets: per unit, each bit's capacitance to `TOP` is within 0.3% of the others' (55.23 to 55.40 fF). Its testbench
on that netlist gives gain 0.9924, DNL 0.024 LSB and INL 0.015 LSB, against 0.9933, 0.025 and 0.016 on Magic's
extraction. kpex puts 26.8 fF from `TOP` to the substrate, Magic 24.1 fF (`tests/designs/test_cdac6.py`).

## Limits

- **Time on large layouts:** RC mode on the whole buck reference (two power FETs of 2000 µm) had not finished
  after 20 minutes. It was single-threaded after the capacitance step. C mode on the same layout took about one
  minute. Extract a power device on its own in RC mode, and the whole design in C mode.
- **Ports:** kpex names the substrate `sky130_gnd` and makes it a port. A MOS bulk pin that only reaches bulk
  terminals (B of an nfet in the substrate) is not a port. A net nothing drives, such as an unconnected guard
  ring, is reported as a warning.
- **Diffusion resistance:** kpex's device terminals sit on the diffusion, so the spreading resistance inside
  the diffusion is not in the netlist. `ron.ron_sd` includes it.
- kpex writes a symmetric MOS's source and drain in either order, so `Netlist.terminals` does not tell them
  apart. Use the net, not the terminal position.
