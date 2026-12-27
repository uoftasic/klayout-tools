# PWR_FINGER: the metallised multi-finger power FET

`sky130_tools/PWR_FINGER` (sky130A) and `gf180mcu_tools/PWR_FINGER` (gf180mcuD, below) are Magic's own multi-finger transistor with the metal a power device needs:

- every source/drain strip gets a met1 widened for via1, a via1 row and a met2 finger over it;
- source fingers run up to a source bus above the device, drain fingers down to a drain bus below, on met2 or
  met2 + met3 (a via2 array between);
- the gates, joined by Magic's met1 bar, go out across the guard ring to a met1 gate pad on the left;
- the guard ring (Magic's, li) is the body; optionally tied to the source fingers (no B pin then).

Pins are labelled S and D (on the top bus metal), G (met1) and B (li), so both LVS engines see one device of
the full W. It is the pass device of the LDO and the two switches of the buck stage
([designs/README.md](../../designs/README.md)), placed there through `sdl` overrides, and the baseline HW_FET is
compared with ([power-analysis.md](power-analysis.md)).

## Parameters

| Parameter | Meaning |
|---|---|
| device | any sky130A multi-finger device Magic draws (1.8 V incl. lvt/hvt, 5 V, 10.5 V); the 16 V LDMOS is HW_FET's |
| W | total width, um |
| w_finger | finger width, about: the fingers are W / (number of fingers) exactly |
| L | gate length (0: the device's minimum) |
| bus_w | width of the S and D buses |
| bus_metals | `met2`, or `met2,met3` (doubled, with via2) |
| body_to_source | tie the ring to the source fingers where they cross its top side (no B pin) |
| tiles | split the fingers into this many cells sharing tap runners (below); **0 = automatic** |
| rows | cut each finger along its length into this many poly segments of `w_finger`, each with its own gate bar (below) |
| grid_w | width of the met3/met4 grid's stripes over the fingers; 0 = no grid (below) |

The form's result line gives the fingers, the tiles, the area, W per area, and how far the farthest diffusion
is from a tap.

## Tiles: tap runners through a wide device

The guard ring's top and bottom sides run the whole width, so with short fingers every diffusion is within
about half a finger (plus the ring's margin) of a tap: 3 um for 5 um fingers, however many there are. With tall
fingers that no longer holds, and only the ring's left and right sides are near: a wide device with tall fingers
has its middle far from any tap. sky130's latch-up rule (LU.2, the rule table's `lu_max`) wants every diffusion
within 15 um.

`tiles` splits the fingers into that many copies of Magic's cell side by side, each shifted so its ring's left
side lies on the previous one's right side: one vertical tap runner between neighbours, exactly as if separate
devices were placed with their rings overlapping. The buses run across all tiles; the gate strap runs over every
tile's gate bar and across the shared runners (li, so met1 crosses freely) to the one pad. The device stays one
transistor of W for LVS.

| W, finger | tiles | size | farthest diffusion from a tap |
|---|---|---|---|
| 1000 um, 5 um (200 fingers) | 1 (automatic) | 98 x 11 um | 3.0 um |
| 60 um, 5 um | 3 (asked) | 10.4 x 11 um | 1.5 um (3.1 untiled) |
| 3200 um, 40 um (80 fingers) | 1 (asked) | 40.7 x 46 um | 19.7 um: breaks LU.2 |
| 3200 um, 40 um (80 fingers) | 2 (automatic) | 41.9 x 46 um | 10.1 um |

`tiles = 0` takes the fewest tiles that keep every diffusion within `lu_max`: none when the top and bottom
runners are near enough (short fingers), otherwise as many as the finger pitch and the ring's margin need. A
tile holds at most 400 fingers (Magic's cell), so automatic tiling also splits anything larger. The finger count
becomes a multiple of the tile count; W stays exact, so the fingers get narrower. Values whose fingers end up under
the device's minimum width (0.42 um; W 1.26 um in 0.42 um fingers over 2 tiles would give 0.315 um) are refused.
Each tile costs one runner's width (about 1.2 um).

From Python:

```python
from klayout_tools.power import finger
f = finger.build("nfet_01v8", W=3200, w_finger=40.0, l=0.15, tiles=0)
f.tiles, f.nf, f.tap_um          # 2, 80, 10.09
```

## Long fingers: rows and the met3/met4 grid

A switch drawn between two pads, such as the high side between VIN and SW, has its fingers running from one pad
to the other, so the finger length is set by the pad spacing: 50 to 200 um rather than 5. Drawn as one row, such a
finger is poor on both counts:

- **The gate.** Each poly finger is fed from its top end only, about 32 kohm per 100 um, so the gate's R_eq is
  about 1 kohm at W 1000 um.
- **The metal.** At the 0.48 um strip pitch each strip's met2 is 0.26 um wide, about 0.5 ohm per um. Along
  100 um fingers it costs several times the channel resistance.

`rows` stacks that many copies of Magic's cell along the fingers, each ring's bottom side on the previous one's top
side, as `tiles` does sideways. A finger of `rows` x `w_finger` is then cut into poly segments of `w_finger`, each
fed from its own gate bar. A met1 trunk left of the ring joins every bar to the gate pad, and the met2 fingers run
unbroken over the bars and the shared ring sides to the buses. W counts every row: `W = rows x w_finger x
fingers per row`.

`grid_w` adds a met3/met4 grid over the fingers:

- **met3** stripes of `grid_w` run across the fingers, S and D alternating (S next to the S bus). Each joins its own
  net's met2 fingers with via2, and the met2 fingers widen to 0.28 um for it.
- **met4** stripes of `grid_w` run along the fingers, S and D alternating. Each joins its own net's met3 stripes
  with via3, the S stripes running up to the S bus and the D stripes down to the D bus.
- **The buses** are drawn on met2, met3 and met4 with via arrays (`bus_metals` is then ignored), and the pins are
  labelled on met4.

`grid_w` is 0.385 to 3 um: at least a via3 with its enclosure (0.2 + 2 x 0.09 um, plus one grid step for centring;
`finger.grid_w_min`), and not over the 3 um from which metal counts as wide. The stripes keep met3's and met4's wide
spacing, 0.4 um. A device too narrow for two stripes of that minimum a side is refused.

nfet_01v8, L 0.15, W 1000 um, fingers 100 um long:

| Drawn as | R_S / R_D (ohm) | gate R_eq (ohm) | slowest Elmore delay (ps) | area (um²) |
|---|---|---|---|---|
| 1 row of 100 um | 2.17 / 2.06 | 1096 | 2055 | 758 |
| 5 rows of 20 um | 2.49 / 2.37 | 54 | 99 | 794 |
| 5 rows of 20 um, grid 3 um | 0.63 / 0.61 | 54 | 99 | 794 |

The channel is 0.66 ohm at this W. A device this narrow (7 um across) has room for only two met4 stripes, so they
set the rest of R_S and R_D; at W 4000 um (28 um across) a 2 um grid takes R_S + R_D from 1.24 to 0.38 ohm. The
comparison with HW_FET at these lengths is in [power-analysis.md](power-analysis.md#long-fingers-between-two-pads-s-18).
`rows` and `grid_w` are sky130A only.

```python
f = finger.build("nfet_01v8", W=4000, w_finger=20.0, l=0.15, rows=5, grid_w=2.0)
```

## On gf180mcuD

`gf180mcu_tools/PWR_FINGER` draws the same device from `gf180mcu_magic`'s cell: `nfet_03v3`, `pfet_03v3`,
`nfet_05v0` and `pfet_05v0`. The differences from sky130A:

- Magic's gf180 cell has no li. Each gate has its own metal1 pad and its guard ring is metal1, so nothing can leave
  the cell on metal1. The generator takes the cell without its ring, widens each strip's metal1 over a via1 row
  (0.28 um wide: via1 is 0.26 um with 0.01 um at the sides, 0.06 um at the ends), puts a metal2 finger on each
  row, joins the gate pads with a metal1 bar and takes the gate out on metal2 over the ring to a metal1 pad on the
  left.
- The ring is `GUARD_RING`'s: p-tap round an nfet, n-tap and one solid n-well round a pfet, drawn 0.5 um
  outside the device (outside the dualgate of a 5 V device, DV.3). Its metal1 carries the B pin.
- `bus_metals` is `metal2` or `metal2,metal3`. One tile only: with the ring's top and bottom sides every diffusion
  is within a few um of a tap. `body_to_source` ties the ring's top side to the source bus with a via1 and a metal2 jumper
  between two source fingers. `tiles` other than 0 or 1 is refused.
- Magic's strips run 0.245 um past their last contact, which puts a strip's corner 0.21 um from the next gate pad
  at L 0.28 um (M1.2a, 0.23 um). The generator trims each strip to its last contact plus 0.06 um. At some finger
  widths Magic's last contact sits so near the end of the diffusion that even the trimmed strip is too close to a
  pad; that contact is left out and the strip ends where it keeps M1.2a. Where a drain finger's metal2 would come
  within M2.2a of the gate's metal2 jumper, the gate via moves further left.
- Fingers are 0.72 um or wider (`finger_w_min` in the rule table): narrower strips are under the metal1 minimum
  area (M1.3). 0.72 um and every 0.05 um step from 0.75 to 3 um are clean in both DRC decks for all four devices.
- Magic's gf180 generator keeps its cell within the tap distance: when the fingers are taller than 37 um it cuts
  the finger count until the cell is at most 40 um wide ((L + 1) x nf + 1.1 um; the `magic_fet_*` rules). For
  50 um fingers at L 0.28 um that is 30 fingers. Values past that limit are refused with the most it draws, and
  the generator counts the gates Magic drew, so a device it didn't draw in full is never reported.

```python
f = finger.build("pfet_03v3", W=20, w_finger=5.0, l=0.28, pdk="gf180mcuD", bus_metals=("metal2",))
```

`finger.point(..., pdk="gf180mcuD")` gives Ron, Qg, Ron·area and Ron·Qg as on sky130A. The sheet and contact
resistances come from the rule table's `EXTRACT` (metal1-4 0.09 ohm/sq, via1-3 4.5 ohm, contacts 6.3 ohm on n+ and
5.2 on p+). gf180 has no li, so each strip's current enters at metal1 over its contacts. The channel runs at the
device's own supply (3.3 V or 5 V) with the PDK's tt models; `ron_sd` (the diffusion outside the channel) is
sky130A-only. At W 40 um, 5 um fingers, L 0.28 um, metal2+metal3 buses:

| device | Ron (ohm): channel / metal / contacts | Qg (pC) | Ron·Qg (mΩ·nC) | area (um²) | Ron·A (mΩ·mm²) |
|---|---|---|---|---|---|
| nfet_03v3 | 41.4: 40.0 / 1.13 / 0.28 | 0.19 | 7.7 | 129 | 5.3 |
| pfet_03v3 | 113.1: 111.9 / 0.95 / 0.23 | 0.18 | 20.5 | 145 | 16.4 |

The model's gate charge per um (4.7 fC on the 3.3 V devices, 6.6-7.8 on the 5 V ones) is 10-20 % above the
electrical spec's C_ox·L·Vgs, the overlap capacitance.

LVS compares against one device of the full W (`netgen_lvs(..., pdk="gf180mcuD")`); the gf180 netgen setup takes a
bare W or L in metres, so the reference writes them with a `u`.

## Checks

`tests/power/test_finger.py`: DRC-clean in the KLayout deck and Magic, one device of W in KLayout LVS and netgen
(1.8 V, 5 V, pfet with met3 buses, body tied to source), three tiles, automatic tiling of a tall-finger device,
the PCell's errors, and the metal resistance (`finger.ron_metal`). Rows and the grid: three rows of two tiles
under a grid DRC-clean and one device in both LVS engines, the gate's R_eq falling more than tenfold from one row
of 100 um to five of 20 um, and the grid cutting a long finger's metal resistance to under a third.
On gf180mcuD (`TestFingerGf180`): `nfet_03v3`, `pfet_03v3`, `nfet_05v0`, `pfet_05v0` at W 20 um and `nfet_03v3` at
W 40 um with metal2+metal3 buses, and both polarities with the body tied to the source, each DRC-clean in gf180mcu.drc and Magic and matching one device in KLayout LVS
and netgen with no property errors; the PCell and what it refuses; Ron and Ron·Qg from `finger.point`.
