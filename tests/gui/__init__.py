"""GUI tests: KLayout under Xvfb.

``klayout_env(work, env)`` gives KLayout a home of its own whose salt holds only klayout-tools and
klayout-magic-pcells, so salt packages installed for the user (and whatever dialogs they open on a new view) stay
out of a test run.
"""

import os


def klayout_env(work, env=None):
    """``env`` (default ``os.environ``) with KLAYOUT_HOME and KLAYOUT_PATH pointing at a fresh home under ``work``:
    its ``salt`` links to the user's klayout-tools and klayout-magic-pcells packages; the other KLAYOUT_PATH
    entries (the PDK's tech folder) are kept, the user's own KLayout home is dropped."""
    env = dict(os.environ if env is None else env)
    user = os.path.realpath(env.get("KLAYOUT_HOME") or os.path.expanduser("~/.klayout"))
    home = os.path.join(work, "klayout_home")
    salt = os.path.join(home, "salt")
    os.makedirs(salt, exist_ok=True)
    for name in ("klayout-tools", "klayout-magic-pcells"):
        src = os.path.join(user, "salt", name)
        if os.path.exists(src):
            os.symlink(os.path.realpath(src), os.path.join(salt, name))
    rest = [p for p in env.get("KLAYOUT_PATH", "").split(":")
            if p and os.path.realpath(p) != user]
    env["KLAYOUT_HOME"] = home
    env["KLAYOUT_PATH"] = ":".join([home] + rest)
    return env
