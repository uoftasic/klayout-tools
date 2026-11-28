"""An xschem schematic (``.sch``) as the LVS netlist sdl reads, by running
xschem in batch the way designs/build.py does:

    xschem --rcfile $PDK_ROOT/<pdk>/libs.tech/xschem/xschemrc -q -x -r -n -o <out>
           --tcl "set lvs_netlist 1; set top_is_subckt 1; append XSCHEM_LIBRARY_PATH :<sch dir>" <sch>

run from the schematic's folder, whose own symbols (your blocks) are found
through the library path. The netlist goes to ``out_dir``, never next to the
schematic.
"""

import os
import shutil
import subprocess

PDK_ROOT = os.environ.get("PDK_ROOT", "/foss/pdks")
TIMEOUT = 60


class XschemError(RuntimeError):
    pass


def is_schematic(path):
    return str(path).lower().endswith(".sch")


def xschemrc(pdk):
    return os.path.join(os.environ.get("PDK_ROOT", PDK_ROOT), pdk, "libs.tech", "xschem", "xschemrc")


def netlist(sch, pdk, out_dir, timeout=TIMEOUT):
    """The path of the LVS netlist xschem writes for ``sch`` into ``out_dir``. XschemError if xschem is missing,
    fails or writes nothing; its log's tail is in the message."""
    exe = shutil.which("xschem")
    if exe is None:
        raise XschemError("xschem is not installed (or not on PATH): netlist %s in xschem and import the .spice"
                          % os.path.basename(sch))
    sch = os.path.abspath(sch)
    if not os.path.isfile(sch):
        raise XschemError("no schematic %s" % sch)
    rc = xschemrc(pdk)
    if not os.path.isfile(rc):
        raise XschemError("no xschemrc for %s (%s)" % (pdk, rc))
    os.makedirs(out_dir, exist_ok=True)
    out = os.path.join(out_dir, os.path.splitext(os.path.basename(sch))[0] + ".spice")
    if os.path.exists(out):
        os.remove(out)
    here = os.path.dirname(sch)
    tcl = "set lvs_netlist 1; set top_is_subckt 1; append XSCHEM_LIBRARY_PATH :%s" % here
    cmd = [exe, "--rcfile", rc, "-q", "-x", "-r", "-n", "-o", os.path.abspath(out_dir), "--tcl", tcl, sch]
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
    return out
