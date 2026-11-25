# Hybrid-Waffle (HW) Power FET — KLayout PCell Spec

> **Status (Nov 25, 2026):** implemented for sky130A as `klayout_power_pcells` / `HW_FET` (v0.7.0) on the
> `integration` branch of klayout-magic-pcells. The implementation goes beyond this spec: 16 V extended-drain (LDMOS)
> devices, `planes` runners, source-square body taps and minimum-pitch handling. Its own docs (`docs/hybrid_waffle.md`,
> `docs/guide-power.md`) describe the code as it is; this spec is kept as the original design.

Target: a KLayout Python PCell `sky130_power.HW_FET` (gf180 later).

**Relation to `klayout-magic-pcells`:** that repo's PCells don't draw geometry themselves. Each one asks Magic's
device generator to draw the device and copies Magic's GDS, so the repo has **no Python layer map or rule tables**
to reuse. The HW FET has no Magic generator, so it is drawn in Python from raw layers, using a per-PDK rule table and
the values in §7 below. Reuse the repo's packaging conventions (Salt package, library registration, CLI,
parity-style harness and CI) so the HW FET can ship in the same package or a sibling one. Its existing via/contact
and guard-ring PCells are useful references for checking the cut arrays and the tap ring this generator draws.

Reference: Yoo, Chang, Trescases, Ng, *"High Performance Low-Voltage Power MOSFETs with Hybrid Waffle Layout
Structure in a 0.25 µm Standard CMOS Process"*, ISPSD 2008, Fig. 3(a).

---

## 1. The idea in one paragraph

A normal multi-finger FET uses **long thin S/D stripes** between parallel gate lines. That means narrow contacts and
narrow metal. The HW FET uses **square S/D "fingers"** instead. The S/D regions are squares in a **checkerboard**
(S, D, S, D…). A **poly grid** runs between them, so **every edge shared by two neighbouring squares is one straight
gate segment, with S on one side and D on the other**. Because each S/D region is a fat square, it can hold a big
contact array and a big via stack straight up to thick metal. S squares lie on one set of 45° diagonals and D squares
on the alternate set, so **diagonal metal stripes** on the upper metals connect all S squares together and all D
squares together.

## 2. What went wrong last time (do NOT do these)

- **Do not instantiate PDK FET PCells** (`sky130_fd_pr__nfet_01v8`, etc.), and do not use an `nf` parameter. The
  device is drawn from raw layers. There is **exactly one gate segment per shared square edge**, never 2 or 3 gates
  per edge.
- Do not put a separate little transistor *between* squares. The squares **are** the S/D diffusion. The gate is
  simply the poly line lying on the boundary between two squares.
- Do not give S and D squares different contact/via structures. Every square, S or D, gets the identical stack.
  Only the diagonal runner layer above decides which net a square belongs to.
- Do not let poly cross or turn on top of diffusion (see §4: notches).

## 3. Top view (3×3 example)

```
 legend:  S/D = square diffusion region (full licon array + via stack in centre)
          ║ ═ = gate segment (poly over diff) = one straight transistor
          X   = poly-grid intersection, sitting in a NOTCH cut out of diff (on STI)
                -> poly licon + li1 + mcon here to strap gate to the met1 gate mesh
          ### = poly frame on STI around the whole array (gate bus)

   ###########################################
   #                                         #
   #   +-----------+-----------+-----------+ #
   #   |           ║           ║           | #
   #   |     D     ║     S     ║     D     | #     row j=2
   #   |           ║           ║           | #
   #   +=====X=====+=====X=====+=====X     | #  <- horizontal poly line y = 2P
   #   |           ║           ║           | #     (notches at every X)
   #   |     S     ║     D     ║     S     | #     row j=1
   #   |           ║           ║           | #
   #   +=====X=====+=====X=====+=====X     | #  <- y = P
   #   |           ║           ║           | #
   #   |     D     ║     S     ║     D     | #     row j=0
   #   |           ║           ║           | #
   #   +-----------+-----------+-----------+ #
   #               ^ x = P     ^ x = 2P      #
   ###########################################
```
(The ASCII is only schematic. The exact geometry is in §5.)

