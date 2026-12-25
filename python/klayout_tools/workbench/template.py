"""New layout from a cell template (roadmap TPO-2, ``schematic.template``).

    klayout-tools > More tools > Schematic > New layout from template...      action schematic.template
"""

import os

import pya

from klayout_tools import pdk as pdk_rules
from klayout_tools.core import actions
from klayout_tools.core import pdk as core_pdk
from klayout_tools.schematic import template

ACTION = "schematic.template"
TITLE = "New layout from template"
FILTER = "Cell templates (*.yaml *.yml);;All files (*)"
_state = {"action": None, "folder": "", "sdl": None}
known = {}          # cell name -> the template file it was started from or last checked against, in this session


def _symbol(t, folder):
    """Write ``<name>.sym`` beside the template, asking before a different one is replaced. Returns a note."""
    path = os.path.join(folder, t.name + ".sym")
    if os.path.exists(path):
        with open(path, encoding="utf-8", errors="replace") as f:
            if f.read() == template.symbol(t):
                return "symbol %s is up to date" % path
        if pya.MessageBox.question(TITLE, "%s exists and differs from the template. Replace it?" % path,
                                   pya.MessageBox.Yes + pya.MessageBox.No) != pya.MessageBox.Yes:
            return "symbol %s left as it is" % path
    template.write_symbol(t, path)
    return "symbol written to %s" % path


def new_layout(path):
    """Open a new view with the template's cell and write its symbol. Returns (Template, note about the symbol).
    TemplateError for a file with mistakes, before anything is opened."""
    t = template.load(path)
    mw = pya.Application.instance().main_window()
    cv = mw.create_layout(core_pdk.technology(t.pdk, pya.Technology.technology_names()), 1)
    cell = template.draw(cv.layout(), t)
    cv.cell = cell
    # through the session, which then writes them to the sidecar when the layout is first saved
    _state["sdl"].session.set_limits(cv.layout(), pdk_rules.get(t.pdk), t.limits.get("top_metal"),
                                     t.limits.get("forbid", ()))
    known[t.name] = os.path.abspath(path)
    view = mw.current_view()
    view.add_missing_layers()
    view.max_hier()
    view.zoom_fit()
    try:
        note = _symbol(t, os.path.dirname(os.path.abspath(path)))
    except OSError as e:
        note = "the symbol was not written: %s" % e
    return t, note


def ask():
    path = pya.FileDialog.ask_open_file_name(TITLE, _state["folder"] or os.getcwd(), FILTER)
    if not path:
        return None
    _state["folder"] = os.path.dirname(path)
    try:
        t, note = new_layout(path)
    except template.TemplateError as e:
        pya.MessageBox.warning(TITLE, "%s:\n\n%s" % (path, "\n".join(e.problems[:20])), pya.MessageBox.Ok)
        return None
    except (OSError, UnicodeDecodeError) as e:
        pya.MessageBox.warning(TITLE, str(e), pya.MessageBox.Ok)
        return None
    pya.Application.instance().main_window().message("%s: %s. Save the layout to keep it; %s" % (TITLE, t.name, note),
                                                     15000)
    return t


def install(sdl):
    if pya.Application.instance().main_window() is None or _state["action"] is not None:
        return
    _state["sdl"] = sdl
    a = pya.Action()
    a.title = TITLE + "..."
    a.on_triggered = lambda: ask()
    actions.register(ACTION, a)
    _state["action"] = a
