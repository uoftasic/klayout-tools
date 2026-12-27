"""GUI tests: KLayout under Xvfb.

``klayout_env`` is the environment the GUI tests run KLayout in: a KLayout home of its own, under the test's work
folder, whose Salt folder holds only the packages under test (klayout-tools and klayout-magic-pcells, linked to where
they are installed).

Other Salt packages the user or the image has installed are left out: they react to the same views and layouts, and
one that asks something in a modal box stops a test that drives KLayout from a timer (the iic-osic-tools images
bundle LayerShortcutsPlugin, which asks "Shortcut Conflict" when a sky130A layout is shown while KLayout's own 0 and
1 shortcuts are bound; docs/reference/upstream-findings.md, entry 39). The PDK's KLayout folders in ``KLAYOUT_PATH``
stay, so the technologies load as before. The desktop's session manager is left out: a KLayout under Xvfb that
registers with it exits ("ICE default IO error handler") when that connection breaks. KLayout runs with ``-nc`` in
these tests, so no configuration file is read either way.

The listener for xschem gets any free port: with a KLayout open on the desktop, port 2023 is taken, and the message that
says so replaces the status line some tests read.

    from tests.gui import klayout_env
    env = klayout_env(work, OUT=out, PDK="sky130A")
"""

import os

PACKAGES = ("klayout-tools", "klayout-magic-pcells")


def klayout_env(work, env=None, **variables):
    """``env`` (default ``os.environ``) plus ``variables``, with KLAYOUT_HOME set to ``work``/klayout_home (made
    here) and the user's KLayout home replaced by it in KLAYOUT_PATH, or put first on it when the path does not
    name that home: KLayout loads the Salt packages of every folder on the path."""
    base = dict(os.environ if env is None else env)
    home = base.get("KLAYOUT_HOME") or os.path.expanduser("~/.klayout")
    isolated = os.path.join(work, "klayout_home")
    os.makedirs(os.path.join(isolated, "salt"), exist_ok=True)
    for name in PACKAGES:
        installed = os.path.join(home, "salt", name)
        link = os.path.join(isolated, "salt", name)
        if os.path.isdir(installed) and not os.path.lexists(link):
            os.symlink(os.path.realpath(installed), link)
    env = dict(base, KT_LAYOUT_PORT="0")                # 0: the system picks a free one
    env.update(variables)
    env.pop("SESSION_MANAGER", None)
    env["KLAYOUT_HOME"] = isolated
    if env.get("KLAYOUT_PATH"):
        real = os.path.realpath(home)
        parts = [isolated if p and os.path.realpath(p) == real else p for p in env["KLAYOUT_PATH"].split(os.pathsep)]
        env["KLAYOUT_PATH"] = os.pathsep.join(parts if isolated in parts else [isolated] + parts)
    return env
