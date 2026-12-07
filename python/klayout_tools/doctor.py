"""Is this installation ready for the flow?  ``python3 -m klayout_tools doctor``

Checks what a new user needs, in the order they need it: the two Salt packages and their versions, the PDK
(selected, installed, and known to KLayout), then the tools each step calls (Magic for every device, xschem for
importing a ``.sch``, netgen and the PDK decks for signoff, kpex for extraction, LibreLane for RTL blocks).

Each finding is (level, what, detail): ``ok``; ``info``, said but not a problem; ``warn`` when only one feature is missing; ``fail`` when the
schematic-to-signoff flow can't run. ``checks()`` returns them; KLayout's klayout-tools > Check installation
shows the same list.
"""

import os
import re
import shutil
import sys

from .core import pdk as core_pdk

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
GRAIN = os.path.join(REPO, "grain.xml")
# Salt packages that register the same libraries or menus as this one
CONFLICTS = ("klayout-power-pcells", "klayout-live-verify")
# Python packages outside the standard library: (module, name, level when missing, what needs it)
PYTHON_PACKAGES = (
    ("numpy", "numpy", "fail", "the Route tool, the router and placement"),
    ("scipy", "SciPy", "warn", "power analysis (Ron, gate RC, EM) and port resistance from kpex results"),
    ("matplotlib", "Matplotlib", "warn", "power analysis plots"),
    ("yaml", "PyYAML", "warn", "constraint files (<design>.constraints.yaml) and datasheets"),
)


def grain():
    """{"version", "api", "kmp"} from grain.xml: this package's version, the oldest KLayout it supports, and
    the klayout-magic-pcells version it needs."""
    with open(GRAIN) as f:
        text = f.read()
    dep = text.split("<depends>", 1)[1]
    return {"version": re.search(r"<version>([^<]+)</version>", text).group(1).strip(),
            "api": re.search(r"<api-version>([\d.]+)", text).group(1),
            "kmp": re.search(r"<version>([^<]+)</version>", dep).group(1).strip()}


def _vtuple(text):
    return tuple(int(x) for x in re.findall(r"\d+", text or "")[:3])


def salt_dir():
    home = os.environ.get("KLAYOUT_HOME") or os.path.expanduser("~/.klayout")
    return os.path.join(home, "salt")


def _kmp_python():
    """klayout-magic-pcells' python/ folder: next to this checkout, $KMP_REPO, or in the Salt folder."""
    for base in (os.environ.get("KMP_REPO"), os.path.join(salt_dir(), "klayout-magic-pcells"),
                 os.path.join(os.path.dirname(REPO), "klayout-magic-pcells")):
        if base and os.path.isdir(os.path.join(base, "python", "klayout_magic_pcells")):
            return os.path.join(base, "python")
    return None


