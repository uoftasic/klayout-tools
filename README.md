# klayout-tools

A Virtuoso-style IC layout flow built on KLayout, for the open PDKs (sky130A, gf180mcuD; IHP SG13G2 / SG13CMOS5L
later). It builds on [klayout-magic-pcells](https://github.com/uoftasic/klayout-magic-pcells), whose device PCells
are drawn by Magic's own generators, and adds the rest of the flow: schematic-driven layout from xschem, routing
by hand and by a router, live verification, power devices and power-aware analysis, matched structures,
supporting generators, and a shared, probe-checked rule table.

This repository holds both the plan and the code. The code moved here from the `roshan0282/klayout-magic-pcells`
fork (history kept); that fork is deprecated.

## In KLayout

**Tools > Layout sidebar** opens a dock with **Schematic**, **Route**, and **Verify** tabs. Use it to select rooms,
placed blocks, and individual devices, jump to open connections or DRC markers, and toggle live checks.
Select an RTL room in the **Schematic** tab to resize it, edit settings, place or check pins, harden it, or open run status.

**Tools > Schematic-driven layout** ([sdl.md](docs/sdl.md), [route.md](docs/route.md))

| Item | What it does |
|---|---|
| Import schematic... | An xschem schematic (the `.sch` itself, netlisted by xschem behind the scenes, or its LVS netlist) placed as Magic-backed PCells and linked to the layout (`<layout>.sdl.json`). Hierarchical schematics are flattened (devices named by instance path, parameters per instance). MOS, poly resistors, MIM and MOM capacitors, diodes, BJTs |
| Check connectivity (Ctrl+Alt+K) | Opens, shorts and floating terminals against the schematic; yellow flight lines join the pieces of each open net; says when the schematic changed since the last import |
| Live connectivity | Refreshes flight lines and connectivity results on the first 150 ms poll that sees an edit |
| Update from schematic (ECO)... | The changed schematic re-imported onto the placed and routed layout: placement and routing stay, the report lists added, removed, changed and renamed devices and nets |
| **Route** tool (toolbar) | Wire by hand, Altium-style: click on metal, the wire follows the cursor with one bend (around obstacles where it must), click for corners, `1` `2` `3` to change metal (vias added), click on the net's other metal to finish. Ctrl+click a flight line to have the router draw it, Shift+click for its whole net. Every wire is legal by construction against the rule table |
| Select room, Copy room..., Make block from room | Rooms (one per block instance of a hierarchical schematic, after PCB tools' rooms): select a room with its devices and wires to move it as one; repeat one room's placement and wiring onto the other instances of its block, as is or mirrored; turn a laid-out room into a block cell placed for every instance. A block that has its own cell (imported from its own schematic) is placed as that cell at import, and LVS compares block by block |
| RTL blocks → Resize RTL room..., RTL block settings..., Estimate RTL fit and preview PDN... | On sky130A, drag the room to size, choose a standard-cell library and timing, and preview core utilization and power geometry before placing pins. [RTL workflow](docs/DIGITAL_BOX_PLAN.md#in-klayout-today) |
| RTL blocks → Place RTL pins..., Check RTL pins..., Harden RTL block... | Place ports or ordered groups on tracks. Use the pin check to move the pins on a resized edge together. **RTL hardening status** shows the background run. Verified GDS replaces the block at the room origin. [RTL workflow](docs/DIGITAL_BOX_PLAN.md#in-klayout-today) |
| Route all flight lines (Ctrl+Alt+R), Label ports, Grow small metal | Everything the router can do at once; port labels and pins for LVS; pads no wire landed on grown to the minimum area |

**Tools > Live verify** ([live_verify.md](docs/live_verify.md)): width and space in-process as you draw, then the
PDK's DRC deck on the visible or just-edited area (sky130A, gf180mcuD).

**Libraries** (Instance browser):

| Library | Cells |
|---|---|
| `sky130_power` | **PWR_FINGER**, the metallised multi-finger power FET (buses on met2/met3, gate pad, body tie, tiles sharing tap runners for latch-up) ([pwr_finger.md](docs/pwr_finger.md)); **HW_FET**, a hybrid-waffle power MOSFET (1.8 V, 5 V, 16 V LDMOS) ([hybrid_waffle.md](docs/hybrid_waffle.md), [guide-power.md](docs/guide-power.md)) |
| `centroid` | **CC_ARRAY**, common-centroid arrays of any `*_magic` unit cell, with a balanced router ([centroid.md](docs/centroid.md)) |
| `sky130_gen`, `gf180mcu_gen` | **GUARD_RING** along any Manhattan outline, **VIA_STACK** sized by area or current ([generators.md](docs/generators.md)) |
| `sky130_magic`, `gf180mcu_magic`, ... | Every device of the PDK, drawn by Magic (from klayout-magic-pcells, with its Magic menu: DRC, extraction, netgen LVS) |

## From schematic to layout

To try hierarchical import, open the two-stage inverter chain for [sky130A](designs/hier_inv/sky130A/top.sch)
or [gf180mcuD](designs/hier_inv/gf180mcuD/top.sch). Each top schematic uses the inverter block in the same folder.

1. Draw the schematic in xschem (any hierarchy of your own blocks).
2. In KLayout (`PDK=sky130A klayout -e`, or a layout with the PDK's technology): Tools > Schematic-driven layout >
   Import schematic..., pick the `.sch`. The devices are parked below the cell, grouped by block.
3. Place them; Check connectivity (or Live connectivity) draws the flight lines.
4. Wire with the Route tool, by hand or by Ctrl+click; Route all for the rest; Label ports.
5. Live verify for DRC as you go; the Magic menu, or `klayout_power_pcells.verify`, for DRC and LVS in both
   engines ([klayout-lvs.md](docs/klayout-lvs.md)).
6. When the schematic changes: Update from schematic. Placement and routing stay; the check shows what to fix.

Reference designs built this way, each DRC-clean and LVS-matched in both engines ([designs/](designs/README.md)):
the 5T OTA (sky130A, gf180mcuD), an LDO with a PWR_FINGER pass device and a poly divider (sky130A), and a buck
power stage with PWR_FINGER switches and tapered drivers (sky130A). The sky130A Miller OTA and bandgap
demonstrate hierarchical analog signoff. The sky130A CMOS input stage and RTL encoder demonstrate top-level mixed-signal
signoff.

## What is here

| Package | What it is | Docs |
|---|---|---|
| `python/sdl` | Schematic-driven layout: xschem `.sch` or netlist import (hierarchy flattened), device maps per PDK, GDS-safe link, terminals from geometry, opens/shorts/flight lines, ECO | [sdl.md](docs/sdl.md) |
| `python/route` | Routing: wiring by hand that follows the cursor, and a maze router on the rule table (a flight line, or a terminal to its net); the Route tool and menu | [route.md](docs/route.md) |
| `python/live_verify` | Tools > Live verify | [live_verify.md](docs/live_verify.md) |
| `python/klayout_power_pcells` | `sky130_power`: PWR_FINGER, HW_FET; metal Ron, gate RC, design-space sweep; DRC/LVS helpers for both engines | [pwr_finger.md](docs/pwr_finger.md), [hybrid_waffle.md](docs/hybrid_waffle.md), [guide-power.md](docs/guide-power.md), [analysis.md](docs/analysis.md) |
| `python/klayout_centroid` | `centroid`: CC_ARRAY | [centroid.md](docs/centroid.md) |
| `python/klayout_gen` | `sky130_gen`, `gf180mcu_gen`: GUARD_RING, VIA_STACK | [generators.md](docs/generators.md) |
| `python/pdk_rules` | One rule table per PDK, used by all of the above; gLayout `MappedPDK` export; rule probes against the PDK decks | [rule-table.md](docs/rule-table.md) |

## Install

Two Salt packages side by side: klayout-magic-pcells (the dependency, `grain.xml` names the version) and this one.

```sh
git clone https://github.com/uoftasic/klayout-magic-pcells.git /foss/designs/klayout-magic-pcells
git -C /foss/designs/klayout-magic-pcells checkout v0.6.3        # the version grain.xml names
git clone https://github.com/roshan0282/klayout-tools.git /foss/designs/klayout-tools
mkdir -p ~/.klayout/salt
ln -sfn /foss/designs/klayout-magic-pcells ~/.klayout/salt/klayout-magic-pcells
ln -sfn /foss/designs/klayout-tools ~/.klayout/salt/klayout-tools
```

Optional: `scripts/third_party.sh` adds two adopted plugins (instance browser, instance freeze). Do not also
install the old `klayout-power-pcells` or `klayout-live-verify` packages: they register the same libraries and
menus. Importing a `.sch` needs xschem and the PDK's xschemrc (both in IIC-OSIC-TOOLS).

## Tests

Inside an IIC-OSIC-TOOLS container, with klayout-magic-pcells checked out next to this repository (or `KMP_REPO`
pointing at it):

```sh
export PDK=sky130A KMP_PDKS=sky130A KMP_PDK=sky130A
for s in rules sdl route designs gui power centroid gen lvs; do python3 -m unittest discover -s tests/$s -t .; done
python3 tests/live_verify/run.py
```

`tests/gui` runs KLayout under Xvfb and skips without klayout-tools in `~/.klayout/salt`; tests needing xschem,
Magic, netgen or a PDK skip without them. `scripts/test_power.sh` and `scripts/test_plugins.sh` run the suites in
the pinned image. GitHub Actions runs the suites on pull requests that touch code, designs, tests, or CI
configuration, and on manual dispatch (`.github/workflows/plugins.yml`). `tests/kmp.py` finds
klayout-magic-pcells and loads the few test helpers borrowed from it.

## Plan

| Document | Contents |
|---|---|
| [docs/ROADMAP.md](docs/ROADMAP.md) | Status, feature list (with Virtuoso analogues), survey of existing KLayout projects, remaining phases |
| [docs/MENU_REORGANIZATION_PLAN.md](docs/MENU_REORGANIZATION_PLAN.md) | Current menu inventory, workflow groups, and the first RTL submenu change |
| [docs/SDL_HIERARCHY_PLAN.md](docs/SDL_HIERARCHY_PLAN.md) | xschem `.sch` import, hierarchy, rooms and repeated layout, laid-out blocks kept as cells (all done) |
| [docs/PLACEMENT_PLAN.md](docs/PLACEMENT_PLAN.md) | Initial placement on import: parking (today), from the schematic, or by connectivity (springs and annealing); plan only |
| [docs/DIGITAL_BOX_PLAN.md](docs/DIGITAL_BOX_PLAN.md) | Digital boxes: the sky130A workflow in KLayout, a headless LibreLane experiment, and the mixed-signal integration plan |
| [docs/RTL_BOX_UI_PLAN.md](docs/RTL_BOX_UI_PLAN.md) | RTL room editing, pin repair, sizing and PDN previews, with verification status and follow-up work |
| [docs/HW_FET_SPEC.md](docs/HW_FET_SPEC.md) | The hybrid-waffle FET spec, plus next steps |
| [docs/COMMON_CENTROID_PREP.md](docs/COMMON_CENTROID_PREP.md) | Common-centroid design notes and literature review, plus next steps |
| [designs/](designs/README.md) | Reference designs: 5T OTA, LDO, buck stage; xschem schematics, netlists, testbenches, routed layouts |
| [docs/upstream-findings.md](docs/upstream-findings.md) | Problems found in the PDKs' decks and tools (kept here, not filed upstream) |

## Licence

Apache-2.0 (see [LICENSE](LICENSE)).
