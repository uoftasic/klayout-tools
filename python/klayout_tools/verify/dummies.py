"""Dummy devices in SPICE netlists: transistors with source, gate and drain on one net, such as a CC_ARRAY's dummy
units, and resistors with both ends on one net, such as a RES_STRING's.

A schematic does not draw a matched array's dummies, so they are left out of both netlists before netgen compares them.
KLayout's decks do the same on their side (``signoff.DROP_DUMMIES``), as does Calibre's shorted-device filter.

    text, dropped = dummies.drop(open("layout.spice").read())

Magic writes each PCell as a subcircuit whose pins the array ties together, so a subcircuit call goes when every
device inside it is a dummy with the nets the call connects. A call with anything else in it stays whole.
"""

import re

_CONTINUED = re.compile(r"\r?\n[ \t]*\+")
# the PDKs' poly and diffusion resistor models (sky130_fd_pr__res_high_po_0p35, ppolyf_u_1k, nplus_u)
_RESISTOR = re.compile(r"__res_(generic|x?high)_|^[np](polyf|plus)_[us]", re.I)
_PARAMETERS = re.compile(r"\s(?:params:|\S+\s*=)", re.I)


def _plain(line):
    """The words of an element before its first ``name=value``."""
    return _PARAMETERS.split(line, maxsplit=1)[0].split()


def _is_comment(line):
    return not line.strip() or line.lstrip()[0] in "*;$"


def _mos_nets(words):
    """The (drain, gate, source) nets of a transistor's words, or None for any other element."""
    if len(words) != 6 or words[0][0] not in "MmXx" or "fet" not in words[5].lower():
        return None
    return words[1:4]


def _ends(words):
    """The nets of a dummy's terminals that must be one net, or None for a device of another kind: a transistor's, or
    the two ends of a PDK resistor (``X1 a b body model``)."""
    mos = _mos_nets(words)
    if mos is not None:
        return mos
    if words[0][0] in "Xx" and len(words) == 5 and _RESISTOR.search(words[4]):
        return words[1:3]
    return None


def _off(name, nets, subckts, inside=()):
    """Whether subcircuit ``name``, its ports on ``nets``, holds devices and all of them are dummies."""
    ports, body = subckts[name]
    if name in inside or len(ports) != len(nets):
        return False
    where = {p.lower(): n for p, n in zip(ports, nets)}
    found = False
    for line in body:
        if _is_comment(line):
            continue
        words = _plain(line)
        # a net without a port is the call's own: told apart from the parent's by its tuple
        here = [where.get(w.lower(), (name, w.lower())) for w in words]
        called = words[-1].lower()
        if words[0][0] in "Xx" and called in subckts:
            off = _off(called, here[1:-1], subckts, inside + (name,))
        else:
            ends = _ends(words)
            off = ends is not None and len(set(here[1:1 + len(ends)])) == 1
        if not off:
            return False
        found = True
    return found


def drop(text):
    """(``text`` without its dummy devices, how many elements and calls were left out). ``text`` itself, continued lines
    included, when there are none."""
    lines = _CONTINUED.sub(" ", text).splitlines()
    subckts, current = {}, None
    for line in lines:
        words = line.split()
        head = words[0].lower() if words else ""
        if head == ".subckt" and len(words) > 1:
            current = subckts.setdefault(words[1].lower(), (_plain(line)[2:], []))
        elif head.startswith(".ends"):
            current = None
        elif current is not None:
            current[1].append(line)
    out, dropped = [], 0
    for line in lines:
        if not _is_comment(line) and line.lstrip()[0] in "MmXx":
            words = _plain(line)
            nets, called = [w.lower() for w in words[1:-1]], words[-1].lower()
            ends = _ends(words) if called not in subckts else None
            if _off(called, nets, subckts) if called in subckts else ends and len({n.lower() for n in ends}) == 1:
                dropped += 1
                continue
        out.append(line)
    return ("\n".join(out) + "\n", dropped) if dropped else (text, 0)
