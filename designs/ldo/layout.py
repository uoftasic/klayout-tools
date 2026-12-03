"""The routed LDO layout, sky130A and gf180mcuD (roadmap §1i, REF-2): the 5T OTA's routing scheme
(designs/ota5t/layout.py) with a PWR_FINGER pass device and a poly divider.

    python3 designs/ldo/layout.py [out.gds]        # default: designs/ldo/sky130A/ldo.gds
    python3 designs/ldo/layout.py --pdk gf180mcuD [out.gds]

Devices come from the schematic through ``sdl.importer``, with one override:
the pass device, 8 parallel pfets in the schematic (so the models bin), is
one ``sky130_power/PWR_FINGER`` of W 400 um, body tied to its source. Floor
plan, top to bottom:

* the pass device, its source bus (VIN) on top, its drain bus (VOUT) at the
  bottom; the VOUT bus is the VOUT track. Its gate pad (left) drops on metal2
  to the PG track; VIN comes down to the amplifier's VIN track on a metal3
  strap left of the device;
* the error amplifier in the OTA's three rows (pMOS mirror, input pair, tail),
  every terminal on a metal2 stub to its net's metal3 track;
* the three resistor units upright, right of the amplifier, 0.75 um apart and
  without Magic's own guard rings: a lone unit's urpm (0.75 um) breaks the
  1.27 um minimum (rpm.1 in Magic, urpm.1a in the KLayout deck), three side
  by side merge into one region; npc and urpm are filled across the group,
  its psdm runs into one p-tap GUARD_RING round it (tied to VSS). RM sits
  between VSS and FB, so the two stubs of a resistor never share a span.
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

PORTS = ("VREF", "VBIAS", "VOUT", "VIN", "VSS")

# the pass device: one PWR_FINGER for the schematic's XMP / MP (W=50 nf=10 m=8)
_PASS = {"kind": "labels", "terminals": ["D", "G", "S", "B"], "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"}}
OVERRIDES = {
    "sky130A": {"XMP": dict(_PASS, library="sky130_tools", cell="PWR_FINGER",
                            fixed={"device": "pfet_01v8", "bus_metals": "met2,met3", "body_to_source": True})},
    "gf180mcuD": {"MP": dict(_PASS, library="gf180mcu_tools", cell="PWR_FINGER",
                             fixed={"device": "pfet_03v3", "bus_metals": "metal2,metal3", "body_to_source": True})},
}

PROFILE = {
    "sky130A": dict(ota.PROFILE["sky130A"], **{
        "pmos": ("XM3", "XM4"),
        # amplifier as in the OTA (the mirror is taller: W 8); resistors upright to the right; the pass device
        # on top with its drain bus 1 um above the resistors
        "place": {"XM3": (-3.5, 7.2), "XM4": (3.5, 7.2), "XM1": (-3.0, 0.0), "XM2": (3.0, 0.0), "XM5": (0.0, -6.0),
                  "XRT": (9.0, -0.5), "XRB1": (9.75, -0.5), "XRB2": (10.5, -0.5), "XMP": (0.0, 18.84)},
        "track": {"VIN": 11.2, "N1": 3.6, "PG": 2.8, "FB": 2.0, "VREF": 1.2, "VBIAS": -2.4, "TAIL": -3.2,
                  "RM": -6.0, "VSS": -9.4, "VOUT": 14.2},
        "strap": 1.0,                       # the VIN strap, this far left of the pass device's cell
        "straps_kind": {"res": {"guard": 0}},
        "bus_tracks": ("VOUT",),            # the VOUT track is the pass device's drain bus
        "res_fill": ((95, 20), (79, 20)),   # npc, urpm: one box across the resistor group
        "res_ring": ("ptap", "VSS"),
    }),
    "gf180mcuD": dict(ota.PROFILE["gf180mcuD"], **{
        "pmos": ("M3", "M4"),
        # the amplifier as the OTA's (the mirror is taller: W 8, so it sits 1.35 um higher); the resistors upright to
        # the right; the pass device above them, its drain bus (VOUT) on the track set in route()
        "place": {"M3": (-3.0, 7.95), "M4": (3.0, 7.95), "M1": (-4.5, 0.0), "M2": (4.5, 0.0), "M5": (0.0, -6.6),
                  "XRT": (12.0, -0.5, 0), "XRB1": (16.2, -0.5, 0), "XRB2": (20.4, -0.5, 0), "MP": (0.0, 0.0, 0)},
        "pass_bottom": 14.0,                # the pass device's lowest edge (its drain bus), above the resistors
        "track": {"VIN": 12.0, "N1": 4.0, "PG": 3.2, "TAIL": 2.4, "FB": -2.6, "VREF": -3.4, "VBIAS": -9.4,
                  "VSS": -10.2, "RM": -6.0, "VOUT": 15.2},
        "rings": [("ntap", ("M3", "M4"), "VIN"), ("ptap", ("M1", "M2"), "VSS"), ("ptap", ("M5",), "VSS")],
        "strap": 1.0,                       # the VIN strap, this far left of the pass device's cell
        "straps_kind": {"res": {"guard": 0}},
        "bus_tracks": ("VOUT",),            # the VOUT track is the pass device's drain bus
        "on_metal2": ("gpad",),             # gf180mcu_tools' PWR_FINGER has its gate pad on metal2
        "res_fill": (),
        "res_ring": ("ptap", "VSS"),
        "res_ring_clearance": 0.5,          # the resistors' pplus keeps PP.2 (0.4) from the ring's
    }),
}


class LdoLayout(ota.Layout):
    NAME = "ldo"
    PORTS = PORTS
    PROFILES = PROFILE

    def __init__(self, pdk):
        super().__init__(pdk)
        self.P = dict(self.P, track=dict(self.P["track"]))      # route() sets the VOUT track on gf180mcuD

    def place(self, insts):
        super().place(insts)
        if self.P.get("pass_bottom") is not None:
            name = next(n for n in insts if self.kind(n) == "labels")
            inst = insts[name]
            inst.dcplx_trans = db.DCplxTrans(0.0, self.P["pass_bottom"] - inst.dbbox().bottom) * inst.dcplx_trans

    def build(self, netlist, overrides=None):
        from klayout_tools import libraries
        libraries.register([self.pdk])
        if self.pdk == "sky130A":
            from klayout_tools.power import pcell
            if pcell.register() is None:
                raise RuntimeError("the sky130_power library is not available")
        super().build(netlist, OVERRIDES[self.pdk] if overrides is None else overrides)
        return self

    def _pass(self):
        name = next(n for n in self.insts if self.kind(n) == "labels")
        return name, self.insts[name]

    def before_route(self):
        from klayout_tools.gen import guard_ring
        res = [i for n, i in self.insts.items() if self.kind(n) == "res"]
        group = db.Region()
        for i in res:
            group += db.Region(i.bbox())
        for ld in self.P["res_fill"]:
            li = self.ly.layer(*ld)
            r = db.Region(self.top.begin_shapes_rec(li)) & group
            if not r.is_empty():
                self.top.shapes(li).insert(r.bbox())
        kind, net = self.P["res_ring"]
        _, regs = guard_ring.place(self.ly, self.top, group.bbox().to_dtype(self.ly.dbu), label="", kind=kind,
                                   pdk=self.pdk, met1=True, clearance=self.P.get("res_ring_clearance", 0.3))
        # the resistors' psdm and the ring's in one region (psdm spacing between them otherwise)
        if "psdm" in self.T.layers:
            self.top.shapes(self.ly.layer(*self.T.layer("psdm"))).insert(regs["psdm"].bbox())
        self.res_ring = (net, regs["tap"].bbox().to_dtype(self.ly.dbu), guard_ring.min_width(guard_ring.PDKS[self.pdk]))

    def extra_candidates(self):
        out = []
        for name, inst in self.insts.items():
            nets = self.sidecar["instances"][name]["terminals"]
            if self.kind(name) == "res":
                for t in terminals.res_terminals(self.ly, inst, name, self.T):
                    if t.name in ("P", "M"):
                        out.append((nets[t.name], "res", [(t.at.x, t.at.y, None, False)]))
        net, outer, width = self.res_ring
        out.append((net, "gring", self._along(outer, outer.bottom + width / 2)))
        # the pass device: its S and D are the buses (VIN, VOUT), its body is tied to S; the gate pad lands
        name, inst = self._pass()
        g = next(t for t in terminals.labelled_terminals(self.ly, inst, name, self.T) if t.name == "G")
        out.append((self.sidecar["instances"][name]["terminals"]["G"], "gpad", [(g.at.x, g.at.y, None, True)]))
        return out

    def route(self):
        name, inst = self._pass()
        cell_box = inst.dbbox()
        labels = {t.name: t for t in terminals.labelled_terminals(self.ly, inst, name, self.T)}
        s_bus = labels["S"].box
        if self.pdk == "gf180mcuD":
            self.P["track"]["VOUT"] = labels["D"].box.center().y        # the drain bus is the VOUT track
        x = cell_box.left - self.P["strap"]
        self.track_xs = {"VIN": [x]}
        super().route()
        # VIN: the source bus out to the left, a metal3 strap down to the amplifier's VIN track
        w = self.P["m3w"]
        m3 = self.L["m3"]
        vin = self.P["track"]["VIN"]
        self.top.shapes(m3).insert(db.DBox(x - w / 2, s_bus.bottom, s_bus.left + 0.1, s_bus.top))
        self.top.shapes(m3).insert(db.DBox(x - w / 2, vin - w / 2, x + w / 2, s_bus.top))


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    pdk = "sky130A"
    if "--pdk" in argv:
        k = argv.index("--pdk")
        pdk = argv[k + 1]
        del argv[k:k + 2]
    out = argv[0] if argv else os.path.join(HERE, pdk, "ldo.gds")
    os.environ.setdefault("KMP_PDKS", pdk)
    lay = LdoLayout(pdk).build(os.path.join(HERE, pdk, "ldo.spice"))
    lay.ly.write(out)
    importer.write_sidecar(lay.sidecar, sidecar.path(out))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
