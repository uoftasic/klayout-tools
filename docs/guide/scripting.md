# Scripting with klayout-tools

From the repository root, put the checkout on the Python path of the interpreter
that will run your script. The examples use sky130A.

```sh
export PYTHONPATH="$PWD/python${PYTHONPATH:+:$PYTHONPATH}"
python3 -c 'from klayout_tools import pdk; print(pdk.NAMES)'
```

This prints `('sky130A', 'gf180mcuD')`. Rule lookup and matching patterns need
only Python. To write GDS, use an interpreter with the `klayout.db` bindings
(included in IIC-OSIC-TOOLS). Run the gdsfactory and gLayout examples in their
respective Python environments. None of these examples needs a running editor.

## Plain Python — look up rules and plan a matched pair

```python
from klayout_tools import matching, pdk

table = pdk.get("sky130A")
assert table.layer("met1") == (68, 20)              # GDS layer, datatype
assert table.width_space("met1") == (0.14, 0.14)   # minimum width and spacing in µm
print(table.rule("met1_s").rule)                   # m1.2 in the PDK rules

pair = matching.build("A:2,B:2", rows=2, cols=2, style="checkerboard")
print(pair.text())
print(pair.cells_of("A"))                          # (row, column), top row first
```

Use the coordinates to place your own unit devices. A dot in a larger grid
marks a dummy. For gf180mcuD, the native first-metal name in the rule table
is `metal1`. Each entry of `width_space()` can be `None` when the table lacks
that rule. See the [rule table](../reference/rule-table.md) and
[matching patterns](centroid.md).

## Plain Python with KLayout — write a via stack to GDS

```python
import klayout.db as db
from klayout_tools.gen import via_stack

layout = db.Layout()
layout.dbu = 0.001  # µm per database unit
cell = layout.create_cell("M1_M2")
report = via_stack.draw(layout, cell, bottom="met1", top="met2",
                        width=1.0, height=1.0, pdk="sky130A")
assert report["cuts"] == {"via": 9}
layout.write("m1_m2.gds")
```

`draw` inserts shapes centered on the cell origin and returns the final width
and height in µm and the cut count per layer. To get the shapes before inserting
them, call `via_stack.stack(..., dbu=layout.dbu)`. It returns a dictionary of
KLayout regions keyed by generator layer name, plus the same report. Use the
destination layout's database unit because regions have integer coordinates.
The generator accepts `met1` and `met2` for both PDKs. See [via stack sizing](generators.md#via_stack).

## gdsfactory — reuse a generated cell

In gdsfactory 9.51.0, a component exposes its KLayout layout and cell. Pass
both to the generator, then place the component with the usual reference API.
This script writes two instances of the same nine-cut via stack, 3 µm apart.

```python
import gdsfactory as gf
from klayout_tools.gen import via_stack

via = gf.Component("M1_M2")
via_stack.draw(via.kcl.layout, via.kdb_cell, bottom="met1", top="met2",
               width=1.0, height=1.0, pdk="sky130A")

pair = gf.Component("VIA_PAIR")
pair.add_ref(via)
pair.add_ref(via).dmove((3.0, 0.0))
pair.write_gds("via_pair.gds")
```

The component contains metal and cut polygons. If your gdsfactory routing
code connects by port name, add electrical ports to `via` before placing it.

## gLayout — use generic layer names and rules

`glayout(pdk)` exports the two dictionaries used by gLayout's `MappedPDK`.
You can inspect the export with plain Python.

```python
from klayout_tools.pdk.mapped import glayout

mapping = glayout("sky130A")
assert mapping["glayers"]["met2"] == (68, 20)
assert mapping["grules"]["met2"]["met2"]["min_width"] == 0.14
```

On sky130A, gLayout calls local interconnect `met1` and the first metal
`met2`. On gf180mcuD, generic `met1` maps to native `metal1`.
In `grules[a][b]`, a dictionary holds the available rules for that layer
pair in µm. A `None` entry means the export supplies no rule in that order.

For a layer and rule lookup in a ReaLLMASIC/gLayout environment, construct
a mapped PDK from the export. This example was tested with revision
`9727626` using `export GLAYOUT_BACKEND=gdstk` before starting Python.
For device generation and verification, supply your project's models,
device sizes and deck paths as well.

```python
from glayout.pdk.mappedpdk import MappedPDK
from klayout_tools.pdk.mapped import glayout

mapped = MappedPDK(name="sky130_rules", layers={}, pdk_files={},
                   valid_bjt_sizes={}, **glayout("sky130A"))
assert mapped.get_glayer("met2") == (68, 20)
assert mapped.get_grule("met2")["min_width"] == 0.14
```

See gLayout's [MappedPDK definition](https://github.com/ReaLLMASIC/gLayout/blob/97276267411c193037f9844716f376fcb126c3e6/src/glayout/pdk/mappedpdk.py)
and [configured sky130 PDK](https://github.com/ReaLLMASIC/gLayout/blob/97276267411c193037f9844716f376fcb126c3e6/src/glayout/pdk/sky130_mapped/sky130_mapped.py).

## Other scripting entry points

| Task | Entry point | Guide |
|---|---|---|
| Instantiate a library PCell in a KLayout script | `klayout_tools.libraries.register()`, then `layout.create_cell(name, library_name, parameters)` | [Generators and PCell parameters](generators.md) |
| Generate a sky130A hybrid-waffle power FET | `klayout_tools.power.WaffleParams`, `klayout_tools.power.write_gds` | [HW_FET](hw-fet.md) |
| Compare GDS against a SPICE subcircuit using the PDK deck | `klayout_tools.verify.signoff.klayout_lvs` | [LVS inputs and results](lvs.md#use) |
