# LVS with the PDKs' KLayout decks

Magic extraction + netgen LVS has worked from KLayout since
version 0.6; this note records what it takes to run the PDKs' **own KLayout LVS
decks** on layouts built from this package's PCells, and the helper that does it.

## Result (Nov 25, 2026, KLayout 0.30.14, the PDKs in IIC-OSIC-TOOLS)

| Layout | PDK | Deck | Result |
|---|---|---|---|
| PCell inverter of the case suite (klayout-magic-pcells `tests/cases`, `pcell_inverter`) | sky130A | `sky130.lvs` | match |
| PCell inverter (nfet_03v3 W 1, pfet_03v3 W 2, L 0.28) | gf180mcuD | `gf180mcu.lvs` (variant D) | match |
| CC_ARRAY diff pair `A:4,B:4`, routed, tapless units | sky130A | `sky130.lvs` | match |
| CC_ARRAY separate-source pair, dummies tied to `DUM` | sky130A | `sky130.lvs` | match |
| CC_ARRAY 1:3 pfet mirror, symmetric pattern | sky130A | `sky130.lvs` | match |
| HW_FET 3x3: nfet_01v8, pfet_01v8, nfet_g5v0d10v5; body on S (source taps) and on B; diagonal and staircase runners (Nov 26) | sky130A | `sky130.lvs` | match, against one device of W_total |
| HW_FET 3x3, nfet/pfet_g5v0d16v0 (LDMOS) | sky130A | `sky130.lvs` | no device extracted: the deck has no g5v0d16v0 (finding 24) |
| Routed 5T OTA (`designs/ota5t`) | sky130A, gf180mcuD | both decks | match (`tests/schematic/test_ota_layout.py`) |

Each case also has a negative control that must fail: a doubled pfet W
(sky130A inverter), X-prefixed devices (gf180mcuD inverter, see below) and one A unit
whose gate is moved to `B_G` (diff pair), and a schematic with 10 % less W (HW_FET).
The array and HW_FET cases are the ones netgen matches in
`tests/matching/test_router.py` and `tests/power/test_waffle.py`, so both LVS engines
agree on them. The one exception is the 16 V LDMOS, which only Magic + netgen can
check: Magic extracts it through `extract_ld`.

Not tried yet: gf180mcuD routed arrays (the router is sky130A-only), and the IHP decks.
Those come with the IHP port (PDK-1).

## Settings the decks need

Neither deck works on these schematics with its defaults. All five points are in
`verify.KLAYOUT_LVS`:

1. **sky130A: `convert_subckts=true`.** xschem's sky130 symbols keep the `X` prefix
   in LVS netlists (`XM1 … sky130_fd_pr__nfet_01v8`), because the models are
   subcircuits. The deck turns those into devices only with this flag; without it
   the reference circuit is **empty** and every net mismatches.
