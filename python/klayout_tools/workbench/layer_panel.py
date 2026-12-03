"""The overlay layers in KLayout's layer panel (roadmap PLT-4, overlays A2).

KLayout lists an overlay layer (``core.overlays``: rooms, RTL pin plans, PCell errors) as an unnamed ``255/20``
among the mask layers. This keeps them in one group at the end of the list instead, **Overlays: not
fabricated**, one named entry per overlay the layout has ("Rooms  255/20"), drawn as grey dashed outlines with
no fill so they read as annotation. The group can be collapsed or hidden as a whole.

The PDKs' layer files list every layer and purpose (sky130A's has 429 entries), so the first time a sky130A or
gf180mcuD layout is shown in a session, the panel's own "Hide Empty Layers" is switched on. Switching it off
again is respected for the rest of the session.

A layer one of our tools creates later (the first room of an import, the first pin plan) joins the group when
the tool commits its edit (``sync``, from ``overlay_view``'s commit hook), inside the edit's undo step: the layer
list is part of KLayout's undo, and changing it outside a transaction drops the undo history. A timer does the
same twice a second for anything else.

    from klayout_tools.workbench import layer_panel
    layer_panel.install()          # from the autorun macro, with a main window
"""

import pya

from klayout_tools.core import overlay_store, overlays
from klayout_tools.core import pdk as core_pdk

GROUP = "Overlays: not fabricated"
GREY = 0x808080
HOLLOW = 1          # KLayout's dither pattern 1: no fill
DASHED = 2          # line style 2: dashed
TICK_MS = 500
HIDE_EMPTY_FOR = ("sky130A", "gf180mcuD")

_state = {"timer": None, "seen": {}, "hide_done": False}


def entry_name(o):
    return "%s  %d/%d" % (o.name, o.layer, o.datatype)


def present(view):
    """[(cellview index, Overlay)] of the overlay layers each layout in ``view`` has."""
    out = []
    for i in range(view.cellviews()):
        layout = view.cellview(i).layout()
        for li in layout.layer_indexes():
            info = layout.get_info(li)
            o = overlays.find(info.layer, info.datatype)
            if o is not None:
                out.append((i, o))
    return sorted(set(out), key=lambda p: (p[0], p[1].layer, p[1].datatype))


def child_names(it):
    """The names of the entries under the layer-list iterator ``it``."""
    out = []
    c = it.first_child()
    while not c.at_end():
        out.append(c.current().name)
        c.next_sibling(1)
    return out


def _is_overlay_entry(node):
    return node.source_layer == 255 and overlays.is_overlay(node.source_layer, node.source_datatype)


def _node(cv_index, o, several):
    p = pya.LayerPropertiesNode()
    p.source = "%d/%d@%d" % (o.layer, o.datatype, cv_index + 1)
    p.name = entry_name(o) + (" @%d" % (cv_index + 1) if several else "")
    p.frame_color = p.fill_color = GREY
    p.dither_pattern = HOLLOW
    p.line_style = DASHED
    p.width = 1
    return p


def update(view):
    """Move ``view``'s overlay layers into the group (made or rebuilt as needed). Returns the overlays shown."""
    have = present(view)
    # the loose entries KLayout added for overlay layers, and our group, at the top level
    loose, group = [], None
    it = view.begin_layers()
    while not it.at_end():
        node = it.current()
        if not node.has_children() and _is_overlay_entry(node):
            loose.append(it.dup())
        elif node.has_children() and node.name == GROUP:
            group = it.dup()
        it.next_sibling(1)
    want = [entry_name(o) for _, o in have]
    if group is not None:
        names = [n.split(" @")[0] for n in child_names(group)]
        if names == want and not loose:
            return have
    for li in reversed(loose):               # back to front: the iterators stay valid
        view.delete_layer(li)
    if group is not None:
        group = _find_group(view)
        if group is not None:
            view.delete_layer(group)
    if have:
        node = pya.LayerPropertiesNode()
        node.name = GROUP
        # "@n" only tells designs apart: a design's overlay layout (PLT-5) is not another design
        several = sum(not overlay_store.is_overlay(view.cellview(i).layout()) for i in range(view.cellviews())) > 1
        for cv_index, o in have:
            node.add_child(_node(cv_index, o, several))
        view.insert_layer(view.end_layers(), node)
    return have


def _find_group(view):
    it = view.begin_layers()
    while not it.at_end():
        if it.current().has_children() and it.current().name == GROUP:
            return it.dup()
        it.next_sibling(1)
    return None


def _hide_empty(view):
    """Switch on Hide Empty Layers once per session, for the first sky130A or gf180mcuD layout shown."""
    if _state["hide_done"]:
        return
    if any(core_pdk.name(view.cellview(i).technology) in HIDE_EMPTY_FOR for i in range(view.cellviews())):
        pya.Application.instance().main_window().set_config("hide-empty-layers", "true")
        _state["hide_done"] = True


def _signature(view):
    return (view.cellviews(), tuple((i, o.key) for i, o in present(view)))


def _tick():
    mw = pya.Application.instance().main_window()
    view = mw.current_view() if mw is not None else None
    if view is None or view.cellviews() == 0:
        return
    sig = _signature(view)
    key = id(view)
    if _state["seen"].get(key) == sig:
        return
    _hide_empty(view)
    update(view)
    _state["seen"][key] = sig


def sync(view):
    """The tick's work for ``view``, when its overlays changed. Called inside an edit's transaction (the commit
    hook in ``overlay_view``): changing the layer list outside one makes KLayout drop the undo history."""
    sig = _signature(view)
    if _state["seen"].get(id(view)) == sig:
        return
    _hide_empty(view)
    update(view)
    _state["seen"][id(view)] = sig


def refresh():
    """Update the current view now (tests, and after a tool adds an overlay layer)."""
    _state["seen"].clear()
    _tick()


def install():
    mw = pya.Application.instance().main_window()
    if mw is None or _state["timer"] is not None:
        return
    timer = pya.QTimer(mw)
    timer.interval = TICK_MS
    timer.timeout = _tick
    timer.start()
    _state["timer"] = timer
