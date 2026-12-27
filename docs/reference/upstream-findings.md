# Upstream findings

Problems found in the PDKs' decks while building these tools. Kept here, not filed
upstream. Entries 1-18 (Magic tech files, decks and Magic, found for klayout-magic-pcells
0.6.1) are tracked in uoftasic/klayout-magic-pcells, `docs/upstream-issues.md`; the
numbering continues from there.

## Found by the rule probes (0.9.0, [rule-table.md](rule-table.md))

### 19. gf180mcu KLayout DRC: Mn.2b misses two wide metals

Kind: bug. Status: not filed. Repository:
fossi-foundation/globalfoundries-pdk-libs-gf180mcu_fd_pv, `metal.rb` lines
52-62 at 0df548b (unchanged in the gf180mcuD install). `separation(metal_drawn,
wide_m)` is shielded by the coincident metal edge, so two wide shapes 0.25 um
apart pass; a wide and a narrow shape are flagged. Suggested fix: add
`transparent`. Full draft with repro:
[upstream-drafts/19-gf180-m2b-wide-wide.md](upstream-drafts/19-gf180-m2b-wide-wide.md).
No duplicate found on 2026-11-25.

### 20. sky130 MR deck: nsdm/psdm rule numbers reversed

Kind: question (messages only). Status: not filed, not drafted. Repository:
efabless/sky130_klayout_pdk, `tech/sky130/drc/sky130A_mr.drc` (shipped by
open_pdks as `libs.tech/klayout/drc/sky130A_mr.drc`, the deck these tools run).
The deck reports nsdm/psdm spacing as `nsdm.1`/`psdm.1` and width as
`nsdm.2`/`psdm.2`; SkyWater's periphery rules number them n/psd.1 (width) and
n/psd.2 (spacing). Also, `nsdm.3`/`psdm.3` say "min. diff width across
areaid:ce" on an nsdm/psdm check (copy-paste of the diff message). Checked on
2026-11-25: still so on sky130_klayout_pdk HEAD. chipfoundry/cf-precheck has
renamed these to `MR_nsdm.SP.1`/`MR_nsdm.WID.2` etc., so the reversal does not
apply there (the "diff width" message does), and efabless/mpw_precheck is the
old copy of the sky130_klayout_pdk naming.


## Found while adopting the small tools (`tests/schematic/test_props.py`)

### 21. mwolodzk instance freeze: the freeze does not survive a save

Kind: bug. Status: not filed. Repository: mwolodzk/klayout-instance-freeze-plugin,
`python/instance_freeze_plugin/instance_freeze_core.py` at 7a2229c. The freeze is
stored as instance properties with integer keys 4242001 / 4242002. GDS keeps
property attribute numbers 0..65535 only (16 bit), so KLayout's GDS writer drops
both; OASIS writes them, but KLayout reads keys above 32767 back as strings
('4242001'), so `inst[4242001]` no longer finds the freeze. Either way a frozen
instance is free to move after the layout is reopened. Suggested fix: keys
below 32768 (e.g. 4242 / 4243), which survive both formats, as sdl's key 1 does.

### 22. JKU NetlistImport: the schematic link does not survive GDS

Kind: limitation (known: the mwolodzk fork moved the link into a sidecar file).
Repository: iic-jku/klayout-netlist-import 0.12 with KLayoutPluginUtils 0.28. The
`INSTANCE_INFO__*` properties have string keys, which GDS cannot store, so a GDS
save drops the whole instance-to-schematic link; OASIS keeps it.

## Found by the Magic rule probes (`python3 -m klayout_tools.pdk.probe <pdk> --magic`, [rule-table.md](rule-table.md))

### 23. gf180mcuD Magic tech: M4.3 minimum area is 0.144 um², not 0.1444

Kind: bug (value). Status: not filed. Repository: RTimothyEdwards/open_pdks,
`gf180mcu/magic/gf180mcu.tech` (installed as `libs.tech/magic/gf180mcuD.tech`,
line 3041: `area allm4,obsm4 144000 280 "Metal4 minimum area < %a (M4.3)"`).
M1.3, M2.3 and M3.3 use 144400, as do the KLayout deck and the design manual
(0.1444 um²). A metal4 shape of 0.1440-0.1443 um² passes Magic and fails the KLayout
deck. Also cosmetic, same file: the M3.2b / M4.2b / MT.2b messages use `> %c`, which
prints the spacing (0.3 um) where M1.2b / M2.2b say "> 10um".

