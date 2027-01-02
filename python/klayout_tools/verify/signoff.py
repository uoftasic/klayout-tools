"""DRC and LVS of a hybrid-waffle GDS (spec section 8), with the PDK's tools:

* KLayout DRC: the PDK's deck, ``sky130A_mr.drc`` with feol, beol and
  offgrid on (floating_met and seal off), as klayout-magic-pcells' harness
  runs it. Results come from the report database.
* Magic DRC: ``drc(full)`` with ``drc catchup`` (without it batch Magic
  reports nothing), on the cell and a 10 um margin.
* LVS: Magic extraction (labels made ports), then netgen with the PDK's
  setup against a schematic of one device of W = W_total, L = L. netgen
  merges the parallel devices. Every extracted device is also checked
  directly: model, L, S != D, gate on G, and the sum of W.

Needs klayout, magic and netgen on PATH and the PDK under PDK_ROOT
(the iic-osic-tools image has all of them).
"""

import collections
import os
import re
import shutil
import subprocess
import tempfile

from klayout_tools.core import overlays

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")


def tcl_word(text):
    """``text`` as one Tcl word, for a path or cell name written into a Magic script: in braces (nothing is
    substituted inside, so spaces, ``$`` and ``[`` stay as they are), or, when braces would not balance or the text
    holds a backslash or newline, with each special character escaped by a backslash."""
    text = str(text)
    if text and "\\" not in text and "\n" not in text and _braces_balance(text):
        return "{" + text + "}"
    return "".join(c if c.isalnum() or c in "_./-+:," else "\\n" if c == "\n" else "\\" + c for c in text) or "{}"


def _braces_balance(text):
    depth = 0
    for c in text:
        depth += {"{": 1, "}": -1}.get(c, 0)
        if depth < 0:
            return False
    return depth == 0


def deck_threads(default=None):
    """Threads for one run of a PDK deck or kpex (``core.threads``: ``KT_DECK_THREADS``, else ``default``; None
    leaves the deck's own default, every core for sky130A LVS)."""
    from klayout_tools.core.threads import tool_threads
    return tool_threads(default)


KLAYOUT_FLAGS = {"feol": "true", "beol": "true", "offgrid": "true", "floating_met": "false",
                 "seal": "false", "thr": "1"}

# Magic scripts, filled in with str.format: each value goes through tcl_word, so a path with spaces stays one word.
MAGIC_DRC = r'''
catch {{crashbackups stop}}
drc off
gds read {gds}
load {top}
select top cell
box grow c 10um
drc euclidean on
drc style drc(full)
drc check
drc catchup
set fh [open {out} w]
foreach {{why boxes}} [drc listall why] {{
    foreach b $boxes {{ puts $fh "[string map {{\t {{ }} \n {{ }}}} $why]" }}
}}
close $fh
puts stdout "MDRC_DONE"
quit -noprompt
'''

MAGIC_EXTRACT = r'''
catch {{crashbackups stop}}
drc off
gds read {gds}
load {top}
select top cell
port makeall
cd {dir}
extract no capacitance
extract no coupling
extract no resistance
extract all
ext2spice lvs
ext2spice -o {spice}
puts stdout "EXT_DONE"
quit -noprompt
'''


# Lines Magic prints (mostly on stderr) when it could not read its input, while still exiting with 0 and
# reaching the end of the script. Without this check, a misspelt top cell or a missing GDS reads as clean.
MAGIC_FAILURES = re.compile(r"couldn't be read|Cannot open .* to read|Error parsing|[Nn]o such cell")


def magic_failure(output):
    """The first line of Magic's output that says an input was not read, or None (roadmap VER-7)."""
    for line in output.splitlines():
        if MAGIC_FAILURES.search(line):
            return line.strip()
    return None


def _check_magic(p, what):
    line = magic_failure(p.stdout + "\n" + p.stderr)
    if line:
        raise RuntimeError("%s: Magic reported %r" % (what, line))


def tools():
    """{tool: path or None} for what verification needs."""
    return {t: shutil.which(t) for t in ("klayout", "magic", "netgen")}


def _rc(pdk):
    return os.path.join(PDK_ROOT, pdk, "libs.tech", "magic", pdk + ".magicrc")


def pcell_error_count(gds, top):
    """{"pcell_error": n} when PCells under ``top`` in ``gds`` failed to draw (``core.overlays.pcell_errors``),
    else {}. Both DRC helpers add it, so a layout with a failed PCell is never DRC-clean."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(gds)
    cell = ly.cell(top)
    n = len(overlays.pcell_errors(ly, cell)) if cell is not None else 0
    return {overlays.PCELL_ERROR_RULE: n} if n else {}


def klayout_drc(gds, top, work, pdk="sky130A", timeout=3600, flags=None):
    """{rule: count} from the PDK's KLayout deck, plus ``pcell_error`` for failed PCells. ``flags``: deck switches
    over the defaults (``{"seal": "true"}`` for sky130A's seal ring checks)."""
    work = os.path.abspath(work)
    # the deck, its top-cell variable and its switches from the rule table (sky130A keeps KLAYOUT_FLAGS)
    from klayout_tools import pdk as pdk_rules
    rel, top_var, deck_flags = pdk_rules.get(pdk).drc_deck
    deck = os.path.join(PDK_ROOT, pdk, rel)
    report = os.path.join(work, "klayout.lyrdb")
    if os.path.exists(report):
        os.remove(report)                    # a report left from an earlier run must not read as this run's
    cmd = ["klayout", "-b", "-r", deck, "-rd", "input=" + os.path.abspath(gds), "-rd", "%s=%s" % (top_var, top),
           "-rd", "report=" + report]
    for k, v in dict(KLAYOUT_FLAGS if pdk == "sky130A" else deck_flags, **(flags or {})).items():
        cmd += ["-rd", "%s=%s" % (k, v)]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=work)
    if p.returncode or not os.path.isfile(report):
        raise RuntimeError("KLayout DRC failed (status %d, report %s): %s"
                           % (p.returncode, "written" if os.path.isfile(report) else "not written",
                              (p.stdout + p.stderr)[-500:]))
    import klayout.db  # noqa: F401
    import klayout.rdb as rdb
    r = rdb.ReportDatabase("")
    r.load(report)
    out = collections.Counter()
    for item in r.each_item():
        out[r.category_by_id(item.category_id()).name()] += 1
    out.update(pcell_error_count(gds, top))
    return dict(out)


