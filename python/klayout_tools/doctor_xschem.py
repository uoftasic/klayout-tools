"""The xschem side of ``python3 -m klayout_tools doctor`` (roadmap PLT-9; docs/contracts/xschem/environment.md):
the xschem version, the xschem-tools snippet, the hook block in the xschemrc xschem would read, that the hook
comes after the PDK rc, the vendored contract's version, the KLayout listener's port, and a running xschem's
Tcl server. Everything here is a warning or information; nothing is edited.
"""

import errno
import os
import re
import socket
import subprocess

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CONTRACT = os.path.join(REPO, "docs", "contracts", "xschem")
XSCHEM_TOOLS = "/foss/designs/xschem-tools"
DESIGNS = "/foss/designs"
MIN_XSCHEM = (3, 4, 8)
BLOCK_START = "# >>> xschem-tools >>>"
_LISTEN = re.compile(r"^\s*set\s+(::)?xschem_listen_port\b")
_PDK_RC = re.compile(r"^\s*source\s+.*libs\.tech/xschem/xschemrc\b")


def _vtuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", text or "")[:3])


def rc_problems(path):
    """What is wrong with one xschemrc for the add-on: [] when it is hooked after its PDK setup, else
    ["no_hook_block"] or ["hook_before_pdk_rc"] (the fixtures' expected.json)."""
    with open(path, errors="replace") as f:
        lines = f.read().splitlines()
    hooks = [i for i, line in enumerate(lines) if line.strip() == BLOCK_START or _LISTEN.match(line)]
    pdk = [i for i, line in enumerate(lines) if _PDK_RC.match(line)]
    if not hooks:
        return ["no_hook_block"]
    if pdk and max(hooks) < max(pdk):
        return ["hook_before_pdk_rc"]
    return []


def effective_rc(folder):
    """The xschemrc xschem started in ``folder`` reads: ./xschemrc, else ~/.xschem/xschemrc."""
    local = os.path.join(folder, "xschemrc")
    return local if os.path.isfile(local) else os.path.expanduser(os.path.join("~", ".xschem", "xschemrc"))


def project_rcs(root=DESIGNS, depth=4):
    """Every xschemrc under ``root`` up to ``depth`` folders down, .git skipped."""
    out = []
    root = os.path.abspath(root)
    base = root.rstrip(os.sep).count(os.sep)
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git" and not d.startswith("."))
        if folder.count(os.sep) - base >= depth:
            dirs[:] = []
        if "xschemrc" in files:
            out.append(os.path.join(folder, "xschemrc"))
    return sorted(out)


def _hint(path, folder):
    tools = os.environ.get("XSCHEM_TOOLS") or XSCHEM_TOOLS
    script = os.path.join(tools, "scripts", "hook-xschemrc.sh")
    if not os.path.isfile(os.path.join(folder, "xschemrc")):
        return "%s --create %s" % (script, os.path.join(folder, "xschemrc"))
    return "%s %s" % (script, path)


def _layout_port():
    raw = os.environ.get("KT_LAYOUT_PORT")
    if not raw:
        return 2023, None
    try:
        port = int(raw)
    except ValueError:
        return None, raw
    return (port, None) if 0 < port < 65536 else (None, raw)


def _listener_state(port):
    """"mine" (this KLayout listens), "klayout" (another klayout-tools answers), "free", or "taken"."""
    import sys
    ui = sys.modules.get("klayout_tools.schematic.ui")
    inst = getattr(ui, "_instance", None)
    if inst is not None and getattr(inst, "listener", None) is not None and inst.listener.port == port:
        return "mine"
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            probe.bind(("127.0.0.1", port))
        return "free"
    except OSError as e:
        if e.errno != errno.EADDRINUSE:
            return str(e)
    try:
        from .schematic import listener
        with socket.create_connection(("127.0.0.1", port), timeout=1) as s:
            s.settimeout(1)
            s.sendall(listener.encode({"version": listener.CONTRACT_VERSION, "type": "ping", "id": "doctor"}))
            got = s.makefile("rb").readline()
        import json
        return "klayout" if json.loads(got).get("app") == "klayout-tools" else "taken"
    except (OSError, ValueError):
        return "taken"