The diagonal runners (met3/met4) go at 45°, "/" direction. Each S stripe connects the S squares on one diagonal,
and each D stripe connects the D squares on the next diagonal.

## 4. The critical sky130 constraint: notches at every poly crossing

sky130 forbids poly 90° turns/crossings on diffusion (**poly.11**). A plain waffle, with a continuous diff and a poly
mesh on top, therefore **fails DRC**. It also extracts badly, because it produces cross-shaped gates and corner
devices.

**Fix (this is the "hybrid" part):** the diffusion is one rectangle, **minus a square notch of side `N` centred on
every interior poly intersection**. Then:

- every gate (poly ∩ diff) is a **plain rectangle** `L × W_seg`;
- all poly crossings sit on STI, which also gives free space for **poly contacts to strap the gate** in-array;
- LVS extracts N_gates ordinary straight devices of the same type. All of them are in parallel, so netgen merges them.

Minimum notch size:
- without in-array gate contacts: `N ≥ L + 2·poly.4 (0.075)`
- with in-array gate contacts (default): `N ≥ licon(0.17) + 2·licon.14 (0.19) = 0.55`. Also check the npc
  enclosure and the li1 spacing rules. Compute it from the rule table and round it **up** to the 5 nm grid.

## 5. Exact geometry (all coordinates in µm, snapped to 0.005)

Parameters: `nx, ny` (squares), `P` (square pitch), `L` (gate length), `N` (notch side).

- Square `(i, j)`, with `i ∈ [0,nx)` and `j ∈ [0,ny)`, has centre `((i+½)P, (j+½)P)`.
- **Net assignment:** `(i + j) even → S`, `odd → D`. Square (0,0) is S.
- **Interior poly lines:** vertical at `x = kP` for `k = 1…nx−1`, and horizontal at `y = lP` for `l = 1…ny−1`, each
  of width `L`. Every line extends past the diff edge to the frame, with `poly.8 ≥ 0.13` overshoot.
- **Diff:** the rectangle `[L/2, nx·P − L/2] × [L/2, ny·P − L/2]`, minus the notch squares `N×N` centred at
  `(kP, lP)` for all interior `k, l`. With this, the outer squares have the same diff size as the inner ones.
- **Poly frame:** a ring on STI around the diff. Its inner edge is ≥ 0.13 from the diff, so the interior lines join
  it. Its width is a parameter, default ≥ licon-pad size, so the frame can hold a row of gate contacts.
- **Gate segments**, which the generator must compute and report:
  - between two interior intersections: `W_seg = P − N`
  - between an intersection and the diff edge: `W_seg = P − N/2 − L/2`
  - for nx = 1 or ny = 1, handle the case with no intersections.
  - Total number of gates = `(nx−1)·ny + nx·(ny−1)`. Each gate has S on one side and D on the other. **Assert
    this.**
- **Total W** = sum of all `W_seg`. Print `n_gates, W_total, active area, W/area` in the cell's display text or a
  label.

### 5.1 Per-square stack (identical for S and D)

From the bottom up, all as KLayout `Region` ops:

| Layer | Shape |
|---|---|
| licon (diff) | array filling the square's diff, kept ≥ `licon.11` (0.055) from each gate edge, diff enclosure 0.04/0.06 |
| li1 | square pad covering the licons, ≥ 0.17 from the gate-strap li1 pads in the notches |
| mcon | array filling li1 |
| met1 | square island, ≥ 0.14 from the met1 gate-mesh lines |
| via | array filling met1 ∩ met2 |
| met2 | square island (same footprint as met1) |
| via2 / via3 | array **only inside the square ∩ its own diagonal stripe** (see 5.3), with proper enclosures |

Write one helper, `fill_cuts(region, cut, space, encl_lower, encl_upper) -> Region`. It shrinks the region by the
enclosure, places a centred grid of cuts, and keeps only the cuts fully inside. Use it for every cut layer.

### 5.2 Gate strapping (default `gate_strap = "met1_mesh"`)

- At every notch: a poly pad + poly licon (npc around it) + li1 pad + mcon.
- met1 lines run along every poly line (width ≥ 0.14, centred on the poly) and form a mesh that ties all the notch
  contacts together and to a met1 ring over the poly frame.
