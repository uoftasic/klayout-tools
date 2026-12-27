"""Check the active cell against its cell template (roadmap TPO-3, ``verify.template``).

    klayout-tools > More tools > Verify > Check against template...      action verify.template

The template is the one the layout was started from or was last checked against in this session, else the only YAML
file beside the layout that describes a cell of this name; otherwise a file is asked for. The findings go into
KLayout's marker browser ("Template") and their number into the status bar.
"""

import glob
import os
import tempfile

import pya

from klayout_tools.core import actions
from klayout_tools.schematic import template
from klayout_tools.workbench import template as new_from_template

ACTION = "verify.template"
TITLE = "Check against template"
RDB = "Template"
_state = {"action": None, "sdl": None, "last": None}


def beside(folder, cell):
    """The only template in ``folder`` for a cell named ``cell``, or None."""
    found = []
    for path in sorted(glob.glob(os.path.join(glob.escape(folder), "*.y*ml"))):
        try:
            if template.load(path).name == cell:
                found.append(path)
        except (template.TemplateError, OSError, UnicodeDecodeError):
            continue
    return found[0] if len(found) == 1 else None


def find(cv):
    """The template file of the cell view's cell, without asking; None when there is none."""
    path = new_from_template.known.get(cv.cell.name)
    if path and os.path.isfile(path):
        return path
    return beside(os.path.dirname(os.path.abspath(cv.filename())), cv.cell.name) if cv.filename() else None


def run(view, path):
    """Check the view's active cell against the template file ``path`` and show the findings. Returns them.
    TemplateError or OSError for a file that cannot be used."""
    from klayout_tools.verify import template as verify_template
    cv = view.active_cellview()
    t = template.load(path)
    link = _state["sdl"].session.link(cv.layout(), cv.filename() or None, cv.cell) if t.matched_arrays else None
    found = verify_template.check(cv.layout(), cv.cell, t, link and link["sidecar"], cv.filename() or None)
    new_from_template.known[cv.cell.name] = path
    _state["last"] = found
    with tempfile.TemporaryDirectory(prefix="kt_template_") as work:
        rdb = pya.ReportDatabase("")
        rdb.load(verify_template.write_rdb(found, cv.cell.name, os.path.join(work, "template.lyrdb")))
    old = next((i for i in range(view.num_rdbs()) if view.rdb(i).description == RDB), None)
    index = view.replace_rdb(old, rdb) if old is not None else view.add_rdb(rdb)
    if found:
        view.show_rdb(index, cv.index())
    text = "%d findings, in the marker browser" % len(found) if found else "%s fits %s" % (cv.cell.name, path)
    pya.Application.instance().main_window().message("%s: %s" % (TITLE, text), 15000)
    return found


def ask(view=None):
    mw = pya.Application.instance().main_window()
    view = view or mw.current_view()
    cv = view.active_cellview() if view is not None else None
    if cv is None or cv.cell is None:
        mw.message("%s: no layout open" % TITLE, 5000)
        return None
    path = find(cv)
    if path is None:
        folder = os.path.dirname(cv.filename()) if cv.filename() else os.getcwd()
        path = pya.FileDialog.ask_open_file_name(TITLE, folder, new_from_template.FILTER)
        if not path:
            return None
    try:
        return run(view, path)
    except template.TemplateError as e:
        pya.MessageBox.warning(TITLE, "%s:\n\n%s" % (path, "\n".join(e.problems[:20])), pya.MessageBox.Ok)
    except (OSError, UnicodeDecodeError) as e:
        pya.MessageBox.warning(TITLE, str(e), pya.MessageBox.Ok)
    return None


def install(sdl):
    if pya.Application.instance().main_window() is None or _state["action"] is not None:
        return
    _state["sdl"] = sdl
    a = pya.Action()
    a.title = TITLE + "..."
    a.on_triggered = lambda: ask()
    actions.register(ACTION, a)
    _state["action"] = a
