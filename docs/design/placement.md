# Plan: initial placement on import (parking, schematic, connectivity)

Roadmap **PLC-1** and investigation **S-13**. All three modes and **Place again** are implemented on sky130A and
gf180mcuD (Dec 3, 2026); see [Results](#results-on-the-reference-designs) and [What's left](#whats-left).

Decided Nov 29, 2026: the modes aim at **a good first draft to edit**, not a near-final placement, so the
effort goes into a solid legaliser and light annealing rather than a heavy search. Large devices and rooms stay
where the user puts them, and obvious matched pairs are detected now rather than waiting for the constraint
file. See [Open questions](#open-questions-need-deciding-before-building) for what each answer means.

## Why

By default `sdl` parks imported devices (`importer._park`): below whatever the cell holds (from the origin in a blank
cell), one column per top-level block instance, rows of pMOS, nMOS, then the rest, in netlist order, 2 um apart.
Predictable and overlap-free, but it ignores both the schematic's drawing and the connectivity, so every design
starts from rows that have to be rearranged by hand. Two better starting points, kept as **options next to
parking**, not instead of it:

| Mode | Places by | Good for |
|---|---|---|
| `park` (today) | type, then netlist order | a quick start; netlists with no schematic |
| `schematic` | the symbols' positions in the xschem `.sch` | a layout that reads like the schematic: what designers expect from "generate from source" |
| `connectivity` | springs along the nets, refined by simulated annealing | short wiring: devices that share nets end up close |

Chosen at import (the dialog, `import_file(..., placement=...)`), and again later for a selection or a room
("Place again", one undo step). The modes chain: `connectivity` can start from `schematic`'s positions instead of
parking.

For moving one linked device after routing, see [Move Routed](../guide/routing.md#move-routed). Verification of that command
on working layouts is deferred.

## Modes

Choose the mode in **Import schematic…**, or pass `placement=` ("park", "schematic", "connectivity") to
`importer.import_file` or `Session.import_netlist`.

**Schematic.** Needs the top sheet of an xschem `.sch`. xschem supplies the symbol coordinates during batch
netlisting, including the names written with a SPICE prefix; sub-sheets are read by `xschem.schematic_positions`.
KLayout mirrors the schematic's y coordinate, scales each axis using the median symbol pitch and device size,
and separates every pair on the axis where its symbols are further apart in pitch units. Equal positions fall
back to name order. Kept block cells take their block symbol's rotation and flip; flattened blocks are solved
bottom-up from their sub-schematics inside non-overlapping room bounds. A new device with no usable symbol
coordinate is parked below the placed group and named in the import report.
[xschem command reference](https://github.com/StefanSchippers/xschem/blob/master/doc/xschem_man/developer_info.html)

**Connectivity** (`placement.connectivity`). Works on any source. Per hierarchy level (a flattened block's
devices first, then the blocks as units, as in the schematic mode):

1. Springs: every net a clique of its devices, weighted 1 / (pins − 1); supply-like names (`VDD*`, `VSS*`,
   `VPWR`, `GND*`, …) and MOS body nets pull at 0.1. Already-placed linked devices are anchors on their nets;
   each new device is pulled weakly (0.05) toward a starting arrangement, which keeps the system well posed.
   Solved once (quadratic placement, `numpy.linalg.solve`).
2. Legalise (`_legalise`): each pair kept apart, by the channel, along the axis needing the smaller push, in
   the order of their centres on it (constraint-graph compaction); snapped to the manufacturing grid.
3. Anneal from the cheapest of three legal starts (the springs' result, the schematic arrangement when the
   source is a `.sch`, parking's rows): swap two devices or shift one by up to a device size, 400 moves per
   device (at most 6000; levels over 80 devices keep the springs' result), a fixed seed per level. Cost: the
   weighted half-perimeter wirelength of the legal placement, two device sizes for each device of one polarity
   inside the other's outline (n-wells stay whole), and 0.05 × the group's half-perimeter.
4. Tidy: devices sharing a row (overlapping vertical spans) are put on the row's median line when that costs at
   most 2 % more.

With anchors (an update adding devices to a placed cell), the result keeps its x, so new devices land below
the cell under what they connect to.

**Park** places rows of pMOS, nMOS and the rest, one group per top-level block, as before.

The legaliser in every mode uses actual PCell bounds and a 2 µm channel, widened where the rule table specifies
greater n-well or deep n-well spacing (`importer.channel`). New devices go below existing geometry and rooms.
Already-linked instances keep their positions.

**Place again** (`placement.place_again`, `Session.place_again`, **Rooms > Place again…**): the selected linked
devices, or a room's, placed again by any mode as one undo step. Each keeps its orientation, and the other linked
devices anchor the connectivity mode. A room's devices go to its top left corner, inside its margin; the report's
`overflow` says when they are larger than the room, which is left as it is (rooms are the user's). A selection
keeps its top left corner, unless that overlaps another instance: then it goes below the cell (`below`). Wires
are not moved: the check shows what they no longer reach. Shared well groups whose members all moved are
generated again.

Tests: `python3 -m unittest tests.schematic.test_placement` (legaliser clearance, grid and order; the
connectivity mode against parking, wells and anchors; Place again; the 5T OTA imported and routed clean in the
schematic and connectivity modes on both PDKs). In separate signoff runs, both OTA layouts from `schematic`
placement passed Magic and KLayout DRC and matched in KLayout and netgen LVS. `tests/gui/test_sdl_gui.py`
runs Place again from the menu and undoes it.

## Results on the reference designs

`python3 tools/placement/compare_modes.py` imports each sheet into a blank cell in each mode and routes every
open with `route.route_opens` (Dec 3, 2026). HPWL counts signal nets only.

| Design | Mode | HPWL µm | Area µm² | Place s | Routes | Failed | Wire µm | Route s | Clean |
|---|---|---|---|---|---|---|---|---|---|
| 5T OTA sky130A | park | 31.4 | 151 | 0.1 | 22 | 0 | 53.9 | 0.4 | yes |
| | schematic | 57.2 | 122 | 0.0 | 22 | 0 | 91.9 | 0.8 | yes |
| | connectivity | **28.6** | 159 | 0.2 | 22 | 0 | 52.1 | 0.5 | yes |
| 5T OTA gf180mcuD | park | 33.8 | 172 | 0.1 | 22 | 0 | 67.5 | 0.3 | yes |
| | schematic | 64.9 | 135 | 0.0 | 22 | 0 | 112.2 | 0.4 | yes |
| | connectivity | **30.1** | 182 | 0.2 | 22 | 0 | 67.9 | 0.3 | yes |
| LDO sky130A | park | 220.7 | 3118 | 0.1 | 205 | 0 | 405.4 | 22.8 | yes |
| | schematic | 330.9 | 3016 | 0.1 | 204 | 1 | 544.5 | 26.3 | no |
| | connectivity | **144.6** | 1643 | 1.7 | 205 | 0 | 406.9 | 23.4 | yes |
| LDO gf180mcuD | park | 279.0 | 4120 | 0.0 | 199 | 6 | 498.9 | 22.9 | no |
| | schematic | 450.0 | 3778 | 0.0 | 198 | 7 | 849.7 | 23.5 | no |
| | connectivity | **176.7** | 2409 | 1.7 | 205 | **0** | 454.8 | 17.5 | **yes** |
| Hierarchical inverters | park | 35.0 | 185 | 0.0 | 11 | 0 | 47.0 | 0.4 | yes |
| | schematic | 22.3 | 133 | 0.0 | 11 | 0 | 47.0 | 0.4 | yes |
| | connectivity | 22.3 | 133 | 0.1 | 11 | 0 | 47.0 | 0.4 | yes |
| Miller OTA | park | 171.0 | 2150 | 0.1 | 38 | 1 | 154.3 | 1.7 | no |
| | schematic | 237.3 | 2810 | 0.0 | 34 | 5 | 120.3 | 4.6 | no |
| | connectivity | **112.3** | 1948 | 0.3 | 38 | 1 | 114.2 | 1.2 | no |
| Bandgap | park | 511.5 | 3396 | 0.1 | 95 | 1 | 658.6 | 8.1 | no |
| | schematic | 798.4 | 6817 | 0.1 | 93 | 3 | 898.1 | 8.8 | no |
| | connectivity | **337.0** | 5049 | 2.4 | 95 | 1 | 502.9 | 7.9 | no |

Connectivity has the shortest wirelength on every design, routes everything parking routes, and is the only
mode that routes the gf180mcuD LDO completely. The one failure left on the Miller OTA (VX) and the bandgap
(CTRL) is in every mode: a terminal with no free metal to land on, not a placement problem. Schematic
positions read like the drawing but cost wire: xschem's spacing between symbols has nothing to do with device
size. Connectivity is the suggested choice; the default stays parking, which needs no choice to be explained.

**S-13 answered:** plain coordinates, with the constraint-graph legaliser making every candidate legal, are
enough for a first draft: annealing a few hundred moves per device takes at most 2.4 s on these designs.
Sequence pairs or B*-trees become worth it with symmetry constraints (PLC-4, MAT-1).

## What's left

- Matched pairs: done. The constraint file's match groups and symmetric pairs (each block's own file for its
  devices), or with no file the pairs and mirrors `constraints.detect` finds, are placed as one row, tops
  aligned, ``gap`` apart; a pair's copies interleave A B B A (`importer.match_groups`, `placement._clusters`).
  Edit them in **Schematic > Device setup… > Pairs and groups**. Left: mirrored orientation for symmetric
  pairs, and a group's row is not split across rows when it is wider than its block.
- An ECO's new devices are parked; `apply(..., placement="connectivity")` already anchors on the placed cell,
  the ECO path and its dialog do not offer it yet.
- Ports at the cell's edge are not anchors yet, and nothing is locked except already-placed devices.
- Rotation and mirroring are not moves of the annealer.

## What every mode must respect

- **Devices already placed stay put** (an update only places new devices), unless asked to place a selection again.
- **Rooms and blocks:** a block instance is placed as a unit (its room, or its cell) first, then its devices
  inside its room; kept block cells are one rigid device.
- **No overlap, with room to route:** device outlines grown by a gap from the rule table (guard ring to guard
  ring, plus a routing channel), and the well rules that need more than a gap: pMOS kept together so their
  n-wells can merge (or 1.27 um apart on sky130A), deep n-well devices 4.5 um from other n-wells, HV devices at
  their spacing.
- **Fixed objects:** devices or rooms the user locks, ports at the cell's edge if they have been placed.
- **Orientation:** R0 / R180 / mirrored only where the device allows it (gf180's gate contacts on one side, see
  `schematic.md`), as a move for annealing, not a free choice.
- **Deterministic:** the same netlist and options give the same placement (fixed seed).

## Mode `schematic`

1. Read each symbol's position from the `.sch` (`C {symbol} x y rotation flip {name=...}`): by instance name,
   which is how the netlist names the device; in a hierarchy, the block's own `.sch` gives its devices'
   positions, offset and rotated by the block symbol's position in the parent.
2. Scale schematic units to um so the arrangement fits the devices' real sizes (one scale per axis from the
   median symbol pitch and device size), mirror y (xschem's y grows downward).
3. Legalise (shared with `connectivity`): remove overlaps while keeping the left/right and above/below order
   of the schematic, e.g. by constraint-graph compaction (horizontal and vertical constraint graphs, longest
   paths), or a minimum-displacement linear program.

## Mode `connectivity`: springs, then annealing

1. **Net model.** Every net a spring system between the terminals of its devices (a star round the net's centre
   for nets with many pins, a clique for few), weighted: signal nets 1, supply and body nets low (VDD/VSS touch
   everything and would pull all devices to one point), net classes from the future constraint file
   (MAT-1). Ports and locked devices are anchors.
2. **Global placement, springs.** A force-directed layout: attraction along the springs (Hooke), repulsion
   between devices that are too close (Fruchterman-Reingold style), iterated with a cooling step; or its
   analytical twin, quadratic placement (solve the weighted linear system once, anchored by ports, then spread
   overlapping regions). Result: a good relative arrangement with overlaps left.
3. **Refinement, simulated annealing.** Starting from the springs' result: moves are shift, swap two devices,
   swap within a matched pair, rotate/mirror where allowed; cost = half-perimeter wirelength (weighted) +
   overlap + well mixing (an nMOS among pMOS splits an n-well) + leaving its room + broken symmetry (matched
   pairs, from the constraint file when there is one); a standard temperature schedule, bounded by a time limit.
4. **Legalisation** as in `schematic`, then grid snapping.

Representations to compare before choosing: plain coordinates with an overlap penalty (simplest, works with
the springs' output); sequence pairs or B*-trees (the usual analog-placement encodings: overlap-free by
construction, symmetry constraints well studied).

## Judging the modes

On the reference designs (5T OTA on both PDKs, LDO, buck stage, the four-channel inverter chain, and the
two-stage OTA once drawn): half-perimeter wirelength; whether `route.route_opens` routes everything, its total
length and time (the router is the real judge); DRC after routing; placement time. The hand-placed layouts of
`designs/*/layout.py` are the reference to beat or match.

## Prior work to read first

- **ALIGN** (analog layout generator, open source): placement by simulated annealing with symmetry and
  matching constraints; already in the [survey](../reference/survey.md#generators-and-pdk-abstraction).
- **MAGICAL**: analytical global placement for analog, then a detailed/legalisation step.
- The well-studied analog placement encodings (sequence pair, B*-tree with symmetry islands).
The aim is to borrow the method and its parameters, not the code: both are built around their own device
models, while here devices are Magic PCells with geometry already known.

## Steps and effort (about 2–3 weeks)

| Step | Effort | |
|---|---|---|
| 1 Legaliser (overlap removal with the gaps and well rules above), shared | 2 days | first: both modes need it |
| 2 `schematic` mode, incl. hierarchy | 2–3 days | |
| 3 Springs (force-directed or quadratic) | 2–3 days | |
| 4 Annealing refinement | 3–4 days | |
| 5 Evaluation on the reference designs, defaults chosen | 1–2 days | |
| 6 GUI: the choice at import, "Place again" for a selection or room | 1 day | |

## Open questions (need deciding before building)

1. **Supply nets:** ignore, low weight, or a separate pull toward a supply rail at the edge? *Default: low
   weight; revisit after the first results on the reference designs.*
2. **Large devices** (PWR_FINGER, HW_FET, CC_ARRAY): fixed by the user, or placed first as big blocks?
   *Decided: fixed by the user.*
3. **Matching:** wait for the constraint file (MAT-1), or detect obvious pairs (same model and size on
   symmetric nets, a mirror's gates tied) now? *Decided: detect them now; the constraint file takes over when
   it exists.*
4. **How much automation is welcome:** a first draft to edit, or something close to final? It decides how much
   effort goes into annealing versus a good legaliser. *Decided: a first draft to edit.*
5. **Rooms:** should `connectivity` also size and place the rooms themselves, or keep the user's rooms fixed?
   *Decided: keep the user's rooms fixed.*
6. **Which encoding** (coordinates, sequence pair, B*-tree), after reading ALIGN's placer. *Decided Dec 3,
   2026: coordinates with the constraint-graph legaliser (S-13, see the results above).*
