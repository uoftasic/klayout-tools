# Simulating the layout: testbench configs

A **config** runs a SPICE testbench with each of its cells in a chosen view: the schematic, or the netlist kpex
extracted from the cell's layout ([extraction.md](extraction.md)). One testbench then covers pre-layout and
post-layout simulation, and its measurements can be compared view by view. This is roadmap item SIM-1. The idea
of binding views per cell and per instance comes from OpenLayout's config views; the code is written for klayout-tools.

## Views

| View | The cell is simulated from |
|---|---|
| `schematic` | Its subcircuit as the testbench includes it. Its own instances are bound in turn |
| `devices` | The devices kpex extracted, with no parasitics |
| `rc` | kpex's RC netlist: resistance and coupling capacitance |
| `c` | kpex's C netlist: capacitance to ground, one node per net |
| `cc` | kpex's CC netlist: coupling capacitance, one node per net |

`devices` separates the two things a layout changes. Against `schematic` it shows what the extracted device
parameters change: fingers drawn as separate devices, and junction areas and perimeters. Against `rc` it shows
what the parasitics change.

## From the command line

```sh
python3 -m klayout_tools.sim designs/ota5t/sky130A/tb_ota5t.spice --compare schematic,devices,c,rc --extract
```

```
                             schematic               devices                     c                    rc
a0                              37.986        38.755 (+2.0%)        38.755 (+2.0%)        38.752 (+2.0%)
ugbw                        1.5438e+07    1.6623e+07 (+7.7%)    1.6555e+07 (+7.2%)    1.6366e+07 (+6.0%)
```

That is the 5T OTA from Nov 30, 2026 (kpex 0.11.1). The layout's devices raise the unity-gain frequency by 7.7%,
and the parasitics take 1.6% off again. The device difference comes from the schematic writing each transistor
as one `W=4 nf=2` instance, while the extraction has two `w=2` devices with their junction areas. It is worth a
look before the layout is blamed for a difference.

- `--view rc` runs the testbench once, with the default view set to `rc`.
- `--config FILE` binds views per cell or instance (below).
- `--extract` runs kpex for any extracted view that is missing, or older than its layout.
- `--deck-only` writes the assembled deck, prints its path and runs nothing, for a simulator started elsewhere
  (xschem-tools runs ngspice on it and loads the raw file).

The decks go to `<testbench>.kt/`, with the testbench's includes made absolute. Each deck's ngspice output is
in `<deck>.log`, and the `meas` results are read from it.

## Configs

```json
{"default": "schematic",
 "cells": {"ota5t": "rc"},
 "instances": {"X1.XOTA": "c"},
 "layouts": {"ota5t": "../ota5t/ota5t.gds"},
 "substrate": {"ota5t": "VSS"},
 "views": {"ota5t": {"rc": "my_ota5t_rc.spice"}}}
```

- **Precedence:** an instance path binding beats its cell's binding, which beats `default`. When `default` names
  an extracted view a cell doesn't have (no layout), that cell stays on its schematic, with a note. An explicit
  binding without a netlist is an error.
- **Copies:** a cell bound differently at some of its instances gets a copy (`<cell>__cfg1`, ...) for the parents
  that need it, so its other instances keep their view.
- **Where the extracted views come from:** from `<layout>.kt/pex/<cell>_<MODE>.spice`, where the menu's
  extraction puts them. The layout is `<cell>.gds` next to the testbench, or the one `layouts` names; `views`
  gives a netlist directly. The extraction uses the cell's schematic subcircuit, so kpex follows its port order
  and checks it.
