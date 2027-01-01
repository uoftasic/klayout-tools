# The shared rule table (`klayout_tools.pdk`)

Until version 0.9 four modules carried their own copies of the
same design rules: `klayout_tools.power/rules.py` (HW_FET, in nm),
`klayout_tools.gen/rules.py` (GUARD_RING, VIA_STACK), `klayout_tools.matching/rules.py`
(CC_ARRAY spacing and router) and `klayout_tools.verify/pdk.py` (tier-0 width/space).
They now all read one table per PDK:

| File | Content |
|---|---|
| `python/klayout_tools/pdk/sky130A.py` | layers, pin/label layers, metal stack, 129 rules, HW_FET's device list, deck settings |
| `python/klayout_tools/pdk/gf180mcuD.py` | layers, pin/label layers, metal stack, 87 rules, PWR_FINGER's device list (3.3 V and 5 V), poly resistor sheet resistance |
| `python/klayout_tools/pdk/mapped.py` | export to gLayout's `MappedPDK` schema |
| `python/klayout_tools/pdk/probe.py` | rule probes against the PDK's KLayout DRC deck |

The package is KLayout-free (except `probe`), so scripts can import it without KLayout.

## A rule

```python
"met1_s_wide": R(0.28, "m1.3ab", kind="space", on="met1", wide=3.005, note="metal wider than 3 um"),
```

Each entry is a `Rule`: the value in um (um2 for areas), the rule id as the deck or the
foundry manual names it, where the value was read from (`kl` the KLayout deck, `mg`
Magic's tech file, `cif` Magic's generated layers, `tcl` Magic's device generator,
`drm` the foundry manual, `use` a choice made here), and, for rules a probe can check,
the probe kind (`width`, `space`, `enc`, `area`, `exact`) and its layers.
`probe_ids` lists the deck's own name when it differs from the manual's. `wide` on a `_s_wide` rule is the width from
which it counts: 3.005 um on sky130A and 10.005 um on gf180mcuD, where the KLayout decks and Magic both start to
report it, one grid step over the manuals' "wider than 3 um" and "10 um".

```python
import klayout_tools.pdk
t = klayout_tools.pdk.get("sky130A")
t.um("met1_s"), t.nm("met1_s"), t.rule("met1_s").rule   # 0.14, 140, "m1.2"
t.layer("met1"), t.width_space("via")                   # (68, 20), (0.15, 0.17)
```

