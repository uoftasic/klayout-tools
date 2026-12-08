"""The klayout-tools menu and the sidebar's tool tree (roadmap PLT-2), from the registered actions.

Each package makes and registers its actions (``klayout_tools.core.actions``); this module installs the
packages' GUI pieces and lays their actions out by ID, so where a tool appears is decided here only.

    klayout-tools                   (ESSENTIALS: the everyday steps)
      Import schematic...
      Update from schematic (ECO)...
      Check connectivity            Ctrl+Alt+K
      Route all flight lines        Ctrl+Alt+R
      Label ports
      Live connectivity
      Live DRC
      Run LVS (KLayout deck)
      Save tapeout GDS...
      ----
      More tools  >  Schematic, Matched arrays, Rooms, RTL block, Route, Verify, Generators,
                    Extract and save   (FOLDERS)
      Layout sidebar
      Check installation...

The Layout sidebar shows FOLDERS as a tree; every tool is in a menu too, so any of them can get a shortcut. The
toolbar has only the Route tool: the other tool modes (Unroute, Move with routing, RTL Pins, Resize RTL Room) are
started from these entries.
"""

import pya

from klayout_tools.core import actions

ROOT = "klayout_tools"
TITLE = "klayout-tools"
MORE = "more"

ESSENTIALS = ["schematic.import", "schematic.eco", "schematic.check", "route.all", "route.label_ports",
              "schematic.live", "schematic.show", "verify.drc_live", "verify.lvs", "verify.save_tapeout"]

# (folder name, title, [action IDs]): the "More tools" submenus and the sidebar's tree
FOLDERS = [
    ("schematic", "Schematic", ["schematic.import", "schematic.eco", "schematic.check", "schematic.live",
                                "schematic.show", "schematic.clear", "schematic.xprobe", "schematic.xfollow", "schematic.device_setup",
                                "schematic.names"]),
    ("matching", "Matched arrays", ["matching.make_array", "matching.from_constraints", "matching.split_array"]),
    ("rooms", "Rooms", ["rooms.select", "rooms.reconnect", "rooms.outlines", "rooms.copy", "rooms.make_block", "rooms.well_group",
                          "rooms.place_again", "rooms.fit", "rooms.abut", "rooms.chain", "rooms.place_in_row"]),
    ("rtl", "RTL block", ["rtl.resize", "rtl.settings", "rtl.pdn_setup", "rtl.estimate", "rtl.compare_libraries",
                          "rtl.preview_pdn", "rtl.suggest",
                          "rtl.search_size", "rtl.shrink", "rtl.apply_size", "rtl.place_pins", "rtl.check_pins", "rtl.harden",
                          "rtl.status", "rtl.history", "rtl.open_openroad"]),
    ("route", "Route", ["route.tool", "route.all", "route.width", "route.order", "route.maze_destination", "route.unroute_branch", "route.unroute_connection",
                        "route.unroute_shorted", "route.remove_stubs", "route.reconnect_rings", "route.adopt_wiring", "route.move_routed", "route.drag_segment",
                        "route.label_ports",
                        "route.grow_small_metal"]),
    ("verify", "Verify", ["verify.drc_visible", "verify.drc_live", "verify.drc_clear", "schematic.locate_short",
                          "schematic.locate_open", "verify.lvs", "verify.signoff", "verify.erc", "verify.tapeout_checks",
                          "verify.fill_keepout"]),
    ("generators", "Generators", ["gen.place_cell", "gen.metal_mesh", "gen.via_wall"]),
    ("extract", "Extract and save", ["verify.pex", "verify.save_tapeout", "verify.save_filled"]),
]

TAIL = ["workbench.sidebar", "workbench.doctor"]

# tool modes kept off the toolbar: KLayout only switches to a mode with a toolbar entry, so they keep one, hidden
HIDDEN_MODES = ("klayout_tools_unroute", "klayout_tools_move_routed", "klayout_tools_drag_segment", "sdl_rtl_pin", "sdl_rtl_resize")

_state = {"sdl": None}


def _insert(menu, parent, action_id, made):
    action = actions.get(action_id)
    item = action_id.replace(".", "_")
    if action is not None and not menu.is_valid(parent + "." + item):
        menu.insert_item(parent + ".end", item, action)
        made.append(parent + "." + item)


def build(mw=None):
    """Insert the menu (once) and put the registered actions into it. Returns the paths made."""
    mw = mw or pya.Application.instance().main_window()
    menu = mw.menu()
    if not menu.is_valid(ROOT):
        before = "help_menu" if menu.is_valid("help_menu") else "end"
        menu.insert_menu(before, ROOT, TITLE)
    made = []
    for action_id in ESSENTIALS:
        _insert(menu, ROOT, action_id, made)
    if not menu.is_valid(ROOT + ".sep_more"):
        menu.insert_separator(ROOT + ".end", "sep_more")
    more = ROOT + "." + MORE
    if not menu.is_valid(more):
        menu.insert_menu(ROOT + ".end", MORE, "More tools")
    for sub, title, ids in FOLDERS:
        parent = more + "." + sub
        if not menu.is_valid(parent):
            menu.insert_menu(more + ".end", sub, title)
        for action_id in ids:
            _insert(menu, parent, action_id, made)
    for action_id in TAIL:
        _insert(menu, ROOT, action_id, made)
    for mode in HIDDEN_MODES:
        if menu.is_valid("@toolbar." + mode):
            menu.action("@toolbar." + mode).visible = False
    return made


def install():
    """Install every GUI piece (schematic-driven layout, routing, live DRC, the sidebar, the layer
    panel, on-demand LVS) and build the menu. Idempotent."""
    mw = pya.Application.instance().main_window()
    if mw is None:
        return None
    if _state["sdl"] is None:
        from klayout_tools.route import ui as route_ui
        from klayout_tools.rtl import edge as rtl_edge
        from klayout_tools.rtl.ui import RtlUI
        from klayout_tools.schematic import ui as schematic_ui
        from klayout_tools.verify import engine as verify_engine
        from klayout_tools.verify import ui as verify_ui
        from klayout_tools.workbench import doctor, erc, generators, layer_panel, lvs, overlay_view, pex, sidebar, signoff, tapeout_checks
        sdl = schematic_ui.install()
        if sdl.rtl is None:
            sdl.rtl = RtlUI(sdl).install()
        route_ui.install(sdl)
        verify_ui.install()
        if rtl_edge.live_check not in verify_engine.EXTRA_CHECKS:
            verify_engine.EXTRA_CHECKS.append(rtl_edge.live_check)      # RTL-5: keep analog out of RTL boxes
        sidebar.install(sdl)
        layer_panel.install()
        overlay_view.install(sdl)          # rooms and pin plans: a second layout in the view (PLT-5)
        lvs.install()
        signoff.install()
        pex.install()
        erc.install()
        tapeout_checks.install()
        generators.install()
        doctor.install()
        sidebar.install(sdl).build_tools()     # every action is registered now
        _state["sdl"] = sdl
    build(mw)
    return _state["sdl"]
