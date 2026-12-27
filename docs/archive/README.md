# Archive

Finished plans, original specs and dated reviews. They are kept for their reasoning and are not maintained:
paths, phase numbers and statuses in them are as they were when written. Current work is in the
[roadmap](../ROADMAP.md), and current behaviour is in the [guides](../guide/).

| File | What it was |
|---|---|
| [hw-fet-spec.md](hw-fet-spec.md) | The original HW_FET spec; the implementation is in [hw-fet.md](../guide/hw-fet.md) |
| [common-centroid-prep.md](common-centroid-prep.md) | CC_ARRAY design notes and literature review; the implementation is in [centroid.md](../guide/centroid.md) |
| [sdl-hierarchy-plan.md](sdl-hierarchy-plan.md) | xschem `.sch` import, hierarchy, rooms, blocks kept as cells (done); its follow-ups are in [schematic-import.md](schematic-import.md) |
| [schematic-import.md](schematic-import.md) | Importer gaps against efabless's sky130 importer: `.param`, `.include`, more sky130 devices (SCH-3, done) |
| [unification.md](unification.md) | One package, one library per PDK, one macro and menu, the shared `core` (PLT-1 to PLT-3) |
| [overlays.md](overlays.md) | Overlay layers, the tapeout GDS and the `<layout>.kt.json` sidecar (PLT-4, PLT-5) |
| [prior-art-sdl.md](prior-art-sdl.md) | Source review of OpenLayout, the JKU plugins and others, which led to building `sdl` (now `klayout_tools.schematic`) |

## Where earlier plan files went

| Old file | Now |
|---|---|
| `ROADMAP.md` (phases 0–10, track R) | Rewritten as [ROADMAP.md](../ROADMAP.md) by workstream; its survey is [survey.md](../reference/survey.md) |
| `DIGITAL_BOX_PLAN.md`, `RTL_BOX_UI_PLAN.md` | User docs in [rtl-blocks.md](../guide/rtl-blocks.md); the remaining design in [rtl.md](../design/rtl.md) |
| `LAYOUT_XL_GAPS.md` | [layout-features.md](../design/layout-features.md), triaged |
| `OVERLAY_LAYERS_PLAN.md` | [overlays.md](overlays.md) |
| `PERFORMANCE_PLAN.md` | [live-performance.md](../design/live-performance.md) |
| `PLACEMENT_PLAN.md` | [placement.md](../design/placement.md) |
| `MENU_REORGANIZATION_PLAN.md` | Superseded by the single menu in [unification.md](unification.md) |

## Old phase numbers

Older commits and the archived files cite phases. They map to the roadmap's items like this:

| Old phase | Items now |
|---|---|
| 0 Consolidate, evaluate, set up (0.3 rule table, 0.4 KLayout LVS, 0.5 SDL bake-off, 0.6 small tools, 0.8 reference schematics) | Done |
| 1 HW_FET generator | Done on sky130A; ports PWR-8; sense and segmented FET in the backlog |
| 2 Common-centroid generator | Done on sky130A; MAT-2 (diffusion sharing, array guard ring), MAT-3, MAT-8 |
| 3 Schematic-driven layout | Done (M2); 3.1 cross-probing SCH-1; 3.2 layout-to-schematic sync not planned; 3.3 device kinds done; 3.4 hierarchy done; 3.5 power device choice SCH-2 |
| 4 Power analysis | 4.1 PWR-1; 4.2 PWR-2; 4.3 VER-5; 4.4 VER-6; milestone M3 |
| 5 Editing UX and routing | 5.1 live checks done, VER-1, VER-2; 5.2 RTE-1; 5.3 click-and-route done, RTE-2 to RTE-8; 5.4 MAT-3; 5.5 PLC-4; 5.6 VER-3; 5.7 sidebar done, PLT-7; 5.8 room overlays done, SCH-5; exit is milestone E |
| 6 Constraints, building blocks, power signoff | 6.1 MAT-1; 6.2 MAT-2; 6.3 PWR-4; 6.4 and 6.5 PWR-5; 6.6 MAT-4; 6.7 PWR-3, MAT-5; 6.8 GEN-1; milestone M4 |
| 7 Simulation environment and configs | 7.1 SIM-1; 7.2 SIM-2, SIM-5; 7.3 SIM-3; 7.4 SIM-4; exit is milestone S |
| 8 Ports and tapeout plumbing | 8.1 PWR-7, PWR-8, PDK-1; 8.2 and 8.4 PLT-6, PWR-9; 8.3 PLT-8; 8.5 PDK-2; exit is milestone T |
| 9 Hierarchy and mixed-signal integration | 9.1 RTL-10; 9.2 RTL workflow done on sky130A, RTL-12; 9.3 RTL-11; 9.4 SCH-6, PLC-5; milestone M5 |
| 10 Documentation, examples, distribution | DOC-1 to DOC-4; milestone M6 |
| Track R, reference designs | R1 REF-1; R2 REF-2; R3 Miller OTA done; R4 bandgap done, REF-6; R5 REF-3; R6 RTL-12 |
