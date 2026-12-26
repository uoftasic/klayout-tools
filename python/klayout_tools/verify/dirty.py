"""Dirty areas, now in ``klayout_tools.core.dirty`` (schematic uses them too, and may not import verify).
Kept so existing ``from klayout_tools.verify import dirty`` imports keep working."""

from klayout_tools.core.dirty import (  # noqa: F401
    FULL_HASH_CHILD, FULL_HASH_TOP, affected, cell_print, changed, difference, fingerprint, snapshot,
)
