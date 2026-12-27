"""GUARD_RING, VIA_STACK, METAL_MESH and VIA_WALL, in each PDK's klayout-tools library (``klayout_tools.libraries``).

GUARD_RING: a guard ring following a box, polygon or path (the ``shape``
parameter; the PCell can also be made from a drawn shape: select it and
use Edit > Selection > Convert To PCell). Values that can't be drawn
show an error icon on the parameter to blame and a GEN_ERROR text on 255/0.
"""

import logging

import klayout.db as db
from klayout_tools.core import limits, overlays
from klayout_tools.pdk import GENERIC_LAYERS

from . import guard_ring
from .rules import PDKS

log = logging.getLogger("klayout_gen")
LIBRARY_NAME = "klayout-tools"     # in messages; the libraries are klayout_tools.libraries.NAMES


def _error_marker(layout, cell, name, e):
    try:
        from klayout_magic_pcells import _kl
        _kl.error("%s %s: not drawn: %s" % (LIBRARY_NAME, name, e))
    except Exception:
        log.error("%s %s: not drawn: %s", LIBRARY_NAME, name, e)
    cell.clear_shapes()
    li = layout.layer(*overlays.PCELL_ERROR)
    cell.shapes(li).insert(db.DBox(-0.5, -0.5, 0.5, 0.5))
    cell.shapes(li).insert(db.DText("GEN_ERROR %s: %s" % (name, " ".join(str(e).split())[:400]), db.DTrans()))


class GuardRingPCell(db.PCellDeclarationHelper):
    """Guard ring following any Manhattan outline (sky130A)."""

    EDITABLE = ("shape", "kind", "width", "clearance", "met1", "deep_nwell", "label")

    def __init__(self, pdk="sky130A"):
        super().__init__()
        self.pdk = pdk
        self.param("shape", self.TypeShape, "Outline to enclose", default=db.DBox(0, 0, 10, 5))
        # KLayout's form shows no field for a shape parameter: the outline's size as numbers, kept in step with it
        # (coerce_parameters_impl). A box outline is resized about its centre; other outlines show their bbox.
        self.param("inside_w", self.TypeDouble, "Inside width (outline)", default=10.0, unit="um")
        self.param("inside_h", self.TypeDouble, "Inside height (outline)", default=5.0, unit="um")
        self.param("last_wh", self.TypeString, "Outline size last seen", default="10,5", hidden=True)
        self.param("kind", self.TypeString, "Tap", default="ptap",
                   choices=[("p-tap (substrate / p-well, around nfets)", "ptap"),
                            ("n-tap in n-well (around pfets, or an n-well barrier)", "ntap")])
        self.param("width", self.TypeDouble, "Ring width (0 = narrowest with a contact)", default=0.0, unit="um")
        self.param("clearance", self.TypeDouble, "Clearance from the outline", default=0.3, unit="um")
        self.param("met1", self.TypeBoolean, "met1 over the ring (with mcon)", default=True)
        self.param("deep_nwell", self.TypeBoolean, "Deep n-well inside (n-tap only: isolated p-well)",
                   default=False)
        self.param("label", self.TypeString, "Pin name", default="B")

    def display_text_impl(self):
        return "GUARD_RING(%s %s)" % (self.kind, "dnw" if self.deep_nwell else "")

    @staticmethod
    def _box_of(shape):
        """The outline as a DBox when it is a rectangle, else None."""
        if isinstance(shape, db.DBox):
            return shape
        if isinstance(shape, db.DPolygon) and shape.is_box():
            return shape.bbox()
        return None

    def coerce_parameters_impl(self):
        shape = self.shape
        box = self._box_of(shape)
        bbox = box if box is not None else (shape.bbox() if hasattr(shape, "bbox") else None)
        if bbox is None:
            return
        w, h = round(bbox.width(), 4), round(bbox.height(), 4)
        try:
            last_w, last_h = (float(x) for x in self.last_wh.split(","))
        except ValueError:
            last_w, last_h = w, h
        typed = (round(self.inside_w, 4), round(self.inside_h, 4)) != (last_w, last_h)
        if typed and box is not None and self.inside_w > 0 and self.inside_h > 0:
            c = box.center()
            self.shape = db.DBox(c.x - self.inside_w / 2, c.y - self.inside_h / 2,
                                 c.x + self.inside_w / 2, c.y + self.inside_h / 2)
            w, h = round(self.inside_w, 4), round(self.inside_h, 4)
        self.inside_w, self.inside_h = w, h
        self.last_wh = "%g,%g" % (w, h)

    def _kw(self, v):
        return dict(kind=v["kind"], width=v["width"], clearance=v["clearance"], met1=v["met1"],
                    deep_nwell=v["deep_nwell"], pdk=self.pdk)

    def callback_impl(self, name):
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in self.EDITABLE:
            st = states.parameter(n)
            st.icon = db.PCellParameterState.NoIcon
            st.tooltip = ""
        v = {n: states.parameter(n).value for n in self.EDITABLE}
        try:
            guard_ring.ring(v["shape"], 0.001, **self._kw(v))
        except guard_ring.RingError as e:
            st = states.parameter(e.param if e.param in self.EDITABLE else "shape")
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        except Exception:
            pass

    def can_create_from_shape_impl(self):
        return self.shape.is_box() or self.shape.is_polygon() or self.shape.is_path()

    def parameters_from_shape_impl(self):
        s = self.shape
        if s.is_box():
            self.shape = s.dbox
        elif s.is_path():
            self.shape = s.dpath
        else:
            self.shape = s.dpolygon

    def transformation_from_shape_impl(self):
        return db.Trans()

    def produce_impl(self):
        try:
            v = {n: getattr(self, n) for n in self.EDITABLE}
            guard_ring.draw(self.layout, self.cell, v["shape"], label=v["label"], **self._kw(v))
        except Exception as e:
            _error_marker(self.layout, self.cell, "GUARD_RING", e)


