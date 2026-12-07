# Testbench-only symbols

xschem-tools adds parametric stimulus symbols for testbenches. This page fixes what klayout-tools relies on;
everything else about the symbols (drawing, dialog, hotkeys) belongs to xschem-tools.

## Two kinds of schematic

* **DUT schematics** hold the circuit. klayout-tools imports them into a layout (Import schematic, Update from
  schematic, `push_to_layout`). They contain no stimulus.
* **Testbench schematics** instantiate the DUT through its symbol and add stimulus, loads, models (SIMMODELS)
  and commands (SIMCMD). **A testbench is never imported into a layout**, and never linked to one. A
  schematic with a SIMCMD block is a testbench.

## How the importer treats sources today

Checked against `schematic/xschem.py`, `schematic/netlist.py` and `schematic/importer.py`, with xschem 3.4.8RC:

* The importer does not read symbol types. It netlists the `.sch` with xschem in LVS mode
  (`set lvs_netlist 1; set top_is_subckt 1`) and maps each netlist line through the PDK's device map.
* A source in a DUT (`devices/vsource.sym`, `type=vsource`, or `devices/isource.sym`, `type=isource`) is
  netlisted as `V…`/`I…`. The netlist reader gives it model `V`/`I`, the device map has no entry, and the
  import reports it under "unmapped" without placing anything.
* The only symbol types the importer looks at are `label`, `ipin`, `opin`, `iopin` and `primitive`, which the
  position reader does not descend into (`_resolve_symbol`), and it skips `code.sym`, `code_shown.sym`,
  `param.sym`, `title.sym` and the pin and label symbols by file name.

So no symbol `type` is skipped today. This contract adds the following rule.

## The rule

1. Every stimulus symbol has **`type=vsource`** (voltage) or **`type=isource`** (current), xschem's own types
   for independent sources, so xschem's netlisters and simulators treat them as sources.
2. Every stimulus symbol sets **`lvs_ignore=open` in its `K` block**, so it applies to every instance, also
   one whose own attributes lack it. Checked with xschem 3.4.8RC: an instance without the attribute is left
   out under `lvs_ignore 1` only when the symbol's `K` block has it; a value only in the `template` is copied
   into instances when they are placed in xschem, but not applied to instances written without it. The
   `template` repeats it.
3. **Proposed for klayout-tools (SCH-11):** the importer sets `lvs_ignore 1` when it netlists a schematic, so these
   instances are left out of the netlist the layout is built from. Checked with xschem 3.4.8RC: with
   `set lvs_ignore 1`, an instance with `lvs_ignore=open` is not netlisted (`fixtures/sch/tb_inv.sch`:
   `VDD` and `VIN` disappear, `x1` stays). Until then such a source reaches the import as "unmapped", as
   described above.
4. `lvs_ignore=open` changes nothing for simulation: xschem only applies it when the `lvs_ignore` variable is
   set, which ngspice netlisting leaves at 0.

## Symbols

Pins and the netlist line, as fixed here. xschem-tools owns the drawing and the attribute defaults.

Symbols live in xschem-tools' `symbols/xschem_tools/` and are placed as `xschem_tools/<name>.sym`; the snippet
adds `symbols/` to `XSCHEM_LIBRARY_PATH` after the PDK rc ([environment.md](environment.md#rules)).

| Symbol | `type` | Pins | ngspice source value |
|---|---|---|---|
| `vpulse.sym` | `vsource` | `p`, `m` | `PULSE(v1 v2 td tr tf pw per)` |
| `vsin.sym` | `vsource` | `p`, `m` | `SIN(vo va freq td theta phase)` |
| `vpwl.sym` | `vsource` | `p`, `m` | `PWL(t1 v1 t2 v2 …)` |
| `vexp.sym` | `vsource` | `p`, `m` | `EXP(v1 v2 td1 tau1 td2 tau2)` |
| `ipulse.sym`, `isin.sym`, `ipwl.sym`, `iexp.sym` | `isource` | `p`, `m` | the same, in amperes |

* Pin names `p` and `m` and their order follow `devices/vsource.sym` and `devices/isource.sym`. Current flows
  from `p` through the source to `m`, as in SPICE.
* Each may add `dc` and `ac` (magnitude, phase) values before the transient function, written only when set:
  `V4 n4 0 dc 0.9 pulse(…)`, `V9 n9 0 ac 1 90 pulse(…)`. Leaving `dc` out matters: ngspice's `op` uses a given
  `dc` value, and otherwise the transient function's value at t = 0.
* The attribute names inside each function (`v1`, `td`, …) are xschem-tools' to choose.
* The optional parts use `tcleval` in the `format`, checked with xschem 3.4.8RC:
  `[if \{[string trim \{ @dc \}] ne \{\}\} \{return \{dc @dc \}\}]`. xschem reads an `@attr` token up to the
  next space, so every `@attr` is followed by a space, also before `)` or `}` (`pulse(@v1 … @per )`).
  The same holds for `@attr` in a symbol's text (`T {…}`).
* The `name` prefix follows SPICE: `V…` for voltage, `I…` for current. The netlister must write the element
  letter first, since klayout-tools' netlist reader and SIM-1 read the element from it.

## Fixtures

[fixtures/sch](fixtures/sch/) has a DUT and a testbench for both repositories' tests:

* `inv.sch`, `inv.sym`: a sky130A inverter (`XM1` nfet W 1, `XM2` pfet W 2), pins `in`, `out`, `vdd`,
  `vss`. It imports with no unmapped devices.
* `tb_inv.sch`: `x1` (the inverter), `VDD` and a `VIN` pulse (stock `devices/vsource.sym` with
  `lvs_ignore=open`, until xschem-tools' symbols exist), SIMMODELS and SIMCMD blocks generated from
  `tb_inv.sim.json`. It netlists and runs in ngspice, writing `tb_inv.raw`.
