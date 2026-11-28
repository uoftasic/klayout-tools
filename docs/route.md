# Click-and-route (`python/route`)

Roadmap Phase 5.3. Wires drawn by hand that follow the cursor (Altium-style), and a router that draws one
connection at a time. The router uses the shared rule table (`pdk_rules`) for width, spacing, and via enclosures.
Each placed leg or automatic route is one undo step.

## In KLayout

Tools > Schematic-driven layout (the layout needs its schematic link, see [sdl.md](sdl.md)), with Check connectivity
or Live connectivity drawing the flight lines. Pick **Route** in the toolbar.

**Wiring by hand** (Altium-style, `route/interactive.py`):

| Do | What happens |
|---|---|
| Click on metal | A wire starts there, on that piece's net and layer (the highest routing layer under the cursor) |
| Move | The wire follows the cursor from the last corner with one 90° bend, in the layer's colour. If neither bend is legal it goes round the obstacle on the same layer; if there is no way, it stops at the wall and turns red. A cursor over a wall snaps to the nearest legal place |
| Hold Ctrl while moving the cursor | Previews a maze route from the last corner to the cursor. The route can change layers to get around obstacles. The search is bounded to keep it interactive. |
| Ctrl+click while wiring | Commits the maze leg as one undo step. A red preview means the leg cannot be committed. |
| Click | Fixes the corner: that leg is inserted (one undo step) |
| Click another point on the same net | Ends the wire at the nearest legal landing on the clicked track or pad, through a via stack if needed. This includes metal already electrically connected to the starting point. |
| `1` `2` `3` (`0`: li) | The next leg on that metal, through the via stack at the last corner (refused where a via would break a rule) |
| `/` or `B` | The bend the other way round |
| Backspace | Takes the last leg back |
| Right click | Ends the wire (the legs stay), staying in Route for the next one |
| Esc | Ends the wire and returns to Select, as KLayout's own drawing tools do (it is Edit > Cancel) |

**Routing by the router:**

| Do | What happens |
|---|---|
| Hold Ctrl over a flight line | Shows the wire and via shapes with both chosen landing points marked |
| Ctrl+click a flight line | Checks and commits the preview as one undo step. If the path changed, shows the new path for another click. |
| Shift+click a flight line | Routes every flight line of its net, shortest first |
| Route all flight lines (Ctrl+Alt+R) | Every flight line of every net, shortest first |
| Maze to Destination | Lock a destination for the active wire and maze-route through cursor waypoints |
| Unroute Branch | Enter Unroute mode, then click a wire or via in the active cell to remove its branch in one undo step |
| Move with Routing | Enter Move Routed mode to nudge or drag a linked device and reconnect its routing |
| Label ports | A label (and pin) for each schematic port on its net's metal, so LVS sees the ports |

`tests/gui` checks the Route keys against KLayout's default shortcuts. Completed wires and automatic routes
refresh SDL connectivity. The router reports residual rule-table violations, and the full PDK decks cover
additional rules.

## Maze routing to a destination

**Maze to Destination** previews two maze-routed legs around a movable waypoint. The first runs from
the last fixed point to the cursor. The second runs from the cursor to a locked same-net pad or track.
Each waypoint click places the first leg and moves the start of the next preview to the new fixed point.

### Interaction

1. In **Route**, click the starting copper and add any manual corners. Invoke **Maze to Destination**
   to arm destination picking. Click a same-net pad or track to lock it. A click on another net or
   empty canvas leaves destination picking active. Find the action under **Tools > Schematic-driven layout**.
2. Move the cursor to steer the junction between the two legs. The first leg has a stronger outline,
   and the continuation has a lighter outline. Markers show the junction and landing.
   Click a waypoint to commit the first leg, including its vias, as one undo step. Keep the destination
   locked and recalculate both legs as the cursor moves from the new fixed point.
3. Click the locked pad or landing area to place the remaining leg and finish. A waypoint leg that reaches
   the destination also finishes the wire and clears the preview. Route is ready for the next wire.
   Esc or right-click cancels the maze interaction. If a leg is blocked or reaches the search limit,
   the status message reports why. A legal first leg can still be placed when the continuation is blocked.

### How the two legs are routed

Destination picking stays inside the active `Wiring` session. The search runs from the last fixed point
to a legal grid node near the cursor, then from that node to legal landings near the locked copper.
Both previews share the junction's point and layer. The continuation accounts for the provisional
first leg's wires and cuts. The search tries nearby junctions on allowed routing layers within grid-size
and expansion limits.

The first leg is cleaned and checked independently so it can be committed on its own. Before committing
a maze click, Route checks against the current geometry. A changed preview at the same cursor position
requires another click. Each committed leg belongs to the active branch. Undo takes back one click at a
time, and Unroute Branch removes the branch.

