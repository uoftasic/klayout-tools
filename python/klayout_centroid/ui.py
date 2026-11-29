"""Insert an editable CC_ARRAY through the layout's Tools menu."""

import pya

from . import pcell
from .rules import for_library

MENU = "tools_menu.insert_cc_array"
_action = None


def insert_at_center():
    window = pya.Application.instance().main_window()
    view = window.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None or not cv.layout().is_editable():
        window.message("CC_ARRAY: open a layout cell in edit mode first", 5000)
        return

    layout = cv.layout()
    unit_params = {}
    for tech_names, unit, params in (
        (("sky130", "sky130A"), pcell.DEFAULT_UNIT, pcell.DEFAULT_UNIT_PARAMS),
        (("gf180mcu", "gf180mcuD"), pcell.GF180_UNIT, pcell.GF180_UNIT_PARAMS),
    ):
        if cv.technology in tech_names:
            unit_params = {"unit": unit, "unit_params": params}
            break
    center = view.box().center()
    view.transaction("Insert CC_ARRAY")
    try:
        variant = layout.create_cell(pcell.PCELL_NAME, pcell.LIBRARY_NAME, unit_params)
        if variant is None:
            raise ValueError("the centroid library could not create CC_ARRAY")
        if not variant.child_instances():
            layer = layout.find_layer(*pcell.ERROR_LAYER)
            errors = (shape.text_string for shape in variant.shapes(layer).each() if shape.is_text()) \
                if layer is not None else ()
            raise ValueError(next(iter(errors), "the selected unit generated no geometry"))
        library, _ = pcell.split_unit(variant.pcell_parameters_by_name()["unit"])
        grid = (for_library(library) or {}).get("grid", layout.dbu)
        offset = center - variant.dbbox().center()
        transform = pya.DTrans(round(offset.x / grid) * grid, round(offset.y / grid) * grid)
        instance = cv.cell.insert(pya.DCellInstArray(variant.cell_index(), transform))
    except Exception as error:
        window.message(f"CC_ARRAY placement failed: {error}", 10000)
        return
    finally:
        view.commit()
    view.add_missing_layers()
    view.max_hier()
    bounds = instance.dbbox()
    margin = max(bounds.width(), bounds.height()) * 0.2
    view.zoom_box(bounds.enlarged(margin, margin))
    selection = pya.ObjectInstPath()
    selection.cv_index, selection.top = cv.index(), cv.cell.cell_index()
    selection.append_path(pya.InstElement(instance))
    view.object_selection = [selection]
    window.message("CC_ARRAY inserted. Press Q to edit its parameters.", 5000)


def install():
    global _action
    window = pya.Application.instance().main_window()
    if window is None or window.menu().is_valid(MENU):
        return
    _action = pya.Action()
    _action.title = "Insert CC_ARRAY at view center"
    _action.on_triggered = insert_at_center
    window.menu().insert_item("tools_menu.end", "insert_cc_array", _action)
