# Simulation config

One file per testbench, `<testbench>.sim.json`, next to the testbench schematic (`tb_inv.sch` →
`tb_inv.sim.json`). It holds the analyses, the output, the netlist source and the models. Paths inside it are
relative to the file. Schema: [sim-config.schema.json](sim-config.schema.json). Example:
[fixtures/sch/tb_inv.sim.json](fixtures/sch/tb_inv.sim.json).

## Source of truth

**The file is the source of truth.** The testbench schematic carries a generated copy in two code blocks:

* **SIMCMD** (`code_shown.sym`, `name=SIMCMD`, `only_toplevel=true`): the `.control … .endc` block made from
  `analyses`, `output` and `control`.
* **SIMMODELS** (`code_shown.sym`, `name=SIMMODELS`, `only_toplevel=true`): the model lines made from
  `models`, kept apart from the commands.

Each block's text starts with a marker line naming the file and its SHA-256 (the file's bytes):

```text
* kt-sim-config tb_inv.sim.json sha256=9da9e7bb0d2b555410f6b1b5fb8e53356195183fbf22e5934f7340c93669c5fb
```

* xschem-tools' dialog writes the JSON file, then regenerates both blocks from it.
* When xschem-tools opens a testbench whose marker hash differs from the file, the file wins: it offers to
  regenerate the blocks. A hand edit inside a block is lost when the blocks are regenerated, and the dialog
  says so first.
* klayout-tools reads only the JSON file, never the blocks.
* A schematic with a SIMCMD block is a testbench: it is never imported into a layout, and xschem-tools does
  not offer Push to layout on it ([symbols.md](symbols.md)).

## Keys

