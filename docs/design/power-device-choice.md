# Per-instance power device choice

Roadmap: **SCH-2** (1–1.5 weeks; sky130A first, then each PDK as PWR-7 and PWR-8 port the devices).
Status: built for sky130A. **Schematic > Device setup… > Device types** chooses standard, finger or waffle per
FET (`schematic.device_setup`, `power.choice` through the `device_kinds` extension); a change is an update
from the schematic that replaces the device where it was, and changing it back puts it where it last was as that
cell (the instance's `DEVICE_HOME` memory). `choice.ron` reports each choice's Ron. Left: Ron in the dialog (a
button: the waffle's first build takes minutes), the analysis tools reading each instance's kind (PWR-3), and
undo: it restores the layout but not the choice stored in the link, so the next update draws the choice again.
Open decision: also read the choice from an xschem instance property at import, so the designer sets it in the
schematic and it survives a re-netlist. Recommended, but not needed for the first version.

Map each schematic FET to PWR_FINGER (finger) or HW_FET (waffle) from the Schematic tab, so one power netlist
can mix the two styles without a file edit.

## How it runs through the flow

- **Choice.** Each FET starts as today's map entry (a Magic MOS). The chooser offers only the kinds the device
  model allows: 1.8 V and 5 V devices take either; 10.5 V takes the finger; the 16 V LDMOS takes the waffle only.
- **Where it is stored.** The overrides already live in the layout's sidecar, and ECO reads them back
  ([schematic.md](../guide/schematic.md#overrides-another-cell-for-one-device)). The new parts are a waffle
  override entry and the chooser that writes it.
- **Parameters.** Finger: as the existing override (W = W·m, w_finger = W/nf). Waffle: one device of W = W·m,
  with nx and ny chosen (P, L and N from the rule table) to get the closest total W. W moves in steps of one row
  or column of gates, so the chooser shows the achieved W, nx, ny and area, and refuses a target it cannot reach
  within tolerance.
- **Body.** The finger follows the netlist: B on S ties the ring to the source fingers, otherwise it gets a B
  pin. The waffle always ties its body to S ([hw-fet.md](../guide/hw-fet.md)), so a waffle on a device whose B
  is another net is refused.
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
  PWR-3 generalises them. With the choice in the flow, a flip reruns Ron·area and Ron·Qg for both kinds on the
  same circuit, which is the [power-analysis.md](../guide/power-analysis.md) comparison done inside the layout.
- **Scope.** sky130A first; the chooser refuses a kind the PDK lacks until PWR-7 and PWR-8 port the devices. The
  W-to-(nx, ny) and finger/waffle parameter maps are the first two adapters of the translation layer
  ([pdk-translation.md](pdk-translation.md)): build them as a small table here and let PDK-2 generalise them. An
  automatic default (for example, finger above a width) is left for later; start with manual choice.

## Exit check

**Met** (`tests/schematic/test_device_choice.py`, `test_device_setup.py`, `test_buck_layout.py`): the dialog's
choice for the buck (high side finger, low side waffle) writes exactly the overrides of the routed reference
layout `designs/buck/layout.py --waffle`, which is DRC-clean in both decks and LVS-matched in both engines;
`choice.ron` gives each switch's Ron (the low side: 0.66 Ω channel only as the standard MOS, 0.98 Ω as a finger,
1.03 Ω as a waffle); finger → waffle → finger → standard restores the original instances and places. Route all
alone does not finish the power stage from an automatic placement (SW and H1 are left as flight lines: the
switches need the reference's scripted routing or the Route tool).

**Width.** A waffle draws whole squares, so its W can miss the schematic's (the buck's 2000 µm high side: about
−1.7 %). KLayout's LVS deck compares MOS W exactly and reports the 999.35 µm waffle against `buck.spice`'s
1000 µm as a mismatch; netgen's sky130 setup accepts it. The dialog shows the drawn W against the schematic's
and asks before applying such a choice; the schematic then needs the drawn W (as `buck_hw.spice` has it).

The plan as written:

On the buck stage (two PWR_FINGER switches today), make one switch a waffle and keep the other a finger. Both
must be DRC-clean in both decks, LVS-matched in both engines, routed from placement with the Route engine, with
Ron reported for each. Flipping the switch back through ECO must restore the original layout. This is also the
HW_FET variant of the buck (REF-1).
