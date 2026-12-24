# Limits and workarounds

What works on which PDK, the known problems with a way round them, and the steps that are still done by hand.
The [5T OTA tutorial](tutorial-ota5t.md) is the place to start; this page is for when something does not go as
it describes. Status per item is in the [roadmap](../ROADMAP.md); things waiting for a person to try them are in
[TO_TEST.md](../../TO_TEST.md). For a first round through the tools, use the [checklist](checklist.md).

## What works on which PDK

| Feature | sky130A | gf180mcuD | Guide |
|---|---|---|---|
| Import from xschem (`.sch`, SPICE, CDL), flight lines, ECO, rooms | yes | yes | [schematic.md](schematic.md) |
| Route tool, Route all, Unroute, Move with routing, Drag Segment | yes | yes | [routing.md](routing.md) |
| Live DRC (in-process width and spacing, then the PDK deck) | yes | yes | [live-drc.md](live-drc.md) |
| Layout limits (highest metal, devices not allowed) | yes | yes | [live-drc.md](live-drc.md#layout-limits) |
| LVS (KLayout deck from the menu; Magic and netgen from the Magic menu) | yes | yes | [lvs.md](lvs.md) |
| Parasitic extraction (kpex) | yes | yes (kpex) | [extraction.md](extraction.md) |
| CC_ARRAY: MOS with track routing | yes | spacing only | [centroid.md](centroid.md) |
| CC_ARRAY: MIM capacitors, poly resistors | yes | yes | [centroid.md](centroid.md) |
| GUARD_RING, VIA_STACK, METAL_MESH, VIA_WALL | yes | yes | [generators.md](generators.md) |
| PWR_FINGER | yes (with tiles) | yes (no tiles) | [pwr-finger.md](pwr-finger.md) |
| HW_FET, power analysis (Ron, gate RC, sweeps) | yes | no | [hw-fet.md](hw-fet.md), [power-analysis.md](power-analysis.md) |
| RTL blocks hardened with LibreLane | yes | library fit comparison only | [rtl-blocks.md](rtl-blocks.md) |
| Simulation configs, corners | yes | yes | [simulation.md](simulation.md) |

## Known problems and what to do

| Problem | Workaround |
|---|---|
| Move with routing does not move a route 1 µm wide or wider | **Unroute** the connection (Route > Unroute connection), move the device, and route it again with the Route tool or Ctrl+click on its flight line |
| A supply pin of an RTL block on a side edge (met5) cannot be reached by the Route tool | Draw a short met4 landing from the pin onto the strap by hand, then route to the landing. Pins on the top and bottom edges (met4) are reached directly |
| After an RTL block is hardened again, its dashed pin-plan outlines can show the pins' old places | Cosmetic: the block is hardened with the pins where they were placed; only the outlines lag |
| **Sign off** (Magic and netgen) reports an LVS mismatch on a layout with a matched array's dummy units: netgen keeps them | Use **Run LVS** (the KLayout deck), which leaves out dummies (source, gate and drain on one net); Magic DRC from Sign off still applies |
| A gf180mcuD transistor at the minimum L (0.28 um) fails M1.2a in both DRC decks: Magic's gate pad is 0.21 um from the source and drain metal | Use L 0.35 um or more ([schematic.md](schematic.md#limits)) |
| On sky130A, a route can leave a gap of 0.3 to 0.4 um in its own net's metal at wide metal, a MIM capacitor's bottom plate for example (a via pad beside the plate, or two wires next to each other there): the router fills gaps in a net's own metal only up to the normal spacing, and the decks want 0.4 um there (m3.3cd, m4.5ab; met3.3c, met3.3d, met4.5a in Magic) | Run **DRC visible area** after routing near a capacitor or a wide plate, and fill or reroute the gap it marks |
| **Copy room** onto a room of another shape can overlap the next room or device and short nets (the status bar lists the overlap, the check marks the short) | Undo, move the rooms apart (or place them with Place again, mode park), then copy again |
| Show in layout from xschem does nothing and xschem says KLayout is not listening | Another KLayout already holds the port: close it, or start both programs with the same `KT_LAYOUT_PORT`. `python3 -m klayout_tools doctor` says which |

## Steps done by hand

- **Generator cells:** GUARD_RING, VIA_STACK and a free-standing CC_ARRAY are placed with **Generators > Place
  cell…** and set up with **Q**; they are not part of the schematic link (a matched array made from imported
  transistors is).
- **Simulation:** from the command line, `python3 -m klayout_tools.sim <testbench> --config <tb>.sim.json`
  and PVT batches with `python3 -m klayout_tools.sim.pvt` ([simulation.md](simulation.md)); there is no menu
  entry.
- **Power analysis:** Python only ([power-analysis.md](power-analysis.md)).
- **xschem-tools:** its Layout menu needs its rc hook in the project's xschemrc;
  `python3 -m klayout_tools doctor --project <folder>` names the command that adds it.

## Reporting a problem

Use the bug form of the repository's issue tracker. Give the PDK, the KLayout version, the output of
`python3 -m klayout_tools doctor`, and the smallest layout or schematic that shows the problem.
