# Click-and-route (`python/klayout_tools/route`)

Wires drawn by hand that follow the cursor (Altium-style), and a router that draws one
connection at a time. The router uses the shared rule table (`klayout_tools.pdk`) for width, spacing, and via enclosures.
Each placed leg or automatic route is one undo step.

## In KLayout

The layout needs its schematic link (klayout-tools > Import schematic, see [schematic.md](schematic.md)), with Check
connectivity or Live connectivity drawing the flight lines. Pick **Route** in the toolbar. The other routing tools
are in **klayout-tools > More tools > Route** and in the Layout sidebar's **Route** folder.

**Wiring by hand** (Altium-style, `route/interactive.py`):

| Do | What happens |
|---|---|
| Click on metal | A wire starts there, on that piece's net and layer (the highest routing layer under the cursor) |
| Move | The wire follows the cursor from the last corner with one 90° bend, in the layer's colour. If neither bend is legal it goes round the obstacle on the same layer; if there is no way, it stops at the wall and turns red. A cursor over a wall snaps to the nearest legal place |
| Hold Ctrl while moving the cursor | Previews a maze route from the last corner to the cursor. The route can change layers to get around obstacles. The search is bounded to keep it interactive. |
| Ctrl+click while wiring | Commits the maze leg as one undo step. A red preview means the leg cannot be committed. |
| Click | Fixes the corner: that leg is inserted (one undo step) |
| Click another point on the same net | Ends the wire at the nearest legal landing on the clicked track or pad, through a via stack if needed. This includes metal already electrically connected to the starting point. |
| `V`, Shift+`V` | Fixes the corner at the cursor, places a via there and goes on one metal up (Shift: down). The leg and its via are one undo step. Where there is no such layer, or the via would be too close to something, nothing is placed and the status bar says why (`met2 space 0.05 (min 0.14)`) |
| `1` `2` `3` (`0`: li) | The next leg on that metal, through the via stack at the last corner (refused where a via would break a rule) |
| `/` or `B` | The bend the other way round |
| `A` | 45° bends instead of right angles, and back; the status bar shows which. Kept for the next wires, like the width (see [45° bends](#45-bends)) |
| `[` `]` | The wire one step narrower or wider (see [Wire width](#wire-width)) |
| Backspace | Takes the last leg back |
| Right click | Ends the wire (the legs stay), staying in Route for the next one |
| Esc | Ends the wire and returns to Select, as KLayout's own drawing tools do (it is Edit > Cancel) |

While a wire is being drawn, the places where its metal may not go on the active layer are shaded red: the metal of
other nets grown by the spacing it asks for, with round corners as the DRC decks measure. That is 0.14 µm for sky130A
met1 and 0.28 µm next to wide metal, more around MIM capacitors on their bottom plate's metal. The wire's own net is not
shaded. A wire may touch the edge of the shading, so its outline shows the room there is. The shading and the router use
the same obstacles and distances (`maze.Router.walls`); it changes with the layer and the wire's width, and goes when
the wire ends. Where a wall stops the wire, a red line shows the gap that is left and a label its value and the
minimum: `met1 space 0.14 (min 0.14)`.

The shading is a see-through tint, so the layers under it stay readable; it is brighter over a dark background. With
**See-through shading** in **klayout-tools > More tools > Route** off it is a red pattern, as KLayout fills its layers,
which stands out more over dense metal. The choice also holds for the shading in
[KLayout's own tools](#spacing-in-klayouts-own-tools), is kept between sessions, and can be changed in the middle of a
wire. The pattern also takes over where the tint can't be drawn (`route.shade`). Pictures saved with KLayout's
**Screenshot** show the pattern but not the tint, which lies over the drawing.

In the open a wire moves in steps of 0.05 µm. Beside a wall it goes on to where the spacing is just kept, on the
manufacturing grid (0.005 µm): move the cursor onto the wall, or to within half the last step of that place. The run
beside the wall lies there over its whole length, and the next leg goes on from there, so a wire can be drawn along
other metal at the exact minimum, wide metal and MIM capacitors included. The same holds for legs with 45° bends. What
stays on the 0.05 µm steps: vias, the maze route on Ctrl, and a run that starts away from the wall, straight along it.
Where a gap is so narrow that no step lies in it, the wire does not go in.

### 45° bends

With `A` switched on, a leg is a straight run and a 45° stretch to the cursor; `/` or `B` puts the stretch first. Where
neither order is legal the leg has right angles as before, and goes round an obstacle with them.

- sky130A's li takes right angles only (Magic's deck), and the status bar says so. Every other routing metal of the two
  PDKs can be at 45°.
- The stretch is at least the wire's width across, with its corners on the manufacturing grid.
- Two 45° wires side by side keep 1.21 times the spacing, because Magic asks for that much
  ([finding 45](../reference/upstream-findings.md)). Everywhere else the distance is the rule's.
- Where a stretch leaves the side of a pad or a wire, the sharp notch beside it is filled with a small triangle so that
  the spacing holds. In a crowded place Magic's `drc(full)` can still report a spacing error there that the KLayout deck
  does not find: 13 reports in 4,338 legs with a 45° stretch drawn at random (Magic 8.3.706).

The maze route on Ctrl, Route all and the other tools draw right angles only. They keep the 45° stretches that are
there, measure from the stretch itself and connect to it. Move with routing extends such a wire or cuts it square.
Drag Segment moves the runs that don't meet a 45° stretch, and Unroute branch removes the wire.
Unroute connection refuses it.

**Routing by the router:**

| Do | What happens |
|---|---|
| Hold Ctrl over a flight line | Shows the wire and via shapes with both chosen landing points marked |
| Ctrl+click a flight line | Checks and commits the preview as one undo step. If the path changed, shows the new path for another click. |
| Shift+click a flight line | Routes every flight line of its net, shortest first |
| Route all flight lines (Ctrl+Alt+R) | Every flight line of every net, shortest first. For one that fails, the wires around its ends are taken out and routed again in other orders, and kept when fewer flight lines stay open. A net whose search reached its limit is searched further once the others are routed |
| Maze to destination | Lock a destination for the active wire and maze-route through cursor waypoints |
| Unroute branch | Enter Unroute mode, then click a wire or via in the active cell to remove its branch in one undo step; Shift+click removes its whole net |
| Unroute connection | The same Unroute mode, but a click removes only the stretch between the wire's two nearest junctions, whatever order its branches were drawn in (see [Unroute a connection](#unroute-a-connection)) |
| Unroute shorted nets | Remove the routing of every net Check connectivity finds shorted: the rip-up after an ECO |
| Remove stubs | Remove router-drawn metal and vias that connect nothing (dead ends); Ctrl+click in Unroute for the ones near the click |
| Make wiring editable | Give wiring the Route tool didn't draw (a design script's, or drawn by hand) branch tags, so moves and unrouting work on it |
| Reconnect floating rings | Route every guard ring the connectivity check finds floating back to the body net of the devices inside it ([generators.md](generators.md#guard_ring)) |
| Reconnect changed devices | After devices were drawn again with other contacts (another size, a fold, an update from the schematic) or moved without their wires: cut the wires that no longer fit and route those connections again ([Reconnect changed devices](#reconnect-changed-devices)) |
| Move with routing | Enter Move Routed mode to nudge or drag a linked device and reconnect its routing |
| Fix antennas with jumps | Next to each gate whose antenna ratio is too high, a jump to the metal above ([Fix antennas](#fix-antennas)) |
| Label ports | A label (and pin) for each schematic port on its net's metal, so LVS sees the ports. A port that already has its label on metal (a cell template's pin) gets no second one; if that metal is not connected to the net, the message names the port |

`tests/gui` checks the Route keys against KLayout's default shortcuts. Completed wires and automatic routes
refresh SDL connectivity. The router reports residual rule-table violations, and the full PDK decks cover
additional rules.

## Spacing in KLayout's own tools

KLayout's Box, Polygon, Path, Instance, Move and Partial tools get the same feedback as the Route tool, in any layout
whose technology is sky130A or gf180mcuD, with or without a schematic link (`route.clearance`, `route.native_ui`):

- **Shading.** While a shape on one layer is drawn, moved or stretched, the places where it may not go are shaded: what
  is on that layer grown by its spacing rule, the wide-metal one included. MIM capacitors count on their plate's metal.
- **Gaps.** Where the shape is too close to something, a red line shows the gap and a label its value and the minimum:
  `met2 space 0.10 (min 0.14)`. A device or another cell is checked on its wells, diffusion, poly and metals together,
  and gets these lines without the shading. Up to four gaps are shown, those that miss the most first.
- **Flight lines.** With flight lines on the screen, those that end on a moved device follow it. A line that ends on a
  wire stays there, as KLayout's Move leaves the wires behind; [Move with routing](#move-routed) takes them along. After
  the move the connectivity is checked again, whether Live connectivity is on or not.

What the shape touches is taken as one piece with it, so its shading goes: a box drawn onto a wire of another net is a
short, which the flight lines and LVS tell, not a spacing error. Each layer is taken by itself, so rules between layers
(poly to diffusion, enclosures) are left to [Live DRC](live-drc.md). Nothing snaps and nothing is refused.

Zoomed out past 0.2 µm a pixel, only the flight lines follow. Nothing is shown for more than 5,000 moving shapes or
20,000 shapes of the layer on the screen. **Show spacing while editing** in **klayout-tools > More tools > Route**
switches all of it off and on; the choice is kept between sessions.

`tests.route.test_clearance` puts 150 random boxes and wires on each of 9 layers of the 5T OTAs of both PDKs: a gap is
reported exactly where KLayout's own spacing check finds one. `tests.gui.test_native_gui` uses each tool with the mouse
in both PDKs. Boxes drawn on the 5T OTA with their side on the edge of the shading (li, met1, met2; metal1 to metal3) are
clean in KLayout and Magic DRC, and 5 nm closer both report every one. A mouse step takes 2 ms with a transistor of the 5T OTA and 21 ms with the buck's low-side PWR_FINGER
(under Xvfb, KLayout 0.30.14).

## Routing order

**klayout-tools > More tools > Route > Routing order...** sets which nets **Route all flight lines** routes
first. The link's nets are listed on the left; the priority groups on the right, like a layer list. Select nets
and press **Top priority →** (a new group 1), **New group below →**, or **Add to group →** (the group selected on
the right); **Move group up** and **down** reorder; **← Unassign** sends nets (or a whole group) back. Route all
routes group 1's flight lines first, then group 2's, and so on, then the nets in no group; within a group, the
shortest flight line first, as without groups. The groups are stored in the link (`route_priority`), so they
apply to every later Route all; `maze.route_opens(..., priority=[[...], ...])` overrides them in a script.

## Wire width

Every wire is drawn at its layer's minimum width unless a route width is set (RTE-11). In **Route**, `]` and `[`
step it up and down the ladder 0.3, 0.4, 0.5, 0.75, 1, 1.5, 2, 3, 4, 5, 7.5, 10, 15, 20 µm (below 0.3 comes the
minimum again); **klayout-tools > More tools > Route > Route width...** sets any value, 0 for the minimum. The
status bar shows the width. It applies to the wire being drawn (the next leg; legs already placed keep theirs),
to Ctrl+click and Shift+click on a flight line, and to **Route all flight lines**.

What changes with the width:

* The width is snapped up to twice the manufacturing grid, so both edges stay on it, and a layer whose minimum
  is wider keeps its minimum (met3 on sky130A is 0.3 µm).
* Free nodes, landings and the clean-up are sized from the wire. A wire as wide as the layer's wide-metal
  threshold (3.5 µm on sky130A, 10.5 µm on gf180mcuD) keeps the wide spacing from everything.
* A layer change is a via array: the most cuts that fit inside the narrower of the two wires with the cut's
  enclosure (VIA_STACK's fit), at the cut spacing; from 4 × 4 cuts on gf180mcuD at the array spacing (`V1.2b`,
  0.36 µm), or fewer cuts at the normal spacing when those are more. When two layer changes of one route
  come close (a wide wire going down and up again at neighbouring corners), the second array leaves out the cuts
  that would come closer than the cut spacing to the first, and the route's cut spacing is checked with the rest.
* Width checks still use the layer's minimum.
* The width is kept on the branch's shapes (GDS property 127, `core.props.ROUTE_WIDTH`), so **Move with
  routing** joins a net again at the widest width its branches were routed at.

```python
router = route.Router(layout, cell, table, width=1.0)          # every route 1 um wide
r = router.route(a, b, "VDD", insert=True, width=2.0)          # or one route
done, failed = route.route_opens(layout, cell, sidecar, table, nets=["VDD", "VSS"], width=1.5)
```

Checked (`tests/route/test_width.py`): wires drawn at their width, 3 × 3 cuts for a 1 µm met1-met2 change,
cuts enclosed by both metals, a 4 µm wire 0.28 µm from a thin wire of another net (sky130A's wide spacing),
the width on the branch and in hand wiring. Routes at 0.6, 1 and 2.5 µm through two layer changes are clean in
the PDK's KLayout deck and in Magic on sky130A and gf180mcuD (the 2.5 µm one on gf180mcuD broke `V1.2b` and
`V2.2b` until the array spacing was in the rule table).

A wire routed at a width (Route all, Ctrl+click, Shift+click, a room or device connected again) is narrower where it
does not fit, mostly at device pins, as described next; a wire drawn by hand keeps its width until you change it.

## Net rules

Supplies and other power nets can be wide, and a high-voltage net far from its neighbours, without setting the route
width each time (RTE-7). **klayout-tools > More tools > Route > Net rules…** lists the net classes of the schematic's
[constraint file](constraints.md): select nets on the left, press **New class with the selected nets** and fill in what
the class needs; an empty field is the PDK's minimum.

| Field | The router |
|---|---|
| Width | draws the net's wires this wide |
| Spacing | keeps them this far from other nets, and other nets' wires this far from them |
| Cuts per via | uses at least so many (in a square array: 2 to 4 give 2 × 2) |

**Save** writes the net classes into `<design>.constraints.yaml` next to the schematic and leaves the rest of the file
as it is. You can also write them there by hand.

* **Where there is no room** the wire steps down, in up to four widths, to the layer's minimum, and its spacing and vias
  to the PDK's rules. Device pins are often narrower, or closer together, than such a wire, so this is usual for the
  last stretch. The router goes some way round to avoid it elsewhere. A rule never costs a connection: what routes
  without one routes with it. The status bar says how much of each net is under its rule, and
  [Check connectivity](constraints.md#the-checker-mat-2) lists where.
* **With a route width set**, a net gets the wider of the two.
* **Followed by** Route all flight lines, Ctrl+click and Shift+click on a flight line, Reconnect room and Reconnect
  changed devices. **Move with routing** joins a net at the width its wires have, and steps down the same way.
* **Wires drawn by hand** start at the class's width where it fits under the click, else at the minimum with the rule in
  the status bar; `[` and `]` stop at it. Spacing and cuts are up to you there.
* **A constraint file with mistakes** stops the router, and the status bar says what is wrong: a supply drawn thin for a
  typing error would be easy to miss.
* A wire that changes its width is several legs of one branch, each with its own width, so Drag Segment, Unroute and the
  other tools work on it.

```python
from klayout_tools.route.rules import Rule
rules = {"VDD": Rule(width=2.0, vias=4), "SW": Rule(spacing=0.6)}                # or rules.of_layout(sidecar, gds)
done, failed = route.route_opens(layout, cell, sidecar, table, rules=rules, taper=True)
sum(r.narrow for r in done if r.net == "VDD")                                    # um of VDD under its rule
```

`taper=True` also lets a wire at the plain `width` step down; without it such a wire has to fit all the way.

Checked (`tests/route/test_rules.py`, `tests/gui/test_rules_gui.py`): wires through random metal with random rules
clean in both decks on both PDKs, and connected wherever the plain router connects; the OTA on both PDKs with 2 µm
supplies clean in both decks, every run and corner of it dragged and its devices moved with the net still whole. The
buck routes all 66 connections with 2 µm supplies, clean in both sky130A decks. Before,
such a width left 8 of the LDO's 9 supply connections open.

## Trunks

**klayout-tools > More tools > Route > Trunk with taps** draws a supply line in two clicks and joins every pin of its net
to it (RTE-7, `route/trunk.py`).

| Do | What happens |
|---|---|
| Click | The line starts there. The first time, the net is that of the metal under the cursor; on empty space you are asked, with the nets that have a width first. `N` chooses another net |
| Move | The line follows straight across or up, in its metal's colour, with a dashed line from each piece of the net that will be joined. Red: something is in the way, and the status bar says what |
| Click again | Draws the line and its taps, in one undo step. On red nothing is drawn |
| Shift+click a wire | Joins the pins of its net to that wire, which can have corners. A wire on no pin yet gets the chosen net |
| `1` to `6` | The line on that metal, also one the router leaves out by itself (met4 and met5, metal4 and metal5), up to the layout's highest. The same key again: by direction (across on met3, up on met2) |
| `[` `]` | The line narrower or wider; the taps keep the net's width |
| Right click, Esc | Cancel the line; then back to Select |

The line and the taps are as wide as the net's [rule](#net-rules) or the route width, whichever is more, and a tap gets
narrower where it does not fit. Every piece of the net (pins that are joined already count as one) gets a tap of its own,
the nearest first, and each ends on the trunk itself and not on another tap, so that one pin's current does not run
through another's wire. A piece with no such way is joined to the nearest wire of the net; one with no way at all stays
open, and the status bar names its pin and the reason.

Trunks can be drawn before or after **Route all**; a line can't cross wires of other nets on its own metal. The trunk
and its taps are ordinary wires: **Drag Segment** moves the trunk with the taps on it, and **Unroute** takes either
out. Guard rings that no pin is on are not joined; **Reconnect floating rings** does that.

```python
from klayout_tools.route import trunk
t = trunk.Trunk(layout, cell, sidecar, table, "VDD", rules=rules)
result = t.draw(t.line("met3", db.DPoint(0, 30), db.DPoint(60, 30)))          # .taps, .others, .failed
```

Checked (`tests/route/test_trunk.py`, `tests/gui/test_trunk_gui.py`): 2 µm supply trunks on the OTA on both PDKs, also
on the two top metals, with the rest routed by Route all, clean in both decks; a trunk dragged with its taps; lines
across other nets, and pins with no way out, refused or named. The buck's 34 supply pieces are tapped in about 6 s, and
it and the LDO are clean in both sky130A decks.

## Shields

**klayout-tools > More tools > Route > Shield a net…** fills the free space beside a sensitive net's wires with metal of a
quiet net, on the same layer and on both sides, and joins each piece to that net (RTE-7, `route/shield.py`). Use it after
**Route all**.

Choose the net (the selected wire's is offered) and what to shield it with (the net of the bodies, VSS mostly). **All in
the constraint file** draws every [`shield`](constraints.md) entry, on the layers it names. One undo step each. The status
bar says how much of a 0.6 µm band beside the wires is now shield, by layer: the measure the constraint checker uses, which
asks for 60 %.

* The shield is drawn where there is room: it keeps the spacing of every rule to other nets, and the net's own
  [spacing rule](#net-rules) to the net itself. Wires packed between others, pins and the metal inside devices stay
  unshielded. To leave room, give the net a spacing rule before routing.
* A piece that no wire can reach is left out, because floating metal would couple the net to what lies behind it. The
  status bar counts those.
* The shield is ordinary metal of the quiet net and adds capacitance to the net it guards.
* It does not move with the wires. After a change, run it again: the old shield of that net is replaced. **Remove its
  shield** takes it out.
* Shields lie beside the wire, not above or below it.

```python
from klayout_tools.route import shield
result = shield.shield(layout, cell, sidecar, table, "VOUT", "VSS", rules=rules)      # .coverage, .left
```

Checked (`tests/route/test_shield.py`, `tests/gui/test_shield_gui.py`): VOUT of the OTA on both PDKs, also with a spacing
rule; and, one after another in one layout, the signal nets of the OTA, seven nets of the LDO and five driver nets of the
buck. No opens or shorts, clean in the PDK's KLayout deck and in Magic. Metal 2 reaches 42 to 80 % and metal 1, among the
pins, from nothing at the OTA's gates on gf180mcuD to 68 %.

## Maze routing to a destination

**Maze to destination** previews two maze-routed legs around a movable waypoint. The first runs from
the last fixed point to the cursor. The second runs from the cursor to a locked same-net pad or track.
Each waypoint click places the first leg and moves the start of the next preview to the new fixed point.

### Interaction

1. In **Route**, click the starting copper and add any manual corners. Invoke **Maze to destination**
   to arm destination picking. Click a same-net pad or track to lock it. A click on another net or
   empty canvas leaves destination picking active. Find the action under **klayout-tools > More tools > Route**.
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
time, and Unroute branch removes the branch.

**Workflow follow-up.** The two-leg route and automatic finish work in hands-on use. Revisit the click
sequence and preview feedback after further use.

## How it routes

`route.Router(layout, cell, table)` extracts the layout (`schematic.check.extract`). For a connection, the metal of the
two pieces is where the route may start and end, and every other shape on a routing layer is an obstacle.

* **Grid.** Nodes every 0.05 um in a window around the connection (3 um margin, widened to 9 and 24 um when
  nothing is found), one plane per routing layer: li, met1, met2, met3 on sky130A (li only to reach li-only
  terminals such as Magic's guard rings: it costs 4 per um), metal1 to metal3 on gf180mcuD. A link with a MIM
  capacitor adds the metals up to its top-plate terminal (met4 for sky130A's `cap_mim_m3_1`, met5 for
  `cap_mim_m3_2`, metal4 and metal5 for gf180mcuD's `cap_mim_2p0fF`; the rule table's `MIM_TOP`), and a link with an
  RTL block the next metal up for its supply pins. Check connectivity, the Route tool and Route all use the same
  metals, up to the layout's highest one when it has [limits](live-drc.md#layout-limits).
* **Legal nodes.** A wire is a square of its layer's minimum width moved from node to node. A node is free when it
  is outside every obstacle grown by half the wire and then by the spacing with round corners: the distance is
  Euclidean, as the decks measure it, so a wire on free nodes keeps spacing and may pass a corner diagonally as close
  as the rule allows. Next to the parts of a shape that are wide (over 3 µm on sky130A, over 10 µm on gf180mcuD, in
  both directions) it is the wide-metal spacing, also where the shape reaches out of the search window. (Square growth,
  the first version, forbade up to 41 % more at corners: on gf180mcuD, with metal1 spacing 0.23, that left no
  landing at all on a gate contact pad next to its source and drain.) A via node also needs its pads (the larger
  enclosure on all sides) to keep spacing on both layers, and its cut the cut spacing. Two free neighbours are
  joined safely: the pitch is smaller than every grown obstacle, and the wire's squares overlap from node to
  node.
* **MIM capacitors.** Near a MIM capacitor the metal of its bottom plate and the cuts have larger spacings than
  elsewhere (`MIM_KEEPOUT` in the rule table: capm.2b, capm.5, capm.8 and capm.11 and the same for cap2m on sky130A,
  MIMTM.1 to MIMTM.3 and MIMTM.5 on gf180mcuD). Another net's wire on that metal passes 1.34 um from the capacitor on
  sky130A and 2.26 um on gf180mcuD, and no cut lands on or beside a capacitor. The capacitor's own net is routed to
  the contact strip on the metal above the plate, and lands on the plate's own metal only when there is no other way.
  By hand, a wire of that net may pass close to its plate on the way; the leg that finishes the wire has to join the
  plate or keep away, and the Route tool names the rule otherwise. Leave the plate straight, not along its edge. Grow
  small metal, Drag Segment and Move Routed check the same distances.
* **Search.** A* from the start piece to the goal piece. Cost per um: 1 in a layer's preferred direction (met2
  vertical, met3 horizontal), 3 across it, 1.5 on met1 either way; 1 per via.
* **Long searches** (RTE-6, `route/guide.py`). Without obstacles in the way that estimate is good; across a cell it
  sends the search into every pocket. A search that is not done after 20,000 steps (`maze.GUIDE_AFTER`) works out the
  distance to the goal round the obstacles, on blocks of 4 x 4 nodes, and goes on with that. A goal that no block path
  reaches is given up at once.
* **Route all** extracts the layout before the first wire and after the last. In between it keeps track of which pieces
  each wire joins (`route/joined.py`) instead of extracting again after every one.
* **Landing.** A route starts and ends where its wire fits inside the metal it lands on, so the two meet without
  a neck. On metal narrower than the wire it may overhang, and the neck that leaves is filled.
* **Clean-up.** Gaps narrower than the spacing between the new metal and the net's own are filled (including
  corner-to-corner gaps, where the fill keeps spacing to every other net), and so are gaps under the wide-metal
  spacing beside the net's own wide metal, a capacitor's plate for example, and holes under the minimum area
  (sky130A). The window is then checked for width, space (Euclidean, as the decks measure), wide-metal spacing and
  small holes before and after. If anything is new, the search runs again with the wire kept away from it, up to
  three times; whatever remains is in `Route.violations`.

```python
import route
router = route.Router(layout, cell, klayout_tools.pdk.get("sky130A"))
r = router.route(term_a, term_b, "VOUT", insert=True)            # a flight line's two terminals
r = router.route_to(ring_term, terms["VSS"], "VSS", insert=True)  # to the nearest piece of the net
done, failed = route.route_opens(layout, cell, sidecar, table)    # every flight line, shortest first
route.label_ports(router, route.net_terminals(layout, cell, sidecar, table), ports)
```

### A connection that fails

Route all draws one connection at a time, so a wire drawn early can close in a contact that is still to be routed: next
to a sky130A transistor with two or more fingers at L up to 0.25 um there is room for one wire beside each gate contact.
When a connection fails, Route all takes out the wires it drew itself, in the same run, on that net and on the nets
around the connection's two ends, and routes them again (RTE-17, `maze.route_opens`):

- in up to eight orders, that net first and then shuffled (the same orders every time);
- with steps that leave no track free beside another net's contact costing more, so wires keep off contacts where there
  is room;
- the first order that leaves fewer flight lines open is kept. Without one, every wire goes back as it was, and after
  three such connections Route all stops trying.

Wires that were there before the run stay, and so do nets of an earlier group of the [routing order](#routing-order).
Route all without failures draws the same wires as before. Of 144 single sky130A transistors (n- and p-channel, L 0.15
to 1 um, 2 to 6 fingers) 32 used to end with an open gate or source, and 24 of 72 inverters, with searches of 60,000
steps; now none does. gf180mcuD has more room and needed none of this.

Where a wire lands on the corner of a narrow gate pad, the joint is widened to the layer's minimum, about its middle or
to the side away from the source and drain metal. gf180mcuD's gate pads at L 0.28 um need the second (M1.1).

## Tested on

`tests/route/test_designs.py` builds each reference design from its placement only (its `layout.py`, with the
script router off), routes every flight line, ties the guard rings that are not schematic devices to their nets
with `route_to` (one click each), and labels the ports. All four come out with no opens or shorts, clean in the
PDK's KLayout deck and in Magic, and matching in KLayout LVS and netgen:

| Design | Connections | Time to route |
|---|---|---|
| 5T OTA, sky130A | 17 | 0.7 s |
| 5T OTA, gf180mcuD | 17 + 3 ring ties | 0.6 s |
| LDO, sky130A (PWR_FINGER pass device, poly divider) | 24 + 1 ring tie | 2.3 s |
| Buck power stage, sky130A (two PWR_FINGER switches, drivers) | 66 | 7 s |

`tests/route/test_maze.py` checks the engine on small hand-drawn cells. `tests/route/test_guide.py` compares the long
search with a plain one on random mazes (it finds a way exactly when the plain one does, and as short), and the joins
Route all keeps track of with a fresh extraction after every wire. `tests/route/test_wiring.py` checks hand
wiring: the L, the bend flip, the detour, layer changes, finishing through vias, taking a leg back; and the sky130A
OTA wired entirely by clicks (start on one end of each flight line, click the other end, going up a layer or
clicking one corner first when that does not reach): all 17 connections, clean in both DRCs, matching in both LVS
engines. On gf180mcuD the same greedy clicking wires 16 of 17 legally and leaves TAIL with no way in (its wider
metal1 spacing; a person would take a different path or Ctrl+click first). `tests/gui` runs the tool under Xvfb:
a Ctrl+click routes one flight line and undo takes it back, a wire drawn by hand closes a cut track, Route all
closes every open.

Wires at the exact spacing (`tests/route/test_exact.py`): walls at every offset to the steps, thin and wide wires, wide
metal, two walls in a corner and 45° bends, on both PDKs. In 5,098 legs drawn at random on the 5T OTAs none that left
the steps was too close to another net. Wires drawn with the mouse up to a met2 (metal2) wire of the 5T OTA, along it
and away lie at 0.140 µm (0.280 µm) and are clean in KLayout and Magic DRC.

## Why not klink's router

[klayout-klink](https://github.com/klinkdev2026/klayout-klink) (Apache-2.0, alpha, read at `34fd8d8`) carries two
FlexDR-style detailed routers (`routing/backends/flexdr`, `pnr_multilayer`). They route many nets at once on
uniform tracks, with an optional Rust kernel, and their own notes say spacing, parallel-run and min-area rules are
not modelled yet ("DRC stays OUT"). Click-and-route needs the opposite: one connection at a time, from off-grid
analog terminals (Magic's S/D strips, gate bars, PWR_FINGER buses), legal against the rule table at every step.
A small maze router on the rule table was less work than adapting it.

## Small metal

A pad no wire landed on can stay under its layer's minimum area: Magic's gate contacts are such pads until
something lands on them, and gf180mcuD's `pfet_03v3` keeps two (one alone breaks its implant rules), so a route
uses one and leaves the other. klayout-tools > More tools > Route > **Grow small metal to minimum area**
(`route.fix_min_area`) first tries a full-edge extension on each side. On a rectangular pad, it also tries
sliding a minimum-width extension along the edge. It accepts connected metal that reaches the required area,
preserves spacing, width and notch rules, and clears existing cuts that belong to other pieces. The added
metal is drawn in the top cell in one undo step. Pads with no room are reported.

**Route all flight lines** does the same in its undo step once no flight line is left, and says how many pads it
grew. It doesn't happen earlier, at import: the grown metal sits in the top cell and would stay behind when a
device is moved. Nor in the PCell: klayout-magic-pcells' geometry stays as Magic draws it. On the hierarchical
inverter as imported, before any routing, the decks report `m1.6` (sky130A, 8 in the KLayout deck, 24 in
Magic's `met1.6`) and `M1.3` (gf180mcuD, 6 in each); Grow small metal clears all of them in both decks on both
PDKs, with nothing left without room (Nov 29, 2026).

## Not yet

These are RTE-6 to RTE-11 in the [roadmap](../ROADMAP.md).

* Speed (RTE-13, partly done): searches are bounded (`maze.MAX_CELLS` grid cells, `maze.MAX_EXPAND` steps shared
  across a connection's windows and retries), Ctrl-hover previews are capped and a failed one isn't retried on
  every move (the status bar says why while the cursor stays on the line; a preview stopped by the cap says that
  Ctrl+click searches further). Route all tries the flight lines that reached the limit once more at the end, 8 times
  further (`maze.RETRY_FACTOR`), and stops after three such searches in vain (`maze.RETRY_FAILURES`; up to about
  25 s each on a small sky130A cell). A plain hover over a spot no wire can reach fails at once. A profile of what
  else grows with the design (S-17) comes next.
* Shields above and below a wire. Widths from a net's current.
* 45° bends in the router (Ctrl, Route all), in Drag Segment and in Unroute connection.
* Differential and paired routing, symmetric routes.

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

### Unroute branch

Choose **Unroute branch** in **klayout-tools > More tools > Route** or the sidebar's Route folder, then click a visible
wire or via to remove its branch.
Each click removes the branch's wires, via cuts, and pads together and refreshes the flight lines.
KLayout Undo restores it. Press Esc or right-click to return to Select. Branch ownership is written on
shapes created by manual wiring and automatic routing and survives GDS and OASIS save and reopen.

If a later branch touches metal that this branch added beyond existing copper, remove the attached branch
first. This keeps the shared trunk in place while its branches are in use. For earlier or imported layouts
with untracked metal, use KLayout's normal selection and delete tools.

### Unroute a connection

**klayout-tools > More tools > Route > Unroute connection** (RTE-12) enters Unroute mode for connections: a click
on a routed wire removes the stretch between its two nearest junctions, so it works where Unroute branch refuses
because a later branch landed on the one clicked. A **junction** is a tee, a via onto routing that runs on both
ways, or where the wire lands on metal the router didn't draw (a device or block pin, a hand-drawn wire) or on a
port label. The removal runs on both sides of the click, through layer changes along the way; a via left joining
routing on one layer only goes too, its pad on that layer stays. What stays keeps its branch tags and width, and
pieces it leaves under the minimum area are grown; metal elsewhere in the cell, and any metal drawn inside an
instance (a device pad), is left as it is. One undo step. Clicking right where the wire lands on a pin is
refused (click the wire away from it). Shift+click and Ctrl+click keep their meaning (whole net, stubs).

`route.unroute.connection` works on the geometry, not the tags: the clicked wire's routing is cut into pieces
wherever other metal touches it, the cuts of a via together with their pads are one node, and pieces are pruned
from the click outwards until a junction. Checked (`tests/route/test_unroute_connection.py`): a plain connection, a
branch off a trunk, one side of a tee whatever the drawing order, a layer change along the way, a via onto a
trunk, the tags kept, growth limited to what the removal left (an under-area device pad elsewhere is not touched);
on the routed 5T OTA, each unrouted connection opens only its net, shorts nothing, and Route
all closes it again.

### Unroute a whole net, and the rip-up after an ECO

**Shift+click** in Unroute removes every branch of the clicked wire's net in one undo step. The net comes from
connectivity (the same extraction as Check connectivity), since a branch's tag doesn't name its net: the
branches on an extracted net holding one of the schematic net's terminals. If the wire is shorted to another
net, that net's branches go too. Branches go newest first; one that another net's later branch landed on stays,
and the message says so.

### Remove stubs

**klayout-tools > More tools > Route > Remove stubs** (also in the sidebar's Route folder) removes dead-end
routing in the whole cell, by the same rules as after a move: router-drawn shapes whose removal leaves every
terminal connected as before. In the **Unroute** tool, **Ctrl+click** does the same within 5 µm of the click.
Use it on stubs Unroute branch refuses because a later branch lands on them. Metal drawn by hand (without the
Route tool) is never touched.

**klayout-tools > More tools > Route > Unroute shorted nets** is the rip-up after **Update from schematic (ECO)**:
a terminal that moved to another net leaves the old routing joining two nets, which Check connectivity reports as
a short. It removes the routing of every shorted net, so **Route all flight lines** can route them again
(`tests/route/test_nets.py`).

### Reconnect changed devices

A device drawn again with another width, length or number of fingers has its contacts in other places, and its wires
stay where they were: some now short two of its terminals, some miss, some stand too close. **klayout-tools > More
tools > Route > Reconnect changed devices** (also in the sidebar's Route folder) repairs them in one undo step. It
works on the selected devices; with none selected it finds them itself, by the wires that no longer fit. Use it
after a change in a device's dialog, **Update from schematic**, **Fold transistors to a height**, or a move with
KLayout's own Move.

- **What it changes:** wires that lie on another net's contact, miss the contact they led to or are too close to one
  are cut away over the device, and what that opened is routed again, each net at the width it had. Where a
  connection finds no way, the wires within 5 um of the device are taken out and routed again too, provided that
  leaves less open. Dead ends go, and port labels left on no metal are placed again.
- **What stays:** every wire that still fits, and nets that had no wires at the device: they stay open for **Route
  all**. So does a new connection the schematic added where the old wires still fit.
- **What it leaves to you, named in the status bar:** a device that grew into its neighbour (move it, then run the
  command again), a connection the router finds no way for (it stays open as a flight line), and wiring that a cell
  above lands on. Wires drawn by hand are repaired like the router's own.

The highest metal set for the layout is respected. Where it is not clear which of two devices changed, both are
reconnected. Tested on a routed 5T OTA in sky130A and gf180mcuD (`tests/route/test_refit.py`,
`tests/gui/test_refit_gui.py`): with sizes and finger counts of up to three devices changed at once, the result is
connected, clean in both DRC decks and matches in KLayout LVS and netgen.

### Fix antennas

While a metal is etched, a long wire on it charges every gate it is already joined to. **klayout-tools > More tools >
Route > Fix antennas with jumps** measures each gate of the cell against the PDK's antenna limits, layer by layer, and
where a metal's ratio is too high breaks the wire next to the gate and bridges the gap on the metal above. The long part
is then joined to the gate only once its own metal is finished. The netlist stays the same.

* With wires selected, only their nets are changed; otherwise the whole cell. All jumps are one undo step.
* A net with gates at both ends of the wire gets a jump at each.
* A jump goes into routed wires, those made editable included, at their width, and is checked for width, spacing, area and shorts like a
  dragged run. The status bar lists the jumps and, for a gate it could not help, the reason: metal in a device or
  block, a wire that branches or changes its width, no room, or no metal above (the layout's highest metal,
  [layout limits](schematic.md)).
* Where no jump fits, connect an antenna diode: add it in the schematic between the gate's net and the body (on
  sky130A `sky130_fd_pr/diode.sym`, model `diode_pw2nd_05v5`), run **Update from schematic (ECO)** and route it on
  the long wire's metal or below. It has to be in the schematic, or LVS reports it as an extra device. On gf180mcuD a
  diode does not lift the limit: as in the PDK's KLayout deck (ANT.16), twice its area is added to the gate's.

Then run **Verify > Tapeout checks (density, antenna)**. It uses the same measurement besides Magic's own
([schematic.md](schematic.md#overlays-and-the-tapeout-gds)). In Python: `route.jumps.repair(layout, cell, table)`, and
`schematic.antennas.violations(layout, cell, table)` for the measurement. On sky130A (met1, met3) and gf180mcuD
(metal1, metal3), 219 µm wires from a pad to one or two gates had ratios of 1480 to 3480 (limit 400). The jumps bring
every gate within the limit, LVS still matches in both engines and neither DRC reports more errors than before.

### Move Routed

Choose **Move with routing** in **klayout-tools > More tools > Route** or the sidebar's Route folder.
Drag a linked device, or click it once and move the cursor to preview its new placement. What is picked up:

| Click on | Moves |
|---|---|
| A device alone in its guard ring | The device and its ring |
| A guard ring (or other cell) around several devices, outside them | The ring, every device and cell inside it |
| A device that shares its ring with others | The device alone, inside the ring |
| A transistor [abutted](schematic.md#abutment-plc-3) to others | The whole row, with its implant fills, and the ring when the row is alone in it |
| The same with Shift held | That transistor alone |

The status bar names what was picked. While it moves, its outline and the shapes inside it (wells, diffusion, poly and
metals) follow the cursor, and so do the ends of its flight lines: the lines are those of the last check, drawn to where
the device is now. The new wires appear when the cursor rests.

**What it snaps to** (`route.guides`). The device stops at a useful place near the cursor, on x and y separately. The
place is drawn in green with its text, and the status bar says the same:

| Snap | Drawn as | Text |
|---|---|---|
| A strip to share with a neighbour (below) | The strip | `XM2 shares X1 with XM1` |
| The smallest spacing to what is there | The gap | `nwell space 1.27 to XM3` |
| An edge or the centre in line with one of the eight nearest linked devices | A dashed line | `left edges in line with XM1` |

A strip goes before a spacing, and a spacing before a line. The spacings are those of the rule table: each layer to
itself, n- and p-active to n-well, metal to a MIM capacitor, and no device onto another. Wells are kept as far apart as
wells on different nets. Wires on the device's own nets are left out, because they are drawn again. Snapping starts 8
pixels from the place (at most half the spacing) and ends at 12, and another place takes over when it is 4 pixels nearer.
Only what is on the screen counts, and past 0.2 µm per pixel (a view about 250 µm wide) only lines, strips and the
devices' boxes, so zoom in for fine steps. **Hold Ctrl to turn all snapping off**; the arrow keys never snap.

**Sharing a strip with a neighbour** (`route.snap`). A linked transistor dragged near a place where one of its end
source/drain strips can share a neighbour's jumps onto it, from 14 pixels away and at most 1 µm. Both must be the same
cell with the same width, on the same net there, and drawn without a guard ring of their own (`guard=0`; one ring for
the group: Generate shared well and taps). The strip shows green, the status bar names the net and both devices, and
dropping it there [abuts](schematic.md#abutment-plc-3) them: the abutment is recorded, the implant notch filled and the
wires reconnected, in the move's one undo step. A row's end devices do the same, and a device that fits exactly between
two others shares a strip with both. The arrow keys never jump, but a device nudged exactly there is abutted too. The
drag never mirrors a device: flip it first, or use Abut selected transistors, which does. When the devices can't share
the strip, the status bar says why and the drag goes on freely:

- the facing gate contacts would be too close (one finger at the minimum length on sky130A);
- a device with an even number of fingers would need its source and drain swapped, and they are connected already.

Taking a device out of its row drops that abutment and its implant fill. The net they shared gets a wire when the device
has wires, and is open again (a flight line) when it has none.

Moves (and Unroute branch, Remove stubs) work on wiring the router owns. Wiring drawn by a design script or by
hand has no owner, so the first pick in Move with routing **makes it editable** (in the move's undo step; Esc
after the pick leaves it as it was):
in each connected piece of wiring, the shapes on its highest metal become one branch (the trunk) and each piece
hanging off it a later branch, as the router would have drawn them (`route.branches.adopt`). **klayout-tools >
More tools > Route > Make wiring editable** does the same on demand. The reference designs are stored with
their wiring adopted (`tools/route/adopt_designs.py`, rerun after regenerating a design).

In a block placed in another cell, a move edits the block only. When wiring or a port label drawn in a cell that
places the block lands on the device, or on block routing the move would replace, the move is refused and the
message names that cell and the nets: unroute or move that wiring there first (`route.hier`). Remove stubs keeps
block routing that such wiring lands on. Both look only at the shapes that wiring touches: block routing that
joins such a shape to the device is not protected, so after Remove stubs or a move inside a block, check the
cell that places it. Wiring above is looked for at the block's first 64 placements only.

A move also keeps every contact and via in the window on both of its metals; a body contact that would be left
half off the li of a moved sky130A device makes the move refuse (rather than break `ct.4`). Click to drop.
Use the arrow keys to nudge the preview by one manufacturing-grid step, Shift+arrow for ten, and Enter
to place. Esc or right-click cancels the pending move.

**After the drop,** the router-drawn metal and vias that connect nothing any more are removed in the same
undo step: the ends of the old wires at the device's old place, and legs the reconnection made redundant
(`route.stubs`). A shape goes only if every schematic terminal and port stays connected exactly as before,
cuts go before metal, a pad under a remaining via stays, and a removal that would add a width or spacing
error (a notch between two pieces of the net that stay) is skipped; small leftovers are grown to the minimum
area. A port label resting on the device's own metal (Label ports puts it there when the net needs no
wire, such as a bias gate) moves with the device.

If neither extending nor replacing branches works, the move **cuts the device's own routing away** around
its old and new places and joins each of its nets again from the moved pins. That is what gf180mcuD needs:
a device's metal1 is its contact layer there, so the old landings sit right on it and would short or crowd
its other terminals. Port labels on the cut routing are placed again as Label ports does. Guard rings and
other cells that are not schematic devices count as members of the net they are tied to, so their tie wires
are kept or rejoined, never left floating. Besides the routing metals, a move must add no spacing error on
diffusion, taps, implants, wells or poly, and no n+/p+ implant overlap (a device pushed against its ring's
tap is refused).

Checked (`tests/route/test_stubs.py`): on the sky130A 5T OTA routed by Route all, moves of each of the five
devices by 1 to 2 µm leave no dead ends and pass KLayout DRC, Magic DRC and KLayout LVS (before, every move
left 4 to 13 dead-end shapes and the tail device could not be moved). On the gf180mcuD OTA inside its guard
rings, 20 of 30 small moves (0.3 or 0.5 µm, each device, each direction) are accepted when the devices are picked
as Move with routing picks them (M5, alone in its ring, moves with the ring), all clean in both DRC decks and LVS
(before: 2; 14 moving every device on its own). The others are refused with the reason: a device of the input
pair pushed against the edge of the ring it shares (metal1 spacing), or onto another net's wires, where the
router reports the net that has no room. In KLayout (`tests/gui/test_move_undo_gui.py`): two moves are two
undo steps, and a blocked move (a device dropped onto another) changes nothing, adds no undo step and keeps the
device picked.

The preview first tries extensions to the device's owned routing. If that fails, it can replace attached
leaf branches while keeping shared trunks. Replacement copper is shown in yellow and the old branches
to be removed in gray. The router checks the result on a copy of the layout, and a blocked drop leaves
the preview pending. Shift+Enter explicitly places a device with open connections if the placement itself
passes the overlap, routing spacing, and short checks. A successful placement and its route changes are
one undo step. Full PDK decks cover additional placement rules and can flag moves that pass the preview.
Whole-net unroute, trimming obsolete wire stubs, and ECO rip-up are follow-ups.

### Drag Segment

Choose **Drag route segment** in **klayout-tools > More tools > Route** or the sidebar's Route folder (RTE-10).
Hovering outlines the run a press takes: a straight piece of a routed wire. Press on it and drag, or click it and move
the cursor: the run moves across itself only, in steps of the routing grid (0.05 µm), with the vias at its corners, and
the two runs on either side get longer or shorter. Once the cursor rests, the wire is drawn again as the router draws a
leg (notches, corner gaps and necks filled) and checked: green when clean, red with the problem marked otherwise. The
checks are the router's own (width, spacing and minimum area against the metal around it), the spacing beside wide
metal, holes that are too small, the spacing and overlap of vias that move, no short to another net, and every piece of metal the wire joined still joined. Release or click to
place it, as one undo step; the wire keeps its branch, so Unroute and Move with routing treat it as before. On red, the
drop leaves the run picked: drag on, or nudge with the arrow keys (Shift: ten steps) and press Enter. A right click
cancels; Esc cancels and goes back to Select.

- **A run that ends where the wire lands** (on a pin, a pad or a wire that stays), or where the wire goes straight on
  through a via, moves too. The end stays, and a short piece across, a jog, joins it to the run.
- **Wires that land on the run go along**, in the same undo step and shown in the same colours. One that comes in across
  the run gets longer or shorter; one that lies along it has its last run moved too, with a jog where that run ends on
  something that stays; wires on those follow in turn. A trunk whose ends only hold such wires moves whole, without
  jogs. Vias of anything that can't go along, such as a device's own, must stay covered by the run.
- **Lining up.** A line through another corner or an end of the same wire pulls the run onto it from about 10 pixels
  (at most 0.5 µm), shown by a dashed line; hold Ctrl to move without it. A run that lines up with the next parallel run
  becomes one with it, and the step between them goes; a jog goes the same way.
- **Split a run.** Double click inside a run to put a mark there, a yellow cross, then drag the part on either side of
  it. Two marks and a drag between them make a detour. A double click on a mark takes it away. The marks are not saved:
  the next edit, a right click or another tool removes them.
- **Flip a corner.** With the cursor on a corner, which is then highlighted, press `/` or `B`: the wire goes the other
  way round, as with the same keys while routing. Each run keeps its layer, so a via at the corner goes to the new one.
  Where the wire then comes back to a place it already reached, the way round goes. When the other side is not free, the
  problem is marked and nothing changes.

A port label on the wire goes with it, and its pin shape is drawn again on the wire's metal. Legs drawn click by click
with the Route tool are joined end to end, so a run can span several clicks. Parts of a wire that stay where they are
keep their shapes, so a contact drawn to fit between its neighbours still fits.

Wires with no centreline record can be dragged as well: those routed before the record existed, made editable from a
design script's wiring (the reference designs are stored that way), drawn by hand and then made editable, or changed
since they were routed. Their centreline is read from their shapes, and recorded with the first drag. Metal that belongs
to no route has to be made editable first (**Make wiring editable** in **More tools > Route**).

What it refuses, with the reason in the status bar:

- a 45° stretch, and the runs and corners that meet one;
- a wire with no record that is not one line from end to end: it branches (three vias on one piece, a T), forms a ring,
  or changes its width along the way. Such a wire doesn't go along with another one either, so a trunk it lands on only
  moves as far as its vias stay covered. Unroute it and route it again to drag it.

Each routed leg records the centreline it was drawn from on its first shape (`ROUTE_PATH`, user property 128:
its member range and its corners and vias in database units), so the record survives GDS and OASIS save and
reopen. A dragged wire is stored again as one leg with its new centreline. The record is used only while it still
matches the shapes: every member present, and each wire of the centreline inside them.

### Editing regression checks

The headless tests cover waypoint insertion, pad completion, blocked continuations, branch ownership,
and blocked moves. The KLayout GUI test exercises the menu actions and restores geometry after Undo.
From the repository root in the test container:

```sh
PDK=sky130A KMP_PDK=sky130A QT_QPA_PLATFORM=offscreen \
  python3 -m unittest -v tests.route.test_wiring.TestWiring \
  tests.route.test_maze tests.route.test_move tests.gui.test_sdl_gui
```
