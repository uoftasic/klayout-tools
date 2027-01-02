"""``RES_STRING`` in the ``sky130_tools`` and ``gf180mcu_tools`` libraries: ``res_string.draw`` as a PCell (MAT-7).

Values that can't be drawn show an error icon on the parameter to blame, the reason in the Result line and a
GEN_ERROR text on 255/0.
"""

import klayout.db as db

from klayout_tools.gen.pcell import _error_marker

from . import res_string

PCELL_NAME = "RES_STRING"


class ResStringPCell(db.PCellDeclarationHelper):
    """Equal poly resistors in series with a tap wherever one is wanted, dummies and a substrate ring."""

    EDITABLE = ("device", "w", "l", "segments", "order", "pattern", "rows", "dummies")

    def __init__(self, pdk="sky130A"):
        super().__init__()
        self.pdk = pdk
        names = res_string.devices(pdk)
        self.param("device", self.TypeString, "Device", default=names[0], choices=[(n, n) for n in names])
        self.param("w", self.TypeDouble, "W of a unit (sky130: fixed by the device)", default=1.0, unit="um")
        self.param("l", self.TypeDouble, "L of a unit", default=5.0, unit="um")
        self.param("segments", self.TypeString, "Units between taps (1,2 or 8x1; / between strings)", default="8x1")
        self.param("order", self.TypeString, "Order of the units", default="line",
                   choices=[("along the string", "line"), ("out and back (one string)", "foldback"),
                            ("common centroid", "centroid")])
        self.param("pattern", self.TypeString, "Order by hand (BAB: A, B... are the segments, or the strings)",
                   default="")
        self.param("rows", self.TypeInt, "Rows (order along the string)", default=1)
        self.param("dummies", self.TypeInt, "Dummies at each end of a row", default=1)
        self.param("info", self.TypeString, "Result", default="", readonly=True)

    def _values(self, get):
        return {n: get(n) for n in self.EDITABLE}

    def display_text_impl(self):
        return "RES_STRING(%s L=%g %s)" % (self.device, self.l, self.segments)

    def coerce_parameters_impl(self):
        try:
            self.info = res_string.described(pdk=self.pdk, **self._values(lambda n: getattr(self, n)))
        except Exception as e:      # noqa: BLE001 - the form says why
            self.info = "not drawn: %s" % e

    def callback_impl(self, name):
        states = getattr(self, "_param_states", None)
        if states is None:
            return
        for n in self.EDITABLE:
            states.parameter(n).icon = db.PCellParameterState.NoIcon
            states.parameter(n).tooltip = ""
        states.parameter("w").enabled = res_string.fixed_width(states.parameter("device").value) is None
        try:
            res_string.described(pdk=self.pdk, **self._values(lambda n: states.parameter(n).value))
        except res_string.StringError as e:
            st = states.parameter(e.param)
            st.icon = db.PCellParameterState.ErrorIcon
            st.tooltip = str(e)
        except Exception:           # noqa: BLE001 - coerce_parameters_impl reports it
            pass

    def produce_impl(self):
        try:
            res_string.draw(self.layout, self.cell, pdk=self.pdk, **self._values(lambda n: getattr(self, n)))
        except Exception as e:      # noqa: BLE001 - drawn as an error marker
            self.cell.clear_insts()
            _error_marker(self.layout, self.cell, PCELL_NAME, e)
