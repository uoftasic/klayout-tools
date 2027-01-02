"""An xschem schematic (``.sch``) as the LVS netlist sdl reads, by running
xschem in batch the way designs/build.py does:

    xschem --rcfile $PDK_ROOT/<pdk>/libs.tech/xschem/xschemrc -q -x -r -n -o <out>
           --tcl "set lvs_netlist 1; set top_is_subckt 1; set lvs_ignore 1; append XSCHEM_LIBRARY_PATH :<sch dir>" <sch>

run from the schematic's folder, whose own symbols (your blocks) are found
through the library path. The netlist goes to ``out_dir``, never next to the
schematic.
"""

import os
import re
import shutil
import subprocess

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
TIMEOUT = 60
_BUS_RE = re.compile(r"^(.*)\[(\d+):(\d+)\](.*)$")
_ANNOTATION_SYMS = {
    "lab_pin.sym", "ipin.sym", "opin.sym", "iopin.sym",
    "title.sym", "code.sym", "code_shown.sym", "param.sym",
}
_POSITION_COMMAND = r'''
for {set i 0} {$i < [xschem get instances]} {incr i} {
    lassign [xschem instance_coord $i] name symbol x y
    if {$name eq ""} {continue}
    set prefix [xschem getprop instance $i spiceprefix]
    lassign [xschem expandlabel $name] expanded
    foreach bit [split $expanded ,] {
        puts [join [list KT_POSITION $bit $prefix $x $y] "\t"]
    }
}
puts KT_POSITION_DONE
'''


class XschemError(RuntimeError):
    pass


def is_schematic(path):
    return str(path).lower().endswith(".sch")


def xschemrc(pdk):
    return os.path.join(os.environ.get("PDK_ROOT", PDK_ROOT), pdk, "libs.tech", "xschem", "xschemrc")


def _read_braced(text, pos):
    """Read a ``{...}`` block starting at ``text[pos] == '{'`` (handling escapes and nested braces)."""
    depth = 1
    i = pos + 1
    out = []
    n = len(text)
    while i < n and depth > 0:
        ch = text[i]
        if ch == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                i += 1
                break
        out.append(ch)
        i += 1
    return "".join(out), i


def _read_token(text, pos):
    """Read a braced ``{...}`` or whitespace-delimited token starting at ``pos``."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return "", pos
    if text[pos] == "{":
        return _read_braced(text, pos)
    start = pos
    while pos < n and not text[pos].isspace():
        pos += 1
    return text[start:pos], pos


def _parse_attrs(attr_text):
    """Parse xschem ``key=value`` attributes inside ``{...}``."""
    attrs = {}
    i, n = 0, len(attr_text)
    while i < n:
        while i < n and attr_text[i].isspace():
            i += 1
        if i >= n:
            break
        k_start = i
        while i < n and not attr_text[i].isspace() and attr_text[i] != "=":
            i += 1
        key = attr_text[k_start:i]
        if i >= n or attr_text[i] != "=":
            continue
        i += 1
        if i < n and attr_text[i] == "{":
            val, i = _read_braced(attr_text, i)
        elif i < n and attr_text[i] in ('"', "'"):
            q = attr_text[i]
            i += 1
            buf = []
            while i < n:
                ch = attr_text[i]
                if ch == "\\" and i + 1 < n:
                    buf.append(attr_text[i + 1])
                    i += 2
                    continue
                if ch == q:
                    i += 1
                    break
                buf.append(ch)
                i += 1
            val = "".join(buf)
        else:
            v_start = i
            while i < n and not attr_text[i].isspace():
                i += 1
            val = attr_text[v_start:i]
        attrs[key] = val
    return attrs


def _parse_sch_instances(path, raw=False):
    """Yield ``(symbol, x, y, rot, flip, attrs)`` for every ``C`` instance record in ``path`` (``raw``: the
    attribute text itself in place of ``attrs``)."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    out = []
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        line_start = i
        # Scan one logical statement (advancing across any multiline {...} blocks).
        tokens = []
        cmd = None
        while i < n and text[i] not in "\r\n":
            ch = text[i]
            if ch in " \t":
                i += 1
                continue
            if ch == "{":
                val, i = _read_braced(text, i)
                tokens.append(val)
                continue
            start = i
            while i < n and not text[i].isspace() and text[i] != "{":
                i += 1
            tok = text[start:i]
            if cmd is None:
                cmd = tok
            else:
                tokens.append(tok)
        if cmd == "C" and len(tokens) >= 5:
            symbol = tokens[0]
            try:
                x = float(tokens[1])
                y = float(tokens[2])
                rot = int(float(tokens[3])) % 4
                flip = 1 if int(float(tokens[4])) else 0
            except ValueError:
                continue
            text_ = tokens[5] if len(tokens) > 5 else ""
            attrs = text_ if raw else _parse_attrs(text_)
            out.append((symbol, x, y, rot, flip, attrs))
        elif i == line_start:
            i += 1
    return out