| Key | Status | Meaning |
|---|---|---|
| `version` | new, required | Contract version the writer implements |
| `default`, `cells`, `instances`, `layouts`, `substrate`, `views` | SIM-1, implemented | Which netlist each cell is simulated from ([simulation.md](../../guide/simulation.md)); see [Netlist source](#netlist-source) |
| `models` | new, required | PDK, corner, temperature, extra includes ([Models](#models)) |
| `analyses` | new, required | One or more of op, tran, ac, dc, noise ([Analyses](#analyses)) |
| `output` | new | `raw`: the raw file's bare name, default `<testbench stem>.raw` |
| `control` | new | Extra lines for the control block after the analyses (`meas`, `print`, `let`) |

klayout-tools (SIM-8): `sim.config.Config.load` accepts these keys and refuses a `version` of another major. It
ignores `analyses`, `output` and `control`, which are already in the netlist through SIMCMD, and keeps `models` for
reference. Its tests load every fixture config.

## Analyses

Values are numbers or SPICE numbers with a scale suffix (`10p`, `1meg`). Each analysis becomes one ngspice line
inside the control block:

| `type` | Fields (required in bold) | ngspice line |
|---|---|---|
| `op` | | `op` |
| `tran` | **`step`**, **`stop`**, `start`, `max_step`, `uic` | `tran <step> <stop> [<start> [<max_step>]] [uic]`. `start` is written as 0 when `max_step` is given without it |
| `ac` | **`sweep`** (`dec`, `oct`, `lin`), **`points`**, **`start`**, **`stop`** | `ac <sweep> <points> <start> <stop>` |
| `dc` | **`source`**, **`start`**, **`stop`**, **`step`**, `sweep2` {source, start, stop, step} | `dc <source> <start> <stop> <step> [<source2> <start2> <stop2> <step2>]` |
| `noise` | **`output`** (`out` or `out,ref`), **`input`** (a source), **`sweep`**, **`points`**, **`start`**, **`stop`**, `points_per_summary` | `noise v(<output>) <input> <sweep> <points> <start> <stop> [<points_per_summary>]` |

Sources are named as netlisted (`VIN`, `IBIAS`).

## Output: the control block and the raw file

SIMCMD holds the analyses in order, each followed by a `write` of the same raw file, with `appendwrite` set
after the first, so every analysis lands in one file as its own plot. A `meas` of an analysis comes right after
that analysis's `write`. For a config with `op`, `ac` and `tran`, and `control` lines `meas ac a0 …`,
`meas tran tpd_hl …` and `print v(out)`:

```text
* kt-sim-config tb_amp.sim.json sha256=…
.control
save all
op
write tb_amp.raw
set appendwrite
ac dec 20 1 1G
write tb_amp.raw
meas ac a0 find vdb(out) at=1
tran 10p 20n
write tb_amp.raw
meas tran tpd_hl trig v(in) val=0.9 rise=1 targ v(out) val=0.9 fall=1
print v(out)
.endc
```

* A `control` line that is a `meas` of an analysis type (`meas ac`, `meas dc`, `meas tran` or `meas sp`, any
  case) comes right after the `write` that follows the first analysis of that type in `analyses`, in the
  order the lines have in `control`. Every other `control` line, and a `meas` whose type has no analysis in the
  config, comes after the last `write`. ngspice's `meas` reads the current plot, so a `meas ac` after a later
  `tran` fails ("out of interval"). Blocks written before contract 0.9.0 have every `control` line after the
  last `write`; they still run as before.
* `write` takes the bare name. ngspice writes the file in its working folder: xschem's netlist folder when the
  schematic netlist is simulated, the assembled deck's folder (`<netlist>.kt/`) for extracted views. TODO(verify):
  the working folder of xschem's default ngspice command.
* The raw file uses ngspice's default format (binary).
* In a PVT batch ([pvt-results.md](pvt-results.md)) each condition's deck writes `<stem>.<tag>.raw`
  (`tb_inv.ss_v1620_t125.raw`): klayout-tools rewrites the `write` lines in the batch's decks, so conditions
  run side by side in one folder keep their own waveforms. The SIMCMD block in the schematic is unchanged.
* Checked with the fixture (ngspice in IIC-OSIC-TOOLS, xschem 3.4.8RC): the netlist carries both blocks, the
  raw file holds the plots "Operating Point" and "Transient Analysis", and the `meas` result is printed.
* klayout-tools reads measurements from ngspice's output (`meas` lines), not from the raw file. It reads the raw
  file's transient vectors for the device voltage checks over a simulation (PWR-5) and the per-device power
  (PWR-6), through `sim/raw.py`. xschem's waveform viewer loads the same file.

## Netlist source

The "schematic vs extracted" switch uses SIM-1's view keys; it adds nothing new.

* **Schematic:** the DUT's cell bound to `schematic` (or not bound, with `default` `schematic`). xschem
  netlists the testbench and ngspice runs that netlist as it is.
* **Extracted:** the DUT's cell bound to `rc`, `c`, `cc` or `devices` in `cells`. The kpex netlist used is
  `views[<cell>][<view>]` when given, otherwise `<layout>.kt/pex/<cell>_<MODE>.spice` (`MODE` `RC`, `C`, `CC`;
  `devices` uses the `C` netlist without its capacitors), where `<layout>` is `layouts[<cell>]`.
* xschem's netlist folder is not the testbench's folder, so a config that uses an extracted view gives
  `layouts` (or `views`) explicitly rather than relying on SIM-1's default of `<cell>.gds` next to the
  testbench netlist.
* The extracted netlist is assembled by klayout-tools from xschem's testbench netlist:
  `python3 -m klayout_tools.sim <testbench netlist> --config <testbench>.sim.json`.
  `--deck-only` (SIM-8) writes the assembled deck, prints its path and does not run it, so xschem-tools runs
  ngspice itself and loads the raw file. Without it the command runs the deck and fails when ngspice fails,
  when a `meas` fails (ngspice prints `Error: measure …` or `… failed!`), or when it measures nothing. In a PVT
  batch a failed `meas` only leaves that measurement out ([pvt-results.md](pvt-results.md)).
  xschem-tools, running the deck itself, reports a failed `meas` by name and still loads the raw file.
* A bound view's kpex netlist that does not exist fails the command with
  `<cell>: no <view> netlist (<path>); extract it …` on stderr (after `error: `); one older than its layout
  gives the note `note: <cell>: the <view> netlist is older than <layout>`. xschem-tools matches these two
  texts to offer extraction. `--extract` (with `--deck-only` or without) runs kpex first on every bound view
  that is missing or stale and notes `<cell>: extracted <view> from <layout>`.
* `instances` (SPICE paths, `.` separator, `X1.XOTA`) binds one instance differently from its cell. `substrate`
  names the net kpex's substrate port connects to.

## Models

`models` is kept apart from the analyses and becomes SIMMODELS:

| Field | Meaning |
|---|---|
| `pdk` | `sky130A`, `gf180mcuD` or `ihp-sg13g2` |
| `corner` | `tt`, `ss`, `ff`, `sf`, `fs`: the same names on every PDK (`sim/pvt.py`) |
| `temperature` | °C, written as `.temp`. Default 27 |
| `includes` | Extra files, written as `.include` after the PDK's lines |

A corner means the same on every PDK. The FETs are set to it. The PDK's other active devices (diodes, BJTs) go to
the matching slow or fast section where the PDK names one (at `ss` and `ff`; typical at `tt`, `sf` and `fs`).
Resistors and capacitors stay typical. That is what sky130's own corner sections do; gf180mcuD and ihp-sg13g2
keep each device family in its own section, so they need one line per family.

The PDK's lines, in the order they are written: first the `pre_osdi` lines, all in one `.control` … `.endc`
block, then `.include`, then one `.lib` per row with the corner's section. The table is `MODELS` in
klayout-tools' `sim/pvt.py` (`tests/docs/test_contract_xschem.py` checks it against this table):

| PDK | Line | tt | ss | ff | sf | fs |
|---|---|---|---|---|---|---|
| sky130A | `.lib $PDK_ROOT/sky130A/libs.tech/ngspice/sky130.lib.spice <section>` | `tt` | `ss` | `ff` | `sf` | `fs` |
| gf180mcuD | `.include $PDK_ROOT/gf180mcuD/libs.tech/ngspice/design.ngspice` | | | | | |
| gf180mcuD | `.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice <section>` | `typical` | `ss` | `ff` | `sf` | `fs` |
| gf180mcuD | `.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice <section>` | `bjt_typical` | `bjt_ss` | `bjt_ff` | `bjt_typical` | `bjt_typical` |
| gf180mcuD | `.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice <section>` | `diode_typical` | `diode_ss` | `diode_ff` | `diode_typical` | `diode_typical` |
| gf180mcuD | `.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice <section>` | `res_typical` | `res_typical` | `res_typical` | `res_typical` | `res_typical` |
| gf180mcuD | `.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice <section>` | `mimcap_typical` | `mimcap_typical` | `mimcap_typical` | `mimcap_typical` | `mimcap_typical` |
| gf180mcuD | `.lib $PDK_ROOT/gf180mcuD/libs.tech/ngspice/sm141064.ngspice <section>` | `moscap_typical` | `moscap_typical` | `moscap_typical` | `moscap_typical` | `moscap_typical` |
| ihp-sg13g2 | `pre_osdi $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/psp103.osdi` | | | | | |
| ihp-sg13g2 | `pre_osdi $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/psp103_nqs.osdi` | | | | | |
| ihp-sg13g2 | `pre_osdi $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/r3_cmc.osdi` | | | | | |
| ihp-sg13g2 | `pre_osdi $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/mosvar.osdi` | | | | | |
| ihp-sg13g2 | `pre_osdi $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/cap_cmomi.osdi` | | | | | |
| ihp-sg13g2 | `pre_osdi $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/osdi/cap_cmomf.osdi` | | | | | |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib <section>` | `mos_tt` | `mos_ss` | `mos_ff` | `mos_sf` | `mos_fs` |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerMOShv.lib <section>` | `mos_tt` | `mos_ss` | `mos_ff` | `mos_sf` | `mos_fs` |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerHBT.lib <section>` | `hbt_typ` | `hbt_typ` | `hbt_typ` | `hbt_typ` | `hbt_typ` |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerRES.lib <section>` | `res_typ` | `res_typ` | `res_typ` | `res_typ` | `res_typ` |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerCAP.lib <section>` | `cap_typ` | `cap_typ` | `cap_typ` | `cap_typ` | `cap_typ` |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerDIO.lib <section>` | `dio_tt` | `dio_ss` | `dio_ff` | `dio_tt` | `dio_tt` |
| ihp-sg13g2 | `.lib $PDK_ROOT/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSCAP.lib <section>` | `moscap_tt` | `moscap_tt` | `moscap_tt` | `moscap_tt` | `moscap_tt` |

Notes on the table:

* **ihp-sg13g2**'s compact models are OSDI files. `pre_osdi` loads them before ngspice reads the netlist, so the
  deck doesn't depend on IHP's `.spiceinit` being found. If that `.spiceinit` is also found, the models load
  twice, which ngspice accepts. The corner files' own includes are relative to them and resolve without
  `sourcepath`. TODO(verify): whether IHP's `hbt_bcs` and `hbt_wcs` mean fast and slow; until then the HBTs stay
  typical on every corner.
* **gf180mcuD**'s corner sections (`typical`, `ss`, …) hold the FETs only. Contract 0.5.1 wrote only that line,
  so a resistor or MIM cap had no model.
* **sky130A** needs no `.param MC_MM_SWITCH` for these runs (same results with and without `=0`).
* Every PDK and corner is run in ngspice with a FET, resistor, capacitor and diode (ihp-sg13g2 also an HV FET and
  an HBT), with no `.spiceinit` (`tests/sim/test_pvt.py`).
* Mismatch and Monte Carlo, and a separate resistor/capacitor corner, are not in this version.

In SIMMODELS the PDK root is written through xschem's `tcleval(…)` so that no path is fixed in the
schematic. Checked: xschem 3.4.8RC expands this to `/foss/pdks/…`:

```text
tcleval(* kt-sim-config tb_inv.sim.json sha256=…
.lib $::env(PDK_ROOT)/sky130A/libs.tech/ngspice/sky130.lib.spice tt
.temp 27
)
```

For ihp-sg13g2 the block starts with the OSDI loads:

```text
tcleval(* kt-sim-config tb_amp.sim.json sha256=…
.control
pre_osdi $::env(PDK_ROOT)/ihp-sg13g2/libs.tech/ngspice/osdi/psp103.osdi
…
.endc
.lib $::env(PDK_ROOT)/ihp-sg13g2/libs.tech/ngspice/models/cornerMOSlv.lib mos_tt
…
.temp 27
)
```

Corner sweeps (SIM-7's PVT grid, CACE) rewrite the sections of the `.lib` lines and `.temp` in the netlist. A
testbench that keeps its model lines only in SIMMODELS works with them. SIM-7's grid also needs the PDK's supply
and temperatures (low, nominal, high; [pvt-results.md](pvt-results.md) lists them): klayout-tools' rule table
gives them for sky130A and gf180mcuD, and `sim/pvt.py` for ihp-sg13g2 (1.08, 1.2, 1.32 V; −40, 27, 125 °C),
which has no rule table yet.