def magic_drc(gds, top, work, pdk="sky130A", timeout=3600):
    """{rule: count} from Magic's drc(full), plus ``pcell_error`` for failed PCells."""
    work = os.path.abspath(work)
    out = os.path.join(work, "magic_drc.txt")
    if os.path.exists(out):
        os.remove(out)
    tcl = os.path.join(work, "drc.tcl")
    with open(tcl, "w") as f:
        f.write(MAGIC_DRC.format(gds=tcl_word(os.path.abspath(gds)), top=tcl_word(top), out=tcl_word(out)))
    p = subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", _rc(pdk), tcl], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=timeout, cwd=work)
    _check_magic(p, "Magic DRC did not read %s (%s)" % (top, gds))
    if "MDRC_DONE" not in p.stdout:
        raise RuntimeError("Magic DRC did not finish: %s" % p.stdout[-500:])
    rules = collections.Counter()
    with open(out, errors="replace") as f:
        for line in f:
            m = re.search(r"\(([^()]*)\)\s*$", line.strip())
            rules[m.group(1) if m else line.strip()] += 1
    rules.update(pcell_error_count(gds, top))
    return dict(rules)


def _um(value):
    """A length from Magic's netlist in um: sky130 writes ``w=2`` (um, .option scale), gf180 ``w=2u``."""
    v = value.strip().lower()
    try:
        return float(v)
    except ValueError:
        pass
    for suffix, k in (("u", 1.0), ("n", 1e-3)):
        if v.endswith(suffix):
            return float(v[:-1]) * k
    return float(v)


def extract(gds, top, work, pdk="sky130A", timeout=3600):
    """Path of the extracted SPICE netlist and its devices
    [{d, g, s, b, model, w, l}] (lengths in um)."""
    work = os.path.abspath(work)
    tcl = os.path.join(work, "extract.tcl")
    spice = os.path.join(work, top + ".spice")
    if os.path.exists(spice):
        os.remove(spice)                     # a netlist left from an earlier run must not read as this run's
    with open(tcl, "w") as f:
        f.write(MAGIC_EXTRACT.format(gds=tcl_word(os.path.abspath(gds)), top=tcl_word(top), dir=tcl_word(work),
                                     spice=tcl_word(top + ".spice")))
    p = subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", _rc(pdk), tcl], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=timeout, cwd=work)
    _check_magic(p, "Magic extraction did not read %s (%s)" % (top, gds))
    if "EXT_DONE" not in p.stdout or not os.path.isfile(spice):
        raise RuntimeError("Magic extraction failed: %s" % p.stdout[-500:])
    devs = []
    with open(spice) as f:
        text = f.read().replace("\n+", " ")
    for line in text.splitlines():
        t = line.split()
        if t and t[0][0] in "Xx" and len(t) > 5:
            kv = dict(x.split("=", 1) for x in t if "=" in x)
            plain = [x for x in t if "=" not in x]
            if len(plain) < 6 or "fet" not in plain[5]:
                continue                     # resistors, capacitors, subcircuit calls: not a MOS device
            devs.append({"d": plain[1], "g": plain[2], "s": plain[3], "b": plain[4], "model": plain[5],
                         "w": _um(kv.get("w", "nan")), "l": _um(kv.get("l", "nan"))})
    return spice, devs


MAGIC_EXTRACT_C = r'''
catch {{crashbackups stop}}
drc off
gds read {gds}
load {top}
select top cell
port makeall
cd {dir}
extract do capacitance
extract do coupling
extract no resistance
extract all
ext2spice cthresh 0
ext2spice subcircuit top on
ext2spice -o {spice}
puts stdout "EXT_DONE"
quit -noprompt
'''


def extract_c(gds, top, work, pdk="sky130A", timeout=3600):
    """Path of Magic's extraction of ``top`` with the wiring's capacitance to substrate and between nets (no
    resistance), the top cell a subcircuit with the substrate (``VSUBS``) added as its last port, so a testbench
    ties it to ground."""
    work = os.path.abspath(work)
    tcl = os.path.join(work, "extract_c.tcl")
    spice = os.path.join(work, top + "_c.spice")
    if os.path.exists(spice):
        os.remove(spice)
    with open(tcl, "w") as f:
        f.write(MAGIC_EXTRACT_C.format(gds=tcl_word(os.path.abspath(gds)), top=tcl_word(top), dir=tcl_word(work),
                                       spice=tcl_word(top + "_c.spice")))
    p = subprocess.run(["magic", "-dnull", "-noconsole", "-rcfile", _rc(pdk), tcl], stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, timeout=timeout, cwd=work)
    _check_magic(p, "Magic extraction did not read %s (%s)" % (top, gds))
    if "EXT_DONE" not in p.stdout or not os.path.isfile(spice):
        raise RuntimeError("Magic extraction failed: %s" % p.stdout[-500:])
    with open(spice) as f:
        lines = f.read().replace("\n+", " ").splitlines()
    head = ".subckt %s " % top.lower()
    for i, ln in enumerate(lines):
        if ln.lower().startswith(head) and "VSUBS" not in ln.split():
            lines[i] = ln + " VSUBS"
    with open(spice, "w") as f:
        f.write("\n".join(lines) + "\n")
    return spice


