"""Devices added to an xschem sheet from the layout side (roadmap GEN-3): the decaps that fill an empty area.

The one place klayout-tools writes a schematic, and it only ever adds: the sheet's own text stays as it is, byte for
byte, and the new symbols go in rows below everything drawn, each pin with a net label (so no wire of the sheet is
touched). Nothing is written before the new sheet is proven: a copy is netlisted by xschem, and its devices, nets and
ports must be the old ones plus exactly the devices asked for (``Addition.verify``).

    new = [Device("sky130_fd_pr__nfet_01v8", {"W": 10, "L": 4, "m": 24}, ("VSS", "VDD", "VSS", "VSS"))]
    a = Addition("amp.sch", "sky130A", new, title="Decoupling capacitors")
    a.names                    # the netlist's names of the new devices: ["XMdecap1"]
    a.verify(work)             # XschemError when the sheet would not be the old one plus these devices
    backup = a.write(work)     # XschemError when xschem has it open with unsaved changes; xschem reloads it
"""

import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass

from . import netlist as nl
from . import xprobe, xschem
from .devmap import DeviceMap

STEP_X, STEP_Y, COLUMNS = 200, 160, 8        # of the new symbols, in xschem's units
BELOW = 120                                  # from the sheet's drawing to the new rows
AUTO_NET = re.compile(r"^#?net\d+$", re.I)   # a net xschem named itself
# one round trip: the sheet shown and whether it has unsaved changes, the sheets it was reached through, every tab's
STATE = ('set o "[xschem get schname]\\n[xschem get modified]"; '
         'for {set i 0} {$i < [xschem get currsch]} {incr i} {append o "\\n#up\\t" [xschem get schname $i]}; '
         'append o "\\n" [xschem tab_list]; set o')


@dataclass
class Device:
    model: str               # the netlist's model name (the device map's)
    values: dict             # {"W", "L" (um), "m"}
    nets: tuple              # in the netlist's order of the pins


@dataclass
class Symbol:
    """What placing a PDK symbol takes, from its ``.sym`` file."""
    ref: str                 # as the sheet names it
    pins: list               # [(name, x, y)], in file order
    template: dict


def _records(text):
    """(letter, [token]) of each record of an xschem file."""
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        start = i
        tokens = []
        while i < n and text[i] not in "\r\n":
            if text[i] in " \t":
                i += 1
                continue
            token, i = xschem._read_token(text, i)
            tokens.append(token)
        if i < n and i == start:
            i += 1
        if tokens:
            yield tokens[0], tokens[1:]


def _parse(braced):
    """The attributes of a braced text, whose backslashes, braces and quotes xschem escapes."""
    return xschem._parse_attrs(re.sub(r"\\(.)", r"\1", braced, flags=re.S))


def _numbers(tokens):
    out = []
    for t in tokens:
        try:
            out.append(float(t))
        except ValueError:
            break
    return out


def _extent(records):
    """(x0, y0, x1, y1) of what lines, boxes, arcs, polygons, wires and texts draw, or None."""
    xs, ys = [], []
    for kind, t in records:
        if kind == "N":
            v = _numbers(t[:4])
        elif kind in "LB":
            v = _numbers(t[1:5])
        elif kind == "P":
            v = _numbers(t[2:])
        elif kind == "A":
            v = _numbers(t[1:4])
            v = [v[0] - v[2], v[1] - v[2], v[0] + v[2], v[1] + v[2]] if len(v) == 3 else []
        elif kind == "T":
            v = _numbers(t[1:3])
        else:
            continue
        xs += v[0::2]
        ys += v[1::2]
    return (min(xs), min(ys), max(xs), max(ys)) if xs and ys else None


def _read(path):
    with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
        return f.read()


def _libraries(pdk, folder):
    root = os.path.dirname(xschem.xschemrc(pdk))
    extra = [d for d in os.environ.get("XSCHEM_LIBRARY_PATH", "").split(os.pathsep) if d]
    return [folder, *extra, root]