def checks(add, project=None, designs=DESIGNS):
    """Add the xschem-side findings through ``add(level, what, detail)``; ``project`` is the folder xschem would
    start in (default: the current folder)."""
    # -- xschem itself
    try:
        got = subprocess.run(["xschem", "--version"], capture_output=True, text=True, timeout=20,
                             stdin=subprocess.DEVNULL)
        m = re.search(r"XSCHEM V(\S+)", got.stdout + got.stderr)
        version = m.group(1) if m else ""
    except (OSError, subprocess.SubprocessError):
        version = ""
    if not version:
        add("warn", "xschem version unknown", "xschem --version gave no version; the contract is checked with 3.4.8")
    elif _vtuple(version) < MIN_XSCHEM:
        add("warn", "xschem %s" % version, "the xschem contract is checked with 3.4.8 or later")
    else:
        add("ok", "xschem %s" % version)

    # -- the add-on: snippet, contract
    env_tools = os.environ.get("XSCHEM_TOOLS")
    tools = env_tools or XSCHEM_TOOLS
    snippet = os.path.join(tools, "xschemrc.snippet")
    if os.path.isfile(snippet):
        add("ok", "xschem-tools", tools)
    else:
        add("warn", "xschem-tools not found", "no %s; %s" % (
            snippet, "set XSCHEM_TOOLS to its checkout" if not env_tools else "XSCHEM_TOOLS points elsewhere")
            + " (needed for Show in layout and Push to layout from xschem)")
        return
    try:
        with open(os.path.join(CONTRACT, "VERSION")) as f:
            mine = f.read().strip()
        with open(os.path.join(tools, "contract", "VERSION")) as f:
            theirs = f.read().strip()
        if mine.split(".")[0] != theirs.split(".")[0]:
            add("warn", "xschem contract %s here, %s in xschem-tools" % (mine, theirs),
                "a different major: update the older of the two")
        elif mine != theirs:
            add("ok", "xschem contract %s, xschem-tools has %s" % (mine, theirs), "compatible (same major)")
        else:
            add("ok", "xschem contract %s" % mine)
    except OSError as e:
        add("warn", "xschem contract version unreadable", str(e))

    # -- the hook, for the folder xschem starts in, then every project rc
    folder = os.path.abspath(project or os.getcwd())
    rc = effective_rc(folder)
    if not os.path.isfile(rc):
        add("warn", "no xschemrc for %s" % folder, "xschem would read %s, which does not exist; run %s"
            % (rc, _hint(rc, folder)))
    else:
        problems = rc_problems(rc)
        if not problems:
            add("ok", "xschem-tools hooked", rc)
        elif problems == ["no_hook_block"]:
            add("warn", "xschem-tools not hooked in %s" % rc, "xschem started in %s won't load it; run %s"
                % (folder, _hint(rc, folder)))
        else:
            add("warn", "xschem-tools hooked before the PDK setup in %s" % rc,
                "the PDK rc resets what the add-on sets; move the hook block to the end of the file")
    others = [p for p in project_rcs(designs) if os.path.abspath(p) != os.path.abspath(rc)] \
        if os.path.isdir(designs) else []
    for path in others:
        problems = rc_problems(path)
        if problems == ["hook_before_pdk_rc"]:
            add("warn", "xschem-tools hooked before the PDK setup in %s" % path,
                "move the hook block to the end of the file")
        else:
            add("info", "%s: %s" % (path, "hooked" if not problems else "not hooked"))

    # -- the channels
    port, bad = _layout_port()
    if port is None:
        add("warn", "KT_LAYOUT_PORT=%s is not a port" % bad, "xschem cannot reach KLayout; unset it or give 1-65535")
    else:
        state = _listener_state(port)
        if state == "mine":
            add("ok", "listening for xschem on port %d" % port)
        elif state == "klayout":
            add("ok", "a KLayout with klayout-tools listens for xschem on port %d" % port)
        elif state == "free":
            add("info", "port %d free for KLayout's xschem listener" % port, "KLayout takes it when it starts")
        elif state == "taken":
            add("warn", "port %d is taken by another program" % port,
                "KLayout cannot listen for xschem; set KT_LAYOUT_PORT for both xschem and KLayout")
        else:
            add("warn", "cannot check listener port %d" % port, state)
    from .schematic import xprobe
    try:
        answer = xprobe.send("expr 1", timeout=0.5).strip()
    except (OSError, xprobe.XschemUnavailable):
        add("info", "no xschem listening on port %d" % xprobe.port(), "checked again when xschem runs")
        return
    if answer == "1":
        add("ok", "xschem answers on port %d" % xprobe.port())
    else:
        add("warn", "port %d answers, but not as xschem" % xprobe.port(), answer[:80])