def _rotated_copy(gds, top, out):
    """``gds`` turned by 180 degrees (flattened), written to ``out``."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(gds)
    cell = ly.cell(top)
    cell.flatten(True)
    cell.transform(db.Trans(db.Trans.R180))
    ly.write(out)
    return out


def extract_ld(gds, top, work, model, pdk="sky130A"):
    """Extraction of an extended-drain (LDMOS) FET, around a Magic limit.

    Magic (8.3.685, sky130A tech) extracts an extended-drain device only
    when its drift region lies west of a vertical gate or north of a
    horizontal one; turned the other way (drift east or south) the same
    gate comes out as a g5v0d10v5 of twice the length with S on both
    sides. The PDK's own single-finger device does the same when mirrored.
    A waffle has gates facing all four ways, so the cell is extracted as
    drawn and turned by 180 degrees: each gate faces the working way in
    exactly one of them. The devices of ``model`` from both are merged into
    one netlist (net names come from the labels, which turn with the
    shapes). Returns (spice, devices, {"as_drawn": n0, "turned": n1,
    "other": [devices of another model in either]})."""
    spice0, devs0 = extract(gds, top, work, pdk)
    w1 = os.path.join(work, "r180")
    os.makedirs(w1, exist_ok=True)
    spice1, devs1 = extract(_rotated_copy(gds, top, os.path.join(w1, top + ".gds")), top, w1, pdk)
    good0 = [d for d in devs0 if d["model"] == model]
    good1 = [d for d in devs1 if d["model"] == model]
    other = [d for d in devs0 + devs1 if d["model"] != model]
    with open(spice0) as f:
        lines0 = f.read().replace("\n+", " ").splitlines()
    with open(spice1) as f:
        lines1 = f.read().replace("\n+", " ").splitlines()

    def is_dev(ln):
        t = ln.split()
        return bool(t) and t[0][0] in "Xx" and len(t) > 5

    def keep(ln):
        return [x for x in ln.split() if "=" not in x][5] == model
    out = []
    for ln in lines0:
        if is_dev(ln) and not keep(ln):
            continue
        if ln.strip().lower().startswith(".ends"):
            out += ["XR" + l1.split(None, 1)[0][1:] + " " + l1.split(None, 1)[1]
                    for l1 in lines1 if is_dev(l1) and keep(l1)]
        out.append(ln)
    merged = os.path.join(work, top + "_merged.spice")
    with open(merged, "w") as f:
        f.write("\n".join(out) + "\n")
    return merged, good0 + good1, {"as_drawn": len(good0), "turned": len(good1), "other": other}


# The PDKs' own KLayout LVS decks, run directly (their run_lvs.py wrappers
# need docopt and pass the same -rd variables). Settings each deck needs for
# a schematic written the way xschem writes it (docs/guide/lvs.md):
#   sky130A: xschem keeps the X prefix of the device subcircuits, which the
#     deck turns into devices only with convert_subckts=true; W and L come
#     without units (the models set .option scale=1e-6). Diodes come as
#     area=1e12 perim=4e6 (1e-12 um2, 1e-6 um: Magic's units) where the deck
#     reads only A and P, unscaled, in um2 and um, and MOM capacitors (cap_vpp)
#     only as C elements, not X: the copy translates both.
#   gf180mcuD: xschem's lvs_format writes M elements with units (W=1u), and
#     bipolar transistors as subcircuits (XQ1) where the deck reads only Q
#     elements: the copy drops the X. MIM capacitors come as subcircuits too
#     (XC1 P M cap_mim_2f0fF c_width=5e-6 c_length=5e-6 m=1), which the deck
#     drops without a word: the copy writes them as C elements with W, L and M,
#     from which the deck's reader computes the plate area and perimeter its
#     MIM class compares. The deck has no
#     variant switch (only the DRC deck has): gf180mcuD's stack (5 metals, 11K
#     top, MIM option B between metal4 and metal5) is given as metal_level,
#     metal_top and mim_option, or it extracts MIM against metal5 of a 6LM stack.
#     It finds a MIM only where the mim_l_mk marker (117/10) touches its plate;
#     Magic's cell has none, so the GDS is compared through a copy with the
#     marker drawn over each plate (_gf180_mim_marker).
# Both: schematic_simplify=true, or the deck combines parallel devices on
# the layout side only. gf180mcuD also needs combine=true, or a multi-finger
# device stays one device per finger on the layout side.
KLAYOUT_LVS = {
    "sky130A": {"deck": ("libs.tech", "klayout", "lvs", "sky130.lvs"), "top": "top_cell",
                "flags": {"convert_subckts": "true", "schematic_simplify": "true"}, "scale": "1e-6"},
    "gf180mcuD": {"deck": ("libs.tech", "klayout", "tech", "lvs", "gf180mcu.lvs"), "top": "topcell",
                  "flags": {"variant": "D", "metal_level": "5LM", "metal_top": "11K", "mim_option": "B",
                            "schematic_simplify": "true", "combine": "true"}, "scale": None},
}


def _with_stdcells(text, pdk):
    """The schematic with the standard cells it uses defined (SCH-4, ``pdk.stdcells.with_definitions``)."""
    from klayout_tools.pdk import stdcells
    return stdcells.with_definitions(text, pdk)


def _for_deck(text, pdk):
    """The schematic as the PDK's KLayout deck reads it (see KLAYOUT_LVS)."""
    if pdk == "sky130A":
        return _sky130_element_letters(_diode_params(text))
    if pdk == "gf180mcuD":
        # xschem writes the bipolar transistors as subcircuits (XQ1 C B E S npn_...); the deck builds them only
        # from Q elements
        text = re.sub(r"^[xX](?=[qQ]\S*\s.*\s(?:npn|pnp)_\S+)", "", text, flags=re.M)
        # and the standard cells' SPICE writes its transistors as subcircuits (X_i_0_0 D G S B nfet_05v0 ...); the
        # deck builds MOS devices only from M elements. Only in the definitions signoff appended
        # (pdk.stdcells.with_definitions), not in the schematic's own lines.
        from klayout_tools.pdk import stdcells
        head, mark, cells = text.partition(stdcells.MARK)
        if mark:
            text = head + mark + re.sub(r"^[xX](?=\S*(?:\s+\S+){4}\s+[np]fet_\S+(?:\s|$))", "M", cells, flags=re.M)
        return _gf180_mim(_poly_resistors(text, pdk))
    return text