def _mark_limit(pdk, states):
    """The error icon on ``top`` when it is above the highest metal of the layout being edited (``core.limits``)."""
    st = states.parameter("top")
    why = limits.current_metal_reason(pdk, GENERIC_LAYERS[pdk][st.value])
    if why:
        st.icon = db.PCellParameterState.ErrorIcon
        st.tooltip = why


class ViaStackPCell(db.PCellDeclarationHelper):
    """Via stack between two metals, sized by box or by current (sky130A)."""

    EDITABLE = ("bottom", "top", "width", "height", "current_ma", "ma_per_cut", "label")

    def __init__(self, pdk="sky130A"):
        super().__init__()
        self.pdk = pdk
        metals = [s[0] for s in PDKS[pdk]["stack"]]
        self.param("bottom", self.TypeString, "Bottom metal", default="met1", choices=[(m, m) for m in metals])
        self.param("top", self.TypeString, "Top metal", default="met2", choices=[(m, m) for m in metals])
        self.param("width", self.TypeDouble, "Width (0 = smallest)", default=0.0, unit="um")
        self.param("height", self.TypeDouble, "Height (0 = smallest)", default=0.0, unit="um")
        self.param("current_ma", self.TypeDouble, "DC current (0 = no EM sizing)", default=0.0, unit="mA")
        self.param("ma_per_cut", self.TypeDouble, "EM limit per cut (0 = the PDK table; empty for sky130A)",
                   default=0.0, unit="mA")
        self.param("label", self.TypeString, "Label on both metals", default="")
        self.param("info", self.TypeString, "Result", default="", readonly=True)

    def _kw(self, v):
        d = {k: v[k] for k in ("bottom", "top", "width", "height", "current_ma", "ma_per_cut")}
        d["pdk"] = self.pdk
        return d

    def display_text_impl(self):
        return "VIA_STACK(%s-%s)" % (self.bottom, self.top)

    def coerce_parameters_impl(self):
        from .via_stack import StackError, plan
        try:
            w, h, arr = plan(**self._kw({n: getattr(self, n) for n in self.EDITABLE}))
            self.info = "%.3f x %.3f um; cuts: %s" % (w, h, ", ".join("%s %dx%d" % (n, a, b)
                                                                       for n, a, b, _, _ in arr))
        except StackError as e:
            self.info = "not drawn: %s" % e

    def callback_impl(self, name):
        from .via_stack import StackError, plan
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in self.EDITABLE:
            states.parameter(n).icon = db.PCellParameterState.NoIcon
            states.parameter(n).tooltip = ""
        try:
            plan(**self._kw({n: states.parameter(n).value for n in self.EDITABLE}))
        except StackError as e:
            st = states.parameter(e.param if e.param in self.EDITABLE else "bottom")
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        _mark_limit(self.pdk, states)

    def produce_impl(self):
        from .via_stack import draw as draw_stack
        try:
            v = {n: getattr(self, n) for n in self.EDITABLE}
            draw_stack(self.layout, self.cell, label=v["label"], **self._kw(v))
        except Exception as e:
            _error_marker(self.layout, self.cell, "VIA_STACK", e)


