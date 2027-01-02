"""KLayout GUI: "Shield a net…" (RTE-7), which net to shield and with which, or the constraint file's ``shield`` entries.
What is drawn and how is ``route.shield``; each use is one undo step.
"""

import pya

from . import maze, priority, shield

TITLE = "Shield a net"


def selected_net(view, layout, cell, sidecar, table):
    """The net of the first selected wire, or None."""
    from klayout_tools.schematic.terminals import inside_point
    for o in view.object_selection:
        if o.is_cell_inst() or o.cv_index != view.active_cellview().index() or o.shape.is_text():
            continue
        info = layout.get_info(o.layer)
        name = table.layer_name((info.layer, info.datatype))
        router = maze.Router(layout, cell, table)
        if name not in router.regions or o.shape.polygon is None:
            continue
        at = inside_point(o.shape.polygon.transformed(o.trans()), layout.dbu)
        here = router.l2n.probe_net(router.regions[name], at)
        terms = maze.net_terminals(layout, cell, sidecar, table, (router.l2n, router.regions))
        for net, ts in terms.items() if here is not None else ():
            if any((n := maze._net_or_none(router, t)) and n.cluster_id == here.cluster_id for t in ts):
                return net
    return None


def quiet_net(sidecar, entries, net=None):
    """The net to offer as the shield: the constraint file's for ``net``, or the one most bodies are on."""
    for n, by, _ in entries:
        if net and n.upper() == net.upper():
            return by
    bodies = [spec["terminals"]["B"] for spec in sidecar["instances"].values()
              if isinstance(spec.get("terminals"), dict) and spec["terminals"].get("B")]
    grounds = [b for b in bodies if any(word in b.upper() for word in ("VSS", "GND", "VSUB"))]
    return max(sorted(set(grounds or bodies)), key=(grounds or bodies).count) if bodies else None


def draw(view, context, entries, how):
    """Shield ``entries`` [(net, by, layers)] in one undo step. Returns ([shield.Result], [(net, reason)])."""
    layout, cell, sidecar, table = context
    done, failed = [], []
    view.transaction(TITLE)
    try:
        for net, by, layers in entries:
            try:
                done.append(shield.shield(layout, cell, sidecar, table, net, by, layers=layers,
                                          rules=how.get("rules"), routing=how.get("layers")))
            except (maze.NoRoute, KeyError, ValueError) as e:
                failed.append((net, str(e.args[0]) if e.args else str(e)))
    finally:
        view.commit()
    return done, failed


def take_out(view, context, net=None):
    """Remove the shields for ``net`` (None: all) in one undo step; how many shapes that were."""
    view.transaction("Remove shields")
    try:
        return shield.remove(context[0], context[1], net)
    finally:
        view.commit()


def report(done, failed):
    parts = [shield.text(r) for r in done] + ["%s: %s" % f for f in failed]
    return "Shield: " + "; ".join(parts)


def dialog(view, context, entries, apply, exec_dialog=True):
    """Ask for the net and its shield. ``entries``: the constraint file's. ``apply(what, value)`` does it: ("draw",
    [(net, by, layers)]) or ("remove", net). Returns the widgets."""
    layout, cell, sidecar, table = context
    nets = priority.nets(sidecar)
    d = pya.QDialog(pya.Application.instance().main_window())
    d.setWindowTitle(TITLE)
    column = pya.QVBoxLayout(d)
    intro = pya.QLabel("Fills the free space beside the net's wires with metal of the other net and joins it to that "
                       "net. Use it after routing. A shield drawn earlier for the same net is replaced.", d)
    intro.setWordWrap(True)
    column.addWidget(intro)
    form = pya.QWidget(d)
    grid = pya.QGridLayout(form)
    picks = {}
    first = selected_net(view, *context)
    for row, (name, title) in enumerate((("net", "Shield net"), ("by", "with net"))):
        grid.addWidget(pya.QLabel(title, form), row, 0)
        picks[name] = pya.QComboBox(form)
        picks[name].addItems(nets)
        grid.addWidget(picks[name], row, 1)
    column.addWidget(form)
    buttons = pya.QWidget(d)
    line = pya.QHBoxLayout(buttons)
    made = {}
    for name, title in (("file", "All in the constraint file (%d)" % len(entries)), ("remove", "Remove its shield"),
                        ("cancel", "Cancel"), ("ok", "Shield")):
        made[name] = pya.QPushButton(title, buttons)
        made[name].setAutoDefault(name == "ok")
        line.addWidget(made[name])
    made["file"].setEnabled(bool(entries))
    column.addWidget(buttons)

    def choose(name, net):
        if net in nets:
            picks[name].currentIndex = nets.index(net)

    def look(*_):
        net = picks["net"].currentText
        made["ok"].setEnabled(net != picks["by"].currentText)
        made["remove"].setEnabled(bool(shield.shapes_for(layout, cell, net)))

    def other(*_):
        choose("by", quiet_net(sidecar, entries, picks["net"].currentText))
        look()

    choose("net", first or next((n for n, _, _ in entries), None))
    other()
    picks["net"].currentIndexChanged = other
    picks["by"].currentIndexChanged = look

    def finish(what, value):
        d.accept()
        return apply(what, value)

    def layers_of(net, by):
        return next((ls for n, b, ls in entries if (n.upper(), b.upper()) == (net.upper(), by.upper())), None)

    def ok(*_):
        net, by = picks["net"].currentText, picks["by"].currentText
        return finish("draw", [(net, by, layers_of(net, by))])

    actions = {"ok": ok, "file": lambda *_: finish("draw", entries),
               "remove": lambda *_: finish("remove", picks["net"].currentText), "cancel": lambda *_: d.reject()}
    for name, button in made.items():
        button.clicked = actions[name]
    out = dict(made, dialog=d, do=actions, choose=choose, **{"pick_" + k: v for k, v in picks.items()})
    if exec_dialog:
        d.exec_()
    return out