## Found by the KLayout-deck LVS tests (`tests/lvs`, [lvs.md](../guide/lvs.md))

### 24. sky130 KLayout LVS deck: no 16 V LDMOS devices

Kind: missing feature. Status: not filed. Repository: efabless/sky130_klayout_pdk,
`lvs/sky130.lvs` (installed as `libs.tech/klayout/lvs/sky130.lvs`). The deck
extracts nfet/pfet_01v8 (and lvt/hvt), nfet_03v3_nvt, nfet_05v0_nvt and
nfet/pfet_g5v0d10v5, but not `sky130_fd_pr__nfet_g5v0d16v0` /
`pfet_g5v0d16v0`: a layout of only those devices extracts to an empty netlist, so
no 16 V design can be checked with KLayout LVS. Magic's sky130A extraction handles
them, though the drain side depends on orientation (see `verify.extract_ld`).

## Found by the LDO layout ([designs/README.md](../../designs/README.md))

### 25. Magic sky130: a lone precision poly resistor fails its own implant width

Kind: bug or documentation gap. Status: not filed. Repository: RTimothyEdwards/open_pdks (sky130 Magic device
generators, `sky130.tcl` `res_high_po` / `res_xhigh_po`). A single `sky130_fd_pr__res_xhigh_po_0p35` or `_0p69`
(and `res_high_po_0p35` / `_0p69`), as Magic's generator draws it with its guard ring, has an rpm/urpm region
0.75 um (0.35) or about 1.09 um (0.69) wide: Magic's own `drc(full)` flags `rpm.1` (1.27 um) on it, and the
KLayout deck `rpm.1a` / `urpm.1a`. Units side by side (nx > 1, or cells 0.75 um apart) merge into one legal
region; a lone unit can't be drawn clean. Workaround here: three units abutted, npc/urpm filled across, one
guard ring round the group.

## Found by the device kinds in sdl (diodes, BJTs, MOM capacitors; `tests/schematic/test_devices.py`)

### 26. sky130 KLayout LVS deck: xschem's diode and MOM capacitor lines are not read

