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
    Key("ROUTE_BRANCH", 126, "shapes", "route.branches", '"klayout-tools:route:" + branch id'),
    Key("ROUTE_WIDTH", 127, "shapes", "route.branches", "the wire width a branch was routed at, um (RTE-11)"),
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
ROUTE_BRANCH = BY_NAME["ROUTE_BRANCH"].key
ROUTE_WIDTH = BY_NAME["ROUTE_WIDTH"].key


def clashes():
    """Pairs of key names that share a number and are not declared in ``SHARED``."""
    out = []
    for i, a in enumerate(REGISTRY):
        for b in REGISTRY[i + 1:]:
            if a.key == b.key and frozenset((a.name, b.name)) not in SHARED:
                out.append((a.name, b.name))
    return out