def _gf180_mim(text):
    """xschem's ``XC1 P M cap_mim_2f0fF c_width=5e-6 c_length=5e-6 m=2`` as the gf180mcuD deck reads a MIM
    capacitor: ``CC1 P M cap_mim_2f0fF W=5e-06 L=5e-06 M=2``, a C element whose plate area and perimeter the
    deck's reader computes from W, L (metres) and M. Sizes may have a suffix (``17.6u``), which ngspice reads too."""
    from klayout_tools.schematic.netlist import si

    def fix(m):
        name, nets, model, params = m.groups()
        p = {k.lower(): v for k, v in re.findall(r"\b(\w+)\s*=\s*(\S+)", params)}
        try:
            w, l, n = (si(v) for v in (p["c_width"], p["c_length"], p.get("m", "1")))
        except (KeyError, ValueError):
            return m.group(0)
        return "C%s %s %s W=%.12g L=%.12g M=%.12g" % (name, nets, model, w, l, n)
    return re.sub(r"^[xX](\S+)\s+(\S+\s+\S+)\s+(cap_mim_\w+)\s+(.*)$", fix, text, flags=re.M | re.I)


GF180_FUSETOP, GF180_MIM_L_MK = (75, 0), (117, 10)


def _gf180_mim_marker(gds, work):
    """``gds``, or a copy in ``work`` with gf180mcuD's MIM length marker (117/10) drawn over each MIM plate
    (fusetop, 75/0) of a cell that has plates but no marker (Magic's cap_mim cells), so the LVS deck finds the
    capacitors. The marker is a marker layer only: DRC and the GDS for tapeout are unchanged."""
    import klayout.db as db
    ly = db.Layout()
    ly.read(gds)
    plate = ly.find_layer(*GF180_FUSETOP)
    if plate is None:
        return gds
    mark = ly.layer(*GF180_MIM_L_MK)
    changed = False
    for cell in ly.each_cell():
        if not cell.shapes(plate).is_empty() and cell.shapes(mark).is_empty():
            cell.shapes(mark).insert(cell.shapes(plate))
            changed = True
    if not changed:
        return gds
    out = os.path.join(work, "mim_marked_" + os.path.basename(gds))
    ly.write(out)
    return out


def _poly_resistors(text, pdk):
    """xschem's ``XR1 P M B ppolyf_u_1k r_width=1e-6 r_length=20e-6`` as the KLayout deck extracts the resistor:
    ``RXR1 P M B <ohm> ppolyf_u_1k L=20u W=1u``, the value from the rule table's sheet resistance (``RESISTORS``).
    Copies (``m=2``) are ``PAR=2``, which the deck's reader knows."""
    from klayout_tools import pdk as pdk_rules
    rs = {k.lower(): v for k, v in pdk_rules.get(pdk).resistors.items()}
    if not rs:
        return text

    def fix(m):
        name, nets, model, params = m.groups()
        p = {k.lower(): v for k, v in re.findall(r"\b(\w+)\s*=\s*(\S+)", params)}
        try:
            w, l, copies = float(p["r_width"]), float(p["r_length"]), float(p.get("m", 1))
        except (KeyError, ValueError):
            return m.group(0)
        out = "R%s %s %.12g %s L=%.12gu W=%.12gu" % (name, nets, rs[model.lower()] * l / w, model, l * 1e6, w * 1e6)
        return out + (" PAR=%g" % copies if copies != 1 else "")
    models = "|".join(re.escape(k) for k in sorted(rs))
    return re.sub(r"^[xX](\S+)\s+(\S+\s+\S+\s+\S+)\s+(%s)\s+(.*)$" % models, fix, text, flags=re.M | re.I)


def _diode_params(text):
    """xschem's sky130A lines rewritten as the KLayout deck reads them: diodes' ``area=``/``perim=`` in Magic's units
    (1e-12 um2, 1e-6 um) as ``A=`` in um2 and ``P=`` in um; MOM capacitors (``XC1 ... sky130_fd_pr__cap_vpp_*``)
    without the X, as the deck builds them only from C elements."""
    def fix(m):
        line = m.group(0)
        if "cap_vpp" in line.lower():                       # the deck reads MOM capacitors only as C elements
            return line[1:] if line[1:2].upper() == "C" else "C" + line[1:]
        if "diode" not in line.lower():
            return line
        line = re.sub(r"\barea\s*=\s*(\S+)", lambda a: "A=%.12g" % (float(a.group(1)) * 1e-12), line, flags=re.I)
        return re.sub(r"\bperim\s*=\s*(\S+)", lambda a: "P=%.12g" % (float(a.group(1)) * 1e-6), line, flags=re.I)
    return re.sub(r"^[xX]\S*\s.*$", fix, text, flags=re.M)


