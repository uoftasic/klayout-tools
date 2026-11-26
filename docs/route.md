# Click-and-route (`python/route`)

Roadmap Phase 5.3. Wires drawn by hand that follow the cursor (Altium-style), and a router that draws one
connection at a time: the two pieces of a net at the ends of an `sdl` flight line, or a terminal to the nearest
piece of its net. Both are legal by construction against the shared rule table (`pdk_rules`), and every leg or
route is one undo step.

## In KLayout

Tools > Schematic-driven layout (the layout needs its schematic link, see [sdl.md](sdl.md)), with Check connectivity
or Live connectivity drawing the flight lines. Pick **Route** in the toolbar.

**Wiring by hand** (Altium-style, `route/interactive.py`):

| Do | What happens |
|---|---|
| Click on metal | A wire starts there, on that piece's net and layer (the highest routing layer under the cursor) |
| Move | The wire follows the cursor from the last corner with one 90° bend, in the layer's colour. If neither bend is legal it goes round the obstacle on the same layer; if there is no way, it stops at the wall and turns red. A cursor over a wall snaps to the nearest legal place |
| Click | Fixes the corner: that leg is inserted (one undo step) |
| Click on the net's other metal | Ends the wire there, on any layer: on this layer where the wire fits, else through a via stack down or up, at the nearest legal place on that piece |
| `1` `2` `3` (`0`: li) | The next leg on that metal, through the via stack at the last corner (refused where a via would break a rule) |
| `/` or `B` | The bend the other way round |
| Backspace | Takes the last leg back |
| Right click | Ends the wire (the legs stay), staying in Route for the next one |
| Esc | Ends the wire and returns to Select, as KLayout's own drawing tools do (it is Edit > Cancel) |

**Routing by the router:**

| Do | What happens |
|---|---|
| Hold Ctrl over a flight line | Shows the route the router would draw |
| Ctrl+click a flight line | Routes it |
| Shift+click a flight line | Routes every flight line of its net, shortest first |
| Route all flight lines (Ctrl+Alt+R) | Every flight line of every net, shortest first |
| Label ports | A label (and pin) for each schematic port on its net's metal, so LVS sees the ports |

None of these keys is bound in KLayout's default shortcuts (Space, `+` and `-` keep their meaning: next item,
hierarchy levels); `tests/gui` checks this against KLayout's own table. Every wire and route is legal by
construction (below), and after each one the connectivity check runs again.

## How it routes

`route.Router(layout, cell, table)` extracts the layout (`sdl.check.extract`). For a connection, the metal of the
two pieces is where the route may start and end, and every other shape on a routing layer is an obstacle.

* **Grid.** Nodes every 0.05 um in a window around the connection (3 um margin, widened to 9 and 24 um when
  nothing is found), one plane per routing layer: li, met1, met2, met3 on sky130A (li only to reach li-only
  terminals such as Magic's guard rings: it costs 4 per um), metal1 to metal3 on gf180mcuD.
* **Legal nodes.** A wire is a square of its layer's minimum width moved from node to node. A node is free when it
  is outside every obstacle grown by the spacing (the wide-metal spacing next to shapes wider than the rule's
  threshold) plus half the wire, so a wire on free nodes keeps spacing. A via node also needs its pads (the
  larger enclosure on all sides) to keep spacing on both layers, and its cut the cut spacing. Two free neighbours
  are joined safely because every grown obstacle is wider than the pitch.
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

## Not yet

* Wire width per net class (power nets wider; the rule table's EM data would give it), and VIA_STACK arrays
  where a wide wire changes layer.
* Differential and paired routing, symmetric routes.
* A route is not yet tied to its connection: after an ECO, routes of a changed net are not ripped up.
* Long connections across big designs are slow (the buck's 66 connections take 32 s); the grid could be
  non-uniform (shape edges and track lines only).
