"""Every integer user-property key that klayout-tools writes into a layout, with its owner.

KLayout stores these in GDS and OASIS. A key is only safe if no other writer uses it on the same objects, so
every key is declared here; ``tests/core`` checks that keys are unique except for the clashes listed in
``SHARED``.

    from klayout_tools.core import props
    inst.set_property(props.SDL_INSTANCE, "sdl:XM1")
"""

from collections import namedtuple

Key = namedtuple("Key", "name key on owner value")

REGISTRY = (
    Key("SDL_INSTANCE", 1, "instances", "schematic.importer", '"sdl:" + schematic instance name'),
    Key("CC_UNIT", 6, "instances inside a CC_ARRAY variant", "matching.placer",
        '"device=<name>;row=<i>;col=<j>"'),
    Key("RTL_PIN", 2, "shapes on the RTL pin-plan layer", "schematic.rtl", '"<layer> <pin name>"'),
    Key("RTL_INSTANCE", 3, "instances", "schematic.rtl", '"sdl:rtl" on a placed RTL block'),
    Key("ROOM_OUTLINE", 4, "shapes on the room layer", "schematic.rooms", "the room path an RTL outline belongs to"),
    Key("RTL_PIN_EDGE", 5, "shapes on the RTL pin-plan layer", "schematic.rtl", "the room edge a pin is on"),
    Key("WELL_GROUP", 7, "shared well and tap instances", "schematic.well_groups", "group ID and geometry signature"),
    Key("WELL_MEMBER", 8, "linked MOS instances", "schematic.well_groups", "ID of the device's shared well group"),
    Key("DEVICE_HOME", 9, "linked instances", "schematic.importer",
        'JSON {"<library>/<cell>": [x, y]}: the top left corner (um) a device last had as each cell'),
    Key("MOS_SWAP", 10, "linked MOS instances", "schematic.abut",
        '"1": source and drain strips swapped, so the end strips of an even-finger device are its source (PLC-3)'),
    Key("ABUT", 11, "linked MOS instances", "schematic.abut",
        'JSON [[a, a\'s end terminal, b, b\'s end terminal], ...]: the abutments the device is in (PLC-3)'),
    Key("STDCELL_FILL", 12, "tap and end-cap instances", "schematic.stdcells",
        '"tap" or "endcap": a standard cell Place in row added (SCH-4), replaced when the row is placed again'),
    Key("FOLD", 13, "linked MOS instances", "schematic.fold",
        "the number of fingers a device is drawn with when it is not the schematic's (PLC-3)"),
    Key("ROUTE_BRANCH", 126, "shapes", "route.branches", '"klayout-tools:route:" + branch id'),
    Key("ROUTE_WIDTH", 127, "shapes", "route.branches", "the wire width a branch was routed at, um (RTE-11)"),
    Key("ROUTE_SHIELD", 129, "shapes", "route.shield", "the net a shield and its ties were drawn for (RTE-7)"),
    Key("ROUTE_PATH", 128, "the first shape of a routed leg", "route.branches",
        '"<first>-<last> member;<layer>,<x>,<y>;...": the centreline the leg was drawn from, dbu (RTE-10)'),
)

# Clashes known to be harmless (none since PLT-2 moved CC_ARRAY's key off 1).
SHARED = set()

BY_NAME = {k.name: k for k in REGISTRY}

SDL_INSTANCE = BY_NAME["SDL_INSTANCE"].key
CC_UNIT = BY_NAME["CC_UNIT"].key
RTL_PIN = BY_NAME["RTL_PIN"].key
RTL_INSTANCE = BY_NAME["RTL_INSTANCE"].key
ROOM_OUTLINE = BY_NAME["ROOM_OUTLINE"].key
RTL_PIN_EDGE = BY_NAME["RTL_PIN_EDGE"].key
WELL_GROUP = BY_NAME["WELL_GROUP"].key
WELL_MEMBER = BY_NAME["WELL_MEMBER"].key
DEVICE_HOME = BY_NAME["DEVICE_HOME"].key
MOS_SWAP = BY_NAME["MOS_SWAP"].key
ABUT = BY_NAME["ABUT"].key
STDCELL_FILL = BY_NAME["STDCELL_FILL"].key
FOLD = BY_NAME["FOLD"].key
ROUTE_BRANCH = BY_NAME["ROUTE_BRANCH"].key
ROUTE_WIDTH = BY_NAME["ROUTE_WIDTH"].key
ROUTE_PATH = BY_NAME["ROUTE_PATH"].key
ROUTE_SHIELD = BY_NAME["ROUTE_SHIELD"].key

# The value of ROUTE_BRANCH: "<prefix><creation order>:<32-hex UUID>:<member number>". route.branches writes it;
# anything that copies or reads routed shapes (schematic.rooms) uses these rather than importing route.
ROUTE_PREFIX = "klayout-tools:route:"


def route_tag(order, uid, member):
    """The ROUTE_BRANCH value of member ``member`` of branch (``order``, ``uid``)."""
    return "%s%d:%s:%d" % (ROUTE_PREFIX, order, uid, member)


def route_branch(value):
    """((order, uid), member) from a ROUTE_BRANCH value, or None when it is not one."""
    if isinstance(value, str) and value.startswith(ROUTE_PREFIX):
        parts = value[len(ROUTE_PREFIX):].split(":")
        if len(parts) == 3:
            order, uid, member = parts
            if order.isdecimal() and member.isdecimal() and len(uid) == 32:
                return (int(order), uid), int(member)
    return None


def route_ownership(shape):
    """((order, uid), member) of a routed box, polygon or path (its ROUTE_BRANCH tag), else None."""
    if not (shape.is_box() or shape.is_polygon() or shape.is_path()):
        return None
    return route_branch(shape.property(ROUTE_BRANCH))


def route_path(first, last, nodes):
    """The ROUTE_PATH value of a leg whose shapes are members ``first`` to ``last`` of its branch, drawn from the
    centreline ``nodes`` [(layer name, x, y)] in dbu: its corners, and both ends of each via (the same point on
    two layers)."""
    return "%d-%d;" % (first, last) + ";".join("%s,%d,%d" % (name, x, y) for name, x, y in nodes)


def route_path_of(value):
    """(first, last, [(layer name, x, y)]) from a ROUTE_PATH value, or None when it is not one."""
    if not isinstance(value, str):
        return None
    head, _, rest = value.partition(";")
    try:
        first, last = (int(v) for v in head.split("-"))
        nodes = []
        for item in rest.split(";"):
            name, x, y = item.split(",")
            nodes.append((name, int(x), int(y)))
    except ValueError:
        return None
    return (first, last, nodes) if len(nodes) >= 2 and first <= last else None


def clashes():
    """Pairs of key names that share a number and are not declared in ``SHARED``."""
    out = []
    for i, a in enumerate(REGISTRY):
        for b in REGISTRY[i + 1:]:
            if a.key == b.key and frozenset((a.name, b.name)) not in SHARED:
                out.append((a.name, b.name))
    return out
