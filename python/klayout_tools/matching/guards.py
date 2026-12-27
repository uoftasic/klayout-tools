"""Align and strap the individual guard rings of CC_ARRAY units."""

import math

import klayout.db as db

from klayout_tools import pdk

from .pattern import PatternError


def _frame(region, parameter="overlap_guards"):
    """Return the polygon and opening of a rectangular ring in a layer's geometry."""
    for polygon in region.each():
        if polygon.holes() != 1:
            continue
        opening = db.Polygon(list(polygon.each_point_hole(0)))
        outer, inner = polygon.bbox(), opening.bbox()
        if (opening.is_box() and polygon.area() == outer.area() - inner.area()
                and inner.left - outer.left == outer.right - inner.right
                and inner.bottom - outer.bottom == outer.top - inner.top):
            return polygon, inner
    option = "Guard-ring overlap" if parameter == "overlap_guards" else "Metal1 over the guards"
    raise PatternError(f"{option} needs a rectangular contacted ring on the unit.", parameter)


def _too_close(a, b, space):
    return not (a & b).is_empty() or not a.separation_check(b, space).is_empty()


def _region(layout, cell, layer):
    index = layout.find_layer(*layer)
    return db.Region() if index is None else db.Region(cell.begin_shapes_rec(index)).merged()


def add_met1(layout, cell, unit, placements, pdk_name):
    """Connect a metal1 strap to the placed units' guard rails through mcon."""
    table = pdk.get(pdk_name)
    layers = pdk.GENERIC_LAYERS[pdk_name]
    tap = _region(layout, unit, table.layer(layers["tap"]))
    rail, _ = _frame(tap, "guard_met1")
    if pdk_name == "gf180mcuD":
        # The contacts already land on metal1.
        metal = _region(layout, unit, table.layer("metal1"))
        _frame(db.Region(rail) & metal, "guard_met1")
        return

    guard = db.Region(rail) & _region(layout, unit, table.layer("li"))
    _frame(guard, "guard_met1")
    guard_sites = _region(layout, unit, table.layer("licon")).inside(guard)
    rails, sites = db.Region(), db.Region()
    for placement in placements:
        shift = db.Trans(placement["origin"].to_itype(layout.dbu))
        rails.insert(guard.transformed(shift))
        sites.insert(guard_sites.transformed(shift))
    rails.merge()

    # Licon and mcon have the same cut size, but mcon requires more spacing.
    # Place at a subset of the licon sites, leaving cuts already on the guard in place.
    enc = round(table.um("met1_mcon_enc1") / layout.dbu)
    mcon_space = round(table.um("mcon_s") / layout.dbu)
    mcon_layer = table.layer("mcon")
    metal_layer = table.layer("met1")
    existing_cuts = _region(layout, cell, mcon_layer)
    guard_cuts = existing_cuts.inside(rails)
    strap = rails.sized(enc)
    existing_metal = _region(layout, cell, metal_layer)
    signal_metal = existing_metal.not_interacting(guard_cuts)
    metal_space = round(table.um("met1_s") / layout.dbu)
    if not strap.space_check(metal_space).is_empty():
        raise PatternError("Metal1 over the guard rails is too close to adjacent rails. Increase the unit gap.",
                           "guard_met1")
    if _too_close(strap, signal_metal, metal_space):
        raise PatternError("Metal1 over the guard is too close to device or routing metal1.", "guard_met1")
    available = sites.merged().not_overlapping(existing_cuts.sized(mcon_space))
    cuts, keepouts = db.Region(), []
    for site in available.each():
        box = site.bbox()
        if not any(box.overlaps(keepout) for keepout in keepouts):
            cuts.insert(box)
            keepouts.append(box.enlarged(mcon_space, mcon_space))
    if rails.is_empty() or not rails.not_interacting(guard_cuts + cuts).is_empty():
        raise PatternError("No metal1 contact fits on one of the guard rails.", "guard_met1")
    cell.shapes(layout.layer(*mcon_layer)).insert(cuts)
    cell.shapes(layout.layer(*metal_layer)).insert(strap)


