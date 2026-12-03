# Sense FET for PWR_FINGER

Roadmap: **PWR-11**. Status: plan only, written Nov 28, 2026 on the
`sense-fet-plan` branch (kept as the tag `archive/sense-fet-plan`). The unit-string parser and its tests it names
(`power/sense.py`, `tests/power/test_sense.py`) were never committed; nothing of it is in the repository.
Open decisions: section 7.

## 1. Notation

A unit string like `20A:3B:20A:3B:20A`, left to right, `A` = main, `B` = sense, a number repeats, colons separate.

- A **unit** is one drain strip with the two gates either side (one period: gate, drain, gate, source).
- A **slice** is a contiguous run of `B` units; it can be several fingers wide (`3B` = 3 drain strips = 6 fingers).
- Gates and sources are shared by A and B; only the drain net differs. Every finger has the same width
  `W / (2 x units)`, so the sense ratio is exactly `n_A : n_B`.
- Both ends of a slice are source strips, so a slice always has an even number of fingers. An odd count would
  leave a sense drain strip next to a main gate and needs a source-tied dummy gate: out of scope for now.
- `sense.centred` reports whether the A and B centroids both sit at the array centre (put slices at the 1/3
  points, symmetric about the middle).

## 2. Layout in `klayout_tools.power.finger.draw(..., sense=...)`

1. Drain strip *k* in x order takes unit *k*'s label. A strips go to the main D bus as today.
2. B strips run their met2 finger down through a gap in the main D bus (cut by `met2_s_wide` each side) into a
   separate met2 sense bus below it (`SENSE_GAP`), labelled `DS`.
3. A full-width met3 strap with via2 arrays on the met2 segments only re-joins the main D bus; its pin moves to
   met3. No met4 needed.
4. With `sense` set, `w_finger` is derived (`W / fingers`), not requested. Tile count must divide the unit count;
   auto-tiling rounds up to the next divisor. 400-finger-per-tile limit still applies.
5. The sense metal is an isolated island, so `ron_metal` still solves the main device unchanged.

## 3. Kelvin pins

- `DS`: sense drain, driven by the op amp.
- `DK`: Kelvin tap of the main drain taken from a main drain strip next to a slice (its own met2 finger, isolated
  from the bus), so the op amp compares drain voltages at the slice without bus IR drop.
- `SK`: one source Kelvin tap on the source bus at the slice location (sources are shared).
- Open question: whether `DK`/`SK` are needed at all if the main fet's own bus pins are used for the compare.

## 4. PCell and checks

- New `sense` string parameter on `PWR_FINGER`; empty = today's behaviour.
- `check()`: parse errors, finger width below 0.42 um, odd or non-dividing tile counts, a slice too close to the
  array end to fit a via2 segment.
- Info line: W_main, W_sense, ratio, centred or not.

## 5. Verification

- To do: the parser and `tests.power.test_sense` (ratio, centring, tiles); then, in the pinned image: KLayout and Magic DRC clean with sense; LVS against two transistors sharing G, S, B
  with D and DS separate; a check that the main met2 bus is split only at the cuts and rejoined by met3; `ron_metal`
  unchanged for the main device.
- Later: ratio error from metal IR drop using `ron.Mesh` on both nets ([hw-fet-spec.md section 10.3](../archive/hw-fet-spec.md)).

## 6. Docs

[pwr-finger.md](../guide/pwr-finger.md) (parameter, notation, pins), [hw-fet-spec.md](../archive/hw-fet-spec.md) section 10.3, the roadmap.

## 7. Decisions still open

- Single sense device B only, or several (B, C, ...) with separate buses?
- Separate sense drain (current plan) or separate sense source (Kelvin source, as hw-fet-spec.md section 10.3 describes)?
- Keep slices even-only, or add source-tied dummy gates for odd finger counts?
- Do `DK`/`SK` ship in the first version?
- Same feature for the waffle HW_FET, or PWR_FINGER only?