- **Ports** are matched by name. kpex adds a substrate port (`sky130_gnd`), which goes to the `substrate` net:
  by default the one schematic port the layout lacks (an nfet's bulk on the substrate), otherwise ground (`0`).
  Other schematic ports missing from the layout are left open, with a note. A layout port the schematic lacks is
  an error.
- The testbench's own subcircuits are left as they are.

The config of the [xschem contract](../contracts/xschem/sim-config.md), `<testbench>.sim.json` as xschem-tools'
simulation dialog writes it, loads as it is. Its `version` must have the contract's major. `models`,
`analyses`, `output` and `control` are already in xschem's netlist (the SIMMODELS and SIMCMD blocks), so they
are read and left alone; the view keys above work alongside them.

## From Python

```python
from klayout_tools.sim import config
cfg = config.Config(default="rc", instances={"X1": "schematic"})
deck, notes = config.assemble("tb.spice", cfg, work, extract=True)
config.simulate(deck)                                         # {"a0": ..., "ugbw": ...}
results, notes = config.compare("tb.spice", ("schematic", "rc"), cfg, extract=True)
print(config.table(results))
```

## Power stages

`sim.power_stage` (roadmap SIM-3) is a testbench template for a half bridge. It covers efficiency against load,
a split of the losses, dead time and gate-drive energy. The cell under test needs four ports: an input supply, a
ground, a switch node, and a gate-drive input for each switch (high means on, as with the buck reference's
driver chains). An optional fifth port is a separate driver supply, whose power is then the gate-drive power.

The template does the following:
- drives the two inputs with non-overlapping pulses, `dead` apart;
- filters the switch node with an LC filter into a resistive load;
- starts the inductor and capacitor at the expected steady state;
- measures the last `periods` switching periods.

```python
from klayout_tools.sim import power_stage as ps
stage = ps.PowerStage("buck", "designs/buck/sky130A/buck.spice", vin="VIN", gnd="PGND", sw="SW",
                      hs="HSON", ls="LSON")
points, notes = ps.sweep(stage, [36, 18, 9, 4.5, 3], work)          # loads in ohm, run in parallel
print(ps.table(points))
ps.loss_split(points)                                                # {"a_W", "b_V", "c_ohm", "e_fixed_J"}
dead, _ = ps.dead_sweep(stage, [1e-9, 2.5e-9, 5e-9, 10e-9], work)    # one load, several dead times
```

Each point reports:

| Measurement | What it is |
|---|---|
| `pin`, `pout`, `eff`, `vout_avg`, `ripple`, `iout` | Input and output power, efficiency, output voltage and its peak-to-peak ripple, load current. `pout` is the load's power plus the energy the LC filter stored over the window (`de`), so a window shorter than the filter's own period still gives the right efficiency |
| `sw_tr`, `sw_tf`, `sw_on` | The switch node's 10–90% rise and fall times in the last period, of its on level `sw_on` (the supply less the high side's drop) |
| `t_diode` | Time per period the switch node is more than 0.3 V below ground or above the supply: on a body diode |
| `sw_min`, `sw_max` | The switch node's extremes |
| `p_drv`, `e_gate` | The driver supply's power and the energy per cycle, when the cell has a driver supply |
| `currents` | With `Point(currents=True)`: every MOS terminal's average, RMS and peak current, for the EM and IR checks ([power-analysis.md](power-analysis.md#em-and-ir-from-simulated-currents-pwr-4)) |

`loss_split` fits the loss `pin - pout` against the load current as `a + b·I + c·I²`, with no term negative:
- `a` is the loss that doesn't depend on the load: gate drive, the switch node's capacitance charged every
  cycle, the drivers' shoot-through, and the inductor's ripple current, which flows through the switches at
  any load. `e_fixed_J` is `a` per cycle. It is an upper bound on the gate-drive energy when the cell has no
  separate driver supply.
- `b·I` grows with the switched current: voltage and current overlapping in the transitions, and the body
  diode.
- `c` is the effective conduction resistance.

The fit only needs the cell's terminals, so it works the same on the schematic and on an extracted view.

With a config (`cfg=config.Config(default="c")` and `extract=True`), every point runs with the cell's extracted
netlist, so the same table compares pre-layout and post-layout. ngspice runs side by side, one OpenMP
thread each: on a power stage's few hundred devices more threads only slow it down.

### The buck reference

From its schematic on Nov 30, 2026, at tt: 1.8 V in, 5 MHz, D 0.5, 5 ns dead time, 1 µH and 1 µF. Each point
simulated 20 periods to settle and measured 10. The whole sweep took 58 s with five points in parallel.

| Load | I out | V out | Efficiency | SW on level | Body diode per period |
|---|---|---|---|---|---|
| 36 Ω | 25 mA | 0.914 V | 88.7% | 1.76 V | 9.4 ns |
| 18 Ω | 47 mA | 0.852 V | 89.3% | 1.73 V | 6.3 ns |
| 9 Ω | 86 mA | 0.770 V | 84.2% | 1.67 V | 9.7 ns |
| 4.5 Ω | 151 mA | 0.681 V | 74.9% | 1.55 V | 9.7 ns |
| 3 Ω | 201 mA | 0.603 V | 66.5% | 1.43 V | 9.9 ns |