def _read_sym_meta(sym_path):
    """Return ``K`` attributes (``type``, ``schematic``, ``spiceprefix`` from template) of a ``.sym`` file."""
    with open(sym_path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    i, n = 0, len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i >= n:
            break
        if text[i] == "K":
            i += 1
            while i < n and text[i] in " \t":
                i += 1
            if i < n and text[i] == "{":
                content, _ = _read_braced(text, i)
                meta = _parse_attrs(content)
                if "template" in meta and "spiceprefix" not in meta:
                    tmpl = _parse_attrs(meta["template"])
                    if "spiceprefix" in tmpl:
                        meta["spiceprefix"] = tmpl["spiceprefix"]
                return meta
        while i < n and text[i] not in "\r\n":
            if text[i] == "{":
                _, i = _read_braced(text, i)
            else:
                i += 1
    return {}


def _expand_label(name):
    """Expand simple xschem bus/list labels (``A,B``, ``M[3:0]``) into individual instance names."""
    out = []
    for part in (p.strip() for p in name.split(",") if p.strip()):
        m = _BUS_RE.match(part)
        if m:
            head, a, b, tail = m.group(1), int(m.group(2)), int(m.group(3)), m.group(4)
            step = -1 if a >= b else 1
            for idx in range(a, b + step, step):
                out.append(f"{head}[{idx}]{tail}")
        else:
            out.append(part)
    return out


def _rot_flip_mat(rot, flip):
    """2x2 linear matrix in xschem screen coordinates (y downward): flip X first, then rotate CW ``rot*90``."""
    m = ((-1 if flip else 1, 0), (0, 1))
    for _ in range(rot % 4):
        m = ((-m[1][0], -m[1][1]), (m[0][0], m[0][1]))
    return m


def _mat_mul(a, b):
    return (
        (a[0][0] * b[0][0] + a[0][1] * b[1][0], a[0][0] * b[0][1] + a[0][1] * b[1][1]),
        (a[1][0] * b[0][0] + a[1][1] * b[1][0], a[1][0] * b[0][1] + a[1][1] * b[1][1]),
    )


_MAT_TO_RF = {_rot_flip_mat(r, f): (r, f) for r in range(4) for f in (0, 1)}


def _resolve_symbol(symbol, attrs, sch_dir, search_dirs):
    """Return ``(sub_sch_or_None, sym_meta)`` for an xschem symbol reference."""
    dirs = [sch_dir, *[d for d in search_dirs if d and d != sch_dir]]
    sym_path = None
    if os.path.isabs(symbol):
        if os.path.isfile(symbol):
            sym_path = symbol
    else:
        for base in dirs:
            cand = os.path.join(base, symbol)
            if os.path.isfile(cand):
                sym_path = cand
                break
    meta = _read_sym_meta(sym_path) if sym_path else {}
    sym_type = meta.get("type", "").lower()
    if sym_type in ("label", "ipin", "opin", "iopin", "primitive"):
        return None, meta
    explicit = attrs.get("schematic") or meta.get("schematic")
    if explicit:
        for base in ([os.path.dirname(sym_path)] if sym_path else []) + dirs:
            cand = explicit if os.path.isabs(explicit) else os.path.join(base, explicit)
            if os.path.isfile(cand):
                return os.path.abspath(cand), meta
    stem = os.path.splitext(symbol)[0] + ".sch"
    if sym_path is not None:
        cand = os.path.splitext(sym_path)[0] + ".sch"
        if os.path.isfile(cand):
            return os.path.abspath(cand), meta
    for base in dirs:
        cand = os.path.join(base, stem)
        if os.path.isfile(cand):
            return os.path.abspath(cand), meta
    return None, meta


def schematic_positions(sch, pdk=None, *, top_positions=None, search_dirs=()):
    """Collect ``{instance_path: (x, y, rot, flip)}`` across ``sch`` and any sub-schematics it instantiates.

    Sub-schematic coordinates are offset, flipped and rotated by each enclosing block symbol's transform, and
    both drawn and ``spiceprefix``-prefixed names are recorded (preserving literal names on collision).
    XschemError when a sheet has an instance whose name holds a pasted symbol file (``refuse_damaged``): its
    position would be read under the wrong name.
    """
    sch = os.path.abspath(sch)
    extra_dirs = list(search_dirs)
    if pdk:
        pdk_xschem = os.path.join(os.environ.get("PDK_ROOT", PDK_ROOT), pdk, "libs.tech", "xschem")
        if os.path.isdir(pdk_xschem):
            extra_dirs.append(pdk_xschem)
    for entry in os.environ.get("XSCHEM_LIBRARY_PATH", "").split(os.pathsep):
        if entry and os.path.isdir(entry):
            extra_dirs.append(entry)

    out = {}
    prefixed = {}

    def walk(file_path, prefix, parent_mat, parent_xy, stack):
        real = os.path.realpath(file_path)
        if real in stack:
            return
        refuse_damaged(file_path)
        here = os.path.dirname(file_path)
        for symbol, x, y, rot, flip, attrs in _parse_sch_instances(file_path):
            name = attrs.get("name", "").strip()
            if not name or os.path.basename(symbol) in _ANNOTATION_SYMS:
                continue
            gx = parent_xy[0] + parent_mat[0][0] * x + parent_mat[0][1] * y
            gy = parent_xy[1] + parent_mat[1][0] * x + parent_mat[1][1] * y
            child_mat = _mat_mul(parent_mat, _rot_flip_mat(rot, flip))
            grot, gflip = _MAT_TO_RF[child_mat]
            sub_sch, meta = _resolve_symbol(symbol, attrs, here, extra_dirs)
            sp = attrs.get("spiceprefix", meta.get("spiceprefix", "")).strip()
            for bit in _expand_label(name):
                key = prefix + bit
                bx, by = gx, gy
                if not prefix and top_positions and bit in top_positions:
                    bx, by = top_positions[bit][:2]
                coord = (bx, by, grot, gflip)
                out[key] = coord
                if sp:      # xschem prepends spiceprefix even to a name that starts with it: XM9 -> XXM9
                    prefixed[prefix + sp + bit] = coord
                if sub_sch is not None:
                    walk(sub_sch, key + "/", child_mat, (bx, by), stack | {real})

    walk(sch, "", ((1, 0), (0, 1)), (0.0, 0.0), set())
    for k, v in prefixed.items():
        out.setdefault(k, v)
    return out


def damaged(sch):
    """Instances of ``sch`` whose name holds more than a name (a symbol file's text pasted into it, as when a
    symbol did not show in xschem): [(symbol, x, y, the name it probably had)]. xschem would netlist them under
    the first word of that text (``v``: a voltage source)."""
    out = []
    for symbol, x, y, _, _, text in _parse_sch_instances(sch, raw=True):
        if "xschem version" in text:
            words = text.split()
            out.append((symbol, x, y, words[-1] if len(words) > 1 and "=" not in words[-1] else ""))
    return out


def refuse_damaged(sch):
    """XschemError naming each instance of ``sch`` that ``damaged`` finds and the name to set back."""
    bad = damaged(sch)
    if bad:
        raise XschemError(
            "%s is damaged: the name of %s holds a symbol file's text, not a name. In xschem, select it, edit its "
            "attributes (q) and set the name back (%s). If its symbol does not show, start xschem in the "
            "schematic's folder, where the symbol is." % (
                os.path.basename(sch),
                ", ".join("the %s at (%g, %g)" % (s_, x, y) for s_, x, y, _ in bad),
                ", ".join("name=%s" % g for *_, g in bad if g) or "a name"))


def netlist(sch, pdk, out_dir, timeout=TIMEOUT, *, positions=None, folder=None):
    """The path of the LVS netlist xschem writes for ``sch`` into ``out_dir``. XschemError if xschem is missing,
    fails or writes nothing; its log's tail is in the message. Fill ``positions`` with instance coordinates
    under both the drawn name and its SPICE-prefixed name when a prefix is present. ``folder``: where its symbols
    are, when ``sch`` is a copy kept elsewhere (default: its own folder)."""
    exe = shutil.which("xschem")
    if exe is None:
        raise XschemError("xschem is not installed (or not on PATH): netlist %s in xschem and import the .spice"
                          % os.path.basename(sch))
    sch = os.path.abspath(sch)
    if not os.path.isfile(sch):
        raise XschemError("no schematic %s" % sch)
    refuse_damaged(sch)
    rc = xschemrc(pdk)
    if not os.path.isfile(rc):
        raise XschemError("no xschemrc for %s (%s)" % (pdk, rc))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, os.path.splitext(os.path.basename(sch))[0] + ".spice")
    if os.path.exists(out):
        os.remove(out)
    here = folder or os.path.dirname(sch)
    # lvs_ignore 1: symbols marked lvs_ignore (a testbench's stimulus sources, contract symbols.md) leave the
    # netlist, as they leave LVS (SCH-11)
    tcl = "set lvs_netlist 1; set top_is_subckt 1; set lvs_ignore 1; append XSCHEM_LIBRARY_PATH :[pwd]"
    cmd = [exe, "--rcfile", rc, "-q", "-x", "-r", "-n", "-o", os.path.abspath(out_dir), "--tcl", tcl]
    if positions is not None:
        cmd.extend(("--command", _POSITION_COMMAND))
    cmd.append(sch)
    try:
        # the PDKs' xschemrc files find their own files through $PDK (gf180mcuD's reads sky130A's menu when
        # $PDK says sky130A): set it to the PDK asked for, whatever the calling shell has
        env = dict(os.environ, PDK=pdk, PDK_ROOT=os.environ.get("PDK_ROOT", PDK_ROOT))
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=here, env=env,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise XschemError("xschem took more than %d s on %s" % (timeout, os.path.basename(sch)))
    log = (p.stdout or "") + (p.stderr or "")
    if not os.path.isfile(out) or os.path.getsize(out) == 0:
        raise XschemError("xschem wrote no netlist for %s:\n%s" % (os.path.basename(sch), log.strip()[-1200:]))
    # xschem reports a missing symbol but still writes a netlist without it: refuse that one
    missing = list(dict.fromkeys(line.strip() for line in log.splitlines()
                                 if "not found" in line.lower() or "can not" in line.lower()))
    if missing:
        raise XschemError("xschem could not netlist %s completely:\n%s" % (os.path.basename(sch),
                                                                          "\n".join(missing[-10:])))
    if positions is not None:
        if "KT_POSITION_DONE" not in (p.stdout or "").splitlines():
            raise XschemError("xschem could not read symbol positions for %s:\n%s" % (os.path.basename(sch),
                                                                                    log.strip()[-1200:]))
        top_raw, top_prefixed = {}, {}
        for line in p.stdout.splitlines():
            if line.startswith("KT_POSITION\t"):
                _, name, prefix, x, y = line.split("\t")
                top_raw[name] = float(x), float(y)
                if prefix:
                    top_prefixed[prefix + name] = top_raw[name]
        # If two drawn names collide after prefixing, preserve the literal name.
        for name, xy in top_prefixed.items():
            top_raw.setdefault(name, xy)
        resolved = schematic_positions(sch, pdk, top_positions=top_raw)
        for name, xy in top_raw.items():
            resolved.setdefault(name, (xy[0], xy[1], 0, 0))
        positions.update(resolved)
    return out
