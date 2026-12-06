"""Menu and toolbar actions by ID.

Each package builds its ``pya.Action`` (title, shortcut, checkable, handler) and registers it here under a
stable ID. Menus, the Layout sidebar and the GUI tests reach an action by its ID instead of by menu path, so
the menu can be rearranged (PLT-2) without breaking them, and a checkable action has one state wherever it
appears.

    from klayout_tools.core import actions
    actions.register("schematic.live", a)
    actions.get("schematic.live").checked
    actions.trigger("route.all")

IDs are ``<area>.<name>``, with the area named after the package that will own it (docs/archive/unification.md).
"""

_registry = {}


def register(action_id, action):
    """Store ``action`` under ``action_id`` and return it. Registering an ID again replaces the action (KLayout
    reruns autorun macros on reload)."""
    if not action_id or "." not in action_id:
        raise ValueError("action IDs are <area>.<name>: %r" % (action_id,))
    _registry[action_id] = action
    return action


def get(action_id):
    """The action registered under ``action_id``, or None."""
    return _registry.get(action_id)


def trigger(action_id):
    """Trigger the action as a menu click would. KeyError if no action has that ID."""
    action = _registry.get(action_id)
    if action is None:
        raise KeyError("no action %r (have: %s)" % (action_id, ", ".join(sorted(_registry)) or "none"))
    action.trigger()


def ids():
    return sorted(_registry)


def clear():
    """Forget every action (tests)."""
    _registry.clear()


_borrowed = {}          # owner -> [(menu item, its own shortcut)]


def borrow_shortcuts(owner, keys):
    """Free ``keys`` (shortcut strings such as "0") from KLayout's own menu items while a tool of ``owner`` needs
    them (a tool's ``activated``); ``return_shortcuts(owner)`` (its ``deactivated``) puts them back. Nothing is
    written to KLayout's configuration."""
    import pya
    if _borrowed.get(owner):
        return
    menu = pya.Application.instance().main_window().menu()
    taken = _borrowed.setdefault(owner, [])

    def walk(path):
        for item in menu.items(path):
            action = menu.action(item)
            if action.effective_shortcut() in keys:
                taken.append((item, action.shortcut))
                action.shortcut = pya.Action.NoKeyBound
            if menu.is_menu(item):
                walk(item)
    walk("")


def return_shortcuts(owner):
    import pya
    taken = _borrowed.pop(owner, [])
    if taken:
        menu = pya.Application.instance().main_window().menu()
        for item, shortcut in reversed(taken):
            menu.action(item).shortcut = shortcut
