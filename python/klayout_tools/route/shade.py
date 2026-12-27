"""The shading of the places where metal may not go: a see-through tint over the layout, or a pattern (roadmap RTE-23).

``shading`` serves the Route tool (``route.ui``) and KLayout's own tools (``route.native_ui``). A ``pya.Marker`` is
drawn in one opaque colour, with a pattern to see the layout through, so the tint is a widget of its own: ``Pane`` lies
over the drawing area of a view, lets the mouse through and is hidden while there is nothing to shade. It draws the
outlines once into an image and copies that until the view, the size or the background changes.

The pattern is used where **See-through shading** is off, where the drawing area is not found (KLayout has no
documented name for it), and for the rest of the session after an error while painting.
"""

import pya

from klayout_tools.core import actions, colours

ACTION, CONFIG = "route.see_through", "klayout-tools-see-through-shading"
COLOUR, DITHER = 0xc04040, 4                # of the pattern
# (red, green, blue, alpha) of the tint and its outline, over a light and over a dark background
LIGHT = (208, 48, 48, 80), (208, 48, 48, 170)
DARK = (255, 80, 80, 90), (255, 110, 110, 220)
CANVAS = "canvas"                           # Qt's object name of the drawing area inside a view's widget

_state = {"on": True, "failed": None, "panes": {}, "redraw": None, "later": None}


class Pane(pya.QWidget):
    """The tint over the drawing area ``canvas`` of ``view``: one per view, made when it is first needed."""

    def __init__(self, canvas, view):
        super().__init__(canvas)
        self.view, self.canvas = view, canvas
        self.owner = self.region = self.image = self.drawn = None
        self.dbu = 0.001
        self.setAttribute(pya.Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(pya.Qt.WA_NoSystemBackground, True)
        self.hide()
        view.on_viewport_changed += self._changed

    def gone(self):
        return self._destroyed() or self.canvas._destroyed() or self.view._destroyed()

    def put(self, owner, region, dbu):
        self.owner, self.region, self.dbu, self.drawn = owner, region, dbu, None
        self._changed()
        self.show()
        self.raise_()
        self.update()

    def take(self, owner):
        """Nothing more to shade, unless another owner's shading is there by now."""
        if self.owner == owner:
            self.owner = self.region = self.image = self.drawn = None
            if not self.gone():
                self.hide()

    def _changed(self):
        if self.region is not None and not self.gone():
            self.setGeometry(0, 0, self.canvas.width, self.canvas.height)
            self.update()

    def _draw(self, box, width, height, tint):
        """The outlines in the view's own pixels, which are finer than the widget's on a high-resolution screen."""
        scale = width / box.width()
        near = pya.Region(box.enlarged(8 / scale, 8 / scale).to_itype(self.dbu))    # its cut edges are out of sight
        path = pya.QPainterPath()
        for polygon in (self.region & near).each():
            for points in [polygon.each_point_hull()] + [polygon.each_point_hole(k) for k in range(polygon.holes())]:
                first = next(points)
                path.moveTo(first.x, first.y)
                for p in points:
                    path.lineTo(p.x, p.y)
                path.closeSubpath()
        self.image = pya.QPixmap(width, height)
        self.image.fill(pya.QColor(0, 0, 0, 0))
        fill, line = (pya.QColor(*c) for c in tint)
        pen = pya.QPen(line)
        pen.setCosmetic(True)
        pen.setWidth(max(1, round(width / max(self.width, 1))))
        painter = pya.QPainter(self.image)
        try:
            painter.setRenderHint(pya.QPainter.Antialiasing, True)
            painter.setBrush(pya.QBrush(fill))
            painter.setPen(pen)
            k = scale * self.dbu
            # half a pixel: KLayout draws a coordinate in the middle of its pixel
            painter.setTransform(pya.QTransform(k, 0, 0, -k, 0.5 - box.left * scale, box.top * scale - 0.5))
            painter.drawPath(path)
        finally:
            painter.end()

    def paintEvent(self, event):
        try:                                    # an exception that gets out of here can end KLayout
            if self.region is None or _state["failed"]:
                return
            box, size = self.view.box(), (self.view.viewport_width(), self.view.viewport_height())
            tint = DARK if colours.contrast(self.view) else LIGHT
            now = str(box), size, tint
            if now != self.drawn:
                self._draw(box, *size, tint)
                self.drawn = now
            painter = pya.QPainter(self.asQPaintDevice())
            try:
                painter.drawPixmap(pya.QRect(0, 0, self.width, self.height), self.image)
            finally:
                painter.end()
        except Exception as e:                  # noqa: BLE001 - the pattern from here on
            _state["failed"] = "%s: %s" % (type(e).__name__, e)
            _state["later"].start()


class Tint:
    """A shading on a Pane. It goes when it is dropped, as a ``pya.Marker`` does."""

    def __init__(self, pane, region, dbu):
        self.pane, self.outlines = pane, region.count()
        pane.put(id(self), region, dbu)

    def __del__(self):
        try:
            self.pane.take(id(self))
        except Exception:                       # noqa: BLE001 - KLayout is closing
            pass


def _canvas(widget):
    """The drawing area inside a view's ``widget``, or None."""
    for child in widget.children():
        found = child if str(child.objectName) == CANVAS and hasattr(child, "setGeometry") else _canvas(child)
        if found is not None:
            return found
    return None


def _pane(view):
    """The Pane of ``view``, or None where its drawing area is not found."""
    panes = _state["panes"]
    for key in [k for k, pane in panes.items() if pane.gone()]:
        del panes[key]
    if id(view) not in panes:                   # the Pane keeps ``view``, so its id is not given to another one
        try:
            canvas = _canvas(view.widget())
        except (AttributeError, RuntimeError):
            canvas = None
        if canvas is None:
            return None
        panes[id(view)] = Pane(canvas, view)
    return panes[id(view)]


def shading(view, region, dbu):
    """[Tint] or [Marker]: ``region`` (dbu) shaded as where metal may not go, until they are dropped."""
    if region.is_empty():
        return []
    pane = _pane(view) if _state["on"] and not _state["failed"] else None
    if pane is not None:
        return [Tint(pane, region, dbu)]
    out = []
    for poly in region.each():
        m = pya.Marker(view)
        m.set(poly.to_dtype(dbu))
        m.color = m.frame_color = COLOUR
        m.dither_pattern = DITHER
        m.line_width = 1
        m.vertex_size = 0
        out.append(m)
    return out


def _again():
    """Draw the shading that is on the screen the other way."""
    if _state["redraw"] is not None:
        _state["redraw"]()


def _toggle():
    _state["on"], _state["failed"] = _state["action"].is_checked(), None
    app = pya.Application.instance()
    app.set_config(CONFIG, "true" if _state["on"] else "false")
    app.main_window().message("Spacing shading: %s" % ("see-through" if _state["on"] else "pattern"), 4000)
    _again()


def install(redraw):
    """The action that switches between tint and pattern. ``redraw()``: shade again what a tool has on the screen."""
    if "action" in _state:
        return
    action = pya.Action()
    action.title = "See-through shading"
    action.checkable = True
    action.checked = _state["on"] = pya.Application.instance().get_config(CONFIG) != "false"
    action.on_triggered = _toggle
    later = pya.QTimer(pya.Application.instance().main_window())
    later.singleShot, later.interval, later.timeout = True, 0, _again
    _state.update(action=action, redraw=redraw, later=later)
    actions.register(ACTION, action)
