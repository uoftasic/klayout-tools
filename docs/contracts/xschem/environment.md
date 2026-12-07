# Environment

Both repositories run inside the IIC-OSIC-TOOLS container and live side by side in `/foss/designs`, the
container's persistent mount: `/foss/designs/klayout-tools` and `/foss/designs/xschem-tools`. Neither side
hard-codes a path outside the container. Paths are found from environment variables first, with the defaults
below.

## Variables

| Variable | Default | Set by | Read by |
|---|---|---|---|
| `PDK_ROOT` | `/foss/pdks` | The container image's environment | Both. klayout-tools falls back to `/foss/pdks` when unset (`schematic/xschem.py`, `sim/pvt.py`); xschem-tools reads `$::env(PDK_ROOT)`, also in SIMMODELS ([sim-config.md](sim-config.md#models)) |
| `PDK` | `ihp-sg13g2` in the container | The container image; the user changes it per shell | The PDKs' xschemrc files pick their symbols and models from it. Interactive xschem for a sky130A or gf180mcuD design needs `PDK=sky130A` or `PDK=gf180mcuD` set before it starts. klayout-tools sets it per call when it netlists |
| `KT_XSCHEM_PORT` | `2021` | The user | klayout-tools: the port of xschem's Tcl server. xschem-tools' rc line uses the same value |
| `KT_LAYOUT_PORT` | `2023` ([Ports](README.md#ports)) | The user | Both: the port klayout-tools listens on for xschem → KLayout messages ([messages.md](messages.md#2-xschem--klayout-proposed)) |
| `XSCHEM_TOOLS` | `/foss/designs/xschem-tools` | The user | xschem's rc lines (where the add-on is), `doctor` (where the vendored contract is) |

## The xschemrc lines

xschem reads its system xschemrc, then **one** user rc. Checked with xschem 3.4.8RC:

| xschem started | User rc it loads |
|---|---|
| From a folder with an `./xschemrc` | That file only; `~/.xschem/xschemrc` is not read |
| From any other folder | `~/.xschem/xschemrc` |
| With `--rcfile X` | X only (klayout-tools' batch netlisting) |

So lines added to `~/.xschem/xschemrc` do nothing in a folder that has its own `./xschemrc`. In the container,
`~/.xschem/xschemrc` holds `source $env(PDK_ROOT)/$env(PDK)/libs.tech/xschem/xschemrc`. xschem-tools adds these
lines after it (TODO: where the lines go for a real install, and a project-local rc, is still open):

```tcl
# xschem-tools (contract 0.1.0)
if {[info exists env(KT_XSCHEM_PORT)]} {set xschem_listen_port $env(KT_XSCHEM_PORT)} else {set xschem_listen_port 2021}
if {![info exists env(XSCHEM_TOOLS)]} {set env(XSCHEM_TOOLS) /foss/designs/xschem-tools}
lappend tcl_files $env(XSCHEM_TOOLS)/tcl/xschem_tools.tcl
```

* `xschem_listen_port` turns on xschem's Tcl server, which klayout-tools needs for both Show selection in xschem
  and Follow xschem selection. The PDKs' xschemrc files ship the line commented out.
* `tcl_files` is xschem's list of user Tcl files, sourced at startup (`source_user_tcl_files` in xschem.tcl,
  3.4.8RC). xschem-tools may use `source` instead if it needs to run earlier. TODO(verify): the add-on's entry
  file name `tcl/xschem_tools.tcl`.
* `$HOME` (`/headless`) is not on the persistent mount, so `~/.xschem/xschemrc` is lost when the container is
  recreated. xschem-tools' installer writes the block idempotently (replacing an earlier `# xschem-tools` block),
  and `doctor` reports a missing block.
* klayout-tools netlists `.sch` files in batch with `--rcfile $PDK_ROOT/<pdk>/libs.tech/xschem/xschemrc`, so
  the add-on is **not** loaded then. Netlisting must never depend on it: a testbench's SIMCMD and SIMMODELS
  blocks are plain code blocks that netlist without the add-on.

## `python3 -m klayout_tools doctor`, xschem side

`doctor` already checks that `xschem` is on `PATH` and that the selected PDK has an xschemrc. **Proposed** additions,
each a warning (cross-probing or simulation from xschem is unavailable, the rest of the flow is not):

| Check | Passes when |
|---|---|
| xschem version | `xschem --version` is 3.4.8 or later (the version the contract was checked with) |
| ngspice | `ngspice` is on `PATH` |
| `PDK_ROOT` | Set (or defaulted) to a folder that holds the selected PDK |
| xschem's Tcl server | The user's xschemrc sets `xschem_listen_port` (uncommented) to `$KT_XSCHEM_PORT` or 2021 |
| xschem-tools loaded | The user's xschemrc has the `# xschem-tools` block and the file it names exists |
| Contract versions | `$XSCHEM_TOOLS/contract/VERSION` has the same major as `docs/contracts/xschem/VERSION`; a different minor or patch is reported as information |
| Listener port | `$KT_LAYOUT_PORT` is a valid port. In KLayout's GUI (Check installation), the listener is up on it; from the command line, the port is free or KLayout holds it |
| xschem server reachable | Only when an xschem is running: a `ping`-like Tcl command (`expr 1`) on its port answers `1` |
