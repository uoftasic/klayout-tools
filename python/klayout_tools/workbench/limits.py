"""Layout limits from the menu (roadmap TPO-1): the highest metal and the devices a layout may not use
(``core.limits``), kept in its sidecar.

    klayout-tools > More tools > Verify > Layout limits...      action verify.limits

Installing it also adds the limits to live DRC's quick checks and tells the generators' forms which layout is being
edited, so a top metal above the limit shows the error icon.
"""

import pya

from klayout_tools.core import actions, limits
from klayout_tools.core import pdk as core_pdk

ACTION = "verify.limits"
TITLE = "Layout limits"
NO_LIMIT = "no limit"
_state = {"action": None, "sdl": None}


def _table(cv):
    """The rule table of the layout's PDK (its link's, else its technology's), or None."""
    from klayout_tools import pdk as pdk_rules
    link = _state["sdl"].session.file_link(cv.layout(), cv.filename() or None)
    pdk = (link or {}).get("pdk") or core_pdk.name(cv.technology)
    return pdk_rules.get(pdk) if pdk in pdk_rules.NAMES else None


def _current():
    """(layout, rule table) of the view's active layout, or None (``core.limits.current``)."""
    mw = pya.Application.instance().main_window()
    view = mw.current_view() if mw is not None else None
    cv = view.active_cellview() if view is not None else None
    if cv is None or not cv.is_valid():
        return None
    table = _table(cv)
    return (cv.layout(), table) if table is not None else None


def set_limits(view, top_metal=None, forbid=()):
    """Set the active layout's limits as one undo step. ValueError for a metal its PDK does not have."""
    cv = view.active_cellview()
    table = _table(cv)
    if table is None:
        raise ValueError("the layout's technology is not sky130A or gf180mcuD")
    view.transaction(TITLE)
    try:
        _state["sdl"].session.set_limits(cv.layout(), table, top_metal, forbid, cv.filename() or None)
    finally:
        view.commit()
    return limits.get(cv.layout())


def dialog(table, data, exec_dialog=True):
    """The form for ``data`` (``core.limits.get``). Returns (top metal or None, [names]), or None when cancelled;
    ``exec_dialog`` False returns (dialog, read, widgets) for tests."""
    dlg = pya.QDialog(pya.Application.instance().main_window())
    dlg.windowTitle = TITLE
    form = pya.QFormLayout(dlg)
    top = pya.QComboBox(dlg)
    names = [NO_LIMIT] + limits.metals(table)
    for name in names:
        top.addItem(name)
    top.currentIndex = names.index(data.get("top_metal")) if data.get("top_metal") in names else 0
    top.toolTip = "The router stops at this metal, and Live DRC marks every shape above it."
    forbid = pya.QLineEdit(", ".join(data.get("forbid", ())), dlg)
    forbid.toolTip = "Cell names, separated by commas; * and ? are wildcards, as in *cap_mim*, HW_FET"
    form.addRow("Highest metal", top)
    form.addRow("Devices not allowed", forbid)
    row = pya.QHBoxLayout()
    row.addStretch(1)
    for label, slot in (("Cancel", dlg.reject), ("OK", dlg.accept)):
        b = pya.QPushButton(label, dlg)
        b.clicked = lambda *_, action=slot: action()
        b.default = label == "OK"
        row.addWidget(b)
    form.addRow(row)

    def read():
        return (names[top.currentIndex] if top.currentIndex else None,
                [n.strip() for n in forbid.text.split(",") if n.strip()])
    if not exec_dialog:
        return dlg, read, dict(top=top, forbid=forbid)
    return read() if dlg.exec_() else None


def ask(view=None):
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or not cv.is_valid():
        mw.message("%s: open a layout first" % TITLE, 5000)
        return None
    table = _table(cv)
    if table is None:
        mw.message("%s: the layout's technology is not sky130A or gf180mcuD" % TITLE, 8000)
        return None
    values = dialog(table, limits.get(cv.layout()))
    if values is None:
        return None
    out = set_limits(view, *values)
    mw.message("%s: %s. DRC visible area marks what is outside them" % (TITLE, limits.text(cv.layout())), 10000)
    return out


def install(sdl):
    from klayout_tools.verify import engine
    from klayout_tools.verify import limits as verify_limits
    if pya.Application.instance().main_window() is None or _state["action"] is not None:
        return
    _state["sdl"] = sdl
    limits.current = _current
    if verify_limits.live_check not in engine.EXTRA_CHECKS:
        engine.EXTRA_CHECKS.append(verify_limits.live_check)
    a = pya.Action()
    a.title = TITLE + "..."
    a.on_triggered = lambda: ask()
    actions.register(ACTION, a)
    _state["action"] = a
