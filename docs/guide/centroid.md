# CC_ARRAY: common-centroid matched arrays

`python/klayout_tools/matching` turns device unit counts into a common-centroid
array of unit cells, with dummies. The unit cells come from the `*_magic`
libraries of klayout-magic-pcells. Its original design notes and literature review are in
[common-centroid-prep.md](../archive/common-centroid-prep.md); open work is MAT-2, MAT-3 and MAT-8 in the
[roadmap](../ROADMAP.md).

![A:8,B:8 optimized, nfet units with guard rings, dummy ring](../img/cc_array.png)

## In KLayout

The Salt package registers a library named `centroid` with one PCell,
`CC_ARRAY` (autorun macro `pymacros/klayout_tools.lym`). Place it from
the library browser and set:

| Parameter | Meaning |
|---|---|
| Unit cell | a dropdown of every device in the registered `*_magic` libraries, grouped MOS, MIM cap, varactor, resistor, diode, fixed cell (box-paint generators such as vias are left out); with more than one PDK registered, each entry starts with its PDK |
| Unit parameters | `w=1 l=0.5 nf=2 guard=1`: any parameters of that PCell, typed after its declaration. Picking a unit fills in its size parameters (w, l, nf, nx, ny, guard) unless you have typed your own that fit the new unit. For MOS the offer is at least w=1, l=0.5, nf=2, because Magic's minimum-size defaults break m1.6 on their own |
| Devices | `A:4,B:4`, or a bare ratio `1:2:4:8` (named A, B, C, ...). Names are one letter or digit |
| Pattern style | `interdigitated`, `checkerboard`, `symmetric`, `optimized` (default) |
| Rows, Columns | 0 = automatic (fewest dummies traded against a square footprint in um) |
| Pattern override | a hand-written grid such as `ABBA/BAAB` (`.` = dummy); refused unless it is common-centroid |
| Dummies | full ring, left/right columns, or none |
| Gap x, Gap y | space between unit bounding boxes; 0 = the DRC minimum for the PDK (sky130A only so far) |
| Seed | for the optimized style |
| Labels | on by default: each unit gets a text with its device name (`A`, `B`, ..., `dummy`) at its centre |
| Mismatch inputs | optional effective unit area and pair coefficients, for example `area=1 avt=3 abeta=1` |

Drag **CC_ARRAY** from the `sky130_tools` or `gf180mcu_tools` library in the Libraries panel into the layout; it
draws the PDK's default unit (24 units with dummies). Select it and press **Q** to edit its parameters.

![The Unit cell dropdown](../img/cc-unit-dropdown.png)

The read-only **Pattern** and **Report** fields show the letter grid and one
summary line. **Report** also shows setup errors such as an unavailable unit
library, invalid unit parameters, or missing explicit gaps. Values that can't
be drawn put an error icon on the affected parameter, and the cell shows a
1 x 1 um box with a `CC_ERROR` text on 255/0, its reason wrapped at 60 characters a line so
it reads in the view.

