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

