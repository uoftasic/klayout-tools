"""klayout-tools > Check installation: ``klayout_tools.doctor`` for the current view's PDK, in a dialog."""

import pya

from klayout_tools import doctor
from klayout_tools.core import actions
from klayout_tools.core import pdk as core_pdk


def report(view=None):
    """The doctor's text for the PDK of ``view`` (else $PDK), and whether the flow can run."""
    view = view or pya.Application.instance().main_window().current_view()
    found = doctor.checks(core_pdk.current(view) if view is not None else None)
    return doctor.text(found), not any(level == "fail" for level, _, _ in found)


def run():
    text, ok = report()
    box = pya.QMessageBox(pya.Application.instance().main_window())
    box.setWindowTitle("klayout-tools: Check installation")
    box.setIcon(pya.QMessageBox.Information if ok else pya.QMessageBox.Warning)
    box.setText("Ready for the flow." if ok else "Something the flow needs is missing.")
    box.setDetailedText(text)
    box.setInformativeText(text.splitlines()[-1] + "\nThe same check outside KLayout: python3 -m klayout_tools doctor")
    box.exec_()


def install():
    a = pya.Action()
    a.title = "Check installation..."
    a.on_triggered = run
    actions.register("workbench.doctor", a)
    return a
