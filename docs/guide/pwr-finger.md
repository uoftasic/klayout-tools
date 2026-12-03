# PWR_FINGER: the metallised multi-finger power FET

`sky130_tools/PWR_FINGER` (sky130A) is Magic's own multi-finger transistor with the metal a power device needs:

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
becomes a multiple of the tile count; W stays exact. Each tile costs one runner's width (about 1.2 um).

From Python:

```python
from klayout_tools.power import finger
f = finger.build("nfet_01v8", W=3200, w_finger=40.0, l=0.15, tiles=0)
f.tiles, f.nf, f.tap_um          # 2, 80, 10.09
```

## Checks

`tests/power/test_finger.py`: DRC-clean in the KLayout deck and Magic, one device of W in KLayout LVS and netgen
(1.8 V, 5 V, pfet with met3 buses, body tied to source), three tiles, automatic tiling of a tall-finger device,
the PCell's errors, and the metal resistance (`finger.ron_metal`).
