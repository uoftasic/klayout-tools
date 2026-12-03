"""The routed 5T OTA layout, sky130A and gf180mcuD (roadmap Phase 3 exit).

    python3 designs/ota5t/layout.py sky130A [out.gds]   # default: designs/ota5t/<pdk>/ota5t.gds
    python3 designs/ota5t/layout.py gf180mcuD

Devices come from the schematic through ``sdl.importer`` (so the layout keeps
its link: instance property + ota5t.gds.kt.json), with Magic's guard ring and
gate contacts on top, and are placed in three rows: the pMOS mirror (in one
n-well), the input pair, the tail. Routing: every terminal lands on metal1 (a
pad with via1), a metal2 stub runs vertically to its net's metal3 track, via2
there. Where a landing may move (gates on sky130A, bodies), the router takes the
first place whose stub keeps the metal2 spacing to every other net. Ports are
metal3 labels on the tracks.

The two PDKs differ in what Magic draws, which ``PROFILE`` captures:

* sky130A: ``conn_gates`` joins a device's gates by a met1 bar; the guard ring is
  li only, so a body contact is an mcon plus a met1 pad; via1 needs 0.085 of met1
  around it (square pads);
* gf180mcuD: each gate keeps its own metal1 pad (``conn_gates`` has no effect; with ``gate: ext`` a metal1
  bar joins them and runs out past the device to a landing, for devices whose gate stubs would sit 0.43 um from
  the source and drain stubs),
  the guard ring carries metal1 all round (nothing can leave a device on metal1),
  and via1/via2 need 0.01 of metal around them with 0.06 at line ends (V1.3, V1.4),
  so pads are 0.38 x 0.28 rectangles.

Needs klayout-magic-pcells (KMP_REPO or a sibling checkout) and Magic.
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
KMP = os.environ.get("KMP_REPO") or os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")
sys.path[:0] = [os.path.join(REPO, "python"), os.path.join(KMP, "python")]

import klayout.db as db  # noqa: E402

from klayout_tools import pdk as pdk_rules  # noqa: E402
from klayout_tools.core import sidecar  # noqa: E402
from klayout_tools.schematic import importer, terminals  # noqa: E402

PORTS = ("VINP", "VINN", "VBIAS", "VOUT", "VDD", "VSS")

PROFILE = {
    "sky130A": {
        "layers": {"m1": "met1", "v1": "via", "m2": "met2", "v2": "via2", "m3": "met3", "nwell": "nwell",
                   "ring": "li", "ring_cut": "mcon"},
        "straps": {"conn_gates": 1, "botc": 0, "topc": 1},
        "pmos": ("XM3", "XM4"),             # the netlist's names (xschem writes XM on sky130A, M on gf180mcuD)
        "gate": "bar",                       # one met1 bar per device; land on it or on an extension past the ring
        "place": {"XM3": (-3.5, 6.0), "XM4": (3.5, 6.0), "XM1": (-3.0, 0.0), "XM2": (3.0, 0.0), "XM5": (0.0, -6.0)},
        "track": {"VDD": 9.2, "N1": 3.6, "VOUT": 2.8, "VINP": 2.0, "VINN": 1.2, "TAIL": -3.2, "VBIAS": -2.4,
                  "VSS": -9.4},
        # (x, y) half-sizes of the via pads: metal around via1 / via2 on all sides (0.085)
        "m1pad": (0.16, 0.16), "m2w": 0.32, "m3w": 0.40, "v2ext": 0.185,
    },
    "gf180mcuD": {
        "layers": {"m1": "metal1", "v1": "via1", "m2": "metal2", "v2": "via2", "m3": "metal3", "nwell": "nwell",
                   "ring": "metal1", "ring_cut": None},
        # Gate contacts on top, devices turned 180 degrees: the gates end up at the bottom, so gate stubs
        # run down and S/D stubs up and never sit side by side (at L 0.5 a gate is 0.51 um from the
        # source). Magic's botc=1 would do the same, but its gf180 cells then break M1.2a (gate pad
        # 0.226 um from the source strip) and NP.12.
        "straps": {"botc": 0, "topc": 1, "guard": 0},
        "rotate": 180,
        # Magic's gf180 guard ring leaves no room for a via1 pad on the gate contacts (M1.1/M1.2a/M1.3
        # can't all hold at L 0.5) and its pMOS ring breaks NP.12, so the devices go without it and
        # klayout_gen's GUARD_RING (DRC-clean on gf180mcuD) goes round each group: (tap, devices, net)
        "rings": [("ntap", ("M3", "M4"), "VDD"), ("ptap", ("M1", "M2"), "VSS"), ("ptap", ("M5",), "VSS")],
        "pmos": ("M3", "M4"),
        "gate": "pads",                      # one metal1 pad per gate finger; land on each
        # the input pair wide of the tail's drain stubs; N1 above VOUT above TAIL so the pMOS stubs (down)
        # and the input pair's (up) never overlap in y
        "place": {"M3": (-3.0, 6.6), "M4": (3.0, 6.6), "M1": (-4.5, 0.0), "M2": (4.5, 0.0), "M5": (0.0, -6.6)},
        "track": {"VDD": 9.8, "N1": 4.0, "VOUT": 3.2, "TAIL": 2.4, "VINP": -2.6, "VINN": -3.4, "VBIAS": -9.4,
                  "VSS": -10.2},
        # pads: 0.06 at the line ends, 0.01 along the sides; metal2 stubs 0.28 wide, ends 0.06 past via
        "m1pad": None, "m2w": 0.28, "m3w": 0.38, "v2ext": 0.19,
    },
}


class Layout:
    """The routing scheme, reusable: a design subclasses it with its own NAME, PORTS and PROFILES, and
    ``extra_candidates`` for terminals that are not Magic MOS devices."""
    NAME = "ota5t"
    PORTS = PORTS
    PROFILES = PROFILE

    def __init__(self, pdk):
        import klayout_magic_pcells as kmp
        self.pdk = pdk
        self.P = self.PROFILES[pdk]
        self.T = pdk_rules.get(pdk)
        if kmp.register(pdk) is None:
            raise RuntimeError("the %s Magic library is not available" % pdk)
        self.ly = db.Layout()
        self.ly.dbu = 0.001
        self.top = self.ly.create_cell(self.NAME)
        self.track_xs = {}             # net -> extra x the net's track must reach (beyond its landings)
        self.L = {k: self.ly.layer(*self.T.layer(v)) for k, v in self.P["layers"].items() if v}
        self.via1 = self.T.um(self.P["layers"]["v1"])
        self.via2 = self.T.um("via2")

    def box(self, layer, cx, cy, hw, hh):
        self.top.shapes(self.L[layer]).insert(db.DBox(cx - hw, cy - hh, cx + hw, cy + hh))

    def kind(self, name):
        return self.sidecar["instances"][name].get("kind")

    def build(self, netlist, overrides=None):
        self.report, self.sidecar = importer.import_file(self.ly, self.top, netlist, self.pdk, overrides=overrides)
        for name, inst in importer.instances_by_name(self.top).items():
            straps = self.P["straps"] if self.kind(name) == "mos" else self.P.get("straps_kind", {}).get(self.kind(name))
            if straps:
                inst.change_pcell_parameters(straps)
        self.place(importer.instances_by_name(self.top))     # the PCell changes replaced the instances
        self.insts = importer.instances_by_name(self.top)
        self.rings = []
        if self.P.get("rings"):
            from klayout_tools.gen import guard_ring
            for k, (kind, names, net) in enumerate(self.P["rings"]):
                box = db.DBox()
                for n in names:
                    box += self.insts[n].dbbox()
                # a GUARD_RING PCell, so the ring can be resized in KLayout (Q, or its outline's handles)
                _, regs = guard_ring.place(self.ly, self.top, box, label="", kind=kind, pdk=self.pdk, met1=True,
                                           clearance=self.P.get("ring_clearance", 0.3))
                outer = regs["tap"].bbox().to_dtype(self.ly.dbu)
                self.rings.append((net, outer, guard_ring.min_width(guard_ring.PDKS[self.pdk])))
                if kind == "ntap":
                    e = self.T.um("nwell_comp_enc")
                    self.top.shapes(self.L["nwell"]).insert(outer.enlarged(e, e))
        else:
            # one n-well over both pMOS (two wells would have to be far apart)
            pw = db.DBox()
            for n in self.P["pmos"]:
                pw += self.insts[n].dbbox()
            self.top.shapes(self.L["nwell"]).insert(pw)
        self.before_route()
        self.route()
        return self

    def place(self, insts):
        """Each instance to its ``place`` entry: (x, y[, rotation]) of the cell's origin."""
        for name, at in self.P["place"].items():
            x, y = at[0], at[1]
            rot = at[2] if len(at) > 2 else self.P.get("rotate", 0)
            insts[name].dcplx_trans = db.DCplxTrans(1.0, rot, False, x, y)

    def before_route(self):
        """A subclass's extra drawing once the devices are placed (rings, fills)."""

    # ---------------------------------------------------------------- pads
    def pad(self, x, y, horizontal):
        """The metal1 pad (half sizes) for a via1 at (x, y). ``horizontal``: the pad runs in x."""
        if self.P["m1pad"]:
            return self.P["m1pad"]
        h = self.via1 / 2
        return (h + 0.06, h + 0.01) if horizontal else (h + 0.01, h + 0.06)

    # ---------------------------------------------------------------- landings
    def _ring(self, inst):
        """The guard ring's outer box (top coordinates), from the ring layer's polygon with a hole."""
        cell = self.ly.cell(inst.cell_index)
        for p in db.Region(cell.begin_shapes_rec(self.L["ring"])).merged().each():
            if p.holes():
                return inst.dcplx_trans * p.bbox().to_dtype(self.ly.dbu)
        raise RuntimeError("no guard ring in %s" % cell.name)

    def _ring_hole(self, inst):
        """The guard ring's hole, in the cell's own coordinates."""
        cell = self.ly.cell(inst.cell_index)
        for p in db.Region(cell.begin_shapes_rec(self.L["ring"])).merged().each():
            if p.holes():
                return db.Polygon(list(p.each_point_hole(0))).bbox().to_dtype(self.ly.dbu)
        raise RuntimeError("no guard ring in %s" % cell.name)

    def candidates(self):
        """[(net, kind, [(x, y, extra, horizontal)])]: each terminal and the places it may land,
        best first (``extra``: a metal1 box to add, e.g. a gate bar extension)."""
        out = []
        m1 = self.L["m1"]
        for name, inst in self.insts.items():
            if self.kind(name) != "mos":
                continue
            nets = self.sidecar["instances"][name]["terminals"]
            for t in terminals.mos_terminals(self.ly, inst, name, self.T):
                if t.name in ("D", "S"):
                    out.append((nets[t.name], "sd", [(t.at.x, t.at.y, None, False)]))
            cell = self.ly.cell(inst.cell_index)
            tr = inst.dcplx_trans
            local = [p.bbox().to_dtype(self.ly.dbu)
                     for p in db.Region(cell.begin_shapes_rec(m1)).merged().each() if not p.holes()]
            # the gate contacts (topc): the metal1 boxes furthest up in the cell's own coordinates
            top_y = max(b.center().y for b in local)
            gate_local = [b for b in local if abs(b.center().y - top_y) < 1e-6 and b.width() > b.height()]
            # the device's outer edge: Magic's ring when it has one, else the cell's box
            ring = self._ring(inst) if not self.P.get("rings") else inst.dbbox()
            if self.P["gate"] == "bar":
                # the extension runs along the bar's thin band (Magic's bar is a strip with taller patches at
                # the contacts): at the patches' height it would leave notches between them (m1.2)
                bar = tr * self._bar_band(cell, gate_local[0])
                gc = []
                for d in (0.5, 0.9, 1.3, 1.7):
                    for side in (1, -1):
                        x = (ring.right if side > 0 else ring.left) + side * d
                        gc.append((x, bar.center().y, db.DBox(min(bar.center().x, x), bar.bottom,
                                                              max(bar.center().x, x), bar.top), True))
                out.append((nets["G"], "gate", gc))
            elif self.P["gate"] == "ext":
                # gf180mcuD, devices whose gate stubs would sit 0.43 um from the source and drain stubs: every
                # gate pad is joined by a metal1 bar past the pads, and the bar runs out past the device's side
                # (inside the guard ring) to a landing there, 0.56 um or more from every other stub.
                # (``gate_bar``: the bar's bottom and top from the pad centre, set by Magic's cell, whose strips end
                # 0.29 below it; metal1_s is kept to them)
                hw = self.via1 / 2 + self.T.um(self.P["layers"]["v1"] + "_enc")
                xs = [b.center().x for b in gate_local]
                bar_y0, bar_y1 = (top_y + d for d in self.P["gate_bar"])
                cb = cell.dbbox()
                gc = []
                for d in self.P["gate_ext"]:
                    for side in (1, -1):
                        xe = (cb.right + d) if side > 0 else (cb.left - d)
                        bar = tr * db.DBox(min(min(xs) - hw, xe - hw), bar_y0, max(max(xs) + hw, xe + hw), bar_y1)
                        p = tr * db.DPoint(xe, (bar_y0 + bar_y1) / 2)
                        gc.append((p.x, p.y, [bar], True))
                out.append((nets["G"], "gate", gc))
            else:
                # In the cell's coordinates: a via1 pad 0.38 wide on each gate contact (0.01 around the
                # via, 0.06 at the ends; any wider comes within 0.23 of the strips' corners), from 0.14
                # below the contact's centre (0.25 from the strips' corners) to 0.20 above it, which with
                # Magic's own pad (0.11 um2 at L 0.5) makes the metal1 area (M1.3, 0.1444 um2).
                for b in gate_local:
                    c = b.center()
                    hw = self.via1 / 2 + 0.06
                    pad = db.DBox(c.x - hw, c.y - 0.14, c.x + hw, c.y + 0.20)
                    p = tr * db.DPoint(c.x, c.y)
                    out.append((nets["G"], "gate", [(p.x, p.y, [tr * pad], True)]))
            if not self.P.get("rings"):
                # body: along the bottom side of Magic's ring (li: an mcon on it)
                out.append((nets["B"], "ring", self._along(ring, ring.bottom + 0.085)))
        for net, outer, width in self.rings:
            # body: along the bottom side of each GUARD_RING (metal1 all round)
            out.append((net, "ring", self._along(outer, outer.bottom + width / 2)))
        return out + self.extra_candidates()

    def extra_candidates(self):
        """More (net, kind, [(x, y, extra, horizontal)]) for a subclass's other devices."""
        return []

    def _bar_band(self, cell, bar):
        """``bar`` (a gate bar's box, the cell's coordinates) cut to the metal1 height at its thinner end."""
        m1 = db.Region(cell.begin_shapes_rec(self.L["m1"]))
        best = bar
        for x in (bar.left, bar.right - 0.01):
            cut = (m1 & db.Region(db.DBox(x, bar.bottom, x + 0.01, bar.top).to_itype(self.ly.dbu))).bbox()
            cut = cut.to_dtype(self.ly.dbu)
            if not cut.empty() and cut.height() < best.height():
                best = db.DBox(bar.left, cut.bottom, bar.right, cut.top)
        return best

    @staticmethod
    def _along(box, y):
        xs = [box.center().x + k * 0.2 for k in range(-int(box.width() / 0.4) + 1, int(box.width() / 0.4))]
        return [(x, y, None, True) for x in sorted(xs, key=lambda v: abs(v - box.center().x))]

    def stub(self, x, y, net):
        """The metal2 stub of a landing at (x, y) up or down to its net's track."""
        ty = self.P["track"][net]
        hw, ext = self.P["m2w"] / 2, self.P["v2ext"]
        pad = self.via1 / 2 + (0.085 if self.P["m1pad"] else 0.06)
        y0 = min(y, ty) - (pad if y < ty else ext)
        y1 = max(y, ty) + (ext if ty > y else pad)
        return db.DBox(x - hw, y0, x + hw, y1)

    def landings(self):
        space = self.T.um(self.P["layers"]["m2"] + "_s")
        placed, out = [], []
        # stubs of one net may overlap (they merge); otherwise every pair keeps the spacing
        # fixed landings first, then the ones that may move (fewest choices first)
        for net, kind, cands in sorted(self.candidates(), key=lambda c: len(c[2])):
            for x, y, extra, horizontal in cands:
                st = self.stub(x, y, net)
                grown = st.enlarged(space - 1e-6, space - 1e-6)
                if all((n == net and st.overlaps(b)) or not grown.overlaps(b) for n, b in placed):
                    placed.append((net, st))
                    out.append((net, x, y, kind, extra, horizontal))
                    break
            else:
                if not cands:
                    raise RuntimeError("no landing candidates for a %s terminal of %s" % (kind, net))
                x, y = cands[0][0], cands[0][1]
                st = self.stub(x, y, net)
                clash = sorted({"%s (%.2f..%.2f, %.2f..%.2f)" % (n, b.left, b.right, b.bottom, b.top)
                                for n, b in placed if st.enlarged(space - 1e-6, space - 1e-6).overlaps(b)
                                and not (n == net and st.overlaps(b))})
                raise RuntimeError("no free landing for a %s terminal of %s at (%.2f, %.2f), in the way: %s"
                                   % (kind, net, x, y, ", ".join(clash)))
        return out

    def route(self):
        self.lands = self.landings()
        v1, v2 = self.via1 / 2, self.via2 / 2
        vias2 = []
        for net, x, y, kind, extra, horizontal in self.lands:
            if kind == "ring" and self.P["layers"]["ring_cut"] and not self.rings:
                h = self.T.um(self.P["layers"]["ring_cut"]) / 2
                self.box("ring_cut", x, y, h, h)
            for e in (extra if isinstance(extra, list) else [extra] if extra is not None else []):
                self.top.shapes(self.L["m1"]).insert(e)
            if kind not in self.P.get("on_metal2", ()):          # a landing already on metal2 needs no pad
                self.box("m1", x, y, *self.pad(x, y, horizontal))
                self.box("v1", x, y, v1, v1)
            self.top.shapes(self.L["m2"]).insert(self.stub(x, y, net))
            ty = self.P["track"][net]
            # one via2 where stubs of a net overlap at the track; none on a track that is a device's
            # bus (the bus has its own via2 array, and Magic won't let cuts overlap across cells)
            if net not in self.P.get("bus_tracks", ()) and all(abs(x - vx) >= self.via2 + self.T.um("via2_s") for vx, vy in vias2 if vy == ty):
                self.box("v2", x, ty, v2, v2)
                vias2.append((x, ty))
        m3w = self.P["m3w"]
        for net, ty in self.P["track"].items():
            xs = [x for n, x, *_ in self.lands if n == net] + self.track_xs.get(net, [])
            if not xs:
                continue
            self.top.shapes(self.L["m3"]).insert(db.DBox(min(xs) - 0.3, ty - m3w / 2, max(xs) + 0.3, ty + m3w / 2))
            if net in self.PORTS:
                metal = self.P["layers"]["m3"]
                x = max(xs) + 0.1
                self.top.shapes(self.ly.layer(*self.T.label[metal])).insert(db.DText(net, x, ty))
                if self.T.pin[metal] != self.T.label[metal]:
                    self.top.shapes(self.ly.layer(*self.T.pin[metal])).insert(db.DBox(x - 0.14, ty - 0.14, x + 0.14, ty + 0.14))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    pdk = argv[0] if argv else "sky130A"
    out = argv[1] if len(argv) > 1 else os.path.join(HERE, pdk, "ota5t.gds")
    os.environ.setdefault("KMP_PDKS", pdk)
    lay = Layout(pdk).build(os.path.join(HERE, pdk, "ota5t.spice"))
    lay.ly.write(out)
    importer.write_sidecar(lay.sidecar, sidecar.path(out))
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
