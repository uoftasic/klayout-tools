---
name: verify-design
description: Check the klayout-tools reference designs (ota5t, ota5t_cc, ota_miller, bandgap, ldo, buck, buck_hw, buck_ctrl, cdac6, twophase, rtl_box/mixed_top) against KLayout and Magic DRC and KLayout and netgen LVS, and explain any failure. Use after a change to routing, matching, power, schematic import, generators or verify; when a design test, `audit.py --strict` or the signoff CI fails; when a design's GDS or schematic is regenerated; before a release; or when asked whether a design is still clean.
---

# Verify the reference designs

The designs in `designs/` are regression fixtures. **A failure means the code is wrong, not the design**:
never edit a GDS, schematic, netlist or receipt to make a check pass. The one exception is a change meant to
alter a design; then regenerate it from its script (mode C) and say so.

Signoff output is long. Hand the runs and the reading of their output to the `signoff-analyst` agent,
and keep only its summary here.

## Pick the mode

| Situation | Mode |
|---|---|
| Code changed (route, matching, power, schematic, gen, verify, pdk) | A: rebuild from code |
| A GDS or LVS netlist under `designs/` changed, a release, CI `signoff` failed | B: committed receipts |
| A design is meant to change | C: regenerate, then B |

## A. Rebuild from code

A code change only reaches a design when it is rebuilt from its `layout.py`; the committed GDS files are not
touched. These tests rebuild in a temporary folder and sign off there (DRC in both decks, LVS in both engines):

| Changed package | Tests (`scripts/check.sh <suite>` or one module through `in_image.sh`) |
|---|---|
| `route` | `tests.route.test_designs` (every design routed by the engine alone), `tests.route.test_adopt`, `tests.route.test_stubs`, `tests.schematic.test_ota_layout` |
| `schematic` (import, placement, ECO) | `tests.schematic.test_ota_layout`, `test_ldo_layout`, `test_buck_layout`, `test_placement`, `test_eco`, `test_stdcell_signoff` (twophase), `tests.designs.test_hierarchical_signoff` |
| `matching` | the `matching` suite (`test_arrays` builds ota5t_cc's arrays), `tests.designs.test_cdac6` |
| `power` | `tests.schematic.test_ldo_layout`, `test_buck_layout`, `test_device_choice`, the `power` suite |
| `gen`, `pdk` | `tests.schematic.test_ota_layout` (GUARD_RING on gf180mcuD), the `gen` suite, `tests.route.test_designs` |
| `verify` | `tests/verify/run.py` (suite `verify`), `tests.designs.test_receipts`, `test_hierarchical_signoff`, the `lvs` suite |
| `rtl` | the `rtl` suite, `tests.designs.test_hierarchical_signoff` (mixed_top, buck_ctrl) |

When unsure, `grep -rln "designs/<name>\|<name>/layout.py" tests` finds the tests that build a design.
Every design is checked on each PDK it has (`ota5t`, `ldo` and `buck` have gf180mcuD); a change to shared code
is not done until both PDKs pass. Before calling a routing, matching, power or verify change done, also run
`scripts/check.sh full` in the background.

## B. Committed receipts

Each layout has `designs/<design>/<pdk>/<layout>.signoff.json`, written by `klayout_tools.verify.receipt` with the
hashes of the GDS and LVS netlist it checked. `tools/verify/audit.py` drives them:

```sh
scripts/in_image.sh 'python3 tools/verify/audit.py run ota5t/sky130A ldo/gf180mcuD'  # sign off the named ones
scripts/in_image.sh 'python3 tools/verify/audit.py run'                              # all (~30 min, background)
python3 tools/verify/audit.py                                                         # rewrite designs/README.md table
python3 tools/verify/audit.py --strict                                                # every receipt current and passing
python3 tools/verify/audit.py --check                                                 # the table is current
```

Names are `design/pdk` or `layout/pdk` (`buck_hw/sky130A`, `mixed_top/sky130A`, `buck_ctrl/sky130A`). The
`TARGETS` list in `audit.py` is the full set. Commit the refreshed receipts and table with the change that
caused them.

## C. Regenerate a design on purpose

1. Schematic or netlist: edit the device list in `designs/build.py`, then
   `scripts/in_image.sh 'python3 designs/build.py --netlist'`.
2. Layout: `python3 designs/<design>/layout.py <pdk>` (see each script's docstring; `buck/layout.py --waffle`
   for buck_hw, `buck/buck_ctrl.py`, `rtl_box/mixed_top.py`).
3. `python3 tools/route/adopt_designs.py` so the wiring carries Route branch tags again (it checks the
   geometry is unchanged).
4. Mode B for the regenerated layouts, then the table.
5. Pictures if the layout looks different: `tools/screenshots/designs_shots.py`.

The commit says why the design changed.

## Reading failures

From the receipt (`drc.<engine>.rules`, `lvs.<engine>`) or the test's assertion, never a whole log:

- **DRC**: the rule id and count, the location, the layer. Find the rule's value in `klayout_tools.pdk` and the
  code that drew the shape (overlay layer, generator, router step). A violation only in Magic or only in the
  KLayout deck usually means a rule the rule table has wrong or lacks for that PDK: check
  `docs/reference` for a known upstream difference before blaming the drawing.
- **LVS**: the circuit that differs and the nets or devices on each side. Both engines failing points to the
  layout (a short, an open, a missing device). Only one failing points to extraction: device parameters,
  dummies (`ota5t_cc` leaves netgen out for that reason), black boxes (`thermometer`, `pwm_dt`), pin names.
- **`changed since`** in the table: the GDS or netlist changed without a new receipt; run mode B for it.
- **`error`** in a receipt: the run itself failed (tool missing, timeout); environment, not the design.

## Reporting

A table per layout and PDK: DRC KLayout, DRC Magic, LVS KLayout, LVS netgen. Under it, list every skip
and its reason separately (an engine left out in `TARGETS`, a test skipped for a missing tool or PDK). A pass
with skips is not a full pass. Then the failures, each with the likely cause and the file to look at.
