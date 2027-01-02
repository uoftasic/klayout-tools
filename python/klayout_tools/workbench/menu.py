"""The klayout-tools menu and the sidebar's tool tree (roadmap PLT-2), from the registered actions.

Each package makes and registers its actions (``klayout_tools.core.actions``); this module installs the
packages' GUI pieces and lays their actions out by ID, so where a tool appears is decided here only.

    klayout-tools                   (ESSENTIALS: the everyday steps)
      Manual mode                   switches the primary tools and sidebar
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

The Layout sidebar shows FOLDERS as a tree, or MANUAL_TOOLS when Manual mode is checked. Menu entries can
have shortcuts. The toolbar shows Route. The menu starts Unroute, Move with routing, RTL Pins and
Resize RTL Room.
"""

import pya

from klayout_tools.core import actions, edits

ROOT = "klayout_tools"
TITLE = "klayout-tools"
MORE = "more"

ESSENTIALS = ["schematic.import", "schematic.eco", "schematic.check", "route.all", "route.label_ports",
              "schematic.live", "schematic.show", "verify.drc_live", "verify.lvs", "verify.save_tapeout"]
MANUAL_TOOLS = ["gen.place_cell", "gen.metal_mesh", "gen.via_wall", "workbench.flatten_instances",
                "verify.drc_live", "verify.drc_visible", "verify.pex", "verify.lvs_reference", "verify.save_tapeout"]
MANUAL_ONLY = ("workbench.flatten_instances", "verify.lvs_reference")
MANUAL_MODE = "workbench.manual_mode"
MANUAL_CONFIG = "klayout-tools-manual-mode"

# (folder name, title, [action IDs]): the "More tools" submenus and the sidebar's tree
FOLDERS = [
    ("schematic", "Schematic", ["schematic.template", "schematic.import", "schematic.eco", "schematic.check", "schematic.live",
                                "schematic.show", "schematic.clear", "schematic.xprobe", "schematic.xfollow", "schematic.device_setup",
                                "schematic.decap_fill", "schematic.names"]),
    ("matching", "Matched arrays", ["matching.make_array", "matching.from_constraints", "matching.split_array"]),
    ("rooms", "Rooms", ["rooms.select", "rooms.reconnect", "rooms.outlines", "rooms.copy", "rooms.make_block", "rooms.well_group",
                          "rooms.place_again", "rooms.fit", "rooms.abut", "rooms.chain", "rooms.fold", "rooms.place_in_row"]),
    ("rtl", "RTL block", ["rtl.resize", "rtl.settings", "rtl.pdn_setup", "rtl.estimate", "rtl.compare_libraries",
                          "rtl.preview_pdn", "rtl.suggest",
                          "rtl.search_size", "rtl.shrink", "rtl.apply_size", "rtl.place_pins", "rtl.check_pins", "rtl.harden",
                          "rtl.status", "rtl.history", "rtl.open_openroad"]),
    ("route", "Route", ["route.tool", "route.all", "route.trunk", "route.width", "route.order", "route.rules", "route.shield",
                        "route.maze_destination", "route.unroute_branch", "route.unroute_connection",
                        "route.unroute_shorted", "route.remove_stubs", "route.reconnect_rings", "route.reconnect_changed", "route.adopt_wiring", "route.move_routed", "route.drag_segment",
                        "route.show_spacing", "route.see_through", "route.label_ports",
                        "route.grow_small_metal", "route.fix_antennas"]),
    ("verify", "Verify", ["verify.drc_visible", "verify.drc_live", "verify.drc_clear", "schematic.locate_short",
                          "schematic.locate_open", "verify.lvs", "verify.signoff", "verify.erc", "verify.erc_simulation",
                          "verify.tapeout_checks", "verify.fill_keepout", "verify.limits", "verify.template"]),
    ("generators", "Generators", ["gen.place_cell", "gen.metal_mesh", "gen.via_wall"]),
    ("extract", "Extract and save", ["verify.pex", "verify.save_tapeout", "verify.save_filled"]),
]
RUST_FOLDER = ("experimental_rust", "Experimental Rust", ("verify.rust_drc", "verify.drc_live_rust", "verify.rust_lvs"))

TAIL = ["workbench.sidebar", "workbench.doctor"]

# tool modes kept off the toolbar: KLayout only switches to a mode with a toolbar entry, so they keep one, hidden
HIDDEN_MODES = ("klayout_tools_unroute", "klayout_tools_move_routed", "klayout_tools_drag_segment", "klayout_tools_trunk", "sdl_rtl_pin", "sdl_rtl_resize")

_state = {"sdl": None}


def _path(parent, action_id):
    return parent + "." + action_id.replace(".", "_")