# The sky130A deck turns a device subcircuit line into the element its instance name starts with (``XM1`` -> M
# element ``1``), so a transistor named ``CP1`` (``XCP1``) would be read as a capacitor. The letter each device
# class needs, by its model; capacitors are rewritten as C elements elsewhere (_diode_params, _sky130_mim_for_deck).
_SKY130_LETTERS = (
    (re.compile(r"sky130_fd_pr__(?:special_|esd_)?[np]fet_", re.I), "M"),
    (re.compile(r"sky130_fd_pr__res_", re.I), "R"),
    (re.compile(r"sky130_fd_pr__diode_", re.I), "D"),
    (re.compile(r"sky130_fd_pr__(?:npn|pnp)_", re.I), "Q"),
)


def _sky130_element_letters(text):
    """Each sky130 device line's instance name made to start with its element letter after the ``X``
    (``XCP1 ... sky130_fd_pr__pfet_01v8`` -> ``XMCP1``), as the deck picks the element from that letter. Names
    are not compared, so only the letter matters."""
    def fix(m):
        line = m.group(0)
        words = line.split()
        models = [w for w in words[1:] if "=" not in w]
        if not models:
            return line
        model = models[-1]
        for pattern, letter in _SKY130_LETTERS:
            if pattern.match(model):
                name = words[0]
                if name[1:2].upper() == letter or name[1:2].isdigit() and letter == "M":
                    return line
                return name[0] + letter + line[1:]
        return line
    return re.sub(r"^[xX]\S*[ \t][^\n]*$", fix, text, flags=re.M)


def _sky130_mim_for_deck(text):
    """Give the deck's MIM and varactor classes the plate (gate) area and perimeter from xschem."""
    models = {"sky130_fd_pr__cap_mim_m3_1": "sky130_fd_pr__model__cap_mim",
              "sky130_fd_pr__cap_mim_m3_2": "sky130_fd_pr__model__cap_mim_m4"}
    pattern = r"^x(\S+[ \t]+\S+[ \t]+\S+)[ \t]+(" + "|".join(models) + r")[ \t]+([^\n]+)"
    classes = set()

    def convert(match):
        element, model, parameters = match.groups()
        params = dict(re.findall(r"\b(\w+)\s*=\s*(\S+)", parameters.lower()))
        try:
            width, length = _um(params["w"]), _um(params["l"])
            count = float(params.get("m", "1"))
        except (KeyError, ValueError):
            return match.group(0)
        target = models[model.lower()]
        classes.add(target.upper())
        return f"C{element} {target} A={count * width * length:.12g} P={2 * count * (width + length):.12g}"

    text = re.sub(pattern, convert, text, flags=re.I | re.M)

    # varactors: the deck compares their gate area and perimeter too; xschem gives W, L and m
    def varactor(match):
        head, model, parameters = match.groups()
        params = dict(re.findall(r"\b(\w+)\s*=\s*(\S+)", parameters.lower()))
        try:
            width, length = _um(params["w"]), _um(params["l"])
            count = float(params.get("m", "1"))
        except (KeyError, ValueError):
            return match.group(0)
        classes.add(model.upper())
        # a C element, as the deck reads MIM capacitors: as a subcircuit line it is never matched
        return f"C{head} {model} A={count * width * length:.12g} P={2 * count * (width + length):.12g}"

    text = re.sub(r"^x(\S+(?:[ \t]+\S+){3})[ \t]+(sky130_fd_pr__cap_var_[lh]vt)[ \t]+([^\n]+)", varactor, text,
                  flags=re.I | re.M)
    return text, sorted(classes)


def _sky130_lvs_deck(deck, work, top, blackboxes, mim_classes):
    if any(re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) is None or name.lower() == top.lower()
           for name in blackboxes):
        raise ValueError("Expected macro circuit names other than the top circuit")
    with open(deck) as f:
        script = f.read()
    anchor = "\nalign\n"
    if script.count(anchor) != 1:
        raise RuntimeError("Couldn't locate the sky130A deck's LVS alignment step")
    additions = []
    for name in mim_classes:
        additions.extend((f'cap = schematic.device_class_by_name("{name}")',
                          'cap.enable_parameter("C", false)', 'cap.enable_parameter("A", true)',
                          'cap.enable_parameter("P", true)'))
    for name in blackboxes:
        additions.extend((f'netlist.blank_circuit("{name}")', f'schematic.blank_circuit("{name.upper()}")'))
    deck = os.path.abspath(os.path.join(work, "sky130_compare.lvs"))
    with open(deck, "w") as f:
        f.write(script.replace(anchor, "\n" + "\n".join(additions) + "\n" + anchor + DROP_DUMMIES))
    return deck


