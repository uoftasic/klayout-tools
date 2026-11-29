# RTL box floorplanning and hardening UX

This plan extends the [working sky130A RTL box flow](DIGITAL_BOX_PLAN.md#in-klayout-today). The analog
layout owns the rectangle and the interface pins. LibreLane uses those dimensions and pins for the
final hardening run. A separate estimate can help the designer choose a size before placing pins.

The implemented workflow is documented in [In KLayout today](DIGITAL_BOX_PLAN.md#in-klayout-today).
The first implementation includes the settings dialog, grouped port picker, pin preflight, undoable
edge repair, progress panel, nominal and generated PDN previews, relative size suggestions, and a
bounded Classic size search. The advanced port palette, per-port timing overrides, and validated
physical buffer reservations are follow-up work.

## User workflow

1. **Import and resize.** Import the RTL symbol as a visible, selectable rectangle labeled with the
   instance and module. Keep a suggested starting size and show live width and height in µm. Drag any
   side or corner, or enter exact dimensions. Use the manufacturing grid for the rectangle. Site and
   row snapping can be an option for size. Set the standard-cell library before pin placement so the
   picker uses its track grid.
2. **Place ports.** Open a small port picker, choose a signal or bus, then click a room edge. Preview
   the track-snapped geometry. A placed port can be selected again to move it. After resizing,
   **Check RTL pins** flags missing pins and those outside the edge or track grid. Move all placed
   pins on an affected edge in one step, or fix individual pins.
3. **Set timing and inspect the floorplan.** Open **RTL block settings** for the selected room. Edit the
   timing requirements, library, core margins and PDN preset. The layout shows a preview of usable
   placement area, margin bands and planned power straps. **Estimate fit** is available before pins
   are placed and can be repeated after a resize or library change.
4. **Harden.** Start the run with the current rectangle, exact pin geometry and settings. Keep working
   while a progress panel shows the active LibreLane stage, errors, and the log path. When the original
   layout cell is available, import the verified result at the room origin.

The editable rectangle defines the proposed boundary. A resize keeps the anchor and existing pin geometry
in place. Preflight uses the pins' absolute positions relative to the new outline and library tracks.
Edge repair moves the recorded pins for one side, applying a common along-edge shift if needed to align
with the tracks. It checks fit and pin clearance before replacing their planned positions. Dragging the
whole room with its anchor translates the plan as a unit. The current hardened macro stays in place until
a new result passes the interface and signoff checks.

## Controls

| Control | First version | Later |
|---|---|---|
| Port placement | Dropdown with name, direction and placed status. Offer bus groups, individual bits and ordered ranges. Pin preflight can move an affected edge's placed pins with a preview and undo. | Persistent named groups, a picker that stays open and advances, multiple selections, and explicit flip and split. |
| Timing | Scalar input clock selector, period in ns, input delay and output delay. Preserve the existing default values for the demo. Validate the clock against the RTL directions and reject a nonpositive period. | Per-port and per-bus overrides, separate min/max delays, output load, input drive or slew, and separate expert P&R and signoff SDC files. |
| Standard-cell library | Dropdown of compatible libraries, with a reason shown for unavailable choices. Default to `sky130_fd_sc_hd` for the existing sky130A example. | Additional verified PDK/library pairs and comparison of estimates across libraries. |
| Floorplan | Core margins in rows/sites or explicit dimensions, PDN preset and adjustable parameters, and a suggested reserve for repair/clock-tree cells. | User-drawn placement exclusion regions, layer-specific routing obstructions and validated buffer placement reserves. |
| Run status | Nonmodal panel with the current stage, progress bar, elapsed time, utilization when available, and **View log**. Keep the latest result visible after completion. | Per-stage history and comparison between runs for the same room. |

Use a typed timing model to generate the SDC and the matching `CLOCK_PORT` and `CLOCK_PERIOD` values
from the same fields. Initial input delays apply to data inputs and output delays to data outputs,
including bus bits, with the existing inout handling. A zero delay is valid and should be shown as
an explicit value. Provide an SDC preview. If advanced overrides are enabled, show the effective
values and prevent them from overriding the fixed outline or pin template. Clock-tree timing, setup
and hold results belong in the run summary, alongside the flow's physical verification results.

## Library selection and floorplanning preview

Use LibreLane's resolved PDK/library settings, including the placement site from the technology LEF,
I/O layers and routing track offsets and pitches from `FP_TRACKS_INFO`. Resolve those in a helper
running under LibreLane's Python environment rather than parsing arbitrary Tcl in the KLayout process.
Check that the library can load its tech LEF, cell LEFs, timing libraries, mapping files and stream-out
views. A library directory or a `config.tcl` alone is insufficient. Show the nominal timing corner
and supply domain so a designer can check compatibility with the analog interface. Pass the selected
library as `--scl` for both the estimate and hardening. When it changes, recheck the pin layer and
track grid and mark the current estimates stale. Preserve any existing pin positions that remain valid.

Draw the preview with temporary KLayout markers that follow the room. Include a short legend and toggles
for the following layers of information.

- **Die and core.** Show the drawn outline, placement core, rows/sites and the edge margin on each side.
  Default margins come from the selected floorplan. Use `CORE_AREA` for explicit margins, with
  `DIE_AREA` remaining the drawn rectangle. Show where a row or site snaps away from the requested edge.
- **Power grid.** Start with the supported vertical straps and a multilayer ring preset. Show strap
  pairs and their layer, width, separation, pitch, and offset. For rings, draw widths, offsets, and
  clearances on both axes. A signal routing cap does not cap the PDN, so show the highest metal used
  by each. Report when a ring, stripe pair, or requested margin cannot fit, or when a planned signal
  pin intersects same-layer power in the preview.
- **Buffer space.** Show discretionary usable area reserved in the estimate for buffers, clock-tree
  cells, and placement growth. Use a separate margin overlay for clearance or a user-drawn keepout.
  LibreLane normally inserts buffers where timing and fanout require them. A hard placement obstruction
  removes sites, including for buffers. A soft placement obstruction is a candidate for keeping an area
  free during initial placement. Verify which later stages can use that area before exposing it as a
  buffer reservation. Keep this experimental option separate from a simple area allowance.

The first preview can draw nominal geometry from resolved settings. Label it **Estimated** and show
which layers are included. Add **Preview generated PDN** later as a partial Classic run through
`OpenROAD.GeneratePDN`, then read the actual OpenDB shape coordinates. Compare that result with
the nominal preview to check offsets, clipping, margins and via connections. The preview should
update when parameters change. Partial runs can be done on demand and cached.

## Sizing strategy

### Estimate the rectangle the user drew

Run mapped Yosys synthesis via Classic through `--to Yosys.Synthesis`. This estimator needs the HDL,
library, synthesis settings and timing inputs. It can run before ports are placed using a compatible
clock/netlist constraint setup. Read `design__instance__area` in µm². Use the selected library's
site size, actual complete rows, core margins, hard obstructions and any supported placement padding
to estimate usable area. For an exact core with rows reported by OpenROAD, run through
`--to OpenROAD.Floorplan` and read the reported core bounds and area. A partial estimate should have
its own run directory and may use a template-free configuration.

Show mapped area, geometric die and core areas, estimated usable site area, and mapped utilization.
Report the assumed reserve separately. Give an actionable result such as required additional core
area, a pin group that cannot fit its edge, or a PDN preset that needs wider margins. A mapped area
larger than the available sites is a clear failure under the current mapping. Utilization below
100% alone leaves uncertainty from tap/endcap cells, buffering, clock trees, pin access and routing.
Keep published utilization recommendations adjustable and calibrate them on real runs. A whole
metal stripe's footprint should only be subtracted from placement area if it also removes sites.

Cache the mapped estimate by HDL and included dependencies, top module, LibreLane/PDK/library
revision, and synthesis-affecting settings. Recompute the geometric calculation after each resize
or margin change. Invalidate or recompute a cached estimate when an input cannot be verified.
An area estimate can appear quickly during room editing after the initial background synthesis.

### Suggest a size before placing ports

Offer **Suggest size** using mapped area and a selectable target utilization. Start from the current
aspect ratio or a user-selected ratio. Convert the implied core size to complete rows/sites, include
margins and PDN fit, and check available pin tracks. Draw the proposed outline over the layout and
show the dimensions. Applying it is an explicit, undoable edit. With fixed pins, flag any that need
moving before application.

LibreLane also supports a relative floorplan using `FP_SIZING=relative`, `FP_CORE_UTIL` and
`FP_ASPECT_RATIO`. Offer this as a way to produce a candidate outline in a separate partial run.
The aspect ratio applies to the core. Hardening still exports the accepted outline using
`FP_SIZING=absolute`, `DIE_AREA` and the strict DEF template. Keep the size suggestion's target
utilization separate from `PL_TARGET_DENSITY_PCT`, which tunes placement inside the chosen core.

### Find the smallest tested candidate

Treat this as a later, bounded exploration. Try a small set of candidate sizes at specified aspect
ratios, with a user-set run budget and search limits. Reject candidates that cannot fit the core,
pins, or power geometry, and progressively evaluate placement, routing, timing and verification.
Use Classic for final pass/fail. Retain the smallest **verified candidate tested** and show its
criteria, results, and effect on the drawn outline. Placement and route success can change
non-monotonically as rows, pin tracks and strap positions change. LibreLane's built-in Optimizing
flow is useful prior art for synthesis exploration and placement trials. Its installed step list
ends at global placement, so a result needs a full Classic verification run.

## Run lifecycle

Use the existing background subprocess and per-run directory. Replace transient status messages
with a persistent panel backed by per-job state. Start with major milestones from the actual step
IDs (synthesis, floorplan and PDN, placement and CTS, routing, signoff, import). Advance based on
completed stages and label the current step. Show indeterminate progress when a step has no
observable completion count. A later structured event wrapper can make this independent of log
format. The progress fraction should describe completed work items rather than predict elapsed time.

Store the settings and pin/geometry snapshot used by each run. If the layout changes mid-run, keep
the previous cell and label the result stale when relevant inputs differ. Preserve partial logs on
failure or cancellation. A cancel action should terminate the process group so OpenROAD and Magic do
not keep running in the background. Closing the panel should leave a job running. Stage the candidate
GDS, check the boundary and fixed pins, then perform in-place replacement in one layout transaction.
Display the signoff summary and any skipped checks.

## Local exploration

The installed LibreLane v3.1.0.dev6 exposes `--scl`, `--to`, relative sizing and explicit core bounds.
The existing 77 × 75 µm sky130A HD encoder with straps completed signoff. It mapped to 560.54 µm² of
cells and had a 3,399.51 µm² core at 16.49% initial utilization. In a separate HD relative floorplan
at a 45% target and square core aspect ratio, OpenROAD reported a 46.335 × 57.055 µm die and a
1,141.09 µm² core, or about 49.1% mapped utilization after floorplanning. This partial run stopped at
floorplan. It provides a sizing candidate whose pin capacity, PDN fit, routing and signoff remain to
be tested. On this PDK installation, selecting HDLL failed before synthesis because LibreLane could
not resolve the library's nominal tech LEF, even though its configuration directory existed.
HVL completed synthesis and fixed floorplanning for the same 77 × 75 µm die. It mapped to
1,334.31 µm² in a 2,656.90 µm² core, about 50.2% utilization, with the `unithv` site and an installed
3.3 V nominal timing corner. That partial result shows the effect of library choice on area and
row geometry. HVL hardening and compatibility with a given analog supply domain still need verification.

The implemented generated-PDN preview read 62 power rectangles from the demo's OpenDB checkpoint.
A 92% linear-size candidate (70.84 × 69 µm) met the template pin and boundary checks with zero routing,
Magic DRC, KLayout DRC and netgen LVS errors. Worst setup slack was +16.782 ns and hold slack was
+0.325 ns in this run. That verifies one smaller candidate for this pin plan.

## Implementation order and acceptance

1. **Rectangle editing and settings.** Reuse the existing room and pin geometry. Support any-edge
   resize before pins and a persistent per-room timing/library dialog. Keep the simple port dropdown
   and existing group entry. Verify save/reopen, undo, multiple rooms, and resize from the bottom
   or left. The existing demo must still harden from the same pins.
2. **Run panel and estimator.** Add stage-based progress and logs, an independent mapped-area run,
   and a live utilization calculation. Verify that estimates can run without placed pins and that
   cancellation, stale inputs and failed verification preserve the previous macro.
3. **Floorplan preview and library discovery.** Draw core and margin overlays, straps/ring and the
   reserve. Check the preview against an actual OpenROAD floorplan and PDN, test a deliberately
   undersized rectangle, and qualify a second library before advertising full hardening for it.
4. **Size suggestions and advanced placement.** Add an undoable suggestion first. Run a small
   sweep of larger and smaller rectangles on the encoder to calibrate PDN, pin and area limits.
   Add the bounded verified-size search and more advanced pin combinations after the fixed-size
   workflow and its estimates are stable.

Exit for the first usable release: start with the example schematic, resize its imported rectangle,
choose a library and timing through dialogs, see the fit and PDN preview before launching a full run,
follow progress, and get a verified GDS back at the selected rectangle's origin.