class MetalMeshPCell(db.PCellDeclarationHelper):
    """METAL_MESH (GEN-1): a perforated plane or a grid of strips, tied to one net."""

    EDITABLE = ("shape", "metal_a", "dir_a", "width_a", "pitch_a", "metal_b", "width_b", "pitch_b", "offset",
                "slot_above", "label")

    def __init__(self, pdk="sky130A"):
        super().__init__()
        self.pdk = pdk
        metals = [s[0] for s in PDKS[pdk]["stack"]]
        lo = "met1"
        hi = "met2"
        self.param("shape", self.TypeShape, "Outline", default=db.DBox(0, 0, 20, 20))
        self.param("metal_a", self.TypeString, "First metal", default=lo, choices=[(m, m) for m in metals])
        self.param("dir_a", self.TypeString, "First metal pattern", default="h",
                   choices=[("automatic slotting", "plane_auto"), ("slotted plane with fixed pitch", "plane"),
                            ("horizontal", "h"), ("vertical", "v")])
        self.param("width_a", self.TypeDouble, "First metal strip or web width", default=1.0, unit="um")
        self.param("pitch_a", self.TypeDouble, "First metal's pitch", default=4.0, unit="um")
        self.param("metal_b", self.TypeString, "Second metal (strip patterns)", default=hi,
                   choices=[("none", "none")] + [(m, m) for m in metals])
        self.param("width_b", self.TypeDouble, "Second metal's strip width", default=1.0, unit="um")
        self.param("pitch_b", self.TypeDouble, "Second metal's pitch", default=4.0, unit="um")
        self.param("offset", self.TypeDouble, "Offset of the first strip from the outline's corner", default=0.0,
                   unit="um")
        self.param("slot_above", self.TypeDouble, "Slot strips wider than (0 = no slots)", default=0.0, unit="um")
        self.param("label", self.TypeString, "Net", default="VSS")
        self.param("info", self.TypeString, "Result", default="", readonly=True)

    def _kw(self, v):
        pattern = v["dir_a"]
        if pattern == "plane_auto":
            layers = [(v["metal_a"], "plane", 0.0, 0.0)]
        else:
            layers = [(v["metal_a"], pattern, v["width_a"], v["pitch_a"])]
        if pattern in ("h", "v") and v["metal_b"] != "none":
            layers.append((v["metal_b"], "v" if v["dir_a"] == "h" else "h", v["width_b"], v["pitch_b"]))
        return dict(layers=layers, offset=v["offset"], slot_above=v["slot_above"], pdk=self.pdk)

    def display_text_impl(self):
        metals = self.metal_a
        if self.dir_a in ("h", "v") and self.metal_b != "none":
            metals += "-" + self.metal_b
        return "METAL_MESH(%s %s)" % (metals, self.label)

    def coerce_parameters_impl(self):
        from .metal_mesh import MeshError, mesh
        try:
            _, rep = mesh(self.shape, dbu=0.001, **self._kw({n: getattr(self, n) for n in self.EDITABLE}))
            self.info = "; ".join("%s %d pieces, %.0f%%" % (m, r["pieces"], 100 * r["density"])
                                  for m, r in rep["layers"].items())
            if rep["cuts"]:
                self.info += "; vias: " + ", ".join("%s %d" % kv for kv in rep["cuts"].items())
            if not rep["density_ok"]:
                self.info += "; outline density above the PDK maximum"
        except MeshError as e:
            self.info = "not drawn: %s" % e
        except Exception:
            pass

    def callback_impl(self, name):
        from .metal_mesh import MeshError, mesh
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in self.EDITABLE:
            states.parameter(n).icon = db.PCellParameterState.NoIcon
            states.parameter(n).tooltip = ""
        v = {n: states.parameter(n).value for n in self.EDITABLE}
        try:
            mesh(v["shape"], dbu=0.001, **self._kw(v))
        except MeshError as e:
            param = {"layers": "width_a", "slot_above": "slot_above"}.get(e.param, "shape")
            st = states.parameter(param)
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        except Exception:
            pass

    def can_create_from_shape_impl(self):
        return self.shape.is_box() or self.shape.is_polygon()

    def parameters_from_shape_impl(self):
        s = self.shape
        self.shape = s.dbox if s.is_box() else s.dpolygon

    def transformation_from_shape_impl(self):
        return db.Trans()

    def produce_impl(self):
        from .metal_mesh import draw as draw_mesh
        try:
            v = {n: getattr(self, n) for n in self.EDITABLE}
            draw_mesh(self.layout, self.cell, label=v["label"], outline=v["shape"], **self._kw(v))
        except Exception as e:
            _error_marker(self.layout, self.cell, "METAL_MESH", e)


def parse_openings(text):
    """``met2 10 -5 11 2; met3 ...`` (metal, then a box: left bottom right top, um) -> [(metal, DBox)]."""
    out = []
    for piece in [p for p in text.replace(",", ";").split(";") if p.strip()]:
        f = piece.split()
        if len(f) != 5:
            raise ValueError("%r: an opening is a metal and a box, as met2 10 -5 11 2" % piece.strip())
        out.append((f[0], db.DBox(*(float(v) for v in f[1:]))))
    return out


