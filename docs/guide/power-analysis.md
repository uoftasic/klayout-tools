# HW_FET analysis tools

Numbers you can do research with, computed from the generator's own geometry.

**Which numbers to trust (PWR-1, Dec 3, 2026).** `finger.ron_sd` agrees with Magic `extresist` within -7 to +18 % on
finger FETs up to W 200, and `ron_metal` with kpex within 4-14 %, so the PWR_FINGER figures are validated. HW_FET's
`ron_sd` is 27 % (S) and 49 % (D) below `extresist` on the 4x4 array and has no second opinion for its diffusion:
Elmer is not in the pinned image (`ElmerSolver` is absent; gmsh and openEMS are there, and neither solves DC current
flow). The comparison is rerun with the diffusion in both devices
[below](#the-comparison-with-the-diffusion-pwr-1); its HW_FET figures are a lower bound on Ron.

## Metal resistance: `ron`

```
PYTHONPATH=python python3 -m klayout_tools.power ron nx=4 ny=4 P=4 [runner_style=planes] [--pixel 0.1] [--heatmap map.png]
```

`ron.ron_metal(WaffleParams)` returns R_S, R_D (metal only, ohm) and the
licon contact term:

- **The mesh.** Every metal from li to met5 is rasterized into square
  pixels: one node each, with 1/R_sheet to each neighbour. Every cut
  layer joins the pixels above and below with (cut area in the pixel /
  one cut's area) / R_cut.
- **The currents.** The S and D pins are grounded, and every S (D) square
  injects an equal share of 1 A at the li over its licon cuts. This
  assumes the channel dominates, so the squares carry equal current.
- **The result.** R_net = Σ I_k V_k / I², the resistance that dissipates
  the same power. The licon contacts add Σ I_sq² R_c / n_cuts.
- **Resistance values.** They are Magic's sky130A extraction values (from
  the PDK's tech file): li 12.8, met1/met2 0.125, met3/met4 0.047, met5
  0.029 ohm/sq; mcon 9.3, via 4.5, via2/via3 3.41, via4 0.38, licon 185
  (n) / 585 (p) ohm per cut.
- **Safety checks.** A pixel coarse enough to short S to D, or an S/D
  square cut off from its pin, is refused.

![current density, 4x4 diag45](../img/hw_ron_4x4.png)

sky130 nfet_01v8, P = 4 um, 0.1 um pixels:

| nx = ny | runners | R_S | R_D | R_S + R_D | licon |
|---|---|---|---|---|---|
| 2 | diag45 | 0.380 | 0.317 | 0.696 | 1.597 |
| 4 | diag45 | 0.165 | 0.154 | 0.319 | 0.404 |
| 6 | diag45 | 0.136 | 0.132 | 0.268 | 0.180 |
| 4 | planes | 0.084 | 0.082 | 0.166 | 0.404 |
| 4 | staircase | 0.214 | 0.192 | 0.406 | 0.404 |

Validation (`tests/power/test_ron.py`):

- **Analytic strips.** A 10 x 1 um met1 strip with current injected at
  the end, and uniformly along it, is within 2 % of Rs·L/W and Rs·L/3W.
- **Via array.** Four vias between met1 and met2 give 4.5/4 ohm.
- **Mesh convergence.** The HW_FET result at 0.1 um and at 0.05 um
  pixels agrees within 5 %.
- **Not done yet.** The comparison with Magic `extresist` that the plan
  asks for. The model also leaves out the diffusion under each square and
  any current crowding toward the gates.

### Validation against Magic extresist (PWR-1, in progress)

`tools/power/gate_resistance.py --net S --channel` (and `--net D`) runs Magic's extresist on a FET's source or
drain net and reports R_elmore, the effective resistance from the pin with equal current from every device's
source (drain) terminal, the quantity `ron` computes. Against it, `ron` as above (metal, plus the licon contact
estimate) reads 16-25 % low on finger FETs and about 4x low on HW_FET: it leaves out the source/drain diffusion
between the channel and the contacts, which is small along a finger's contact strip and large across a waffle
square, whose contacts sit in its middle.

`ron.solve_with_diffusion` (`ron.ron_sd` for HW_FET, `finger.ron_sd` for PWR_FINGER) adds it: the diffusion
outside the channel as a sheet of its own (ndiff 120, pdiff 197 ohm/sq), licon cuts joining it to li, and the
current entering one pixel from the gate edges, spread by edge length. Its R_S and R_D include diffusion,
contacts and metal. nfet_01v8, L 0.15 um, 0.05 um pixels (Nov 30, 2026):

| Device | `ron_sd` S / D (ohm) | extresist S / D (ohm) | old `ron` + contacts, per side |
|---|---|---|---|
| PWR_FINGER W 40, 10 x 4 um | 4.94 / 4.71 | 4.42 / 4.01 | 3.62 / 3.51 |
| PWR_FINGER W 85.2, 17 x 5 um | 2.27 / 2.28 | 2.31 / 2.29 | 1.75 / 1.73 |
| PWR_FINGER W 85.2, 43 x 2 um | 2.43 / 2.43 | 2.22 / 2.21 | 1.86 / 1.86 |
| PWR_FINGER W 200, 40 x 5 um | 0.99 / 0.97 | 0.99 / 1.05 | 0.77 / 0.76 |
| PWR_FINGER W 628.2, 126 x 5 um | 0.31 / 0.31 | 0.60 / 0.60 | 0.25 / 0.25 |
| HW_FET 4x4, met1_mesh (W 85.2) | 1.01 / 1.00 | 1.39 / 1.94 | 0.37 / 0.36 |

The finger FETs agree within -7 to +18 % up to W 200. At W 628 the model is half of extresist, but that is
where the current leaves, not the metal: `ron` grounds the whole pin shape (a finger FET's 62 um met2 bus, as if
wired along its length), extresist only the label in its middle. With the ground at the label instead, the model
gives 0.628 / 0.629 ohm against 0.599 / 0.603 (+5 %). Which one a design sees depends on how the bus is
connected; the two must just match when they are compared. One gap is open:

- **HW_FET.** The model is 27 % (S) and 49 % (D) below extresist, and extresist's S and D differ although the
  waffle is symmetric. The model converges with the pixel (0.88, 1.01, 1.04 ohm at 0.1, 0.05, 0.035 um), so the
  gap is not the mesh, nor the pins (its pins are 3.2 um pads; grounding the label points gives 1.03 / 1.02).

**A third opinion: kpex (Nov 30, 2026).** kpex's 2.5D engine ([extraction.md](extraction.md)) extracts metal,
vias and contacts but no diffusion: its device terminals sit on the diffusion. So it checks the part of `ron`
without the diffusion, `ron_metal` plus its contact term. Both use equal current per device terminal; kpex
grounds the port at its label. Per device, S + D:

| Device | kpex | `ron_metal` + contacts | Difference |
|---|---|---|---|
| PWR_FINGER W 40, 10 × 4 um | 7.44 ohm | 7.13 ohm | +4 % |
| PWR_FINGER W 85.2, 17 × 5 um | 3.66 ohm | 3.47 ohm | +5 % |
| PWR_FINGER W 85.2, 43 × 2 um | 3.97 ohm | 3.72 ohm | +7 % |
| PWR_FINGER W 200, 40 × 5 um | 1.75 ohm | 1.53 ohm | +14 % |
| PWR_FINGER W 628.2, 126 × 5 um | 1.13 ohm | 0.49 ohm | the bus grounded at the label, as above |
| HW_FET 4x4 | 0.79 ohm (S 0.40, D 0.38) | 0.72 ohm | +9 % |

The metal and contact part agrees within 4–14 % in a solver that shares nothing with `ron`. kpex finds the waffle
symmetric (S 0.40, D 0.38). So the HW_FET gap to extresist lies in the diffusion and contact crowding inside the
squares, and so does extresist's own S/D difference. There, `ron_sd` adds 0.62 ohm per side and extresist 1.0
to 1.6. A rough transmission-line estimate of one square, which is not independent enough to settle it, lands
nearer `ron_sd`. The estimate uses 111 licon cuts nearly filling a 3.85 um square, a contact transfer length of
about 0.4 um, and 0.155 um of diffusion between gate and contacts, and gives about 0.6 ohm per side for the 4x4.
An independent check of the diffusion (Elmer) is still the missing piece.

Until it is explained, every HW_FET Ron figure on this page is provisional, and so is the HW_FET vs PWR_FINGER
comparison; the diffusion it left out costs HW_FET more than PWR_FINGER. `tests/power/test_finger.py` holds the
small finger FET to extresist within 25 %.

## Gate RC: `gate`

```
PYTHONPATH=python python3 -m klayout_tools.power gate nx=4 ny=4 P=4 [--rdrive 50] [--cox 8.4] [--compare maps.png]
```

`gate.gate_delay(WaffleParams)` meshes the gate net the same way:

- **The network.** Poly at 48.2 ohm/sq, poly contacts at 152 ohm per
  cut, then li, mcon and the met1 strap. Every poly pixel over the
  channel carries C_ox × its area to the source.
- **The drive.** The G pin is driven with a 1 V step, optionally through
  a driver resistance.
- **The outputs.** Elmore delays (one sparse solve) for every channel
  pixel, t50 and t90 from a backward-Euler transient, and
  `export_spice()` for ngspice.
- **About C_ox.** The default is the device's (`gate.cox_of`). For sky130's
  1.8 V devices it is 8.4 fF/um², ε_ox / t_ox for a ~4.1 nm oxide (the
  models' toxe, 4.15 and 4.23 nm, gives 8.3 and 8.2). The 5 V gate devices,
  `g5v0d10v5` and the `g5v0d16v0` LDMOS, take the rule table's `cox`:
  2.94 to 2.98 fF/um², from the models' 11.6 to 11.75 nm toxe. `--cox`
  overrides it. C_ox scales every time equally, so the comparison between
  straps doesn't depend on it.

![Elmore delay maps, met1 mesh vs frame only](../img/hw_gate_straps.png)

nfet_01v8, 4 x 4, P = 4 um, C_gate 0.107 pF, ideal driver:

| gate strap | Elmore min..max | t90 min..max |
|---|---|---|
| met1_mesh | 0.40..2.18 ps | 1.24..4.90 ps |
| frame_only | 1.17..14.6 ps | 1.99..29.9 ps |

With the frame-only strap, the gates in the middle of the array turn on
about 6x later than with the met1 mesh, because the poly is the only path
to them.

Validation (`tests/power/test_gate.py`):

- **RC line.** A uniform poly RC line's Elmore delay is within 3 % of
  RC/2.
- **Gate capacitance.** C_gate = W·L·C_ox.
- **Against ngspice.** The Python t50 and t90 agree within 6 % with
  ngspice on the exported deck. Backward Euler runs a few percent slow.

### The same for PWR_FINGER: `gate --finger`

```
PYTHONPATH=python python3 -m klayout_tools.power gate --finger W=85.2 w_finger=2 [device=pfet_01v8] [l=0.15]
```

`gate.finger_delay()` meshes the finger FET that `finger.build` draws: its poly fingers, their contacts, Magic's
li and met1 gate bar, the generator's met1 strap and the gate pad, which is the pin. Every result has `R_eq_ohm`, the mean
Elmore delay over the gate capacitance: the mean transfer resistance from the pin, the same quantity as
`tools/power/gate_resistance.py`'s R_elmore. With the HW_FET figures from [hw-fet.md](hw-fet.md#limits), at the
same total width (nfet_01v8, L 0.15 um, Nov 30, 2026):

| Device | W (um) | C_gate (pF) | `gate`: R_eq (ohm) | extresist: R_elmore (ohm) |
|---|---|---|---|---|
| HW_FET 4x4, met1_mesh | 85.2 | 0.107 | 15.3 | 22.8 |
| HW_FET 4x4, frame_only | 89.7 | 0.113 | 79.3 | 85.2 |
| PWR_FINGER, 17 fingers of 5 um | 85.2 | 0.099 | 47.1 | 61.0 |
| PWR_FINGER, 43 fingers of 2 um | 85.2 | 0.099 | 14.7 | 16.3 |
| HW_FET 10x10, met1_mesh | 628.2 | 0.792 | 3.68 | 4.55 |
| HW_FET 10x10, frame_only | 668.7 | 0.843 | 62.1 | 61.8 |
| PWR_FINGER, 126 fingers of 5 um | 628.2 | 0.729 | 16.7 | 19.4 |
| PWR_FINGER, 314 fingers of 2 um | 628.2 | 0.728 | 26.9 | 29.4 |

The model reads 8-23 % below extresist on every finger FET (extresist puts each device's gate at one node, so it
adds the poly path to it; the model spreads the gate over the channel), and the two rank the devices the same
way. At 628 um, HW_FET's met1 mesh drives its gates through about a fifth of the finger FET's resistance; the
finger FET's single met1 gate bar, fed from one end, sets its figure, so narrower fingers (more of them along
the bar) do worse there. `tests/power/test_finger.py` checks C_gate and that R_eq stays within 30 % below
extresist.

`gate_resistance.py` flattens the cell first and keeps only the top cell's labels: a hierarchical cell's inner
labels (each Magic device cell has its own G) became ports too and shorted the gate bar, which made a finger
FET's figure look 10-20x too good.

## Any net: pad to devices (PWR-3)

`ron` and `gate` above solve one HW_FET or PWR_FINGER. `power.analysis.net` solves any net of a layout linked
to its schematic, from a pad to the device terminals on the net, with the same mesh and heatmap:

```
PYTHONPATH=python python3 -m klayout_tools.power net designs/buck/sky130A/buck.gds VIN --current XMPH.S=0.2
VIN: R 1.107 ohm from the pad (1 terminals, 0.05 um pixels)
  XMPH         S      221.3 mV
```

**What goes in:**
- **The net:** its shapes, from the connectivity check's extraction (li to met5 and the cuts). Poly and its
  contacts are added when gates are on the net.
- **The terminals:** the device terminals on the net, from the schematic link.
  - A MOS source or drain strip takes its current at its licon cuts, on li.
  - A gate takes it on the poly over its channel.
  - PWR_FINGER and HW_FET take it along their bus, the net's metal on their pin's layer inside the device,
    because their fingers or squares feed the bus all along.
  - Body ties carry no current and are left out (`bulk=True` keeps them).
- **The pad:** the net's port label, or `--pad x,y`.
- **The pixel:** the finest that keeps the mesh under three million nodes, unless `--pixel` sets it.

**What comes out:**
- `R`: the power-equivalent resistance from the pad, with 1 A shared equally between the terminals.
- Each terminal's voltage. With `--current INST.TERMINAL=A` that is the IR drop for those currents; a
  device's current is split between its strips.
- `--heatmap`: the current density per layer.
- `--gate`: Elmore delays over a gate net's routing. Each device's gate capacitance (C_ox × W × L, as in
  `gate`) goes into its gate terminals, and the solved voltages are the delays `sum R_kj C_j`. The driver's
  own resistance is not included: add R_driver × C_total.

In Python, `net.net_resistance(layout, top, sidecar, table, net, pad, currents, pixel, heatmap)` and
`net.gate_delays(...)`. sky130A only, like `ron`.

**The buck reference (Nov 30, 2026):**
- **VIN:** the port label sits at one end of the high side's source bus: 2 µm of met2 and met3 along the 194 µm
  switch. Fed uniformly by the fingers, that bus is 1.1 Ω from the pad, the R_sq·L/3W of a bus fed along its
  length (the test holds it to 15 %). That is 221 mV at 200 mA before the switch: a pad, or a wider bus, in the
  middle would cut it to a quarter.
- **PGH:** the routing from the last driver stage to the high side's gate pad adds 45 ps for its 2.5 pF.
- **H2:** the next stage's gates see 9–12 ps over 0.14 pF.

`tests/power/test_net.py` checks the bus formula, the linearity of the IR drop, the gate capacitance and the
missing-pad error.

## EM and IR from simulated currents (PWR-4)

`power.analysis.em` puts a simulation's device currents on a net of the layout, with the solve above:

```python
from klayout_tools.sim import power_stage as ps
from klayout_tools.power.analysis import em
points, _ = ps.sweep(stage, [3], work, ps.Point(currents=True))     # every MOS terminal's avg, RMS, peak
r = em.check(layout, top, sidecar, table, "VIN", points[0]["currents"], em.load_limits("em.json"))
print(em.report(r))
em.to_rdb([r], "em.lyrdb", "buck")                                  # violations as KLayout markers
```

- **Currents:** `sim.currents` saves each MOS's drain current in the testbench (`.options savecurrents`) and
  measures its average, RMS and largest magnitude over the window. The source takes the same current; gate and
  body currents are left out. `Point(currents=True)` does it in `sim.power_stage`, and any testbench can use
  `sim.currents.probes` directly.
- **IR drop:** each terminal's voltage from the pad at the peak currents.
- **Density:** per layer, from the average current (electromigration) and from the RMS current (heating), in
  mA per µm of width. The largest value is reported with its location, leaving out 1 µm around the pad
  (`pad_halo`): the pad is a label's box, where the current converges as it wouldn't into a real pad.
- **Limits:** a JSON file the designer gives, with `avg_mA_per_um` and `rms_mA_per_um` per layer and a
  `source`. The open PDKs publish no EM limits, so none are built in, and every report says they are
  unverified. Each region over a limit is a box, and `to_rdb` writes them as markers.
- **Directions:** the currents are magnitudes, all flowing between the pad and the terminals. ngspice's sign
  of `[id]` doesn't give the direction reliably: both buck switches read positive. That is right on a supply or
  ground net. On a net that devices both feed and draw from, such as a switch node, the IR drop is an upper
  bound.

**The buck reference at 200 mA (3 Ω):**
- The high side draws 101 mA on average, 144 mA RMS and 243 mA peak.
- **VIN:** on its 2 µm source bus that is 44 mA/µm on met3 and 16 mA/µm on met2 on average, split by their
  sheet resistance as a hand calculation gives (37 and 14 away from the pad). The IR drop to the switch at the
  peak is 269 mV.
- **PGND** is similar: 135 mV peak IR drop.
- With any limit of a few mA per µm, the bus is an order of magnitude too narrow for this current. The 2 µm bus
  width suits the reference's 100 mA load only for a short time.

`tests/power/test_em.py` checks the probes, the split between met2 and met3 against that hand calculation,
the limits and markers, and that the high side's simulated current plus the drivers' equals the input
current.

## Where the power goes: `loss` (PWR-6)

`loss` simulates a testbench and puts each device's average power, and its power density, on the linked layout:

```sh
python3 -m klayout_tools.power loss designs/buck/sky130A/buck.gds \
    --testbench designs/buck/sky130A/tb_buck.spice --from 10u --to 20u --rdb power.lyrdb
```

```text
x1 dissipates 12.5 mW on average from 10 us to 20 us
instance                      power    part        W/mm2   box (um)
XMPH                        6.24 mW   50.0%        6.489   (1.41,3.46;193.7,8.46)
XMNL                        6.19 mW   49.6%        12.85   (1.41,-8.46;97.7,-3.46)
XMHP3                       20.3 uW    0.2%       0.5583   (-25.56,3.7;-19.51,9.7)
...
```

`--rdb` writes a marker database: open it in KLayout with **Tools > Marker Browser**, where every instance is a box, in
categories by density.

- **Power.** The simulation runs on a copy of the testbench in which the cell has a 0 V source in series with every
  device terminal (`sim.device_power`). A device's power is the sum of voltage times current over its terminals, so it
  holds for MOS devices with their junctions, resistors, BJTs and standard cells on both PDKs. The devices add up to
  the power into the cell's ports. For the buck above, the testbench's input power minus its output power is 12.47 mW.
- **Window.** `--from` and `--to` should span whole periods of a settled circuit, so the energy stored in capacitances
  cancels. The default is the second half of the simulation. The report says so when the two halves of the window
  differ by more than 10 %.
- **Layout.** Copies of a device (`m` > 1) share its power equally. A matched array gets the power of its devices, and
  a block kept as a cell that of what is in it. Devices without an instance in the layout are listed.
- **Density** is over the box around the instance's diffusion (its polysilicon for a resistor), without the guard ring.
  That is where the heat starts. There is no thermal model: how it spreads in the substrate is not computed.
- **Testbench.** It needs a transient (`tran` or `run` in its control block, or `.tran`), and an instance of the cell,
  which may be inside the testbench's own subcircuits. Only the first transient counts. With several instances of the
  cell, the one that dissipates most is mapped, or the one `--instance` names.
- **Schematic only.** Wiring losses are not included; [EM and IR](#em-and-ir-from-simulated-currents-pwr-4) covers the
  metal.

In Python: `power.analysis.loss.run`, `report` and `to_rdb`. `tests/power/test_loss.py` checks resistor circuits whose
power is known by hand, and the two-phase clock, whose output drivers dissipate C·V²·f.

## Design-space sweep: `sweep`

```
KMP_PDKS=sky130A PYTHONPATH=python python3 -m klayout_tools.power sweep --P 0,4,6 --nx 2,4,8 -o out
```

For every P × nx × runner set, `sweep.point()` reports:

- **Geometry.** W, the drawn area (bounding box, with guard ring and
  buses), the drawn W/area, and the core W/area (the nx·ny·P² array
  alone).
- **Ron.** r_ch/W + R_metal + the licon contacts. r_ch comes from
  ngspice with the PDK's tt models, in the linear region at the device's
  gate drive (`sweep.gate_drive`, the rule table's `vdd`: 1.8 V for the
  1.8 V devices, 5 V for the 5 V gate devices `g5v0d10v5` and the
  `g5v0d16v0` LDMOS) and Vds = 50 mV: 657 Ω·µm for nfet_01v8 at L = 0.15.
- **Qg.** q_g × W, where q_g is the model's full gate charge, measured
  by charging the gate from a constant current: 2.24 fC/µm. That agrees
  with the 8.4 fF/µm² C_ox estimate used by the gate RC model, which
  predicts 2.27.
- **Figures of merit.** Ron × area and Ron × Qg (with `wiring=True`, Qg also counts the gate wiring: [below](#qg-with-the-gate-wiring-pwr-13)).

The baseline is Magic's multi-finger device of the same total W (fingers
about 5 um wide, with guard ring): its drawn area, and a channel-only
Ron. That favours the finger FET, because its metal isn't counted.

![sweep](../img/hw_sweep.png)

What the sweep shows (nfet_01v8, L 0.15, diag45):

| P (um) | nx | runners | W (um) | W/area drawn | W/area core | finger W/area | Ron·A (mΩ·mm²) | finger, channel only |
|---|---|---|---|---|---|---|---|---|
| 2.18 (min) | 8 | met3,met4 | 188 | 0.21 | 0.62 | 1.37 | 4.09 | 0.48 |
| 4.00 | 8 | met3,met4 | 392 | 0.20 | 0.38 | 1.43 | 4.04 | 0.46 |
| 6.00 | 8 | met3,met4 | 616 | 0.17 | 0.27 | 1.45 | 5.25 | 0.45 |
| 5.76 (min) | 8 | met3,met4,met5 | 589 | 0.13 | 0.28 | 1.45 | 6.65 | 0.45 |

- **W per area is worse than the finger device.** In this generator,
  HW_FET has a lower W/area than Magic's multi-finger device even in the
  core. Its W/area ≈ 2(P − N)/P², and P cannot go below 2.18 um because
  the S/D runners need that pitch (5.76 um with met5). That is the main
  thing the ISPSD 2008 comparison depends on, and the open question for
  the plan.
- **Periphery.** At nx ≤ 8 the guard ring and buses take most of the
  drawn area, so the drawn W/area keeps rising with nx.
- **Ron·Qg.** It is nearly flat (1.5–2.0 mΩ·nC), because Ron and Qg both
  scale with W. It rises slowly with W as the metal's share grows.
- **Not yet a fair Ron·area comparison** in this table: the finger column
  counts the channel only. The next section gives the fair one.

## The fair baseline: a metallised finger FET (`finger`)

`finger.build()` draws the multi-finger device the way a power FET is laid out: Magic's own
device (sky130_magic, guard ring, gates joined on top), the met1 over every source/drain strip widened to 0.26 um
for via1, a via1 row along each strip, a met2 finger over it, source fingers up to a source bus above the device
and drain fingers down to a drain bus below (met2, or met2 + met3 with a via2 array). It is clean in the KLayout
deck and in Magic (`tests/power/test_finger.py`). `finger.ron_metal()` runs the same network solve as HW_FET
(`ron.solve`: each strip injects an equal share at its licon cuts, the buses are the pins, the same licon model),
so Ron × area now compares like with like. `sweep` uses it as the baseline (`finger_Ron`, `finger_Ron_area_*`;
the old channel-only figure is `finger_Ron_area_ch`).

nfet_01v8, L 0.15, Vgs 1.8 V; HW_FET met3/met4 runners at the smallest P (2.18 um); finger FET with 5 um fingers,
2 um met2+met3 buses, at the same W:

| HW_FET | W (um) | HW W/area | finger W/area | HW Ron (Ω): ch / metal / contacts | finger Ron (Ω): ch / metal / contacts | HW Ron·A | finger Ron·A (mΩ·mm²) |
|---|---|---|---|---|---|---|---|
| nx 8, diag45 | 188 | 0.21 | 0.85 | 4.590: 3.491 / 0.417 / 0.681 | 5.142: 3.491 / 0.296 / 1.356 | 4.09 | 1.14 |
| nx 16, diag45 | 794 | 0.36 | 0.91 | 1.326: 0.827 / 0.325 / 0.175 | 1.227: 0.827 / 0.070 / 0.330 | 2.97 | 1.07 |
| nx 16, planes | 794 | 0.36 | 0.91 | 1.126: 0.827 / 0.124 / 0.175 | 1.227 | 2.52 | 1.07 |
| nx 16, planes, P 4 | 1668 | 0.29 | 0.92 | 0.528: 0.394 / 0.109 / 0.026 | 0.585: 0.394 / 0.033 / 0.158 | 3.08 | 1.06 |
| nx 24, planes | 1818 | 0.43 | 0.92 | 0.548: 0.361 / 0.109 / 0.078 | 0.537: 0.361 / 0.031 / 0.145 | 2.30 | 1.06 |
| nx 32, planes | 3259 | 0.48 | 0.92 | 0.353: 0.202 / 0.108 / 0.044 | 0.300: 0.202 / 0.017 / 0.081 | 2.39 | 1.06 |

**Conclusion (Nov 25, 2026).** On sky130A, with this generator, **HW_FET does not beat the metallised finger FET
on Ron × area anywhere it can be drawn**: it is 2.2–3.6× worse. What it does have:

- **Lower contact resistance per W**, about half: each square is contacted on its whole area, where a finger strip
  has one column of licons. With `planes` runners this makes HW_FET's Ron at equal W **about 10 % lower** around
  nx 8–16 (1.126 vs 1.227 Ω at W 794 um; 0.528 vs 0.585 Ω at P 4). With the model's Qg alone, Ron × Qg follows
  Ron (same W, same Qg) and HW_FET wins it narrowly at those sizes; once the gate wiring is counted it loses that
  too ([below](#qg-with-the-gate-wiring-pwr-13)).
- **Its metal does not scale.** R_metal levels off at about 0.11 Ω (the L-buses carry everything to two corners),
  so beyond nx ≈ 20 even its Ron at equal W is higher than the finger FET's.
- **The area penalty is structural.** W/area = 2(P − N)/P² with P ≥ 2.18 um caps the core at 0.62–0.67, against
  0.92 drawn (buses and ring included) for 5 um fingers. With zero periphery and equal Ron per W, HW_FET would
  still need ≥ 1.4× the area.

### The comparison with the diffusion (PWR-1)

The table above counts channel, metal and contacts. `tools/power/compare_ron.py` reruns it with `ron_sd` for both
devices (Ron = r_ch / W + R_S + R_D, the diffusion outside the channel, the contacts and the metal in one solve), at
0.05 um pixels, nfet_01v8, L 0.15, HW_FET met3/met4 runners at the smallest P, finger FET with 5 um fingers and 2 um
met2 + met3 buses at the same W (Dec 3, 2026):

| HW_FET | W (um) | HW Ron (Ω): ch / R_S / R_D | HW Ron·A (mΩ·mm²) | finger Ron (Ω): ch / R_S / R_D | finger Ron·A | HW / finger Ron·A |
|---|---|---|---|---|---|---|
| nx 8, diag45 | 188 | 5.334: 3.491 / 1.013 / 0.830 | 4.75 | 5.590: 3.491 / 1.057 / 1.042 | 1.29 | 3.7 |
| nx 16, diag45 | 794 | 1.497: 0.827 / 0.358 / 0.311 | 3.35 | 1.330: 0.827 / 0.252 / 0.251 | 1.17 | 2.8 |
| nx 16, planes | 794 | 1.298: 0.827 / 0.261 / 0.210 | 2.90 | 1.330: 0.827 / 0.252 / 0.251 | 1.17 | 2.5 |

The diffusion costs HW_FET more than the finger FET, as expected, and the conclusion below stands: HW_FET is 2.5-3.7x
worse on Ron·A. At equal W only `planes` at nx 16 is close (HW_FET 2 % lower). Where `extresist` is higher than
`ron_sd` for HW_FET (the 4x4 array: 1.39 / 1.94 ohm against 1.01 / 1.00), HW_FET's Ron would be higher still, so
the gap to the finger FET can only widen; the finger column is validated, the HW_FET column is the optimistic one.

So the ISPSD 2008 result does not carry over to sky130A in this form; what limits it here is the minimum pitch
the 45° S/D runners force (2.18 um, 5.76 with met5) against sky130's 0.48 um contacted finger pitch. Where it could
still win: a process whose contacted finger pitch is large relative to its via pitch (the paper's 0.25 um process),
or a different runner scheme that lets P shrink. Both are open; the rotated 45° waffle on gf180mcuD/IHP (PWR-8)
is the next place to look. Caveats: equal current per strip/square in both (the end strips of the finger FET
really carry half), one row of fingers (very large W would use several rows and wider buses), tt corner only.

### Qg with the gate wiring (PWR-13)

The model's Qg is the same for any layout of a device of W. The wiring that joins the gates adds its own
capacitance, and that depends on the layout: the poly outside the channel, the gate bar, strap and pad, and the
metal over them, coupled to the source, drain, body and substrate. `qg.gate_wiring(layout, pdk=...)` runs kpex
(2.5D, capacitance only, the devices' own capacitance left to the models) and returns the gate net's total
capacitance C_G, its ground part and its coupling to each net. `point(..., wiring=True)`, on `finger` and on
`sweep`, then takes Qg = q_model × W + C_G × Vgs, keeps the model's figure as `Qg_model_nC` and adds `C_G_fF` and
`C_G_per_um_fF`. Like the model's figure this is the charge at a small Vds; in a hard switch the drain coupling's
Miller charge comes on top.

`tools/power/compare_qg.py`, nfet_01v8, L 0.15, HW_FET met3/met4 runners at the smallest P, finger FET with 5 um
fingers and 2 um met2 + met3 buses at the same W, Ron from `point` (Dec 3, 2026):

| HW_FET | W (um) | C_G per um (fF): HW / finger | Qg (pC), model → with wiring: HW / finger | Ron (Ω): HW / finger | Ron·Qg (mΩ·nC), model → with wiring: HW / finger | HW / finger Ron·Qg |
|---|---|---|---|---|---|---|
| nx 4, diag45 | 42 | 0.64 / 0.09 | 0.093 → 0.141 / 0.093 → 0.100 | 19.43 / 22.64 | 1.81 → 2.73 / 2.10 → 2.25 | 0.86 → 1.21 |
| nx 8, diag45 | 188 | 0.46 / 0.08 | 0.421 → 0.576 / 0.421 → 0.450 | 4.590 / 5.142 | 1.93 → 2.64 / 2.17 → 2.31 | 0.89 → 1.14 |
| nx 16, diag45 | 794 | 0.38 / 0.08 | 1.777 → 2.328 / 1.777 → 1.897 | 1.326 / 1.227 | 2.36 → 3.09 / 2.18 → 2.33 | 1.08 → 1.33 |
| nx 16, planes | 794 | 0.39 / 0.08 | 1.777 → 2.333 / 1.777 → 1.897 | 1.126 / 1.227 | 2.00 → 2.63 / 2.18 → 2.33 | 0.92 → 1.13 |

The model's gate capacitance is 1.24 fF/um (2.24 fC/um at 1.8 V). The finger FET's wiring adds about 7 % to it,
about 0.08 fF/um at any W: the gate bar and the poly ends past the diffusion. HW_FET's adds 30–50 %: its poly grid
runs under the met1 of every source and drain square, so most of C_G is coupling to S and D (21 fF each of 57 fF
on the 4x4). Its share falls with nx as the perimeter's part shrinks, but stays near 0.38 fF/um. So the one figure
where HW_FET was ahead, Ron × Qg at nx 4–16, goes to the finger FET by 13–33 % once the wiring is counted.

## Long fingers between two pads (S-18)

The comparisons above use 5 um fingers. A switch drawn between two pads, such as a half bridge's high side
between VIN and SW, has its fingers running from one pad to the other: the S bus sits along one pad, the D bus along
the other, and the finger length is the pad spacing, 50 to 200 um. This section compares the two generators drawn
that way, at W from about 0.8 to 3.3 mm.

**The devices.**

- **PWR_FINGER** as it is drawn for this ([pwr-finger.md](pwr-finger.md#long-fingers-rows-and-the-met3met4-grid)):
  each finger cut into rows of 20 um of poly with their own gate bars (`rows`), and a met3/met4 grid of 2 um stripes
  (`grid_w`). Drawn as one row, a long finger is much worse on every figure, as the first table shows.
- **HW_FET** with `planes` runners on met3/met4, at the smallest pitch (P 2.18 um) and at P 3, 4 and 6 um.

**The figures.** All are nfet_01v8, L 0.15 um, 0.05 um pixels, from `tools/power/compare_wide.py` (Dec 7, 2026):

- **Ron:** r_ch / W + R_S + R_D, where R_S and R_D come from `ron_sd` (diffusion, contacts and metal in one
  solve). HW_FET's figure is a lower bound (PWR-1, above).
- **Gate:** R_eq from `gate` and the slowest gate's Elmore delay.
- **Qg:** the model's charge only, the same for both at equal W. The gate wiring adds 30–50 % to HW_FET's Qg and
  about 7 % to the finger FET's ([above](#qg-with-the-gate-wiring-pwr-13)).

### What rows and the grid do

W 794 um, fingers of each length drawn as one row ("plain") or in 20 um rows under the grid:

| Finger length | Drawn as | Ron (Ω) | Ron·A (mΩ·mm²) | Ron·Qg (mΩ·nC) | gate R_eq (Ω) | slowest gate (ps) |
|---|---|---|---|---|---|---|
| 50 um | plain | 2.60 | 1.45 | 4.61 | 349 | 515 |
| 50 um | 2 rows + grid | 1.67 | 0.96 | 2.97 | 93 | 136 |
| 100 um | plain | 5.95 | 3.88 | 10.58 | 1361 | 2026 |
| 100 um | 5 rows + grid | 2.44 | 1.67 | 4.34 | 66 | 95 |
| 200 um | plain | 16.83 | 14.66 | 29.91 | 5379 | 8042 |
| 200 um | 10 rows + grid | 4.75 | 4.37 | 8.44 | 74 | 107 |

The channel alone is 0.83 Ω. In one row, a 100 um finger's gate is fed from one end through 32 kΩ of poly, and
its current runs the whole length in met2 0.26 um wide. Rows cut the gate's R_eq by about the square of their
number; the grid takes the current off the met2 within a few um.

### The comparison at equal W

| W (um) | Device | Ron (Ω) | Ron·A (mΩ·mm²) | Ron·Qg (mΩ·nC) | gate R_eq (Ω) | slowest gate (ps) |
|---|---|---|---|---|---|---|
| 794 | HW_FET 16×16, P 2.18 (47 um square) | 1.30 | 2.90 | 2.31 | 1.6 | 2 |
| 794 | finger 50 um | 1.67 | 0.96 | 2.97 | 93 | 136 |
| 794 | finger 100 um | 2.44 | 1.67 | 4.34 | 66 | 95 |
| 794 | finger 150 um | 3.67 | 3.03 | 6.53 | 71 | 102 |
| 794 | finger 200 um | 4.75 | 4.37 | 8.44 | 74 | 107 |
| 1818 | HW_FET 24×24, P 2.18 (65 um square) | 0.62 | 2.60 | 2.53 | 1.3 | 3 |
| 1818 | finger 50 um | 0.73 | 0.83 | 2.97 | 44 | 148 |
| 1818 | finger 100 um | 1.15 | 1.41 | 4.66 | 34 | 112 |
| 1818 | finger 150 um | 1.84 | 2.48 | 7.49 | 35 | 116 |
| 1818 | finger 200 um | 2.86 | 4.17 | 11.62 | 42 | 139 |
| 3259 | HW_FET 32×32, P 2.18 (82 um square) | 0.39 | 2.66 | 2.87 | 1.2 | 5 |
| 3259 | finger 50 um | 0.41 | 0.78 | 2.96 | 27 | 166 |
| 3259 | finger 100 um | 0.64 | 1.28 | 4.68 | 21 | 127 |
| 3259 | finger 150 um | 1.03 | 2.17 | 7.51 | 24 | 142 |
| 3259 | finger 200 um | 1.87 | 4.15 | 13.66 | 31 | 182 |

The finger FETs have rows of 20 um: 2, 5, 8 and 10 of them for 50, 100, 150 and 200 um fingers.

### HW_FET's pitch

| W (um) | HW_FET | P (um) | Ron (Ω) | Ron·A (mΩ·mm²) | Ron·Qg (mΩ·nC) | gate R_eq (Ω) |
|---|---|---|---|---|---|---|
| 794 | 16×16 | 2.18 | 1.30 | 2.90 | 2.31 | 1.6 |
| 774 | 13×13 | 3 | 1.16 | 3.06 | 2.01 | 2.5 |
| 767 | 11×11 | 4 | 1.15 | 3.67 | 1.98 | 3.5 |
| 791 | 9×9 | 6 | 1.11 | 4.88 | 1.96 | 5.4 |
| 1818 | 24×24 | 2.18 | 0.62 | 2.60 | 2.53 | 1.3 |
| 1877 | 20×20 | 3 | 0.54 | 2.83 | 2.27 | 1.9 |
| 1890 | 17×17 | 4 | 0.54 | 3.47 | 2.27 | 2.6 |

A larger pitch puts more contacts in each square, so R_S + R_D falls, but W per area falls faster. From P 2.18 to
3 um, Ron·Qg improves by 10–15 % for 5–10 % more area. Beyond 3 um, Ron·Qg stays level while the area keeps
growing. The gate stays fast at every pitch. Pitches above 3 um at W over 2 mm were not solved: the mesh outgrows
the direct solver's memory (46 GB).

### What it shows

- **Ron·A.** The finger FET wins with fingers up to 100 um, by 3–3.4× at 50 um and 1.7–2.1× at 100 um. At 150 um
  the two are about even, and beyond it HW_FET wins. Its Ron·A grows
  about with the square of the finger length, whatever the device's width: the current runs the whole length in the
  met4 stripes, so their resistance and the area both grow with it. HW_FET stays at 2.6–2.9 at its best pitch,
  because its runners spread the current in both directions.
- **Ron·Qg.** HW_FET wins: by 1.3× (best pitch, 1.5×) against 50 um fingers and by 1.6–4.8× against 100–200 um.
  With the gate wiring counted, the gap at 50 um closes to about even; at 100 um and over HW_FET keeps a lead.
- **Gate speed.** HW_FET's met1 gate mesh gives an R_eq of 1–5 Ω and a slowest gate under 10 ps. The finger FET
  with rows needs 21–93 Ω and 95–180 ps. Without rows it needs 0.3–8 ns.

**Pairing by pad spacing.** For two pads a given distance apart, compare devices of that span:

| Pad spacing | Device | Ron·A (mΩ·mm²) | Ron·Qg, model / with the wiring (mΩ·nC) |
|---|---|---|---|
| ~50 um | HW_FET 16×16, P 2.18 | 2.90 | 2.31 / about 3.0–3.5 |
| ~50 um | finger 50 um, 2 rows + grid | 0.96 | 2.97 / about 3.2 |
| ~80–100 um | HW_FET 32×32, P 2.18 | 2.66 | 2.87 / about 3.7–4.3 |
| ~80–100 um | finger 100 um, 5 rows + grid | 1.28 | 4.68 / about 5.0 |

**The answer.** For a switch between two pads on sky130A:

- **Area:** PWR_FINGER, drawn with rows and the grid, takes 1.7–3.4× less area for the same Ron at 50–100 um.
- **Ron·Qg:** about even at 50 um spacing. At 100 um and over, HW_FET keeps a lead of 1.2–1.4× with the wiring
  counted, more without.
- **Fast gate drive:** HW_FET's gate is 20× faster or more at every size. That counts where the gate drive's
  speed limits the switching.

**Caveats.**

- **HW_FET's Ron is a lower bound** (PWR-1). Its diffusion reads 27–49 % below `extresist` on the 4x4, so its
  Ron·A and Ron·Qg can only get worse.
- **The finger FET's grid was not tuned.** These figures use 2 um stripes and 20 um rows. A 3 um grid lowered
  R_S + R_D by a further 17 % at W 1000, and met5 is not used by either device.
- **Equal current per strip or square** in both devices, at the tt corner only.

**Checks on the finger models at these lengths.**

| Device (W 400) | Check | Result |
|---|---|---|
| 4 rows of 20 um under a 2 um grid | kpex, metal and contacts | agrees within 5 % |
| 4 rows of 20 um, no grid | `extresist`, the whole S/D | agrees within 3–11 % |
| 4 rows of 20 um under a 2 um grid | `extresist`, the whole S/D | 1.8× the model (1.86 against 1.03 Ω per side), unexplained |
| one 100 um row | kpex and `extresist` | well below the model, and asymmetric |
| 4 rows of 20 um under a 2 um grid | `extresist`, gate R_eq | 175 against the model's 124 Ω |

The 1.8× on the grid device is where the solvers disagree. kpex agrees with the model's metal and contacts there,
and `extresist` agrees on the diffusion without the grid, so the gap lies in how `extresist` handles the grid.

On a single 100 um row, both tools take each device's current at one point of its strip. The real current enters
all along the strip, so they read well below the model, and asymmetrically. The model agrees with a hand
calculation for current entering all along the strip: met1 and met2 together are 0.24 Ω/um, so R/3 per strip
gives 4.0 Ω for S's two strips (the model's metal: 4.4 Ω).

The gate figure is the same relation as on short fingers: the model is 30 % below `extresist`.

```
KMP_PDKS=sky130A python3 tools/power/compare_wide.py [--seg 20] [--grid 2] [--lengths 50,100,150,200] [16:planes 24:planes:3 ...]
```