def pitches(layout, unit, pdk_name, rules, overlap_x, overlap_y):
    """Return optional pitch overrides in um, after checking both edge and corner neighbours."""
    table = pdk.get(pdk_name)
    layers = pdk.GENERIC_LAYERS[pdk_name]
    active, cut = (table.layer(layers[n]) for n in ("tap", "licon"))
    metal = table.layer(layers.get("li", layers["met1"]))
    regions = {key: region for key in rules["layers"] if not (region := _region(layout, unit, key)).is_empty()}

    rail, opening = _frame(regions.get(active, db.Region()))
    strap, metal_opening = _frame(regions.get(metal, db.Region()))
    contacts = regions.get(cut, db.Region())
    guard_cuts = set(contacts.inside(db.Region(rail) & db.Region(strap)).each())
    if not guard_cuts:
        raise PatternError("Guard-ring overlap needs contacts between the tap and guard metal.", "overlap_guards")
    # Opposing rail centres have to align on both layers. Work in integer database units until placement.
    def spans(polygon, inner):
        bb = polygon.bbox()
        return bb.width() + inner.width(), bb.height() + inner.height()

    spans_active, spans_metal = spans(rail, opening), spans(strap, metal_opening)
    use_overlap = (overlap_x, overlap_y)
    for enabled, tap_span, metal_span in zip(use_overlap, spans_active, spans_metal):
        pitch_steps = tap_span * layout.dbu / (2 * rules["grid"])
        if enabled and (tap_span != metal_span or tap_span % 2 or abs(pitch_steps - round(pitch_steps)) > 1e-9):
            raise PatternError("Facing guard rails cannot align on the placement grid.", "overlap_guards")
    px, py = (span // 2 if enabled else None for span, enabled in zip(spans_active, use_overlap))

    cuts = set(contacts.each())
    guards = {active: db.Region(rail), metal: db.Region(strap)}
    neighbours = [(px, 0)] if px is not None else []
    if py is not None:
        neighbours.append((0, py))
        if px is not None:
            neighbours.extend(((px, py), (px, -py)))
    for dx, dy in neighbours:
        shift = db.Trans(dx, dy)
        for key, region in regions.items():
            spacing, mode = rules["layers"][key]
            if mode != "keep":
                continue
            space = math.ceil(spacing / layout.dbu - 1e-9)
            if key == cut:
                # Exact duplicate guard cuts are allowed. Check every other inter-unit pair.
                moved = {polygon.transformed(shift) for polygon in cuts}
                common = guard_cuts & {polygon.transformed(shift) for polygon in guard_cuts}
                unsafe = _too_close(db.Region(list(cuts - common)), db.Region(list(moved - common)), space)
            elif key in guards:
                # The unit already provides clearance to its own rail. Check its core against only
                # the neighbour's geometry outside that rail, and vice versa.
                guard = guards[key]
                moved = region.transformed(shift)
                unsafe = (_too_close(region - guard, moved - guard, space)
                          or _too_close(region - guard.transformed(shift), moved - guard.transformed(shift), space))
            else:
                unsafe = _too_close(region, region.transformed(shift), space)
            if unsafe:
                raise PatternError("Overlapping the guard rings crowds %s. Increase the unit's guard clearance "
                                   "or give the affected axis a positive gap." % table.layer_name(key),
                                   "overlap_guards")
        for a, b in rules.get("exclusive", ()):
            if a in regions and b in regions and (
                    not (regions[a] & regions[b].transformed(shift)).is_empty()
                    or not (regions[b] & regions[a].transformed(shift)).is_empty()):
                raise PatternError("Overlapping the guard rings overlaps opposite implants.", "overlap_guards")
    return tuple(pitch * layout.dbu if pitch is not None else None for pitch in (px, py))
