# xschem ↔ klayout-tools contract

The written interface between klayout-tools (this repository) and xschem-tools, a Tcl add-on for xschem that is
loaded from an xschemrc and never patches xschem. The two are developed separately; this folder is all they
share. Version: [VERSION](VERSION).

| File | Covers |
|---|---|
| [messages.md](messages.md), [messages.schema.json](messages.schema.json) | Cross-probing: the existing KLayout → xschem traffic over xschem's Tcl server, and the xschem → KLayout protocol (newline-delimited JSON) |
| [sim-config.md](sim-config.md), [sim-config.schema.json](sim-config.schema.json) | The simulation config `<testbench>.sim.json`, the SIMCMD block that xschem-tools generates from it, the `.raw` output convention, schematic vs extracted netlists, corners |
| [pvt-results.md](pvt-results.md), [pvt-results.schema.json](pvt-results.schema.json) | A PVT batch on a testbench (`python3 -m klayout_tools.sim.pvt`), its raw files, and the `results.json` it writes for xschem-tools |
| [symbols.md](symbols.md) | Testbench-only stimulus symbols and how the importer keeps them out of a layout |
| [environment.md](environment.md) | `PDK_ROOT`, ports, how xschem loads its rc files, the rules for hooking an xschemrc, and the checks `python3 -m klayout_tools doctor` runs for the xschem side |
| [fixtures/](fixtures/) | Valid and invalid messages, sim configs and PVT results, and a testbench + DUT schematic pair, for both repositories' tests |

## Ports

| Port | Who listens | Variable | Notes |
|---|---|---|---|
| 2021 | xschem's Tcl server (KLayout → xschem) | `KT_XSCHEM_PORT` | xschem's usual port; the PDKs' xschemrc files ship it commented out. xschem-tools opens it on `127.0.0.1` |
| **2023** | klayout-tools (xschem → KLayout) | `KT_LAYOUT_PORT` | Chosen for this contract. 2022 is taken: the sky130A xschemrc sets `bespice_listen_port 2022` |

