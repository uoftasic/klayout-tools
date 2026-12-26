"""Route settings shared by the Route tool, the router's menu commands and room reconnect: the wire width (RTE-11),
and the bends of wires drawn by hand (RTE-20).

Not a UI module, so ``schematic`` can read the width through ``schematic.extensions`` ("route_width").
"""

from klayout_tools.schematic import extensions

_width = {"um": None}       # the wire width routes are drawn at, um (None: each layer's minimum)
_bends = {"slanted": False}


def route_width():
    """The wire width (um) the Route tool and the router draw at; None for each layer's minimum."""
    return _width["um"]


def set_route_width(width):
    """Set the wire width for the Route tool, Ctrl+click, Shift+click and Route all (None or 0: the minimum)."""
    _width["um"] = float(width) if width else None
    return _width["um"]


def slanted_bends():
    """Whether the Route tool draws wires with 45 degree bends where it can."""
    return _bends["slanted"]


def set_slanted_bends(on):
    _bends["slanted"] = bool(on)
    return _bends["slanted"]


extensions.register("route_width", route_width)