Kind: compatibility gap. Status: not filed. Repository: the sky130 KLayout LVS deck (`sky130.lvs`,
`SubcircuitModelsReader`). xschem writes a diode as `XD1 a k sky130_fd_pr__diode_pw2nd_05v5 area=1e12 perim=4e6`
(Magic's units: 1e-12 um², 1e-6 um); the deck reads only `A`/`P`, unscaled, in um² and um, so the schematic's
diodes come in with A = P = 0 and never pair. It builds a MOM capacitor (`cap_vpp_*`) only from a `C` element,
where xschem writes `XC1 ...`. Workaround here: `verify.klayout_lvs` rewrites both in its copy of the schematic.

### 27. sky130 KLayout LVS deck: a MOM capacitor's bulk is not the substrate

Kind: bug. Status: not filed. Repository: the sky130 KLayout LVS deck (`sky130.lvs`, `connect(vpp_sub,
pwell_label)`). The bulk terminal of an extracted `cap_vpp_*` is the vpp marker area, joined only to a pwell label
over it (Magic's cell carries `SUB`), never to `connect_global(sub / ptap_conn)`. A schematic that ties the bulk to
ground (VSS) can't match: the layout's bulk is a net of its own.

### 28. Magic sky130 + netgen: MOM capacitors are not extracted

Kind: compatibility gap. Status: not filed. Repositories: RTimothyEdwards/open_pdks (`sky130A.tech`,
`sky130A_setup.tcl`) and uoftasic/klayout-magic-pcells. Magic extracts the `cap_vpp_*` cell klayout-magic-pcells
places (the vendor cell wrapped in `<name>__kmp_<hash>`) as two plain metal nets, no device, and netgen's list of
fixed-layout devices spells the variants differently from xschem (`cap_vpp_4p4x4p6_m3_shield` against
`cap_vpp_04p4x04p6_m1m2_shieldl1`). No MOM capacitor matches in Magic + netgen LVS.

### 29. Magic gf180mcuD: every vertical pnp extracts as pnp_10p00x00p42

Kind: bug. Status: not filed. Repository: RTimothyEdwards/open_pdks (`gf180mcuD.tech` device extraction). The
`pnp_05p00x05p00`, `pnp_10p00x10p00` and `pnp_05p00x00p42` cells extract as `X0 C B E pnp_10p00x00p42`, so only
`pnp_10p00x00p42` matches in netgen. The KLayout deck extracts the right model.

### 30. gf180mcuD vendor BJT cells fail Magic DRC

Kind: bug. Status: not filed. Repository: RTimothyEdwards/open_pdks (gf180mcu vendor cells as Magic loads them).
On its own, `pnp_05p00x05p00` gives five "P-diffusion and N-ohmic must be over N-well or deep N-well" errors and
`npn_00p54x02p00` one `DF.8`, in Magic's `drc(full)`; the KLayout deck is clean on both.

### 31. gf180 KLayout LVS deck: xschem's bipolar transistor lines are not read

Kind: compatibility gap. Status: not filed. Repository: the gf180mcu KLayout LVS deck. xschem writes a vertical
npn/pnp as a subcircuit (`XQ1 c b e s npn_00p54x02p00`); the deck builds BJTs only from `Q` elements. Workaround
here: `verify.klayout_lvs` drops the X in its copy of the schematic.

## Found by routing gf180mcuD transistors as imported (`tests/schematic/test_hierarchy.py`)

### 32. Magic gf180mcuD: the gate contact of a minimum-length MOS breaks M1.2a

Kind: bug. Status: not filed. Repository: RTimothyEdwards/open_pdks (`gf180mcu.tcl`, the MOS device generator).
At L 0.28 (the minimum of `nfet_03v3` / `pfet_03v3`), the metal1 pad of the gate contact (`topc` / `botc`) is
0.209 um (corner to corner) from the source and drain metal1, under M1.2a's 0.23, in the device cell itself and
for every contact setting; the KLayout deck and Magic's own `drc(full)` both flag it. From L 0.35 the pad is
clean (its area, M1.3, is fine once a wire lands on it). Workaround here: none in the generator; use L 0.35 or
more where the layout must be clean, or draw the gate contact outside the device, as the gf180 OTA layout does.

## Found by the generic resistors in sdl (`tests/schematic/test_devices.py`, roadmap SCH-3)

### 33. sky130 KLayout LVS deck: the HV generic resistors are named with one underscore

Kind: bug. Status: not filed. Repository: the sky130 KLayout LVS deck (`sky130.lvs`). The deck extracts
`sky130_fd_pr__res_generic_nd_hv` and `..._pd_hv`, while the device models, xschem's symbols and Magic use
`sky130_fd_pr__res_generic_nd__hv` and `..._pd__hv` (two underscores). An imported HV generic resistor is
DRC-clean and matches in Magic + netgen, but never in the KLayout deck.

### 34. sky130 KLayout LVS deck: an isolated-pwell resistor's body is the substrate

Kind: bug. Status: not filed. Repository: the sky130 KLayout LVS deck (`sky130.lvs`). For
`sky130_fd_pr__res_iso_pw` the deck joins the pwell inside the deep n-well to the global substrate, so both ends
of the resistor and its bulk become one net with VSS. Magic + netgen extract it correctly and match.

## Found by the CACE datasheets (`designs/*/sky130A/cace/`, roadmap SIM-2)

### 35. sky130A: the `combined` and `ngspice` model libraries disagree on a bandgap

Kind: question. Status: not filed. Repository: the sky130 PDK (`libs.tech/combined/sky130.lib.spice` and
`libs.tech/ngspice/sky130.lib.spice`). The bandgap reference design at tt, 1.8 V gives VREF 1.192 V and a 5.9 mV
span over -40..125 C with the `ngspice` library and 1.181 V and 26.9 mV with `combined` (CACE's example uses the
latter). The OTAs agree within a few percent. Which library is the reference is not documented; the CACE templates
here use `ngspice`, like the testbenches.

## Found while bringing supply pins through an RTL block's edge (roadmap RTL-1)

### 36. LibreLane: strict DEF-template matching fails whenever power pins are copied

Kind: bug. Status: not filed. Repository: LibreLane (`scripts/odbpy/defutil.py`, `relocate_pins`; checked in the
version in IIC-OSIC-TOOLS 2026.11). With `FP_TEMPLATE_COPY_POWER_PINS: true` the design's pin set includes its
power and ground pins, but the template's pin set always leaves out pins declared `USE POWER` or `USE GROUND`.
So every supply pin counts as "in the design but not in the template", and `FP_TEMPLATE_MATCH_MODE: strict` exits
with an error, even when the template draws exactly those pins. Either the template set should include power
pins when they are copied, or the design set should leave them out.

## Found by extracting the buck reference (roadmap VER-5, REF-1)

### 37. kpex: the 2.5D RC netlist of a large power stage never gets written

Kind: performance. Status: not filed. Repository: KLayout-PEX (kpex 0.11.1, as in IIC-OSIC-TOOLS 2026.11). On
`designs/buck/sky130A/buck.gds` (234 x 24 um, two PWR_FINGER switches of 2000 and 1000 um) `--2.5D --mode RC`
finishes LVS in 13 s, the resistance extraction in 16 s and the capacitance extraction in a minute, then runs
single-threaded in Python for more than 30 minutes without writing the netlist, with `--check n` too. `--mode C` on
the same layout finishes in about a minute, and RC on each switch alone in two. The step after the capacitance
extraction (netlist assembly) seems to scale badly with the number of resistor nodes.

kpex 0.13.0 (the PyPI release, run from the unpacked wheel with the image's tools) behaves the same on the same
layout (Dec 3, 2026): LVS in 12 s, resistance extraction in 12 s (530 MiB), capacitance extraction in 50 s (760 MiB),
then 35 minutes at 100 % of one core with no netlist, until it was stopped. Magic's R-C extraction
(`cace --source rcx`) does extract the whole stage (3572 capacitors and 13833 resistors), but
ngspice then needs about 4 GB per run on it, so CACE's default four parallel jobs were killed by the kernel's
out-of-memory handler on a 16 GB machine; `-j 1` works.

### 38. Magic: `extract do resistance` segfaults on the bandgap layout

Kind: crash. Status: fixed upstream, checked in 8.3.719; no report needed. Repository: Magic (8.3.706, the build in
IIC-OSIC-TOOLS 2026.11). On `designs/bandgap/sky130A/bandgap.gds`,
the script CACE 2.13 uses for its rcx view (flatten the cell, `extract do unique`, `extract do resistance`,
`extract all`, `ext2spice extresist on`) prints "Processing cell bandgap for resistance extraction. Extracting VDD,
VREF, VSS" and then exits with SIGSEGV (exit code 139). `extresist tolerance 10` and `100` before `extract all`
do not change it; without `extract do resistance` the same script finishes. The other sky130A reference designs
(`ldo`, `ota5t`, `ota_miller`, `buck`) extract with resistance. The crash comes after VSS, the third and last net it lists.

Magic 8.3.719 (`af1bf18`), built from source, finishes the same script on the same layout with the same tech file
(Dec 24, 2026) and writes 1624 resistors and 189 capacitors. The likely fix is `6d316aa` (8.3.712, Magic issue #608),
which stops the resistance extraction from walking off the plane at a vertical PNP; the versions between 8.3.706 and
8.3.719 were not tried. The `bandgap` datasheet keeps its capacitance-only view until the pinned image has the fix. On
`ldo`, 8.3.719 writes 1916 resistors where 8.3.706 writes 2168 (the capacitor count is the same); the cause of that
difference is not known.

Repro, from a folder with `bandgap.gds` and `bandgap.spice`, `magic -dnull -noconsole -rcfile $PDK_ROOT/sky130A/libs.tech/magic/sky130A.magicrc < in.tcl`:

```
gds flatglob guard_ring_gen*
gds flatglob vias_gen*
gds flatglob via_stack*
gds read bandgap.gds
load bandgap
readspice bandgap.spice
load bandgap
select top cell
expand
flatten bandgap_flat
load bandgap_flat
select top cell
cellname delete bandgap
cellname rename bandgap_flat bandgap
extract path cace_extfiles
extract do unique
extract do resistance
extract all
ext2spice lvs
ext2spice cthresh 0.01
ext2spice extresist on
ext2spice -p cace_extfiles -o bandgap_rcx.spice
quit -noprompt
```


## Found by the GUI tests on IIC-OSIC-TOOLS 2026.11 (`tests/gui`)

### 39. JKU LayerShortcuts: a modal Shortcut Conflict question when a sky130A layout is shown

Kind: usability. Status: not filed. Repository: iic-jku/klayout-layer-shortcuts 0.22 (`pymacros/layer_shortcuts_plugin.py`,
`check_for_ambiguous_shortcuts`; unchanged at 9c4ce9b), bundled in IIC-OSIC-TOOLS 2026.08 and 2026.11 (KLayout 0.30.11 and
0.30.14). When a view with a sky130A layout is created or becomes current, the plug-in compares its keys with KLayout's
bindings. KLayout binds `0` (Box Only) and `1` (Top Level Only) by default, and `pdks/sky130.json` also uses `0` and `1`,
so it asks "Shortcut Conflict" with `QMessageBox.question`, a modal box, from a zero-delay timer. Answering No leaves
the bindings as they were, so the question comes back. A script that drives KLayout from a timer and opens a sky130A
layout stops there until someone answers: `tests/gui/actions_gui.py` hung for its 900 s timeout in both images.
Plain KLayout with only the image's packages shows the box too (`mw.create_layout("sky130A", 1)` under Xvfb). Suggested
fix: ask once and remember the answer, or leave keys that are already bound to KLayout alone and say so in the status
bar. The GUI tests run with a KLayout home that holds only klayout-tools and klayout-magic-pcells
(`tests/gui/__init__.py`).

### 40. EM export panel: AttributeError on a cellview without a cell

Kind: bug. Status: not filed. Repository: VolkerMuehlhaus/klayout_em_export 0.4.0, bundled in IIC-OSIC-TOOLS 2026.11;
the same code at v0.6.1 (ae8b3f5). `EMPanel._view` (`panel.py`) accepts a cellview with a layout and no cell, and
`refresh` then calls `gui.region_source`, whose `cell_note` reads `cv.cell.name`: "AttributeError: 'NoneType' object
has no attribute 'name'" (`gui.py:572`), printed by KLayout as a warning. The panel is open by default, and
the error comes from its `on_current_view_changed` and `on_active_cellview_changed` handlers, so any cellview that is
active before it has a cell triggers it: `mw.create_layout(...)` before a top cell is set, a GDS file with no cells,
and the overlay layout klayout-tools adds to each view (`view.create_layout` makes it active for a moment, before its
top cell is set). In these runs the warning was the only effect: the panel refreshed without error once the active
cellview had a cell. Suggested fix:
treat `cv.cell is None` in `_view` like no layout.

## Found while repairing antennas (roadmap RTE-14, `tests/designs/test_antenna.py`)

### 41. Magic: `antennacheck` skips gates and counts metal above the layer being checked

Kind: bug (a violation passes; others are reported that are none). Status: not filed. Magic 8.3.706,
`extflat/EFantenna.c`, unchanged on `master` when it was read (2026-12-25).

* `antennacheckVisit` marks the gate's net visited and measures from that gate only. Two gates joined by met2, with a
  long met1 wire on one of them: when the devices are visited in the wrong order, the met1 pass starts at the other
  gate, finds little metal, and the violation is not reported. Suggested fix: keep the visited mark per gate and plane,
  set on all the gates the connectivity search of that plane reached.
* To stop at the plane being checked, only the first contact type found on it has its connections cut (`break` after
  it; the comment says more may exist). gf180mcuD's `mimcc` comes before `via4` on metal4, so metal4 always includes
  metal5. Stacked contact types are missed too: a via3 on top of a via2 makes gf180mcuD metal3 include metal4, and an
  mcon over a licon makes sky130A li include met1. Suggested fix: cut the connections of every contact type on the plane.
* On sky130A a gate net that reaches met5 through one via4 is reported at metal4 with a ratio of 948 (limit 400),
  with 1.6 µm square pads and nothing else on the net. The same net up to met4 passes. The likely cause is the cut
  area added to the metal's sidewall area in `antennaAccumFunc`; not confirmed.

## Found while importing photodiodes (roadmap SCH-3, `tests/schematic/test_devices.py`)

### 42. sky130A photodiode: the PDK's own cell fails both DRC decks, and the LVS setups disagree on it

Kind: bug (false DRC errors; a missing device passes). Status: not filed. PDK as in IIC-OSIC-TOOLS 2026.11,
Magic 8.3.706; cell drawn by `sky130::sky130_fd_pr__photodiode_draw`, `nx` 1, `ny` 1, nothing else in the layout.

* KLayout, `sky130A_mr.drc`: four `dnwell.2` errors (deep n-well spacing 6.3 µm) between the photodiode's deep n-well
  and the cell's guard ring, 5.3 µm apart. The photodiode has its own rule for that distance, photo.4, 5.3 µm, which
  Magic's tech file and `sky130A.lydrc` contain. Suggested fix: leave deep n-well under 81/81 out of `dnwell.2` and check
  photo.4.
* Magic, `drc(full)`: four "N-well overlap of Deep N-well < 0.4um outside, 1.03um inside (nwell.5a, 7)" errors along
  the inner edge of the guard ring, on the cell as drawn and as read back from GDS. The generator draws n-well over the ring's
  outer edge only. Suggested fix: n-well over the inner edge too, or an exemption for this ring if the rule allows it.
* Magic extracts the device as `sky130_fd_pr__model__parasitic__diode_ps2dn`; xschem and the KLayout deck call it
  `sky130_fd_pr__photodiode`, and the netgen setup lists neither, so netgen never matches one. Suggested fix: use
  the device's name in Magic's `extract` section and add it to the setup's diodes.
* KLayout, `sky130.lvs`: `A` and `P` of the photodiode are ignored while parallel ones are joined, so two in parallel
  match a schematic with one. Suggested fix: compare the area.

### 43. sky130A `pfet_g5v0d16v0`: the drain of the PDK's cell is in the substrate

Kind: bug (a short, and DRC errors). Status: not filed. PDK as in IIC-OSIC-TOOLS 2026.11, Magic 8.3.706; one cell
drawn by `sky130::sky130_fd_pr__pfet_g5v0d16v0_draw`, W 5, L 1.05, nothing else in the layout.

* The drift region is a hole in the n-well, and the cell draws no deep n-well under it, so the drain is p-type
  silicon in the p-substrate. Magic extracts it on the substrate net: with the drain on a net of its own, that net
  and ground become one and netgen does not match. Suggested fix: a deep n-well under the device, as HW_FET draws.
* Magic, `drc(full)`: two "Spacing of HV nwell to HV nwell < 2.0um (nwell.8)" errors per finger on the bare cell.
  The KLayout deck reports none.

### 44. gf180mcuD `nfet_10v0_asym`, `pfet_10v0_asym`: Magic's cells have no drain contacts

Kind: bug (open drain, wrong device after GDS). Status: not filed. PDK as in IIC-OSIC-TOOLS 2026.11, Magic 8.3.706;
cells drawn by `magic::gencell`, W 4, L 0.6, one finger.

* The GDS has metal1 over the drain and no contact under it (the source column has 8). In `gf180mcuD.tech` the
  `CONT` layer is generated from `allcont`, whose `allndiffcontmv` and `allpdiffcontmv` leave out `ldndc` and
  `ldpdc`. Suggested fix: add the two types.
* Read back from GDS, the device extracts as `nfet_05v0` / `pfet_05v0`, L 0.44, with the source on both sides;
  extracted as drawn it is right. The tech file writes the drift region to `MVNSD` / `MVPSD` and has no rule in its
  input section that turns them into `ldndiff` / `ldpdiff` again. Suggested fix: add it.
* The bare n-channel cell fails both decks: KLayout DF.3a_MV, DF.6_MV, DF.12, MDN.7, MDN.7a, MDN.10d, NP.5b and
  PL.4_MV; Magic DF.1a, DF.3a, PL.2, PL.4, PL.5a and PL.6.

## Found while drawing 45° wires (roadmap RTE-20, `tests/route/test_slant.py`)

### 45. Magic: the spacing between two parallel 45° edges is not the rule's

Kind: bug (false DRC errors, and missed ones). Status: not filed. Magic 8.3.706, `drc euclidean on`, `drc(full)`; two wires
of minimum width and 6 µm long side by side at 45°, moved apart in steps of 5 nm along x, distance measured across them.

* sky130A met1 (0.14 µm): reported up to 0.166 µm, accepted from 0.170 µm, along (1, 1) and along (1, -1).
* gf180mcuD metal1 (0.23 µm): along (1, -1) reported up to 0.276 µm and accepted from 0.279 µm; along (1, 1) accepted from
  0.209 µm, under the rule.
* That is 1.21 times the rule, and 0.91 times on the one diagonal. met2, met3, metal2 and metal3 give the same factors
  in steps of 10 nm. The KLayout decks of both PDKs measure the distance itself.
* The corner of a right-angled shape that faces a 45° edge is accepted from the rule's distance on.
