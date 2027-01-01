"""``DECAP`` in the ``sky130_tools`` and ``gf180mcu_tools`` libraries: ``decap.draw`` as a PCell (roadmap GEN-3).

Values that can't be drawn show an error icon on the parameter to blame, the reason in the Result line and a
GEN_ERROR text on 255/0.
"""

import klayout.db as db

from klayout_tools.gen.pcell import _error_marker

from . import decap

PCELL_NAME = "DECAP"


class DecapPCell(db.PCellDeclarationHelper):
    """A decoupling capacitor of m transistors or MIM capacitors with its supply straps, as one block."""

    EDITABLE = ("device", "w", "l", "m", "rows", "aspect", "finger_w", "strap_w", "bus_w")

    def __init__(self, pdk="sky130A"):
        super().__init__()
        self.pdk = pdk
        names = decap.devices(pdk)
        self.param("device", self.TypeString, "Device", default=names[0], choices=[(n, n) for n in names])
        self.param("w", self.TypeDouble, "W of one (a transistor's over all its fingers)", default=5.0, unit="um")
        self.param("l", self.TypeDouble, "L of one", default=5.0, unit="um")
        self.param("m", self.TypeInt, "Copies (m)", default=4)
        self.param("rows", self.TypeInt, "Rows (0 = automatic)", default=0)
        self.param("aspect", self.TypeDouble, "Width over height aimed at (automatic rows)", default=1.0)
        self.param("finger_w", self.TypeDouble, "Transistors: finger width, about (0 = automatic)", default=0.0,
                   unit="um")
        self.param("strap_w", self.TypeDouble, "Transistors: strap width", default=decap.STRAP_W, unit="um")
        self.param("bus_w", self.TypeDouble, "Bus width", default=decap.BUS_W, unit="um")
        self.param("info", self.TypeString, "Result", default="", readonly=True)

    def display_text_impl(self):
        return "DECAP(%s %gx%g m=%d)" % (self.device, self.w, self.l, self.m)

    def coerce_parameters_impl(self):
        try:
            self.info = decap.described(pdk=self.pdk, **{n: getattr(self, n) for n in self.EDITABLE})
        except Exception as e:
            self.info = "not drawn: %s" % e

    def callback_impl(self, name):
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in self.EDITABLE:
            states.parameter(n).icon = db.PCellParameterState.NoIcon
            states.parameter(n).tooltip = ""
        try:
            decap.described(pdk=self.pdk, **{n: states.parameter(n).value for n in self.EDITABLE})
        except decap.DecapError as e:
            st = states.parameter(e.param)
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        except Exception:
            pass

    def produce_impl(self):
        try:
            decap.draw(self.layout, self.cell, pdk=self.pdk, **{n: getattr(self, n) for n in self.EDITABLE})
        except Exception as e:
            _error_marker(self.layout, self.cell, "DECAP", e)