**Workflow follow-up.** The two-leg route and automatic finish work in hands-on use. Revisit the click
sequence and preview feedback after further use.

## How it routes

`route.Router(layout, cell, table)` extracts the layout (`sdl.check.extract`). For a connection, the metal of the
two pieces is where the route may start and end, and every other shape on a routing layer is an obstacle.

* **Grid.** Nodes every 0.05 um in a window around the connection (3 um margin, widened to 9 and 24 um when
  nothing is found), one plane per routing layer: li, met1, met2, met3 on sky130A (li only to reach li-only
  terminals such as Magic's guard rings: it costs 4 per um), metal1 to metal3 on gf180mcuD.
* **Legal nodes.** A wire is a square of its layer's minimum width moved from node to node. A node is free when it
  is outside every obstacle grown by half the wire and then by the spacing (the wide-metal spacing next to shapes
  wider than the rule's threshold) with round corners: the distance is Euclidean, as the decks measure it, so a
  wire on free nodes keeps spacing and may pass a corner diagonally as close as the rule allows. (Square growth,
  the first version, forbade up to 41 % more at corners: on gf180mcuD, with metal1 spacing 0.23, that left no
  landing at all on a gate contact pad next to its source and drain.) A via node also needs its pads (the larger
  enclosure on all sides) to keep spacing on both layers, and its cut the cut spacing. Two free neighbours are
  joined safely: the pitch is smaller than every grown obstacle, and the wire's squares overlap from node to
  node.
* **Search.** A* from the start piece to the goal piece. Cost per um: 1 in a layer's preferred direction (met2
  vertical, met3 horizontal), 3 across it, 1.5 on met1 either way; 1 per via.
* **Landing.** A route starts and ends where its wire fits inside the metal it lands on, so the two meet without
  a neck. On metal narrower than the wire it may overhang, and the neck that leaves is filled.
* **Clean-up.** Gaps narrower than the spacing between the new metal and the net's own are filled (including
  corner-to-corner gaps, where the fill keeps spacing to every other net). The window is then checked for width and
  space (Euclidean, as the decks measure) before and after. If anything is new, the search runs again with the
  wire kept away from it, up to three times; whatever remains is in `Route.violations`.

```python
import route
router = route.Router(layout, cell, pdk_rules.get("sky130A"))
r = router.route(term_a, term_b, "VOUT", insert=True)            # a flight line's two terminals
r = router.route_to(ring_term, terms["VSS"], "VSS", insert=True)  # to the nearest piece of the net
done, failed = route.route_opens(layout, cell, sidecar, table)    # every flight line, shortest first
route.label_ports(router, route.net_terminals(layout, cell, sidecar, table), ports)
```

## Tested on

`tests/route/test_designs.py` builds each reference design from its placement only (its `layout.py`, with the
script router off), routes every flight line, ties the guard rings that are not schematic devices to their nets
with `route_to` (one click each), and labels the ports. All four come out with no opens or shorts, clean in the
PDK's KLayout deck and in Magic, and matching in KLayout LVS and netgen:

| Design | Connections | Time to route |
|---|---|---|
| 5T OTA, sky130A | 17 | 0.7 s |
| 5T OTA, gf180mcuD | 17 + 3 ring ties | 0.6 s |
| LDO, sky130A (PWR_FINGER pass device, poly divider) | 24 + 1 ring tie | 5 s |
| Buck power stage, sky130A (two PWR_FINGER switches, drivers) | 66 | 32 s |

`tests/route/test_maze.py` checks the engine on small hand-drawn cells. `tests/route/test_wiring.py` checks hand
wiring: the L, the bend flip, the detour, layer changes, finishing through vias, taking a leg back; and the sky130A
OTA wired entirely by clicks (start on one end of each flight line, click the other end, going up a layer or
clicking one corner first when that does not reach): all 17 connections, clean in both DRCs, matching in both LVS
engines. On gf180mcuD the same greedy clicking wires 16 of 17 legally and leaves TAIL with no way in (its wider
metal1 spacing; a person would take a different path or Ctrl+click first). `tests/gui` runs the tool under Xvfb:
a Ctrl+click routes one flight line and undo takes it back, a wire drawn by hand closes a cut track, Route all
closes every open.

## Why not klink's router

