# KLayout Flow — Roadmap

Nov 25, 2026. Written after two surveys of the KLayout ecosystem and a review of the
[klayout-magic-pcells](https://github.com/roshan0282/klayout-magic-pcells) repo, including all of its branches. The
goal is a Virtuoso-style IC layout flow built on KLayout, reusing what already exists before building anything new.

**Repositories (Nov 25, 2026).** All of this project's code now lives in this repository (klayout-tools), moved with
its history from the `roshan0282/klayout-magic-pcells` fork, which is deprecated. The Magic-backed device libraries
come from [uoftasic/klayout-magic-pcells](https://github.com/uoftasic/klayout-magic-pcells) as a dependency. Branch
names in §0 refer to the old fork.

**This revision** widens the scope beyond power devices without removing anything: a scope statement and user list
(below), three new findings (§0c), new features in every area plus a reference-design and adoption section (§1i),
Phases 9 (hierarchy and mixed-signal integration) and 10 (docs and distribution), and new sections on risks (§9) and
success measures (§10). Phase estimates grew accordingly (§5).

**Strategy: adopt → contribute → build the gaps.** Our own effort goes where nobody else is working: **power devices,
power-aware analysis and signoff, matching/constraints, and the editing UX details.** Netlist import, ratsnest and PEX
already exist elsewhere as KLayout packages (mostly IHP-only), so the plan adopts them and adds sky130/gf180 support
upstream.

**Scope.** The differentiators stay the same, but the flow itself has to carry a *whole* analog, mixed-signal or
power block from schematic to a clean, signed-off GDS. A designer who never uses HW_FET should still find it the best
open way to lay out an OTA, an LDO, a bandgap or a capacitor DAC. In practice this means:

- **Power is the spearhead, not the boundary.** HW_FET and the power analysis tools generalise into "any large
  device" and "any high-current net" features (§1b, §1f).
- **Matching covers more than MOS pairs.** CC_ARRAY becomes the core of a family of matched-structure generators:
  resistors, capacitor DACs, ratioed mirrors, analog building blocks (§1b).
- **Blocks must fit into a chip.** Hierarchy, abstracts and top-level assembly with digital blocks are in scope
  (Phase 9), so a block made here can be used by an OpenROAD/LibreLane top level.
- **Other people must be able to use it.** Reference designs, tutorials and distribution are planned work (Phase 10),
  not an afterthought.

**Who it is for:**

| User | Needs most |
|---|---|
| Analog/mixed-signal designer on an open PDK (university, tapeout shuttle) | SDL, matched generators, live DRC/LVS, PEX, corners |
| Power IC designer | Power FET generators, Ron/EM/IR, SOA, latch-up and voltage-aware checks |
| Researcher comparing layout styles | Parameterised generators, scripted sweeps, extract-and-simulate loops |
| Teacher / student | Tutorials, reference designs, forgiving feedback in the editor |
| Tool developer | A clean Python API, a shared rule table, upstreamable pieces |

**Assumptions:**

- Estimates are in **effort weeks for one contributor at about 8 h/week**. Scale them to the team's actual hours.
- Calendar time usually runs about 1.5× the effort total.
- Every phase ends with a hard pass/fail exit check, run on the **reference designs** (§1i) wherever possible.

---

## 0. Status: what klayout-magic-pcells already has (main + branches, Nov 25, 2026)

**Bottom line:** Phases 1 and 2 are done for sky130A. Most of Phase 4 is done, and so is a first part of Phase 5. The
two backlog generators (via stack, path-following guard ring) are done for sky130A and gf180mcuD. All of it is merged
to `main` as **v0.8.0** (Nov 25, 2026), with live DRC folded into the same package.

### 0a. Branches

| Branch | Content | Merged into |
|---|---|---|
| `main` | klayout-magic-pcells v0.5.0: Magic-backed device libraries for 4 PDKs, parity harness, CI | — |
| `hybrid-waffle-m1` | `klayout_power_pcells`: **HW_FET** PCell (to v0.7.0), plus a merge of upstream v0.6.1 (Magic DRC/extract/LVS from KLayout, gap tables) | `integration` |
| `hw-analysis` | HW_FET analysis: metal Ron extractor, gate RC model, design-space sweep | `integration` |
| `centroid-array` / `centroid-router` | `klayout_centroid`: **CC_ARRAY** PCell, pattern core, balanced MOS router, gf180mcuD spacing | `integration` |
| `generators` | `klayout_gen`: **GUARD_RING** and **VIA_STACK** for sky130A and gf180mcuD | `integration` |
| `ci` | `plugins.yml` workflow for the centroid and generator test suites | `integration` |
| `integration` | All of the above, merged | `main` (v0.8.0) |
| `live-verify` | Was the separate Salt package `klayout-live-verify`: **live DRC** for sky130A and gf180mcuD | folded into the package with its history (`python/live_verify`), `main` (v0.8.0) |

### 0b. Done, by area

| Area | What exists | Where |
|---|---|---|
| **Device libraries** | One Magic-backed KLayout library per PDK: sky130A (73 PCells), gf180mcuD (59), ihp-sg13g2 (53), ihp-sg13cmos5l (41). Geometry identical to Magic's; values corrected as Magic's dialog corrects them; vias, contacts, rectangular guard rings, wells | `main` |
| **Magic checks from KLayout** (upstream v0.6.x) | Magic DRC, Magic extraction and netgen LVS run on a KLayout cell from a "Magic" menu or the CLI, with results as markers. Also a generated-layer check and a port check (how each text/pin is read by Magic and by the KLayout LVS deck) | `integration` |
| **Gap tables** | Per-PDK tables of where Magic's DRC and the PDK's KLayout deck disagree (e.g. sky130A: 390 rules, 132 test cases), checked against the foundries' published rules; 18 upstream issues drafted, none filed yet | `integration` (`docs/gaps/`, `docs/upstream-issues.md`) |
| **HW_FET** (sky130A) | Drawn from raw layers with its own rule table. Devices: nfet/pfet 1.8 V (+lvt/hvt), 5 V, and 16 V extended-drain (LDMOS). Runners: `diag45`, `staircase` or `planes`; L-buses or a pin per stripe; source-square body taps; guard ring. 15 cases clean in the KLayout deck and Magic DRC, and LVS-matched with netgen; the 10×10 default too (180 devices). Reports latch-up distance | `integration` (`docs/hybrid_waffle.md`, `docs/guide-power.md`) |
| **Power analysis** | `ron`: pixel-mesh metal resistance (li–met5, cuts) with a current-density heatmap, checked against analytic strips and for mesh convergence. `gate`: gate RC network, Elmore and transient delays, SPICE export, within 6 % of ngspice. `sweep`: Ron·area and Ron·Qg over P × nx × runners, with ngspice channel values and a Magic multi-finger baseline | `integration` (`docs/analysis.md`) |
| **CC_ARRAY** | Common-centroid arrays of any `*_magic` device: interdigitated, checkerboard, symmetric or optimized patterns, pattern override, dummies, a report. Optional balanced router for MOS arrays (met2 row tracks, mirrored order, met3 trunks, dummies tied off). Diff pair, separate-source pair and a 1:3 mirror are DRC-clean and LVS-matched. gf180mcuD spacing table | `integration` (`docs/centroid.md`) |
| **GUARD_RING, VIA_STACK** | Ring following any Manhattan outline (ptap/ntap, optional met1, deep n-well on sky130A); via stack between any two metals, sized by box or by DC current (EM limit per cut is an input: the open PDKs publish no numbers). DRC-clean in both decks, sky130A and gf180mcuD | `integration` (`docs/generators.md`) |
| **Live DRC** | Tools > Live verify: tier 0 (in-process width/space, milliseconds), then the PDK deck in the background on a clipped area with a halo. Live mode re-checks only the changed area once an edit settles. sky130A and gf180mcuD | `live-verify` |
| **CI** | `parity.yml` (device libraries, per-PDK matrix) and `plugins.yml` (centroid + generator tests, sky130A) | `main` / `integration` |

### 0c. Findings that change the plan

- **HW_FET W/area is worse than the multi-finger device, even in the core.** W/area ≈ 2(P − N)/P². P can't go below
  about 2.18 µm (5.76 µm with met5), because the S/D runners need that pitch. The ISPSD 2008 comparison depends on this
  point. *Resolved (Phase 4.1):* against a metallised finger FET, HW_FET is 2.2–3.6× worse on Ron·area on sky130A;
  it wins only on Ron (and Ron·Qg) at equal W, by ~10 %, around nx 8–16. See [analysis.md](analysis.md).
- **Sky130A forbids 45° FET geometry** (x.2), so a rotated waffle with 0/90 runners isn't possible there. gf180mcu
  (PL.7) and IHP SG13G2 (Gat.g) allow it, which makes the HW_FET port to those PDKs more interesting than a plain port.
- **No 20 V waffle on sky130A**: there is no generator for the 20 V devices, and the fixed RF cells don't extract or
  pass Magic DRC.
- ~~The power tests aren't in CI~~: they are, in `parity.yml`'s `power` job. `plugins.yml` now also runs the
  KLayout-deck LVS and live-verify suites; the gf180mcuD tests run in the same jobs (the image has every PDK).
- **Ron validation is incomplete**: the comparison with Magic `extresist` (or Elmer) hasn't been done, and the model
  leaves out the diffusion under each square and current crowding toward the gates.
- **The fair finger baseline is a product in itself.** Resolving the W/area finding means drawing and extracting a
  properly metallised multi-finger power FET. Turned into a PCell (`PWR_FINGER`, §1b), it is useful whatever the
  HW_FET conclusion is, and it is the device most power designers will actually use.
- **The analysis tools are only wired to HW_FET.** `ron.Mesh`, the gate-RC model and `sweep` work on general
  geometry, but each entry point assumes an HW_FET cell. Generalising them to any device, net or generator is cheap
  relative to their value (§1f, §1g).
- **Every feature is tested on its own structure, not on a circuit.** There's no shared set of circuits that all
  phases are checked against, so integration problems (pins, hierarchy, extraction of routed blocks) surface late.
  A reference-design suite (§1i) fixes this.

---

## 1. Feature list

**Status:**

- **Done:** exists and is tested (branch named in §0).
- **Partial:** some of it exists.
- **Not started.**

**Approach:**

- **Adopt:** use an existing tool as-is.
- **Contribute:** extend an existing tool (usually to add sky130/gf180) and upstream the changes.
- **Build:** write it ourselves.
- **Evaluate:** decide in Phase 0.

**Priority:**

- **Must:** core of the flow; never cut.
- **Should:** planned; cut only under time pressure.
- **Could:** nice to have; first to cut.

**Phase:** where the *remaining* work is scheduled in §4.

### 1a. Design data and library

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Library / cell / view browser | Library Manager | Not started | Adopt JKU library manager plugin; study OpenLayout | 0 | Should |
| Shared device parameter definitions (symbol + PCell) | CDF | Partial: device manifests exist; no link to xschem symbols | Build, on the Phase 3 base | 3 | Should |
| Per-PDK rule tables for own generators | Tech file | **Done** (v0.9.0): `pdk_rules`, one table per PDK (sky130A, gf180mcuD) used by every generator and live DRC; gLayout `MappedPDK` export | `docs/rule-table.md` | — | Must |
| Rule verification against the real decks | — | **Done** for the KLayout decks: rule probes confirm sky130A 63/63, gf180mcuD 32/32 probed rules; Magic-deck probes not yet | `pdk_rules.probe` | 8 | Must |
| Config views (schematic / RC-extracted / C-only) | Hierarchy Editor | Not started | Build on kpex + CACE; study OpenLayout | 7 | Should |
| Design intent stored in the layout (net class, matching group, voltage domain as cell/instance properties) | Constraint-aware OA data | Not started | Build; same schema as the constraint file | 6 | Should |
| Block abstracts (LEF / abstract cell with pins, obstructions, antenna data) for digital P&R | Abstract Generator | Not started | KLayout LEF/DEF I/O; check against LibreLane macro flow | 9 | Should |
| Layer-property and tech files consistent across all packages and PDKs | Display resources / tech lib | Not checked | Collect from PDKs; one source per PDK | 0 | Should |

### 1b. Device and structure generators

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Standard device PCells, 4 PDKs | PDK PCells | **Done** | klayout-magic-pcells | — | Must |
| Single-layer via/contact, rectangular rings and wells | Via / guard-ring PCells | **Done** | klayout-magic-pcells box-paint generators | — | Must |
| Hybrid-waffle power FET, sky130A (1.8 V, 5 V, 16 V LDMOS) | — | **Done** | `klayout_power_pcells` | — | Must |
| HW FET on gf180mcuD / IHP (incl. rotated 45° waffle) | — | Not started | Add PDK entries to the rule table | 8 | Should |
| Common-centroid / interdigitated arrays (+ dummies, report) | Modgen | **Done** (sky130A; gf180mcuD spacing) | `klayout_centroid` | — | Must |
| Diffusion sharing between CC units; guard ring around a CC array | Modgen abutment | Not started | CC generator + GUARD_RING | 6 | Should |
| Multi-layer via stack sized by current | Via generator | **Done** (sky130A, gf180mcuD) | `klayout_gen` VIA_STACK | — | Should |
| Guard / tap ring following any Manhattan outline | Guard-ring PCell | **Done** (sky130A, gf180mcuD) | `klayout_gen` GUARD_RING | — | Should |
| Sense FET (1:N carved from HW array, Kelvin source) | — | Not started | HW FET generator | Backlog | Should |
| Segmented HW FET (per-segment gate meshes) | — | Not started | HW FET generator | Backlog | Should |
| Resistor and MIM/MOM capacitor arrays | Modgen | Partial: CC_ARRAY places them; routing is MOS-only | Extend the CC router | Backlog | Could |
| Automatic first-draft placement | Automated placement | Not started | Evaluate ALIGN (one-day experiment) | Backlog | Could |
| Metallised multi-finger power FET (`PWR_FINGER`): fingers + optimised S/D metal stack, buses, gate straps | — | Not started | Grows out of the Phase 4 fair baseline; shares HW_FET's rule table and analysis | 4 | Should |
| HV devices in the power generators: gf180mcuD 10 V LDMOS, IHP HV devices | — | Not started | Rule table entries; device list to confirm per PDK | 8 | Could |
| Analog building blocks: diff pair, ratioed current mirror, cascode stack, cross-coupled pair, each with dummies, guard ring and balanced routing | ALIGN primitives / Modgen templates | Not started | Compose CC_ARRAY + router + GUARD_RING | 6 | Should |
| Capacitor DAC generator (binary / split, CC placement, shielded top plate, balanced trunks) | Modgen | Not started | CC pattern core + Karmokar-style routing (see [COMMON_CENTROID_PREP.md](COMMON_CENTROID_PREP.md)) | Backlog | Could |
| Custom MOM capacitor (interdigitated / woven fingers over any metal range) | MOM PCell | Not started | Build; validate C with kpex/FasterCap | Backlog | Could |
| Series / stacked unit devices (long-L from series units, stacked FETs for higher voltage) | — | Not started | CC_ARRAY + router | Backlog | Could |
| Shielding and isolation structures: shielded routes, deep n-well isolation boxes, substrate-contact fill | — | Not started | GUARD_RING + VIA_STACK | 6 | Should |
| Spiral inductor / transformer where the PDK has no generator | RF PCells | Not started | Study IHP pycells; validate with Palace | Backlog | Could |
| Bond pad, pad-ring and ESD-clamp cells | IO ring | Not started | Evaluate the PDKs' IO libraries first | 9 | Could |

### 1c. Schematic-driven layout

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Netlist import / generate from source | Layout XL "Generate from Source" | Not started | Contribute to JKU NetlistImport or klayout-NAT | 3 | Must |
| Ratsnest / flight lines | Layout XL flight lines | Not started | Contribute to JKU ConnectivityInspection or klayout-NAT | 3 | Must |
| Pin shapes on device PCells | Pin definitions | Partial: own generators draw pins; Magic-backed sky130A/gf180mcuD devices have labels only; the v0.6 port check classifies texts/pins | Build | 3 | Must |
| Parameter sync in both directions | Layout XL "Update Components" | Not started | Phase 3 base + `dialog_values()` | 3 | Should |
| Cross-probing schematic ↔ layout | XL Probe | Not started | OpenOrchestrator or xschem Tcl server | 3 | Should |
| ECO: re-import a changed schematic without losing placement (added/removed devices, renamed nets highlighted) | Layout XL "Update Components and Nets" | Not started | Phase 3 base; diff old vs new netlist | 3 | Should |
| Netlist sources beyond xschem (plain SPICE/CDL; Verilog for mixed-signal tops) | — | Not started | Phase 3 base | 9 | Could |
| Floorplanning aids: place instances grouped by hierarchy or constraint group, rows, regions | Placement planning | Not started | Phase 3 data + constraint file | 9 | Could |

### 1d. Interactive editing

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Parameter correction feedback in PCell forms | CDF callbacks | **Done** | klayout-magic-pcells; error/warning icons in HW_FET and CC_ARRAY forms | — | Must |
| Live DRC on the edited area | Calibre RealTime | **Done** (sky130A, gf180mcuD) | `live-verify` | — | Should |
| Align, move, pin tools, auto-backup | Layout editor commands | Not started | Adopt JKU Productivity Suite | 0 | Should |
| Instance browser / freeze | Navigator, lock | Not started | Adopt mwolodzk plugins | 0 | Could |
| Live incomplete-nets / shorts | Layout XL connectivity | Not started | Extend the chosen connectivity plugin | 5 | Must |
| Design-rule-driven halos while drawing | DRD editing | Not started | Shared rule table; live-verify tier 0 | 5 | Should |
| PDK-aware wire and via tool | Wire assistant | Not started | VIA_STACK; evaluate klink router; laygo2 grids | 5 | Could |
| Symmetric editing: edit one half, mirrored copy follows about a chosen axis | Symmetry placement | Not started | Build; axis from the constraint file | 5 | Should |
| Paired / differential routing with length matching | Differential-pair routing | Not started | On the wire tool | 5 | Could |
| Net highlighting through hierarchy (KLayout net tracer with per-PDK connectivity) | Mark Net | Not checked | Adopt KLayout's net tracer; ship tracer tech per PDK | 0 | Could |

### 1e. Verification and extraction

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Batch DRC (KLayout decks + Magic DRC) | Calibre / PVS | **Done** | Harness + v0.6 `drc` check | — | Must |
| Magic extraction + netgen LVS from KLayout, with markers | Calibre LVS + RVE | **Done** (4 PDKs) | v0.6 `extract` / `lvs` checks, Magic menu | — | Must |
| KLayout-deck LVS of these devices | Calibre / PVS LVS | **Done**: PCell inverters (sky130A, gf180mcuD) and routed CC arrays (sky130A) match; four deck settings needed (`docs/klayout-lvs.md`) | `verify.klayout_lvs` | — | Should |
| Parasitic extraction (RC) | Quantus | Partial: Magic extraction is wired in; RC/kpex flow not set up | Adopt kpex | 4 | Must |
| Constraint file (matching, symmetry, net classes) | Constraint Manager | Not started | YAML; ALIGN/MAGICAL pre-fill; Undine intent format | 6 | Must |
| Constraint checker | — | Partial: CC_ARRAY rejects non-centroid patterns | Build | 6 | Should |
| Filing the 18 drafted upstream issues | — | Drafted, not filed | PDK and Magic repos | 0 | Should |
| LVS debug aids: short and open locators, device-parameter mismatch explained on the layout | Calibre RVE / LVS debugger | Partial: Magic/netgen results come back as markers | Build on netgen output and KLayout's LVS database browser | 5 | Should |
| ERC on the extracted netlist: floating gates, floating wells, bulk not tied, missing taps, unconnected pins | PERC | Not started | Build | 6 | Should |
| Antenna and density checks in the batch target | Calibre antenna / density | Not checked | PDK decks where they exist; add the missing ones | 8 | Should |
| Mismatch estimate (Pelgrom ΔVth, Δβ; resistor/cap ratio σ) in the CC_ARRAY report and constraint checker | — | Not started | PDK mismatch parameters | 6 | Could |
| Layout-dependent effects (WPE, LOD/SA-SB) in the extracted netlist | — | Not started | Depends on what each PDK's models read; evaluate | Backlog | Could |

### 1f. Power analysis and signoff

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Metal Ron extractor + current-density map | — | **Done**; external validation missing | `klayout_power_pcells ron` | 4 | Must |
| Ron validation vs Magic `extresist` / Elmer | — | Not started | Magic `extresist`; Elmer via klayout_em_export / KQCircuits | 4 | Must |
| Distributed gate-RC model → SPICE | — | **Done** | `klayout_power_pcells gate` | — | Must |
| FOM sweep (Ron·area, Ron·Qg) | — | **Done**; finger baseline lacks its metal | `klayout_power_pcells sweep` | 4 | Must |
| Overlap C and loop L | EMX | Not started | klayout_em_export → Palace | 4 | Could |
| EM/IR from simulated currents | Voltus-XFi / EMIR | Not started | CACE currents + `ron.Mesh` | 6 | Must |
| Voltage-aware spacing | Calibre PERC | Not started | Net-class voltages | 6 | Should |
| Latch-up / guard-ring rules | PERC | Partial: HW_FET reports its latch-up distance | Generalise to any layout | 6 | Should |
| SOA check | — | Not started | Simulated V/I vs device limits | 6 | Should |
| ESD clamp-path check | PERC | Not started | Netlist + layout | 6 | Could |
| Thermal (self-heating) | — | Not started | Elmer via gds2palace | Backlog | Could |
| Ron / IR for any net, pad to device (not just inside HW_FET), with the same heatmap | Voltus-style IR maps | Partial: `ron.Mesh` per HW_FET cell | Generalise `ron` entry points; part of the EM/IR work | 6 | Should |
| Gate-RC model for any large device (`PWR_FINGER`, big CC arrays, wide analog devices) | — | Partial: HW_FET only | Generalise `gate` | 6 | Should |
| Substrate-injection awareness near switching nodes (guard-ring and distance rules of thumb) | — | Not started | Rule-based check first; no substrate solver | Backlog | Could |

### 1g. Simulation

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Corners, Monte Carlo, spec pass/fail, datasheet | ADE Assembler | Not started (ngspice used inside the sweep only) | Adopt CACE | 7 | Must |
| Front end with results history | ADE Explorer | Not started | Thin layer over CACE | 7 | Could |
| Pre- vs post-layout comparison | ADE + configs | Not started | Configs + PEX | 7 | Should |
| Layout-in-the-loop sweeps: vary generator parameters, extract, simulate, rank (general form of `sweep`) | — | Partial: `sweep` for HW_FET | Generalise `sweep` over any PCell + CACE | 7 | Should |
| Power-stage testbench templates: switching loss, efficiency vs load, dead time, gate-drive energy | — | Not started | CACE templates | 7 | Should |

### 1h. Infrastructure and tapeout

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| CI regression | — | Partial: devices (4 PDKs), power, centroid, generators, LVS and live-verify suites; `plugins.yml` and the v0.5+ `parity.yml` not yet run on GitHub | Run both workflows on GitHub | 0 | Must |
| Salt packaging, autorun, CLI, cache, stamps | — | **Done** for all packages (live-verify as its own package) | — | — | Should |
| Merge `integration` into `main`; decide where live-verify lives | — | **Done**: v0.8.0, live-verify folded in | — | — | Must |
| gf180 and IHP support for own generators | Multi-PDK | Partial: gf180mcuD for GUARD_RING, VIA_STACK, CC spacing, live DRC; no IHP | Rule tables | 8 | Should |
| Fill, seal ring, merge, final check target | Tapeout flow | Not started | gdsfill | 8 | Should |
| Visual layout diff in PRs | — | Not started | KLayout XOR (the parity harness's compare) | 8 | Could |
| Scripted / AI control of KLayout (MCP) | SKILL API | Not started | Evaluate klink; Undine | Watch | Could |
| Top-level assembly with digital blocks (LibreLane/OpenROAD macros), top-level LVS | Mixed-signal integration | Not started | Abstracts (§1a) + PDK decks | 9 | Should |
| Generators usable outside the GUI (stable Python API, callable from gdsfactory / gLayout scripts) | — | Partial: CLI exists; CC pattern core is KLayout-free | Document and version the API | 10 | Could |

### 1i. Reference designs, documentation and adoption

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Reference-design suite used as phase exit tests (see list below) | — | Not started | Build; schematics in xschem, layouts made with this flow | 0 onward | Must |
| Tutorials: one per reference design, from schematic to signed-off GDS | Rapid Adoption Kits | Partial: per-package docs | Build | 10 | Should |
| Distribution: Salt Mine listings, IIC-OSIC-TOOLS inclusion, pinned versions of adopted tools | — | Not checked | Upstream PRs | 10 | Should |
| User feedback loop: issue templates, a short survey after a tapeout | — | Not started | — | 10 | Could |

**Reference designs.** Small enough to finish, broad enough to exercise every phase. Each lives in sky130A first,
then gf180mcuD:

| Design | Exercises |
|---|---|
| Diff pair + current-mirror load (5T OTA) | SDL, CC_ARRAY, router, LVS, PEX |
| Two-stage Miller OTA | Building blocks, symmetry, configs, corners |
| Bandgap reference | Ratioed BJT/resistor matching, CC for passives, Monte Carlo |
| LDO with a large pass device | `PWR_FINGER` / HW_FET, Ron/IR, gate RC, SOA |
| Synchronous buck power stage + gate driver | HW_FET vs `PWR_FINGER`, EM/IR, latch-up, voltage-aware spacing, switching testbench |
| 6-bit capacitor DAC | Cap arrays, balanced trunks, dispersion vs routing trade-off |
| Mixed-signal top (one of the above + a small digital controller) | Abstracts, top-level assembly, tapeout target |

---

## 2. What exists elsewhere (survey, Nov 2026, two passes)

The survey covered web search, the Salt.Mine package index (sami.klayout.org), and the GitHub `klayout` topic.

### 2a. Schematic-driven layout and connectivity, inside KLayout

| Project | What it does | Status / PDKs / licence | Decision |
|---|---|---|---|
| [JKU NetlistImportPlugin](https://github.com/iic-jku/klayout-netlist-import) + [ConnectivityInspectionPlugin](https://github.com/iic-jku/klayout-connectivity-inspection) | Netlist import places PCells and stores instance and net information. The inspection plugin reads it back to draw ratsnest/flywires and show terminals. PCells can mark their pin polygons with terminal names | GPL-3. Early: no releases, unfinished usage docs. Examples use IHP `SG13_dev`; there is a `pdks` folder. Same team as kpex and IIC-OSIC-TOOLS | **Top candidate base for Phase 3** |
| [IIC SDL forks](https://github.com/mwolodzk/klayout-netlist-import) ([connectivity](https://github.com/mwolodzk/klayout-connectivity-inspection)) | Variants of the JKU plugins for SDL workflows: netlist import, connectivity with flight lines | SG13G2 + X-FAB XH018 | Read them to see what a second PDK port needed |
| [klayout-NAT](https://github.com/flagar0/klayout_nat) | xschem netlist → SG13G2 PCells (optionally at schematic positions), ratsnest, DRC on save, Magic PEX panel, W/L update from a new netlist | v1.2, Nov 2026; IHP only. Licence not checked yet | **Second candidate**; compare in Phase 0 |
| [OpenOrchestrator](https://github.com/IFTE-EDA/OpenOrchestrator) (TU Dresden) | JSON event bus between xschem and KLayout; cross-probing only so far | Early; licence not stated | Possible cross-probing transport |
| [mwolodzk instance browser / freeze](https://github.com/mwolodzk/klayout-instance-browser-plugin) | Browse instances grouped by cell; lock instances | Small Salt plugins | Adopt as-is |

### 2b. Whole environments (Virtuoso-shell style)

| Project | What it is | Status | Decision |
|---|---|---|---|
| [OpenLayout](https://github.com/vhdani04/OpenLayout) | Hub driving xschem + KLayout: lib/cell/view manager, connectivity panel, FasterCap PEX, sim tool with corners and post-layout configs | GPL-3; **ASAP7 only**; no releases | Study its architecture |
| [Undine](https://github.com/kadomoto-lab/undine-eda) | Web-based, AI-native custom IC environment: xschem-compatible schematics, layout from PCells or schematic, KLayout/Magic/Netgen DRC/LVS, PEX, ngspice corners, MCP server, per-cell design intent | Apache-2.0; **alpha**; sky130, gf180, IHP | **Watch closely**; possible host for our generators; intent format overlaps our constraint file |
| [Revolution EDA](https://github.com/eskiyerli/revolution-eda) | Own schematic and layout editors, config views, LVS, Xyce ADE | v0.9 (Jun 2026); may not be resold; sim plugins binary-only | Reference only |
| [ORDeC](https://ordec.readthedocs.io/) (TU Berlin) | HDL-based entry plus web UI, schematic to layout | Active research platform | Reference |

### 2c. Extraction, simulation, verification

| Project | Use for us |
|---|---|
| [KLayout-PEX (kpex)](https://iic-jku.github.io/klayout-pex-website) | **Adopt** for RC extraction. Early stage: Magic wrapper (CC, RC) usable; FasterCap CC and 2.5D R "pending QA"; FastHenry R/L planned. Already in IIC-OSIC-TOOLS |
| [CACE](https://github.com/efabless/cace) | **Adopt** as the simulation engine: corners, Monte Carlo, datasheet, schematic/layout/RC-extracted sources |
| [klayout_em_export](https://github.com/VolkerMuehlhaus/klayout_em_export) (Salt) | Exports layouts to Palace/openEMS. Use in Phase 4 |
| [gds2palace](https://github.com/VolkerMuehlhaus/gds2palace_ihp_sg13g2), [KQCircuits Elmer export](https://iqm-finland.github.io/KQCircuits/user_guide/simulation/simulation_scripts.html) | Reference code for Elmer (DC conduction, thermal) and Palace geometry export |
| [fastdrc](https://github.com/edacommons/fastdrc) | Rules drawn by example, compiled to KLayout and other checkers. Evaluate for the rule probes |
| [ihp-sg13g2-ams-chip-template](https://github.com/iic-jku/ihp-sg13g2-ams-chip-template) | Reference for circuit-level CI targets (LVS/PEX/CACE) |

### 2d. Generators and PDK abstraction

| Project | Use for us |
|---|---|
| [gdsfactory sky130](https://github.com/gdsfactory/skywater130) | Python MOSFETs re-implemented to match Magic. klayout-magic-pcells calls Magic itself, so this is only a reference |
| [gLayout](https://pypi.org/project/glayout/) (OpenFASOC) | `MappedPDK` rule/layer abstraction for sky130 and gf180. Schema reference for the shared rule table |
| [sky130_klayout_pdk](https://github.com/efabless/sky130_klayout_pdk) | sky130 KLayout tech and LVS script, for the KLayout-deck LVS test |
| [ihp-gdsfactory](https://pypi.org/project/ihp-gdsfactory/), [IHP pycell4klayout-api](https://github.com/IHP-GmbH/pycell4klayout-api) | IHP reference geometry for porting our generators |
| [laygo2](https://laygo2.github.io/), Substrate, BAG3 | Grid concepts for the wire tool |
| [MAGICAL](https://github.com/magical-eda/MAGICAL), [ALIGN](https://github.com/ALIGN-analoglayout/ALIGN-public) | Symmetry/matching constraint extraction to pre-fill the constraint file; ALIGN's constraint vocabulary. Not a base for the flow |
| [ParamSemi](https://github.com/ETHER-Lab-Columbia/ParamSemi) (Salt) | Minor reference |

### 2e. Editor plugins and automation

| Project | Use for us |
|---|---|
| [JKU Productivity Suite](https://iic-jku.github.io/klayout-productivity-suite/) | Align, move, pin, library manager, backups. **Adopt** |
| [klayout-klink](https://github.com/klinkdev2026/klayout-klink) | External/AI control of KLayout, routing, live LVS, MCP (Apache-2.0, alpha). Evaluate the router |
| [klayout-draw-mcp](https://github.com/geniuskey/klayout-draw-mcp), klive | Other MCP / live-view bridges. Minor |
| [PocketTools](https://github.com/serolugo/klayout_pocketTools) | Layer search, booleans, experimental PDK manager. Minor |

---

## 3. Gaps nobody covers (where we build)

- **Power devices:** HW FET on more PDKs, sense FET, segmented FET, a metallised multi-finger power FET, HV devices.
- **Power analysis and signoff:** validated metal Ron, EM/IR from simulated currents, SOA, voltage-aware spacing,
  latch-up checks for any layout; Ron/IR and gate RC for any net or device, not just HW_FET.
- **Matching:** a constraint file checked against the layout; diffusion sharing in CC arrays; matched passives
  (resistor arrays, capacitor DACs); analog building blocks; mismatch estimates in reports.
- **Editing UX:** live incomplete-nets, design-rule-driven halos, a PDK-aware wire/via tool, symmetric editing,
  LVS debug aids.
- **Pin shapes and sky130/gf180 support** for the in-KLayout schematic-driven-layout plugins, plus ECO updates.
- **Chip integration:** abstracts for digital P&R, top-level assembly and LVS with digital blocks.
- **Adoption:** a reference-design suite, end-to-end tutorials, distribution in the usual open-source tool bundles.
  None of the surveyed projects ships a complete worked example for sky130/gf180 analog layout inside KLayout.

---

## 4. Remaining phases

Phase numbers are kept from earlier versions of this plan so branch docs that cite them still line up.

### Phase 0 — Consolidate, evaluate, set up (≈3 weeks) · do this first

1. ~~**Merge `integration` into `main`.**~~ Done: v0.8.0, with live-verify folded into the package.
2. **CI:** done locally: `plugins.yml` runs centroid, gen, LVS and live-verify (gf180mcuD cases included); the power
   suite runs in `parity.yml`. Remaining: run both workflows on GitHub, and confirm that `parity.yml`'s Xvfb retry fix
   makes gf180mcuD and ihp-sg13cmos5l pass there.
3. ~~**One shared rule table.**~~ Done in v0.9.0: `pdk_rules` with rule probes against the KLayout decks
   (`docs/rule-table.md`). fastdrc was not needed for the probes. Remaining: probes against Magic's decks.
4. ~~**KLayout-deck LVS test.**~~ Done: inverters and routed CC arrays match (`docs/klayout-lvs.md`). Not yet tried on
   HW_FET or the IHP decks.
5. **SDL bake-off:** source review done ([prior-art-sdl.md](prior-art-sdl.md)): JKU NetlistImport +
   ConnectivityInspection is the base, with the mwolodzk fork's sidecar model as the direction; klayout-NAT is
   IHP-only and dropped; OpenLayout (ASAP7) is the model for SDL updates, opens/shorts and DRD halos. Remaining: the
   GDS round-trip check of JKU's properties.
6. **Adopt the small tools:** JKU Productivity Suite, instance browser/freeze.
7. **File the 18 drafted upstream issues** (`docs/upstream-issues.md`).
8. **Start the reference-design suite** (§1i): draw the schematics (5T OTA, LDO, buck power stage first) and a
   testbench for each, so every later phase has a circuit to prove itself on. Layouts follow phase by phase.
   *Started:* the 5T OTA for sky130A and gf180mcuD (`designs/`, schematics generated by `designs/build.py`,
   ngspice testbenches). LDO and buck stage next.
9. **Small checks:** whether KLayout's net tracer works per PDK with the shipped tech files; which PDK decks include
   antenna and density checks; one layer-property file per PDK shared by all packages.

### Phase 1 — HW FET generator · **done for sky130A**

Remaining items moved to Phase 8 (gf180/IHP port) and the backlog (sense, segmented). The original spec is in
[HW_FET_SPEC.md](HW_FET_SPEC.md).

### Phase 2 — Common-centroid generator · **done for sky130A**

Remaining: diffusion sharing between units and a guard ring around the whole array (Phase 6, with the constraint
checker); resistor/capacitor routing (backlog); labels on PDKs other than sky130A. The original prep notes are in
[COMMON_CENTROID_PREP.md](COMMON_CENTROID_PREP.md).

### Phase 3 — Schematic-driven layout for sky130/gf180 (≈5–7 weeks) · next major phase

*Status (Nov 25, 2026):* built as our own `python/sdl` instead of on JKU's importer ([sdl.md](sdl.md)): netlist
import with per-PDK device maps (expressions, units), a GDS-safe link (integer property + `.sdl.json` sidecar),
ECO update, MOS terminals from geometry, and an opens/shorts/flight-line checker on `LayoutToNetlist`. Steps 1-2
below are covered differently (terminals from geometry instead of pin shapes); step 4's cross-probing and the
exit's routing + LVS is **reached for sky130A and gf180mcuD**: the 5T OTA, imported from its schematic and routed,
is DRC-clean (KLayout, Magic) and matches in both LVS engines on both PDKs (`designs/ota5t/layout.py`). ECO
re-import onto the routed layout works (`importer.eco`: placement kept, changes reported, `sdl.check` shows what
broke). Still open: cross-probing, passives and a live/ratsnest view.

1. **Pin shapes for the Magic-backed devices.** Derive pin polygons from Magic's labels, on a separate
   layer/datatype or sub-cell, so the parity harness still compares Magic's geometry unchanged. Use the v0.6 port
   check to verify that Magic and the KLayout LVS deck read them the same way.
2. **On the chosen base:** a device map from xschem symbols to `*_magic` PCells, plus HW_FET, CC_ARRAY and the
   generators as custom devices; upstream as PRs.
3. **If neither base works:** our own small Salt package. Budget +2 weeks.
4. **Parameter sync** in both directions through `dialog_values()`, and **cross-probing** via OpenOrchestrator or
   xschem's Tcl server.
5. **ECO update** (1 week): re-import a changed schematic, keep existing placement, place new devices beside the
   array, flag removed devices and changed nets.
- *Exit: the 5T OTA reference schematic imports with ratsnest, gets routed (CC_ARRAY router or by hand), and passes
  LVS without leaving KLayout. Changing one W in the schematic and re-importing keeps the placement.*
- *Milestone M2: schematic-driven layout on sky130.*

### Phase 4 — Power analysis: finish and validate (≈4–5 weeks remaining)

1. **Resolve the W/area finding** (1–2 weeks). *Done (Nov 25, 2026), `finger.py`, [analysis.md](analysis.md):
   against a metallised, DRC-clean finger FET solved with the same network model, HW_FET is 2.2–3.6× worse on
   Ron × area at every size we can draw; it has ~half the contact resistance and ~10 % lower Ron at equal W around
   nx 8–16 (planes runners), but its core W/area is capped at 0.62–0.67 by the 2.18 um minimum pitch and its
   metal resistance levels off at ~0.11 Ω. The rotated waffle on gf180/IHP is the next place to look.*
   - Route and extract the finger baseline's own metal with `ron.Mesh`, so Ron·area compares like with like.
   - Check whether the gap closes at larger currents, where metal dominates, or with `planes` runners.
   - Compare with the paper's 0.25 µm process assumptions (pitch, metal stack).
   - *Exit: a written conclusion on where, if anywhere, HW_FET beats the finger FET on sky130A.*
2. **Validate `ron`** against Magic `extresist` on a small array, and against Elmer DC conduction on a 3×3 array. Add
   the diffusion under the squares if the error is large (1–2 weeks).
3. **Palace C/L** (optional) via klayout_em_export.
4. **Set up kpex** RC extraction on HW_FET and a CC array, for Phase 7.
5. **`PWR_FINGER` PCell** (1 week): turn the routed finger baseline from step 1 into a generator, with the same
   parameters style (device, W per finger, fingers, metal stack, buses, guard ring) and the same `ron`/`gate`/`sweep`
   hooks as HW_FET. The comparison then runs generator against generator.
- *Milestone M3: a publishable, validated HW vs finger FET comparison, and a power FET generator worth using in
  either case.*

### Phase 5 — Editing UX: remaining gaps (≈5–6 weeks remaining)

Live DRC is done. Remaining:

1. **Live incomplete-nets / shorts** (1–2 weeks), on the Phase 3 connectivity data.
2. **Design-rule-driven halos** (1 week), reusing live-verify's tier-0 checks and the shared rule table.
3. **PDK-aware wire and via tool** (2 weeks), dropping VIA_STACK at layer changes. Evaluate klink's router first.
   Paired/differential routing builds on it.
4. **Symmetric editing** (1 week): pick an axis (or take it from the constraint file); edits on one side are mirrored.
5. **LVS debug aids** (1 week): turn netgen's mismatch report into a short locator (shortest path between two nets
   that should be apart), an open locator and per-device parameter differences shown on the layout.
- *Exit: lay out a small block (HW FET + driver) where every DRC/LVS issue shows up before saving, and a deliberately
  introduced short is located on the layout in one click.*

### Phase 6 — Constraints, building blocks, power signoff (≈8–9 weeks)

1. **Constraint file** (YAML next to the schematic): matching groups, symmetry axes, net classes (width, current,
   voltage), shielding. Pre-fill it with MAGICAL/ALIGN-style symmetry detection; check compatibility with Undine's
   intent format.
2. **Constraint checker** (2 weeks): centroid check on placed groups (CC_ARRAY's check, generalised), symmetry,
   net-class width, minimum via count. Add diffusion sharing and an array guard ring to CC_ARRAY here.
3. **EM/IR** (2 weeks): branch currents from CACE/ngspice, mapped onto nets, checked with `ron.Mesh` for current
   density and bus IR drop. Needs per-cut EM limits from the foundry (the open PDKs publish none).
4. **Power-specific DRC/ERC** (2 weeks): voltage-aware spacing, latch-up generalised from HW_FET's `lu_max_um` to any
   layout, SOA, ESD clamp path.
5. **General ERC** (part of step 4): floating gates and wells, bulk not tied, missing taps.
6. **Analog building blocks** (1–2 weeks): diff pair, ratioed mirror, cascode stack, cross-coupled pair as
   compositions of CC_ARRAY + router + GUARD_RING, each emitting its own constraint-file entries so the checker
   verifies what the generator promised. Add shielding/isolation structures here.
7. **Generalise the power tools** (with step 3): `ron` and `gate` entry points that take any net or device, so
   EM/IR covers pad-to-device paths and `PWR_FINGER`. Add a Pelgrom mismatch estimate to the CC_ARRAY report.
- *Milestone M4: power signoff — the buck power-stage reference passes DRC, LVS, ERC, EM/IR and SOA; the two-stage
  OTA passes the constraint checker.*

### Phase 7 — Simulation environment + configs (≈5–7 weeks)

1. **Configs:** a testbench switches each cell between schematic, kpex RC-extracted or C-only netlists. Study
   OpenLayout's post-layout configs first.
2. **CACE** as the engine for corners, Monte Carlo and datasheets; a thin front end with results history.
3. **Power-stage testbench templates**: switching loss, efficiency vs load, dead time, gate-drive energy, so the
   HW_FET/`PWR_FINGER` comparison ends in system-level numbers, not only Ron·area and Ron·Qg.
4. **Layout-in-the-loop sweeps**: `sweep` generalised to any PCell parameter set → extract → CACE → ranked table.
- *Exit: one click runs a pre- vs post-layout corner comparison of the power stage, and a sweep over CC_ARRAY
  patterns ranks them by post-layout offset.*

### Phase 8 — Ports and tapeout plumbing (≈4–5 weeks)

1. **HW_FET on gf180mcuD, then IHP.** Add PDK entries to the shared rule table. Try the rotated 45° waffle there, since
   those PDKs allow 45° gates. Extend GUARD_RING / VIA_STACK / CC_ARRAY to the IHP PDKs.
2. Tapeout steps: gdsfill, seal ring, merge, final "run everything" target.
3. A visual layout diff in PRs, starting from the parity harness's per-layer XOR.
4. HV device entries (gf180mcuD 10 V LDMOS, IHP HV) for HW_FET and `PWR_FINGER`; antenna and density checks in the
   final target.
- *Exit: the reference designs that exist in sky130A also pass DRC/LVS in gf180mcuD.*

### Phase 9 — Hierarchy and mixed-signal integration (≈3–4 weeks)

1. **Abstracts:** export a block as LEF (pins, obstructions, antenna info) plus GDS, and check it in a LibreLane
   macro-placement run.
2. **Top-level assembly:** bring a digital block from LibreLane/OpenROAD into KLayout next to an analog block,
   connect them, run top-level DRC/LVS.
3. **Pads and ESD:** evaluate the PDKs' IO libraries; add pad/ESD cells only where they are missing.
4. **Netlist sources and floorplanning:** SPICE/CDL and Verilog import; place instances grouped by hierarchy or
   constraint group.
- *Milestone M5: the mixed-signal reference top (power stage + small digital controller) passes top-level DRC/LVS.*

### Phase 10 — Documentation, examples, distribution (≈2–3 weeks, partly continuous)

1. **Tutorials** built on the reference designs, one per design, each ending in a signed-off GDS.
2. **Distribution:** Salt Mine listings for every package; PR to IIC-OSIC-TOOLS; pinned versions of adopted tools.
3. **API docs** for using the generators and analysis tools from scripts (gdsfactory, gLayout, plain Python).
4. **Feedback:** issue templates, a "used in a tapeout" list, a short survey for users after a shuttle.
- *Milestone M6: a new user installs the flow and finishes the 5T OTA tutorial in an afternoon.*

Write each tutorial when its phase finishes, not all at the end; Phase 10's estimate covers the remainder.

### Backlog — not yet scheduled

- **Sense FET** and **segmented HW FET**: these depend on the Phase 4 conclusion, so do them only if HW_FET has a
  regime where it wins. (The segmented idea applies to `PWR_FINGER` as well, so it may be worth doing either way.)
- Resistor and capacitor routing in CC_ARRAY; then the capacitor DAC generator and a custom MOM capacitor.
- Series / stacked unit devices.
- Spiral inductors / transformers.
- Layout-dependent effects in extraction.
- Substrate-injection rules of thumb near switching nodes.
- Elmer thermal / self-heating.
- A one-day ALIGN auto-placement experiment.

---

## 5. Summary of remaining effort

| Phase | Status | Remaining effort (wk) | Milestone |
|---|---|---|---|
| 0 Consolidate + evaluate | partly | 3 | `integration` merged, CI covers all suites, shared rule table, SDL base chosen, reference schematics drawn |
| 1 HW FET | **done** (sky130A) | — | **M1** reached |
| 2 CC generator | **done** (sky130A) | — | — |
| 3 Schematic-driven layout | not started | 5–7 | **M2** SDL on sky130, with ECO |
| 4 Power analysis | mostly done | 4–5 | **M3** validated comparison + `PWR_FINGER` |
| 5 Editing UX | live DRC done | 5–6 | live checks while editing, LVS debug |
| 6 Constraints, blocks, power signoff | not started | 8–9 | **M4** power signoff |
| 7 Sim env + configs | not started | 5–7 | pre/post-layout in one click, layout-in-the-loop sweeps |
| 8 Ports + tapeout | partly (gf180 for generators) | 4–5 | reference designs on gf180mcuD, tapeout targets |
| 9 Hierarchy + mixed-signal | not started | 3–4 | **M5** mixed-signal top |
| 10 Docs + distribution | partly (package docs) | 2–3 | **M6** a new user finishes a tutorial |

**Total remaining:** about 39–49 effort weeks for one contributor, not counting the backlog. The *Must* items alone
(the core path: Phase 0, Phase 3 steps 1–4, Phase 4 steps 1–2, Phase 6 steps 1–3, Phase 7 steps 1–2, plus about
3 weeks of reference-design layout spread over the phases) come to roughly 21–27 weeks. Apart from the reference
designs, every item added in this revision is *Should* or *Could* and can be cut in the order of §7.

## 6. Rules for working with upstream projects

- **Upstream first.** Put PDK support and bug fixes into the original project as PRs. A fork goes stale within months.
- **Keep klayout-magic-pcells' parity guarantee intact.** Additions (pin shapes, new packages) must not change the
  geometry the harness compares against Magic.
- **Prefer to depend on a tool over copying its code**, and pin versions in CI.
- **Check the licence before copying code.** klayout-magic-pcells, klink, CACE and Undine are Apache-2.0; the JKU
  plugins and OpenLayout are GPL-3; Revolution EDA restricts resale.
- **Re-survey every 3 months.** Check Salt.Mine's "recently added" list and the GitHub `klayout` topic, and re-plan if
  another project closes a gap first.

## 7. If time runs short, cut in this order

1. Phase 8 visual diffs
2. Phase 7 front end (use the CACE GUI directly)
3. Palace C/L (Phase 4.3)
4. Phase 9 floorplanning aids and extra netlist sources
5. Paired/differential routing, then the wire tool (route by hand, or with the CC_ARRAY router)
6. Sense / segmented FET (backlog)
7. Phase 9 pads/ESD (use the PDK IO libraries as they are)
8. Symmetric editing (mirror by hand)

Defer rather than cut: tutorials and distribution (Phase 10) can slip, but at least one end-to-end tutorial must ship
with each milestone.

**Never cut** anything marked *Must*: in particular merging and CI, the shared rule table, pin shapes, Ron validation,
EM/IR and the reference-design suite. The power work is what makes this flow different from the others; the
reference designs are what prove it works as a flow.

## 8. Open items

- ~~klayout-NAT's licence and code structure~~: GPL-3, IHP-only code; see [prior-art-sdl.md](prior-art-sdl.md).
- Whether IIC-OSIC-TOOLS PR #444 (klayout-NAT) was merged.
- OpenOrchestrator's licence is not stated.
- ~~The JKU netlist-import docs don't cover netlist formats, net storage or PDK coverage~~: read, see
  [prior-art-sdl.md](prior-art-sdl.md). New: whether GDS keeps JKU's string-keyed instance properties.
- fastdrc and ParamSemi: not evaluated.
- ALIGN's sky130 PDK setup: unchecked.
- `parity.yml`: the last scheduled GitHub run (v0.3) failed gf180mcuD and ihp-sg13cmos5l on an Xvfb `BadAlloc`; the
  retry fix hasn't run on GitHub yet.
- Gate-resistance figures from `tools/power/gate_resistance.py` are for an old HW_FET version and need redoing.
- Which HV devices each PDK offers with a usable model and DRC (gf180mcuD 10 V, IHP HV): confirm before Phase 8.
- Whether the PDKs' SPICE models read layout-dependent parameters (SA/SB, SCA) at all; this decides whether LDE
  extraction is worth doing.
- Which mismatch parameters (Pelgrom A_VT, A_β; resistor and cap matching) each PDK publishes.
- Whether LibreLane's macro flow accepts a KLayout-written LEF as-is.
- How much of the reference-design set already exists as open designs that could be reused rather than redrawn.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| The SDL bases (JKU, klayout-NAT) stall or change direction | Phase 3 rework | Keep our additions (pin shapes, device map) in a thin layer; budget the own-package fallback |
| HW_FET has no regime where it wins on sky130A | Weakens the power story | `PWR_FINGER`, the analysis tools and the 45° port to gf180/IHP keep the power work useful; publish the negative result |
| Open PDKs publish no EM limits or mismatch data | EM/IR and mismatch checks can't sign off | Keep limits as inputs with clear "unverified" flags; file upstream issues asking for data |
| Undine or another environment absorbs the same features | Duplicate work | Quarterly re-survey (§6); design the generators and checkers to run inside other hosts |
| Scope growth from this revision | Core path slips | All additions are *Should*/*Could*; §7 cut order; core path tracked separately in §5 |
| A single contributor | Bus factor of one | Docs and tutorials per phase; upstream early so others own the pieces |

## 10. How we know it works

- **Reference designs:** every design in §1i passes DRC, LVS and its own testbench in sky130A, then gf180mcuD.
- **Time to first clean layout:** a new user finishes the 5T OTA tutorial in an afternoon (M6).
- **Live feedback:** every DRC/LVS issue introduced while editing the reference blocks shows up before saving.
- **Validated numbers:** `ron` within a stated error of an independent solver; gate RC within 10 % of ngspice on any
  device, not only HW_FET.
- **Adoption:** packages listed in Salt Mine and IIC-OSIC-TOOLS; at least one design by someone outside the project.
- **Upstream:** the drafted issues filed; PDK support in the adopted SDL plugin merged upstream.
