"""The routed buck power stage, sky130A (roadmap Track R.1): two PWR_FINGER
switches and their tapered drivers, on the 5T OTA's routing scheme
(designs/ota5t/layout.py).

    python3 designs/buck/layout.py [out.gds]            # default: designs/buck/sky130A/buck.gds
    python3 designs/buck/layout.py --waffle [out.gds]   # the HW_FET low side: designs/buck/sky130A/buck_hw.gds

Devices come from the schematic through ``sdl.importer``, with two overrides:
the switches, W 100 / nf 20 pfets (m 20) and nfets (m 10) in the schematic so
the models bin, are one ``sky130_power/PWR_FINGER`` each (2000 um and 1000 um
of 5 um fingers, buses on met2 + met3, body tied to the source). Floor plan:

* the switches on the right, left-aligned: the pMOS high side on top (source
  bus, VIN, at its top), the nMOS low side under it, mirrored so the two drain
  buses (SW) face each other and are joined on met2 and met3 across the gap.
  The low side's source bus (PGND) is at the bottom;
* the drivers on the left, one column per inverter (the high-side chain, then
  the low-side chain, closest to the switches), pMOS in one n-well above, nMOS
  below. Every terminal lands on a metal2 stub to its net's metal3 track. The
  VIN and PGND tracks run along the switches' source buses and end on them;
  the switches' gate pads drop on metal2 to the PGH and NGL tracks.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "designs", "ota5t"))

import klayout.db as db  # noqa: E402

import layout as ota  # noqa: E402  (designs/ota5t/layout.py: the routing scheme)
from klayout_tools.core import sidecar  # noqa: E402
from klayout_tools.schematic import importer, terminals  # noqa: E402

PORTS = ("HSON", "LSON", "SW", "VIN", "PGND")


def _switch(device, pdk="sky130A"):
    gf = pdk == "gf180mcuD"
    return {"library": "gf180mcu_tools" if gf else "sky130_tools", "cell": "PWR_FINGER", "kind": "labels",
            "terminals": ["D", "G", "S", "B"], "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"},
            "fixed": {"device": device, "bus_metals": "metal2,metal3" if gf else "met2,met3",
                      "body_to_source": True}}


OVERRIDES = {"sky130A": {"XMPH": _switch("pfet_01v8"), "XMNL": _switch("nfet_01v8")},
             "gf180mcuD": {"MPH": _switch("pfet_03v3", "gf180mcuD"), "MNL": _switch("nfet_03v3", "gf180mcuD")}}

PROFILE = {
    "sky130A": dict(ota.PROFILE["sky130A"], **{
        "pmos": ("XMHP1", "XMHP2", "XMHP3", "XMLP1", "XMLP2"),
        # driver columns, left to right: (pMOS, nMOS), each column's left edge; the pMOS hang from ROW_TOP,
        # the nMOS stand on -ROW_TOP
        "columns": [("XMHP1", "XMHN1"), ("XMHP2", "XMHN2"), ("XMHP3", "XMHN3"), ("XMLP1", "XMLN1"),
                    ("XMLP2", "XMLN2")],
        "col_gap": 3.6,                     # between columns: room for the gate landings either side
        "drivers_right": -4.0,              # the driver block ends here; the switches start at x = 0
        "row_top": 10.8,
        "sw_gap": 1.0,                      # between the two drain buses (SW)
        # tracks between the rows; VIN and PGND are the switches' source buses (set in place()). The gate
        # pads drop to PGH and NGL along the switches' left edge; those two stay 0.7 off the SW buses (met3
        # within 0.4 of them otherwise, m3.3d).
        "track": {"PGH": 3.2, "HSON": 1.6, "H1": 0.8, "H2": 0.0, "LSON": -0.8, "L1": -1.6, "NGL": -3.2},
        # via1 pads 0.26 x 0.32, long side along the landing (0.055 / 0.085 of met1 around the via) and 0.28
        # metal2 stubs (0.04 around via2): a W 1 nf 1 device has its source and drain 0.44 um apart
        "m1pad": (0.13, 0.16), "m2w": 0.28,
    }),
    "gf180mcuD": dict(ota.PROFILE["gf180mcuD"], **{
        "pmos": ("MHP1", "MHP2", "MHP3", "MLP1", "MLP2"),
        "columns": [("MHP1", "MHN1"), ("MHP2", "MHN2"), ("MHP3", "MHN3"), ("MLP1", "MLN1"), ("MLP2", "MLN2")],
        "col_gap": 4.0,
        "drivers_right": -4.0,
        "row_top": 12.0,
        "sw_gap": 1.0,
        "track": {"PGH": 3.2, "HSON": 1.6, "H1": 0.8, "H2": 0.0, "LSON": -0.8, "L1": -1.6, "NGL": -3.2},
        "rings": [("ntap", ("MHP1", "MHP2", "MHP3", "MLP1", "MLP2"), "VIN"),
                  ("ptap", ("MHN1", "MHN2", "MHN3", "MLN1", "MLN2"), "PGND")],
        "on_metal2": ("gpad",),             # gf180mcu_tools' PWR_FINGER has its gate pad on metal2
        # the drivers' gates face the tracks, and each gate is joined by a metal1 bar that runs out past the
        # device to its landing, so no gate stub runs 0.43 um from a source or drain stub
        "rot_p": 180, "rot_n": 0, "gate": "ext", "gate_ext": (0.7, 0.9),
        "gate_bar": (-0.05, 0.31), "align_drains": True, "ring_clearance": 1.4,
    }),
}


class BuckLayout(ota.Layout):
    NAME = "buck"
    PORTS = PORTS
    PROFILES = PROFILE

    def __init__(self, pdk):
        super().__init__(pdk)
        self.P = dict(self.P, track=dict(self.P["track"]))      # place() adds to the tracks
        self.HS, self.LS = ("XMPH", "XMNL") if pdk == "sky130A" else ("MPH", "MNL")

    def build(self, netlist, overrides=None):
        from klayout_tools import libraries
        libraries.register([self.pdk])
        if self.pdk == "sky130A":
            from klayout_tools.power import pcell
            if pcell.register() is None:
                raise RuntimeError("the sky130_power library is not available")
        super().build(netlist, OVERRIDES[self.pdk] if overrides is None else overrides)
        return self

    @staticmethod
    def _put(inst, x, y, left=True, top=True, mirror=False, rot=0):
        """Place ``inst`` so its box's left (else right) edge is at x and its top (else bottom) edge at y."""
        inst.dcplx_trans = db.DCplxTrans(1.0, rot, mirror, 0, 0)
        b = inst.dbbox()
        inst.dcplx_trans = db.DCplxTrans(x - (b.left if left else b.right), y - (b.top if top else b.bottom)) * \
            inst.dcplx_trans

    def pad(self, x, y, horizontal):
        if not self.P["m1pad"]:
            return super().pad(x, y, horizontal)
        hx, hy = self.P["m1pad"]
        return (hy, hx) if horizontal else (hx, hy)

    def _labels(self, name, inst):
        return {t.name: t for t in terminals.labelled_terminals(self.ly, inst, name, self.T)}

    def place(self, insts):
        P = self.P
        half = P["sw_gap"] / 2
        self._put(insts[self.HS], 0.0, half, top=False)
        self._put(insts[self.LS], 0.0, -half, mirror=True)
        hs, ls = self._labels(self.HS, insts[self.HS]), self._labels(self.LS, insts[self.LS])
        P["track"].update(VIN=hs["S"].box.center().y, PGND=ls["S"].box.center().y)
        self.track_xs = {"VIN": [hs["S"].box.left + 0.5], "PGND": [ls["S"].box.left + 0.5]}
        # one column's two devices, each in its row, left edges at x; with ``align_drains`` the nMOS moves so the
        # two drain stubs (one net, from either side of the track) are in one line. Returns the column's x
        # extent relative to x.
        def column(p, n, x):
            self._put(insts[p], x, P["row_top"], rot=P.get("rot_p", 0))
            self._put(insts[n], x, -P["row_top"], top=False, rot=P.get("rot_n", 0))
            if P.get("align_drains"):
                dp = self._drain_x(insts[p], p)
                dn = self._drain_x(insts[n], n)
                insts[n].dcplx_trans = db.DCplxTrans(dp - dn, 0.0) * insts[n].dcplx_trans
            bp, bn = insts[p].dbbox(), insts[n].dbbox()
            return min(bp.left, bn.left) - x, max(bp.right, bn.right) - x

        ext = [column(p, n, 0.0) for p, n in P["columns"]]
        x = P["drivers_right"] - sum(r - l for l, r in ext) - P["col_gap"] * (len(ext) - 1)
        for (p, n), (left, right) in zip(P["columns"], ext):
            column(p, n, x - left)
            x += right - left + P["col_gap"]

    def _drain_x(self, inst, name):
        return next(t.at.x for t in terminals.mos_terminals(self.ly, inst, name, self.T) if t.name == "D")

    def extra_candidates(self):
        out = []
        for name in (self.HS, self.LS):
            g = self._labels(name, self.insts[name])["G"]
            out.append((self.sidecar["instances"][name]["terminals"]["G"], "gpad", [(g.at.x, g.at.y, None, True)]))
        return out

    def route(self):
        super().route()
        # SW: the two drain buses, joined across the gap on both bus metals; the port label on met3
        hs, ls = self._labels(self.HS, self.insts[self.HS]), self._labels(self.LS, self.insts[self.LS])
        a, b = hs["D"].box, ls["D"].box
        join = db.DBox(max(a.left, b.left), min(a.bottom, b.bottom), min(a.right, b.right), max(a.top, b.top))
        for metal in ("m2", "m3"):
            self.top.shapes(self.L[metal]).insert(join)
        metal = self.P["layers"]["m3"]
        c = join.center()
        self.top.shapes(self.ly.layer(*self.T.label[metal])).insert(db.DText("SW", c.x, c.y))
        if self.T.pin[metal] != self.T.label[metal]:
            self.top.shapes(self.ly.layer(*self.T.pin[metal])).insert(db.DBox(c.x - 0.14, c.y - 0.14, c.x + 0.14,
                                                                              c.y + 0.14))


