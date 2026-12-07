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

So lines added to `~/.xschem/xschemrc` do nothing when xschem starts in a folder with its own `./xschemrc`, and
the add-on, with the Tcl server klayout-tools needs, is silently missing there. The rule below makes loading the
add-on one line in whichever rc is in effect. It is provisional: how it should work for an installed package is
still being investigated, and a later version may change it.

### One entry file, one line per rc

xschem-tools ships one entry file, `$XSCHEM_TOOLS/xschemrc.tcl`, that owns everything the add-on needs at rc
time:

```tcl
# $XSCHEM_TOOLS/xschemrc.tcl, sourced from an xschemrc
if {[info exists env(KT_XSCHEM_PORT)]} {set xschem_listen_port $env(KT_XSCHEM_PORT)} else {set xschem_listen_port 2021}
lappend tcl_files [file join [file dirname [info script]] tcl xschem_tools.tcl]
```

An rc loads the add-on with one marked line, placed after the line that sources the PDK's xschemrc:

```tcl
source $env(XSCHEM_TOOLS)/xschemrc.tcl ;# xschem-tools
```

* The rc line stays the same across versions: updates change `xschemrc.tcl`, never the user's rc files.
* `$XSCHEM_TOOLS` defaults to `/foss/designs/xschem-tools`; an rc may set it before the line
  (`if {![info exists env(XSCHEM_TOOLS)]} {set env(XSCHEM_TOOLS) /foss/designs/xschem-tools}`).
* `xschem_listen_port` turns on xschem's Tcl server, which klayout-tools needs for both Show selection in xschem
  and Follow xschem selection. The PDKs' xschemrc files ship it commented out.
* `tcl_files` is xschem's list of user Tcl files, sourced at startup (`source_user_tcl_files` in xschem.tcl,
  3.4.8RC). Checked with xschem 3.4.8RC: a project `./xschemrc` holding only the `source` line loads the
  add-on, sets the port, and `info script` resolves the add-on's folder. TODO(verify): the entry file names
  (`xschemrc.tcl`, `tcl/xschem_tools.tcl`) are xschem-tools' to confirm.

### Installing

xschem-tools' installer adds the line where it is needed. It is idempotent: it finds the `;# xschem-tools`
marker and adds nothing when the line is already there.

| Command | Adds the line to |
|---|---|
| `scripts/install.sh` | `~/.xschem/xschemrc`, creating it (with the PDK `source` line) when missing |
| `scripts/install.sh --project DIR` | `DIR/xschemrc`, for a project with its own rc |

* In IIC-OSIC-TOOLS, `$HOME` (`/headless`) is not on the persistent mount: `~/.xschem/xschemrc` survives a
  restart of the container but not recreating it. Run `scripts/install.sh` again after recreating it.
  A project's `./xschemrc` under `/foss/designs` persists. TODO(verify): whether IIC-OSIC-TOOLS has a startup
  hook on the persistent mount that could run the installer.
* On a normal install, `~/.xschem/xschemrc` persists and the installer runs once.

### Netlisting does not load the add-on

klayout-tools netlists `.sch` files in batch with `--rcfile $PDK_ROOT/<pdk>/libs.tech/xschem/xschemrc`, so the
add-on is **not** loaded then. Netlisting must never depend on it: a testbench's SIMCMD and SIMMODELS blocks
are plain code blocks that netlist without the add-on.

## `python3 -m klayout_tools doctor`, xschem side

`doctor` already checks that `xschem` is on `PATH` and that the selected PDK has an xschemrc. **Proposed** additions,
each a warning (cross-probing or simulation from xschem is unavailable, the rest of the flow is not):

| Check | Passes when |
|---|---|
| xschem version | `xschem --version` is 3.4.8 or later (the version the contract was checked with) |
| ngspice | `ngspice` is on `PATH` |
| `PDK_ROOT` | Set (or defaulted) to a folder that holds the selected PDK |
| Effective rc | Given a folder (default: the current one), the user rc xschem would load from there: `./xschemrc` if present, else `~/.xschem/xschemrc`. Reported by name, so a project rc that hides the home rc is visible |
| xschem-tools loaded | That rc has the `;# xschem-tools` line, and `$XSCHEM_TOOLS/xschemrc.tcl` exists. When missing, the message names the installer command for that rc (`scripts/install.sh` or `--project DIR`) |
| xschem's Tcl server | xschem would listen: the add-on is loaded, or that rc sets `xschem_listen_port` (uncommented) itself, to `$KT_XSCHEM_PORT` or 2021 |
| Contract versions | `$XSCHEM_TOOLS/contract/VERSION` has the same major as `docs/contracts/xschem/VERSION`; a different minor or patch is reported as information |
| Listener port | `$KT_LAYOUT_PORT` is a valid port. In KLayout's GUI (Check installation), the listener is up on it; from the command line, the port is free or KLayout holds it |
| xschem server reachable | Only when an xschem is running: a `ping`-like Tcl command (`expr 1`) on its port answers `1` |
