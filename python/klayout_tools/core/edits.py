"""Edits, told to the live checks as they happen (roadmap VER-1).

KLayout has no event for a changed layout, so Live DRC and Live connectivity look for changes every 150 ms. This saves
the wait for the edits that can be told: a box, path, polygon or instance drawn, moved or partially edited in KLayout
itself (its editor hooks), the items of its Edit menu (undo, delete, paste, rotate ...; by their key too), and what the
tools of this package do (``happened()`` after the edit). The polling finds the others, scripts for example, as before.

    edits.watch(callback)       # callback() once the edit is complete, once for several edits in a row
    edits.happened()            # after an edit of our own
"""

COMMITS = ("commit_shapes", "commit_instances", "commit_edit")      # of the editor hooks: the mouse or key is done

_watchers = []
_state = {"timer": None, "hooks": None, "items": [], "telling": False}


def watch(callback):
    if callback not in _watchers:
        _watchers.append(callback)


def happened(*_):
    """Tell the watchers when KLayout is back in its event loop: an edit is still inside its undo step here. Edits the
    watchers cause are not told."""
    if _state["timer"] is not None and not _state["telling"]:
        _state["timer"].start()


def _tell():
    _state["telling"] = True
    try:
        for callback in list(_watchers):
            callback()
    finally:
        _state["telling"] = False


def _items(menu, path):
    for item in menu.items(path):
        if menu.is_menu(item):
            yield from _items(menu, item)
        elif not menu.is_separator(item):
            yield item


def install():
    """With a main window: the timer that tells the watchers, the editor hooks of KLayout 0.29.1 or newer, and the Edit
    menu. An item says so before it has done its work, and the timer is after that."""
    import pya
    mw = pya.Application.instance().main_window()
    if mw is None or _state["timer"] is not None:
        return
    timer = pya.QTimer(mw)
    timer.singleShot, timer.interval, timer.timeout = True, 0, _tell
    _state["timer"] = timer
    if hasattr(pya, "EditorHooks"):
        hooks = type("EditHooks", (pya.EditorHooks,), dict.fromkeys(COMMITS, happened))()
        hooks.register("klayout_tools_edits")
        _state["hooks"] = hooks
    menu = mw.menu()
    for item in _items(menu, "edit_menu") if menu.is_valid("edit_menu") else ():
        action = menu.action(item)
        action.on_triggered += happened
        _state["items"].append(action)       # the connection lives as long as this object
