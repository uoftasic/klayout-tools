# Unifying the package

Roadmap: **PLT-1** (core), **PLT-2** (the rename), **PLT-3** (RTL split and workbench); milestone **U**.
The overlay and sidecar work that follows is **PLT-4** and **PLT-5** ([overlays.md](overlays.md)).
Status: done (PLT-1 to PLT-3, version 0.12.0); milestone U is reached.
Decided Nov 29, 2026: there are no users yet, so names change freely and no compatibility
shims are kept; the product name stays `klayout-tools`.
Open decisions: none.

## Why

The package grew as seven top-level Python packages, five autorun macros, three library naming schemes and two
top-level menus. The result:

- **A dependency cycle.** `route` imports `sdl.check`, `sdl.terminals` and `sdl.importer`; `sdl` imports
  `route` and `live_verify` because the Layout sidebar lives in `sdl/sidebar.py`. `klayout_power_pcells.finger`
  imports `sdl.terminals`.
- **RTL inside `sdl`.** `rtl.py`, `rtl_ui.py`, `digital.py` and `rtl_pdn.tcl` are about 2,000 lines of a
  separate workflow.
- **Copied constants.** `ERROR_LAYER = (255, 0)` is defined four times; the room and pin-plan layers sit in
  `sdl/rooms.py` and `sdl/rtl.py`. Integer property keys are spread over five places: `sdl` uses 1 to 5,
  `route` uses 126, and `klayout_centroid/placer.py` also uses 1. That is harmless today because they tag
  different cells, but nothing guarantees it.
- **PDK detection redone everywhere.** About 20 modules work out the PDK themselves; `sdl.session.pdk_for` is
  one of several.
- **Menus by path.** Five modules insert menu entries, and some sidebar controls trigger hard-coded menu paths.
- **Short top-level names** (`sdl`, `route`, `rtl`) share KLayout's Python path with every other Salt package.
- **Library names that don't match:** `sky130_power` (sky130A only), `centroid` (no PDK in the name),
  `sky130_gen` / `gf180mcu_gen`. Each holds one or two cells, so placing them takes extra clicks.

## Target

### Python: one namespace

```
python/klayout_tools/
  core/        PDK lookup, overlay-layer and property-key registries, action registry, sidecar I/O
  pdk/         ← pdk_rules
  schematic/   ← sdl, without RTL and the sidebar
  route/       ← route
  verify/      ← live_verify, plus klayout_power_pcells/verify.py (DRC and LVS helpers for any layout)
  power/       ← klayout_power_pcells: devices; power/analysis/ holds ron, gate, sweep, finger
  matching/    ← klayout_centroid
  gen/         ← klayout_gen
  rtl/         ← sdl/rtl.py, rtl_ui.py, digital.py, rtl_pdn.tcl; tools/sdl/digital_box.py, check_digital_pins.tcl
  workbench/   ← sdl/sidebar.py and all menu wiring
```

Dependencies run one way:

```
core ← pdk ← schematic ← route ← workbench
                       ← verify, power, matching, gen, rtl ← workbench
```

`schematic.terminals` and `schematic.check` are the connectivity model that `route`, `power` and `rtl` use, so
they stay in `schematic` below them. Nothing below `workbench` imports a UI module of another package.

Tests mirror the packages (`tests/schematic`, `tests/route`, ...), and the README's and CI's test loops change
with them. `tools/` keeps its scripts, filed by package.

### `core`

