# Overlay layers and the sidecar

Roadmap: **PLT-4** (Parts A and B, done) and **PLT-5** (Part C, done Nov 30, 2026 as C3; see [Part C as built](#part-c-as-built)).

Some of our tools keep editor-only data as ordinary layout shapes on extra
layers. That data is not meant for fabrication. This plan does two things:

1. Make these layers obviously different from mask layers in the layer panel.
2. Keep them out of the GDS that leaves the project. Also stop failed PCells
   from slipping through signoff unnoticed.

Status: A1 is done (`klayout_tools.core.overlays`, PLT-1). B1 is done (`klayout_tools.verify.tapeout`, described in
[schematic.md](../guide/schematic.md#overlays-and-the-tapeout-gds)). B2 is done for signoff: both DRC helpers
report failed PCells, and Live DRC's tier 0 marks them (which also gives the sidebar row). B3 is done for rooms. A2 is
done (`klayout_tools.workbench.layer_panel`). A3 and Part C are planned.

Decided Nov 29, 2026:

* Rooms and pin plans move out of the GDS (Part C, option C3). The sidecar is the single
  `<layout>.kt.json` that the rename introduces ([unification.md](unification.md)), not a second file next
  to `.kt.json`.
* The registry lives in `klayout_tools.core.overlays` (PLT-1), not in a separate `python/overlay_layers.py`.
* Device labels are shown by default, inside the collapsed Overlays group.

Open: none. The undo question was answered on Nov 29, 2026: KLayout's undo covers the overlay layout
(see C1), so room edits need no undo of their own.

## Where things stand (checked 2026-11-29)

| Layer | Holds | Written by | Cell |
|---|---|---|---|
| 255/20 | Room rectangle plus a `x1 (inv)` text | `sdl/rooms.py` (`core.overlays.ROOM`) | top cell |
| 255/21 | Planned RTL pin rectangles (properties 2 and 5) | `sdl/rtl.py` (`core.overlays.RTL_PIN_PLAN`) | the RTL block's wrapper cell |
| 255/0 | 1×1 µm box plus an `*_ERROR` text when a PCell fails | `klayout_tools.matching`, `klayout_tools.gen`, `klayout_tools.power` (`core.overlays.PCELL_ERROR`) | the PCell variant |
| 81/79 | Text only: CC_ARRAY unit labels (`A`, `B`, `dummy`) | `klayout_tools.matching/placer.py` (sky130 `label_layer` = `areaid_analog`) | the CC_ARRAY variant |

The tools read rooms and pin plans back from these shapes. A room's position
exists only as its rectangle; the `.kt.json` sidecar just lists which rooms
exist.

These layers are safe for checking:

* No KLayout tech or layer map for sky130A, gf180mcuD or ihp-sg13g2 uses
  layer 255.
* The sky130 KLayout DRC and LVS decks declare 81/79 but never use it in a
  rule or connection.
* Neither the sky130 nor the gf180 Magic tech file reads 255/x or 81/79.
* `designs/rtl_box/sky130A/mixed_top.gds` keeps its rooms and pin plans and
  passes KLayout DRC, Magic DRC, KLayout LVS and netgen
  (`tests/designs/test_hierarchical_signoff.py`). The CC_ARRAY DRC and LVS
  tests run with the labels on.

### Problems

1. **Tapeout GDS.** A normal KLayout save writes every layer, so the GDS we
   would hand off carries non-PDK geometry on 255/x and stray text on a real
   sky130 marker layer (81/79). They have no mask meaning, but we haven't
   checked whether a foundry or shuttle precheck accepts unknown layers.
2. **Failed PCells passed DRC silently** (fixed for signoff by B2). A broken
   CC_ARRAY or gen PCell leaves only the 255/0 box and text, which DRC and LVS
   ignore. `verify.klayout_drc` and `magic_drc` now report it as `pcell_error`;
   the GUI does not show it yet.
3. **Magic round trip drops the overlays.** Writing the GDS back from Magic
   loses rooms, pin plans and labels. The sidecar then lists rooms that no
   longer exist in the layout.
4. **They're easy to mistake for real layers, or to lose.** 255/20 and
   255/21 aren't in the PDK `.lyp` files, so they show up as unnamed `255/20`
   entries among the real layers. Deleting one, or saving only visible
   layers, quietly removes rooms or pin plans.

## Part A: keep overlays apart from real layers

### A1. One overlay registry (prerequisite for everything else)

The module `core.overlays` (from PLT-1) is the single place that defines every
overlay layer:

```python
OVERLAYS = {
    # key: (layer, datatype, name shown, what it is, kept in tapeout GDS)
    "pcell_error": (255, 0,  "PCell errors",   "failed PCell box + message", False),
    "room":        (255, 20, "Rooms",          "schematic room outlines",    False),
    "rtl_pins":    (255, 21, "RTL pin plan",   "planned RTL block pins",     False),
    "unit_label":  (255, 30, "Device labels",  "CC_ARRAY unit names",        False),
}
def is_overlay(layer_info) -> bool: ...
def layer_index(layout, key) -> int: ...   # creates it with its name set
```

* `ROOM_LAYER`, `PIN_PLAN_LAYER` and the four `ERROR_LAYER` constants import
  from here. Their values don't change, so existing layouts keep working.
* Layers are created with `LayerInfo(l, d, name)`. KLayout shows the name in
  the session; GDS can't store layer names, but the registry restores them on
  open (A2).
* The rule for the future: any new editor-only data goes on 255/x through
  this registry, never on a PDK layer.

### A2. A separate "Overlays" group in the layer panel (recommended)

Done, as below, plus: the first sky130A or gf180mcuD layout of a session switches on the panel's Hide Empty
Layers (the PDKs' `.lyp` files list 429 layer/purpose entries). A 500 ms timer keeps the group in step with the
layout's overlay layers rather than the view events; the group keeps its children named per overlay, with
`@n` added when the view holds several layouts.

When a layout is opened or created (the view's `on_cellview_changed` /
`on_active_cellview_changed` events), and whenever an overlay layer is first
created:

* Remove any loose layer-panel entries for overlay layers. KLayout adds these
  as unnamed "other layers".
* Add one group at the bottom of the list: a `LayerPropertiesNode` named
  **"Overlays: not fabricated"** with one named child per overlay present,
  e.g. `Rooms  255/20`. Groups can be collapsed and hidden as a whole.
* Give them a style no PDK layer uses, such as an outline-only frame with no
  fill, a dashed line and grey text, so they read as annotations.
* Do this in the shared module so the SDL, centroid and power macros all use
  it.

Considered and rejected: a second layer-list tab (`insert_layer_list`).
Tabs swap out the whole list, so you couldn't see a room next to the metal
inside it.

### A3. Move CC_ARRAY labels off 81/79 to 255/30

81/79 is the only case of editor data on a real PDK layer. Moving the labels
to `unit_label` (255/30) means every overlay sits on 255 and can be handled
by one rule.

* Change `label_layer` in `klayout_tools.matching/rules.py` to the registry entry,
  and update `test_labels` in `tests/matching/test_pcell.py`.
* Existing layouts: KLayout regenerates PCell variants from their parameters
  when it reads the file and the library is present, so old labels move over
  when the file is opened. (To verify: open a GDS saved before the change.)
* We lose nothing: Magic never read 81/79, so the labels were never visible
  there.

### A4. Move rooms and pin plans out of the GDS: see Part C (decided)

## Part C: rooms and pin plans in a sidecar instead of the GDS

Rooms and RTL pin plans are written by our own tools, not by PCells, so they
don't have to live in the design at all. Moving them out means the saved
GDS is clean by construction for those two.

This doesn't work for **CC_ARRAY labels and PCell error markers**. PCells can
only draw into the layout they're placed in, so those stay on 255/x and are
handled by the clean export (B1) and the error audit (B2). Part B is needed
whichever option below we choose.

### Options (KLayout 0.30.14, tested 2026-11-29 under Xvfb)

**C1. Overlay layout file shown in the same view.** Recommended form: a
"view" of the JSON (C3).

KLayout can show several layouts stacked in one view. The overlays would
live in `design.gds.overlay.gds`, loaded into the design's view as a second
layout.

* Tested and works:
  * both layouts draw in one view;
  * one selection can hold design shapes and overlay shapes together, so
    "select room with its devices" still works;
  * the design GDS saves with no overlay layers;
  * reopening the design plus its overlay file into one view works;
  * the design's dirty flag goes True→False on save. KLayout has no save
    event, but our existing tick timer can notice the save from this and
    write the overlay at the same moment.
* Undo works (retested 2026-11-29, KLayout 0.30.14, both for an overlay made
  with `view.create_layout(True)` and one opened with `load_layout(..., 2)`):
  * edits to either layout in their own transactions undo and redo in order;
  * one transaction that edits both layouts undoes as one step;
  * Edit > Delete on an overlay shape undoes;
  * a native rotate of a selection holding a design shape and an overlay
    shape undoes both in one step.

  An earlier test reported that undo missed the overlay; the retest does not
  reproduce that. Our tools only need to wrap their edits in
  `view.transaction`, as they already do.
* Layer panel: the overlay layout pulled in all 429 sky130 layers a second
  time, each listed with an `@2` suffix. Create it without the tech's layers
  and show only the A2 "Overlays: not fabricated" group.
* Hierarchy: pin plans now sit inside the RTL wrapper cell and move with the
  instance. In a flat overlay file they would be in top coordinates, so our
  tools must move them when the block moves. `accept_run` already does this
  for one case.

**C2. JSON only, in the sidecar.**

Rooms (box per path) and pin plans (rectangle and layer per pin) become
fields in the sidecar we already write. They are drawn with view markers
and edited only with our own tools (room resize, pin placement).

* Pros:
  * one sidecar file, which already exists;
  * the GDS is clean;
  * nothing extra in the layer panel.
* Cons:
  * no editing with KLayout's normal Move or Box tools;
  * markers can't be selected together with devices;
  * no undo unless we write it.

**C3. Hybrid: JSON is the stored copy, the overlay layout is how you edit it**
(chosen Nov 29, 2026).

* On open, build the C1 overlay layout from `<layout>.kt.json`, with nothing on
  disk besides the JSON.
* You edit rooms with KLayout's normal tools.
* When the tick sees the design saved (dirty True→False), or after one of
  our tools changes a room, write the overlay's shapes back to `<layout>.kt.json`.
* Result:
  * one sidecar;
  * a clean GDS;
  * rooms stay editable as plain boxes;
  * no third file to lose when copying a design.
* Undo needs nothing extra (C1).
* Decided Nov 30, 2026: the JSON is written only on design save, like the GDS.

**C4. Persisted per-cell metadata.**

`Cell.add_meta_info(LayoutMetaInfo(..., persisted=True))`. Tested: survives a
GDS write and read. KLayout stores it in the `$$$CONTEXT_INFO$$$` cell it
already writes for any design with PCells.

* Pros: no layers, and no extra file.
* Cons:
  * the data is still inside the GDS that gets handed off;
  * the same editing limits as C2.
* Not recommended over C3.

### Part C as built

* `core.overlay_store`: one overlay `db.Layout` per design layout (found through a non-persisted meta info on
  the design). Rooms are in the overlay cell named after the design's top, in top coordinates; a pin plan is in
  the overlay cell named after the RTL block's anchor cell, in that cell's coordinates, and is always read with
  the design instance's transformation, so it follows the block without any syncing. `rooms.read()` and
  `rtl.blocks.planned_pins()` return the same values as before, with shapes in the overlay layout.
* On disk: `dump()`/`load()` give a lossless JSON form (boxes, polygons and texts with their properties, per
  cell and layer), stored under `overlay` in the sidecar's top cell. `schematic.session.Session` loads it with
  the link and writes it in `save()`. Headless, an import or update still writes the sidecar at once; the GUI's
  session (`write_on_change=False`) writes it only on design save.
* GUI (`workbench/overlay_view.py`, a 400 ms tick): the overlay layout becomes a second cellview made without
  the PDK's layers; the design is made active again whenever the overlay becomes active; the overlay's top
  places the pin-plan cells where their blocks are, for display; a change to rooms or pin plans sets a layout
  property on the design (GDS does not store it; OASIS keeps it as a file property) so closing asks to save the
  design; a changed design file (modification time, also checked when the view closes) writes the sidecar. The
  overlay layout is saved to a scratch file in the system temporary folder whenever it changes, only so that
  KLayout never asks to save an untitled layout; that file is never read.
* `tests/core/test_overlay_store.py` (store, migration, attach, sync) and `tests/gui/test_overlay_gui.py`
  (open, edit, undo, active layout, save writes the sidecar, no layer 255 in the GDS).
* The committed `mixed_top` was migrated (the room and 20 pin plans into its sidecar; the GDS otherwise
  unchanged by XOR).

### Migration

When a layout still has 255/20 or 255/21 shapes and its sidecar has no room
or pin-plan data: read them as today, write them into `<layout>.kt.json`, remove
them from the layout, and say so once in the status bar. `rooms.read()` and
`rtl.planned_pins()` keep the same return values, so callers don't change.

### Effect on Part B

* B1 (Save tapeout GDS) still ships first, because it covers PCell labels
  and errors and older layouts.
* After Part C, B1 only has 255/0 (refused) and 255/30 (labels) left to
  remove.
* B3 (missing-room warning) mostly goes away: Magic can no longer drop rooms
  it never sees. Keep it only for a missing sidecar.

## Part B: keep overlays out of what leaves the project

### B1. "Save tapeout GDS…" action

Done, as below, except that the copy holds only the active cell's tree and the 81/79 texts are dropped on
sky130A only. The rest of this section is the design as written.

New entry under Tools, also on the sidebar's Verify tab. It writes a copy and
never touches the working layout:

1. **Refuse** if there's any 255/0 error text, and list each failing PCell
   instance with its path and message (see B2).
2. Write with `SaveLayoutOptions`: `select_all_layers()`, then leave out
   every registry layer with `tapeout=False`.
3. As a safety net, also leave out 81/79 texts from layouts saved before A3.
   Texts only; 81/79 polygons are kept because they may be real.
4. Default file name `<name>_tapeout.gds`. Report what was removed:
   "removed 2 room shapes, 20 pin-plan shapes, 48 labels".

The working GDS keeps the overlays, so the KLayout file stays the master copy.

There's no pre-save hook to hang this on: the 0.30 Python API has no save
event on the view, so we can't strip layers inside File > Save. This
explicit action is the reliable route.

### B2. Make failed PCells fail signoff

Done: `core.overlays.pcell_errors(layout, top)` and the `pcell_error` rule in both DRC helpers, tested with a
CC_ARRAY whose unit does not exist (`tests/matching`); Live DRC's tier 0 marks each failed PCell
(`klayout_tools.verify.tier0.pcell_failures`), which puts it on the canvas, in the Marker Browser and in the sidebar's
Verify list.

* Generalize `klayout_tools.power/audit.py` into a shared `pcell_errors(layout, top)`
  that walks the hierarchy for 255/0 texts and returns
  `[(instance path, pcell, message)]`.
* Call it from: B1; the sidebar's Verify tab, as an issue row you can click
  to zoom to it; Live DRC, as a marker; and
  `klayout_tools.verify.signoff.klayout_drc` / `magic_drc`, which report it
  as a rule named `pcell_error` so signoff tests fail.
* Tests: a CC_ARRAY with an impossible unit must fail `klayout_drc`, and a
  clean design must not.

### B3. Notice lost overlays after a Magic round trip

Done for rooms, as a warning in the connectivity check's result (`check.Result.missing_rooms`, its summary and
report) rather than a one-time message. Lost RTL pin plans are not reported: a block may have no planned pins
yet, so their absence says nothing.

When the SDL session links a layout to its sidecar, compare the sidecar's
`rooms` with `rooms.read()`. If rooms are listed but missing, show once:
"Rooms x1, x2 are missing from the layout. Was it saved by a tool that drops
layer 255/20 (e.g. Magic)? Re-import or redraw them." Do the same for RTL
blocks whose pin plan disappeared. Document in `docs/guide/schematic.md` that the KLayout
GDS is the master copy.

### B4. Docs

* A short section in `docs/guide/schematic.md` and `docs/guide/centroid.md`: what overlays
  are, where they show in the panel, and how to save a tapeout GDS.
* The open question below, once answered.

## Order and size

| Step | Depends on | Size |
|---|---|---|
| A1 registry and constant swap | none | small |
| B2 PCell error audit in signoff | A1 | small to medium |
| B1 Save tapeout GDS | A1, B2 | small |
| A3 labels to 255/30 | A1 | small |
| A2 layer-panel group | A1 | medium (GUI, events, styling) |
| B3 missing-room warning | none | small |
| C3 rooms and pin plans in `<layout>.kt.json`, edited through an overlay layout | A1, A2 | large |

Tests for each step:

* Unit tests for the registry, the audit and the tapeout writer. The writer
  must leave out exactly the overlay layers and keep 81/79 polygons.
* Extend the GUI test (`tests/gui/sdl_gui.py`): after opening `mixed_top`,
  the layer panel has one "Overlays: not fabricated" group containing Rooms
  and RTL pin plan, and no loose `255/*` entries.
* `test_hierarchical_signoff`: the tapeout copy of `mixed_top` still passes
  DRC and LVS and contains no 255/x layers.

## Open questions

* Do the shuttles or foundries we target reject unknown GDS layers, or text
  on 81/79? Decision: we don't depend on the answer. Every tapeout goes
  through B1 (clean export), and Part C stops rooms and pin plans from
  reaching the GDS at all.
* Undo in the overlay layout: answered, it works (C1).
* Device labels: shown by default, in the collapsed Overlays group (decided
  Nov 29, 2026).
