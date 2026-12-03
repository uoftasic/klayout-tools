"""A "working..." popup for steps that block KLayout for more than a moment.

    from klayout_tools.core.busy import working
    with working("Importing schematic"):
        ...

Shows a small window with a busy bar and the wait cursor, painted before the work starts, and closes it however the
work ends. Outside KLayout's GUI (tests, the command line) it does nothing. Steps that run in another process
(LVS, PEX, fill) do not need it: KLayout stays responsive and the status bar says they are running.
"""

import contextlib


def _main_window():
    try:
        import pya
        app = pya.Application.instance()
        return app.main_window() if app else None
    except Exception:     # noqa: BLE001 - no GUI
        return None


_state = {"depth": 0}
_dialog = []         # one popup, kept: deleting a Qt child of the main window from Python can double-free


def active():
    """True while a step runs: our timers (live checks) skip a turn rather than see a half-made change."""
    return _state["depth"] > 0


@contextlib.contextmanager
def working(text, title="klayout-tools"):
    mw = _main_window()
    _state["depth"] += 1
    if mw is None or _state["depth"] > 1:
        try:
            yield None
        finally:
            _state["depth"] -= 1
        return
    import pya
    dialog = None
    cursor = False
    try:
        if not _dialog:
            d = pya.QProgressDialog("", "", 0, 0, mw)
            d.setCancelButton(None)
            d.minimumDuration = 0
            d.autoClose = d.autoReset = False
            _dialog.append(d)
        dialog = _dialog[0]
        dialog.windowTitle = title
        dialog.labelText = text + "..."
        dialog.show()
        pya.QApplication.setOverrideCursor(pya.QCursor(pya.Qt.WaitCursor))
        cursor = True
        # paint it before the work blocks the event loop, as KLayout's own progress bars do: queued events run
        # (not clicks or keys), and our timers see active() and wait
        for _ in range(3):
            pya.QApplication.processEvents(pya.QEventLoop.ExcludeUserInputEvents)
    except Exception:     # noqa: BLE001 - a missing Qt binding never stops the work
        pass
    try:
        yield dialog
    finally:
        _state["depth"] -= 1
        if cursor:
            pya.QApplication.restoreOverrideCursor()
        if dialog is not None:
            dialog.hide()
