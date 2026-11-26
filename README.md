# klayout-tools

A Virtuoso-style IC layout flow built on KLayout, for the open PDKs (sky130A, gf180mcuD; IHP SG13G2 / SG13CMOS5L
later). It builds on [klayout-magic-pcells](https://github.com/uoftasic/klayout-magic-pcells), whose device PCells
are drawn by Magic's own generators, and adds what nobody else covers: power devices, power-aware analysis, matched
structures, supporting generators, live verification and a shared, probe-checked rule table.

This repository holds both the plan and the code. The code moved here from the `roshan0282/klayout-magic-pcells`
fork (history kept); that fork is deprecated.

## What is here

| Package | What it is | Docs |
|---|---|---|
| `python/klayout_power_pcells` | `sky130_power` library: **HW_FET**, a hybrid-waffle power MOSFET (1.8 V, 5 V, 16 V LDMOS), drawn from raw layers and checked with the KLayout deck, Magic DRC and netgen LVS; **PWR_FINGER**, the metallised multi-finger power FET (Magic's device, S/D fingers on met2 to buses on met2/met3, gate pad), DRC-clean and LVS-matched in both engines; metal Ron, gate RC and design-space sweep | [hybrid_waffle.md](docs/hybrid_waffle.md), [guide-power.md](docs/guide-power.md), [analysis.md](docs/analysis.md) |
| `python/klayout_centroid` | `centroid` library: **CC_ARRAY**, common-centroid arrays of any `*_magic` unit cell, with a balanced router | [centroid.md](docs/centroid.md) |
| `python/klayout_gen` | `sky130_gen`, `gf180mcu_gen`: **GUARD_RING** (any Manhattan outline) and **VIA_STACK** (by size or current) | [generators.md](docs/generators.md) |
| `python/route` | Click-and-route: a maze router on the rule table, one connection at a time (flight line, or terminal to net); the Route tool and Route all in Tools > Schematic-driven layout | [route.md](docs/route.md) |
| `python/live_verify` | Tools > Live verify: in-process width/space, then the PDK deck on the visible or just-edited area | [live_verify.md](docs/live_verify.md) |
| `python/sdl` | Schematic-driven layout: xschem netlist → Magic PCells with a GDS-safe link, updates, opens/shorts with flight lines | [sdl.md](docs/sdl.md) |
| `python/pdk_rules` | One rule table per PDK, used by all of the above; gLayout `MappedPDK` export; rule probes against the PDK decks | [rule-table.md](docs/rule-table.md) |

`klayout_power_pcells.verify` also runs the PDKs' own KLayout LVS decks ([klayout-lvs.md](docs/klayout-lvs.md)).

## Install

Two Salt packages side by side: klayout-magic-pcells (the dependency, `grain.xml` names the version) and this one.

```sh
git clone https://github.com/uoftasic/klayout-magic-pcells.git /foss/designs/klayout-magic-pcells
git clone https://github.com/roshan0282/klayout-tools.git /foss/designs/klayout-tools
mkdir -p ~/.klayout/salt
ln -sfn /foss/designs/klayout-magic-pcells ~/.klayout/salt/klayout-magic-pcells
ln -sfn /foss/designs/klayout-tools ~/.klayout/salt/klayout-tools
```

Do not also install the old `klayout-power-pcells` or `klayout-live-verify` packages: they register the same
libraries and menus.

## Tests

Inside an IIC-OSIC-TOOLS container, with klayout-magic-pcells checked out next to this repository (or `KMP_REPO`
pointing at it):

```sh
export PDK=sky130A KMP_PDKS=sky130A KMP_PDK=sky130A
for s in rules sdl route power centroid gen lvs; do python3 -m unittest discover -s tests/$s -t .; done
python3 tests/live_verify/run.py
```

`scripts/test_power.sh` and `scripts/test_plugins.sh` run the same in the pinned image (CI: `.github/workflows/plugins.yml`).
`tests/kmp.py` finds klayout-magic-pcells and loads the few test helpers borrowed from it.

## Plan

| Document | Contents |
|---|---|
| [docs/ROADMAP.md](docs/ROADMAP.md) | Status, feature list (with Virtuoso analogues), survey of existing KLayout projects, remaining phases |
| [docs/HW_FET_SPEC.md](docs/HW_FET_SPEC.md) | The hybrid-waffle FET spec, plus next steps |
| [docs/COMMON_CENTROID_PREP.md](docs/COMMON_CENTROID_PREP.md) | Common-centroid design notes and literature review, plus next steps |
| [docs/SDL_HIERARCHY_PLAN.md](docs/SDL_HIERARCHY_PLAN.md) | xschem `.sch` import, hierarchical schematics flattened, rooms and repeated layout, laid-out blocks kept as cells |
| [designs/](designs/README.md) | Reference designs (5T OTA so far): xschem schematics, netlists, testbenches for sky130A and gf180mcuD |
| [docs/upstream-findings.md](docs/upstream-findings.md) | Problems found in the PDK decks (kept here, not filed upstream) |

## Licence

Apache-2.0 (see [LICENSE](LICENSE)).