def symbol(pdk, model, used=()):
    """The PDK's ``Symbol`` of the device map's model ``model``, from a folder the sheet already takes symbols from
    (``used``) when it is in several; LookupError when there is none."""
    root = os.path.dirname(xschem.xschemrc(pdk))
    short = model.split("__")[-1]
    folders = os.listdir(root) if os.path.isdir(root) else ()
    for folder in sorted(folders, key=lambda f: (f not in used, f != "symbols", f)):
        here = os.path.join(root, folder)
        file = next((f for f in (os.listdir(here) if os.path.isdir(here) else ())
                     if f.lower() == short.lower() + ".sym"), None)         # the map's names are lower case
        if file is None:
            continue
        path = os.path.join(here, file)
        records = list(_records(_read(path)))
        head = next((_parse(t[0]) for kind, t in records if kind == "K" and t), {})
        template = xschem._parse_attrs(head.get("template", ""))
        pins = []
        for kind, t in records:
            if kind == "B" and len(t) > 5 and t[0] == "5":
                x0, y0, x1, y1 = _numbers(t[1:5])
                pins.append((_parse(t[5]).get("name", ""), (x0 + x1) / 2, (y0 + y1) / 2))
        if template and pins:
            return Symbol("%s/%s" % (folder, file), pins, template)
    raise LookupError("the %s symbols for xschem have none for %s" % (pdk, short))


def _attributes(pairs):
    """``key=value`` lines as xschem writes them: a value with a space or a quote is quoted."""
    out = []
    for k, v in pairs.items():
        v = str(v)
        if not v or re.search(r'[\s"\\{}]', v):
            v = '"%s"' % re.sub(r'([\\"])', r"\\\1", v)
        out.append("%s=%s" % (k, v))
    return re.sub(r"([\\{}])", r"\\\1", "\n".join(out))


def _number(v):
    return "%.10g" % v


def _values(template, values):
    """The symbol's template with W, L and m set, under the names and with the units it uses."""
    out = dict(template)
    for key in ("W", "L"):
        was = str(template.get(key, "")).lower()
        out[key] = _number(values[key]) + ("u" if was.endswith("u") else "e-6" if "e-" in was else "")
    for key in ("mult", "MF", "m"):
        if key in template:
            out[key] = _number(values["m"])
            break
    else:
        raise LookupError("the symbol has no multiplier")
    if "nf" in template:
        out["nf"] = "1"
    return out


