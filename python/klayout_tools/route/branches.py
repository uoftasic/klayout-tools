"""Persistent ownership for the wire, pads and cuts inserted by the Route tool."""

from uuid import uuid4

import klayout.db as db
from klayout_tools.core import props

# A numeric GDS property (core.props.ROUTE_BRANCH). The prefix distinguishes this from other users of the attribute.
PREFIX = props.ROUTE_PREFIX


class UnrouteError(ValueError):
    pass


def ownership(shape):
    """The branch key (creation order and UUID) and member number, if present."""
    return props.route_ownership(shape)


class Branch:
    def __init__(self, layout, cell, table):
        self.layout, self.cell, self.table = layout, cell, table
        self.order = 1 + max((tag[0][0] for li in layout.layer_indexes() for shape in cell.shapes(li).each()
                              if (tag := ownership(shape)) is not None), default=0)
        self.uid = uuid4().hex
        self.member = 0

    @classmethod
    def resume(cls, layout, cell, table, key):
        """The existing branch ``key`` ((order, uid)), for adding legs to it: new members follow its last."""
        branch = cls.__new__(cls)
        branch.layout, branch.cell, branch.table = layout, cell, table
        branch.order, branch.uid = key
        branch.member = 1 + max((tag[1] for li in layout.layer_indexes() for shape in cell.shapes(li).each()
                                 if (tag := ownership(shape)) is not None and tag[0] == key), default=-1)
        return branch

    def insert(self, geometry, width=None, centreline=None):
        """Insert another leg, returning (layer name, shape) handles for undo and editing. ``width``: the wire
        width it was routed at (um), kept on every shape so a move or a later edit routes at it again.
        ``centreline``: [(layer name, x, y)] in dbu, the corners and vias it was drawn from, recorded on the leg's
        first shape (``props.ROUTE_PATH``) so a run of it can be dragged later (RTE-10)."""
        handles = []
        first = self.member
        path = None
        if centreline:
            count = sum(sum(1 for _ in region.each()) for region in geometry.values())
            path = props.route_path(first, first + count - 1, centreline) if count else None
        for name, region in geometry.items():
            shapes = self.cell.shapes(self.layout.layer(*self.table.layer(name)))
            for polygon in region.each():
                values = {props.ROUTE_BRANCH: props.route_tag(self.order, self.uid, self.member)}
                if width:
                    values[props.ROUTE_WIDTH] = "%g" % width
                if path and self.member == first:
                    values[props.ROUTE_PATH] = path
                handles.append((name, shapes.insert(db.PolygonWithProperties(polygon, values))))
                self.member += 1
        return handles


def width_of(shape):
    """The wire width (um) a routed shape was drawn at, or None (the layer's minimum)."""
    value = shape.property(props.ROUTE_WIDTH)
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def widths(layout, cell):
    """{branch key: width um} of the branches in ``cell`` routed wider than the minimum."""
    out = {}
    for li in layout.layer_indexes():
        for shape in cell.shapes(li).each():
            tag = ownership(shape)
            if tag is not None and (w := width_of(shape)):
                out[tag[0]] = max(out.get(tag[0], 0.0), w)
    return out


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