- Option `gate_strap = "frame_only"`: no in-array contacts, so `N` can shrink to `L + 0.15`. Warn that poly is
  about 48 Ω/sq, so a big array then has a high distributed gate resistance.
- The paper used a dedicated metal for the gate mesh. Keeping met1 for the gate and met3+ for S/D matches that intent.

### 5.3 Diagonal S/D runners

- Runner layers are a parameter. Default: `[met3, met4]`, stacked and identical, with via3 between them.
  `met5` is optional.
- Stripe `d = i − j` runs through the centres of squares `(i, i−d)`. All squares on one stripe have the same
  parity, so they are the same net, and adjacent stripes alternate S/D.
- **Draw the stripe edges as 45° lines `y = x − c` with intercepts `c` on the 5 nm grid.** Then every vertex,
  including the clips against the bounding box, lands on grid. The stripe band uses `c ∈ [cd − Δ/2, cd + Δ/2]`,
  where `cd = d·P`. Its perpendicular width is `Δ/√2`, and the perpendicular gap to the neighbouring stripe is
  `(P − Δ)/√2`. So choose `Δ = P − √2·space_min`, rounded **down** to the grid.
- **Minimum pitch from the runners:** met3/met4 need `w,s ≥ 0.3`, so P ≥ about 0.85, which is loose.
  **met5** needs `w,s ≥ 1.6`, so `P ≥ (1.6 + 1.6)·√2 ≈ 4.53`. The generator must raise a clear error if `P` is too
  small for the selected runner layers.
- The via2/via3 area in each square is the square's met2 island ∩ its own stripe band, after enclosure. That is
  roughly a centred `P/2 × P/2` region (a diamond-ish hexagon). Fill it with `fill_cuts`.
- If 45° edges cause DRC trouble in the deck, add `runner_style = "staircase"` as a fallback, but try 45° first.

### 5.4 Perimeter buses (option `bus = "L_buses" | "none"`)

- Following the paper: an **S bus on the top and right** edges, and a **D bus on the bottom and left** edges, on
  every runner layer.
- S stripes extend to the top/right bus and stop ≥ the spacing short of the bottom/left D bus. D stripes do the
  reverse.
- The two L-shaped buses must have a gap at the top-left and bottom-right corners.
- With `bus = "none"`, each stripe end gets a pin, for custom top-level routing.

### 5.5 Implants, well, body

- nfet: nsdm encloses diff by 0.125. Use a ptap guard ring (psdm) with li1+met1 and the label `B`.
- pfet: psdm, an nwell enclosing p-diff by 0.18, and an ntap ring (nsdm) inside the nwell.
- 5 V devices (`g5v0d10v5`) add `hvi` and use different L/spacing rules. Put them in the same rule table, keyed by
  device type.
- Pins/labels: `G` on the met1 ring, `S`/`D` on the buses (top runner layer), `B` on the tap ring. Use the PDK's
  pin and label datatypes. Unlike the Magic-drawn sky130A devices, which carry labels only, this generator must
  draw **pin shapes** too, so the connectivity plugins in the roadmap's Phase 3 can find its terminals.

## 6. PCell parameters

| name | default | notes |
|---|---|---|
| `device` | `nfet_01v8` | also `pfet_01v8`, `*_lvt`, `g5v0d10v5` variants |
| `nx`, `ny` | 10, 10 | squares per side |
| `P` | 4.0 | square pitch; error if below the computed minimum |
| `L` | device min | gate length |
| `N` | `auto` | notch side; auto = computed minimum |
| `gate_strap` | `met1_mesh` | or `frame_only` |
| `runners` | `met3,met4` | stacked diagonal layers |
| `runner_style` | `diag45` | or `staircase` |
| `bus` | `L_buses` | or `none` |
| `bus_w` | auto | bus width |
| `guard_ring` | True | |

All design rules go in a **per-PDK dict** (sky130 now, gf180 later). No magic numbers in the drawing code.

## 7. sky130 rule values to start from

These are from memory. **Verify every value against the PDK DRC deck before trusting it.**

