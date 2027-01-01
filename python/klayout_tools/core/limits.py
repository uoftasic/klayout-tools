"""Layer and device limits of a layout (roadmap TPO-1): the highest metal it may use, and devices it may not.

A shared tapeout often keeps the top metals for itself. The limits are one setting per layout file. While the
layout is open they are a layout property (``KEY``), so setting them is undone like any edit and marks the layout
modified, a copy made with ``Layout.assign`` has them too, and GDS does not carry them. On disk they are the
sidecar's ``limits`` (``schematic.session`` reads and writes them):

    "limits": {"top_metal": "met3", "forbid": ["*cap_mim*", "HW_FET"]}

``top_metal`` is a metal of the rule table (``met3``, ``metal3``); ``forbid`` are cell names, with ``*`` and ``?``
as wildcards, in any case. Functions that need the metals take the PDK's rule table.

    from klayout_tools.core import limits
    limits.set(layout, table, "met3", ["*cap_mim*"])
    limits.allowed(layout, table, ["li", "met1", "met2", "met3", "met4"])      # up to met3
    limits.device_reason(layout, table, "sky130_fd_pr__cap_mim_m3_1")          # why it may not be used, or None
"""

import fnmatch
import json
import re

KEY = "kt_limits"

# () -> (layout, rule table) of the layout being edited, or None: set by the workbench, so that a PCell's form can
# say a metal is above the limit (a PCell is drawn in its library and does not know the design)
current = None


def metals(table):
    """The routing metals of the PDK's stack, bottom to top."""
    return [entry[0] for entry in table.stack]


def get(layout):
    """{"top_metal": name, "forbid": [names]} with only the limits that are set; {} without any."""
    text = layout.property(KEY)
    return json.loads(text) if text else {}


def put(layout, data):
    """Store ``data`` (as ``get`` returns it, e.g. from a sidecar) without checking it."""
    data = {k: v for k, v in (data or {}).items() if k in ("top_metal", "forbid") and v}
    text = json.dumps(data, sort_keys=True) if data else None
    if layout.property(KEY) != text:
        layout.set_property(KEY, text)


def set(layout, table, top_metal=None, forbid=()):      # noqa: A001 - read as limits.set
    """Set the limits (none: no limit). ValueError for a metal the PDK does not have."""
    if top_metal and top_metal not in metals(table):
        raise ValueError("%r is not a metal of %s (%s)" % (top_metal, table.name, ", ".join(metals(table))))
    names = list(dict.fromkeys(n.strip() for n in forbid if n.strip()))
    put(layout, {"top_metal": top_metal, "forbid": names})


def top_index(layout, table):
    """The index of the highest allowed metal in ``metals(table)``, or None without a limit. ValueError when the
    stored metal is not one of this PDK."""
    top = get(layout).get("top_metal")
    if not top:
        return None
    if top not in metals(table):
        raise ValueError("the layout's highest metal, %r, is not a metal of %s" % (top, table.name))
    return metals(table).index(top)


def metal_reason(layout, table, metal):
    """Why ``metal`` may not be used ("met4 is above this layout's highest metal, met3"), or None."""
    top = top_index(layout, table)
    names = metals(table)
    if top is None or metal not in names or names.index(metal) <= top:
        return None
    return "%s is above this layout's highest metal, %s" % (metal, names[top])


def allowed(layout, table, names):
    """Those of the metals ``names`` that may be used, in order."""
    return [n for n in names if metal_reason(layout, table, n) is None]


def forbidden_layers(layout, table):
    """[layer name] of the metals above the highest one and the cuts that lead up to them."""
    top = top_index(layout, table)
    if top is None:
        return []
    out = []
    for k, entry in enumerate(table.stack):
        if k > top:
            out.append(entry[0])
        if k >= top and entry[1]:
            out.append(entry[1])
    return out


def device_name(cell):
    """A device cell's own name, without what klayout-magic-pcells (``__kmp_<hash>``) and KLayout (``$1``) add."""
    return re.sub(r"(__kmp_[0-9a-f]+)?(\$\d+)*$", "", cell)


def device_reason(layout, table, cell, params=None):
    """Why the device or generator cell ``cell`` may not be used: a name in ``forbid``, or a MIM capacitor whose
    top plate is contacted on a metal above the highest one. ``params``: the cell's parameters, for a cell that holds
    the device they name (DECAP). None when it may."""
    cell = device_name(cell)
    for pattern in get(layout).get("forbid", ()):
        if fnmatch.fnmatchcase(cell.lower(), pattern.lower()):
            return "%s is not allowed in this layout" % cell
    metal = table.mim_metal(cell, params)
    why = metal_reason(layout, table, metal) if metal else None
    return "%s: %s" % (cell, why) if why else None


def current_metal_reason(pdk, metal):
    """``metal_reason`` in the layout being edited; None when there is none, or it is of another PDK."""
    context = current() if current is not None else None
    if context is None or context[1].name != pdk:
        return None
    return metal_reason(context[0], context[1], metal)


def text(layout):
    """The limits in words, for a message."""
    data = get(layout)
    parts = []
    if data.get("top_metal"):
        parts.append("highest metal %s" % data["top_metal"])
    if data.get("forbid"):
        parts.append("not allowed: %s" % ", ".join(data["forbid"]))
    return "; ".join(parts) or "none"
