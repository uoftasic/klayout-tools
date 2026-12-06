"""The overlay layers: annotation that our tools write into a layout and that is never fabricated.

All of them are on layer 255. Each has one owner, the module that writes it. The layer-panel group and the
tapeout export that strips them are PLT-4 (docs/archive/overlays.md).

    from klayout_tools.core import overlays
    layout.layer(*overlays.PCELL_ERROR)
    overlays.is_overlay(255, 20)        # True
"""

from collections import namedtuple

Overlay = namedtuple("Overlay", "key layer datatype name owner")

REGISTRY = (
    Overlay("pcell_error", 255, 0, "PCell errors", "the PCells (power, centroid, gen)"),
    Overlay("room", 255, 20, "Rooms", "schematic.rooms"),
    Overlay("rtl_pin_plan", 255, 21, "RTL pin plans", "schematic.rtl"),
    Overlay("unit_label", 255, 30, "CC_ARRAY labels", "matching.placer"),
    Overlay("fill_keepout", 255, 40, "Fill keepouts", "verify.fill"),
)

BY_KEY = {o.key: o for o in REGISTRY}
_BY_LAYER = {(o.layer, o.datatype): o for o in REGISTRY}
if len(BY_KEY) != len(REGISTRY) or len(_BY_LAYER) != len(REGISTRY):
    raise ValueError("overlay keys and layers must be unique")


def layer(key):
    """(layer, datatype) of an overlay."""
    o = BY_KEY[key]
    return (o.layer, o.datatype)


def find(layer_number, datatype):
    """The Overlay on that layer, or None."""
    return _BY_LAYER.get((layer_number, datatype))


def is_overlay(layer_number, datatype):
    return (layer_number, datatype) in _BY_LAYER


PCELL_ERROR_RULE = "pcell_error"   # the rule name signoff reports failed PCells under


def pcell_errors(layout, top):
    """Every failed PCell under ``top``: [(instance path, cell title, message)], one per placed copy.

    A PCell that cannot draw leaves only a box and its error text on ``PCELL_ERROR``, which no DRC deck or LVS
    rule reads, so DRC alone would stay clean. The path is the instance cell names from ``top`` down, joined
    with "/" (empty when ``top`` itself holds the text)."""
    li = layout.find_layer(*PCELL_ERROR)
    if li is None:
        return []
    import klayout.db as db
    it = db.RecursiveShapeIterator(layout, top, li)
    it.shape_flags = db.Shapes.STexts
    out = []
    while not it.at_end():
        path = "/".join(layout.cell(e.cell_inst().cell_index).name for e in it.path())
        out.append((path, it.cell().display_title(), it.shape().text_string))
        it.next()
    return out


PCELL_ERROR = layer("pcell_error")      # a PCell that could not draw writes its error text here
ROOM = layer("room")                    # room outlines of schematic-driven layout
RTL_PIN_PLAN = layer("rtl_pin_plan")    # planned pins of an RTL room
UNIT_LABEL = layer("unit_label")        # CC_ARRAY's device name on each unit
# areas tapeout fill keeps out of (PLT-6), drawn by hand in the design itself: unlike rooms they are not moved into
# the sidecar's overlay, which only a layout linked to a schematic has, and fill is for chip tops that often are
# not; Save tapeout GDS strips them with the other overlays
FILL_KEEPOUT = layer("fill_keepout")
