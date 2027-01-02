"""KLayout GUI: "Fill area with decaps…" (More tools > Schematic; roadmap GEN-3), a thin view of ``power.fill.Fill``.

The dialog looks for blocks as soon as it opens and after every change, and shows them as a list and as boxes in the
layout. Nothing is written until **Add to schematic and layout** is pressed: then the devices go to the xschem sheet
and the blocks to the cell, one undo step there.
"""

import os

import pya

from klayout_tools.core.busy import working

from . import extensions, rooms

COLOUR = 0x3a9d5d


def areas(ui, view, cv):
    """[(name, [DBox])] of the areas to choose from, the likeliest first: the rulers drawn (the selected ones, else the
    last), the selection's room, the cell, the window, the other rooms."""
    def box(a):
        b = pya.DBox(a.p1, a.p2)
        return b if b.width() > 0 and b.height() > 0 else None
    out = []
    picked = [b for b in (box(a) for a in view.each_annotation_selected()) if b]
    drawn = [b for b in (box(a) for a in view.each_annotation()) if b]
    if picked:
        out.append(("The selected ruler" + ("s" if len(picked) > 1 else ""), picked))
    elif drawn:
        out.append(("The last ruler", drawn[-1:]))
    have = rooms.read(cv.layout(), cv.cell)
    mine = ui._room_of_selection(view, cv)
    if mine:
        out.append(("Room %s" % mine, [have[mine]["box"]]))
    if not cv.cell.dbbox().empty():
        out.append(("The cell's outline", [cv.cell.dbbox()]))
    out.append(("What the window shows", [view.box()]))
    out += [("Room %s" % path, [r["box"]]) for path, r in sorted(have.items()) if path != mine]
    return out


def number(edit, name, whole=False):
    text = edit.text.strip()
    try:
        return int(text or 0) if whole else float(text or 0)
    except ValueError:
        raise ValueError("%s: %r is not a %snumber" % (name, text, "whole " if whole else "")) from None