def _insert(menu, parent, action_id, made, before=None):
    action = actions.get(action_id)
    path = _path(parent, action_id)
    if action is not None and not menu.is_valid(path):
        menu.insert_item(before or parent + ".end", action_id.replace(".", "_"), action)
        made.append(path)


def manual_mode():
    action = actions.get(MANUAL_MODE)
    return action is not None and action.is_checked()


def _toggle_manual_mode():
    from klayout_tools.workbench import sidebar

    app = pya.Application.instance()
    manual = manual_mode()
    app.set_config(MANUAL_CONFIG, "true" if manual else "false")
    menu = app.main_window().menu()
    old_tools = ESSENTIALS if manual else MANUAL_TOOLS
    for action_id in old_tools:
        path = _path(ROOT, action_id)
        if action_id not in MANUAL_ONLY and menu.is_valid(path):
            menu.delete_item(path)
    build()
    sidebar.install(_state["sdl"]).build_tools()


def _flatten_instances(mw):
    """Flatten the selected instances into their parent cells, all levels, as one undo step."""
    if not manual_mode():
        return
    view = mw.current_view()
    selected = [obj for obj in view.each_object_selected() if obj.is_cell_inst()] if view is not None else []
    if not selected:
        mw.message("Select an instance to flatten", 5000)
        return
    instances = {}
    for obj in selected:                    # an instance picked twice (two paths) is flattened once
        inst = obj.inst()
        instances.setdefault((inst.cell_index, inst.parent_cell.cell_index(), inst.cplx_trans.to_s()), inst)
    view.clear_selection()                  # the selection refers to the instances about to go
    view.transaction("Flatten instances")
    try:
        for inst in instances.values():
            if inst.is_valid():
                inst.flatten()
    finally:
        view.commit()
    mw.message("Flattened %d instance%s" % (len(instances), "" if len(instances) == 1 else "s"), 5000)


def _install_manual_actions(mw):
    toggle = pya.Action()
    toggle.title = "Manual mode"
    toggle.checkable = True
    toggle.checked = pya.Application.instance().get_config(MANUAL_CONFIG) == "true"
    toggle.on_triggered = _toggle_manual_mode
    actions.register(MANUAL_MODE, toggle)

    flatten = pya.Action()
    flatten.title = "Flatten selected instances"
    flatten.on_triggered = lambda: _flatten_instances(mw)
    actions.register("workbench.flatten_instances", flatten)


def build(mw=None):
    """Insert the menu (once) and put the registered actions into it. Returns the paths made."""
    mw = mw or pya.Application.instance().main_window()
    menu = mw.menu()
    if not menu.is_valid(ROOT):
        before = "help_menu" if menu.is_valid("help_menu") else "end"
        menu.insert_menu(before, ROOT, TITLE)
    made = []
    _insert(menu, ROOT, MANUAL_MODE, made)
    separator = ROOT + ".sep_more"
    if not menu.is_valid(separator):
        menu.insert_separator(ROOT + ".end", "sep_more")
    manual = manual_mode()
    # KLayout destroys an action when its last menu entry is removed.
    for action_id in MANUAL_ONLY:
        _insert(menu, ROOT, action_id, made, before=separator)
        action = actions.get(action_id)
        if action is not None:
            action.visible = manual
    before = separator
    for action_id in reversed(MANUAL_TOOLS if manual else ESSENTIALS):
        _insert(menu, ROOT, action_id, made, before=before)
        path = _path(ROOT, action_id)
        if menu.is_valid(path):
            before = path
    more = ROOT + "." + MORE
    if not menu.is_valid(more):
        menu.insert_menu(ROOT + ".end", MORE, "More tools")
    for sub, title, ids in FOLDERS:
        parent = more + "." + sub
        if not menu.is_valid(parent):
            menu.insert_menu(more + ".end", sub, title)
        for action_id in ids:
            _insert(menu, parent, action_id, made)
    name, title, ids = RUST_FOLDER
    verify = more + ".verify"
    parent = verify + "." + name
    if not menu.is_valid(parent):
        menu.insert_menu(verify + ".end", name, title)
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
        from klayout_tools.workbench import doctor, erc, generators, layer_panel, limits, lvs, overlay_view, pex, sidebar, signoff, tapeout_checks, template, template_check
        from klayout_tools.workbench import rust_verify
        edits.install()                    # tells the live checks of an edit at once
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
        rust_verify.install()
        pex.install()
        erc.install()
        tapeout_checks.install()
        limits.install(sdl)
        template.install(sdl)
        template_check.install(sdl)
        generators.install()
        doctor.install()
        _install_manual_actions(mw)
        sidebar.install(sdl).build_tools()     # every action is registered now
        _state["sdl"] = sdl
    build(mw)
    return _state["sdl"]
