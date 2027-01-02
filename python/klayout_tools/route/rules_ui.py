"""KLayout GUI: "Net rules…" (RTE-7), the net classes of the linked schematic's constraint file as a table: which nets,
how wide, how far from other nets, how many cuts in a via. Only the net classes are written
(``schematic.constraints.with_net_classes``); the rest of the file stays as it is.
"""

import os

import pya

from klayout_tools.schematic import constraints

from . import priority

FIELDS = (("width", "Width (µm)"), ("spacing", "Spacing (µm)"), ("vias", "Cuts per via"))


def _number(text, kind):
    """The number in a field, None when it is empty, the text itself when it is none (the check says so)."""
    text = text.strip()
    if not text:
        return None
    try:
        v = float(text.replace(",", "."))
    except ValueError:
        return text
    return int(v) if kind == "vias" and v == int(v) else v


def dialog(view, sidecar, path, exec_dialog=True):
    """The dialog for the cell linked by ``sidecar`` with the constraint file ``path`` (there or not). Returns its
    widgets, with ``"classes"`` (what the table says), ``"add"``, ``"remove"`` and ``"accept"`` to call."""
    main = pya.Application.instance().main_window()
    text = ""
    if os.path.isfile(path):
        with open(path, newline="") as f:
            text = f.read()
    given = constraints.load(path).net_classes if text else {}
    nets = priority.nets(sidecar)
    d = pya.QDialog(main)
    d.setWindowTitle("Net rules")
    d.resize(760, 430)
    column = pya.QVBoxLayout(d)
    intro = pya.QLabel("Route all, Ctrl+click and Shift+click draw each net by its class: as wide, as far from other "
                       "nets and with as many via cuts as it says, and less only where there is no room. Empty: the "
                       "PDK's minimum. Check connectivity lists what is under a rule.", d)
    intro.setWordWrap(True)
    column.addWidget(intro)
    body = pya.QWidget(d)
    row = pya.QHBoxLayout(body)
    pool = pya.QListWidget(body)
    pool.setSelectionMode(pya.QAbstractItemView.ExtendedSelection)
    pool.setMaximumWidth(170)
    table = pya.QTableWidget(body)
    table.setColumnCount(2 + len(FIELDS))
    table.setHorizontalHeaderLabels(["Class", "Nets"] + [title for _, title in FIELDS])
    for col, wide in enumerate((80, 170, 85, 95, 90)):
        table.setColumnWidth(col, wide)
    table.horizontalHeader.setStretchLastSection(True)
    row.addWidget(pool)
    row.addWidget(table)
    column.addWidget(body)
    note = pya.QLabel("", d)
    note.setWordWrap(True)
    column.addWidget(note)
    buttons = pya.QWidget(d)
    line = pya.QHBoxLayout(buttons)
    made = {}
    for name, title in (("add", "New class with the selected nets"), ("remove", "Remove class"), (None, None),
                        ("cancel", "Cancel"), ("ok", "Save")):
        if name is None:
            line.addStretch(1)
            continue
        made[name] = pya.QPushButton(title, buttons)
        made[name].setAutoDefault(False)
        line.addWidget(made[name])
    column.addWidget(buttons)
    state = {"busy": False, "others": []}           # others: per row, the class's keys that have no column

    def put(name, rules):
        state["busy"] = True
        r = table.rowCount
        table.insertRow(r)
        cells = [name, ", ".join(rules.get("nets", []))] + ["%g" % rules[k] if k in rules else "" for k, _ in FIELDS]
        for col, value in enumerate(cells):
            table.setItem(r, col, pya.QTableWidgetItem(value))
        state["others"].append({k: v for k, v in rules.items() if k != "nets" and k not in dict(FIELDS)})
        state["busy"] = False

    def cell(r, col):
        item = table.item(r, col)
        return item.text.strip() if item is not None else ""

    def classes():
        """{class: rules} as the table has them. ValueError for two classes of one name or none."""
        out = {}
        for r in range(table.rowCount):
            name = cell(r, 0)
            if not name or name in out:
                raise ValueError("two classes are called %s" % name if name else "a class has no name")
            rules = {"nets": [n for n in cell(r, 1).replace(",", " ").split() if n]}
            for col, (key, _) in enumerate(FIELDS):
                value = _number(cell(r, 2 + col), key)
                if value is not None:
                    rules[key] = value
            rules.update(state["others"][r])
            before = given.get(name)                # the keys in the order of the file
            if before == rules:
                rules = before
            out[name] = rules
        return out

    def look(*_):
        """Say what is wrong with the table, or where it goes; the new text, or None."""
        if state["busy"]:
            return None
        used, new, problem = set(), None, ""
        try:
            now = classes()
            used = {n.upper() for rules in now.values() for n in rules["nets"]}
            known = {n.upper() for n in nets}
            strange = sorted(n for rules in now.values() for n in rules["nets"] if n.upper() not in known)
            new = constraints.with_net_classes(text, now)
            if strange:
                problem = "%s: no net of this schematic" % ", ".join(strange)
                new = None
        except constraints.ConstraintError as e:
            problem = "; ".join(e.problems)
        except ValueError as e:
            problem = str(e)
        pool.clear()
        for n in nets:
            if n.upper() not in used:
                pool.addItem(n)
        note.setText("⚠ %s" % problem if problem else "Save writes %s%s" % (path, "" if text else " (a new file)"))
        made["ok"].setEnabled(new is not None)
        return new

    def add(*_):
        picked = [item.text for item in pool.selectedItems()]
        names = {cell(r, 0) for r in range(table.rowCount)}
        name = next(n for n in ["power"] + ["class%d" % k for k in range(2, 1000)] if n not in names)
        put(name, {"nets": picked})
        look()

    def remove(*_):
        r = table.currentRow()
        if 0 <= r < table.rowCount:
            table.removeRow(r)
            del state["others"][r]
            look()

    def accept(*_):
        new = look()
        if new is None:
            return False
        there = ""
        if os.path.isfile(path):
            with open(path, newline="") as f:
                there = f.read()
        if there != text:
            note.setText("⚠ The file was changed in the meantime. Open this dialog again.")
            return False
        if new != text:
            with open(path, "w", newline="") as f:
                f.write(new)
        d.accept()
        return True

    for name, rules in given.items():
        put(name, rules)
    table.itemChanged = look
    made["add"].clicked = add
    made["remove"].clicked = remove
    made["cancel"].clicked = lambda *_: d.reject()
    made["ok"].clicked = accept
    look()
    out = dict(made, dialog=d, pool=pool, table=table, note=note, classes=classes, new=add, drop=remove, accept=accept,
               look=look)
    if exec_dialog:
        d.exec_()
    return out