def adopt(layout, cell, table, metals=None):
    """Make routing the Route tool did not draw (a design script's tracks and stubs, wires drawn by hand) the
    router's own, so Move with routing, Unroute branch and Remove stubs can work on it. Untagged top-level
    shapes on the routing metals (default: the router's, ``maze.DEFAULT_LAYERS``) and the cuts between them get
    branch tags as the router would have drawn them: in each connected piece, the shapes on its highest metal
    are one branch (the trunk), and every piece hanging off the trunk is a later branch. Returns the number of
    branches made."""
    from .maze import DEFAULT_LAYERS
    metals = list(metals or DEFAULT_LAYERS[table.name])
    cut_of = {m: cut for m, cut, _, _ in table.stack}
    levels = []                                   # (layer index, level): metal k -> 2k, cut above it -> 2k + 1
    for k, m in enumerate(metals):
        li = layout.find_layer(*table.layer(m))
        if li is not None:
            levels.append((li, 2 * k))
        cut = cut_of.get(m)
        if cut and k + 1 < len(metals):
            lc = layout.find_layer(*table.layer(cut))
            if lc is not None:
                levels.append((lc, 2 * k + 1))
    items, slot = [], []                          # [shape, level, Region]; [(layer index, position on it)]
    for li, level in levels:
        for k, shape in enumerate(cell.shapes(li).each()):
            if (shape.is_box() or shape.is_polygon() or shape.is_path()) and ownership(shape) is None:
                items.append((shape, level, db.Region(shape.polygon)))
                slot.append((li, k))
    if not items:
        return 0

    def neighbours(subset):
        """Pairs of ``subset`` indexes that touch on one layer or overlap across a cut, found by a coarse grid."""
        grid, step = {}, int(round(2.0 / layout.dbu))
        for i in subset:
            b = items[i][0].bbox()
            for gx in range(b.left // step, b.right // step + 1):
                for gy in range(b.bottom // step, b.top // step + 1):
                    grid.setdefault((gx, gy), []).append(i)
        seen = set()
        for bucket in grid.values():
            for a in range(len(bucket)):
                for b in range(a + 1, len(bucket)):
                    i, j = bucket[a], bucket[b]
                    if (i, j) in seen:
                        continue
                    seen.add((i, j))
                    (si, li_, ri), (sj, lj, rj) = items[i], items[j]
                    if abs(li_ - lj) > 1 or not si.bbox().touches(sj.bbox()):
                        continue
                    if li_ == lj:
                        if not ri.interacting(rj).is_empty():
                            yield i, j
                    elif not (ri & rj).is_empty():
                        yield i, j

    def components(subset):
        parent = {i: i for i in subset}

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        for i, j in neighbours(subset):
            parent[find(i)] = find(j)
        out = {}
        for i in subset:
            out.setdefault(find(i), []).append(i)
        return sorted(out.values(), key=lambda c: min(items[i][0].bbox().left for i in c))

    order = 1 + max((tag[0][0] for li in layout.layer_indexes() for shape in cell.shapes(li).each()
                     if (tag := ownership(shape)) is not None), default=0)
    trunks, hanging = [], []
    for piece in components(range(len(items))):
        metal_levels = [items[i][1] for i in piece if items[i][1] % 2 == 0]
        top_level = max(metal_levels) if metal_levels else None       # a piece of cuts alone is its own trunk
        trunk = [i for i in piece if top_level is None or items[i][1] == top_level]
        rest = [i for i in piece if items[i][1] != top_level]
        trunks.append(trunk)
        hanging.extend(components(rest) if rest else [])
    tags = {}
    for branch in trunks + hanging:
        uid = uuid4().hex
        for member, i in enumerate(branch):
            tags[slot[i]] = props.route_tag(order, uid, member)
        order += 1
    # Rewrite each layer in one go: changing shapes one by one invalidates the other handles of a large layer
    for li in {li for li, _ in tags}:
        shapes = cell.shapes(li)
        kept = []
        for k, shape in enumerate(shapes.each()):
            values = dict(shape.properties() or {})
            if (li, k) in tags:
                values[props.ROUTE_BRANCH] = tags[(li, k)]
            if shape.is_text():
                kept.append((db.TextWithProperties(shape.text, values) if values else shape.text))
            elif shape.is_box() and (li, k) not in tags:
                kept.append(db.BoxWithProperties(shape.box, values) if values else shape.box)
            elif shape.is_path() and (li, k) not in tags:
                kept.append(db.PathWithProperties(shape.path, values) if values else shape.path)
            else:
                kept.append(db.PolygonWithProperties(shape.polygon, values) if values else shape.polygon)
        shapes.clear()
        for item in kept:
            shapes.insert(item)
    return len(trunks) + len(hanging)
