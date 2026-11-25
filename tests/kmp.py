"""Where the tests find klayout-magic-pcells (uoftasic/klayout-magic-pcells).

klayout-tools depends on it for the Magic-backed device libraries (the
``klayout_magic_pcells`` package) and borrows a few of its test helpers.
Its checkout is ``$KMP_REPO``, else a sibling folder ``../klayout-magic-pcells``.

Importing this module puts its ``python`` folder on ``sys.path``. Its test
helpers are loaded by path (``helper("tests/parity/drc.py")``) because both
repositories call their test package ``tests``.
"""

import importlib.util
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KMP_REPO = os.path.abspath(os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells"))
KMP_PY = os.path.join(KMP_REPO, "python")
HAVE_KMP = os.path.isfile(os.path.join(KMP_PY, "klayout_magic_pcells", "__init__.py"))

if HAVE_KMP and KMP_PY not in sys.path:
    sys.path.append(KMP_PY)

_LOADED = {}


def helper(rel):
    """A module of klayout-magic-pcells' repository, by its path in it."""
    if rel not in _LOADED:
        path = os.path.join(KMP_REPO, rel)
        if not os.path.isfile(path):
            raise ImportError("klayout-magic-pcells test helper %s not found (KMP_REPO=%s)" % (rel, KMP_REPO))
        name = "kmp_" + rel[:-3].replace("/", "_")
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        _LOADED[rel] = mod
    return _LOADED[rel]