| Module | Holds | Replaces |
|---|---|---|
| `core.pdk` | `current(view_or_layout)`: technology name → PDK, else `$PDK`; the list of supported PDKs | `sdl.session.pdk_for` and the per-module lookups |
| `core.overlays` | The overlay layer registry (255/0 PCell errors, 255/20 rooms, 255/21 RTL pin plans, 255/30 unit labels) with names, styles and whether each is kept in a tapeout GDS | The four `ERROR_LAYER`s, `ROOM_LAYER`, `PIN_PLAN_LAYER`; details in [overlays.md](overlays.md#a1-one-overlay-registry-prerequisite-for-everything-else) |
| `core.props` | Every integer user-property key, each with one owner and a test that keys are unique | The scattered `PROP`, `PROP_KEY`, `PROPERTY`, `*_PROPERTY` constants |
| `core.actions` | Registered actions by ID (title, shortcut, checkable state, handler); menus, the sidebar and tests call them by ID | Menu-path lookups in the sidebar and the GUI tests |
| `core.sidecar` | Reading and writing `<layout>.kt.json` and the `<layout>.kt/` work folder | `sdl.importer.sidecar_path`/`write_sidecar` and `<layout>.sdl.json`, `<layout>.sdl/` |

### KLayout libraries: one per PDK

| Library | Cells |
|---|---|
| `sky130_tools` | PWR_FINGER, HW_FET, CC_ARRAY, GUARD_RING, VIA_STACK |
| `gf180mcu_tools` | CC_ARRAY, GUARD_RING, VIA_STACK; PWR_FINGER and HW_FET after PWR-7 and PWR-8 |
| `sg13g2_tools` | After PDK-1 |

The names follow the dependency's (`sky130_magic`, `gf180mcu_magic`, `sg13g2_magic`). Cell names don't change.
CC_ARRAY is registered in each PDK's library and offers that PDK's unit cells only. The `*_magic` libraries are
the dependency's and stay as they are.

### One macro, one menu

`pymacros/klayout_tools.lym` registers the libraries and, with a main window, installs `workbench`. The menu
moves from Tools to one top-level **klayout-tools** menu:

The layout of the menu and the sidebar's tool tree is `workbench.menu` (`ESSENTIALS`, `FOLDERS`); revised on
Dec 1, 2026:

| Where | Commands |
|---|---|
| Top level | Import schematic, Update from schematic (ECO), Check connectivity, Route all flight lines, Label ports, Live connectivity, Live DRC, Run LVS, Save tapeout GDS |
| More tools > Schematic | Import, ECO, Check connectivity, Live connectivity, Clear flight lines |
| More tools > Rooms | Select room, Show room outlines, Copy room, Make block from room |
| More tools > RTL block | the twelve RTL room commands |
| More tools > Route | Route tool, Route all, Maze to destination, Unroute branch, Unroute shorted nets, Move with routing, Label ports, Grow small metal |
| More tools > Verify | DRC visible area, Live DRC, Clear live DRC markers, Locate short, Locate open, Run LVS, Power ERC |
| More tools > Extract and save | Extract parasitics (kpex), Save tapeout GDS |
| Top level | Layout sidebar, Check installation |

The sidebar shows the same folders as a tree (the RTL block folder only while an RTL room is picked). Every tool
stays in a menu, since KLayout binds custom shortcuts to menu items only. Shortcuts stay: Ctrl+Alt+K
(connectivity), Ctrl+Alt+R (route all), Ctrl+Alt+D/L (DRC). Checkable items and the sidebar share one action
state. Only the Route tool has a toolbar button; Unroute, Move Routed, RTL Pins and Resize RTL Room keep hidden
toolbar entries, because KLayout switches only to modes that have one. CC_ARRAY is dragged from its library like
any PCell; Save schematic link went, since the link is written whenever the layout is saved.
The Magic menu stays with the dependency.

### The sidecar

`<layout>.kt.json` replaces `<layout>.sdl.json`, and `<layout>.kt/` replaces `<layout>.sdl/` for xschem's
netlists and run folders. PLT-2 only renames it and keeps the content (schematic link, per-cell links,
overrides). PLT-5 adds rooms, pin plans and run state ([overlays.md](overlays.md#part-c-rooms-and-pin-plans-in-a-sidecar-instead-of-the-gds)).

### `grain.xml`

Title and description cover the whole flow: schematic-driven layout, routing, live verification, RTL blocks,
power devices, matched arrays, generators and the rule table. Version 0.12.0.

## Steps

1. **PLT-1, core (done).** `core` exists as `klayout_tools.core`, next to the current packages, and they use it.
   No behaviour change. What it found: the PDK was looked up in two places (`sdl.session.pdk_for`,
   `live_verify.pdk.current`) plus a technology-name check in `klayout_centroid.ui`; the other modules take the
   PDK as a parameter. Property key 1 is used by both `sdl.importer` and CC_ARRAY's placer, declared in
   `core.props.SHARED` as a known clash. Menu actions have IDs (`schematic.live`, `route.all`, ...); the sidebar
   and the GUI test use them, and `tests/core` fails on a new menu-path lookup, layer-255 tuple, literal
   property key or technology-name map outside `core`.
2. **PLT-2, the rename (done, Nov 30, 2026),** in six commits on one branch:
   1. the packages moved under `klayout_tools` with `git mv` (history kept) and every import rewritten; the
      tests and tools follow (`tests/schematic`, `tests/matching`, `tests/pdk`, `tests/verify`,
      `tools/schematic`, `tools/verify`);
   2. `klayout_tools.libraries` registers `sky130_tools` and `gf180mcu_tools`, `pymacros/klayout_tools.lym` is
      the one macro, and `klayout_tools.workbench.menu` builds the one menu from the action IDs;
   3. the sidecar is `<layout>.kt.json`, the work folder `<layout>.kt/`;
   4. CC_ARRAY's labels moved to 255/30 (overlays A3) and its property key to 6, so `SHARED` is empty;
   5. the reference designs were regenerated from their scripts and compared by per-layer XOR
      (`tools/compare_gds.py`);
   6. `grain.xml` 0.12.0 and the docs.

   Departures from the target above: `power/finger.py` stays in `power` (it draws the device;
   `power/analysis/` holds `ron`, `gate` and `sweep`); `workbench` already holds the menu, the layer panel's
   Overlays group and on-demand LVS, while the sidebar and RTL still move in PLT-3.

   What the regeneration found: the bandgap, the Miller OTA, the buck and the gf180mcuD OTA have the same
   geometry as before; the sky130A OTA and the LDO (built on the OTA's routing) lose 20 met1 slivers 0.03 um tall
   at gate contact bars, 0.42 um2 in all. Regenerating from the commit before PLT-2 gives the same new geometry,
   so the committed layouts were older than their scripts, not changed by the rename. `mixed_top` contains
   nothing that was renamed and was not regenerated (that needs a LibreLane run); its signoff test passes on it.
   **Exit:** every suite passes, and every reference design passes DRC in both decks and LVS in both engines.
3. **PLT-3, split (done, Nov 30, 2026).** `rtl` holds `blocks.py` (was `sdl/rtl.py`), `digital.py`, `ui.py`
   and `rtl_pdn.tcl`, with `tools/rtl/` and `tests/rtl/`; `workbench` holds the sidebar, the menu, the layer
   panel and LVS. Two links still point upward and are made at call time, not by an import:
   `schematic.extensions` lets `rtl` register the "rtl" instance kind and `route` the block-pin labeller, and
   the packages' `register()` look up `klayout_tools.libraries` by name. The schematic UI no longer makes the
   RTL UI (the workbench does) and the route UI is given the schematic UI instead of importing it.
   `tests/core/test_imports.py` checks that the package graph has no cycle, that only the entry points import
   `workbench` and `libraries`, and that no package imports another package's UI module.

## Risks

- **Regenerated reference layouts differ from the committed ones.** Compare each regenerated GDS with the old
  one by per-layer XOR before accepting it; any difference other than library names is a finding.
- **GUI tests address menus by path.** They switch to action IDs in step 1, before anything moves.
- **The KLayout cache of PCell variants** keys on the library name; old cache entries are simply unused.