# Dummy transistors (source, gate and drain on one net: off, only load on that net), such as a CC_ARRAY's
# dummy units, and resistors with both ends on one net (a RES_STRING's dummies) are left out of both netlists before they are compared, as Calibre's shorted-device filter does:
# a schematic doesn't draw a matched array's dummies.
DROP_DUMMIES = """
[netlist, schematic].each do |nl|
  nl.each_circuit do |c|
    c.each_device.to_a.each do |d|
      dc = d.device_class
      names = dc.terminal_definitions.collect { |t| t.name }
      ends = [["S", "G", "D"], ["A", "B"]].find { |t| (t - names).empty? }
      next unless ends && (ends.size == 3 || dc.is_a?(RBA::DeviceClassResistor))
      nets = ends.collect { |t| d.net_for_terminal(dc.terminal_id(t)) }
      next if nets.any? { |n| n.nil? }
      c.remove_device(d) if nets.collect { |n| n.expanded_name }.uniq.size == 1
    end
  end
end
"""


def _gf180_lvs_deck(deck, work):
    """A copy of the gf180mcuD deck that leaves the dummy transistors out (``DROP_DUMMIES``), its rule files still the
    PDK's."""
    folder = os.path.dirname(os.path.abspath(deck))
    with open(deck) as f:
        script = f.read()
    anchor = "\nalign\n"
    if script.count(anchor) != 1:
        raise RuntimeError("Couldn't locate the gf180mcuD deck's LVS alignment step")
    script = script.replace(anchor, "\n" + anchor + DROP_DUMMIES)
    script = re.sub(r"(?m)^(# %include )(rule_decks/)", lambda m: "%s%s/%s" % (m[1], folder, m[2]), script)
    script = script.replace("File.dirname(__FILE__)", "'%s'" % folder)
    out = os.path.abspath(os.path.join(work, "gf180mcu_compare.lvs"))
    with open(out, "w") as f:
        f.write(script)
    return out


def klayout_lvs(gds, top, schematic, work, pdk="sky130A", substrate=None, timeout=3600, *, blackboxes=()):
    """(matched, info) of the PDK's KLayout LVS deck: ``gds``/``top`` against
    the SPICE file ``schematic`` (a .subckt named like ``top``).

    ``substrate`` names the substrate net (``lvs_sub``) when the schematic
    connects bulks to a net that is not a pin, e.g. Magic's ``VSUBS``. On
    sky130A, a schematic without ``.option scale`` gets ``scale=1e-6``
    prepended in a copy; the copy also has the device lines the deck reads
    differently from xschem rewritten (``_for_deck``). ``info``: ``report`` (.lvsdb), ``extracted``
    (netlist), ``circuits`` ({layout circuit: status}) and ``log``.
    On sky130A, ``blackboxes`` names already verified macros to compare by
    interface. The deck still extracts the full layout before blanking them.
    """
    job = klayout_lvs_job(gds, top, schematic, work, pdk, substrate, blackboxes=blackboxes)
    p = subprocess.run(job["cmd"], capture_output=True, text=True, timeout=timeout, cwd=job["cwd"])
    log = p.stdout + p.stderr
    if not os.path.isfile(job["report"]):
        raise RuntimeError("KLayout LVS wrote no report (status %d): %s" % (p.returncode, log[-800:]))
    matched, circuits, _ = klayout_lvs_read(job["report"], top, blackboxes)
    return matched, {"report": job["report"], "extracted": job["extracted"], "circuits": circuits, "log": log}


def klayout_lvs_job(gds, top, schematic, work, pdk="sky130A", substrate=None, *, blackboxes=()):
    """What ``klayout_lvs`` runs, without running it (a GUI starts ``cmd`` in the background):
    {"cmd": [argv], "cwd", "report" (.lvsdb), "extracted"}. Writes the deck-ready schematic copy."""
    cfg = KLAYOUT_LVS[pdk]
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    sch = os.path.abspath(schematic)
    with open(sch) as f:
        text = f.read()
    fixed = _for_deck(_with_stdcells(text, pdk), pdk)
    mim_classes = []
    if pdk == "sky130A":
        fixed, mim_classes = _sky130_mim_for_deck(fixed)
    if cfg["scale"] and not re.search(r"^\s*\.options?\s+.*\bscale\s*=", text, re.I | re.M):
        fixed = ".option scale=%s\n%s" % (cfg["scale"], fixed)
    if fixed != text:
        sch = os.path.join(work, "schematic_scaled.spice")
        with open(sch, "w") as f:
            f.write(fixed)
    report = os.path.join(work, top + ".lvsdb")
    extracted = os.path.join(work, top + "_extracted.cir")
    for p in (report, extracted):
        if os.path.exists(p):
            os.remove(p)
    if pdk == "gf180mcuD":
        gds = _gf180_mim_marker(os.path.abspath(gds), work)
    rd = {"input": os.path.abspath(gds), cfg["top"]: top, "report": report, "schematic": sch,
          "target_netlist": extracted, "run_mode": "deep"}
    rd.update(cfg["flags"])
    if pdk == "sky130A" and deck_threads():
        rd["thr"] = str(deck_threads())       # the sky130A deck uses every core unless told
    if substrate:
        rd["lvs_sub"] = substrate
    deck = os.path.join(PDK_ROOT, pdk, *cfg["deck"])
    if blackboxes and pdk != "sky130A":
        raise ValueError("Black-box KLayout LVS is supported on sky130A")
    if pdk == "sky130A":
        deck = _sky130_lvs_deck(deck, work, top, blackboxes, mim_classes)
    elif pdk == "gf180mcuD":
        deck = _gf180_lvs_deck(deck, work)
    cmd = ["klayout", "-b", "-r", deck]
    for k, v in rd.items():
        cmd += ["-rd", "%s=%s" % (k, v)]
    return {"cmd": cmd, "cwd": work, "report": report, "extracted": extracted}


