"""How many threads or parallel jobs one tool run may take.

``KT_DECK_THREADS``, when set, caps each run of a PDK deck, kpex, ngspice or CACE: the test runner sets it when it
runs several test modules at once, so their tools do not each take every core. Unset, every tool keeps its own
default.
"""

import os


def tool_threads(default=None):
    """``KT_DECK_THREADS`` as a number of at least 1 when it is set, else ``default``."""
    try:
        n = int(os.environ.get("KT_DECK_THREADS", ""))
    except ValueError:
        return default
    return max(1, n)
