# Export to a Tiny Tapeout analog tile

One command puts a finished sky130A cell on a Tiny Tapeout analog tile and writes the files the project needs:

```sh
export PYTHONPATH=/foss/designs/klayout-tools/python
python3 -m klayout_tools.tinytapeout my_cell.tt.yaml
```

```yaml
format: 1
top_module: tt_um_me_my_cell
tiles: 1x2                      # 1x2, 2x2, 3x2, 4x2 or 6x2
layout: my_cell.gds
cell: my_cell
pins:                           # each port of the cell, and its pin on the tile
  VINP: ua[0]
  VINN: ua[1]
  VOUT: [ua[2], uo_out[0]]      # a port can go to several pins
  EN: ui_in[0]
  VDD: VDPWR
  VSS: VGND
project: {title: My amplifier, author: Me, description: What it is in one line}
```

The tile gets its outline, its 51 pins and the met4 power stripes at the positions of the official template. The cell
is placed in the middle, without the tools' own layers. Each port under `pins` is wired to its tile pin, starting at
the port's label, so every port needs one (**Label ports**). Outputs that no port drives are tied to `VGND`.

| Key | Meaning |
|---|---|
| `pins` | `ua[0]` to `ua[5]` (used from 0 up, without gaps), `ui_in`, `uio_in`, `uo_out`, `uio_out`, `uio_oe`, `clk`, `rst_n`, `ena`, and the supplies `VGND`, `VDPWR` (1.8 V) and `VAPWR` (3.3 V). A port on `VAPWR` selects the 3.3 V version of the tile. A port with nothing after it is left open |
| `tie_high` | Outputs tied to `VDPWR` instead of `VGND`, such as the `uio_oe` of a `uio_out` that a port drives |
| `at` | `[x, y]` in µm of the cell's lower left corner, to place it by hand |
| `supply_width` | Width of the wires to the stripes, 2 µm by default. Where it does not fit, a narrower one is drawn and reported |
| `project` | `title`, `author` and `description`; optionally `discord`, `clock_hz` and `language` |
| `out` | The project's folder, the file's own by default |

It writes `gds/<top>.gds`, `lef/<top>.lef`, `src/project.v` (the ports only), `info.yaml` and `docs/info.md`: the files
Tiny Tapeout's analog template asks for. An `info.yaml` or `docs/info.md` that is already there is kept; if that
`info.yaml` has another tile size, top module, number of analog pins or 3.3 V setting, the command says so and fails.

Nothing is written when a pin cannot be wired, two pins would be connected, or metal leaves the tile. `--check` only
reads the file.

## Before submitting

- **Check the cell first.** The export does not run DRC or LVS; a [target](target.md) does.
- **Look at the wiring.** The wires are the shortest legal ones. They can pass over or under the cell where its metals
  leave room, and are not shielded or matched. For a sensitive input, choose a nearer pin or move the cell with `at`.
- **Run the precheck.** Tiny Tapeout's own `precheck` action decides. It checks DRC, pins and layers but not LVS.
- **LVS of a whole tile:** when a port of the cell is a plate of a MIM capacitor, KLayout's LVS counts that capacitor in the
  tile instead of the cell and reports a mismatch; netgen matches it.

The precheck of tt-support-tools `18d8371` (sky130A, 2026-12-25) passes all its 19 checks on four exports: the 5T OTA, the Miller
OTA (2x2, 3.3 V tile), the bandgap and a cell drawn from a cell template. It ran locally with KLayout 0.30.14 and Magic
8.3.568, not as the GitHub action. gf180mcuD tiles are not supported.
