# Changelog

What klayout-tools can do now, what is still to come, and what each version added.

- **Available now:** the table in [Where things stand](docs/ROADMAP.md#where-things-stand) lists each area, the
  PDKs it works on and its guide.
- **Still to come:** the [roadmap](docs/ROADMAP.md#workstreams) lists every item by workstream; rows marked
  *Partial* say what is done and what is left, rows marked *Planned* are not started.
  [Order](docs/ROADMAP.md#order) says what comes next.
- **Needs checking by hand:** [TO_TEST.md](TO_TEST.md).

Item IDs (RTE-10, PWR-7) are the roadmap's. `git log --grep RTE-10` finds the work on one item.

## 0.13.1 (2026-12-07)

- Drag Segment picks wires on layers that are not in the layer list (a layout made by a script); only layers hidden
  in the layer list are skipped.
- The Miller OTA schematic's two blocks have their instance names back (`xinput`, `xoutput`) after a paste had
  saved a symbol file into them.
- This changelog.

## 0.13.0 (2026-12-07)

- **Drag Segment** (RTE-10, first phase): drag a straight run of a routed wire sideways; its neighbours stretch,
  the wire is redrawn and checked like a routed one, one undo step. Every routed leg now records its centreline.
  ([guide](docs/guide/routing.md#drag-segment))
- **Install script:** `scripts/install.sh` clones both packages, links them into KLayout and runs the
  installation check, until Salt Mine lists them (TPO-7). ([README](README.md#install))

## 0.12.0 (2026-12-06)

- Published at [uoftasic/klayout-tools](https://github.com/uoftasic/klayout-tools), next to klayout-magic-pcells,
  with docs for a public repository (TPO-7).
- Depends on klayout-magic-pcells 0.6.4.
- `schematic` imports nothing above it (PLT-3).

## 0.11.4 (2026-12-03)

- PWR_FINGER on gf180mcuD, and the gf180mcuD LDO and buck stage, signed off in both engines (PWR-7, REF-2).
- CACE datasheets for the LDO, buck, Miller OTA, bandgap and mixed-signal top (SIM-2).
- Abut and chain linked transistors (PLC-3); move a room with KLayout's Move and reconnect it (SCH-5).
- A 6-bit MIM capacitor DAC with a common top plate (MAT-3, REF-3); kpex gate-wiring capacitance (PWR-13).

## 0.11.3 (2026-12-02)

- **One package:** the `klayout_tools` namespace, one KLayout library per PDK, one menu, the `.kt.json` sidecar for
  rooms and pin plans, a shared core (PLT-1 to PLT-5).
- **Routing:** Move Routed leaves no dead ends and works on gf180mcuD (RTE-3), unroute a net or a connection
  (RTE-5, RTE-12), wire width per route (RTE-11), small pads grown to minimum area (RTE-8), faster searches (RTE-13).
- **Verification:** on-demand LVS (VER-4), Locate short (VER-3), kpex extraction (VER-5), signoff receipts
  (VER-8), Save tapeout GDS with density checks (PLT-4, PLT-6).
- **Power:** gate RC, net resistance, EM and IR from simulated currents, power ERC (PWR-2 to PWR-5).
- **RTL blocks:** supply pins, timing constraints, library comparison, run history; the buck with its PWM
  controller (RTL-1 to RTL-12).
- **Matching:** constraint files next to the schematic and their checker (MAT-1, MAT-2).
- **Schematic:** CDL netlists, `.param` and `.include`, following xschem's selection (SCH-1, SCH-3, SCH-6).
- **Simulation:** testbench configs with kpex views, power-stage templates, PVT grids, run records (SIM-1 to SIM-7).
- `python3 -m klayout_tools doctor` checks an installation (DOC-1); scripting API docs (DOC-3).

## 0.11.2 (2026-11-29)

- RTL blocks hardened with LibreLane inside an analog layout: floorplanning, pin preflight and edge repair.
- sky130A reference layouts; CC_ARRAY tools improved.

## 0.11.1 (2026-11-27)

- Import an xschem `.sch` directly, hierarchical schematics flattened at import.
- Rooms and repeated layout; blocks kept as layout cells.
- The Layout sidebar; live room overlays; live connectivity on cached device abstracts; maze routing in the Route
  tool.
- PWR_FINGER tiles sharing tap runners.

## 0.11.0 (2026-11-26)

- PWR_FINGER power FET.
- Click-and-route: the Route tool's hand wiring that follows the cursor.
- Poly resistors, MIM and MOM capacitors, diodes and bipolar transistors in schematic-driven layout.
- Routed LDO and buck power stage on sky130A.

## 0.10.0 (2026-11-25)

- First version as its own package, on top of klayout-magic-pcells: schematic-driven layout with ECO re-import,
  live DRC, the shared rule table, HW_FET and the finger-FET baseline, common-centroid arrays.
- The 5T OTA reference design, routed and signed off on sky130A and gf180mcuD.
