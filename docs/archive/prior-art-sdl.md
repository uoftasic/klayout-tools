# Prior art for schematic-driven layout: source review

Nov 25, 2026. Read for roadmap Phase 0.5 (the SDL bake-off) and Phase 3 (schematic-driven layout), and for the
Phase 5 editing items. Shallow clones of each project's default branch; read only, nothing run.

| Project | Commit | Size (Python) | Licence | PDKs |
|---|---|---|---|---|
| [vhdani04/OpenLayout](https://github.com/vhdani04/OpenLayout) | 7b25375 (2026-11-03) | 24.8k lines | GPL-3 | ASAP7 only |
| [iic-jku/klayout-netlist-import](https://github.com/iic-jku/klayout-netlist-import) | 569657a (2026-08-10) | 3.6k | GPL-3 | IHP SG13G2 (`pdks/ihp-sg13g2.json`) |
| [iic-jku/klayout-connectivity-inspection](https://github.com/iic-jku/klayout-connectivity-inspection) | b41b646 (2026-08-10) | 1.1k (+ KLayoutPluginUtils) | GPL-3 | any, if the PCells tag their pins |
| [mwolodzk/klayout-netlist-import](https://github.com/mwolodzk/klayout-netlist-import) (SDL fork of JKU) | 2b01460 (2026-09-07) | 8.1k, with tests | GPL-3 | IHP SG13G2 |
| [flagar0/klayout_nat](https://github.com/flagar0/klayout_nat) (klayout-NAT) | 4f4d746 (2026-11-17) | 3.2k | GPL-3 | IHP SG13G2, hard-coded |

**All five are GPL-3.** klayout-tools is Apache-2.0, so it can depend on them as separate Salt packages and send
changes upstream, but must not copy their code. This closes the roadmap's open item on klayout-NAT's licence.

## How each one does the four things SDL needs

| | Device mapping (netlist → PCell) | Where the link is stored | How terminals are found | Opens / shorts / flight lines |
|---|---|---|---|---|
| **OpenLayout** | Code (`generate.py`): FinFETs → its own ASAP7 PCells, std cells → library cells, subcircuits → their layout views | `<cell>.ol.json` next to the layout + GDS property 1 = `ol:<instance>` on each instance | Computed from the PCell's parameters (`mos_geometry_from`) for its own devices; pin shapes/labels for cells | `LayoutToNetlist` over the conductor stack, `probe_net` at each terminal, clusters per net; flight lines = MST between clusters; shorts = one cluster owning two nets |
| **JKU NetlistImport + ConnectivityInspection** | Data: per-PDK JSON (`netlist_device` → library/cell, `parameter_mapping` `"w": "@w"`, `netlist_node_order`, multiplier) | String-keyed instance properties (`INSTANCE_INFO__*`: lib, cell, instance name, hierarchy path, local and global net maps) | **Shape properties inside the PCell**: `PIN_INFO__PIN_NAME` / `PIN_INFO__TERM_NAME` on the pin shapes (IHP's `SG13_dev` sets them) | Overlay of terminal boxes and names; ratsnest from the stored net map |
| **mwolodzk SDL fork** | JKU's JSON | **Sidecar `<layout>.sdl.json`** (expected connectivity, source and layout hashes, bindings) + a KLayout-independent model (`sdl_model.py`) | A per-PDK **adapter** run as a batch process, returning `PhysicalComponent` and `PinAccessPoint` objects | Expected vs observed → findings in `.sdl.lyrdb`; MST flight lines (k−1 edges for k components) only for OPEN findings; stable IDs `top/subckt/device/pin` |
| **klayout-NAT** | Code: one regex per SPICE model → SG13G2 PCell (`ihp130_pcell_templates.py`) | Integer user properties (1 = name, 2 = terminal nets, 3 = pin direction); a wrapper cell per device | Metal1 pin shapes it draws itself | Ratsnest as `pya.Annotation` rulers, redrawn on selection changes |

Other relevant pieces:

- **ECO / update from schematic.** OpenLayout and klayout-NAT both match instances by name, change parameters in
  place, never delete removed parts (they are reported), and park new parts outside the cell (OpenLayout: rows
  below y = 0). This is exactly roadmap Phase 3.5; copy the behaviour, not the code.
- **Property keys and GDS.** klayout-NAT notes that GDS drops string property keys, which JKU's `INSTANCE_INFO__*`
  and `PIN_INFO__*` keys are. **Checked (KLayout 0.30.14): GDS keeps only integer-keyed properties, on instances
  and shapes; OASIS keeps both.** JKU's instance links are lost in a GDS file; pin tags inside PCells survive
  because the library redraws the cells. The mwolodzk sidecar sidesteps this.
- **Design-rule-driven editing** (OpenLayout `drd.py`, 549 lines): notify-only. While a shape is drawn or moved, every
  gap under the minimum to a neighbour is outlined with a dimension label; width, area and enclosures are checked
  on the shape merged with what it touches; shapes that touch are taken as connected. Rule specs are per layer
  (`lines`, `hv`, `plain`) plus inter-layer pairs. This is a direct model for roadmap Phase 5.2 (DRD halos), fed
  by `pdk_rules` instead of a hand-written ASAP7 table.
- **Path tool** (OpenLayout `path_tool.py`, a `pya.Plugin`): model for the Phase 5.3 wire tool.
- **Config views and simulation** (OpenLayout `olsim/`): schematic vs extracted per cell or instance, corners,
  sweeps. Reference for Phase 7, which plans CACE as the engine.

## What this means for the plan

1. **Phase 3 base: JKU's two plugins, with the mwolodzk fork's sidecar model as the direction.** JKU's mapping is
   data, so sky130A and gf180mcuD support starts as two JSON files mapping xschem devices to `sky130_magic` /
   `gf180mcu_magic` PCells (plus `sky130_power`, `centroid`, `*_gen` as custom devices). klayout-NAT is IHP-only
   code and doesn't need evaluating further; OpenLayout is ASAP7-only and built around its own PCells.
   The JKU plugins are already installed here (`~/.klayout/salt/NetlistImportPlugin`, `KLayoutPluginUtils`).
2. **Pin tagging is the critical path.** ConnectivityInspection, and any adapter, needs to know which shapes are a
   device's terminals. Magic-backed cells have labels only. Two routes:
   - in klayout-magic-pcells (uoftasic): set `PIN_INFO__*` shape properties on the shapes under Magic's terminal
     labels, or add pin shapes on a separate datatype. The parity harness must ignore them (properties don't
     change geometry; a separate datatype is excluded from the compare).
   - in klayout-tools only: an **adapter** that finds terminals from Magic's labels in each cell, which is what the
     mwolodzk design does for IHP. No change to the device package.
   The adapter route needs no upstream change and works on existing layouts, so start there; propose the shape
   properties upstream once the adapter shows which shapes are right.
3. **Our own generators tag their pins at once.** HW_FET, CC_ARRAY, GUARD_RING and VIA_STACK already draw pin and
   label layers; adding the `PIN_INFO__*` properties there is a small change in this repository.
4. **The opens/shorts engine is ours to write, on `LayoutToNetlist`.** OpenLayout and mwolodzk do the same thing:
   extract, probe each terminal, cluster per net, MST flight lines. Our version takes its layer stack from
   `pdk_rules` (`STACK`, layers) and its terminals from the adapter, and runs in the background like live DRC
   (tier 0/1 pattern in `live_verify`). This is roadmap Phase 5.1 (live incomplete nets), and it doubles as the
   Phase 3 exit check before LVS.
5. **DRD halos (Phase 5.2)** follow OpenLayout's notify-only design with `pdk_rules` values; the rule table needs
   per-layer spacing kinds added (line-end vs side) only where a PDK has them.

## Outcome (Nov 25, 2026)

Steps 1-4 below are done, as `python/sdl` ([sdl.md](../guide/schematic.md)), not on JKU's importer: its parameter mapping can't
express Magic's per-finger width (`w = W / nf`) or gf180's units, and its links don't survive GDS. Step 5 (route
the OTA and pass LVS) is next.

## Proposed next steps (Phase 3, first two weeks)

1. **Round-trip check** (half a day): import a small netlist with JKU's plugin on IHP, save as GDS and OASIS,
   reopen, see which properties survive. Decides sidecar vs properties.
2. **Device maps** (2 days): `pdks/sky130A.json` and `pdks/gf180mcuD.json` for JKU's importer, covering the
   reference-design devices (nfet/pfet 1.8 V and 5 V, high-R poly, MIM; gf180 3.3 V nfet/pfet, poly resistor, MIM),
   with W/L/nf/m mapped to the `*_magic` parameter names. Test: import the 5T OTA netlist.
3. **Terminal adapter** (3 days): `python/sdl/terminals.py` here: for a placed `*_magic` instance, the terminal
   shapes from Magic's labels (and from `PIN_INFO__*` when present). Unit-tested on every device in the reference
   designs, against Magic's own extraction of the same cell.
4. **Connectivity engine** (3-4 days): `python/sdl/check.py`: expected (from the importer's net map or a sidecar) vs
   observed (`LayoutToNetlist` with the `pdk_rules` stack); opens with MST flight lines, shorts, floating terminals;
   results in a report database. Batch first, then a live mode on live_verify's dirty-area machinery.
5. **Exit for this slice:** the 5T OTA schematic imports on sky130A, shows its flight lines, a deliberately left
   open and a deliberate short are both reported, and after routing it passes `verify.klayout_lvs`.

The reference schematics (roadmap Phase 0.8: 5T OTA first) are a prerequisite for steps 2 and 5.