def checks(pdk=None, project=None):
    out = []

    def add(level, what, detail=""):
        out.append((level, what, detail))

    g = grain()
    add("ok", "klayout-tools %s" % g["version"], REPO)

    # -- KLayout -------------------------------------------------------------------------------------
    try:
        try:                                           # inside KLayout
            import pya
            have = pya.Application.instance().version().split()[-1]      # an instance method in KLayout 0.30
        except (ImportError, AttributeError, TypeError):
            import klayout.db as kdb
            have = getattr(kdb, "__version__", "")
        if _vtuple(have) < _vtuple(g["api"]):
            add("fail", "KLayout %s" % have, "klayout-tools needs %s or newer" % g["api"])
        else:
            add("ok", "KLayout %s" % have)
    except ImportError:
        add("fail", "the klayout Python module", "not importable: pip install klayout, or run inside KLayout")

    # -- Salt packages -------------------------------------------------------------------------------
    salt = salt_dir()
    mine = os.path.join(salt, "klayout-tools")
    if not os.path.isdir(mine):
        add("fail", "klayout-tools is not installed in KLayout",
            "ln -sfn %s %s (or install it from the Salt package manager)" % (REPO, mine))
    elif os.path.realpath(mine) != os.path.realpath(REPO):
        add("warn", "KLayout loads another klayout-tools", "%s -> %s, not this checkout (%s)"
            % (mine, os.path.realpath(mine), REPO))
    else:
        add("ok", "installed in KLayout", mine)
    for name in CONFLICTS:
        if os.path.exists(os.path.join(salt, name)):
            add("fail", "old package %s in %s" % (name, salt), "it registers the same libraries and menus: remove it")

    kpy = _kmp_python()
    if kpy and kpy not in sys.path:
        sys.path.append(kpy)
    try:
        import klayout_magic_pcells as kmp
        if kmp.__version__ != g["kmp"]:
            add("warn", "klayout-magic-pcells %s" % kmp.__version__,
                "grain.xml names %s; other versions are untested" % g["kmp"])
        else:
            add("ok", "klayout-magic-pcells %s" % kmp.__version__)
        if not os.path.isdir(os.path.join(salt, "klayout-magic-pcells")):
            add("fail", "klayout-magic-pcells is not installed in KLayout",
                "ln -sfn %s %s" % (os.path.dirname(kpy or os.path.dirname(os.path.dirname(kmp.__file__))),
                                   os.path.join(salt, "klayout-magic-pcells")))
    except ImportError:
        add("fail", "klayout-magic-pcells not found",
            "install klayout-tools from the Salt package manager (it brings klayout-magic-pcells), "
            "or clone it next to this checkout and link it into %s (README, Install)" % salt)

    # -- Python packages (in the Python that runs this: KLayout's own, from Check installation) --------
    for module, name, level, needed_for in PYTHON_PACKAGES:
        try:
            __import__(module)
            add("ok", name)
        except ImportError:
            add(level, "%s not installed" % name, "needed for " + needed_for)

    # -- the PDK -------------------------------------------------------------------------------------
    pdk_root = os.environ.get("PDK_ROOT", "/foss/pdks")
    env_pdk = os.environ.get("PDK")
    pdk = pdk or core_pdk.name(env_pdk)
    if pdk is None:
        add("fail", "no supported PDK selected", "PDK=%s; set PDK to one of %s (in IIC-OSIC-TOOLS: sak-pdk sky130A)"
            % (env_pdk or "(unset)", ", ".join(core_pdk.NAMES)))
        return out
    tech = os.path.join(pdk_root, pdk, "libs.tech")
    if not os.path.isdir(tech):
        add("fail", "%s is not installed" % pdk, "no %s (PDK_ROOT=%s)" % (tech, pdk_root))
        return out
    add("ok", "PDK %s" % pdk, os.path.join(pdk_root, pdk))
    # KLayout finds a technology (.lyt) in <entry>/tech/ or <entry>/ of each KLAYOUT_PATH entry
    kpath = [os.path.realpath(p) for p in os.environ.get("KLAYOUT_PATH", "").split(":") if p]
    lyt_dirs = [d for d in (os.path.join(tech, "klayout"), os.path.join(tech, "klayout", "tech"))
                if os.path.isdir(d) and any(f.endswith(".lyt") for f in os.listdir(d))]
    if not any(os.path.realpath(d) in kpath or os.path.realpath(os.path.dirname(d)) in kpath for d in lyt_dirs):
        add("warn", "KLayout does not load %s's technology" % pdk,
            "new layouts get no layer names or colours and take the PDK from $PDK; add %s to KLAYOUT_PATH "
            "(in IIC-OSIC-TOOLS: sak-pdk %s)" % (os.path.join(tech, "klayout"), pdk))

    # -- tools, by the step that needs them ----------------------------------------------------------
    def tool(name, level, needed_for):
        path = shutil.which(name)
        add("ok" if path else level, name if path else "%s not found" % name, path or "needed for " + needed_for)
        return path

    tool("magic", "fail", "every device (klayout-magic-pcells draws them with Magic), Magic DRC and LVS")
    xs = tool("xschem", "warn", "importing a .sch (a SPICE or CDL netlist imports without it)")
    if xs:
        rc = os.path.join(tech, "xschem", "xschemrc")
        if not os.path.isfile(rc):
            add("warn", "no xschemrc for %s" % pdk, "%s; importing a .sch needs it" % rc)
        from . import doctor_xschem          # PLT-9: the xschem-tools side (docs/contracts/xschem)
        doctor_xschem.checks(add, project)
    tool("netgen", "warn", "LVS with Magic and netgen")
    from . import pdk as pdk_rules
    from .verify.signoff import KLAYOUT_LVS
    for what, rel, needed in (("DRC", pdk_rules.get(pdk).drc_deck[0], "live DRC and DRC signoff"),
                              ("LVS", os.path.join(*KLAYOUT_LVS[pdk]["deck"]), "Verify > Run LVS")):
        deck = os.path.join(pdk_root, pdk, rel)
        if os.path.isfile(deck):
            add("ok", "KLayout %s deck" % what, deck)
        else:
            add("warn", "no KLayout %s deck" % what, "%s is missing: %s need it" % (deck, needed))
    tool("kpex", "warn", "parasitic extraction (Verify > Extract parasitics)")
    tool("ngspice", "warn", "simulation (klayout_tools.sim) and power analysis testbenches")
    tool("librelane", "warn", "hardening RTL blocks (sky130A only)")
    return out


def text(found):
    mark = {"ok": "  ok  ", "info": " info ", "warn": " WARN ", "fail": " FAIL "}
    lines = ["%s %s%s" % (mark[level], what, ("  (%s)" % detail) if detail else "") for level, what, detail in found]
    fails = sum(1 for f in found if f[0] == "fail")
    warns = sum(1 for f in found if f[0] == "warn")
    if fails:
        lines.append("%d problem(s) stop the flow; fix the FAIL lines first." % fails)
    elif warns:
        lines.append("Ready. %d optional feature(s) unavailable (WARN)." % warns)
    else:
        lines.append("Ready.")
    return "\n".join(lines)


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(prog="python3 -m klayout_tools doctor", description=__doc__.split("\n\n")[0])
    ap.add_argument("--pdk", help="check this PDK instead of $PDK")
    ap.add_argument("--magic", action="store_true",
                    help="also start Magic and draw a device (klayout-magic-pcells' own doctor)")
    ap.add_argument("--project", help="the folder xschem is started in, for the xschemrc hook check "
                                      "(default: the current folder)")
    args = ap.parse_args(argv)
    found = checks(args.pdk, args.project)
    print(text(found), flush=True)
    code = 1 if any(f[0] == "fail" for f in found) else 0
    if args.magic and code == 0:
        import subprocess
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(p for p in (_kmp_python(), os.environ.get("PYTHONPATH"))
                                                           if p))
        pdk = args.pdk or core_pdk.name(os.environ.get("PDK"))
        print("\nklayout-magic-pcells doctor (%s):" % pdk, flush=True)
        code = subprocess.call([sys.executable, "-m", "klayout_magic_pcells", "doctor", "--pdk", pdk], env=env)
    return code