def klayout_lvs_read(report, top, blackboxes=()):
    """(matched, {layout circuit: status}, LayoutVsSchematic) of a KLayout LVS report (.lvsdb). Not matched when a
    port of the schematic has no pin of its name in the layout (``verify.lvs.open_ports``), as in netgen."""
    import klayout.db as db
    from klayout_tools.verify import lvs as lvs_report
    lvs = db.LayoutVsSchematic()
    lvs.read(report)
    circuits = {}
    for cp in lvs.xref().each_circuit_pair():
        a, b = cp.first(), cp.second()
        circuits[(a or b).name] = str(cp.status())
    good = {"Match", "MatchWithWarning", "Skipped"}
    matched = bool(circuits) and all(s.split(".")[-1] in good for s in circuits.values())
    matched = matched and not lvs_report.open_ports(lvs, top)
    if blackboxes:
        matched = matched and circuits.get(top) in {"Match", "MatchWithWarning"}
    for name in blackboxes:
        circuit = lvs.netlist().circuit_by_name(name)
        pins = list(lvs.xref().each_pin_pair(circuit)) if circuit else []
        matched = matched and circuits.get(name) == "Match" and bool(pins) and all(
            pair.first() and pair.second() and pair.first().name().lower() == pair.second().name().lower()
            for pair in pins
        )
    return matched, circuits, lvs


def _blank_spice_subckts(text, names):
    """Remove the selected circuit bodies, preserving their extracted pin order."""
    names = {name.lower() for name in names}
    found = set()
    out = []
    body = False
    for line in re.sub(r"\n[ \t]*\+", " ", text).splitlines(keepends=True):
        tokens = line.lower().split()
        directive = tokens[0] if tokens else ""
        if directive == ".subckt" and tokens[1] in names:
            found.add(tokens[1])
            out.append(line)
            body = True
        elif directive == ".ends":
            out.append(line)
            body = False
        elif not body:
            out.append(line)
    if found != names:
        raise ValueError(f"Missing black-box circuits: {', '.join(sorted(names - found))}")
    return "".join(out)


def netgen_matched(text):
    """True when netgen's report says the circuits match: its final result is "Circuits match uniquely." and it
    found no property errors. With W or L differing netgen still prints that final result, followed by "Property
    errors were found."; when the differing device sits in a subcell, the "Property errors were found." line can be
    missing, and only the list "The following cells had property errors:" names the subcell."""
    return (re.search(r"^Final result:\s+Circuits match uniquely\.", text, flags=re.M) is not None
            and "Property errors were found" not in text
            and "had property errors" not in text)


def _without_dummies(path, work, name):
    """``path``, or a copy in ``work`` without its off transistors when it has some."""
    from klayout_tools.verify import dummies
    with open(path) as f:
        text, dropped = dummies.drop(f.read())
    if not dropped:
        return path
    out = os.path.join(work, name + "_no_dummies.spice")
    with open(out, "w") as f:
        f.write(text)
    return out


# Magic extracts the photodiode's ID layer (nothing else) as this model; xschem names the device
_PHOTODIODE = re.compile(r"^D(\S*[ \t]+\S+[ \t]+\S+)[ \t]+sky130_fd_pr__model__parasitic__diode_ps2dn\b.*$", re.I | re.M)
_PHOTODIODE_CALL = re.compile(r"^(X\S*)([ \t]+\S+[ \t]+\S+[ \t]+sky130_fd_pr__photodiode)\b(.*)$", re.I | re.M)


def _photodiodes(text):
    """``text`` with sky130A's photodiodes as xschem writes them, without area and perimeter: the device has one size,
    3 x 3 um, whatever the symbol's defaults say. The KLayout deck leaves them out of its comparison too. ``m`` copies
    are written out, since netgen's setup does not join parallel photodiodes."""
    def call(match):
        m = re.search(r"\bm\s*=\s*(\d+)", match[3], re.I)
        names = [match[1]] if m is None else ["%s_%d" % (match[1], k + 1) for k in range(int(m[1]))]
        return "\n".join(n + match[2] for n in names)
    return _PHOTODIODE_CALL.sub(call, _PHOTODIODE.sub(r"XD\1 sky130_fd_pr__photodiode", text))


def _netgen_input(path, work, name, pdk):
    """``path``, or a copy in ``work`` where it holds photodiodes to rename or off transistors to leave out."""
    if pdk == "sky130A":
        with open(path) as f:
            text = f.read()
        fixed = _photodiodes(text)
        if fixed != text:
            path = os.path.join(work, name + "_photodiodes.spice")
            with open(path, "w") as f:
                f.write(fixed)
    return _without_dummies(path, work, name)


