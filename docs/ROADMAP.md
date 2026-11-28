# KLayout Flow — Roadmap

Started Nov 25, 2026, after two surveys of the KLayout ecosystem and a review of the old klayout-magic-pcells fork
and its branches; **reorganized Nov 26, 2026** against what is built (§0). The goal is a Virtuoso-style IC layout
flow built on KLayout, reusing what already exists before building anything new.

**Repositories.** All of this project's code lives in this repository (klayout-tools), moved with its history from
the `roshan0282/klayout-magic-pcells` fork, which is deprecated. The Magic-backed device libraries come from
[uoftasic/klayout-magic-pcells](https://github.com/uoftasic/klayout-magic-pcells) as a dependency.

**Strategy: adopt → build the gaps → contribute.** Our own effort goes where nobody else is working: **power devices,
power-aware analysis and signoff, matching/constraints, schematic-driven layout and routing for sky130/gf180, and the
editing UX details.** Mature tools are adopted (KLayout's decks and net tracer, Magic/netgen, kpex, CACE, the JKU
productivity plugins). Where the existing plugin did not fit, we built our own: `sdl` replaced the planned JKU
NetlistImport base, because JKU's link does not survive GDS and its device map can't express Magic's per-finger
width (Phase 0.5). Findings about other projects are kept in [upstream-findings.md](upstream-findings.md); filing
them upstream is on hold by decision.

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

## 0. Status

The core of Phases 0–3 is complete. Phase 4 has power generators and initial analysis, with validation, gate RC
for PWR_FINGER, and extraction work remaining. Phase 5 has live DRC, live connectivity, and working routing tools.
Maze to Destination works in hands-on use, with procedure refinements pending. Move Routed is implemented and
verification on working layouts is deferred. The routed reference circuits are the 5T OTA on both PDKs and the LDO
and buck on sky130A. All four layouts also route from placement with the Route engine.
Package version is 0.11.0. GitHub CI runs both suites on relevant pull requests and on manual dispatch.
Git retains the history before the move, including branches of the old fork and the v0.8.0 merge.

### 0a. Done, by area

| Area | What exists | PDKs | Where |
|---|---|---|---|
| **Device libraries** (dependency) | One Magic-backed KLayout library per PDK, geometry identical to Magic's; Magic DRC, extraction and netgen LVS from a "Magic" menu; gap tables of Magic vs KLayout-deck rules | sky130A, gf180mcuD, both IHP | uoftasic/klayout-magic-pcells 0.6.3 |
| **Shared rule table** | `pdk_rules`: layers, rules, conductor stack, device bodies (`CUT_OUT`) for every generator and checker; gLayout export; rule probes against the KLayout decks (63/63, 32/32) and Magic (42/63, 20/32, the rest structural) | sky130A, gf180mcuD | [rule-table.md](rule-table.md) |
| **HW_FET** | Hybrid-waffle power FET: 1.8 V, 5 V, 16 V LDMOS; three runner styles; DRC-clean (both decks), LVS-matched (netgen; KLayout deck except LDMOS) | sky130A | [hybrid_waffle.md](hybrid_waffle.md) |
| **PWR_FINGER** | Metallised multi-finger power FET PCell: S/D fingers on met2 to met2/met3 buses, gate pad, optional body tie, tiles sharing tap runners (chosen automatically for latch-up); DRC-clean, LVS-matched in both engines | sky130A | [pwr_finger.md](pwr_finger.md) |
| **Power analysis** | `ron` (metal network solve, current-density map), `gate` (gate RC, SPICE export), `sweep`; HW_FET vs finger FET resolved (2.2–3.6× worse Ron·area) | sky130A | [analysis.md](analysis.md) |
| **CC_ARRAY** | Common-centroid arrays of any Magic device, patterns, dummies, report; balanced router for MOS | sky130A; gf180mcuD spacing | [centroid.md](centroid.md) |
| **GUARD_RING, VIA_STACK** | Ring along any Manhattan outline; via stack sized by area or current | sky130A, gf180mcuD | [generators.md](generators.md) |
| **Schematic-driven layout** (`sdl`) | xschem netlist import (MOS, poly resistors, MIM caps; per-device overrides such as one PWR_FINGER for m parallel FETs), GDS-safe link (property + sidecar), geometric terminals, opens/shorts/flight lines, ECO re-import; Tools > Schematic-driven layout with live check | sky130A, gf180mcuD | [sdl.md](sdl.md) |
| **Click-and-route** (`route`) | Manual wiring with numbered layer changes and same-net track and pad snaps. Maze routing by flight line, from the cursor, or through waypoints to a locked destination. Route all, Label ports, and Unroute for clicked branches. The OTA, LDO and buck route from placement and pass both DRC and LVS engines. | sky130A, gf180mcuD | [route.md](route.md) |
| **Live DRC** | In-process width and spacing, plus a persistent KLayout worker running the PDK deck on edited areas | sky130A, gf180mcuD | [live_verify.md](live_verify.md) |
| **Verification** | KLayout DRC and Magic DRC; Magic + netgen LVS and the KLayout LVS deck (five settings pinned) on inverters, CC arrays, HW_FET, PWR_FINGER, the OTA and the LDO; KLayout's net tracer agrees with `sdl` | sky130A, gf180mcuD | [klayout-lvs.md](klayout-lvs.md) |
| **Reference designs** | 5T OTA (routed, both PDKs), LDO (routed on sky130A with PWR_FINGER and a poly divider), buck power stage (routed on sky130A: two PWR_FINGER switches and their drivers): schematics, LVS netlists, ngspice testbenches; script router for the routed ones | sky130A, gf180mcuD | [designs/README.md](../designs/README.md) |
| **Adopted tools** | JKU productivity suite (in the image), mwolodzk instance browser/freeze (`scripts/third_party.sh`) | — | — |
| **CI** | `plugins.yml` on GitHub: power suite, and rules, sdl, designs, gui, centroid, gen, LVS, live-verify; iic-osic-tools 2026.11 | sky130A, gf180mcuD | `.github/workflows` |

### 0b. Findings that change the plan

- **HW_FET W/area is worse than the multi-finger device, even in the core.** W/area ≈ 2(P − N)/P². P can't go below
  about 2.18 µm (5.76 µm with met5), because the S/D runners need that pitch. The ISPSD 2008 comparison depends on this
  point. *Resolved (Phase 4.1):* against a metallised finger FET, HW_FET is 2.2–3.6× worse on Ron·area on sky130A;
  it wins only on Ron (and Ron·Qg) at equal W, by ~10 %, around nx 8–16. See [analysis.md](analysis.md).
- **Sky130A forbids 45° FET geometry** (x.2), so a rotated waffle with 0/90 runners isn't possible there. gf180mcu
  (PL.7) and IHP SG13G2 (Gat.g) allow it, which makes the HW_FET port to those PDKs more interesting than a plain port.
- **No 20 V waffle on sky130A**: there is no generator for the 20 V devices, and the fixed RF cells don't extract or
  pass Magic DRC.
- **Ron validation is incomplete**: the comparison with Magic `extresist` (or Elmer) hasn't been done, and the model
  leaves out the diffusion under each square and current crowding toward the gates.
- **The fair finger baseline is a product in itself.** *Done:* `PWR_FINGER` (v0.11.0) is the pass device of the
  routed LDO and both switches of the routed buck stage.
- **The analysis tools are mostly wired to HW_FET.** `ron.Mesh`, the gate-RC model and `sweep` work on general
  geometry; `finger.ron_metal`/`point` cover PWR_FINGER, but the gate model and the other entry points assume an
  HW_FET cell. Generalising them to any device, net or generator is cheap
  relative to their value (§1f, §1g).
- **Features are now tested on circuits.** The reference designs (§1i) found what unit tests didn't: the CI image
  pin, sky130 model bins (total W, a bad finger width), lone precision resistors failing their implant width
  (finding 25), cuts overlapping across cells. Every new feature gets an exit check on a reference design.
- **Routing was the bottleneck.** Placement and checking are automated; the routed designs used a script router with
  hand-set placements and tracks. *Done (Nov 26):* click-and-route (`route`) routes all four from their placements.

---

## 1. Feature list

**Status:**

- **Done:** exists and is tested (§0a).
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
| Library / cell / view browser | Library Manager | **Done** (adopted): JKU library manager in the image | JKU Productivity Suite | — | Should |
| Shared device parameter definitions (symbol + PCell) | CDF | Partial: `sdl` device maps tie xschem models to PCell parameters (expressions, units); no symbol-side editing | `sdl/maps` | 3 | Should |
| Per-PDK rule tables for own generators | Tech file | **Done** (v0.9.0): `pdk_rules`, one table per PDK (sky130A, gf180mcuD) used by every generator and live DRC; gLayout `MappedPDK` export | `docs/rule-table.md` | — | Must |
| Rule verification against the real decks | — | **Done**: KLayout decks (sky130A 63/63, gf180mcuD 32/32) and Magic (`--magic`, pinned) | `pdk_rules.probe` | — | Must |
| Config views (schematic / RC-extracted / C-only) | Hierarchy Editor | Not started | Build on kpex + CACE; study OpenLayout | 7 | Should |
| Design intent stored in the layout (net class, matching group, voltage domain as cell/instance properties) | Constraint-aware OA data | Not started | Build; same schema as the constraint file | 6 | Should |
| Block abstracts (LEF / abstract cell with pins, obstructions, antenna data) for digital P&R | Abstract Generator | Not started. The digital box needs the opposite direction too: a small DEF writer (die area, pins) for LibreLane, as KLayout reads DEF but does not write it | KLayout LEF/DEF I/O; check against LibreLane macro flow; the DEF writer lives with the abstract exporter | 9 | Should |
| Layer-property and tech files consistent across all packages and PDKs | Display resources / tech lib | **Done**: every package uses the PDK's .lyp; every rule-table layer is in it (test) | — | — | Should |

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
| Resistor and MIM/MOM capacitor arrays | Modgen | Partial: CC_ARRAY places them; routing is MOS-only; abutted resistor units (merged implant) shown in the LDO | Extend the CC router: capacitors first, then resistors | 5 | Should |
| Automatic first-draft placement: from the schematic's symbol positions, or by connectivity (springs, then simulated annealing), next to today's parking | Automated placement | Planned ([PLACEMENT_PLAN.md](PLACEMENT_PLAN.md)) | Evaluate ALIGN's placer first; shared legaliser | Backlog | Could |
| Metallised multi-finger power FET (`PWR_FINGER`): fingers + optimised S/D metal stack, buses, gate pad, body tie; tiles sharing tap runners (latch-up, automatic) | — | **Done** (sky130A, v0.11.0; tiles Nov 27, [pwr_finger.md](pwr_finger.md)); gf180mcuD/IHP not started | `finger.py`; port with HW_FET | 8 | Should |
| HV devices in the power generators: gf180mcuD 10 V LDMOS, IHP HV devices | — | Not started | Rule table entries; device list to confirm per PDK | 8 | Could |
| Analog building blocks: diff pair, ratioed current mirror, cascode stack, cross-coupled pair, each with dummies, guard ring and balanced routing | ALIGN primitives / Modgen templates | Not started | Compose CC_ARRAY + router + GUARD_RING | 6 | Should |
| Capacitor DAC generator (binary / split, CC placement, shielded top plate, balanced trunks) | Modgen | Not started | CC pattern core + Karmokar-style routing (see [COMMON_CENTROID_PREP.md](COMMON_CENTROID_PREP.md)) | Backlog | Could |
| Custom MOM capacitor (interdigitated / woven fingers over any metal range) | MOM PCell | Not started | Build; validate C with kpex/FasterCap | Backlog | Could |
| Series / stacked unit devices (long-L from series units, stacked FETs for higher voltage) | — | Not started | CC_ARRAY + router | Backlog | Could |
| Shielding and isolation structures: shielded routes, deep n-well isolation boxes, substrate-contact fill | — | Not started | GUARD_RING + VIA_STACK | 6 | Should |
| Large metal areas as a mesh (`METAL_MESH`): fill a rectangle or an arbitrary outline (any Manhattan polygon, 45° where the PDK allows; holes for keep-outs) with strips on chosen metals, alternating direction per layer, via arrays at the crossings, slots or holes for the wide-metal and density rules, tied to a net. For power/ground planes and grids, shields, the sheets over PWR_FINGER/HW_FET buses, MOS/MIM decoupling straps | Power mesh / wide-metal slotting | Not started | `klayout_gen` PCell with a shape parameter (as GUARD_RING's outline); VIA_STACK for the vias; rule table for widths, spacings, slots, density; IR-checked with `ron.Mesh` | 6 | Should |
| Spiral inductor / transformer where the PDK has no generator | RF PCells | Not started | Study IHP pycells; validate with Palace | Backlog | Could |
| Bond pad, pad-ring and ESD-clamp cells | IO ring | Not started | Evaluate the PDKs' IO libraries first | 9 | Could |

### 1c. Schematic-driven layout

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Netlist import / generate from source | Layout XL "Generate from Source" | **Done** (MOS, poly resistors, MIM caps; overrides) | Own `sdl` (JKU's link doesn't survive GDS) | — | Must |
| Ratsnest / flight lines | Layout XL flight lines | **Done**: opens, shorts, floating terminals; flight lines in the view, live | `sdl.check`, Tools menu | — | Must |
| Device terminals for SDL and routing | Pin definitions | **Done** differently: terminals found from geometry (MOS, resistors, MIM caps; match Magic's labels), from pin labels on our own PCells (PWR_FINGER) | `sdl.terminals` | — | Must |
| Parameter sync in both directions | Layout XL "Update Components" | Partial: schematic → layout (ECO); layout → schematic not started | `sdl` + xschem | 3 | Should |
| Cross-probing schematic ↔ layout | XL Probe | Not started | xschem's Tcl server or OpenOrchestrator | 3 | Should |
| ECO: re-import a changed schematic without losing placement (added/removed devices, renamed nets highlighted) | Layout XL "Update Components and Nets" | **Done** (`importer.eco`, Tools menu) | `sdl` | — | Should |
| Per-instance power device choice: map each schematic FET to a power device, PWR_FINGER (finger) or HW_FET (waffle), with the choice kept in the sidecar and shown and changed in the Schematic tab. Lets one netlist mix the two styles, for example a finger pass device beside a waffle pass device | Overrides already live in the sidecar ([sdl.md](sdl.md#overrides-another-cell-for-one-device)); add a waffle entry with its W-to-(nx, ny) translation, and a Schematic-tab chooser that writes the override. Flow notes under Phase 3, item 5 | 3 | Should |
| Diodes, BJTs, MOM caps and other devices in the SDL maps | — | **Done** (sky130A: diodes, BJTs, MOM caps; gf180mcuD: diodes, BJTs; [sdl.md](sdl.md)); LVS limits in the PDK decks (findings 26-31) | Terminal finders per kind | 3 | Should |
| Additional netlist sources | — | SPICE/LVS subcircuits supported. CDL is planned (Could). **Verilog module declarations (port names, directions, buses) are needed first by the digital box (Should)**; gate-level Verilog netlists as a source for placement are not. | Extend the Phase 3 parser and block flow | 9 | Should (Verilog ports), Could (CDL) |
| RTL block in the schematic: an xschem symbol whose model is a Verilog file becomes a **digital box instance** (a room for it, no devices flattened), with its ports read from the module | Layout XL with a digital or black-box view | Planned ([DIGITAL_BOX_PLAN.md](DIGITAL_BOX_PLAN.md), "From an xschem RTL block to the box") | `sdl` importer: a new instance kind next to `device` and `block`; room from `sdl/rooms.py`; sidecar entry per box | 9 | Should |
| Block pin definition: place, move and check a block's pins on its box edge (layer, width, track-snapped, names from the module's ports or the symbol's pins, multibit ports as pin groups placed at a pitch and flipped along or between edges, order along an edge) | Pin Editor / Create Pin / Pin Placement | Planned (box pins only). Analog blocks today get pins by Label ports after routing, not before | New pin tool on top of `route`'s Label ports; writes the DEF template and keeps the pins' record in the sidecar | 9 | Should |
| Floorplanning aids: place instances grouped by hierarchy or constraint group, rows, regions | Placement planning | Not started | Phase 3 data + constraint file | 9 | Could |

### 1d. Interactive editing

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Parameter correction feedback in PCell forms | CDF callbacks | **Done** | klayout-magic-pcells; error/warning icons in HW_FET and CC_ARRAY forms | — | Must |
| Live DRC on the edited area | Calibre RealTime | **Done** (sky130A, gf180mcuD) | `live-verify` | 5 (latency and Magic evaluation), 8 (IHP SG13G2 and SG13CMOS5L) | Should |
| Docked layout sidebar for schematic links, routing and verification | — | Prototype available | Shared controls and results for SDL, Route and Live verify | 5 | Should |
| Live room outlines | — | **Done** | Outline the placed members after each move. Translucent fill is shelved. | — | Should |
| Align, move, pin tools, auto-backup | Layout editor commands | Done: in the 2026.11 image, no clash with ours | Adopt JKU Productivity Suite | 0 | Should |
| Instance browser / freeze | Navigator, lock | Adopted (`scripts/third_party.sh`); freeze lost on save (finding 21) | Adopt mwolodzk plugins | 0 | Could |
| Live incomplete-nets / shorts | Layout XL connectivity | **Done**: live connectivity with flight lines; shorted terminal groups outlined in red | `sdl` | 5 | Must |
| Design-rule-driven halos while drawing | DRD editing | Not started | Shared rule table; live-verify tier 0 | 5 | Should |
| Click-and-route | Wire assistant + interactive VSR | **Core done.** Hand wiring, Ctrl maze preview, two-leg Maze to Destination, and flight-line routing. | [Route](route.md), shared PDK rules and SDL feedback | 5 | Must |
| Unroute a branch | — | **Available.** Click visible owned copper in Unroute mode. | Persistent branch tags and shared-trunk protection | 5 | Should |
| Move Routed: nudge or drag a routed component | Stretch with connectivity | **Implemented.** Verification on working layouts is deferred. | Preserve shared trunks and preview wire extensions or replacement leaf branches | 5 | Should |
| Flight lines end at usable pin or wire access points | — | **Done.** SDL ranks connected access candidates and marks missing access. | Access distance drives the spanning tree. The router searches legal landings within its window. | — | Should |
| Symmetric editing: edit one half, mirrored copy follows about a chosen axis | Symmetry placement | Not started | Build; axis from the constraint file | 5 | Should |
| Paired / differential routing with length matching | Differential-pair routing | Not started | On click-and-route | 5 | Could |
| Net highlighting through hierarchy (KLayout net tracer with per-PDK connectivity) | Mark Net | **Done** (adopted): the PDKs' tech files trace metal correctly (test) | KLayout's net tracer | — | Could |

### 1e. Verification and extraction

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Batch DRC (KLayout decks + Magic DRC) | Calibre / PVS | **Done** | Harness + v0.6 `drc` check | — | Must |
| Magic extraction + netgen LVS from KLayout, with markers | Calibre LVS + RVE | **Done** (4 PDKs) | v0.6 `extract` / `lvs` checks, Magic menu | — | Must |
| KLayout-deck LVS of these devices | Calibre / PVS LVS | **Done**: inverters, CC arrays, HW_FET (not the 16 V LDMOS: finding 24), PWR_FINGER, the OTA (both PDKs), the LDO | `verify.klayout_lvs` | — | Should |
| Parasitic extraction (RC) | Quantus | Partial: Magic extraction is wired in; RC/kpex flow not set up | Adopt kpex | 4 | Must |
| Constraint file (matching, symmetry, net classes) | Constraint Manager | Not started | YAML; ALIGN/MAGICAL pre-fill; Undine intent format | 6 | Must |
| Constraint checker | — | Partial: CC_ARRAY rejects non-centroid patterns | Build | 6 | Should |
| Upstream findings (25 so far: decks, Magic tech, plugins) | — | Kept in `upstream-findings.md`; filing on hold by decision | — | — | Could |
| LVS debug aids: short and open locators, device-parameter mismatch explained on the layout | Calibre RVE / LVS debugger | Partial: Magic/netgen results come back as markers | Build on netgen output and KLayout's LVS database browser | 5 | Should |
| ERC on the extracted netlist: floating gates, floating wells, bulk not tied, missing taps, unconnected pins | PERC | Not started | Build | 6 | Should |
| Antenna and density checks in the batch target | Calibre antenna / density | Checked: gf180mcuD and IHP decks have both; sky130A's deck neither (density is a chip-level script) | Add to the final target; sky130A antenna from Magic/OpenROAD | 8 | Should |
| Mismatch estimate (Pelgrom ΔVth, Δβ; resistor/cap ratio σ) in the CC_ARRAY report and constraint checker | — | Not started | PDK mismatch parameters | 6 | Could |
| Layout-dependent effects (WPE, LOD/SA-SB) in the extracted netlist | — | Not started | Depends on what each PDK's models read; evaluate | Backlog | Could |

### 1f. Power analysis and signoff

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Metal Ron extractor + current-density map | — | **Done**; external validation missing | `klayout_power_pcells ron` | 4 | Must |
| Ron validation vs Magic `extresist` / Elmer | — | Not started | Magic `extresist`; Elmer via klayout_em_export / KQCircuits | 4 | Must |
| Distributed gate-RC model → SPICE | — | **Done** | `klayout_power_pcells gate` | — | Must |
| FOM sweep (Ron·area, Ron·Qg) | — | **Done**, with the metallised finger baseline | `klayout_power_pcells sweep` | — | Must |
| Overlap C and loop L | EMX | Not started | klayout_em_export → Palace | 4 | Could |
| EM/IR from simulated currents | Voltus-XFi / EMIR | Not started | CACE currents + `ron.Mesh` | 6 | Must |
| Average power and power density from SPICE simulation | — | Not started | Integrate dissipated power over a selected transient interval, associate it with devices/layout regions, and map power per area | 6 | Should |
| Voltage-aware spacing | Calibre PERC | Not started | Net-class voltages | 6 | Should |
| Latch-up / guard-ring rules | PERC | Partial: HW_FET reports its latch-up distance | Generalise to any layout | 6 | Should |
| SOA check | — | Not started | Simulated V/I vs device limits | 6 | Should |
| ESD clamp-path check | PERC | Not started | Netlist + layout | 6 | Could |
| Thermal (self-heating) | — | Not started | Elmer via gds2palace | Backlog | Could |
| Ron / IR for any net, pad to device (not just inside HW_FET), with the same heatmap | Voltus-style IR maps | Partial: `ron.Mesh` per HW_FET cell | Generalise `ron` entry points; part of the EM/IR work | 6 | Should |
| Gate-RC model for any large device (`PWR_FINGER`, big CC arrays, wide analog devices) | — | Partial: HW_FET only | Generalise `gate`; PWR_FINGER first | 4 | Should |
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
| CI regression | — | **Done**: both suites on qualifying pull requests or manual dispatch (device libraries in the dependency's own CI) | `plugins.yml` | — | Must |
| Salt packaging, autorun, CLI, cache, stamps | — | **Done**: one package (`klayout-tools`) on top of klayout-magic-pcells | — | — | Should |
| gf180 and IHP support for own generators | Multi-PDK | Partial: gf180mcuD for GUARD_RING, VIA_STACK, CC spacing, live DRC, `sdl`, the OTA; not the power FETs; no IHP | Rule tables | 8 | Should |
| Device-parameter translation layer: one PDK-neutral description of a device (kind, W, L, fingers, multiplier, gate contacts top/bottom/both, gates joined, guard ring and its sides, body tie) with an adapter per PDK to its PCells' parameters | Multi-PDK CDF | Not started (today each PDK is a map file in `sdl/maps` and a `PROFILE` per design) | Adapters next to the rule tables; the `sdl` maps and the layout scripts' profiles move onto them | 8 | Should |
| Fill, seal ring, merge, final check target | Tapeout flow | Not started | gdsfill | 8 | Should |
| Visual layout diff in PRs | — | Not started | KLayout XOR (the parity harness's compare) | 8 | Could |
| Scripted / AI control of KLayout (MCP) | SKILL API | Not started | Evaluate klink; Undine | Watch | Could |
| Top-level assembly with digital blocks (LibreLane/OpenROAD macros), top-level LVS | Mixed-signal integration | Not started | Abstracts (§1a) + PDK decks | 9 | Should |
| Digital box: draw a box and its edge pins in the layout, LibreLane places and routes a Verilog module inside it, the result comes back as a block cell | Virtuoso mixed-signal digital block (Genus + Innovus; LibreLane = Yosys + OpenROAD) | Planned ([DIGITAL_BOX_PLAN.md](DIGITAL_BOX_PLAN.md)) | LibreLane `Odb.ApplyDEFTemplate`; `sdl` rooms and blocks kept as cells | 9 | Should |
| Generators usable outside the GUI (stable Python API, callable from gdsfactory / gLayout scripts) | — | Partial: CLI exists; CC pattern core is KLayout-free | Document and version the API | 10 | Could |

### 1i. Reference designs, documentation and adoption

| Feature | Virtuoso analogue | Status | Approach / based on | Phase | Priority |
|---|---|---|---|---|---|
| Reference-design suite used as phase exit tests (see list below) | — | Three of seven designs have routed layouts, four layouts across the two PDKs | Build; schematics in xschem, layouts made with this flow | R | Must |
| Tutorials: one per reference design, from schematic to signed-off GDS | Rapid Adoption Kits | Partial: per-package docs | Build | 10 | Should |
| Distribution: Salt Mine listings, IIC-OSIC-TOOLS inclusion, pinned versions of adopted tools | — | Not checked | Upstream PRs | 10 | Should |
| User feedback loop: issue templates, a short survey after a tapeout | — | Not started | — | 10 | Could |

**Reference designs.** Small enough to finish, broad enough to exercise every phase. Each lives in sky130A first,
then gf180mcuD. Status: *schematic* = schematic, LVS netlist and ngspice testbench in `designs/`; *routed* = layout
DRC-clean in both decks and LVS-matched in both engines. The work is tracked as Track R in §4.

| Design | Exercises | sky130A | gf180mcuD |
|---|---|---|---|
| Diff pair + current-mirror load (5T OTA) | SDL, CC_ARRAY, router, LVS, PEX | **routed** | **routed** |
| LDO with a large pass device | `PWR_FINGER` / HW_FET, poly divider, Ron/IR, gate RC, SOA | **routed** (PWR_FINGER) | schematic (needs the power FETs on gf180) |
| Synchronous buck power stage + gate driver | HW_FET vs `PWR_FINGER`, EM/IR, latch-up, voltage-aware spacing, switching testbench | **routed** (PWR_FINGER) | schematic |
| Two-stage Miller OTA | Building blocks, MIM compensation cap, symmetry, configs, corners | — | — |
| Bandgap reference | Ratioed BJT/resistor matching, CC for passives, Monte Carlo | — | — |
| 6-bit capacitor DAC | Cap arrays, balanced trunks, dispersion vs routing trade-off | — | — |
| Mixed-signal top (one of the above + a small digital controller) | Abstracts, top-level assembly, tapeout target | — | — |

---

## 2. What exists elsewhere (survey, Nov 2026, two passes)

The survey covered web search, the Salt.Mine package index (sami.klayout.org), and the GitHub `klayout` topic.

### 2a. Schematic-driven layout and connectivity, inside KLayout

| Project | What it does | Status / PDKs / licence | Decision |
|---|---|---|---|
| [JKU NetlistImportPlugin](https://github.com/iic-jku/klayout-netlist-import) + [ConnectivityInspectionPlugin](https://github.com/iic-jku/klayout-connectivity-inspection) | Netlist import places PCells and stores instance and net information. The inspection plugin reads it back to draw ratsnest/flywires and show terminals. PCells can mark their pin polygons with terminal names | GPL-3. Early: no releases, unfinished usage docs. Examples use IHP `SG13_dev`; there is a `pdks` folder. Same team as kpex and IIC-OSIC-TOOLS | Studied, not used: its link doesn't survive GDS (Phase 0.5); own `sdl` built, with its ideas |
| [IIC SDL forks](https://github.com/mwolodzk/klayout-netlist-import) ([connectivity](https://github.com/mwolodzk/klayout-connectivity-inspection)) | Variants of the JKU plugins for SDL workflows: netlist import, connectivity with flight lines | SG13G2 + X-FAB XH018 | The sidecar model `sdl` follows |
| [klayout-NAT](https://github.com/flagar0/klayout_nat) | xschem netlist → SG13G2 PCells (optionally at schematic positions), ratsnest, DRC on save, Magic PEX panel, W/L update from a new netlist | v1.2, Nov 2026; IHP only. Licence not checked yet | Dropped: IHP-only, GPL-3 |
| [OpenOrchestrator](https://github.com/IFTE-EDA/OpenOrchestrator) (TU Dresden) | JSON event bus between xschem and KLayout; cross-probing only so far | Early; licence not stated | Possible cross-probing transport |
| [mwolodzk instance browser / freeze](https://github.com/mwolodzk/klayout-instance-browser-plugin) | Browse instances grouped by cell; lock instances | Small Salt plugins | **Adopted** (`scripts/third_party.sh`) |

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
| [fastdrc](https://github.com/edacommons/fastdrc) | Rules drawn by example, compiled to KLayout and other checkers. Not needed for the rule probes; not evaluated |
| [ihp-sg13g2-ams-chip-template](https://github.com/iic-jku/ihp-sg13g2-ams-chip-template) | Reference for circuit-level CI targets (LVS/PEX/CACE) |

### 2d. Generators and PDK abstraction

| Project | Use for us |
|---|---|
| [gdsfactory sky130](https://github.com/gdsfactory/skywater130) | Python MOSFETs re-implemented to match Magic. klayout-magic-pcells calls Magic itself, so this is only a reference |
| [gLayout](https://pypi.org/project/glayout/) (OpenFASOC) | `MappedPDK` rule/layer abstraction for sky130 and gf180. Schema reference for the shared rule table |
| [sky130_klayout_pdk](https://github.com/efabless/sky130_klayout_pdk) | sky130 KLayout tech and LVS script, for the KLayout-deck LVS test |
| [ihp-gdsfactory](https://pypi.org/project/ihp-gdsfactory/), [IHP pycell4klayout-api](https://github.com/IHP-GmbH/pycell4klayout-api) | IHP reference geometry for porting our generators |
| [laygo2](https://laygo2.github.io/), Substrate, BAG3 | Grid concepts for click-and-route |
| [MAGICAL](https://github.com/magical-eda/MAGICAL), [ALIGN](https://github.com/ALIGN-analoglayout/ALIGN-public) | Symmetry/matching constraint extraction to pre-fill the constraint file; ALIGN's constraint vocabulary. Not a base for the flow |
| [ParamSemi](https://github.com/ETHER-Lab-Columbia/ParamSemi) (Salt) | Minor reference |

### 2e. Editor plugins and automation

| Project | Use for us |
|---|---|
| [JKU Productivity Suite](https://iic-jku.github.io/klayout-productivity-suite/) | Align, move, pin, library manager, backups. **Adopted** (in the image) |
| [klayout-klink](https://github.com/klinkdev2026/klayout-klink) | External/AI control of KLayout, routing, live LVS, MCP (Apache-2.0, alpha). Router evaluated (Nov 26): FlexDR-style batch track routers without spacing/min-area rules; not adopted ([route.md](route.md)) |
| [klayout-draw-mcp](https://github.com/geniuskey/klayout-draw-mcp), klive | Other MCP / live-view bridges. Minor |
| [PocketTools](https://github.com/serolugo/klayout_pocketTools) | Layer search, booleans, experimental PDK manager. Minor |

---

## 3. Gaps nobody covers (where we build)

Struck-through parts are built (§0a).

- **Power devices:** HW FET on more PDKs, sense FET, segmented FET, ~~a metallised multi-finger power FET~~ (sky130A),
  HV devices.
- **Power analysis and signoff:** validated metal Ron, EM/IR from simulated currents, SOA, voltage-aware spacing,
  latch-up checks for any layout; Ron/IR and gate RC for any net or device, not just HW_FET.
- **Matching:** a constraint file checked against the layout; diffusion sharing in CC arrays; matched passives
  (resistor arrays, capacitor DACs); analog building blocks; mismatch estimates in reports.
- **Editing UX and routing:** ~~live incomplete-nets~~, design-rule-driven halos, ~~click-and-route~~, symmetric
  editing, LVS debug aids.
- ~~**Schematic-driven layout for sky130/gf180** inside KLayout, with ECO updates~~ (`sdl`); left: cross-probing with
  xschem, more device kinds.
- **Chip integration:** abstracts for digital P&R, top-level assembly and LVS with digital blocks.
- **Adoption:** a reference-design suite, end-to-end tutorials, distribution in the usual open-source tool bundles.
  None of the surveyed projects ships a complete worked example for sky130/gf180 analog layout inside KLayout.

---

## 4. Remaining phases

Phase numbers are kept from earlier versions of this plan so branch docs that cite them still line up.

### Phase 0 — Consolidate, evaluate, set up · **done** (Nov 26, 2026)

Merged and moved everything into this repository; CI on GitHub (iic-osic-tools 2026.11); the shared rule table with
KLayout- and Magic-deck probes; KLayout-deck LVS on every structure we draw; the SDL bake-off (own `sdl`, see the
strategy above), with the GDS round trip of JKU's and our links checked; the JKU productivity suite and mwolodzk's
browser/freeze adopted; net tracer, antenna/density decks and layer files checked; the first three reference designs
drawn. Details: [rule-table.md](rule-table.md), [klayout-lvs.md](klayout-lvs.md), [prior-art-sdl.md](prior-art-sdl.md),
[upstream-findings.md](upstream-findings.md) (findings 19–25), [designs/README.md](../designs/README.md).

### Phase 1 — HW FET generator · **done for sky130A**

Remaining items moved to Phase 8 (gf180/IHP port) and the backlog (sense, segmented). The original spec is in
[HW_FET_SPEC.md](HW_FET_SPEC.md).

### Phase 2 — Common-centroid generator · **done for sky130A**

Remaining: diffusion sharing between units and a guard ring around the whole array (Phase 6, with the constraint
checker); capacitor routing (Phase 5 step 4), then resistors; labels on PDKs other than sky130A. The original prep
notes are in [COMMON_CENTROID_PREP.md](COMMON_CENTROID_PREP.md).

### Phase 3 — Schematic-driven layout for sky130/gf180 · **done** (Nov 26, 2026; ≈1 week of extras left)

Built as our own `python/sdl` ([sdl.md](sdl.md)): netlist import with per-PDK device maps (MOS, poly resistors,
MIM capacitors; expressions and units; per-device overrides), a GDS-safe link (integer property + `.sdl.json`
sidecar), terminals from geometry, an opens/shorts/flight-line checker, ECO re-import, and Tools > Schematic-driven
layout with a live check. The exit is reached on both PDKs: the 5T OTA imports from its schematic, is routed, is
DRC-clean in both decks and matches in both LVS engines, and an ECO keeps its placement (*M2 reached*). The LDO
adds passives and a PWR_FINGER override on sky130A.

Left (Should):

1. **Cross-probing** with xschem (its Tcl server, or OpenOrchestrator): select a device or net on one side, see it
   on the other.
2. **Layout → schematic parameter sync**: a PCell parameter changed in the layout offered back to xschem.
3. ~~**More device kinds** in the maps: diodes, BJTs (the bandgap needs them), MOM caps.~~ Done (Nov 26): diodes and
   BJTs on both PDKs, MOM capacitors on sky130A (gf180mcuD has none in klayout-magic-pcells).
4. **xschem schematics, hierarchy, rooms and blocks** (≈2–2½ weeks; plan in
   [SDL_HIERARCHY_PLAN.md](SDL_HIERARCHY_PLAN.md)): ~~import the `.sch` itself~~ (done Nov 27); ~~flatten your own
   blocks (names by instance path, parameters per instance)~~ (done Nov 27); ~~rooms per block instance and
   repeated layout~~ (done Nov 27, after Altium's rooms and KiCad's multichannel tool); ~~blocks that have a
   layout kept as cells~~ (done Nov 27: per-cell links, block pins from port labels, LVS block by block, Make
   block from room). Phase 9 builds on it.
5. **Per-instance power device choice** (≈1–1.5 weeks; sky130A first): map each schematic FET to PWR_FINGER (finger)
   or HW_FET (waffle) from the Schematic tab, so one power netlist can mix the two styles without a file edit.
   How it runs through the flow:
   - **Choice.** Each FET starts as today's map entry (a Magic MOS). The chooser offers only the kinds the device
     model allows: 1.8 V and 5 V devices take either; 10.5 V takes the finger; the 16 V LDMOS takes the waffle only.
   - **Where it is stored.** The overrides already live in `<layout>.sdl.json`, and ECO reads them back
     ([sdl.md](sdl.md#overrides-another-cell-for-one-device)). The new parts are a waffle override entry and the
     chooser that writes it. Open decision: also read a choice from an xschem instance property at import, so the
     designer sets it in the schematic and it survives a re-netlist. Recommended, but not needed for version one.
   - **Parameters.** Finger: as the existing override (W = W·m, w_finger = W/nf). Waffle: one device of
     W = W·m, with nx and ny chosen (P, L and N from the rule table) to get the closest total W. W moves in steps
     of one row or column of gates, so the chooser shows the achieved W, nx, ny and area, and refuses a target it
     cannot reach within tolerance.
   - **Body.** The finger follows the netlist: B on S ties the ring to the source fingers, otherwise it gets a B
     pin. The waffle always ties its body to S ([hybrid_waffle.md](hybrid_waffle.md)), so a waffle on a device
     whose B is another net is refused.
   - **Pins and routing.** Both kinds label G, S, D and B, so the `labels` terminal finder and the router's access
     candidates cover both. Their buses sit on different edges (finger: S on top, D on the bottom; waffle: S on top
     and right, D on bottom and left), so a kind change moves the access points and the flight lines to them.
   - **Checks.** Each cell is already DRC-clean and LVS-matched on its own. The new checks cover the mix: the
     layout LVS sees one device per instance with W totals equal to the schematic's m·W (as the LDO's PWR_FINGER
     does today), connectivity, and live DRC on the edges of the changed cell.
   - **ECO.** Same kind with a changed W or m: the finger updates in place, as today. For the waffle, a change to nx
     or ny changes its size, so it is replaced: the new cell goes where the old one was if it fits, else it is
     parked, and the nets it touched become flight lines. A change of kind is always a replacement, reported as one.
   - **Analysis.** `ron`, `gate` and `sweep` pick their model from each instance's kind. They assume HW_FET today;
     Phase 6 step 7 generalises them. With the choice in the flow, a flip reruns Ron·area and Ron·Qg for both
     kinds on the same circuit, which is the analysis.md comparison done inside the layout.
   - **Exit check.** On the buck stage (two PWR_FINGER switches today), make one switch a waffle and keep the other
     a finger. Both must be DRC-clean in both decks, LVS-matched in both engines, routed from placement with the
     Route engine, with Ron reported for each. Flipping the switch back through ECO must restore the original layout.
   - **Scope.** sky130A only until the power FETs exist on other PDKs (Phase 8 step 1); the chooser refuses a kind the
     PDK lacks. The W-to-(nx, ny) and finger/waffle parameter maps are the first two adapters of the Phase 8 step 5
     translation layer: build them as a small table here and let Phase 8 generalise them. An automatic default
     (for example, finger above a width) is left for later; start with manual choice.

### Phase 4 — Power analysis: finish and validate (≈2–4 weeks remaining)

Done: the HW_FET vs finger-FET question (*HW_FET is 2.2–3.6× worse on Ron·area on sky130A; it wins only on Ron at
equal W, by ~10 %, around nx 8–16*, [analysis.md](analysis.md)), and `PWR_FINGER` as a PCell (v0.11.0: every
sky130A device but the 16 V LDMOS, buses on met2 or met2 + met3, gate pad, body tie; DRC/LVS-clean in both
engines). Remaining:

1. **Validate `ron`** against Magic `extresist` on a small array, and against Elmer DC conduction on a 3×3 array. Add
   the diffusion under the squares if the error is large (1–2 weeks). Same for `finger.ron_metal`.
2. **Gate RC for PWR_FINGER** (0.5 week): `gate`'s model fed with the finger's strap and bar geometry, so Ron·Qg and
   gate delay compare generator against generator.
3. **Set up kpex** RC extraction on HW_FET, PWR_FINGER and a CC array, for Phase 7 (1 week).
4. **Palace C/L** (optional) via klayout_em_export.
- *Milestone M3: a validated HW vs finger FET comparison (done up to the validation), and a power FET generator worth
  using in either case (done).*

### Phase 5 — Editing UX and routing (≈5–7 weeks remaining)

Live connectivity and live DRC are in use. Tier 0 DRC checks width and spacing on a 150 ms poll. The persistent
KLayout worker runs the PDK deck asynchronously. The sky130A OTA benchmark measured 155 ms p95 for Tier 0 with
the worker enabled. Remaining live DRC work includes broader Magic parity, checking relevant deck groups, more
Tier 0 rules, and clearer marker styling. The historical fresh-process timings and benchmark conditions are in
[live_verify.md](live_verify.md#worker-and-responsiveness-benchmark).

1. ~~**Live incomplete-nets / shorts.**~~ Done in `sdl` (Tools > Schematic-driven layout). Shorted terminal groups have canvas markers and sidebar zoom.
2. **Design-rule-driven halos** (1 week), reusing live-verify's tier-0 checks and the shared rule table.
3. **Click-and-route core complete.** [Route](route.md) wires to same-net pads and tracks and routes flight lines
   on demand or in bulk. The router uses the shared rule table's layer widths, spacing, and via enclosures.
   `tests/route/test_designs.py` meets the connectivity, DRC and LVS exit checks on the OTA on both PDKs and
   the sky130A LDO and buck. `tests/gui` covers the editor workflow.
   - [Pin access](route.md#flight-lines-to-pin-access) now sets the displayed endpoints and spanning tree, and marks
     pieces without a landing. Routes can choose legal landings on the connected metal within the search window.
   - [Maze to Destination](route.md#maze-routing-to-a-destination) previews two legs and places the first at each
     waypoint click. A leg that reaches the locked landing finishes the wire. Further procedure changes await
     hands-on feedback.
   - [Unroute Branch](route.md#unroute-branch) removes a clicked, owned branch in one undo step and protects
     supporting trunks. Branch tags persist after GDS and OASIS round trips.
   - [Move Routed](route.md#move-routed) previews extensions or replacement leaf branches for one linked device.
     Fixture coverage exists. Validation on working layouts is deferred. Full deck checks can flag a move that
     passes the local preview.
   - Remaining routing work includes per-net widths, VIA_STACK arrays for wide wires, ECO rip-up, a faster grid
     for long connections, and paired and differential routing. [Unrouted gate pads](route.md#small-metal)
     still need a minimum-area follow-up. The gf180mcuD guard-ring and gate-contact setup works for the current
     fixtures, with the L 0.28 M1.2a limitation recorded in upstream finding 32.
4. **CC_ARRAY capacitor routing** (1–2 weeks):
   - Per-group trunks for the top plates of a MIM unit array (sky130 `cap_mim_m3_1/2`, gf180mcuD `cap_mim_2p0fF`).
     The trunks are balanced like the MOS router's, so every group sees the same wiring.
   - A common bottom-plate net.
   - Dummy units tied to the bottom plate.
   - A report of the parasitic plate-to-trunk capacitance per group.
   This is the base of the capacitor DAC (6-bit reference design). Resistor arrays (series and parallel unit
   strings) follow.
5. **Symmetric editing** (1 week): pick an axis (or take it from the constraint file); edits on one side are mirrored.
6. **LVS debug aids** (1 week): turn netgen's mismatch report into a short locator (shortest path between two nets
   that should be apart), an open locator and per-device parameter differences shown on the layout.
7. **Docked layout sidebar prototype available.** See the current controls and follow-ups below.
8. **Live room overlays done.** Show room outlines draws an unfilled border around the placed components. The translucent fill is shelved.
   See the [room overlay details](SDL_HIERARCHY_PLAN.md#live-room-overlays).
- *Exit: the buck power stage (PWR_FINGER switches + drivers) is laid out with click-and-route, every DRC/LVS issue
  shows up before saving, and a deliberately introduced short is located on the layout in one click.*

#### Layout sidebar

**Tools > Layout sidebar** opens the three-tab dock. Its header shows the active cell, PDK and schematic freshness.
The live toggles, toolbar and menus use the same checker state.

| Tab | Available | Follow-up |
|---|---|---|
| **Schematic** | Import or update the link, see when the source changes on disk, and select a room by instance path | — |
| **Route** | Activate Route, zoom to a flight line, run Route all, and label ports | Review the maze routing procedure after hands-on use |
| **Verify** | Run a connectivity or visible-area DRC check. Filter results and select one to zoom to it. See the PDK deck's progress and failure reasons. | On-demand LVS when its results workflow is ready |

Other layouts worth trying include a single context-sensitive inspector that follows the selection, and a workflow
view that guides a new user through import, placement, routing and verification. The three-tab dock gives frequent
actions stable locations when users move back and forth between routing and checking. A selection summary could
later make the Route and Verify tabs more context-sensitive.

The GUI regression uses the routed 5T OTA and hierarchical inverter chain to exercise the dock controls, room
selection, zooming to opens, and DRC results. Coverage to extend includes switching cells with a deck job pending
and preserving the tab and live-check settings when collapsing the dock.

### Phase 6 — Constraints, building blocks, power signoff (≈9–10 weeks)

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
8. **Large metal areas as a mesh** (1 week): `METAL_MESH` in `klayout_gen`, a PCell over a rectangle or an
   arbitrary outline (a shape parameter, editable in place like GUARD_RING's), with keep-out holes. Per layer:
   metal, strip width and pitch (or a solid sheet), direction (alternating by default); via arrays (VIA_STACK) at
   every crossing between consecutive layers; slots or holes so no piece breaks the wide-metal or density rules
   (from the rule table); the net as a label, so `sdl` and the router see it as one piece of that net. Uses: power
   and ground planes and grids (the buck and LDO power paths), shields over sensitive nets, the sheets over
   PWR_FINGER/HW_FET buses, decoupling-cap straps. Checked by DRC on both PDKs and, with step 3, by `ron.Mesh` IR
   drop across the mesh.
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

### Phase 8 — Ports and tapeout plumbing (≈5–7 weeks)

1. **The power FETs on gf180mcuD, then IHP.** PWR_FINGER first (it builds on Magic's devices, which exist for
   every PDK; the gate pad and bus geometry come from the rule table), then HW_FET from its rule-table entries; try
   the rotated 45° waffle there, since those PDKs allow 45° gates. Extend GUARD_RING / VIA_STACK / CC_ARRAY / `sdl`
   maps to the IHP PDKs, and the KLayout-LVS settings to the IHP decks. Port live DRC to **IHP SG13G2 and
   SG13CMOS5L**. On each, verify tier-0 and KLayout deck markers on an edit and its repair, evaluate Magic on
   the same clip, and measure edit-to-marker latency against the Phase 5 target.
2. Tapeout steps: gdsfill, seal ring, merge, final "run everything" target.
3. A visual layout diff in PRs, starting from the parity harness's per-layer XOR.
4. HV device entries (gf180mcuD 10 V LDMOS, IHP HV) for HW_FET and `PWR_FINGER`; antenna and density checks in the
   final target.
5. **A device-parameter translation layer** (1–2 weeks; plan before building). Today each PDK speaks its own
   PCell parameters: the `sdl` maps (`sdl/maps/<pdk>.json`) turn netlist values into them, and each layout
   script carries a `PROFILE` per PDK (`conn_gates`, `botc`/`topc`, `guard` on sky130A; `glc`/`grc`/`gtc`/`gbc`
   and a turned device on gf180mcuD). A neutral description of a device (kind and voltage class, W, L, fingers,
   multiplier, where the gate contacts go, whether gates are joined, guard ring and its sides, body tie, S/D
   metal) with one adapter per PDK would let a design, a generator or a profile name what it wants once.
   - **PDKs don't have the same parameters.** Each adapter declares, per neutral parameter, one of: maps to
     these PCell parameters (with a unit or scale), emulated by us (e.g. joined gates drawn as a metal bar
     where the PDK's cell has no `conn_gates`), or not available (reported, with the closest the PDK offers).
     PDK-only parameters keep the PDK's default unless asked for by name (pass-through), so nothing is lost.
   - **Equivalence, not identity:** minimum L, voltage classes and model names differ (sky130 `nfet_01v8`
     L 0.15 against gf180 `nfet_03v3` L 0.28); the adapter says which device is the counterpart and what was
     rounded, so porting a schematic or a layout script between PDKs is a reviewed step, not a silent one.
   - Used by: the `sdl` importer (the maps become generated from it), the designs' profiles, CC_ARRAY's unit
     cells, the router's knowledge of where a device's terminals can be reached, and Phase 8 step 1's ports.
   - Exit: the OTA's two `PROFILE`s collapse into one neutral description plus the adapters, and its layouts on
     both PDKs come out as now.
- *Exit: the reference designs that exist in sky130A also pass DRC/LVS in gf180mcuD.*

### Phase 9 — Hierarchy and mixed-signal integration (≈3–4 weeks)

1. **Abstracts:** export a block as LEF (pins, obstructions, antenna info) plus GDS, and check it in a LibreLane
   macro-placement run.
2. **Top-level assembly:** bring a digital block from LibreLane/OpenROAD into KLayout next to an analog block,
   connect them, run top-level DRC/LVS. Preferred form, the **digital box** ([DIGITAL_BOX_PLAN.md](DIGITAL_BOX_PLAN.md)):
   draw a box and its edge pins in the analog layout, and LibreLane fills it from Verilog (`FP_DEF_TEMPLATE` +
   `DIE_AREA`), so the analog layout decides where the block and its pins go. It is the stock LibreLane flow with the
   floorplan and pins fixed by the analog side; the plan trusts LibreLane and Yosys for synthesis and P&R. The
   starting point is the schematic: an xschem symbol whose model is a Verilog file is imported as a digital box
   instance, and its pins are defined on the box edge from the module's ports.
3. **Pads and ESD:** evaluate the PDKs' IO libraries; add pad/ESD cells only where they are missing.
4. **Netlist sources and floorplanning:** SPICE/CDL import and Verilog module declarations (ports, directions,
   buses; the digital box's input, so it comes first); place instances grouped by hierarchy or
   constraint group. Builds on [SDL_HIERARCHY_PLAN.md](SDL_HIERARCHY_PLAN.md) (blocks kept as cells, rooms).
- *Milestone M5: the mixed-signal reference top (power stage + small digital controller) passes top-level DRC/LVS.*

### Phase 10 — Documentation, examples, distribution (≈2–3 weeks, partly continuous)

1. **Tutorials** built on the reference designs, one per design, each ending in a signed-off GDS.
2. **Distribution:** Salt Mine listings for every package; PR to IIC-OSIC-TOOLS; pinned versions of adopted tools.
3. **API docs** for using the generators and analysis tools from scripts (gdsfactory, gLayout, plain Python).
4. **Feedback:** issue templates, a "used in a tapeout" list, a short survey for users after a shuttle.
- *Milestone M6: a new user installs the flow and finishes the 5T OTA tutorial in an afternoon.*

Write each tutorial when its phase finishes, not all at the end; Phase 10's estimate covers the remainder.

### Track R — Reference-design layouts (≈3–4 weeks, spread over the phases)

Each routed design is a phase exit test. Track R runs alongside the phases as its dependencies become available.

1. **Buck power stage, sky130A:** ~~PWR_FINGER switches, the tapered drivers, DRC/LVS~~ (done Nov 26: `designs/buck/
   layout.py`); left: an HW_FET variant, then the switching testbench on the extracted layout (Phases 4, 6, 7).
2. **gf180mcuD LDO and buck:** need PWR_FINGER (or HW_FET) on gf180mcuD (Phase 8 step 1).
3. **Two-stage Miller OTA:** the next new reference circuit. Lay out the input and output stages as kept cells,
   connect them and the MIM compensation cap with Route, and use it as the next hierarchical DRC/LVS exit test.
4. **Bandgap:** ~~BJTs in the SDL maps~~ (done), resistor arrays in CC_ARRAY.
5. **6-bit capacitor DAC:** CC_ARRAY capacitor routing (Phase 5 step 4).
6. **Mixed-signal top:** Phase 9.

### Backlog — not yet scheduled

- **DRC viewer results disappear during navigation:** with multiple live DRC violations listed, use the arrow
  keys to step through them. The results temporarily disappear and return after the next automatic DRC run.
  The refreshed list cycles through entries, preventing traversal of the full list. Expected behavior is for
  the last completed results to stay visible and navigable during a refresh, with the current violation still
  selected if it remains in the updated results.
- **Move Routed leaves dangling branches:** after moving a routed component, wire branches can remain at the
  former pin locations, leaving dead ends. The move should reconnect the affected branches to the new pin
  locations, remove obsolete wire segments, and preserve any shared trunks.
- **Preserve routing after PCell contact-count changes:** reducing a routed FET from two gate contacts to one
  can change the PCell geometry and leave stale routing even when the removed contact was unused. Detect
  which contacts or pin locations changed, reconnect affected branches to valid contacts on the same net,
  preserve unaffected routing, and flag any connection that needs manual repair. One repair option is to
  extend Move Routed so users can grab the dangling endpoint of a previously routed branch and drag it
  to a valid contact on the same net while preserving shared trunks.
- **Maze workflow refinements:** revisit how users lock the destination, place waypoints, and finish the wire
  after more hands-on use. Favoring fewer bends or vias is an open design choice.
- **Existing wire editing:** the proposal to drag a wire segment and reshape its connected segments remains
  exploratory. See the [stretch notes](LAYOUT_XL_GAPS.md#7-moving-a-device-and-its-wires-stretch-with-it).
- **CC_ARRAY trunk placement:** add an option to place the trunks over the FET area itself instead of beside it.
- **CC_ARRAY error messages:** reformat long, hard-to-read errors across multiple lines so they are easier to scan.
- **Sense FET** and **segmented HW FET**: these depend on the Phase 4 conclusion, so do them only if HW_FET has a
  regime where it wins. (The segmented idea applies to `PWR_FINGER` as well, so it may be worth doing either way.)
- The capacitor DAC generator and a custom MOM capacitor (after CC_ARRAY capacitor routing, Phase 5 step 4).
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
| 0 Consolidate + evaluate | **done** | — | — |
| 1 HW FET | **done** (sky130A) | — | **M1** reached |
| 2 CC generator | **done** (sky130A) | — (capacitor routing in 5) | — |
| 3 Schematic-driven layout | **done** (sky130A, gf180mcuD; diodes, BJTs, MOM caps; `.sch`, hierarchy, rooms, blocks as cells) | 1 (cross-probing, parameter sync back) | **M2** reached |
| 4 Power analysis | Generators and initial models available | 2–4 | **M3** validated HW_FET vs. PWR_FINGER comparison |
| 5 Editing UX + routing | Live checks, pin access, click-and-route, and branch unroute available. Move Routed verification deferred. | 5–7 | CC_ARRAY capacitor routing, LVS debug |
| 6 Constraints, blocks, power signoff | not started | 9–10 | **M4** power signoff |
| 7 Sim env + configs | not started | 5–7 | pre/post-layout in one click, layout-in-the-loop sweeps |
| 8 Ports + tapeout | partly (gf180mcuD for generators, `sdl`, the OTA) | 5–7 | reference designs on gf180mcuD, tapeout targets, parameter translation layer |
| 9 Hierarchy + mixed-signal | not started | 3–4 | **M5** mixed-signal top |
| 10 Docs + distribution | partly (package docs) | 2–3 | **M6** a new user finishes a tutorial |
| R Reference-design layouts | 3 of 7 circuits routed across 4 layouts | 3–4 | every design routed and signed off |

**Total remaining:** about 36–50 effort weeks for one contributor, not counting the backlog. The *Must* items alone
(the core path: Ron validation and kpex in Phase 4, Phase 6 steps 1–3, Phase 7 steps 1–2,
and Track R) come to roughly 14–19 weeks. Everything else is *Should* or *Could* and can be cut in the order of §7.

**Editing workflow implementation order**

1. **Done.** Select the saved room outline, label and members together for native moves.
2. **Initial benchmark and KLayout worker done.** The OTA run met the Tier 0 target. Persistent KLayout and
   Magic matched fresh process reports on the spacing fixture for both PDKs. Live DRC now uses the KLayout
   worker. Expand the Magic rule comparison before choosing its role in live checking.
3. **Sidebar prototype available.** Tools > Layout sidebar has the live toggles, schematic freshness, room
   controls, route actions, and filterable click-to-zoom results. Verify shows PDK deck progress and failure reasons.
4. **Done.** Flight lines use routing access to choose their endpoints and the spanning tree. Preview and
   routing start their search near the displayed points and can land on other metal of the extracted pieces.
5. **Two-leg maze routing and branch unroute available.** The maze workflow finishes at the locked landing.
   New manual and automatic routes carry persistent ownership, and Unroute protects shared trunks.
6. **Deferred editing validation.** Revisit the maze procedure after hands-on feedback. Recheck Move Routed
   on working layouts with owned branches. Exercise successful and blocked moves and Undo, then run DRC and LVS
   on sky130A and gf180mcuD. Record the PDK, device, move offset, and any deck findings.

Whole-net unroute and ECO rip-up remain follow-ups.

The Phase 8 IHP live DRC port uses the timing and deck comparisons from step 2. The power-analysis
milestones remain `ron` validation (Phase 4.1), then PWR_FINGER on gf180mcuD (Phase 8.1).

## 6. Rules for working with upstream projects

- **Findings first, filing later.** Problems found in other projects go into [upstream-findings.md](upstream-findings.md)
  with a repro; filing them (issues or PRs on third-party repositories) is on hold until decided otherwise.
- **Build where the existing tool can't be bent.** `sdl` is the example: a fork of the JKU plugins would have had
  to change their link and device map, so we wrote a small own package and kept the prior art as reference.
- **Keep klayout-magic-pcells' parity guarantee intact.** We depend on it unchanged; our cells place its devices and
  add metal around them, never edit their geometry.
- **Prefer to depend on a tool over copying its code**, and pin versions in CI.
- **Check the licence before copying code.** klayout-magic-pcells, klink, CACE and Undine are Apache-2.0; the JKU
  plugins and OpenLayout are GPL-3; Revolution EDA restricts resale.
- **Re-survey every 3 months.** Check Salt.Mine's "recently added" list and the GitHub `klayout` topic, and re-plan if
  another project closes a gap first.

## 7. If time runs short, cut in this order

1. Phase 8 visual diffs
2. Phase 7 front end (use the CACE GUI directly)
3. Palace C/L (Phase 4.4)
4. Phase 9 floorplanning aids and extra netlist sources
5. Paired/differential routing (route pairs by click, one side at a time)
6. Sense / segmented FET (backlog)
7. Phase 9 pads/ESD (use the PDK IO libraries as they are)
8. Symmetric editing (mirror by hand)

Defer rather than cut: tutorials and distribution (Phase 10) can slip, but at least one end-to-end tutorial must ship
with each milestone.

**Never cut** anything marked *Must*: in particular CI, the shared rule table, click-and-route, Ron validation,
EM/IR and the reference-design suite. The power work is what makes this flow different from the others; the
reference designs are what prove it works as a flow.

## 8. Open items

- OpenOrchestrator's licence is not stated (matters if cross-probing uses it rather than xschem's Tcl server).
- fastdrc and ParamSemi: not evaluated.
- ALIGN's sky130 PDK setup: unchecked.
- Gate-resistance figures from `tools/power/gate_resistance.py` are for an old HW_FET version and need redoing.
- Which HV devices each PDK offers with a usable model and DRC (gf180mcuD 10 V, IHP HV): confirm before Phase 8.
- Whether the PDKs' SPICE models read layout-dependent parameters (SA/SB, SCA) at all; this decides whether LDE
  extraction is worth doing.
- Which mismatch parameters (Pelgrom A_VT, A_β; resistor and cap matching) each PDK publishes.
- Whether LibreLane's macro flow accepts a KLayout-written LEF as-is.
- Whether a LibreLane run with a DEF template keeps pins exactly where they were drawn, and which power arrangement
  works for a small digital box ([DIGITAL_BOX_PLAN.md](DIGITAL_BOX_PLAN.md), open questions).
- How an RTL block is marked in xschem so `sdl` can tell it from a subcircuit. Proposed: `type=primitive`,
  `spice_primitive=true`, and a format line carrying a `verilog_file` property (`spice_ignore` would drop the
  instance's connections, so it is out). Untested on a real symbol, as is whether xschem accepts bus pins
  (`q[3:0]`) on symbols and how its netlister splits them. Today the importer reports such an instance as "no
  device map entry".
- How a digital box's supply pins appear in the schematic: hidden pins through `extra` / `verilog_extra`, or added
  by the tool from the PDK's supply names. The manual does not say that VDD/VSS names are global by themselves.
- How much of the reference-design set already exists as open designs that could be reused rather than redrawn.
- When (and whether) to file the upstream findings.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Magic's device generators or the PDK decks change under us | Terminal finders, maps or LVS settings break | CI pins the image and klayout-magic-pcells; the reference designs catch it on an upgrade, as the 2026.08 → 2026.11 move did |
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
- **Upstream:** the findings in [upstream-findings.md](upstream-findings.md) reproducible and, once filing is on, filed.