The labels are texts on the overlay layer `255/30`, on every PDK (one without a rule table too), never
on a layer that extraction reads: a text `A` on li or met1 would become a net name and join every A unit
into one net. No deck or extraction reads 255/30. The extraction test runs with labels on and still finds
no shared nets. To see the labels in KLayout, make 255/30 visible. **Save tapeout GDS…** leaves the label texts out of the copy you hand off
([schematic.md](schematic.md#overlays-and-the-tapeout-gds)).

Each instance also carries property 1, `device=<name>;row=<i>;col=<j>`
(`device=dummy` for dummies). GDS keeps it as a PROPATTR, so that a later
router or LVS step can use it. Row 0 is the top row.

## In a schematic-driven layout (matched arrays)

After **Import schematic**, every transistor is its own PCell. **Make matched array from selection**
(klayout-tools > More tools > Matched arrays, or the sidebar) replaces two or more selected transistors (a
differential pair, a mirror) by one routed CC_ARRAY. Each device becomes one letter of the array (A, B, ...).
**Make matched arrays from constraints** does it for every `common_centroid` group of the schematic's
[constraint file](constraints.md) that isn't an array yet. A dialog first shows what each array will be: units,
pattern and pins. Each make is one undo step.

![Make matched array: the proposal for the 5T OTA's input pair](../img/designs/arrays-dialog.png)

The matched 5T OTA in [designs/README.md](../../designs/README.md#5t-ota-with-matched-arrays-ota5t_cc) walks
through it with pictures.

What gets drawn (`matching.arrays.propose`):
- **Unit size.** Every device's total width is a whole number of units. The tool picks the fewest units with at
  least two per device whose fingers are wide enough for the array's routing tracks. For example, two W 4 devices
  become `A:2,B:2` units of W 2.
- **Pattern and dummies.** The pattern is optimized, with a ring of dummy units.
- **Sources and dummies.** If the devices share a source, it is one pin `S` and the dummies are tied to it.
  Otherwise each device gets its own `<letter>_S` pin, and the dummies get pin `DUM` on the body net.
- **Trunks.** The met3 trunks run over the units, so the array takes no area beyond them; left of the array
  when it is too narrow for one trunk per net.
- **Guard ring.** An array guard ring (pin `B`) ties the body.
- **Placement.** The array goes where the devices were, or below the cell's contents if it would overlap them.

The devices must be the same device type, length and body net. Arrays are routed on sky130A only.

A device the schematic multiplies (`m=2`) is placed by the import as copies, `XM1#1` and `XM1#2`. Selecting
any copy, or naming the device in the constraint file, puts the whole device in the array as one letter. Its
width is all the copies together, so an `m=2` W 2 device matches an `nf=2` W 4 one. Make replaces every copy
and Split puts them all back. An update that changes `m` reports the array as changed size.

The link keeps the schematic's devices and adds the array as an instance of its own, kind `array`. Its pins
are the array's labels on the members' nets: `A_D`, `A_G`, `S`, `B`. The connectivity check, Route all, Move
with routing and the [constraint checker](constraints.md#the-checker-mat-2) take it as one device. The checker
measures each member from its own letter's units, so a common-centroid group made as an array passes.
KLayout LVS leaves out the dummies, because their source, gate and drain are on one net
([lvs.md](lvs.md)), so the layout matches a schematic without them.

- **Split matched array** puts the devices back as their own PCells where the array was, every copy of a
  multiplied one.
- **Q** on the array edits how it looks: pattern, unit fingers, gaps. Changing what sets its pins (`devices`,
  `source`, `dummy_tie`, `array_ring`, `route`) is reported as a parameter difference against the link. Split
  and make it again instead.
- **Update from schematic** keeps the arrays, with their pins on the new net names. It reports an array whose
  device changed size or left the schematic, so you can split it and make it again.

The reference design `designs/ota5t_cc` is the 5T OTA built this way: import, arrays from its constraint file,
placement, Route all. It is clean in KLayout DRC, Magic DRC and KLayout LVS (`tests/matching/test_arrays.py`;
the GUI steps are in `tests/gui/test_arrays_gui.py`).

## From the command line

```
cd python
python3 -m klayout_tools.matching A:4,B:4 --style optimized      # grid + full report
python3 -m klayout_tools.matching 1:2:4:8:16 --compare           # one line per style
python3 -m klayout_tools.matching A:2,B:2 --override ABBA/BAAB   # check a hand-made grid
python3 -m klayout_tools.matching A:4,B:4 --variation 'area=1 avt=3 abeta=1'
```

The pattern core (`pattern.py`, `metrics.py`) does not import KLayout, so
other flows such as gdsfactory or Glayout can use it too.

## How a pattern is built

All the constructions keep every device's centroid exactly at the array
centre. This is checked with exact fractions before anything is drawn.

- **Symmetric pairs.** A cell and its 180 degree mirror always hold the
  same device.
- **Odd counts.** The first device with an odd count takes the centre cell
  (only an odd x odd grid has one). Each further odd device takes a
  *triad*: three cells {a, b, -(a+b)} whose centroid is the centre. Triads
  come in mirrored pairs, so the remaining cells still pair up. This is
  why 3:5 fits on a 3 x 3 grid (`BAB/B.A/ABB`), which pure point symmetry
  cannot do. Two devices with a single unit each are refused, because only
  one unit can sit on the centre.
- **Dummies.** Cells not used by a device are dummies, also placed in
  pairs, on the outermost cells.
- **Styles.**
  - `interdigitated`: raster order, so 1 x 4 gives `ABBA`.
  - `checkerboard`: one colour first, so 2 x 2 gives `AB/BA` and the
    pattern tiles.
  - `symmetric`: radial order, suited to ratioed capacitor arrays.
  - `optimized`: starts from the best of the three constructions above,
    then anneals swaps of symmetric pairs. It is never worse than the
    constructive styles, and every swap keeps the common centroid.

## The report

- **centroid**: each device's centroid offset from the array centre. It is
  0 for every generated pattern.
- **sigma**: the standard deviation of (mean of device k) - (mean of
  device m), in units of one cell's sigma, under a spatially correlated
  random field ρ^distance with ρ = 0.9 per pitch. This is the
  correlation-coefficient index (Huang/Wey 2013, Lin 2011), and it is
  what the optimizer minimizes.
- **dispersion**: the first-pass nearest-same-device score from the prep
  notes.
- **adjacency**: neighbour counts per device pair, left/right and
  above/below.
- **gradient**: the device-mean mismatch under a synthetic gradient. The
  linear term always cancels; the x², y² and x·y terms show what a common
  centroid leaves behind (Sharma 2021).

### Local process mismatch

Enter **Mismatch inputs** in KLayout or pass the same values to `--variation`. The
**Independent local mismatch by pair** field reports one standard deviation per
device pair and supplied quantity. Use the effective matching area of one physical
unit, including its active fingers for a MOS unit when the model calls for total gate
area. Supply the coefficient for that device type and process model.

| Input | Meaning | Units |
|---|---|---|
| `area` | Effective matching area of one unit | µm² |
| `avt` | Threshold-voltage pair coefficient | mV·µm |
| `abeta` | Relative current-factor pair coefficient | %·µm |
| `ar` | Resistance-ratio pair coefficient | %·µm |
| `ac` | Capacitance-ratio pair coefficient | %·µm |

The coefficient `K` follows the pair convention, where the mismatch of two
single units of area `S` is `K / sqrt(S)`. For groups of `nA` and `nB`
equally weighted, independently varying units, the estimate is
`K / sqrt(S) * sqrt((1/nA + 1/nB) / 2)`. Multiply a single-device
coefficient by √2 to convert to this convention. The passive results
approximate small relative ratio errors for equal-weight units in each group.

The tool leaves the estimate blank until you supply coefficients and area.
The numbers in the example are illustrative. Dummies contribute no samples.
The report's correlation score and synthetic gradients describe placement
sensitivity. Global process corners are evaluated in circuit simulation.

## Placement and DRC

- **Same orientation.** Every unit is the same cell in the same
  orientation (R0), so current flows the same way in each.
- **Automatic gap (sky130A).** The gap is the smallest one on the 5 nm
  grid that keeps diffusion, tap, poly, the cuts and the metals of
  neighbouring units at their spacing. It is computed from how far inside
  the unit's bounding box each layer sits; the table is in `rules.py`, built from the shared table `klayout_tools.pdk`.
- **Wells and implants.** Nwell, nsdm, psdm, npc, lvtn, hvtp, hvi and
  hvntm gaps narrower than their spacing are bridged with fill shapes in
  the array cell. Fill never overlaps the opposite implant.
- **gf180mcuD.** It has its own table too. A `gf180mcu_magic` nfet_03v3
  array with guard rings and a dummy ring is clean in `gf180mcu.drc` and
  in Magic. Tapless units break only gf180's tap-distance rule
  DF.13_LV. Magic's nfet_03v3 at w = 2 um breaks M1.3 on its own, so use
  5 um.
- **IHP.** There is no table yet, so give the gaps explicitly.
- **MIM caps and poly resistors.** capm and cap2m keep 0.84 um apart, and a MIM
  cap's bottom-plate metal keeps 1.2 um (capm.2b, cap2m.2b). rpm and urpm are
  merged like implants.

What the tests check (`tests/matching`, sky130A, Magic 8.3 and the PDK's
KLayout deck):

| Array | KLayout DRC | Magic DRC |
|---|---|---|
| nfet, pfet units without guard ring (ring, none) | clean | only LU.2/LU.3 (no tap within 15 um) and nwell.4 (no n-tap in the merged well), because the units have no taps |
| nfet units with guard ring (edge columns, ring, 1:2:4:8) | clean | clean |

With the offered parameters, 2 x 2 arrays with a dummy ring are clean in KLayout's deck for
nfet_01v8_lvt, pfet_01v8, pfet_01v8_hvt, the 5 V nfet and pfet, cap_mim_m3_1 and res_generic_po.
cap_mim_m3_2 (m5.4), res_xhigh_po_0p69 (urpm.1a), res_high_po_0p35 (rpm.1a) and cap_var_lvt (m1.6)
break one rule already as a single unit at those sizes; the array adds nothing.

Magic extraction of a flattened 4 x 6 array with two-finger units finds
48 devices on 72 separate S/D nets, so no unit shorts to another.

The GUI form is checked under Xvfb by `tools/screenshots/cc_shots.sh`. It
opens the form, picks a MIM cap in the dropdown and records the fields, and
it also made the screenshot above.

Run the tests:

```
python3 -m unittest discover -s tests/matching -t .                      # pattern core only without Magic
KMP_PDKS=sky130A KMP_PDK=sky130A python3 -m unittest discover -s tests/matching -t .   # all, about 40 s
```

## Routing

With **Routing** set to "met2 row tracks + met3 trunks", CC_ARRAY also
wires an array of MOS units:

![A:4,B:4 routed, common source, dummies tied to S](../img/cc_routed.png)

- **Row tracks.** Every row gets met2 tracks across its whole width: one
  per D/S net over the band of S/D stripes (sources in the middle, drains
  around them), and one gate track over the top row of gate pads and one
  over the bottom row. A track drops via1, on a met1 landing pad, only on
  its own net's pins. So every unit of a device sees the same track, the
  same vias and the same length of wire.
- **Balance.** Track order is mirrored on alternate rows, and the two
  gate tracks swap.
- **Trunks.** Every net has a vertical met3 trunk left of the array, with
  a via2 to each of its tracks and a met3 pin and label at the top:
  `A_D`, `A_G`, `S`, or with separate sources `A_S`, and `DUM`.
- **Trunks over the units** (`trunks` = "over the units"): the trunks run across the units themselves, from
  the bottom row to the top one, instead of left of the array. The array, and its guard ring, are then no larger
  than the units. Each trunk is the full height of the units, so a router can land on either end, crossing the
  ring on met3. It needs one trunk pitch (0.7 um) per net across the array's width; the error says when it
  doesn't fit. Matched arrays made from a schematic use it when it fits.

  ![The same array with its trunks left of the units (13.8 um wide) and over them (9.95 um)](../img/designs/cc_trunks.png)
- **Trunks beside, ring round the units** (`trunks` = "left of the array, guard ring round the units only"):
  the trunks stay left of the array, but the array guard ring (which this choice needs) goes round the units
  alone, and the trunks go left of it; the row tracks cross the ring on met2. The units then sit in a ring of
  their own, and the trunks can be reached from the left without crossing it on met3. Checked like the others:
  KLayout and Magic DRC clean, netgen LVS matches with `B` as the body pin (n and p units).
- **Dummies.** Each dummy gets a met1 plate over all its pins
  (D = G = S, so it is off), tied to the common source or to `DUM`.
- **Limits.** At most two devices per row share the two gate tracks. The
  S/D band must fit the row's tracks (pitch 0.44 um); if it doesn't, the
  error says how much wider the fingers must be. The router needs the
  unit's S/D and gate contacts on met1, which Magic's MOS devices draw by
  default.

Checked (`tests/matching/test_router.py`): a diff pair (w=1.3, common
source), separate sources with `DUM` (w=2.1, five tracks a row) and a pfet
1:3 mirror. All are clean in the PDK's KLayout deck and match netgen LVS
against `router.reference_spice()`, one device per finger, which netgen
merges. Magic DRC reports only the latch-up rules, because these routed
units have no taps.

**Shared diffusion** (`share` = "sources shared between neighbours in a row", roadmap MAT-2). Neighbouring
units in a row overlap so that each unit's end stripe is its neighbour's: one diffusion, one contact column,
one fewer S/D stripe per unit. The array is narrower (the sky130A diff pair above: 1.58 um a column instead of
the unit's 2.12 um plus the gap), and the shared stripes see the same neighbour on both sides. It needs:
- MOS units with an even number of fingers, so both end stripes are one terminal. They are made the source:
  a MOS is symmetric, so a unit labelled D-S-D is drawn as S-D-S;
- a common source and dummies tied to it (every unit's end is then net `S`);
- units without their own guard ring (`guard=0`); use the array guard ring.
Other cases are refused with the reason. With routing, dummies get a plate that stays clear of their
neighbours' gate pads. Checked like the routed arrays above: n and p units, with the array ring, clean in the
KLayout deck and Magic, netgen LVS matches.

**Array guard ring** (`array_ring`, roadmap MAT-2). `auto` draws one guard ring around the whole array,
routing included, 0.4 um clear of it, with pin `B`:
- a p-tap ring for n-type units, tying their substrate;
- an n-tap ring for p-type units, over an n-well that covers the array, so the units' wells and the ring's
  are one well.

`ptap` and `ntap` force the kind. With the ring, the diff pair and the pfet mirror above are also clean in
Magic, latch-up rules included, and match netgen LVS with `B` as their body pin.

## Routing MIM capacitor arrays (MAT-3)

With **Routing** set to "common bottom plate + met5 top-plate trunks (MIM units)", CC_ARRAY wires an array of
sky130A `cap_mim_m3_1` units (`matching/cap_router.py`):

- **Common bottom plate.** One met3 sheet under the whole array joins every unit's bottom plate: pin `BOT`.
- **Top-plate trunks.** Left of each column, in the channel between it and the one before, a vertical met5
  trunk for each device with units in that column. Each top plate reaches its device's trunk on a met4 tab,
  with via4 cuts on the tab: not on the plate, where Magic refuses via4 stacked on the unit's via3 across cells.
  The trunks stay wholly off the top plates, and their order is mirrored on alternate columns, so in a balanced
  pattern every device crosses the others' tabs equally.
- **Buses.** Above the array, one met4 bus per device, pin and label at its left end; each trunk climbs on met5
  over the other buses to a via4 on its own.
- **Column pitch.** met5 is 1.6 um wide at 1.6 um spacing on sky130A, so each device in a column adds 3.2 um to
  the channel. The pitch grows to fit (four devices of a 1:2:4:8 array take a wider channel than two).
- **Dummies.** "dummies off, tied to the source" shorts each dummy where it is (its top plate joined to its own
  bottom-plate strip on met4): no trunk. "on their own pin DUM" routes them like a device.
- **Parasitic report.** `pcell.draw(...)["route"]["parasitics"]` gives, per net, its trunk and bus area and the
  area where its met5 crosses another net's met4 (plates and tabs), in um2: the coupling a capacitor DAC cares
  about, to compare patterns before a kpex run.

Checked (`tests/matching/test_cap_router.py`): A:4,B:4 with shorted dummies and with `DUM`, and a 1:2:4:8 with
edge dummies, all clean in the sky130A KLayout deck and Magic, and netgen LVS matches one capacitor per unit.

## Limits and next steps

- **Routing is MOS and MIM.** Resistor arrays are placed but not routed; MIM routing is sky130A
  `cap_mim_m3_1` (met3 bottom plate) only.
- **Diffusion sharing** is source-only, along rows: see below. Drains and
  sources shared between unlike neighbours would need rows built finger by
  finger.
- **Unit size.** `sky130_fd_pr__nfet_01v8` at w=0.6 l=0.15 nf=1 guard=1
  breaks m1.6 (met1 area) in the PDK's KLayout deck on its own, before any
  placement. Choose unit sizes that are clean alone.
- **Pattern core is our own.** It is not a port of pmicgen, so pmicgen's
  licence does not apply. The triad construction for extra odd counts is
  our own as well.