| rule | value |
|---|---|
| grid | 0.005 |
| diff width / space | 0.15 / 0.27 |
| poly width / space | 0.15 / 0.21 |
| poly.4 poly–diff space | 0.075 |
| poly.7 diff past gate | 0.25 |
| poly.8 poly past diff | 0.13 |
| poly.11 | no 90° poly turns on diff |
| licon size / space | 0.17 / 0.17 |
| licon diff enclosure | 0.04, 0.06 on one axis |
| licon poly enclosure | 0.05, 0.08 on one axis |
| licon.11 licon–gate | 0.055 |
| licon.14 poly-licon–diff | 0.19 |
| npc encloses poly licon | 0.10 |
| li1 width / space | 0.17 / 0.17 |
| mcon size / space | 0.17 / 0.19 |
| met1 mcon enclosure | 0.03, 0.06 on one axis |
| met1 width / space | 0.14 / 0.14 |
| via size / space | 0.15 / 0.17 |
| via enclosure, met1 and met2 | 0.055, 0.085 on one axis |
| met2 width / space | 0.14 / 0.14 |
| via2 size / space | 0.20 / 0.20 |
| via2 enclosure | met2 0.04/0.085, met3 0.065 |
| met3 width / space | 0.30 / 0.30 |
| via3 size / space | 0.20 / 0.20 |
| via3 enclosure | met3 0.06/0.09, met4 0.065 |
| met4 width / space | 0.30 / 0.30 |
| via4 size / space | 0.80 / 0.80 |
| via4 enclosure | met4 0.19, met5 0.31 |
| met5 width / space | 1.60 / 1.60 |
| nsdm/psdm encloses diff | 0.125 |
| nwell encloses p-diff | 0.18 |

GDS layers (sky130):

| layer | GDS |
|---|---|
| nwell | 64/20 |
| diff | 65/20 |
| tap | 65/44 |
| poly | 66/20 |
| licon1 | 66/44 |
| npc | 95/20 |
| nsdm | 93/44 |
| psdm | 94/20 |
| hvi | 75/20 |
| li1 | 67/20 |
| mcon | 67/44 |
| met1 | 68/20 |
| via | 68/44 |
| met2 | 69/20 |
| via2 | 69/44 |
| met3 | 70/20 |
| via3 | 70/44 |
| met4 | 71/20 |
| via4 | 71/44 |
| met5 | 72/20 |

Pins use datatype 16 and labels datatype 5 on the metal layers. A cross-check for the cut and enclosure values: the
klayout-magic-pcells via PCells (`mcon`, `via1`–`via4`) draw Magic's own cut arrays, so a small via of each type
placed next to the HW FET's cuts shows whether the rule dict agrees with Magic.

## 8. Build order (screenshot and DRC after each step; don't do it all in one go)

1. **Diff + poly only**: checkerboard, poly grid, notches, frame. Verify:
   - the gate count is `(nx−1)ny + nx(ny−1)`;
   - every `poly AND diff` polygon is a rectangle `L` wide;
   - no poly crossing touches diff.

   Run DRC.
2. **Implants, licon, li1, mcon, met1 islands.** Run DRC.
3. **Gate strap**: notch poly contacts and the met1 mesh and ring. Run DRC.
4. **via + met2 islands, then the diagonal runners and via2/via3.** Run DRC. Check visually that each stripe
   connects only same-parity squares.
5. **Buses, guard ring, pins.** Run DRC.
6. **LVS**: extract with Magic (`ext2spice`) or KLayout LVS. Compare against a schematic with one
   `sky130_fd_pr__nfet_01v8` of `W = W_total`, `L = L`, or with `m`/`nf` matching the gate count. Expect netgen to
   parallel-merge the devices. Every extracted device must have its S and D on different nets.

Verification commands (inside IIC-OSIC-TOOLS): generate the GDS in batch mode (`klayout -b -r gen.py`), then run
the sky130 KLayout DRC deck from `$PDK_ROOT/sky130A/libs.tech/klayout/drc/`, and cross-check with Magic DRC.
klayout-magic-pcells' harness already runs both decks (`tests/parity/drc.py`, `mdrc.tcl`); reuse that code instead of
writing new runners. Fix the code, not the rule values, unless the deck disagrees with §7.

## 9. Self-checks to build into the generator