- **Losses:** the fit over 1 mA to 200 mA gives a fixed loss `a` of 1.9 mW and a conduction resistance `c` of
  1.46 Ω. The fit puts nothing on the switching term `b`. Of the fixed loss, about 1 mW is the 90 mA
  peak-to-peak ripple current through that resistance.
- **Dead time:** at 9 Ω, efficiency is 87.3% at 1 ns, 86.1% at 2.5 ns, 84.2% at 5 ns and 80.5% at 10 ns. The
  switch node spends about twice the dead time on a body diode, near −1 V.
- **Check:** the 9 Ω point agrees with the hand-written `tb_buck.spice` (83.6%) and with a 5 times longer run
  (84.3%).

## Run records and batches

Every ngspice run through `sim.config.simulate` writes `<deck>.run.json` next to its deck (roadmap SIM-6,
`sim.record`), whether it succeeds or not:

| Field | What |
|---|---|
| `status`, `exit_code`, `seconds`, `date`, `error` | How the run went; `error` holds ngspice's error lines |
| `results` | The measurements |
| `deck`, `inputs` | Path, size and SHA-256 of the deck and every file it includes (the model library, the netlists, the cells file `sim.config` writes) |
| `views` | The view each instance was simulated in, e.g. `{"X1": "rc"}` |
| `versions` | ngspice, kpex when a view is extracted, klayout-tools, the git revision, the image |

`sim.runner.run_many(decks)` runs a batch, one ngspice thread each, and the power-stage sweeps use it:

* **Smoke run first.** The first deck runs cut short (its transient stops 1 ns after its first stored point),
  so a missing model or a bad include stops the batch at once with `SmokeFailed`. A deck with no transient
  (AC, DC, an operating point) runs in full, first and alone, instead.
* **Memory cap.** Each run gets 3 GB of address space (`memory_gb=`), so one runaway deck fails alone.
* **Resume.** A deck whose record says it succeeded on the same deck and inputs isn't run again; its results
  come from the record. Run a sweep again after it was stopped and only the missing points run.
* A failing run doesn't stop the others; `Outcome.error` says why.

```python
from klayout_tools.sim import runner
outcomes = runner.run_many(decks, parallel=4)
failed = [(o.deck, o.error) for o in outcomes if not o.ok]
```

Checked (`tests/sim/test_runner.py`, with a stand-in ngspice): the smoke run, a smoke failure stopping the
batch, resume after a deck or one of its inputs changed, a failing job among others. The buck sweep in
`tests/sim/test_power_stage.py` runs through it on real ngspice and resumes from its records.

## Corners, supply and temperature

