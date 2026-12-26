"""What live DRC draws of a violation (roadmap VER-1), as geometry: the edges that are too close, where one of them
would have to be, and whether an edit brought it. ``ui`` draws them; everything here is in um and runs headless."""

import klayout.db as db

from . import results


def key(tier, rule, shape):
    """What makes a marker the same one from check to check."""
    return tier, rule, str(shape)


def edges(shape):
    """The parts to draw for a marker: both DEdges of an edge pair, other shapes as they are."""
    return [shape.first, shape.second] if isinstance(shape, db.DEdgePair) else [shape]


def brought(shape, edit, dbu):
    """Whether the marker touches what an edit changed (``edit``, a Region in dbu; None: not known)."""
    return edit is not None and not edit.is_empty() and results.in_scope(shape, edit, dbu)


def brought_of(markers, edit, dbu):
    """The (rule, shape) among ``markers`` for which ``brought`` holds, in one look at the edit for all of them."""
    if edit is None or edit.is_empty() or not markers:
        return []
    boxes = [shape.bbox().to_itype(dbu).enlarged(1, 1) for _, shape in markers]
    region = db.Region(boxes)
    region.merged_semantics = False
    touching = {(b.left, b.bottom, b.right, b.top) for b in (p.bbox() for p in region.interacting(edit).each())}
    return [m for m, b in zip(markers, boxes, strict=True) if (b.left, b.bottom, b.right, b.top) in touching]


def least(rule):
    """The smallest value a tier-0 rule allows ("met1 space < 0.14"), um; 0 for the name of a deck rule."""
    try:
        return float(rule.partition(" < ")[2])
    except ValueError:
        return 0.0


def target(rule, shape, edit=None, dbu=0.001):
    """The DEdge where one of the two edges of a tier-0 marker ("met1 space < 0.14") has to be at the nearest: the one
    that ``edit`` touches, else the second. It is legal for this marker alone. None where the two are not parallel or
    not side by side: a corner has no one place to go to."""
    need = least(rule)
    if not need or not isinstance(shape, db.DEdgePair):
        return None
    fixed, moving = shape.first, shape.second
    if brought(fixed, edit, dbu) and not brought(moving, edit, dbu):
        fixed, moving = moving, fixed
    if fixed.is_degenerate() or moving.is_degenerate() or not fixed.is_parallel(moving):
        return None
    along, length = moving.d(), moving.length()
    reach = [along.sprod(p - moving.p1) / length for p in (fixed.p1, fixed.p2)]
    if min(reach) >= length - dbu / 2 or max(reach) <= dbu / 2:
        return None
    across = db.DVector(-along.y, along.x) / length
    apart = across.sprod(moving.p1 - fixed.p1)
    if not dbu / 2 < abs(apart) < need:
        return None
    return moving.moved(across * ((need if apart > 0 else -need) - apart))
