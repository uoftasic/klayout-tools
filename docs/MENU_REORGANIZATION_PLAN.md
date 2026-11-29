# Menu reorganization plan

## Current state

The workspace has a working schematic-to-layout flow, a Route toolbar, and a three-tab Layout sidebar.
The sky130A RTL workflow includes drag-resize, timing and library settings, fit and PDN previews, sizing,
and background run status. Its commands now share an **RTL blocks** submenu.

| Surface | Commands and ownership |
|---|---|
| **Tools → Schematic-driven layout** | 16 direct commands and the **RTL blocks** submenu, which contains 11 RTL commands in workflow order. Route and non-RTL room commands still share the parent list. |
| **Tools → Live verify** | Visible-area DRC, Live DRC and clearing DRC markers. Live verify owns its actions and supports layouts with no schematic link. |
| **Tools → Layout sidebar** | The Schematic, Route and Verify tabs cover frequent tasks, show current results and navigate to layout geometry. Selecting a sky130A RTL room in the Schematic tab shows six quick actions. Some older controls still trigger hard-coded menu paths. |
| **Toolbar and Instance Browser** | Route, Unroute and Move Routed are registered interactive tools. The PCells and generators are discovered through libraries. The Magic menu is installed by the dependency. |

Menu paths serve as command addresses for older sidebar controls and parts of the GUI regression.
The new RTL shortcuts call the same handlers as the menu and pass the selected room path, which keeps
them independent of menu placement and avoids a second room picker.

## Proposed layout

Keep the existing Tools entry points and use the SDL menu for linked-layout commands. Give workflows one
level of submenus. Put commands in task order within each group. Keep the sidebar for current state, results
and common actions, and the toolbar for interactive modes.

| Menu location | Commands |
|---|---|
| **Schematic-driven layout** | Import schematic, Update from schematic, Save schematic link, Check connectivity, Live connectivity |
| **Schematic-driven layout → Rooms** | Select room, Show room outlines, Copy room, Make block from room |
| **Schematic-driven layout → RTL blocks** | Resize RTL room, RTL block settings, Estimate fit and preview PDN, Preview generated PDN, Suggest size, Find verified size, Apply size suggestion, Place RTL pins, Check RTL pins, Harden RTL block, RTL hardening status |
| **Schematic-driven layout → Routing** | Route all flight lines, Maze to Destination, Unroute Branch, Move with Routing, Label ports, Grow small metal to minimum area, Clear flight lines |
| **Live verify** | DRC visible area, Live DRC, Clear live DRC markers |
| **Layout sidebar** | Keep the existing tabs. The Schematic tab offers resize, settings, pin placement, pin checking, hardening, and run status for the selected RTL room. Keep fit, PDN and size exploration in the submenu. |

Keep Ctrl+Alt+K for connectivity, Ctrl+Alt+R for routing all, and Ctrl+Alt+D/L for DRC. Checkable menu
items and sidebar toggles should reflect a single action state. Keep Route's keyboard and mouse behavior
and the marker browser unchanged. Leave generator discovery in the Instance Browser and the Magic menu
under its upstream owner.

## Migration

1. **RTL grouping and shortcuts implemented.** Move the eleven RTL actions under **RTL blocks** and expose
   six of them beside the room list. The RTL action identifiers and interactive mode names stay the same.
2. **Sidebar action references implemented.** Route all, Label ports, and the checkable sidebar controls
   invoke the registered actions. The GUI regression exercises both Route buttons and the shared state of
   the room-outline toggle.
3. **Group Rooms and Routing.** Check documented command paths and scripts, then move the entries and update
   GUI tests that use their paths. Keep module ownership and existing shortcuts.
4. **Review the dock after grouping Rooms and Routing.** Try the inverter chain, a routed OTA and the RTL demo.
   Use that feedback to decide which additional room shortcuts merit space in the dock.

Menu reorganization is separate from RTL feature development. Advanced port editing, per-port timing,
and physical buffer reservations remain in the [RTL UI plan](RTL_BOX_UI_PLAN.md).
