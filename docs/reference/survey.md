# Survey: what exists elsewhere

Two passes, Nov 2026: web search, the Salt.Mine package index (sami.klayout.org) and the GitHub `klayout` topic.
Re-survey every 3 months (check Salt.Mine's "recently added" list and the GitHub `klayout` topic) and update the
[roadmap](../ROADMAP.md) if another project closes a gap first. The source-level review behind the SDL decision
is [prior-art-sdl.md](../archive/prior-art-sdl.md).

Not evaluated yet: fastdrc, ParamSemi.

The survey covered web search, the Salt.Mine package index (sami.klayout.org), and the GitHub `klayout` topic.

## Schematic-driven layout and connectivity, inside KLayout

| Project | What it does | Status / PDKs / licence | Decision |
|---|---|---|---|
| [JKU NetlistImportPlugin](https://github.com/iic-jku/klayout-netlist-import) + [ConnectivityInspectionPlugin](https://github.com/iic-jku/klayout-connectivity-inspection) | Netlist import places PCells and stores instance and net information. The inspection plugin reads it back to draw ratsnest/flywires and show terminals. PCells can mark their pin polygons with terminal names | GPL-3. Early: no releases, unfinished usage docs. Examples use IHP `SG13_dev`; there is a `pdks` folder. Same team as kpex and IIC-OSIC-TOOLS | Studied, not used: its link doesn't survive GDS ([prior-art-sdl.md](../archive/prior-art-sdl.md)); own `sdl` built, with its ideas |
| [IIC SDL forks](https://github.com/mwolodzk/klayout-netlist-import) ([connectivity](https://github.com/mwolodzk/klayout-connectivity-inspection)) | Variants of the JKU plugins for SDL workflows: netlist import, connectivity with flight lines | SG13G2 + X-FAB XH018 | The sidecar model `sdl` follows |
| [klayout-NAT](https://github.com/flagar0/klayout_nat) | xschem netlist → SG13G2 PCells (optionally at schematic positions), ratsnest, DRC on save, Magic PEX panel, W/L update from a new netlist | v1.2, Nov 2026; IHP only. Licence not checked yet | Dropped: IHP-only, GPL-3 |
| [OpenOrchestrator](https://github.com/IFTE-EDA/OpenOrchestrator) (TU Dresden) | JSON event bus between xschem and KLayout; cross-probing only so far | Early; licence not stated | Possible cross-probing transport |
| [mwolodzk instance browser / freeze](https://github.com/mwolodzk/klayout-instance-browser-plugin) | Browse instances grouped by cell; lock instances | Small Salt plugins | **Adopted** (`scripts/third_party.sh`) |

## Whole design environments

| Project | What it is | Status | Decision |
|---|---|---|---|
| [OpenLayout](https://github.com/vhdani04/OpenLayout) | Hub driving xschem + KLayout: lib/cell/view manager, connectivity panel, FasterCap PEX, sim tool with corners and post-layout configs | GPL-3; **ASAP7 only**; no releases | Study its architecture |
| [Undine](https://github.com/kadomoto-lab/undine-eda) | Web-based, AI-native custom IC environment: xschem-compatible schematics, layout from PCells or schematic, KLayout/Magic/Netgen DRC/LVS, PEX, ngspice corners, MCP server, per-cell design intent | Apache-2.0; **alpha**; sky130, gf180, IHP | **Watch closely**; possible host for our generators; intent format overlaps our constraint file |
| [Revolution EDA](https://github.com/eskiyerli/revolution-eda) | Own schematic and layout editors, config views, LVS, Xyce ADE | v0.9 (Jun 2026); may not be resold; sim plugins binary-only | Reference only |
| [klayout-penguin](https://github.com/PenguinEino/klayout-penguin) | KLayout fork with feedback while drawing: a path stops at the smallest spacing, moved shapes snap to spacings and to each other, `V` places a via, violations are marked in place; devices are placed from an xschem schematic one by one with flight lines | GPL-3; TR-1um only; source published on Dec 26, 2026 (commit `de932f3`) | Ideas only, from its README and pictures: VER-1's measured values, the halos (RTE-1), the via key (RTE-18), the snapping in Move Routed (RTE-19) and 45° bends (RTE-20). Its code is not used, since klayout-tools is Apache-2.0. Look again as it grows |
| [ORDeC](https://ordec.readthedocs.io/) (TU Berlin) | HDL-based entry plus web UI, schematic to layout | Active research platform | Reference |

## Extraction, simulation, verification

| Project | Use here |
|---|---|
| [KLayout-PEX (kpex)](https://iic-jku.github.io/klayout-pex-website) | **Adopt** for RC extraction. Early stage: Magic wrapper (CC, RC) usable; FasterCap CC and 2.5D R "pending QA"; FastHenry R/L planned. Already in IIC-OSIC-TOOLS |
| [CACE](https://github.com/efabless/cace) | **Adopt** as the simulation engine: corners, Monte Carlo, datasheet, schematic/layout/RC-extracted sources |
| [klayout_em_export](https://github.com/VolkerMuehlhaus/klayout_em_export) (Salt) | Exports layouts to Palace/openEMS. Use for VER-6 (Palace C/L) |
| [gds2palace](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2), [KQCircuits Elmer export](https://iqm-finland.github.io/KQCircuits/user_guide/simulation/simulation_scripts.html) | Reference code for Elmer (DC conduction, thermal) and Palace geometry export |
| [fastdrc](https://github.com/edacommons/fastdrc) | Rules drawn by example, compiled to KLayout and other checkers. Not needed for the rule probes; not evaluated |
| [ihp-sg13g2-ams-chip-template](https://github.com/iic-jku/ihp-sg13g2-ams-chip-template) | Reference for circuit-level CI targets (LVS/PEX/CACE) |

## Generators and PDK abstraction

| Project | Use here |
|---|---|
| [gdsfactory sky130](https://github.com/gdsfactory/skywater130) | Python MOSFETs re-implemented to match Magic. klayout-magic-pcells calls Magic itself, so this is only a reference |
| [gLayout](https://pypi.org/project/glayout/) (OpenFASOC) | `MappedPDK` rule/layer abstraction for sky130 and gf180. Schema reference for the shared rule table |
| [sky130_klayout_pdk](https://github.com/efabless/sky130_klayout_pdk) | sky130 KLayout tech and LVS script, for the KLayout-deck LVS test |
| [ihp-gdsfactory](https://pypi.org/project/ihp-gdsfactory/), [IHP pycell4klayout-api](https://github.com/IHP-GmbH/pycell4klayout-api) | IHP reference geometry for porting our generators |
| [laygo2](https://laygo2.github.io/), Substrate, BAG3 | Grid concepts for click-and-route |
| [MAGICAL](https://github.com/magical-eda/MAGICAL), [ALIGN](https://github.com/ALIGN-analoglayout/ALIGN-public) | Symmetry/matching constraint extraction to pre-fill the constraint file; ALIGN's constraint vocabulary. Not a base for the flow |
| [ParamSemi](https://github.com/ETHER-Lab-Columbia/ParamSemi) (Salt) | Minor reference |

## Editor plugins and automation

| Project | Use here |
|---|---|
| [JKU Productivity Suite](https://iic-jku.github.io/klayout-productivity-suite/) | Align, move, pin, library manager, backups. **Adopted** (in the image) |
| [klayout-klink](https://github.com/klinkdev2026/klayout-klink) | External/AI control of KLayout, routing, live LVS, MCP (Apache-2.0, alpha). Router evaluated (Nov 26): FlexDR-style batch track routers without spacing/min-area rules; not adopted ([routing.md](../guide/routing.md#why-not-klinks-router)) |
| [klayout-draw-mcp](https://github.com/geniuskey/klayout-draw-mcp), klive | Other MCP / live-view bridges. Minor |
| [PocketTools](https://github.com/serolugo/klayout_pocketTools) | Layer search, booleans, experimental PDK manager. Minor |

---

## Gaps no surveyed project covers (where klayout-tools builds)

Struck-through parts are built (see the roadmap's status table).

- **Power devices:** HW FET on more PDKs, sense FET, segmented FET, ~~a metallised multi-finger power FET~~ (sky130A),
  HV devices.
- **Power analysis and signoff:** validated metal Ron, EM/IR from simulated currents, SOA, voltage-aware spacing,
  latch-up checks for any layout; Ron/IR and gate RC for any net or device, not just HW_FET.
- **Matching:** a constraint file checked against the layout; diffusion sharing in CC arrays; matched passives
  (resistor arrays, capacitor DACs); analog building blocks; mismatch estimates in reports.
- **Editing UX and routing:** ~~live incomplete-nets~~, ~~design-rule-driven halos~~, ~~click-and-route~~, symmetric
  editing, LVS debug aids.
- ~~**Schematic-driven layout for sky130/gf180** inside KLayout, with ECO updates~~ (`sdl`); left: cross-probing with
  xschem, more device kinds.
- **Chip integration:** abstracts for digital P&R, top-level assembly and LVS with digital blocks.
- **Adoption:** a reference-design suite, end-to-end tutorials, distribution in the usual open-source tool bundles.
  None of the surveyed projects ships a complete worked example for sky130/gf180 analog layout inside KLayout.