WAFFLE_SIZE = (12, 13)          # 999.35 um of gate for the low side's 1000 (power.choice.size_waffle)
WAFFLE_W = 999.35               # what buck_hw.spice gives XMNL: the W the waffle draws


def waffle_overrides():
    from klayout_tools.power import choice
    return {"XMPH": _switch("pfet_01v8"),
            "XMNL": choice.override("waffle", "nfet_01v8", W=WAFFLE_W, size=WAFFLE_SIZE)}


class BuckWaffleLayout(BuckLayout):
    """The HW_FET variant (roadmap REF-1): the low side is one 12 x 13 waffle instead of a PWR_FINGER.

    The waffle's buses are on met3 and met4, D along its bottom and left, S along its top and right. Mirrored in
    y, its D bus faces the high side's drain bus and its S bus is at the bottom: SW joins the two drain buses on
    met3 (the waffle's D bus and the finger's met3 bus), PGND's met3 track runs into the waffle's S bus. The
    waffle stands ``ls_drop`` below the high side, so the NGL track (met3, to the waffle's gate pin on its left
    edge) passes above its D bus; the SW join starts right of the gate landing."""

    def __init__(self, pdk):
        super().__init__(pdk)
        self.P["ls_drop"] = 5.0

    def build(self, netlist, overrides=None):
        return super().build(netlist, overrides or waffle_overrides())

    def place(self, insts):
        P = self.P
        half = P["sw_gap"] / 2
        self._put(insts[self.HS], 0.0, half, top=False)
        self._put(insts[self.LS], 0.0, -P["ls_drop"], mirror=True)
        ls = self._labels(self.LS, insts[self.LS])
        hs = self._labels(self.HS, insts[self.HS])
        # the waffle's S terminal box is its whole L-shaped bus: the track runs at the label, on the bottom bus
        P["track"].update(VIN=hs["S"].box.center().y, PGND=ls["S"].at.y)
        self.track_xs = {"VIN": [hs["S"].box.left + 0.5], "PGND": [ls["S"].at.x]}
        widths = [max(insts[p].dbbox().width(), insts[n].dbbox().width()) for p, n in P["columns"]]
        x = P["drivers_right"] - sum(widths) - P["col_gap"] * (len(widths) - 1)
        for (p, n), w in zip(P["columns"], widths):
            self._put(insts[p], x, P["row_top"], rot=P.get("rot_p", 0))
            self._put(insts[n], x, -P["row_top"], top=False, rot=P.get("rot_n", 0))
            x += w + P["col_gap"]

    def _bus(self, name, metal, top_edge, depth):
        """The device's ``metal`` along its top (else bottom) edge, ``depth`` deep, in top coordinates."""
        inst = self.insts[name]
        b = inst.dbbox()
        band = db.DBox(b.left, b.top - depth, b.right, b.top) if top_edge else \
            db.DBox(b.left, b.bottom, b.right, b.bottom + depth)
        cell = self.ly.cell(inst.cell_index)
        li = self.ly.layer(*self.T.layer(metal))
        r = db.Region(cell.begin_shapes_rec(li)).transformed(inst.cplx_trans) & db.Region(band.to_itype(self.ly.dbu))
        return r.bbox().to_dtype(self.ly.dbu)

    def route(self):
        ota.Layout.route(self)
        metal = self.P["layers"]["m3"]
        hs = self._bus(self.HS, metal, False, 3.0)           # the finger's drain bus, at its bottom
        ls = self._bus(self.LS, metal, True, 3.0)            # the waffle's D bus, at its top (mirrored)
        gate_x = max(x for n, x, *_ in self.lands if n == "NGL")
        left = max(hs.left, ls.left, gate_x + 3.0)
        join = db.DBox(left, ls.top - 1.0, min(hs.right, ls.right), hs.bottom + 0.5)
        self.top.shapes(self.L["m3"]).insert(join)
        c = join.center()
        self.top.shapes(self.ly.layer(*self.T.label[metal])).insert(db.DText("SW", c.x, c.y))
        if self.T.pin[metal] != self.T.label[metal]:
            self.top.shapes(self.ly.layer(*self.T.pin[metal])).insert(db.DBox(c.x - 0.14, c.y - 0.14, c.x + 0.14,
                                                                              c.y + 0.14))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    pdk = "sky130A"
    if "--pdk" in argv:
        k = argv.index("--pdk")
        pdk = argv[k + 1]
        del argv[k:k + 2]
    waffle = "--waffle" in argv
    argv = [a for a in argv if a != "--waffle"]
    out = argv[0] if argv else os.path.join(HERE, pdk, "buck_hw.gds" if waffle else "buck.gds")
    os.environ.setdefault("KMP_PDKS", pdk)
    netlist = os.path.join(HERE, pdk, "buck_hw.spice" if waffle else "buck.spice")
    lay = (BuckWaffleLayout if waffle else BuckLayout)(pdk).build(netlist)
    lay.ly.write(out)
    importer.write_sidecar(lay.sidecar, sidecar.path(out))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