class Addition:
    """New ``devices`` for the sheet ``sch``; nothing is written until ``write``."""

    def __init__(self, sch, pdk, devices, title="", name="decap"):
        self.sch, self.pdk = os.path.realpath(sch), pdk
        self.devices = list(devices)
        self.old = _read(self.sch)
        xschem.refuse_damaged(self.sch)
        self.names, self.drawn = [], []
        self.text = self.old + self._lines(title, name)
        self.verified = False

    def _place(self, records):
        """(left, top) of the new rows: below everything the sheet draws."""
        boxes = [e for e in [_extent(records)] if e]
        folder, sizes = os.path.dirname(self.sch), {}
        for kind, t in records:
            if kind != "C" or len(_numbers(t[1:5])) < 4:
                continue
            x, y, rot, flip = _numbers(t[1:5])
            if t[0] not in sizes:
                path = next((p for p in (os.path.join(d, t[0]) for d in _libraries(self.pdk, folder))
                             if os.path.isfile(p)), None)
                sizes[t[0]] = (_extent(_records(_read(path))) if path else None) or (-50, -50, 50, 50)
            x0, y0, x1, y1 = sizes[t[0]]
            m = xschem._rot_flip_mat(int(rot) % 4, int(flip))
            for a, b in ((x0, y0), (x1, y1)):
                px, py = x + m[0][0] * a + m[0][1] * b, y + m[1][0] * a + m[1][1] * b
                boxes.append((px, py, px, py))
        if not boxes:
            return 0, 0
        down = max(b[3] for b in boxes)
        return 10 * round(min(b[0] for b in boxes) / 10) + 40, 10 * round(down / 10) + BELOW

    def _lines(self, title, name):
        records = list(_records(self.old))
        taken = {_parse(t[5]).get("name", "").lower() for kind, t in records if kind == "C" and len(t) > 5}
        left, top = self._place(records)
        out, labels = [], 0

        def free(stem):
            k = 1
            while (stem + str(k)).lower() in taken:
                k += 1
            taken.add((stem + str(k)).lower())
            return stem + str(k)

        if title:
            out.append("T {%s} %d %d 0 0 0.4 0.4 {}" % (re.sub(r"[{}\\]", "", title), left - 40, top))
            top += 90
        entries = DeviceMap.load(self.pdk)
        used = {os.path.dirname(t[0]) for kind, t in records if kind == "C" and t}
        for k, dev in enumerate(self.devices):
            sym = symbol(self.pdk, dev.model, used)
            entry = entries.entry(dev.model)
            if len(sym.pins) != len(dev.nets) or entry is None:
                raise LookupError("%s has %d pins in xschem, %d here" % (sym.ref, len(sym.pins), len(dev.nets)))
            x, y = left + STEP_X * (k % COLUMNS), top + STEP_Y * (k // COLUMNS)
            drawn = free(re.sub(r"\d+$", "", sym.template.get("name", "X1")) + name)
            attrs = _values(sym.template, dev.values)
            attrs["name"] = drawn
            out.append("C {%s} %d %d 0 0 {%s\n}" % (sym.ref, x, y, _attributes(attrs)))
            self.drawn.append(drawn)
            self.names.append(drawn)
            # pins of one net in a line: a wire along them, and one label at its end
            order = {t: n for t, n in zip(entry["terminals"], dev.nets)}
            groups, source = {}, None
            for i, (pin, px, py) in enumerate(sym.pins):
                net = order[pin] if set(order) == {p[0] for p in sym.pins} else dev.nets[i]
                groups.setdefault((net, px), []).append(py)
                if pin == "S":
                    source = py
            for (net, px), ys in groups.items():
                if len(ys) > 1:
                    out.append("N %g %g %g %g {lab=%s}" % (x + px, y + min(ys), x + px, y + max(ys), net))
                labels += 1
                out.append("C {lab_pin.sym} %g %g 0 %d {name=%s sig_type=std_logic lab=%s}" % (
                    x + px, y + (source if source in ys else ys[0]), int(px > 0), free("ldecap"), net))
        start = "" if not self.old or self.old.endswith("\n") else "\n"
        return start + "\n".join(out) + "\n"

    # -- the proof ---------------------------------------------------------------------------------------
    def _circuit(self, text, work, sub):
        folder = os.path.join(work, sub)
        os.makedirs(folder, exist_ok=True)
        copy = os.path.join(folder, os.path.basename(self.sch))
        with open(copy, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(text)
        try:
            return nl.read_file(xschem.netlist(copy, self.pdk, folder, folder=os.path.dirname(self.sch)), None)
        finally:
            os.remove(copy)

    def verify(self, work=None):
        """Netlist the sheet as it is and as it would be, both from copies in ``work``, and compare them. Sets
        ``names`` to the netlist's; returns the new circuit. XschemError with the first difference."""
        made = None
        if work is None:
            work = made = tempfile.mkdtemp(prefix="kt_sheet_")
        try:
            before, after = (self._circuit(t, work, sub) for t, sub in ((self.old, "sheet_old"),
                                                                       (self.text, "sheet_new")))
        finally:
            if made:
                shutil.rmtree(made, ignore_errors=True)
        what = "%s was not changed: with the new devices, xschem " % os.path.basename(self.sch)
        have = {d.name: d for d in after.devices}
        new = []
        for drawn in self.drawn:                # xschem puts the symbol's prefix in front
            hit = [n for n in have if n.lower().endswith(drawn.lower()) and len(n) - len(drawn) <= 1
                   and n not in {d.name for d in before.devices}]
            if len(hit) != 1:
                raise xschem.XschemError(what + "netlists no %s" % drawn)
            new.append(hit[0])
        auto = {}                               # nets xschem names itself may be numbered anew

        def same(a, b):
            if AUTO_NET.match(a) and AUTO_NET.match(b):
                return auto.setdefault(a.lower(), b.lower()) == b.lower()
            return a.lower() == b.lower()
        if len(have) != len(before.devices) + len(new) or len(after.devices) != len(have):
            raise xschem.XschemError(what + "netlists %d devices, not %d" % (len(after.devices),
                                                                            len(before.devices) + len(new)))
        if [p.lower() for p in before.ports] != [p.lower() for p in after.ports]:
            raise xschem.XschemError(what + "gives it other ports")
        for d in before.devices:
            e = have.get(d.name)
            if e is None or e.model != d.model or e.params != d.params or len(e.nodes) != len(d.nodes) or \
                    not all(same(a, b) for a, b in zip(d.nodes, e.nodes)):
                raise xschem.XschemError(what + "netlists %s differently" % d.name)
        if len(set(auto.values())) != len(auto):
            raise xschem.XschemError(what + "joins two of its nets")
        dm = DeviceMap.load(self.pdk)
        for name, dev in zip(new, self.devices):
            e = have[name]
            if e.model.lower() != dev.model.lower() or [n.lower() for n in e.nodes] != [n.lower() for n in dev.nets]:
                raise xschem.XschemError(what + "netlists %s as %s on %s, not %s on %s" % (
                    name, e.model, " ".join(e.nodes), dev.model, " ".join(dev.nets)))
            got = dm.values(e, after.scale)
            for key, v in dev.values.items():
                keys = [k for k in (key.lower(), "c_width" if key == "W" else "c_length") if k in got]
                if not keys or abs(got[keys[0]] - v) > 1e-6 * max(1, abs(v)):
                    raise xschem.XschemError(what + "netlists %s with %s %s, not %g" % (
                        name, key, got.get(keys[0]) if keys else "missing", v))
        self.names, self.verified = new, True
        return after

    # -- writing -----------------------------------------------------------------------------------------
    def write(self, work=None):
        """Write the verified sheet and have xschem reload it when it shows it. Returns {"backup": a copy of the
        sheet as it was, "reloaded": whether xschem shows the new one}. XschemError when the sheet changed since it
        was read, or xschem has unsaved changes in it."""
        if not self.verified:
            raise RuntimeError("verify() first")
        if _read(self.sch) != self.old:
            raise xschem.XschemError("%s changed in the meantime: try again" % os.path.basename(self.sch))
        shown = open_in_xschem(self.sch)
        folder = work or tempfile.mkdtemp(prefix="kt_sheet_")
        os.makedirs(folder, exist_ok=True)
        stem = os.path.splitext(os.path.basename(self.sch))[0]
        digest = hashlib.sha256(self.old.encode("utf-8", "surrogateescape")).hexdigest()[:8]
        backup = os.path.join(folder, "%s.before-%s.sch" % (stem, digest))
        shutil.copy2(self.sch, backup)
        self._replace(self.text)
        reloaded = False
        if shown:
            try:
                xprobe.send("xschem reload")
                reloaded = True
            except OSError:
                pass
        return {"backup": backup, "reloaded": reloaded}

    def undo(self):
        """The sheet as it was before ``write``, if nobody changed it since."""
        if _read(self.sch) != self.text:
            return False
        self._replace(self.old)
        try:
            if open_in_xschem(self.sch):
                xprobe.send("xschem reload")
        except (OSError, xschem.XschemError):
            pass
        return True

    def _replace(self, text):
        """Written next to the sheet, then put in its place: never half a sheet."""
        fd, tmp = tempfile.mkstemp(prefix=".kt_", suffix=".tmp", dir=os.path.dirname(self.sch))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
                f.write(text)
            shutil.copymode(self.sch, tmp)
            os.replace(tmp, self.sch)
        except BaseException:
            if os.path.exists(tmp):
                os.remove(tmp)
            raise


def open_in_xschem(sch, port=None):
    """Whether the running xschem shows the sheet ``sch`` (False too when none answers). XschemError when writing the
    file now could lose something there: unsaved changes, or the sheet is open where xschem does not say."""
    try:
        answer = xprobe.send(STATE, port)
    except OSError:
        return False
    lines = [line.strip() for line in answer.replace("\r", "").split("\n")]
    real, name = os.path.realpath(sch), os.path.basename(sch)

    def is_it(path):
        return bool(path) and os.path.realpath(path) == real
    # the server sometimes leaves a stray character of an earlier reply in front (xfollow.parse)
    shown = lines[0][lines[0].find("/"):] if "/" in lines[0] else lines[0]
    if is_it(shown):
        if len(lines) < 2 or lines[1] != "0":
            raise xschem.XschemError("xschem has unsaved changes in %s: save it there (and update the layout), then "
                                     "try again" % name)
        return True
    if any(line.startswith("#up\t") and is_it(line[4:].strip()) for line in lines[2:]):
        raise xschem.XschemError("xschem shows a block inside %s: go back up to %s there first" % (name, name))
    for line in lines[2:]:
        m = re.match(r"^\.\S* \{?(.*?)\}?$", line)
        if m and is_it(m.group(1)):
            raise xschem.XschemError("%s is open in another tab of xschem: bring it to the front there, so unsaved "
                                     "changes in it can be seen" % name)
    return False