`sim.pvt` (roadmap SIM-7) gives sweeps one set of conditions on every PDK: MOS corner (`tt`, `ss`, `ff`, `sf`,
`fs`) × supply × temperature. `sim.pvt.MODELS` maps the corners to each PDK's model library sections
(gf180mcuD's typical section is `typical`). Each PDK's rule table (`PVT` in `pdk/<pdk>.py`) sets its supply and
temperatures; ihp-sg13g2, which has no rule table yet, takes them from `sim.pvt`:

| PDK | Supply (low, nominal, high) | Temperatures |
|---|---|---|
| sky130A | 1.62, 1.8, 1.98 V | −40, 27, 125 °C |
| gf180mcuD | 2.97, 3.3, 3.63 V | −40, 27, 125 °C |
| ihp-sg13g2 | 1.08, 1.2, 1.32 V | −40, 27, 125 °C |

`grid(pdk)` is all 45 conditions, ordered so a sweep that fails at all fails early: `ss` at low supply and
125 °C first, then `ff` at high supply and −40 °C, then by how many of the three axes are off nominal, with
nominal last. Each condition has a tag such as `ss_v1620_t125` for file names. `apply` puts a condition on a
testbench you already have: the model library's `.lib` line, `.temp`, and the supply source you name.

```python
from klayout_tools.sim import pvt
deck = open("designs/ota5t/sky130A/tb_ota5t.spice").read()
for c in pvt.grid("sky130A", corners=("tt", "ss", "ff")):
    with open("tb_ota5t.%s.spice" % c.tag, "w") as f:
        f.write(pvt.apply(deck, c, "sky130A", supply="VDD"))
```

The power-stage template takes the same corner names, with `Point(corner="ss", temp=125)`, and loads the
right library on either PDK. The CACE datasheets of the reference designs take their conditions from this grid
(`sim.datasheet.problems` checks that they still do; see [designs/README.md](../../designs/README.md#cace-datasheets-roadmap-sim-2)).

## PVT batches from the command line

`python3 -m klayout_tools.sim.pvt` (roadmap SIM-9) runs the grid on a testbench netlist and its sim config, the
way xschem-tools runs a PVT batch from its Sweep dialog:

```sh
python3 -m klayout_tools.sim.pvt simulations/tb_inv.spice --config tb_inv.sim.json \
    --corners tt,ss,ff --supply VDD --supplies 1.62,1.8,1.98 --temps -40,27,125
```

The config's view bindings apply first, as with `python3 -m klayout_tools.sim` (`--extract` extracts missing or
stale views), and its `models.pdk` picks the PDK. Corners, supplies and temperatures default to the PDK's
table. Without `--supply` the supply stays as the netlist has it and the tags drop their supply part
(`ss_t125`).

Each condition gets its own deck in `<netlist>.kt/pvt/` (or `--work`), `<stem>.<tag>.spice`, whose `write`
lines are renamed to `<stem>.<tag>.raw`, so every condition keeps its waveforms. The decks run on SIM-6's runner
(`--parallel N`, smoke run first, resume unless `--no-resume`). The command then writes `results.json` there:
the axes, and per condition its status, measurements and the deck, raw file and run record. It prints that
file's path last, and exits 0 when every condition ran, 1 when one failed, 2 when nothing ran. The file's
format is the xschem contract's [pvt-results.md](../contracts/xschem/pvt-results.md).

## Testbenches from a cell template

A [cell template](schematic.md#cell-templates) says what each pin is for, which is enough to write a first datasheet for
every cell made from it:

```sh
python3 -m klayout_tools.sim.testbench cell.yaml        # writes cace/ and the symbol next to the template
cace cace/<name>.yaml --source schematic                # from that folder, with <name>.sch in it
```

| Role | What drives the pin |
|---|---|
| `supply` | The PDK's supply, low, nominal and high |
| `ground` | 0 V |
| `enable` | The supply, then 0 V for the disabled current; the other way round for the pins under `active_low` |
| `bias` | The current under `bias`, which is required |
| `input` | The voltage under `inputs`, else half the supply |
| `output` | The load capacitance |
| `inout`, `unused` | 1 GΩ to ground; an `inout` can have a voltage under `inputs` |

The values and limits go in the template, so all its cells are held to the same ones:

```yaml
testbench:
  inputs: {VINP: 0.9, VINN: 0.9}      # V
  bias: {IBIAS: 10u}                  # A into the pin; negative: out of it
  active_low: []                      # enables that are on at 0 V
  supplies: {}                        # V, for a supply that is not the PDK's nominal one, such as {VDDH: 3.3}
  load: 1p                            # F, on every output
  limits:
    supply_current: 100u              # A, at most, of each supply
    disabled_current: 1u              # A, at most, with every enable off
    outputs: {VOUT: [0.2, 1.6]}       # V, lowest and highest
```

The datasheet has two parameters. `operating_point` gives each supply's current, enabled and disabled, and each output's
voltage, over 3 corners, 3 supplies and 3 temperatures. `supply_current_mc` gives the supply current of 20 Monte Carlo
samples. A result without a limit is reported and always passes. The testbenches are ordinary xschem schematics in
`cace/templates`. Running the command again overwrites `op.sch`, `mc.sch` and the datasheet, so put your own measurements in
other files. Their `xschemrc` is written only when it is missing, so a hook appended to it stays.

To run it on the layout, use a [target](target.md) with the kpex netlist:

```yaml
steps:
  - extract: CC
  - cace: {datasheet: cace/my_cell.yaml, source: kpex}
```

On gf180mcuD, CACE 2.13 logs an error about a missing `sg13g2.lyp` while it draws the documentation's layout picture;
the results are not affected.

## Not yet

- A dialog to edit configs and see the bindings in the hierarchy.
- CACE runs with kpex views. CACE's own `--source rcx` uses Magic's extraction, which is what the datasheets use.
- Running the PVT grid through SIM-4's sweeps (the runner and the grid exist; the sweep that uses both is next).
