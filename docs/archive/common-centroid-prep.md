# Common-Centroid Pattern Generator for KLayout — Prep

> **Status (Nov 25, 2026):** implemented as `klayout_centroid` / `CC_ARRAY` on the `integration` branch of
> klayout-magic-pcells, covering milestones 1–5 plus a balanced MOS router (milestone 6). Its own doc
> (`docs/centroid.md`) describes the code as it is. These notes are kept as the original design and literature review.

## Goal

Build a KLayout PCell that turns device ratios into a placed common-centroid array of unit cells, with dummies. No open tool does this inside KLayout today. ALIGN and Glayout generate CC layouts only as part of their own flows, and the KLayout plugins out there (JKU Productivity Suite) don't cover matching.

- **In:** device names and unit counts (e.g. A:B = 4:4, or caps 1:2:4:8), pattern style, array shape, dummy ring on/off.
- **Out:** a grid of unit-cell instances (from the existing klayout-magic-pcells devices) where every device has the same centroid, plus a report on how good the pattern is.
- **First target:** a 2-device diff pair / current mirror in sky130. Capacitor DAC arrays come second.

## Prior art

The pmicgen algorithm is the one to borrow. It generates only the pattern, so it can sit in front of our own placer.

| Tool | What it does | Use for us |
| --- | --- | --- |
| [pmicgen/common-centroid-algorithm](https://www.github.com/pmicgen/common-centroid-algorithm) | Python CC pattern generator: a genetic algorithm with swap mutation, plus constructive symmetry and Euclidean-distance algorithms (SMACD 2017) | Reference or port for the pattern core |
| [ALIGN cell generator](https://woset-workshop.github.io/PDFs/2019/a9.pdf) | DRC/LVS-clean primitives in common-centroid and interdigitated styles | Ideas for primitive types and diffusion sharing |
| [Glayout (OpenFASOC)](https://pypi.org/project/glayout/) | gdsfactory generators for sky130/gf180 (diff pair, current mirror), viewed through klive | Check its diff-pair placement before writing ours |
| [KLayout Productivity Suite (JKU)](https://iic-jku.github.io/klayout-productivity-suite/) | Align, move, pin and library-manager plugins | Plugin packaging (salt) conventions |
| [Maji et al., multi-objective CC placement](https://www.arxiv.org/pdf/2407.00817) | Optimizes CC placement with dispersion and routing objectives | Metrics for ranking candidate patterns |

## Literature

The literature supports our plan: build the pattern from symmetric pairs, then swap pairs to raise dispersion. It also points to two changes: score dispersion with spatial correlation coefficients, and test quadratic gradients, because a common centroid cancels only linear ones.

| Paper | Venue | Key idea | Take for us |
| --- | --- | --- | --- |
| [Maji, Park, Hong, Poddar, Pan: Multi-objective CC placement of analog transistors](https://www.arxiv.org/pdf/2407.00817) | arXiv 2024 | Optimizes dispersion, routing complexity, diffusion sharing and LDEs together | Objective list for the optimized mode |
| [AMBEATion: matched structures under linear and non-linear gradients](https://iris.polito.it/retrieve/handle/11583/2999075/934469) | AE 2024 | Simulated annealing with tuned control parameters. Finds the least-bad placement when an exact CC is impossible | Fallback for awkward unit counts |
| [Karmokar et al.: CC placement and routing for binary-weighted and split DACs](https://experts.umn.edu/en/publications/constructive-placement-and-routing-for-common-centroid-capacitor-/) | TCAD 2023 ([DATE 2022 version](https://past.date-conference.com/proceedings-archive/2022/pdf/0504.pdf)) | Fast constructive P&R. Trades via count against dispersion to balance 3 dB speed with INL/DNL | Main reference for the cap-array milestone |
| [Karmokar et al.: CC layout for active and passive devices, a review](https://www.aspdac.com/aspdac2022/taoka/pdf/2B-3.pdf) | ASP-DAC 2022 | Survey of CC methods and FinFET-era issues (via resistance, unidirectional devices) | Start reading here |
| [Sharma et al.: CC layouts, advantages and limitations](https://past.date-conference.com/proceedings-archive/2021/pdf/1829.pdf) | DATE 2021 | Tests the assumptions behind CC against systematic and random variation. Selects the best pattern from a candidate set | Justifies reporting several candidates, not one |
| [Sharma et al.: constructive P&R for FinFET transistor arrays under nonlinear gradients](https://par.nsf.gov/servlets/purl/10540359) | UMN + Intel (ALIGN) | Handles first- and second-order gradients, LDEs, parasitic mismatch and diffusion sharing | Rules for transistor unit cells and routing |
| [Borisov, Langner, Scheible, Prautsch: automatic CC pattern generation](https://ieeexplore.ieee.org/document/7981584) | SMACD 2017 | Constructive near-optimal start, then iterative refinement. Works for transistors, caps, diodes and resistors, with an array-quality evaluation | Code at [pmicgen](https://www.github.com/pmicgen/common-centroid-algorithm). Closest match to our core |
| [Wu, Lin, Li, Ho: parasitic-aware CC FinFET P&R for current-ratio matching](https://scholars.duke.edu/publication/1290472) | TODAES 2016 | Matching-driven placement plus routing for current ratios | Current-mirror ratios beyond 1:1 |
| [Wu, Lin, Li, Ho: CC FinFET placement considering gate misalignment](https://scholars.duke.edu/publication/1290460) | ISPD 2015 | Adds gate-misalignment effects to systematic and random mismatch | Only for FinFET nodes. Low priority for sky130 |
| [Huang, Wey, Chen, Luo: optimal CC unit-capacitor placements for yield](https://ir.lib.nycu.edu.tw/bitstream/11536/23434/1/000329131400007.pdf) | TODAES 2013 | Spatial-correlation model. A higher sum of correlation coefficients gives lower ratio variance and higher yield | Use this as the dispersion score |
| [Lin et al.: mismatch-aware CC placement for arbitrary-ratio cap arrays with dummies](https://katalog.lib.cas.cz/KNAV/EdsRecord/edsair,edsair.doi...........44d5a54b11f04710e5fa5a3c4ab080f4) | 2012 | Simulated annealing with dummy units inserted to keep the array square and compact | Dummy-fill logic for odd shapes |
| [Lin et al.: CC capacitor placement for systematic and random mismatch](https://ieeexplore.ieee.org/document/5981853) | 2011 | Pair-sequence representation, plus perturbations that raise dispersion while keeping the CC | Same idea as our symmetric-pair swaps |
| [Khalil, Dessouky et al.: compensated layout for CC capacitor arrays](https://largo.lip6.fr/pub/reports/2004/ar.khal.iceec04.pdf) | ICEEC 2004 | Unit-cell layout rules for matching, verified on a test chip | Unit-cap cell design |
| [Sayed, Dessouky: CC capacitor arrays with arbitrary ratio](https://past.date-conference.com/proceedings-archive/2002/DATE02/pdffiles/06c_2.pdf) | DATE 2002 | General algorithm for fitting arbitrary ratios into a CC unit array | Base algorithm for ratioed arrays |
| Hastings, *The Art of Analog Layout* ([rules summarized in Berkeley EE240](https://rfic.eecs.berkeley.edu/ee240sp06/pdf/topic17.pdf)) | Prentice Hall 2001 | CC rules: coincidence, symmetry, dispersion, compactness | Checklist for the pattern report |

Changes to the plan:

- Replace the first-pass nearest-neighbour dispersion score with a correlation-coefficient index (Huang/Wey 2013, Lin 2011).
- Add dummy insertion that squares up the array for uneven ratios (Lin 2012).
- Keep the synthetic quadratic-gradient test: CC alone does not cancel it (Sharma 2021, AMBEATion 2024).
- For cap arrays, report via and trunk-wire count next to dispersion (Karmokar 2022/2023).
- Before implementing, read Borisov 2017 and check the pmicgen license.

## Requirements

The generator must reject any pattern whose per-device centroids differ by more than one grid tolerance. Inputs are kept PDK-agnostic so the same core can serve sky130 and gf180.

| Parameter | Type | Example | Notes |
| --- | --- | --- | --- |
| devices | list of (name, units) | A:4, B:4 | Unit counts must allow a shared centroid. An odd count needs a center cell. |
| rows, cols | int or auto | 2 × 4 | Auto picks the most nearly square shape |
| style | enum | ABBA, checkerboard, optimized | Optimized uses the dispersion search |
| unit cell | PCell reference + params | nfet W/L/nf | Comes from klayout-magic-pcells |
| dummies | none, edge columns, full ring | full ring | Dummy gate/net tie selectable |
| pitch | µm (x, y) | auto from cell bbox + spacing | Must meet DRC spacing |
| pattern override | text grid | ABBA / BAAB | For hand-tuned layouts |

Outputs:

- A cell with the unit instances, each tagged with a device property for routing and LVS.
- A pattern report: centroid offset per device (should be 0), dispersion score, and adjacency counts (how often A sits next to B in each direction).

## Pattern algorithms

Start with point-symmetric construction, which guarantees a shared centroid by design. Add search later to improve dispersion.

1. **1D ABBA / interdigitated:** mirror half a row about the center. This works for 2 devices with even counts.
2. **2D cross-coupled quad (AB/BA):** a classic diff pair. Tile it for more units.
3. **Point-symmetric fill:** for each cell (i, j), place the same device at its 180° mirror (R−1−i, C−1−j). Assign devices in pairs and put the odd leftover in the center. Any ratio works if all counts but one are even, so this covers 1:2:4:8 cap arrays.
4. **Optimized:** start from 3 and swap symmetric pairs to raise dispersion (the pmicgen approach). The common centroid survives every swap.

Centroid condition for each device k with unit positions (x, y):

$$
\bar{x}_k = \frac{1}{n_k}\sum_{u \in k} x_u = x_c, \qquad \bar{y}_k = \frac{1}{n_k}\sum_{u \in k} y_u = y_c
$$

Dispersion score (higher means better spread; first pass, to be replaced by the correlation-coefficient index per the Literature section):

$$
D = \sum_k \frac{1}{n_k} \sum_{u \in k} \min_{v \in k, v \ne u} \lVert p_u - p_v \rVert
$$

A linear gradient cancels whenever the centroids coincide. Dispersion and the number of A/B adjacencies decide how well quadratic gradients and edge effects average out.

## Architecture

The pattern core has no KLayout dependency, so it can be unit-tested and reused by Glayout or gdsfactory flows. The PCell is a thin placer on top of it.

```mermaid
flowchart LR
    P["PCell parameters<br/>devices + unit counts<br/>style, rows x cols<br/>dummies, pitch"] --> C["Pattern core<br/>pure Python, testable<br/>build + swap search<br/>returns letter grid"]
    C --> PL["Placer (PCell)<br/>grid to instances<br/>adds dummy ring<br/>tags device nets"]
    PL --> O["Output cell<br/>placed unit array<br/>ready to route<br/>then DRC + LVS"]
    C --> R["Pattern report<br/>centroid offsets<br/>dispersion score"]
    U["Unit-cell PCells<br/>klayout-magic-pcells<br/>nfet / pfet / cap"] --> PL
```

The placer pulls unit cells from the existing klayout-magic-pcells devices. Swapping PDKs only changes the unit cell and the pitch, not the pattern code.

## Routing and dummies

v1 places cells and leaves routing to the user, but it records nets on each instance so a later router can connect them. A good pattern can still be ruined by unbalanced wiring, so the rules below apply from the start.

- **Dummies:** a full ring keeps every active unit in the same surroundings (poly density, STI stress, well proximity). Tie dummy gates to the source or the rail.
- **Diffusion sharing:** in multi-finger rows, adjacent units of different devices can share a source but not a drain. Flag patterns that force a diffusion break.
- **Balanced routing:** each device needs the same number of vias and roughly the same wire length to its units. Use one horizontal track per device per row, with the tracks swapped on alternate rows.
- **Orientation:** every unit has the same orientation (no mirrored drains), so current flows the same way in each.
- **Open question:** whether Magic-extracted parasitics from klayout-magic-pcells are good enough to compare patterns post-layout.

## Verification plan

Every generated array must pass the centroid check in pure Python before any geometry is drawn. Then it must pass DRC and LVS in sky130.

- [ ] Unit tests on the pattern core: centroid offset = 0 for each style across ratios 1:1, 1:2, 1:2:4:8, 3:5 (with a center cell), and 2×2 to 8×8 grids
- [ ] Property test: random swaps in the optimized mode never break the centroid condition
- [ ] Golden patterns: compare against textbook ABBA/BAAB and the AB/BA quad
- [ ] KLayout DRC (sky130 deck) on the placed array, with and without the dummy ring
- [ ] Magic extraction + Netgen LVS on a routed 2-device diff pair
- [x] Gradient sanity check: apply synthetic linear and quadratic gradients across the grid and compare device means

## Milestones and open questions

Milestones, in order:

1. Pattern core in pure Python with the centroid and dispersion reports and unit tests
2. Text-grid preview: print the letter grid in the KLayout macro console
3. PCell wrapper that places klayout-magic-pcells unit cells, with a dummy ring
4. DRC-clean 2-device diff pair in sky130
5. Optimized (swap-search) mode and ratioed cap arrays
6. Optional: a basic balanced-track router, and packaging as a salt package

Open questions:

- [ ] Should the pattern core be a standalone pip package or live inside klayout-magic-pcells?
- [ ] Does Glayout's diff pair already use an AB/BA quad? Check the source before porting anything.
- [ ] What is pmicgen's license? It decides whether we port the code or reimplement it.
- [ ] Is the unit cell one finger or one multi-finger device? This affects diffusion sharing.
- [ ] Are capacitor arrays (MIM / MOM) in scope for v1?

---

## Next steps (added Nov 25, 2026)

The sections above are the original prep notes. CC_ARRAY now covers milestones 1–5 and a balanced MOS router; this
section lists where the matched-structure work goes next. The checklists above are kept as written; the implemented
package's own docs track what passed.

### From one generator to a family

CC_ARRAY's pattern core is general (any device, any ratio), but its router and report are MOS-centred. Treat the
pattern core as the shared engine for a family of matched structures:

| Structure | New work on top of the core | Roadmap |
|---|---|---|
| MOS arrays (diff pair, mirrors) | Diffusion sharing between units; array guard ring | Phase 6 |
| Analog building blocks (ratioed mirror, cascode stack, cross-coupled pair) | Compose CC_ARRAY + router + GUARD_RING; emit constraint entries | Phase 6 |
| Resistor arrays (precision dividers, bandgap ratios) | Series/parallel routing, dummy ends, head-resistance balancing | Backlog |
| Capacitor DACs (binary, split) | Trunk routing, top-plate shielding, via count vs dispersion (Karmokar) | Backlog |
| Custom MOM capacitors as unit cells | A MOM unit-cell generator | Backlog |
| BJT arrays (bandgap Q1:Qn) | Placement only; PDK BJTs as unit cells | Backlog |

### Diffusion sharing

The open question "one finger or one multi-finger device per unit" now has a practical answer: allow both. Shared
diffusion needs the unit cell's S/D on known edges, which the Magic-drawn devices don't expose directly. Options:

1. Draw shared-diffusion rows ourselves from raw layers (as HW_FET does), using the shared rule table.
2. Abut Magic-drawn single-finger units and merge diffusion, then confirm with the parity harness that the merged
   geometry still matches what Magic would draw for a multi-finger device.

Option 2 keeps Magic's geometry guarantee; try it first. Flag patterns where two units would share a drain.

### Better reports

- **Mismatch estimate:** the CC_ARRAY form and CLI accept effective unit area and device-specific pair
  coefficients. They report σ(ΔVth), σ(Δβ/β), or passive ratio σ per pair. [Inputs and model](../guide/centroid.md#local-process-mismatch)
- **Gradient residuals:** the synthetic linear + quadratic gradient test, reported per pattern, so the user sees what
  the common centroid does *not* cancel.
- **Routing balance:** via count and wire length per device after routing (from the router), next to dispersion.
- **Post-layout check:** once kpex is set up, extract the routed array and report the offset from parasitics; the
  open question above (are Magic-extracted parasitics good enough) is answered by comparing Magic and kpex results.

### Layout-dependent effects

Units at the edge of an array see different well proximity (WPE) and STI stress (LOD) even with a dummy ring. If the
PDK models read these parameters (roadmap §8 open item), report each unit's SA/SB and well distance, and let the
optimized mode penalise patterns where one device collects more edge units than another.

### Constraint-file link

The generator already guarantees a common centroid. It should write that promise into the constraint file (matching
group, centroid tolerance, symmetry axis, dummy policy), so the checker in roadmap Phase 6 verifies it after the user
moves or re-routes anything by hand.