2. **sky130A: W and L without units.** xschem writes `w=0.65 l=0.15`, which the
   reader takes as metres unless the netlist sets `.option scale=1e-6` (the
   simulation models set it, LVS netlists don't include them).
   `klayout_lvs` prepends the option in a copy when the schematic has none.
3. **gf180mcuD: `M` elements, units on W/L.** The deck's reader has no `X`-to-device
   conversion. xschem's gf180mcu symbols already write `M1 … nfet_03v3 L=0.28u W=1u`
   through their `lvs_format`; a schematic with `XM1` fails (this is the negative
   control).
4. **Both: `schematic_simplify=true`.** The decks combine parallel devices on the
   extracted side (CC_ARRAY's 8 dummies become one W 41.6 device), but not in the
   schematic unless this is on.
5. **gf180mcuD: `combine=true`.** Without it the gf180 deck keeps one device per
   finger on the layout side, so an nf=2 device never matches its schematic line
   (found on the routed gf180mcuD 5T OTA, which then matches).
6. **gf180mcuD: the metal stack.** The LVS deck has no `variant` switch (only the DRC
   deck has): gf180mcuD's stack is passed as `metal_level=5LM metal_top=11K
   mim_option=B`, or the deck takes a 6-metal stack and looks for the MIM between
   metal5 and metal6.
7. **gf180mcuD: MIM capacitors.** xschem writes them as subcircuits (`XC1 P M
   cap_mim_2f0fF c_width=5e-6 c_length=5e-6 m=1`), which the deck drops without a
   message, and the deck finds a MIM only where the `mim_l_mk` marker (117/10)
   touches its plate, which Magic's cell does not draw. Before this, a MIM was
   checked on neither side and a layout with a disconnected top plate matched. The
   helper writes the lines as C elements with `W`, `L` and `M` (the deck's reader
   computes the plate area and perimeter from them) and compares a copy of the GDS
   with the marker drawn over each plate. `tests/lvs/test_klayout_lvs.py` checks a
   matching size and, as negative controls, another size and an extra capacitor.
8. **sky130A: the element letter.** The deck turns `X` device lines into the element
   their name starts with (`XM1` is the M element `1`), so a transistor named `CP1`
   (`XCP1`, common in charge pumps) was read as a capacitor and the run stopped. The
   copy puts the device's letter in front of such names (`XMCP1`); names are not
   compared.

Plus, for tapless units: the deck names the substrate `sky130_gnd` (sky130A).
When the schematic ties bulks to Magic's `VSUBS` without making it a pin, pass
`substrate="VSUBS"` (the deck's `lvs_sub`).

## Use

```python
from klayout_tools.verify.signoff import klayout_lvs
ok, info = klayout_lvs("cc_dp.gds", "cc_dp", "cc_dp.spice", "work/", pdk="sky130A", substrate="VSUBS")
# info: report (.lvsdb, open it in KLayout's netlist browser), extracted, circuits, log
```

Tests: `python3 -m unittest discover -s tests/lvs -t .` (about 35 s; skips a PDK
whose deck is missing).

The sky130A helper maps xschem MIM and varactor (`cap_var_lvt`, `_hvt`) dimensions to the deck's plate (gate) area and
perimeter for comparison, writing them as C elements, as the deck reads them.
Before the comparison, every transistor whose source, gate and drain are on one net is removed from both netlists, in
KLayout's decks and for netgen, on both PDKs. Such a transistor is off and only loads that net, like a CC_ARRAY's dummy
units ([matched arrays](centroid.md#in-a-schematic-driven-layout-matched-arrays)), so the layout matches a schematic
that doesn't draw them. Calibre's shorted-device filter does the same.

The sky130A helper also accepts `blackboxes=("thermometer",)` to compare an already verified macro by its named
interface pins after full-layout extraction. The Magic and netgen helper `verify.netgen_compare` accepts the same option.
The [reference signoff suite](../../tests/designs/test_hierarchical_signoff.py) checks both paths, including a
changed capacitor dimension and a swapped macro pin connection.

## On demand in KLayout

**klayout-tools > Run LVS (KLayout deck)**, or **Run LVS (KLayout deck)** in the sidebar's Verify folder, checks the active
cell against the schematic it is linked to. It writes a copy of the cell, netlists the linked xschem schematic
(its top subcircuit renamed to the cell's name), passes RTL blocks as black boxes on sky130A, and runs the deck
in a background process, so the layout stays editable. When it finishes:

- the report opens in KLayout's **netlist browser** (with full cross-highlighting) when something doesn't match;
- the sidebar's Issues tab lists every net, device and pin that doesn't match ("LVS · net VINN only in the layout:
  Mismatch"), under the **LVS** filter and in **All**; click a row to zoom to it on the layout;
- the status line says "LVS: match" or how many mismatches there are.

A port of the schematic that the layout does not connect counts as a mismatch ("LVS · pin VOUT only in the schematic:
the port is not connected or not labelled"), in Run LVS and in signoff. KLayout's comparison alone reports a match
there: it drops a net without devices, such as a labelled pin no wire reaches, and leaves the port on the schematic's
side or pairs it with another name (a label inside a matched array, or two swapped labels). Run **Label ports** before
LVS, and Check connectivity when a labelled port is still listed.

The list comes from `klayout_tools.verify.lvs.mismatches` (`tests/lvs`: a 5T OTA against a schematic with a gate moved
and a W changed); the GUI test runs it on the routed OTA, which matches.

**Verify > Sign off (Magic DRC, netgen LVS)** is the second opinion from the menu: Magic's full DRC and netgen's
LVS of the active cell against the same schematic netlist, in a background process
(`klayout_tools.verify.signoff_run`). The cell is written as klayout-magic-pcells writes its Magic jobs (device
cells named `<device>__kmp_<hash>`, so Magic does not take a cell named like a device model for a subcircuit).
When it finishes, a message and the status line say "Sign off: Magic DRC clean, netgen LVS match" or what failed;
the Issues tab lists each Magic DRC rule with its count (under **DRC**) and a netgen mismatch with the path of its
log (under **LVS**). Magic gives counts, not places: use Live DRC or the Magic menu to find a rule's markers. The
files are in `<layout>.kt/signoff/`.

### LVS in Manual mode

1. Open a layout with its sky130A or gf180mcuD technology and select the cell to compare.
2. Check **klayout-tools > Manual mode** and choose **Run LVS against netlist…** from the dropdown or
   Layout sidebar.
3. Pick a SPICE or CDL file with a `.subckt` definition. If the file defines several subcircuits,
   select the reference top. Its name can differ from the layout cell's name.

The deck runs in the background on a copy of the cell. The sidebar's **Issues** tab and KLayout's
netlist browser show the results. For a saved layout, the run files go in `<layout>.kt/lvs_reference/`.
You can run this check on a layout you drew by hand without creating a schematic link.

## Consequences

- The KLayout decks are usable as a **second LVS engine** next to Magic + netgen, and
  their `.lvsdb` opens in KLayout's netlist browser with cross-highlighting, which is
  what the LVS debug aids (VER-3) need.
- Schematic-driven layout produces netlists from xschem, so the import path must
  apply the same per-PDK settings (X conversion, scale) or the decks will report
  empty references.
- The four settings are upstream material: the sky130A deck could default
  `convert_subckts` on, and either deck could read `.option scale` from the models.
  They are listed in [upstream-findings.md](../reference/upstream-findings.md) when drafted (filing is on hold).