Both listen on this machine only: the KLayout listener and xschem-tools' Tcl server bind `127.0.0.1`. An rc
that sets `xschem_listen_port` itself gets xschem's own server, which binds every interface
([messages.md](messages.md#transport)). Set the variable in the environment
both programs start from to use another port.

Anything marked **TODO(verify)** has not been checked against the tool yet. Anything marked **Proposed** is
defined here but not implemented on the side named; until it is, that side's tests do not cover it.

## Who owns what

| Owner | Owns |
|---|---|
| klayout-tools | This contract (the only editable copy). PVT batches and their `results.json`. The KLayout listener for xschem → KLayout messages and what it does with them (selection, Update from schematic). Mapping xschem instance paths onto layout instances. The schematic importer and its rule for testbench sources. The meaning of the view keys of the sim config (SIM-1 in [ROADMAP.md](../../ROADMAP.md)) and the kpex netlists they point at. `doctor`. |
| xschem-tools | Everything that runs inside xschem: hotkeys, placement, the simulation-command dialog, the stimulus symbols, writing `<testbench>.sim.json` and the SIMCMD and SIMMODELS blocks, sending xschem → KLayout messages, loading `.raw` files, showing PVT results, the rc snippet (`xschemrc.snippet`) and `scripts/hook-xschemrc.sh`. A read-only copy of this folder in `contract/`. |
| xschem | Its Tcl server (`xschem_listen_port`) and its subcommands. Neither side patches xschem or redefines its procedures. |

## Versioning

`VERSION` holds one [semantic version](https://semver.org/). Messages and sim configs carry it in their
`version` field.

* **Major**: a breaking change: a field removed or renamed, a meaning changed, a message one side used to
  accept now refused. Both sides change together. A receiver refuses a message of another major
  (`bad_version`).
* **Minor**: something added that an older reader can ignore: an optional field, a new message type, a new
  analysis. Receivers of messages and readers of PVT results ignore fields they do not know, so a 0.3 message is
  read by a 0.1 receiver. Sim configs are the exception: both sides refuse a key they do not know
  ([fixtures/sim-config/invalid/unknown_key.sim.json](fixtures/sim-config/invalid/unknown_key.sim.json)), so a
  sim config that uses a key added in a minor version needs readers of that version.
* **Patch**: wording, examples, fixtures, a TODO(verify) resolved without changing behaviour.

The major stays 0 until both sides implement every part marked Proposed.

## Changing the contract

1. Edit the files here, in klayout-tools, on a work branch. Never edit xschem-tools' `contract/` copy.
2. Bump `VERSION` and add a [changelog](#changelog) entry saying what changed and which side has to act.
3. klayout-tools' tests pass: `tests/docs/test_contract_xschem.py` (fixtures against the schemas, the version
   written in the same places) plus the suites of whatever klayout-tools code changed.
4. Copy the folder over the vendored copy in xschem-tools
   (`rm -rf /foss/designs/xschem-tools/contract && cp -a docs/contracts/xschem /foss/designs/xschem-tools/contract`),
   then run xschem-tools' `scripts/check-contract.sh` and its tests. Both must pass.
5. Commit in each repository. The klayout-tools commit subject starts `Contract xschem X.Y.Z:`; the
   xschem-tools commit names the same version.

## Changelog

### 0.10.0

* messages.md, section 1: two more commands on xschem's Tcl server. Before klayout-tools adds devices to a sheet's file
  (its decap filler, GEN-3), it asks which sheets are open and whether the one shown has unsaved changes; after writing
  the sheet shown, it sends `xschem reload`. xschem-tools: nothing to change; `xschem get schname`, `get modified`,
  `get currsch`, `tab_list` and `reload` must keep xschem's own answers, like the commands before.

### 0.9.1

* README.md, Versioning: receivers ignore unknown fields in messages and PVT results only. Both sides refuse an
  unknown sim-config key, as `fixtures/sim-config/invalid/unknown_key.sim.json` already required.
* pvt-results.md: the xschem-tools side is no longer Proposed. The Sweep dialog's PVT batch and Open PVT results
  are implemented; the section on what xschem-tools shows describes the table, the graph and the note it has.
* sim-config.md, Output: klayout-tools reads raw files too, for the device checks over a simulation (PWR-5) and
  the per-device power (PWR-6); measurements still come from ngspice's output.
* Wording only; nothing to change on either side.

### 0.9.0

* messages.md, section 1, and environment.md: xschem-tools' snippet no longer sets `xschem_listen_port`.
  xschem's own Tcl server binds every interface and runs any Tcl it receives, so with it on, any host that can
  reach port 2021 could run commands in xschem. The add-on now opens the server on `127.0.0.1` only, with
  xschem's own handler, from `tcl/xschem_tools.tcl` in the GUI; `set xschem_tools_tcl_server 0` leaves it off.
  The protocol and the answers are unchanged. xschem-tools: open the server as described. klayout-tools: the
  hints that name `set xschem_listen_port` also name the add-on.
* sim-config.md, Output: a `meas` of an analysis type comes right after that analysis's `write` in SIMCMD, not
  after the last `write`, so a config with `ac` and `tran` can measure both. xschem-tools: write SIMCMD (and
  the sweep and optimization loops made from it) that way. klayout-tools reads measurements from ngspice's
  output and has nothing to change.
* sim-config.md, Netlist source, and pvt-results.md: a failed `meas` fails `python3 -m klayout_tools.sim`, as
  before; in a PVT batch it only leaves that measurement out of the condition's
  `results`, as pvt-results.md already said (klayout-tools had failed the condition). The condition's run
  record names it under `measure_errors`. xschem-tools: report a failed `meas` by name and still load the raw
  file.
* sim-config.md, Netlist source: the texts klayout-tools gives for a missing extracted netlist and for one older
  than its layout, and `--extract`, which xschem-tools now passes when the user agrees to extract. klayout-tools
  already worked this way; its tests now check both texts.

### 0.8.1

* pvt-results.md: options take `--name value` or `--name=value`. klayout-tools 0.8.0 refused
  `--temps -40,27,125` (a value starting with `-` was read as an option); it now accepts both forms, as the
  document shows. A note under `--work`: with the PDKs' xschemrc the netlist folder is `~/.xschem/simulations`,
  which the container does not keep. Nothing to change on the xschem-tools side (it passes `--name=value`).

### 0.8.0

* New: [pvt-results.md](pvt-results.md) and [pvt-results.schema.json](pvt-results.schema.json), with fixtures in
  `fixtures/pvt-results/`. klayout-tools (SIM-9): `python3 -m klayout_tools.sim.pvt <netlist> --config
  <tb>.sim.json` runs a PVT grid on a testbench netlist (extracted views as in SIM-8, `--extract` as in
  `python3 -m klayout_tools.sim`) and writes `<netlist>.kt/pvt/results.json`; without `--supply` the supply is
  left as the netlist has it and tags drop their supply part (`ss_t125`); a testbench that measures nothing is
  `ok` with empty `results`. Proposed on the xschem-tools side: run it from the Sweep dialog and show
  `results.json`.
* sim-config.md, Output: in a PVT batch the raw file of each condition is `<stem>.<tag>.raw` (the `write` lines
  are rewritten in the batch's decks; the SIMCMD block in the schematic is unchanged).
* sim-config.md, Models: ihp-sg13g2 has a PVT table: 1.08, 1.2, 1.32 V; −40, 27, 125 °C.

### 0.7.1

* messages.md, section 3: the known limit on doubled prefixes is gone. klayout-tools' position reader records
  a device drawn as `XM9` with `spiceprefix=X` under `XXM9`, the name xschem netlists, so it is placed at its
  schematic position. Nothing to change on the xschem-tools side.

### 0.7.0

* messages.md, Choosing the layout: a layout linked to a netlist (`ota5t.spice`, also `.sp`, `.cir`, `.cdl`,
  `.net`) is also linked to the xschem schematic of the same name next to it (`ota5t.sch`), so xschem reaches
  layouts imported from the netlist. `push_to_layout` updates such a layout from the `.sch` it names, which links
  it to the `.sch` from then on. Nothing to change on the xschem-tools side.

### 0.6.1

* messages.md: the xschem → KLayout channel is no longer Proposed. klayout-tools listens on `KT_LAYOUT_PORT`
  (SCH-9) and answers `ping`, `select_instances` and `push_to_layout` (SCH-10) as described; xschem-tools'
  Layout menu already sends them. The listener refuses an instance path that breaks section 3's rules (a `#`
  copy suffix, a `.`, a vector range) and a relative `schematic` with `bad_message`. Nothing to change on the
  xschem-tools side.
* environment.md: the `doctor` checks for the xschem side are no longer Proposed (PLT-9), with
  `--project DIR` for the folder xschem starts in. `ngspice` and `PDK_ROOT` are checked by `doctor`'s own
  tool and PDK lines.
* sim-config.md: `Config.load` and `--deck-only` are no longer Proposed (SIM-8): klayout-tools loads the
  contract's configs and writes the assembled deck without running it. xschem-tools can now call
  `python3 -m klayout_tools.sim <netlist> --config <tb>.sim.json --deck-only` for extracted views.
* symbols.md: rule 3 is no longer Proposed (SCH-11): the importer netlists with `lvs_ignore 1`, so stimulus
  symbols never reach an import.

### 0.6.0

* sim-config: `models.pdk` gains `ihp-sg13g2`. The model lines are now one per device family, so a corner loads
  every device the PDK has: gf180mcuD adds its BJT, diode, resistor, MIM and MOS cap sections (0.5.1 loaded the
  FETs only, and a resistor or MIM cap had no model); ihp-sg13g2 loads its OSDI models with `pre_osdi` and one
  corner file per family. A corner sets the FETs and the matching diode/BJT sections; resistors and capacitors
  stay typical. The table is `MODELS` in klayout-tools' `sim/pvt.py`, run in ngspice for every PDK and corner.
* messages.md: two TODO(verify) items resolved (checked with xschem 3.4.8RC): `sch_path` inside bit 1 of
  `x2[1:0]` is `.x2[1].`; xschem prepends `spiceprefix` to a name that already starts with it (`XM9` → `XXM9`),
  noted as a known limit of klayout-tools' position reader.
* Fixtures: `sim-config/valid/ihp.sim.json`; `invalid/unknown_pdk.sim.json` now names `ihp-sg13g2a`.

### 0.5.1

* messages.md: the TODO(verify) on unsaved changes is resolved: `xschem get modified` and `xschem save`
  (checked with xschem 3.4.8RC).

### 0.5.0

* symbols.md: `lvs_ignore=open` goes in the symbol's `K` block (checked: a `template` value is not applied to
  instances written without it). Symbols are placed as `xschem_tools/<name>.sym`. Optional `dc`/`ac` parts
  are written only when set, through `tcleval` in the `format`; the TODO(verify) on the format strings is
  resolved (every `@attr` is followed by a space).

### 0.4.0

Additions; nothing an existing reader has to change:

* The supported environment is stated: the IIC-OSIC-TOOLS container or one laid out like it.
* `hook-xschemrc.sh --create` creates a missing project rc (PDK `source` line, then the block), with a
  warning that the folder no longer reads `~/.xschem/xschemrc`. Fixture `fixtures/xschemrc/created`.
* Backups stay next to the rc; the script prints a `.gitignore` hint and edits nothing else.
* `doctor` (proposed, PLT-9) warns only for the folder xschem would start in (`--project` or the current
  folder) and lists other project rc files up to 4 levels deep as information. The snippet check says when
  `XSCHEM_TOOLS` has to be set.

### 0.3.0

Breaking for xschem-tools' install; replaces 0.2's entry file and rc line
([environment.md](environment.md#rules)):

* Facts about xschem's rc loading checked in the container. The system rc is read even with `--rcfile`;
  `tcl_files` is also sourced in batch (`-x`), where `has_x` is unset.
* Rules: never rewrite an xschemrc, only append a marked block (`# >>> xschem-tools >>>` …
  `# <<< xschem-tools <<<`) idempotently after a timestamped backup; never edit the system or PDK rc. All
  settings are in one snippet, `$XSCHEM_TOOLS/xschemrc.snippet`, guarded by `::xschem_tools_loaded`. The
  primary hook is the end of each project's `./xschemrc`. Rc-time settings go in the snippet; GUI work is
  deferred through `tcl_files` and skipped without `has_x`. `--rcfile` loads the add-on only if that file
  sources the snippet.
* `xschem-tools/scripts/hook-xschemrc.sh [path ...]` applies the append rule. klayout-tools' installer points
  to it and edits nothing.
* `doctor` checks (PLT-9): the snippet exists, each project xschemrc has the block, and the block comes after
  the PDK rc. Fixtures in `fixtures/xschemrc/`.
* Proposed parts now cite their roadmap items (SCH-9, SCH-10, SCH-11, SIM-8, PLT-9).

### 0.2.0

Breaking for xschem-tools' install; provisional, still being investigated:

* The add-on loads through one entry file, `$XSCHEM_TOOLS/xschemrc.tcl`, which sets `xschem_listen_port` and
  adds the add-on to `tcl_files`. An rc sources it with one line marked `;# xschem-tools`, replacing 0.1's
  block of lines in `~/.xschem/xschemrc` (environment.md; replaced in 0.3.0).
* xschem-tools' installer adds the line to `~/.xschem/xschemrc`, or with `--project DIR` to a project's own
  `xschemrc`, which replaces the home rc when xschem starts there.
* Proposed `doctor` checks look at the rc xschem would load from a given folder.

### 0.1.1

Decisions and checks, no change in behaviour:

* The KLayout listener's port is 2023 (`KT_LAYOUT_PORT`), now listed under [Ports](#ports).
* `ack` stays. Its fields may change in a later minor version, depending on how much reporting found and
  missing instances interrupts the user.
* `select_instances` is sent only on an explicit command while Follow xschem selection keeps polling.
* xschem's rc loading checked: one user rc, `./xschemrc` replacing `~/.xschem/xschemrc`
  ([environment.md](environment.md#how-xschem-finds-its-rc-files)).

### 0.1.0

First version. Documents the KLayout → xschem cross-probe commands as they are (SCH-1). Defines:

* xschem → KLayout messages (`ping`, `pong`, `select_instances`, `push_to_layout`, `ack`, `error`).
  Proposed on both sides.
* The sim config's new keys (`version`, `models`, `analyses`, `output`, `control`) on top of SIM-1's view
  config. Proposed on the klayout-tools side.
* The SIMCMD and SIMMODELS blocks. Proposed on the xschem-tools side.
* Stimulus symbols with `lvs_ignore=open`. Proposed on both sides.
* `doctor` checks for the xschem side. Proposed on the klayout-tools side.