[klayout-klink](https://github.com/klinkdev2026/klayout-klink) (Apache-2.0, alpha, read at `34fd8d8`) carries two
FlexDR-style detailed routers (`routing/backends/flexdr`, `pnr_multilayer`). They route many nets at once on
uniform tracks, with an optional Rust kernel, and their own notes say spacing, parallel-run and min-area rules are
not modelled yet ("DRC stays OUT"). Click-and-route needs the opposite: one connection at a time, from off-grid
analog terminals (Magic's S/D strips, gate bars, PWR_FINGER buses), legal against our rule table at every step.
A small maze router on the rule table was less work than adapting it.

## Small metal

A pad no wire landed on can stay under its layer's minimum area: Magic's gate contacts are such pads until
something lands on them, and gf180mcuD's `pfet_03v3` keeps two (one alone breaks its implant rules), so a route
uses one and leaves the other. Tools > Schematic-driven layout > **Grow small metal to minimum area**
(`route.fix_min_area`) extends every such piece on one side, the first of the four where the extension adds no
spacing, width or notch error, into the top cell (one undo step); a piece with no room is reported.

Follow-up: review minimum-area gate pads on the unrouted hierarchical inverter. The pinned decks report
`m1.6` on sky130A and `M1.3` on gf180mcuD before routing supplies more metal. Study whether safe pad growth
belongs in the PCell, at route completion, or in the existing Grow small metal command. Check the result
against adjacent source and drain spacing and both LVS engines.

## Not yet

* Wire width per net class (power nets wider; the rule table's EM data would give it), and VIA_STACK arrays
  where a wide wire changes layer.
* Differential and paired routing, symmetric routes.
* A route is not yet tied to its connection: after an ECO, routes of a changed net are not ripped up.
* Long connections across big designs are slow (the buck's 66 connections take 32 s); the grid could be
  non-uniform (shape edges and track lines only).

## Flight lines to pin access

SDL uses points inside device geometry to identify extracted nets. A MOS gate is probed on the channel,
while the flight line uses a separate canvas endpoint. Displayed access uses explicit pins backed by
routing metal, existing tracks in the parent cell, and connected pads or tracks on geometrically probed
devices. The live check uses the distance between the closest candidate centres to build the spanning tree.
When a piece has no candidate wide enough for a wire, the line ends at its electrical probe and SDL
marks the missing access in orange.

Ctrl-hover and click use the displayed lines for hit testing. Preview, click, and Route all start their
search near the displayed endpoints and expand the search window when needed. The router can land on
another pad of the same extracted piece within the window. The preview highlights the actual landings.

## Unroute and drag

### Unroute Branch

Choose **Unroute** in the toolbar or **Tools > Schematic-driven layout > Unroute Branch**, then click a visible
wire or via to remove its branch.
Each click removes the branch's wires, via cuts, and pads together and refreshes the flight lines.
KLayout Undo restores it. Press Esc or right-click to return to Select. Branch ownership is written on
shapes created by manual wiring and automatic routing and survives GDS and OASIS save and reopen.

If a later branch touches metal that this branch added beyond existing copper, remove the attached branch
first. This keeps the shared trunk in place while its branches are in use. For earlier or imported layouts
with untracked metal, use KLayout's normal selection and delete tools.

### Move Routed

Choose **Move Routed** in the toolbar or **Tools > Schematic-driven layout > Move with Routing**.
Drag a linked device, or click it once and move the cursor to preview its new placement. Click to drop.
Use the arrow keys to nudge the preview by one manufacturing-grid step, Shift+arrow for ten, and Enter
to place. Esc or right-click cancels the pending move.

**Verification deferred.** The GUI fixture exercises nudge, drag, and Undo. Working layouts still need
validation, including blocked drops and full deck checks on the resulting geometry.

The 5T OTA spot checks used layouts rebuilt with `tests/route/test_designs.py` so the copper carried
branch tags. Moving sky130A XM3 by +0.30 µm in X and gf180mcuD M4 by −0.30 µm in Y passed KLayout and
Magic DRC and KLayout LVS. Other moves that passed preview checks produced Magic spacing markers,
including `met1.2` on sky130A and `DF.3a` and `M1.1` on gf180mcuD.

The preview first tries extensions to the device's owned routing. If that fails, it can replace attached
leaf branches while keeping shared trunks. Replacement copper is shown in yellow and the old branches
to be removed in gray. The router checks the result on a copy of the layout, and a blocked drop leaves
the preview pending. Shift+Enter explicitly places a device with open connections if the placement itself
passes the overlap, routing spacing, and short checks. A successful placement and its route changes are
one undo step. Full PDK decks cover additional placement rules and can flag moves that pass the preview.
Whole-net unroute, trimming obsolete wire stubs, and ECO rip-up are follow-ups.

### Editing regression checks

The headless tests cover waypoint insertion, pad completion, blocked continuations, branch ownership,
and blocked moves. The KLayout GUI test exercises the menu actions and restores geometry after Undo.
From the repository root in the test container:

```sh
PDK=sky130A KMP_PDK=sky130A QT_QPA_PLATFORM=offscreen \
  python3 -m unittest -v tests.route.test_wiring.TestWiring \
  tests.route.test_maze tests.route.test_move tests.gui.test_sdl_gui
```