def netgen_compare(gds, top, schematic, work, pdk="sky130A", timeout=3600, *, blackboxes=()):
    """Extract the GDS with Magic and compare its top circuit to the schematic. Off transistors (a matched array's
    dummies) are left out of both netlists first, as the KLayout decks do (``verify.dummies``)."""
    if any(name.lower() == top.lower() for name in blackboxes):
        raise ValueError("Expected macro circuit names other than the top circuit")
    work = os.path.abspath(work)
    os.makedirs(work, exist_ok=True)
    schematic = os.path.abspath(schematic)
    with open(schematic) as f:
        text = f.read()
    full = _with_stdcells(text, pdk)
    if full != text:
        schematic = os.path.join(work, "schematic_stdcells.spice")
        with open(schematic, "w") as f:
            f.write(full)
    extracted, _ = extract(gds, top, work, pdk=pdk, timeout=timeout)
    options = []
    if blackboxes:
        for path, name in ((extracted, "layout"), (schematic, "schematic")):
            with open(path) as f:
                blank = _blank_spice_subckts(f.read(), blackboxes)
            output = os.path.join(work, name + "_blackbox.spice")
            with open(output, "w") as f:
                f.write(blank)
        extracted = os.path.join(work, "layout_blackbox.spice")
        schematic = os.path.join(work, "schematic_blackbox.spice")
        options.append("-blackbox")
    extracted, schematic = (_netgen_input(path, work, name, pdk)
                            for path, name in ((extracted, "layout"), (schematic, "schematic")))
    setup = os.path.join(PDK_ROOT, pdk, "libs.tech", "netgen", f"{pdk}_setup.tcl")
    report = os.path.join(work, "netgen.log")
    if os.path.exists(report):
        os.remove(report)
    cmd = ["netgen", "-batch", "lvs", f"{extracted} {top}", f"{schematic} {top}", setup, report, *options]
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout)
    if proc.returncode or not os.path.isfile(report):
        raise RuntimeError(f"netgen wrote no successful report: {(proc.stdout + proc.stderr)[-800:]}")
    with open(report) as f:
        matched = netgen_matched(f.read())
    return matched, report


def netgen_lvs(spice, top, model, w_total, l, work, pdk="sky130A", timeout=3600, body="B"):
    """(matched, text) of netgen against one device of W = w_total, its body
    on ``body`` (B, its own pin, or S with taps in the source squares)."""
    sch = os.path.join(work, "reference.spice")
    pins = "S D G" if body == "S" else "S D G %s" % body
    with open(sch, "w") as f:
        # sky130A's netgen setup reads bare numbers as um; gf180mcuD's takes metres unless told "u"
        u = "" if pdk == "sky130A" else "u"
        f.write(".subckt %s %s\nXM1 D G S %s %s w=%g%s l=%g%s\n.ends\n" % (top, pins, body, model, w_total, u, l, u))
    rep = os.path.join(work, "lvs.out")
    if os.path.exists(rep):
        os.remove(rep)
    setup = os.path.join(PDK_ROOT, pdk, "libs.tech", "netgen", pdk + "_setup.tcl")
    p = subprocess.run(["netgen", "-batch", "lvs", "%s %s" % (spice, top), "%s %s" % (sch, top), setup, rep],
                       capture_output=True, text=True, timeout=timeout, cwd=work)
    text = p.stdout
    if os.path.isfile(rep):
        with open(rep) as f:
            text = f.read() + text
    return netgen_matched(text), text


def verify(gds, report, top="HW_FET", pdk="sky130A", lvs=True, work=None):
    """Run everything on ``gds`` (drawn with ``report``, a Waffle report).
    Returns {"klayout": {...}, "magic": {...}, "devices": ..., "lvs": bool,
    "problems": [...]}."""
    own = work is None
    work = work or tempfile.mkdtemp(prefix="hw_verify_")
    try:
        res = {"klayout": klayout_drc(gds, top, work, pdk), "magic": magic_drc(gds, top, work, pdk)}
        probs = []
        if res["klayout"]:
            probs.append("KLayout DRC: %s" % res["klayout"])
        if res["magic"]:
            probs.append("Magic DRC: %s" % res["magic"])
        if lvs:
            if report.get("ld"):
                spice, devs, how = extract_ld(gds, top, work, report["model"], pdk)
                res["ld_extraction"] = {k: (len(v) if k == "other" else v) for k, v in how.items()}
                # every gate must extract right in exactly one orientation
                if len(how["other"]) != report["n_gates"]:
                    probs.append("orientation split: %d + %d right, %d other (expected %d other)"
                                 % (how["as_drawn"], how["turned"], len(how["other"]), report["n_gates"]))
            else:
                spice, devs = extract(gds, top, work, pdk)
            res["devices"] = len(devs)
            models = {d["model"] for d in devs}
            if len(devs) != report["n_gates"]:
                probs.append("extracted %d devices, drew %d gates" % (len(devs), report["n_gates"]))
            if models != {report["model"]}:
                probs.append("models %s, expected %s" % (sorted(models), report["model"]))
            if any(abs(d["l"] - report["L_um"]) > 0.0051 for d in devs):
                probs.append("a device's L differs from %.3f" % report["L_um"])
            if any(d["s"] == d["d"] for d in devs):
                probs.append("a device has S and D on one net")
            if any(d["g"] != "G" for d in devs):
                probs.append("a gate is not on G")
            body = report.get("body")
            joined = report.get("sd_joined", report.get("bus", "L_buses") == "L_buses")
            if body and joined and any(d["b"] != body for d in devs):
                probs.append("a device's body is not on %s: %s" % (body, sorted({d["b"] for d in devs})))
            w_sum = sum(d["w"] for d in devs)
            res["W_extracted_um"] = round(w_sum, 4)
            if abs(w_sum - report["W_total_um"]) > 0.001 * max(1, report["n_gates"]):
                probs.append("extracted W %.3f, drew %.3f" % (w_sum, report["W_total_um"]))
            if joined:
                ok, text = netgen_lvs(spice, top, report["model"], report["W_total_um"], report["L_um"], work, pdk,
                                      body=report.get("body") or "B")
                res["lvs"] = ok
                if not ok:
                    final = [ln.strip() for ln in text.splitlines() if "Final result" in ln or "match" in ln]
                    probs.append("netgen: %s" % (" | ".join(final[-3:]) or "no result"))
            else:
                res["lvs"] = None      # stripes are separate nets until the top level joins them
        res["problems"] = probs
        return res
    finally:
        if own:
            shutil.rmtree(work, ignore_errors=True)
