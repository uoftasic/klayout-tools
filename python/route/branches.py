"""Persistent ownership for the wire, pads and cuts inserted by the Route tool."""

from uuid import uuid4

import klayout.db as db

# Use a numeric GDS property. The prefix distinguishes this from other users of the attribute.
PROPERTY = 126
PREFIX = "klayout-tools:route:"


class UnrouteError(ValueError):
    pass


def ownership(shape):
    """The branch key (creation order and UUID) and member number, if present."""
    if not (shape.is_box() or shape.is_polygon() or shape.is_path()):
        return None
    value = shape.property(PROPERTY)
    if isinstance(value, str) and value.startswith(PREFIX):
        parts = value[len(PREFIX):].split(":")
        if len(parts) == 3:
            order, uid, member = parts
            if order.isdecimal() and member.isdecimal() and len(uid) == 32:
                return (int(order), uid), int(member)
    return None


class Branch:
    def __init__(self, layout, cell, table):
        self.layout, self.cell, self.table = layout, cell, table
        self.order = 1 + max((tag[0][0] for li in layout.layer_indexes() for shape in cell.shapes(li).each()
                              if (tag := ownership(shape)) is not None), default=0)
        self.uid = uuid4().hex
        self.member = 0

    def insert(self, geometry):
        """Insert another leg, returning (layer name, shape) handles for undo and editing."""
        handles = []
        for name, region in geometry.items():
            shapes = self.cell.shapes(self.layout.layer(*self.table.layer(name)))
            for polygon in region.each():
                value = "%s%d:%s:%d" % (PREFIX, self.order, self.uid, self.member)
                handles.append((name, shapes.insert(db.PolygonWithProperties(polygon, {PROPERTY: value}))))
                self.member += 1
        return handles


def removable_shapes(layout, cell, branch):
    """Return a branch's members if removing them can leave later branches intact.

    A later branch may have landed on this one. Keep it in place if that contact
    uses copper outside the metal already present before this branch was drawn.
    """
    members = {}
    contacts = []
    for li in layout.layer_indexes():
        removed, later, earlier = db.Region(), db.Region(), db.Region()
        for shape in cell.shapes(li).each():
            tag = ownership(shape)
            if tag is not None and tag[0] == branch:
                if tag[1] in members:
                    raise UnrouteError("This branch has copied route shapes with the same ownership")
                members[tag[1]] = shape
                removed.insert(shape.polygon)
            elif tag is not None and tag[0][0] >= branch[0]:
                later.insert(shape.polygon)
            elif shape.is_box() or shape.is_polygon() or shape.is_path():
                earlier.insert(shape.polygon)
        if not removed.is_empty() and not later.is_empty() and not later.interacting(removed).is_empty():
            contacts.append((li, removed, later, earlier))
    if not members:
        raise UnrouteError("No shapes belong to the selected branch")
    for li, removed, later, earlier in contacts:
        # Include the unchanged device and block geometry that supports shared landings.
        it = cell.begin_shapes_rec(li)
        while not it.at_end():
            shape = it.shape()
            if it.cell_index() != cell.cell_index() and (shape.is_box() or shape.is_polygon() or shape.is_path()):
                earlier.insert(shape.polygon.transformed(it.trans()))
            it.next()
        if not later.interacting(removed - earlier).is_empty():
            raise UnrouteError("A later branch touches this route's metal. Unroute the attached branch first")
    return list(members.values())
