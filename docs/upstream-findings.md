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


## Found while adopting the small tools (Phase 0.6, `tests/sdl/test_props.py`)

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

## Found by the Magic rule probes (`python3 -m pdk_rules.probe <pdk> --magic`, [rule-table.md](rule-table.md))

### 23. gf180mcuD Magic tech: M4.3 minimum area is 0.144 um², not 0.1444

Kind: bug (value). Status: not filed. Repository: RTimothyEdwards/open_pdks,
`gf180mcu/magic/gf180mcu.tech` (installed as `libs.tech/magic/gf180mcuD.tech`,
line 3041: `area allm4,obsm4 144000 280 "Metal4 minimum area < %a (M4.3)"`).
M1.3, M2.3 and M3.3 use 144400, as do the KLayout deck and the design manual
(0.1444 um²). A metal4 shape of 0.1440-0.1443 um² passes Magic and fails the KLayout
deck. Also cosmetic, same file: the M3.2b / M4.2b / MT.2b messages use `> %c`, which
prints the spacing (0.3 um) where M1.2b / M2.2b say "> 10um".

## Found by the KLayout-deck LVS tests (`tests/lvs`, [klayout-lvs.md](klayout-lvs.md))

### 24. sky130 KLayout LVS deck: no 16 V LDMOS devices

Kind: missing feature. Status: not filed. Repository: efabless/sky130_klayout_pdk,
`lvs/sky130.lvs` (installed as `libs.tech/klayout/lvs/sky130.lvs`). The deck
extracts nfet/pfet_01v8 (and lvt/hvt), nfet_03v3_nvt, nfet_05v0_nvt and
nfet/pfet_g5v0d10v5, but not `sky130_fd_pr__nfet_g5v0d16v0` /
`pfet_g5v0d16v0`: a layout of only those devices extracts to an empty netlist, so
no 16 V design can be checked with KLayout LVS. Magic's sky130A extraction handles
them, though the drain side depends on orientation (see `verify.extract_ld`).

## Found by the LDO layout ([designs/README.md](../designs/README.md))

### 25. Magic sky130: a lone precision poly resistor fails its own implant width

Kind: bug or documentation gap. Status: not filed. Repository: RTimothyEdwards/open_pdks (sky130 Magic device
generators, `sky130.tcl` `res_high_po` / `res_xhigh_po`). A single `sky130_fd_pr__res_xhigh_po_0p35` or `_0p69`
(and `res_high_po_0p35` / `_0p69`), as Magic's generator draws it with its guard ring, has an rpm/urpm region
0.75 um (0.35) or about 1.09 um (0.69) wide: Magic's own `drc(full)` flags `rpm.1` (1.27 um) on it, and the
KLayout deck `rpm.1a` / `urpm.1a`. Units side by side (nx > 1, or cells 0.75 um apart) merge into one legal
region; a lone unit can't be drawn clean. Workaround here: three units abutted, npc/urpm filled across, one
guard ring round the group.

## Found by the device kinds in sdl (diodes, BJTs, MOM capacitors; `tests/sdl/test_devices.py`)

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

## Found by routing gf180mcuD transistors as imported (`tests/sdl/test_hierarchy.py`)

### 32. Magic gf180mcuD: the gate contact of a minimum-length MOS breaks M1.2a

Kind: bug. Status: not filed. Repository: RTimothyEdwards/open_pdks (`gf180mcu.tcl`, the MOS device generator).
At L 0.28 (the minimum of `nfet_03v3` / `pfet_03v3`), the metal1 pad of the gate contact (`topc` / `botc`) is
0.209 um (corner to corner) from the source and drain metal1, under M1.2a's 0.23, in the device cell itself and
for every contact setting; the KLayout deck and Magic's own `drc(full)` both flag it. From L 0.35 the pad is
clean (its area, M1.3, is fine once a wire lands on it). Workaround here: none in the generator; use L 0.35 or
more where the layout must be clean, or draw the gate contact outside the device, as the gf180 OTA layout does.