- `assert` that every gate rectangle has one S-parity square and one D-parity square as neighbours.
- `assert` that no cut shape falls outside its enclosures (use Region `inside`/`outside` checks).
- `assert` that S and D runner regions on the same layer do not touch (`(S & D).is_empty()`, and the spacing check
  `S.separation_check(D, space)` is empty).
- Print a summary: `nx×ny`, `P`, `L`, `N`, `n_gates`, `W_total`, bounding-box area, `W/area`, and the per-square
  licon count.

---

## 10. Beyond the original spec (added Nov 25, 2026)

Sections 1–9 are the original design and stay as written. This section collects where the idea goes next, now that
the sky130A generator exists and the first analysis results are in (roadmap §0c). Nothing here is implemented yet.

### 10.1 Make the comparison fair first

The ISPSD 2008 claim rests on Ron·area including **metal**, and our current finger baseline counts only its channel.
Before any further HW_FET work, define the baseline precisely:

| Quantity | HW_FET | Finger baseline (`PWR_FINGER`) |
|---|---|---|
| Channel W, L | as drawn | same total W, same L |
| Metal stack | li1–met2 islands, met3/met4(/met5) runners | same layers, stripes over S/D, same top-metal width rules |
| Buses | L-buses | same bus style, same bus width |
| Gate access | met1 mesh + frame | poly fingers strapped both ends on met1 |
| Area counted | bounding box incl. guard ring | same |
| Ron extracted | `ron.Mesh`, same mesh size | same |

Then sweep total W (or target Ron) rather than nx × ny, so both devices are compared at the same current rating.
Report Ron·area, Ron·Qg, Qg·Rg (switching speed) and a current-density margin. If the finger device wins everywhere
on sky130A, say so in the docs and move the HW_FET effort to the 45° variant below.

### 10.2 Other PDKs and the rotated waffle

- **gf180mcuD:** port by adding rule-table entries (3.3 V, 5/6 V and, if usable, 10 V LDMOS devices). Its thicker
  top metals change the minimum pitch from the runners; recompute §5.3's bound from the table.
- **IHP SG13G2 / SG13CMOS5L:** same approach; check the thick TopMetal layers as runners.
- **Rotated waffle (45° gates):** sky130A forbids it, gf180mcu and IHP allow it. Rotating the checkerboard 45° lets
  the S/D runners run at 0°/90°, which removes the 45° metal and may relax the minimum pitch. Spec it as a new
  `topology = "rotated"` option: squares become diamonds on the 5 nm grid, gate segments become 45° rectangles, and
  notches sit where the diagonal poly lines cross. Check first that each deck's 45° rules and the LVS extractors
  handle 45° gates.

### 10.3 Sense FET (backlog)

A 1:N sense device carved out of the array: one or more squares (or a stripe) get their own source net, brought out
on a Kelvin connection that doesn't share the main source bus. Parameters: ratio N, sense location (centre, corner,
distributed in a CC pattern), Kelvin-source pin. Report the expected ratio error from metal IR drop using `ron.Mesh`
on both source nets. The same idea applies to `PWR_FINGER`.

### 10.4 Segmented FET (backlog)

Split the gate mesh into K segments with separate gate pins, for staged turn-on (EMI, dI/dt control) or efficiency
at light load (only part of the device switched). Parameters: K, segment shape (rows, quadrants), shared or separate
drivers. The `gate` model then exports K gate networks. Applies to `PWR_FINGER` as well.

### 10.5 Things the generator could report

- Latch-up distance (exists), plus the worst-case distance from any S/D square to a body tap.
- Current-density margin per layer for a given drain current, once per-cut EM limits are entered.
- Gate RC and a recommended driver strength, from the `gate` model.
- A thermal hot-spot estimate, once the Elmer thermal path exists (roadmap backlog).

### 10.6 Integration with the rest of the flow

- Pin shapes on G, S, D, B (already drawn) must match what the chosen SDL plugin expects, so HW_FET imports from a
  schematic like any other device (roadmap Phase 3).
- The device should emit constraint-file entries (net classes for S/D with current and voltage), so EM/IR and
  voltage-aware spacing pick it up without manual setup (roadmap Phase 6).
- The power-stage reference design (roadmap §1i) uses HW_FET and `PWR_FINGER` side by side as its high-side and
  low-side switches, so the comparison ends in efficiency numbers, not only figures of merit.
