# klayout-tools

A schematic-driven custom IC layout flow built on KLayout, for the open PDKs (sky130A, gf180mcuD; IHP coming soon). It builds on [klayout-magic-pcells](https://github.com/uoftasic/klayout-magic-pcells), whose device PCells
are drawn by Magic's own generators, and adds the rest of the flow: schematic-driven layout from xschem, routing
by hand and by a router, live verification, power devices and power-aware analysis, matched structures,
supporting generators, and a shared, probe-checked rule table.

This repository holds the code, the reference designs and the plan ([docs/ROADMAP.md](docs/ROADMAP.md)); [CHANGELOG.md](CHANGELOG.md) says what each version added.

## In KLayout

New here? Run `python3 -m klayout_tools doctor` (or **klayout-tools > Check installation…**), then follow the
[5T OTA tutorial](docs/guide/tutorial-ota5t.md). [Limits and workarounds](docs/guide/limits.md) lists what works on which
PDK, the known problems with a way round them, and the steps still done by hand.

For headless use, the [scripting guide](docs/guide/scripting.md) covers plain Python, gdsfactory and gLayout, and
[one command](docs/guide/target.md) runs all the checks of a cell from a file. [Another](docs/guide/tinytapeout.md) puts a cell on a Tiny Tapeout
analog tile.

The **Route** tool is the one toolbar button. The top-level **klayout-tools** menu lists the schematic-driven steps (Import
schematic, Update from schematic, Check connectivity, Route all flight lines, Label ports, Live connectivity, Live
DRC, Run LVS, Save tapeout GDS). Check **Manual mode** for the [manual layout workflow](#manual-layout).
**More tools** contains the Schematic, Matched arrays, Rooms, RTL block, Route, Verify, Generators, and Extract and
save folders. The cells are in two libraries, `sky130_tools` and `gf180mcu_tools`.

**klayout-tools > Layout sidebar** opens a dock with the same folders of tools as a tree, the live-check switches,
and **Rooms**, **Opens** and **Issues** tabs: select rooms, placed blocks and devices, jump to open connections,
DRC markers and LVS mismatches. Picking an RTL room in the **Rooms** tab shows the **RTL block** folder (resize,
settings, pins, harden, run status).

**Schematic, Rooms, RTL block, Route** ([schematic.md](docs/guide/schematic.md), [routing.md](docs/guide/routing.md))

| Item | What it does |
|---|---|
| Import schematic... | An xschem schematic (the `.sch` itself, netlisted by xschem behind the scenes, or its SPICE or CDL netlist) placed as Magic-backed PCells and linked to the layout (`<layout>.kt.json`). Hierarchical schematics are flattened (devices named by instance path, parameters per instance). MOS, poly, li and metal resistors, MIM and MOM capacitors, varactors, diodes, BJTs |
| Check connectivity (Ctrl+Alt+K) | Opens, shorts and floating terminals against the schematic; yellow flight lines, each named with its net, join the pieces of each open net; says when the schematic changed since the last import |
| Show selection in xschem | The selected device, or the net of the selected wire, selected or highlighted in a running xschem (its rc file sets `xschem_listen_port`) |
| Make matched array from selection, Make matched arrays from constraints, Split matched array | Two or more imported transistors (a pair, a mirror) replaced by one routed common-centroid CC_ARRAY that the check, router, Move and LVS take as one device ([centroid.md](docs/guide/centroid.md#in-a-schematic-driven-layout-matched-arrays)) |
| Live connectivity | Refreshes flight lines and connectivity results on the first 150 ms poll that sees an edit |
| Update from schematic (ECO)... | The changed schematic re-imported onto the placed and routed layout: placement and routing stay, the report lists added, removed, changed and renamed devices and nets |
| **Route** tool (toolbar) | Wire by hand, Altium-style: click on metal, the wire follows the cursor with one bend (around obstacles where it must), click for corners, `1` `2` `3` to change metal (vias added), click on the net's other metal to finish. Ctrl+click a flight line to have the router draw it, Shift+click for its whole net. Every wire is legal by construction against the rule table |
| Select room, Copy room..., Make block from room | Rooms (one per block instance of a hierarchical schematic, after PCB tools' rooms): select a room with its devices and wires to move it as one; repeat one room's placement and wiring onto the other instances of its block, as is or mirrored; turn a laid-out room into a block cell placed for every instance. A block that has its own cell (imported from its own schematic) is placed as that cell at import, and LVS compares block by block |
| RTL block → Resize RTL room..., RTL block settings..., Estimate RTL fit and preview PDN... | On sky130A, drag the room to size, choose a standard-cell library and timing, and preview core utilization and power geometry before placing pins. [RTL blocks](docs/guide/rtl-blocks.md) |
| RTL block → Place RTL pins..., Check RTL pins..., Harden RTL block... | Place ports or ordered groups on tracks. Use the pin check to move the pins on a resized edge together. **RTL hardening status** shows the background run. Verified GDS replaces the block at the room origin. [RTL blocks](docs/guide/rtl-blocks.md) |
| Route all flight lines (Ctrl+Alt+R), Label ports, Grow small metal | Everything the router can do at once; port labels and pins for LVS; pads no wire landed on grown to the minimum area |

**Verify, Extract and save** ([live-drc.md](docs/guide/live-drc.md), [lvs.md](docs/guide/lvs.md),
[extraction.md](docs/guide/extraction.md)): live DRC (width and space in-process as you draw, then the PDK's DRC
deck on the visible or just-edited area, sky130A and gf180mcuD), on-demand LVS with a list of mismatches in the
sidebar, **Sign off** with Magic DRC and netgen LVS in the background, parasitic extraction with kpex (RC or C netlist and a per-net summary), the power ERC
([erc.md](docs/guide/erc.md): latch-up, floating wells and gates, device voltages over their ratings, also
over a simulation), and **Save tapeout GDS…**, a copy
without the overlay layers.

**Libraries** (Instance browser):

| Library | Cells |
|---|---|
| `sky130_tools`, `gf180mcu_tools` | **CC_ARRAY**, common-centroid arrays of the PDK's `*_magic` unit cells, with a balanced router ([centroid.md](docs/guide/centroid.md)); **GUARD_RING** along any Manhattan outline, **VIA_STACK** sized by area or current ([generators.md](docs/guide/generators.md)); **PWR_FINGER**, the metallised multi-finger power FET (buses on metal 2/3, gate pad; on sky130A also body tie and tiles sharing tap runners for latch-up) ([pwr-finger.md](docs/guide/pwr-finger.md)) |
| `sky130_tools` only | **HW_FET**, a hybrid-waffle power MOSFET (1.8 V, 5 V, 16 V LDMOS) ([hw-fet.md](docs/guide/hw-fet.md), [power-library.md](docs/guide/power-library.md)) |
| `sky130_magic`, `gf180mcu_magic`, ... | Every device of the PDK, drawn by Magic (from klayout-magic-pcells, with its Magic menu: DRC, extraction, netgen LVS) |

## Manual layout

Create or open a layout with its PDK technology in KLayout, then check **klayout-tools > Manual mode**.
The dropdown and Layout sidebar bring generator placement, selection tools, DRC, extraction and export
to the front. Place a generator with **Place cell…**, edit its parameters with **Q**, and draw wires and
labels using KLayout's editing tools.

**Flatten selected instances…** opens KLayout's flatten dialog for the selected instances. To flatten
all instances inside a cell, use **Edit > Cell > Flatten Cell**. Keep a PCell instance if you want to
continue editing its generator parameters.

**Run LVS against netlist…** compares the active cell with a SPICE or CDL reference containing a
`.subckt` definition. Choose the reference file when you run the check. Manual mode is off by default,
and KLayout remembers the setting across sessions. You can start drawing without importing a
schematic or opening Device setup. [Manual LVS guide](docs/guide/lvs.md#lvs-in-manual-mode)

## From schematic to layout

To try hierarchical import, open the two-stage inverter chain for [sky130A](designs/hier_inv/sky130A/top.sch)
or [gf180mcuD](designs/hier_inv/gf180mcuD/top.sch). Each top schematic uses the inverter block in the same folder.

1. Draw the schematic in xschem (any hierarchy of your own blocks).
2. In KLayout (`sak-pdk sky130A; klayout -e` in IIC-OSIC-TOOLS, or a layout with the PDK's technology):
   klayout-tools > Import schematic..., pick the `.sch`. The devices are parked below the cell, grouped by block.
3. Place them; Check connectivity (or Live connectivity) draws the flight lines.
4. Wire with the Route tool, by hand or by Ctrl+click; Route all for the rest; Label ports.
5. Live verify for DRC as you go; the Magic menu, or `klayout_tools.verify.signoff`, for DRC and LVS in both
   engines ([lvs.md](docs/guide/lvs.md)).
6. When the schematic changes: Update from schematic. Placement and routing stay; the check shows what to fix.

Reference designs built this way, each DRC-clean and LVS-matched in both engines ([designs/](designs/README.md)):
the 5T OTA (sky130A, gf180mcuD), an LDO with a PWR_FINGER pass device and a poly divider (sky130A), and a buck
power stage with PWR_FINGER switches and tapered drivers (sky130A). The sky130A Miller OTA and bandgap
demonstrate hierarchical analog signoff. The sky130A CMOS input stage and RTL encoder demonstrate top-level mixed-signal
signoff.

## What is here

| Package | What it is | Docs |
|---|---|---|
| `python/klayout_tools/schematic` | Schematic-driven layout: xschem `.sch` or netlist import (hierarchy flattened), device maps per PDK, GDS-safe link, terminals from geometry, opens/shorts/flight lines, ECO | [schematic.md](docs/guide/schematic.md) |
| `python/klayout_tools/route` | Routing: wiring by hand that follows the cursor, and a maze router on the rule table (a flight line, or a terminal to its net); the Route tool and menu | [routing.md](docs/guide/routing.md) |
| `python/klayout_tools/verify` | Live DRC, the DRC and LVS helpers for any layout (`verify.signoff`), the LVS mismatch list, kpex extraction (`verify.pex`), the tapeout GDS | [live-drc.md](docs/guide/live-drc.md), [lvs.md](docs/guide/lvs.md), [extraction.md](docs/guide/extraction.md) |
| `python/klayout_tools/schematic/constraints.py` | The constraint file next to the schematic: matching, symmetry, net classes, shields; detection and checks | [constraints.md](docs/guide/constraints.md) |
| `python/klayout_tools/sim` | Testbench configs: each cell simulated from its schematic or its kpex netlist (`python3 -m klayout_tools.sim`) | [simulation.md](docs/guide/simulation.md) |
| `python/klayout_tools/power` | PWR_FINGER, HW_FET; `power.analysis`: metal and S/D Ron, gate RC, design-space sweep | [pwr-finger.md](docs/guide/pwr-finger.md), [hw-fet.md](docs/guide/hw-fet.md), [power-library.md](docs/guide/power-library.md), [power-analysis.md](docs/guide/power-analysis.md) |
| `python/klayout_tools/matching` | CC_ARRAY: patterns, placement, routing, mismatch estimates | [centroid.md](docs/guide/centroid.md) |
| `python/klayout_tools/gen` | GUARD_RING, VIA_STACK | [generators.md](docs/guide/generators.md) |
| `python/klayout_tools/rtl` | RTL blocks: a Verilog block of the schematic placed as a room, sized, pinned and hardened with LibreLane, then placed back | [rtl-blocks.md](docs/guide/rtl-blocks.md) |
| `python/klayout_tools/workbench` | The GUI wiring: the klayout-tools menu (built from the action IDs), the Layout sidebar, the layer panel's Overlays group, on-demand LVS and kpex extraction | [unification.md](docs/archive/unification.md) |
| `python/klayout_tools/libraries.py` | The `sky130_tools` and `gf180mcu_tools` libraries, registered by `pymacros/klayout_tools.lym` | [unification.md](docs/archive/unification.md#klayout-libraries-one-per-pdk) |
| `python/klayout_tools/core` | Shared by all packages: PDK lookup, overlay layers and property keys, menu actions by ID, the sidecar's path and I/O | [unification.md](docs/archive/unification.md#core) |
| `python/klayout_tools/pdk` | One rule table per PDK, used by all of the above; gLayout `MappedPDK` export; rule probes against the PDK decks | [rule-table.md](docs/reference/rule-table.md) |

## Install

klayout-tools runs on Linux (or in the IIC-OSIC-TOOLS container): every device is drawn by Magic, and the
PDKs are found under `PDK_ROOT` (default `/foss/pdks`). It needs KLayout 0.30.5 or newer with Python, and numpy
in KLayout's Python; SciPy, Matplotlib and PyYAML are needed by some tools (`doctor` says which).

Once klayout-tools is listed on Salt Mine (DOC-2), install it in KLayout from **Tools > Manage Packages >
Install New Packages**; Salt installs klayout-magic-pcells, the dependency, with it. Until then, one script
clones both repositories, checks out the klayout-magic-pcells version `grain.xml` names, links both into
KLayout's Salt folder and runs the installation check; run it again to update:

```sh
curl -fsSL https://raw.githubusercontent.com/uoftasic/klayout-tools/main/scripts/install.sh | bash
# options: --ref v0.12.0 (a release instead of main), --dir <folder> (where the clones go,
# default ~/.local/share/klayout-tools-src); KLAYOUT_HOME is honoured
```

It leaves an existing install that it did not make (a Salt Mine install, a folder, a link to a checkout outside
`--dir`) alone, and says so. By hand,
for development, check out both repositories and link them into the Salt folder:

```sh
git clone https://github.com/uoftasic/klayout-magic-pcells.git /foss/designs/klayout-magic-pcells
git -C /foss/designs/klayout-magic-pcells checkout v0.6.5        # the version grain.xml names
git clone https://github.com/uoftasic/klayout-tools.git /foss/designs/klayout-tools
mkdir -p ~/.klayout/salt
ln -sfn /foss/designs/klayout-magic-pcells ~/.klayout/salt/klayout-magic-pcells
ln -sfn /foss/designs/klayout-tools ~/.klayout/salt/klayout-tools
```

Restart KLayout and run **klayout-tools > Check installation…** (or `python3 -m klayout_tools doctor`).

For experimental Rust verification, run `scripts/install.sh --with-rust` to install the plugin and build
RustDRC and RustLVS from the pinned RustEDA revision. This needs Rust 1.100 or newer, Cargo, and Python 3.11
or newer. If you already built both checkers, run `scripts/install.sh --rust-from /path/to/RustEDA` to register
them with your existing KLayout installation. Both options register the binaries in `KLAYOUT_HOME` so KLayout
can find them when launched from the desktop. The usual Live DRC, Run LVS, and Sign off commands retain
their existing engines. Find the optional checks under **More tools → Verify → Experimental Rust**.
[Rust verification guide](docs/guide/live-drc.md#experimental-rust-checks)

Optional: `scripts/third_party.sh` adds two adopted plugins (instance browser, instance freeze). Importing a
`.sch` needs xschem and the PDK's xschemrc (both in IIC-OSIC-TOOLS). Parasitic extraction needs kpex
(`klayout-pex`, also in IIC-OSIC-TOOLS; tested with 0.11.1). Constraint files need PyYAML (in IIC-OSIC-TOOLS).

## Tests

Inside an IIC-OSIC-TOOLS container, with klayout-magic-pcells checked out next to this repository (or `KMP_REPO`
pointing at it):

```sh
scripts/check.sh              # fast tier: about 90 s, no Magic, netgen, ngspice, xschem or GUI runs
scripts/check.sh schematic route    # named suites
scripts/check.sh full         # every suite and tests/verify
scripts/check.sh -j 2 full    # two test modules at a time instead of four (-j 1: one at a time)
```

`scripts/check.sh` sets `PDK=sky130A KMP_PDKS=sky130A KMP_PDK=sky130A` (the container's default PDK is
IHP SG13G2, which the tests don't use) and runs the test modules four at a time (`-j`, or `KT_JOBS`). The
modules that start an X server take turns, and each PDK deck, kpex, ngspice or CACE run gets two threads or
jobs (`KT_DECK_THREADS`), so a run uses about eight cores. It prints each suite's time and skip count, then the skipped tests by name,
kills any process a module left running, and removes the temporary files of the modules that passed;
`scripts/check.sh times` times every module on its own, to revise the fast tier. By hand, one suite is
`python3 -m unittest discover -s tests/<suite> -t .` with those variables set.

`tests/gui` runs KLayout under Xvfb and skips without klayout-tools in `~/.klayout/salt` (`scripts/check.sh` links both
checkouts there when nothing of that name is installed, as in the pinned image); tests needing xschem,
Magic, netgen or a PDK skip without them. `scripts/test_power.sh` and `scripts/test_plugins.sh` run the suites in
the pinned image. GitHub Actions runs the suites on pull requests that touch code, designs, tests, or CI
configuration, and on manual dispatch (`.github/workflows/plugins.yml`). `tests/kmp.py` finds
klayout-magic-pcells and loads the few test helpers borrowed from it.

## Docs and plan

| Where | What |
|---|---|
| [CHANGELOG.md](CHANGELOG.md) | What is available, what is still to come, and what each version added |
| [docs/ROADMAP.md](docs/ROADMAP.md) | The plan: status, decisions, milestones, every open item by workstream, investigations, backlog |
| [docs/guide/](docs/guide/) | How to use what exists: schematic-driven layout, routing, live DRC, LVS, RTL blocks, power devices and analysis, CC_ARRAY, generators |
| [docs/design/](docs/design/) | Designs for planned work, each tied to roadmap items |
| [docs/reference/](docs/reference/) | The shared rule table, the survey of other projects, upstream findings, [designs taped out](docs/reference/tapeouts.md) |
| [docs/archive/](docs/archive/) | Finished plans and original specs, with a map from the old phase numbers |
| [designs/](designs/README.md) | Reference designs: xschem schematics, netlists, testbenches, routed layouts |

## Licence

Apache-2.0 (see [LICENSE](LICENSE)).
