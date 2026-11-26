"""The routed LDO layout, sky130A (roadmap §1i): the 5T OTA's routing scheme
(designs/ota5t/layout.py) with a PWR_FINGER pass device and a poly divider.

    python3 designs/ldo/layout.py [out.gds]        # default: designs/ldo/sky130A/ldo.gds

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
from sdl import importer, terminals  # noqa: E402

PORTS = ("VREF", "VBIAS", "VOUT", "VIN", "VSS")

# the pass device: one PWR_FINGER for the schematic's XMP (W=50 nf=10 m=8)
OVERRIDES = {"XMP": {"library": "sky130_power", "cell": "PWR_FINGER", "kind": "labels",
                     "terminals": ["D", "G", "S", "B"],
                     "params": {"W": "W * m", "w_finger": "W / nf", "L": "L"},
                     "fixed": {"device": "pfet_01v8", "bus_metals": "met2,met3", "body_to_source": True}}}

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
}


class LdoLayout(ota.Layout):
    NAME = "ldo"
    PORTS = PORTS
    PROFILES = PROFILE

    def build(self, netlist, overrides=OVERRIDES):
        from klayout_power_pcells import pcell
        if pcell.register() is None:
            raise RuntimeError("the sky130_power library is not available")
        super().build(netlist, overrides)
        return self

    def _pass(self):
        name = next(n for n in self.insts if self.kind(n) == "labels")
        return name, self.insts[name]

    def before_route(self):
        from klayout_gen import guard_ring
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
        cell = self.ly.create_cell("res_ring")
        regs = guard_ring.draw(self.ly, cell, group.bbox().to_dtype(self.ly.dbu), label="", kind=kind, pdk=self.pdk,
                               met1=True)
        self.top.insert(db.CellInstArray(cell.cell_index(), db.Trans()))
        # the resistors' psdm and the ring's in one region (psdm spacing between them otherwise)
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
    argv = sys.argv[1:] if argv is None else argv
    pdk = "sky130A"
    out = argv[0] if argv else os.path.join(HERE, pdk, "ldo.gds")
    os.environ.setdefault("KMP_PDKS", pdk)
    lay = LdoLayout(pdk).build(os.path.join(HERE, pdk, "ldo.spice"))
    lay.ly.write(out)
    importer.write_sidecar(lay.sidecar, importer.sidecar_path(out))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