class ViaWallPCell(db.PCellDeclarationHelper):
    """VIA_WALL (GEN-2): stacked metal and vias along an outline, on a tap ring, tied to a quiet net."""

    EDITABLE = ("shape", "top", "bottom", "tap", "width", "clearance", "rows", "openings", "deep_nwell", "label")

    def __init__(self, pdk="sky130A"):
        super().__init__()
        self.pdk = pdk
        metals = [s[0] for s in PDKS[pdk]["stack"]]
        self.param("shape", self.TypeShape, "Outline to fence", default=db.DBox(0, 0, 20, 20))
        self.param("top", self.TypeString, "Top metal", default="met4" if "met4" in metals else metals[-1],
                   choices=[(m, m) for m in metals])
        self.param("bottom", self.TypeString, "Bottom metal (without a tap)", default="met1",
                   choices=[(m, m) for m in metals])
        self.param("tap", self.TypeString, "Tap ring at the base", default="ptap",
                   choices=[("p-tap", "ptap"), ("n-tap in n-well", "ntap"), ("none", "none")])
        self.param("width", self.TypeDouble, "Wall width (0 = narrowest)", default=0.0, unit="um")
        self.param("clearance", self.TypeDouble, "Clearance from the outline", default=0.5, unit="um")
        self.param("rows", self.TypeInt, "Rows of cuts", default=1, choices=[("one", 1), ("two", 2)])
        self.param("openings", self.TypeString, "Openings: metal left bottom right top; ...", default="")
        self.param("deep_nwell", self.TypeBoolean, "Deep n-well inside (n-tap only)", default=False)
        self.param("label", self.TypeString, "Net", default="VSS")
        self.param("info", self.TypeString, "Result", default="", readonly=True)

    def _kw(self, v):
        return dict(top=v["top"], bottom=v["bottom"], tap=v["tap"], width=v["width"], clearance=v["clearance"],
                    rows=v["rows"], openings=parse_openings(v["openings"]), deep_nwell=v["deep_nwell"],
                    pdk=self.pdk)

    def display_text_impl(self):
        return "VIA_WALL(%s %s)" % (self.top, self.label)

    def coerce_parameters_impl(self):
        from .via_wall import WallError, wall
        try:
            _, rep = wall(self.shape, 0.001, **self._kw({n: getattr(self, n) for n in self.EDITABLE}))
            self.info = "%.3f um wide, %.1f um long; cuts: %s" % (rep["width"], rep["length_um"], ", ".join(
                "%s %d" % kv for kv in rep["cuts"].items()))
            open_ = ["%s %.0f%%" % (m, 100 * c) for m, c in rep["closed"].items() if c < 1.0]
            if open_:
                self.info += "; closed: " + ", ".join(open_)
        except (WallError, ValueError) as e:
            self.info = "not drawn: %s" % e
        except Exception:
            pass

    def callback_impl(self, name):
        from .via_wall import WallError, wall
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in self.EDITABLE:
            states.parameter(n).icon = db.PCellParameterState.NoIcon
            states.parameter(n).tooltip = ""
        v = {n: states.parameter(n).value for n in self.EDITABLE}
        try:
            wall(v["shape"], 0.001, **self._kw(v))
        except WallError as e:
            st = states.parameter(e.param if e.param in self.EDITABLE else "shape")
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        except ValueError as e:
            st = states.parameter("openings")
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        except Exception:
            pass
        _mark_limit(self.pdk, states)

    def can_create_from_shape_impl(self):
        return self.shape.is_box() or self.shape.is_polygon()

    def parameters_from_shape_impl(self):
        s = self.shape
        self.shape = s.dbox if s.is_box() else s.dpolygon

    def transformation_from_shape_impl(self):
        return db.Trans()

    def produce_impl(self):
        from .via_wall import draw as draw_wall
        try:
            v = {n: getattr(self, n) for n in self.EDITABLE}
            draw_wall(self.layout, self.cell, label=v["label"], shape=v["shape"], **self._kw(v))
        except Exception as e:
            _error_marker(self.layout, self.cell, "VIA_WALL", e)


def register(pdks=None):
    """Register the klayout-tools library of each PDK (``klayout_tools.libraries``) and return sky130A's, or the
    first."""
    # klayout_tools.libraries builds on this package: look it up at call time, not by an import
    import importlib
    libraries = importlib.import_module("klayout_tools.libraries")
    libs = libraries.register(pdks)
    return libs.get("sky130A") or next(iter(libs.values()), None)