def decap_fill(ui, exec_dialog=True):
    """The dialog; ``exec_dialog=False`` builds it and leaves it to the caller (``ui.fill_widgets``)."""
    v, cv, ln = ui._array_link()
    if ln is None:
        return None
    mod = extensions.get("decap_fill")
    layout, top = cv.layout(), cv.cell
    try:
        fill = mod.Fill(ui.session, layout, top, ui._path(cv))
    except (ValueError, LookupError, OSError, RuntimeError) as exc:
        ui._error("Fill area with decaps", exc)
        return None
    usable = [d for d, why in fill.devices().items() if not why]
    if not usable:
        ui._error("Fill area with decaps", "the layout's limits allow none of %s" % ", ".join(fill.devices()))
        return None
    sheet = os.path.basename(fill.sheet)
    dialog = pya.QDialog(ui.mw)
    dialog.setWindowTitle("Fill area with decaps · %s" % top.name)
    dialog.resize(760, 520)
    column = pya.QVBoxLayout(dialog)
    form = pya.QWidget(dialog)
    grid = pya.QGridLayout(form)
    column.addWidget(form)
    state = {"blocks": [], "markers": [], "busy": False}
    places = areas(ui, v, cv)
    high, low = fill.supplies()

    def combo(row, col, label, items, current=0):
        grid.addWidget(pya.QLabel(label, form), row, 2 * col)
        c = pya.QComboBox(form)
        c.addItems(items)
        c.setCurrentIndex(max(0, current))
        grid.addWidget(c, row, 2 * col + 1)
        return c

    def edit(row, col, label, text, tip):
        name = pya.QLabel(label, form)
        name.setToolTip(tip)
        grid.addWidget(name, row, 2 * col)
        e = pya.QLineEdit(text, form)
        e.setToolTip(tip)
        grid.addWidget(e, row, 2 * col + 1)
        return e, name

    nets = fill.nets()

    def at(net):
        return nets.index(net) if net in nets else 0
    area = combo(0, 0, "Area", [n for n, _ in places])
    device = combo(0, 1, "Capacitor", usable)
    plus = combo(1, 0, "Supply", nets, at(high))
    minus = combo(1, 1, "Ground", nets, at(low))
    length, length_name = edit(2, 0, "L (µm)", "", "Transistors: the gate length; longer stores more per area and "
                               "answers slower. MIM: the largest side of one capacitor")
    gap, _ = edit(2, 1, "Extra spacing (µm)", "%g" % mod.GAP, "Kept free round each block for wires, on top of the "
                  "spacing rules")
    target, _ = edit(3, 0, "Capacitance (pF)", "", "Stop when there is this much; empty: as much as fits")
    side, _ = edit(3, 1, "Largest side (µm)", "%g" % mod.SIDE, "A larger area gets several blocks")
    count, _ = edit(4, 0, "Blocks at most", "%d" % mod.COUNT, "Each block is one device of the schematic")

    table = pya.QTableWidget(dialog)
    table.setColumnCount(4)
    table.setHorizontalHeaderLabels(["Size (µm)", "At (µm)", "pF", "New device"])
    table.horizontalHeader.setStretchLastSection(True)
    table.setEditTriggers(pya.QAbstractItemView.NoEditTriggers)
    for col, width in enumerate((130, 150, 70)):
        table.setColumnWidth(col, width)
    column.addWidget(table)
    note = pya.QLabel("", dialog)
    note.setWordWrap(True)
    column.addWidget(note)
    buttons = pya.QWidget(dialog)
    row_ = pya.QHBoxLayout(buttons)
    row_.addStretch(1)
    cancel = pya.QPushButton("Cancel", buttons)
    add = pya.QPushButton("Add to schematic and layout", buttons)
    for b in (cancel, add):
        b.setAutoDefault(False)                 # Return in a field looks again, and never writes
        row_.addWidget(b)
    column.addWidget(buttons)

    def clear():
        for m in state["markers"]:
            m._destroy()
        state["markers"] = []

    def lengths(*_):
        mos = fill.kind(device.currentText) == "mos"
        length_name.setText("L (µm)" if mos else "Largest unit (µm)")
        length.setText("%g" % (mod.L_MOS if mos else mod.UNIT))

    def look(*_):
        """Plan again with what the fields say, and show it."""
        if state["busy"]:
            return
        state["busy"] = True
        clear()
        state["blocks"], problem = [], ""
        try:
            with working("Looking for space"):
                state["blocks"] = fill.plan(
                    places[area.currentIndex][1], device.currentText, number(length, "L"), number(gap, "spacing"),
                    number(side, "largest side"), number(target, "capacitance"), number(count, "blocks", True))
            problem = fill.problem(device.currentText, plus.currentText, minus.currentText)
        except (ValueError, LookupError, RuntimeError) as exc:
            problem = str(exc)
        finally:
            state["busy"] = False
        table.setRowCount(0)
        for r, b in enumerate(state["blocks"]):
            table.insertRow(r)
            for col, text in enumerate(("%.1f × %.1f" % (b.box.width(), b.box.height()),
                                        "%.1f, %.1f" % (b.box.left, b.box.bottom), "%.3g" % (b.C_fF / 1000),
                                        "%s, %s" % (b.device, b.text()))):
                table.setItem(r, col, pya.QTableWidgetItem(text))
            m = pya.Marker(v)
            m.set(b.box)
            m.color, m.line_width, m.dither_pattern = COLOUR, 2, 5
            state["markers"].append(m)
        n, pf = len(state["blocks"]), sum(b.C_fF for b in state["blocks"]) / 1000
        many = "s" if n != 1 else ""
        if problem:
            text = "⚠ %s" % problem
        elif not n:
            text = "No room for a block of %g pF or more here." % mod.LEAST
        else:
            text = ("%.3g pF. Adds %d device%s between %s and %s to %s, below what is drawn there, and %d block%s to "
                    "this cell. Nothing else in the schematic changes, and a copy of it as it is now is kept." % (
                        pf, n, many, plus.currentText, minus.currentText, sheet, n, many))
            try:
                wanted = number(target, "capacitance")
            except ValueError:
                wanted = 0
            if wanted and pf < wanted:
                text = "Only " + text
        note.setText(text)
        add.setEnabled(bool(n) and not problem)

    def accept(*_):
        look()                                  # a field just typed in counts
        if not add.isEnabled():
            return None
        blocks = state["blocks"]
        clear()
        def instances():
            return sorted((i.cell_index, str(i.dcplx_trans)) for i in fill.cell.each_inst())

        was = instances()
        v.transaction("Fill area with decaps")
        try:
            with working("Adding the decaps"):
                out = fill.apply(blocks, plus.currentText, minus.currentText)
        except (ValueError, LookupError, OSError, RuntimeError) as exc:
            ui._error("Fill area with decaps", "The schematic was not changed. %s%s" % (
                exc, "\n\nThe layout's update had begun: Undo takes it back." if instances() != was else ""))
            look()
            return None
        finally:
            v.commit()
        dialog.accept()
        ui.check(show_browser=False)
        ui.fill_report = "%s, %.3g pF, added to %s and placed.\n\n%s\nThe schematic as it was: %s\n\nTheir pins are " \
            "not wired yet: the flight lines show what to connect." % (
                ", ".join(out["added"]), out["C_fF"] / 1000, fill.sheet,
                "xschem shows the new sheet." if out["reloaded"] else
                "If the schematic is open in xschem, reload it there before changing anything (File > Reload).",
                out["backup"])
        if exec_dialog:
            pya.MessageBox.info("Fill area with decaps", ui.fill_report, pya.MessageBox.Ok)
        return out

    def changed(*_):
        lengths()
        look()

    lengths()
    device.currentIndexChanged = changed
    for c in (area, plus, minus):
        c.currentIndexChanged = look
    for e in (length, gap, target, side, count):
        e.editingFinished = look
    cancel.clicked = lambda *_: dialog.reject()
    add.clicked = accept
    dialog.finished = lambda *_: clear()
    look()
    ui.fill_widgets = dict(dialog=dialog, fill=fill, state=state, area=area, device=device, plus=plus, minus=minus,
                           length=length, gap=gap, target=target, side=side, count=count, table=table, note=note,
                           add=add, look=look, accept=accept, places=places)
    if exec_dialog:
        dialog.exec_()
    return dialog
