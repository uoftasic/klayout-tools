# Environment

**Supported environment:** the IIC-OSIC-TOOLS container, or a container laid out like it (`/foss/designs`
persistent, the PDKs under `/foss/pdks`, xschem and ngspice on `PATH`). Both repositories live side by side in
`/foss/designs`: `/foss/designs/klayout-tools` and `/foss/designs/xschem-tools`. Defaults are container paths.
Environment variables (below) override them; other layouts are possible this way but are not tested.

## Variables

| Variable | Default | Set by | Read by |
|---|---|---|---|
| `PDK_ROOT` | `/foss/pdks` | The container image's environment | Both. klayout-tools falls back to `/foss/pdks` when unset (`schematic/xschem.py`, `sim/pvt.py`); xschem-tools reads `$::env(PDK_ROOT)`, also in SIMMODELS ([sim-config.md](sim-config.md#models)) |
| `PDK` | `ihp-sg13g2` in the container | The container image; the user changes it per shell | The PDKs' xschemrc files pick their symbols and models from it. Interactive xschem for a sky130A or gf180mcuD design needs `PDK=sky130A` or `PDK=gf180mcuD` set before it starts. klayout-tools sets it per call when it netlists |
| `KT_XSCHEM_PORT` | `2021` | The user | klayout-tools: the port of xschem's Tcl server. xschem-tools: the port it opens that server on, on `127.0.0.1` ([messages.md](messages.md#transport)) |
| `KT_LAYOUT_PORT` | `2023` ([Ports](README.md#ports)) | The user | Both: the port klayout-tools listens on for xschem → KLayout messages ([messages.md](messages.md#2-xschem--klayout)) |
| `XSCHEM_TOOLS` | `/foss/designs/xschem-tools` | The user | The hook block (where the snippet is), `doctor` (where the snippet and the vendored contract are) |

## How xschem finds its rc files

Checked in the container (xschem 3.4.8RC, IIC-OSIC-TOOLS image), with marker rc files and a temporary `HOME`:

| Fact | Checked |
|---|---|
| The system-wide `XSCHEM_SHAREDIR/xschemrc` (`/foss/tools/xschem/share/xschem/xschemrc`) is always sourced, **also with `--rcfile`**. The image's copy adds IIC's own `postinit_commands` | Yes: with `--rcfile` naming an empty file, those `postinit_commands` are still set |
| Then **one** user rc: `./xschemrc` in the folder xschem starts from if it exists, otherwise `~/.xschem/xschemrc` | Yes: with both present, only `./xschemrc` is read |
| `--rcfile X` replaces that user rc (`./xschemrc` and `~/.xschem/xschemrc` are both skipped); the system rc is still read | Yes |
| A PDK xschemrc resets settings: both `sky130A` and `gf180mcuD` start with `set XSCHEM_LIBRARY_PATH {}`. sky130A also sets `bespice_listen_port 2022`. Both ship `# set xschem_listen_port 2021` commented out | Yes, by reading them |
| Only `/foss/designs` is persistent (a host mount). `/`, `$HOME` (`/headless`), `/foss/tools` (xschem and its system rc) and `/foss/pdks` (the PDK rc files) are on the container's overlay: kept across a stop and start, lost when the container is recreated or the image updated | The mounts, yes. Losing them on recreation follows from the overlay; not tested by recreating |
| IIC-style projects ship their own `./xschemrc` and expect xschem to be started from that folder, so `~/.xschem/xschemrc` is usually bypassed | Taken as given. No project under `/foss/designs` has an `xschemrc` yet |
| `tcl_files` is sourced after startup: in the GUI after the menus exist and the `xschem` command works, but **before** the schematic named on the command line is loaded. It is **also** sourced in batch (`-x`), where `has_x` is not set and Tk commands (`winfo`) are missing | Yes |

## Rules

1. **Never overwrite or rewrite an xschemrc.** An installer only appends a marked block (below), and only when
   the file does not already contain the start marker. Before appending, it copies the file to
   `<file>.bak.<YYYYmmdd-HHMMSS>`. A file that already has the block is left alone, without a backup.
2. **Never edit the system-wide xschemrc or a PDK xschemrc.** They are in the image and replaced with it.
3. **All add-on settings live in one snippet,** `$XSCHEM_TOOLS/xschemrc.snippet`, in the xschem-tools
   repository. It is safe to source more than once: it returns at once when `::xschem_tools_loaded` is set, and
   sets it otherwise.
4. **The primary hook is the project's own `./xschemrc`,** which sources the snippet at its **end**, after its PDK
   setup, so the PDK rc cannot reset what the snippet sets. Hooking `~/.xschem/xschemrc` the same way is
   optional; in the container it is lost when the container is recreated, so re-run the hook script then.
5. **Split by timing.** The snippet sets rc-time things directly: plain variables and `replace_key`. It does
   not set `xschem_listen_port` (see [messages.md](messages.md#transport)). Anything that calls `xschem` subcommands, builds menus or binds keys is in a separate file the
   snippet adds with `lappend tcl_files <file>`, which xschem sources after startup. That file returns at once
   when `[info exists ::has_x]` is false (batch, `-x`), and must not assume a schematic is loaded yet.
6. **`--rcfile X` loads the add-on only if X sources the snippet.** klayout-tools netlists in batch with
   `--rcfile $PDK_ROOT/<pdk>/libs.tech/xschem/xschemrc`, so the add-on is never loaded then, and netlisting must
   never depend on it: a testbench's SIMCMD and SIMMODELS blocks are plain code blocks.

## The hook block

The exact text appended to an xschemrc ([fixtures/xschemrc/hook-block.txt](fixtures/xschemrc/hook-block.txt)):

```tcl
# >>> xschem-tools >>>
# Loads the xschem-tools add-on (klayout-tools docs/contracts/xschem/environment.md).
# Added by xschem-tools/scripts/hook-xschemrc.sh. Delete the whole block to unhook.
if {![info exists env(XSCHEM_TOOLS)]} {set env(XSCHEM_TOOLS) /foss/designs/xschem-tools}
if {[file readable $env(XSCHEM_TOOLS)/xschemrc.snippet]} {source $env(XSCHEM_TOOLS)/xschemrc.snippet}
# <<< xschem-tools <<<
```

* The block is recognised by its first line, `# >>> xschem-tools >>>`, alone on a line. Its text never
  changes between versions; updates change the snippet.
* When xschem-tools is missing, the block does nothing (`file readable`), so the rc still works.
* Appending: if the file does not end in a newline, one is added; then one empty line, then the block. The
  fixtures show the result: [unhooked](fixtures/xschemrc/unhooked/xschemrc) becomes
  [hooked](fixtures/xschemrc/hooked/xschemrc).

The snippet's shape (xschem-tools owns its contents):

```tcl
# $XSCHEM_TOOLS/xschemrc.snippet: rc-time settings only
if {[info exists ::xschem_tools_loaded]} {return}
set ::xschem_tools_loaded 1
# xschem's Tcl server is not turned on here: xschem_listen_port would make it listen on every interface.
# tcl/xschem_tools.tcl opens it on 127.0.0.1 only ($KT_XSCHEM_PORT, default 2021) for cross-probing;
# set xschem_tools_tcl_server 0 before the hook to leave it off.
lappend ::tcl_files [file join [file dirname [file normalize [info script]]] tcl xschem_tools.tcl]
```

## Installing

| Tool | Does |
|---|---|
| `xschem-tools/scripts/hook-xschemrc.sh [--create] [path ...]` | Applies rule 1 to each file given (default `./xschemrc`): backup, then append the block, or nothing if it is there. Without `--create`, a path that does not exist is an error |
| `hook-xschemrc.sh --create [path ...]` | As above, and a missing file is created (in an existing folder) as a minimal project rc: the [created](fixtures/xschemrc/created/xschemrc) fixture, two comment lines, the PDK `source` line, an empty line, the block. It says that xschem started in that folder now reads this file instead of `~/.xschem/xschemrc`. No backup for a created file |
| klayout-tools' `scripts/install.sh` | Edits no xschemrc. It ends by pointing to `hook-xschemrc.sh` and to this page |

* A new `./xschemrc` changes more than the add-on: xschem started in that folder stops reading
  `~/.xschem/xschemrc`, which in the container is what loads the PDK. That is why creating one needs `--create`,
  and why the created file sources the PDK rc itself.
* Backups stay next to the rc, where they are easy to find. After making one, the script prints its name and a
  hint to add `*.bak.*` to the project's `.gitignore`; it never edits `.gitignore` or any other file.
* Hooked files carry the fixed default `XSCHEM_TOOLS=/foss/designs/xschem-tools`. In the supported
  environment the repository is always there. If it is cloned elsewhere, `XSCHEM_TOOLS` must be set where
  xschem starts; otherwise the block does nothing, and `doctor` says so (Snippet, below).

## `python3 -m klayout_tools doctor`, xschem side

`doctor` checks that `xschem` is on `PATH` and that the selected PDK has an xschemrc, then the xschem side
(PLT-9 in [ROADMAP.md](../../ROADMAP.md), `klayout_tools/doctor_xschem.py`). Each is a warning or information,
and `doctor` never edits a file. `--project DIR` names the folder xschem would start in:

| Check | Passes when |
|---|---|
| xschem version | `xschem --version` is 3.4.8 or later (the version the contract was checked with) |
| ngspice | `ngspice` is on `PATH` |
| `PDK_ROOT` | Set (or defaulted) to a folder that holds the selected PDK |
| Snippet | The snippet exists at the path the hook block would use: `$XSCHEM_TOOLS/xschemrc.snippet`, with `XSCHEM_TOOLS` defaulting to `/foss/designs/xschem-tools`. When it is missing there but `XSCHEM_TOOLS` is unset, the message says to set it |
| Hook block | **Warns** for the folder xschem would start in: `--project DIR`, else the current folder. Its effective rc (`./xschemrc`, else `~/.xschem/xschemrc`) must have the block; with no `./xschemrc`, the message names `hook-xschemrc.sh --create`, otherwise `hook-xschemrc.sh <path>`. **Lists as information** every other `xschemrc` under `/foss/designs` up to 4 levels deep (so `designs/<name>/<pdk>/xschemrc` is found), skipping `.git`, with whether it is hooked |
| Port after the PDK rc | In each of those files, the hook block (or a `set xschem_listen_port` line) comes after the last line that sources a PDK xschemrc (`…/libs.tech/xschem/xschemrc`) |
| Contract versions | `$XSCHEM_TOOLS/contract/VERSION` has the same major as `docs/contracts/xschem/VERSION`; a different minor or patch is reported as information |
| Listener port | `$KT_LAYOUT_PORT` is a valid port. In KLayout's GUI (Check installation), the listener is up on it; from the command line, the port is free or KLayout holds it |
| xschem server reachable | Only when an xschem is running: a Tcl command (`expr 1`) on its port answers `1` |

[fixtures/xschemrc/expected.json](fixtures/xschemrc/expected.json) lists what the hook-block and port checks
report for each fixture project when it is the folder checked.