The four modules keep the dict shapes their code already used: each builds its
dict from the table, picking the keys it needs and mapping its own names (for
example `klayout_tools.gen` calls gf180mcuD's `comp` "tap" and `contact` "licon").
`tests/pdk/test_tables.py` checks that the built dicts equal a snapshot of the
hand-written tables they replaced (`tests/pdk/legacy_tables.json`), so the move
changed no geometry (and no rule hash in the HW_FET cache stamps).

## Rule probes

`python3 -m klayout_tools.pdk.probe <pdk>` draws, for every rule with a probe kind, the
smallest shape the rule allows and the same shape one grid step under the value,
runs the PDK's KLayout deck once on each layout, and reports per rule whether the
deck passed the first and flagged the second under that rule's id. All probes of a
PDK sit in one layout, 40 um apart, so a run takes two deck runs.

Result, Nov 25, 2026 (open_pdks 1689ac3; gf180mcu.drc variant D):

| PDK | Probed | Confirmed |
|---|---|---|
| sky130A | 63 of 107 rules | 63 |
| gf180mcuD | 32 of 40 rules | 32 |

Dec 3, 2026: gf180mcuD probes 35 of 60 rules and confirms all 35, the via array
spacings V1.2b–V3.2b (0.36 um) included. The deck checks Vn.2b only inside an array of
16 or more cuts at least 4 on a side, so their probe is a 4 x 4 array of cuts inside the
metals above and below it (`wide`: cuts on a side), not two lone cuts.

Dec 7, 2026 (open_pdks 1689ac3): gf180mcuD probes 36 of 69 rules and confirms all 36, the
salicide block spacing SB.2 (0.42 um, layer 49/0) included. The high-value resistor rules
(HRES.1, HRES.6, and Magic's 0.7 um from the resistor poly to diffusion) need a resistor
under them and are covered by the CC_ARRAY resistor tests instead.

Dec 26, 2026 (open_pdks 1689ac3): gf180mcuD probes 37 of 83 rules and confirms all 37, M4.2b (0.30 um beside wide
metal4) included. MT.2b (0.60 um beside wide metal5) was measured in Magic only.

The first run confirmed 57 of 63 sky130A rules. The other six had the right value
under a name the deck doesn't use, and their ids were fixed: dnwell width and
spacing are `dnwell.1`/`dnwell.2` in the deck (the old tables cited `dnwell.1` and
`dnwell.3`), licon spacing is `MR_licon.SP.1`, m1.4 is `791_m1.4`, and the deck
reports nsdm/psdm spacing as `nsdm.1`/`psdm.1` where SkyWater's rules say nsd.2/psd.2.
No value had to change.

Not probed: rules that need a device around them (poly end caps, contact-to-gate,
implant enclosures, LDMOS geometry), one-direction enclosures, and Magic-only rules.
Those are covered by the generators' own DRC tests in the KLayout deck **and** Magic.

### Magic

`python3 -m klayout_tools.pdk.probe <pdk> --magic` runs the same two layouts through
Magic's `drc(full)`. Magic names rules its own way (`met1.2` for the deck's `m1.2`,
combined messages like `(via.5a - via.4a)`), so a rule counts as caught when the
fail probe's slot shows a violation that the pass probe's slot does not.
Result, Nov 26, 2026 (pinned in `tests/pdk/test_probes.py`):

| PDK | Probed | Caught by the same Magic rule | Masked | Silent |
|---|---|---|---|---|
| sky130A | 63 | 42 | 3 | 18 |
| gf180mcuD | 36 | 20 | 3 | 13 |

Every caught rule is caught by Magic's rule of the same meaning; no value differs
from the table except one (below).

- **Masked:** the probe drawn at the value already breaks a rule that Magic reports
  under the same message, so going one grid step under adds nothing new. This covers
  sky130 via.4a and via4.4, whose all-round enclosure probes break the
  one-direction rule (via.5a) that Magic folds into the same message, and mcon
  spacing. It also covers gf180 V1.2a–V3.2a: Magic merges close cuts into one contact
  region and regenerates them.
- **Silent:** Magic builds device and contact types from layer combinations. A lone
  implant or marker shape (hvi, hvntm, hvtp, lvtn, npc, nsdm, psdm, rpm, urpm, capm,
  cap2m, dualgate, nplus, pplus, SAB), a bare licon or contact cut, or tap/COMP without an
  implant become no type, or another one, so Magic checks them only inside real
  devices. Those rules are covered by the generators' DRC tests. gf180 V1.2b–V3.2b
  (via array spacing) are silent because `gf180mcuD.tech` has no such rule: Magic reads
  the array as one contact region and generates its own cuts (`squares-grid` 0.26/0.36).
- **gf180 M4.3 is silent for a real reason:** `gf180mcuD.tech` has
  `area allm4,obsm4 144000`, i.e. 0.144 um², where M1.3–M3.3, the KLayout deck and
  the design manual use 0.1444 um². Magic therefore passes a metal4 shape 0.0004 um²
  too small (finding 23).
- Cosmetic: the M3.2b, M4.2b and MT.2b messages print `> %c`, which Magic fills
  with the spacing (0.3 um), so they read "Metal3 > 0.3um spacing to unrelated m3".
  M1.2b and M2.2b spell out "> 10um". The width threshold itself is 10.005 um in all
  five rules.

## Findings for upstream (entries 19-20, 23 of [upstream-findings.md](upstream-findings.md))

- **gf180mcu.drc `M*.2b` misses two wide metals.** The rule is "space to wide metal
  (length and width > 10 um): 0.3 um". The deck flags a narrow wire 0.25 um from a
  10.5 um square, but not two 10.5 um (or 20 um) squares 0.25 um apart:
  `separation(metal_drawn, wide_m)` reports nothing when the neighbour is wide too.
  The probe uses one wide and one narrow shape for this reason.
- **gf180mcuD n-well spacing depends on connectivity.** NW.2a (0.6 um) applies only
  to n-wells on one net; two unconnected n-wells get NW.2b (1.4 um). CC_ARRAY merges
  n-wells closer than 0.6 um, so it never relies on NW.2a between separate wells.
  The table keeps both (`nwell_s`, `nwell_s_diff`), and NW.2b_MV (1.7 um, `nwell_s_diff_mv`) for 5 V/6 V
  n-wells under dualgate; only NW.2b is probed.
- **sky130A deck numbering.** nsdm/psdm spacing is reported as `nsdm.1`/`psdm.1` and
  their widths as `nsdm.2`/`psdm.2`, the reverse of SkyWater's nsd.1 (width) and
  nsd.2 (spacing). This makes deck results hard to match against the manual.

## gLayout export

`klayout_tools.pdk.mapped.glayout(pdk)` returns `{"glayers": ..., "grules": ...}` in
gLayout's `MappedPDK` schema (`grules[a][b]` with `min_width`, `min_separation`,
`min_enclosure`, `width`; values in um). It follows gLayout's sky130 naming, where
the metal names are shifted by one (gLayout's `met1` is li1, `mcon` is licon,
`via1` is mcon), so the dicts can be passed to `MappedPDK` as they are. Its values
agree with gLayout's own sky130 table where both have a rule (li 0.17/0.17, mcon
0.17/0.19, licon enclosures 0.08/0.05/0.06, met1 enclosure of mcon 0.06).

## Adding a PDK

Write `python/klayout_tools/pdk/<pdk>.py` with the same module variables (`NAME`, `GRID`,
`LAYERS`, `PIN`, `LABEL`, `STACK`, `RULES`, `DEVICES`, `RESISTORS` (optional), `MODEL_PREFIX`,
`ALLOWS_45_FET`, `ALLOWS_45_METAL`, `DRC_DECK`, `EM_MA_PER_CUT`), add it to `NAMES`,
give each rule a probe kind where one applies, and run `python3 -m klayout_tools.pdk.probe`
until every rule is confirmed. Then add the PDK to the adapters that should support it.
