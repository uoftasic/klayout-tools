# Plan: initial placement on import (parking, schematic, connectivity)

Status: **plan only** (Nov 27, 2026), to be considered before building. Roadmap §1b "automatic first-draft
placement" (backlog), and the placement half of "from schematic to layout".

## Why

Today `sdl` parks imported devices (`importer._park`): below whatever the cell holds (from the origin in a blank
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

For moving one linked device after routing, see [Move Routed](route.md#move-routed). Verification of that command
on working layouts is deferred.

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
  `sdl.md`), as a move for annealing, not a free choice.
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
   (Phase 6). Ports and locked devices are anchors.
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
  matching constraints; already in the roadmap's survey (§2d) as a one-day evaluation.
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

1. **Supply nets:** ignore, low weight, or a separate pull toward a supply rail at the edge?
2. **Large devices** (PWR_FINGER, HW_FET, CC_ARRAY): fixed by the user, or placed first as big blocks?
3. **Matching:** wait for the constraint file (Phase 6), or detect obvious pairs (same model and size on
   symmetric nets, a mirror's gates tied) now?
4. **How much automation is welcome:** a first draft to edit, or something close to final? It decides how much
   effort goes into annealing versus a good legaliser.
5. **Rooms:** should `connectivity` also size and place the rooms themselves, or keep the user's rooms fixed?
6. **Which encoding** (coordinates, sequence pair, B*-tree), after reading ALIGN's placer.
