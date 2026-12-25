# Run a target

A target file lists what has to pass before a cell is finished, and one command runs it:

```sh
export PYTHONPATH=/foss/designs/klayout-tools/python
python3 -m klayout_tools.target my_cell.target.yaml
```

```yaml
format: 1
pdk: sky130A
layout: my_cell.gds
top: my_cell
schematic: my_cell.sch                # or a SPICE netlist
receipt: my_cell.signoff.json         # optional
steps:
  - export
  - drc
  - lvs
  - template: cell.yaml
  - extract: {mode: C}
  - cace: cace/my_cell.yaml
```

Each step prints one line, `ok` or `FAIL` with what is wrong. A failing step does not stop the ones after it; when
`export` fails, nothing after it runs. The command exits with 0 when every step passed, 1 when one failed, and 2 when the
file has mistakes, which are listed together before anything runs.

| Step | What it does | Options |
|---|---|---|
| `export` | Writes the cell without the tools' own layers, as **Save tapeout GDS...** does. It goes first, and the other steps then read that file | `out`: the file (default `build/export/<top>.gds`) |
| `drc` | KLayout DRC and Magic DRC | |
| `lvs` | KLayout LVS and netgen; a `.sch` is netlisted by xschem first | `blackboxes`: macros compared by their pins; `skip`: `{netgen: reason}` |
| `template` | [The check against a cell template](schematic.md#check-a-cell-against-its-template) | `file` |
| `density` | Metal density. The limits are for a whole chip, so for a block smaller than one window, and on gf180mcuD, the result is shown but does not fail the step | `chip: true`: it does |
| `antenna` | The antenna check: Magic's, and every gate measured | |
| `extract` | [Parasitic extraction](extraction.md) with kpex, checked against the schematic when there is one | `mode`: `RC` (default), `CC`, `C`, `R`; `reduce`: `floating` or `ticer` |
| `cace` | A CACE datasheet; every result has to pass | `datasheet`; `source`: `schematic` by default; `kpex`, the netlist of the `extract` step before it; or CACE's own `layout`, `pex`, `rcx` and `best`, which read the layout the datasheet names, not the exported file; `parameters`: a list of names |

A step with one main option takes it directly: `extract: C`, `template: cell.yaml`.

| Key | Meaning |
|---|---|
| `layout`, `top`, `pdk`, `schematic` | The cell. Paths are relative to the target file. Only `lvs` needs the schematic |
| `work` | Where the steps write, `build` by default. `build/target.json` has every step's result, time and files |
| `receipt` | A signoff receipt to write (needs `drc` and `lvs`); with a `template` step it passes only when the cell fits |
| `design` | The design's name in the receipt, the cell's by default |

`--only drc,lvs` runs some of the steps and writes no receipt; `--check` only reads the file. `KT_DECK_THREADS=2` in the
environment limits the DRC and LVS decks to 2 threads, and CACE to 2 simulations at a time with one thread each.
