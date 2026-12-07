"""KLayout controls for the RTL edge pin tool and the background hardening run."""

from dataclasses import dataclass
import json
import math
import re
import time
from pathlib import Path

from klayout_tools import pdk as pdk_rules
import pya
from klayout_tools.core import sidecar

from . import blocks as rtl
from . import digital
from . import edge as edge_check   # ``edge`` is also a local name for a room side
from . import history

MODE = "sdl_rtl_pin"
RESIZE_MODE = "sdl_rtl_resize"
SUPPLY_MODE = "supply"   # the pin tool's arm: VPWR and VGND together on a strap pair (RTL-6)
STAGES = ("Synthesis", "Floorplan and PDN", "Placement and CTS", "Routing", "Signoff", "GDS import")
MILESTONES = ("Yosys.", "Floorplan|PDN", "Placement|CTS", "Routing", "StreamOut|DRC|LVS|STA", "Flow complete")


@dataclass
class Job:
    task: object
    work: object
    signature: tuple
    layout: object
    cell_index: int
    path: str
    stage: str = ""
    utilization: str = ""
    purpose: str = "harden"
    settings: dict = None
    started: float = 0
    cancel_at: float = 0
    milestone: int = 0
    search: dict = None
    comparison: dict = None


# menu item name -> core.actions ID
ACTION_IDS = {
    "sdl_rtl_resize": "rtl.resize", "sdl_rtl_settings": "rtl.settings", "sdl_rtl_estimate": "rtl.estimate",
    "sdl_rtl_compare_libraries": "rtl.compare_libraries",
    "sdl_rtl_preview_pdn": "rtl.preview_pdn", "sdl_rtl_suggest": "rtl.suggest", "sdl_rtl_search": "rtl.search_size",
    "sdl_rtl_apply_size": "rtl.apply_size", "sdl_rtl_pins": "rtl.place_pins", "sdl_rtl_preflight": "rtl.check_pins",
    "sdl_rtl_harden": "rtl.harden", "sdl_rtl_status": "rtl.status", "sdl_rtl_history": "rtl.history",
    "sdl_rtl_shrink": "rtl.shrink", "sdl_rtl_pdn": "rtl.pdn_setup", "sdl_rtl_openroad": "rtl.open_openroad",
}


def _delay_text(value):
    return "%g:%g" % tuple(value) if isinstance(value, (list, tuple)) else str(value)


def _delay_value(text):
    """A float, or [min, max] for "min:max"."""
    low, high = digital.delay_range(text.strip())
    return float(low) if low == high and ":" not in text else [float(low), float(high)]


_BIGGER_HINT = "Try larger sizes (a bigger scale), a longer clock period, or a lower utilization target."


def _record(fn, *args):
    # the history is a convenience: a folder that cannot be written never stops a run
    try:
        fn(*args)
    except OSError:
        pass


class RtlUI:
    def install(self):
        """Make and register the RTL actions (``core.actions``, ``ACTION_IDS``); ``commands`` maps each name to
        its handler, which takes an optional room path (the sidebar passes the selected room)."""
        from klayout_tools.core import actions
        items = [("sdl_rtl_resize", "Resize RTL room...", self.resize_room),
                 ("sdl_rtl_settings", "RTL block settings...", self.configure),
                 ("sdl_rtl_pdn", "Set up RTL power grid...", self.pdn_setup),
                 ("sdl_rtl_estimate", "Estimate RTL fit and preview PDN...", self.estimate),
                 ("sdl_rtl_compare_libraries", "Compare RTL library fit...", self.compare_libraries),
                 ("sdl_rtl_preview_pdn", "Preview generated RTL PDN...", self.generated_pdn),
                 ("sdl_rtl_suggest", "Suggest RTL size...", self.suggest),
                 ("sdl_rtl_search", "Find verified RTL size...", self.search_size),
                 ("sdl_rtl_shrink", "Shrink hardened RTL room...", self.shrink),
                 ("sdl_rtl_apply_size", "Apply RTL size suggestion...", self.apply_suggestion),
                 ("sdl_rtl_pins", "Place RTL pins...", self.place),
                 ("sdl_rtl_preflight", "Check RTL pins...", self.pin_preflight),
                 ("sdl_rtl_harden", "Harden RTL block...", self.harden),
                 ("sdl_rtl_status", "RTL hardening status", lambda path=None: self.status()),
                 ("sdl_rtl_history", "RTL run history...", self.run_history),
                 ("sdl_rtl_openroad", "Open hardened block in OpenROAD", self.open_openroad)]
        self.commands = {name: cb for name, _, cb in items}
        self._actions = []
        for name, title, cb in items:
            a = pya.Action()
            a.title = title
            a.on_triggered = cb
            actions.register(ACTION_IDS[name], a)
            self._actions.append(a)
        return self

    def __init__(self, sdl):
        self.sdl = sdl
        self.arm = None
        self.resume = None          # (room path, settings, purpose): the pin check to reopen after a pin is placed
        self.resize_target = None
        self.jobs = {}
        self.last = ""
        self.last_work = None
        self.estimates = {}
        self.markers = []
        self.preview = None
        self.panel = None
        self.timer = pya.QTimer(sdl.mw)
        self.timer.interval = 1000
        self.timer.timeout = self.poll
        self.factory = PinFactory(self)
        self.resize_factory = ResizeFactory(self)

    def context(self, view=None):
        if view is None:
            view, cv = self.sdl._view()
        else:
            cv = view.active_cellview()
        if view is None or cv.cell is None:
            return None
        layout = cv.layout()
        link = self.sdl.session.link(layout, self.sdl._path(cv), cv.cell)
        if link is None:
            return None
        return view, cv, layout, link["sidecar"], pdk_rules.get(link["pdk"])

    def choose(self, title, path):
        context = self.context()
        if context is None:
            self.sdl.mw.message("Import an RTL schematic into this cell first.", 5000)
            return None
        view, cv, layout, sc, table = context
        choices = {name: spec for name, spec in sc["instances"].items() if "rtl" in spec}
        if not choices:
            self.sdl.mw.message("This schematic has no RTL rooms.", 5000)
            return None
        path = path or self.sdl._room_of_selection(view, cv)
        if path not in choices:
            path = self.sdl._ask_room(choices, title)
        if path in choices:
            return view, cv, layout, sc, table, path
        return None

    def place(self, path=None):
        context = self.choose("Place RTL pins", path)
        if context is None:
            return
        view, cv, layout, sc, table, path = context
        try:
            if table.name != "sky130A":
                raise ValueError("RTL edge pin placement currently supports sky130A")
            box, inst, spec = rtl.room_instance(layout, cv.cell, sc, path)
            existing = rtl.planned_pins(layout, inst)
            directions = spec["rtl"]["directions"]
            group = "Bus or ordered group…"
            flip_group = "Flip placed ports or range to opposite edge…"
            flips = {}
            ports = {f"{name}  ·  {direction.lower()}  ·  {'placed' if name in existing else 'unplaced'}": name
                     for name, direction in directions.items()}
            buses = {}
            for name in directions:
                match = re.fullmatch(r"(.+)\[(-?\d+)\]", name)
                if match:
                    buses.setdefault(match[1], []).append((int(match[2]), name))
            rotations = {}                  # RTL-2: label -> (ports, clockwise)

            def edits(label, ordered):
                if all(bit in existing for bit in ordered):
                    flips[f"Flip {label} to opposite edge"] = ordered
                    rotations[f"Rotate {label} clockwise to the next edge"] = (ordered, True)
                    rotations[f"Rotate {label} counter-clockwise to the next edge"] = (ordered, False)
            for name, bits in buses.items():
                if len(bits) > 1:
                    ordered = [bit for _, bit in sorted(bits, reverse=True)]
                    ports[f"{name} · bus · {sum(bit in existing for bit in ordered)}/{len(bits)} placed"] = ",".join(ordered)
                    edits(name, ordered)
            for gname, members in rtl.pin_groups(spec).items():          # named groups kept with the room
                members = [m for m in members if m in directions]
                if members:
                    ports[f"group {gname} · {len(members)} ports · {sum(m in existing for m in members)} placed"] = \
                        ",".join(members)
                    edits(f"group {gname}", members)
            supply = "Supply pins VPWR, VGND on the power straps…"
            unsupply = "Remove supply pins (LibreLane draws the supplies)"
            rotate_group = "Rotate placed ports or range to the next edge…"
            spread = "Spread ports evenly along an edge…"
            save = "Save a named pin group…"
            choices = [group, *ports, *flips, *rotations, spread, save, supply]
            if existing:
                choices += [flip_group, rotate_group]
            if set(rtl.SUPPLIES) & set(existing):
                choices.append(unsupply)
            pick = pya.InputDialog.ask_item(f"RTL pins for {path}", "Port", choices, 0)
            if not pick:
                return
            if pick == supply:
                rtl.strap_pairs(box.width(), box.height(), spec["rtl"].get("settings") or {})   # a core ring: say so now
                self._arm_pins(context, list(rtl.SUPPLIES), SUPPLY_MODE, None, box)
                self.sdl.mw.message("Click near a strap pair on the room edge (top or bottom; sides with multilayer "
                                    "straps) to put VPWR and VGND on it. Esc cancels.", 10000)
                return
            if pick == unsupply:
                view.transaction(f"Remove RTL supply pins for {path}")
                try:
                    removed = rtl.clear_supply_pins(layout, cv.cell, sc, table, path)
                finally:
                    view.commit()
                self.sdl.check(show_browser=False)
                self.sdl.mw.message("Removed %s: LibreLane draws the supplies again." % ", ".join(removed), 8000)
                return
            if pick == save:
                gname = pya.InputDialog.ask_string("Named pin group", "Group name (an existing name is replaced; "
                                                   "empty ports delete it)", "")
                if not gname:
                    return
                current = ",".join(rtl.pin_groups(spec).get(gname, []))
                text = pya.InputDialog.ask_string("Named pin group", "Ports or ranges, in order", current)
                if text is None:
                    return
                rtl.save_group(spec, gname, rtl.expand_ports(text) if text.strip() else [])
                self.sdl.mw.message("Pin group %s %s; it is saved with the design." % (
                    gname, "saved" if text.strip() else "deleted"), 8000)
                return
            library = spec["rtl"].get("settings", {}).get("library", rtl.SCL)
            tracks = rtl.io_tracks(library)
            if pick in rotations or pick == rotate_group:
                if pick in rotations:
                    names, clockwise = rotations[pick]
                else:
                    text = pya.InputDialog.ask_string("Rotate RTL pins", "Placed ports or ranges on one edge", "")
                    if not text:
                        return
                    names = rtl.expand_ports(text)
                    way = pya.InputDialog.ask_item("Rotate RTL pins", "Direction",
                                                   ["Clockwise", "Counter-clockwise"], 0)
                    if not way:
                        return
                    clockwise = way == "Clockwise"
                view.transaction(f"Rotate RTL pins for {path}")
                try:
                    edge = rtl.rotate_pins(layout, cv.cell, sc, table, path, names, tracks, clockwise)
                finally:
                    view.commit()
                self.markers = []
                self.sdl.check(show_browser=False)
                rerun = " Harden again to update the block." if inst.cell.child_instances() else ""
                stale = edge_check.left_behind(layout, cv.cell, table.name, path)
                self.sdl.mw.message(f"Moved {len(names)} planned pins to the {edge} edge.{rerun}{stale}", 9000)
                return
            if pick == spread:
                text = pya.InputDialog.ask_string("Spread RTL pins", "Ports, ranges or a group name, in order "
                                                  "(left to right, bottom to top)", "")
                if not text:
                    return
                names = rtl.pin_groups(spec).get(text.strip()) or rtl.expand_ports(text)
                edge = pya.InputDialog.ask_item("Spread RTL pins", "Edge", ["bottom", "top", "left", "right"], 0)
                if not edge:
                    return
                view.transaction(f"Spread RTL pins for {path}")
                try:
                    rtl.spread_pins(layout, cv.cell, sc, table, path, names, edge, tracks)
                finally:
                    view.commit()
                self.markers = []
                self.sdl.check(show_browser=False)
                self.sdl.mw.message(f"Spread {len(names)} pins over the {edge} edge.", 8000)
                return
            if pick in flips or pick == flip_group:
                names = flips.get(pick)
                if names is None:
                    text = pya.InputDialog.ask_string("Flip RTL pins", "Placed ports or ranges on one edge", "")
                    if not text:
                        return
                    names = rtl.expand_ports(text)
                view.transaction(f"Flip RTL pins for {path}")
                try:
                    edge = rtl.flip_pins(layout, cv.cell, sc, table, path, names, tracks)
                finally:
                    view.commit()
                self.markers = []
                self.sdl.check(show_browser=False)
                rerun = " Harden again to update the block." if inst.cell.child_instances() else ""
                stale = edge_check.left_behind(layout, cv.cell, table.name, path)
                self.sdl.mw.message(f"Moved {len(names)} planned pins to the {edge} edge.{rerun}{stale}", 9000)
                return
            if pick == group:
                text = pya.InputDialog.ask_string("RTL pin group", "Ports or ranges, in order", "")
                if not text:
                    return
                names = rtl.expand_ports(text)
                if not set(names) <= directions.keys():
                    raise ValueError("The pin group contains names outside this RTL module")
                spacing = pya.InputDialog.ask_string("RTL pin group", "Spacing in tracks", "1")
                if not spacing:
                    return
                pitch = int(spacing)
                if pitch < 1:
                    raise ValueError("Pin group spacing must be at least one track")
            else:
                names, pitch = rtl.expand_ports(ports[pick]), 1
            self._arm_pins(context, names, pitch, tracks, box)
        except (RuntimeError, ValueError, OSError) as error:
            self.sdl._error("Place RTL pins", error)

    def _arm_pins(self, context, names, pitch, tracks, focus):
        view, cv, layout, _, _, path = context
        if view.mode_name() == MODE:
            view.switch_mode("select")
        self.arm = (view, layout, cv.cell.cell_index(), path, names, pitch, tracks)
        margin = max(2.0, max(focus.width(), focus.height()) * 0.1)
        view.zoom_box(focus.enlarged(margin, margin))
        view.switch_mode(MODE)
        if pitch != SUPPLY_MODE:
            self.sdl.mw.message("Click the room edge to place %s. Esc cancels." % ", ".join(names), 10000)

    def pin_preflight(self, path=None):
        context = self.choose("Check RTL pins", path)
        if context is None:
            return
        try:
            _, cv, layout, sc, _, path = context
            settings = sc["instances"][path]["rtl"].get("settings", {})
            self._walk_pins(context, settings)
        except (RuntimeError, ValueError, OSError) as error:
            self.sdl._error("Check RTL pins", error)

    def _walk_pins(self, context, settings, then=None, fixed=False):
        """The pin check, one problem after another: after an edge is repaired the check opens again at once,
        and after a pin is placed with the pin tool it opens again when the click is done (``resume``), until
        every pin is ready or the user cancels. ``then`` ("harden", "search") is the run that asked for the
        check: with every pin ready it goes on (after asking, when pins were fixed on the way). Returns True
        when the run may start now."""
        self.resume = None
        path = context[5]
        while True:
            result = self._pin_preflight(context, settings)
            if result == "again":
                fixed = True
                continue
            if result == "armed":
                self.resume = (path, settings, then)
                return False
            if result is not True:
                return False
            rows = len(rtl.planned_pins(context[2], rtl.room_instance(context[2], context[1].cell, context[3],
                                                                         path)[1]))
            if then is None:
                pya.MessageBox.info(f"RTL pins · {path}", f"All {rows} pins are ready.", pya.MessageBox.Ok)
                return True
            if not fixed:
                return True
            go = {"harden": "Harden now", "search": "Search sizes now"}.get(then, "Continue")
            return pya.InputDialog.ask_item(f"RTL pins · {path}", f"All {rows} pins are ready.",
                                            [go, "Not now"], 0) == go

    def resume_pins(self):
        """After the pin tool placed a pin the check asked for: open the check again (from a timer, once the
        click is done)."""
        if self.resume is None:
            return
        path, settings, then = self.resume
        self.resume = None
        context = self.choose("Check RTL pins", path)
        if context is None:
            return
        try:
            if self._walk_pins(context, settings, then, fixed=True) and then:
                self._start(path, settings, then)
        except (RuntimeError, ValueError, OSError) as error:
            self.sdl._error("Check RTL pins", error)

    def _pin_preflight(self, context, settings, blocking=False):
        """One round of the pin check: True when every pin is ready, "again" after an edge repair or a
        cancelled one, "armed" when the pin tool waits for a click, False when the user closed the list."""
        _, cv, layout, sc, table, path = context
        if table.name != "sky130A":
            raise ValueError("RTL pin preflight currently supports sky130A")
        library = settings.get("library", rtl.SCL)
        tracks = rtl.io_tracks(library)
        rows = rtl.pin_preflight(layout, cv.cell, sc, path, tracks)
        problems = sum(status != "Ready" for _, status, _ in rows)
        if not problems:
            return True
        title = f"RTL pins · {path} · {library}"
        ordered = sorted(rows, key=lambda row: row[1] == "Ready")
        choices = {f"{name} · {status}": (name, status, rect) for name, status, rect in ordered}
        groups = rtl.edge_repairs(layout, cv.cell, sc, path, tracks)
        repairs = {f"Move the {edge} edge's pins onto its tracks ({len(pins)})": edge
                   for edge, pins in sorted(groups.items())}
        pick = pya.InputDialog.ask_item(
            title, f"{problems} of {len(rows)} pins need attention. Pick an edge to move or a pin to place.",
            [*repairs, *choices], 0,
        )
        if pick in repairs:
            edge = repairs[pick]
            self._move_edge_pins(context, edge, tracks, groups[edge])
            return "again"
        if pick:
            name, status, rect = choices[pick]
            if status == "Ready":
                return "again"
            box, inst, _ = rtl.room_instance(layout, cv.cell, sc, path)
            if name in rtl.SUPPLIES:                # RTL-6: the two supplies go on a strap pair together
                self._arm_pins(context, list(rtl.SUPPLIES), SUPPLY_MODE, None, box)
                self.sdl.mw.message("Click near a strap pair on the room edge for VPWR and VGND; the pin check "
                                    "opens again after it. Esc stops.", 10000)
                return "armed"
            focus = box if rect is None else self._pin_focus(box, rect, rtl.planned_pins(layout, inst)[name][0])
            self._arm_pins(context, [name], 1, tracks, focus)
            self.sdl.mw.message("Click the room edge to place %s; the pin check opens again after it. Esc stops."
                                % name, 10000)
            return "armed"
        return False

    def _move_edge_pins(self, context, edge, tracks, original):
        view, cv, layout, sc, table, path = context
        proposed = rtl.preview_edge_repair(layout, cv.cell, sc, table, path, edge, tracks)
        focus = pya.DBox()
        markers = []
        for color, pins in ((0xff8050, original), (0x70e890, proposed)):
            for _, _, rect in pins:
                focus += rect
                marker = pya.Marker(view)
                marker.set(rect)
                marker.color = marker.frame_color = color
                markers.append(marker)
        try:
            view.zoom_box(focus.enlarged(2, 2))
            action = pya.InputDialog.ask_item(
                f"Move RTL pins · {path}",
                f"Move {len(proposed)} pins to the {edge} edge? Orange shows current pins, green shows the proposal. "
                "Check connectivity after applying.",
                ["Cancel", "Apply"], 0,
            )
            if action != "Apply":
                return
            view.transaction(f"Move RTL pins to {edge} edge")
            try:
                rtl.move_edge_pins(layout, cv.cell, sc, table, path, edge, tracks, proposed)
            finally:
                view.commit()
        finally:
            markers.clear()
        if self.preview is not None:
            self.markers = []
        remaining = sum(status != "Ready" for _, status, _ in rtl.pin_preflight(layout, cv.cell, sc, path, tracks))
        _, inst, _ = rtl.room_instance(layout, cv.cell, sc, path)
        rerun = " Harden again to update the block." if inst.cell.child_instances() else ""
        stale = edge_check.left_behind(layout, cv.cell, table.name, path)
        self.sdl.mw.message(f"Moved {len(proposed)} planned pins to the {edge} edge. "
                            f"{remaining} pins need attention.{rerun}{stale}", 9000)
        self.sdl.check(show_browser=False)

    @staticmethod
    def _pin_focus(box, rect, layer):
        at = rect.center()
        x = min(max(at.x, box.left), box.right)
        y = min(max(at.y, box.bottom), box.top)
        edges = ((pya.DPoint(box.left, y), pya.DPoint(box.right, y)) if layer == "met3" else
                 (pya.DPoint(x, box.bottom), pya.DPoint(x, box.top)))
        edge = min(edges, key=at.distance)
        return rect + pya.DBox(edge, edge)

    def resize_room(self, path=None):
        context = self.choose("Resize RTL room", path)
        if context is None:
            return
        view, cv, layout, sc, _, path = context
        try:
            box, _, _ = rtl.room_instance(layout, cv.cell, sc, path)
            self.resize_target = (view, layout, cv.cell.cell_index(), path)
            margin = max(box.width(), box.height()) * 0.1
            view.zoom_box(box.enlarged(margin, margin))
            view.switch_mode(RESIZE_MODE)
            self.sdl.mw.message("Drag a room edge or corner. Esc exits RTL resize.", 10000)
        except (RuntimeError, ValueError) as error:
            self.sdl._error("Resize RTL room", error)

    @staticmethod
    def _key(layout, cv, path):
        return id(layout), cv.cell.cell_index(), path

    def settings_dialog(self, path=None, context=None, for_comparison=False):
        context = context or self.choose("RTL block settings", path)
        if context is None:
            return None
        view, cv, layout, sc, table, path = context
        if table.name != "sky130A" and not for_comparison:
            raise ValueError("RTL settings currently support sky130A")
        box, _, spec = rtl.room_instance(layout, cv.cell, sc, path)
        defaults = spec["rtl"].get("settings") or {}
        dialog = pya.QDialog(self.sdl.mw)
        title = "Compare RTL library fit" if for_comparison else "RTL block settings"
        dialog.setWindowTitle(f"{title} · {path}")
        column = pya.QVBoxLayout(dialog)
        scroll = pya.QScrollArea(dialog)
        content = pya.QWidget(scroll)
        form = pya.QFormLayout(content)
        scroll.setWidget(content)
        scroll.setWidgetResizable(True)
        column.addWidget(scroll)

        def field(label, value):
            widget = pya.QLineEdit(str(value), dialog)
            form.addRow(label, widget)
            return widget

        if not for_comparison:
            library = pya.QComboBox(dialog)
            installed = rtl.libraries()
            choices = [name for name, missing in installed.items() if not missing]
            choices.sort(key=lambda name: name != rtl.SCL)
            selected = defaults.get("library", rtl.SCL)
            if selected not in choices:
                choices.insert(0, selected)
            library.addItems(choices)
            library.setCurrentIndex(library.findText(selected))
            form.addRow("Standard-cell library", library)
            label = pya.QLabel("HD, HDLL, HS, LS and MS passed the encoder's fixed-pin hardening run.", content)
            label.setWordWrap(True)
            form.addRow(label)
            unavailable = [name for name, missing in installed.items() if missing]
            if unavailable:
                label = pya.QLabel("Missing required views: " + ", ".join(unavailable), dialog)
                label.setWordWrap(True)
                form.addRow(label)
        clock = pya.QComboBox(dialog)
        inputs = [name for name, direction in spec["rtl"]["directions"].items() if direction == "INPUT"]
        clock.addItems(inputs)
        clock.setCurrentIndex(max(0, clock.findText(defaults.get("clock", "clk"))))
        form.addRow("Clock input", clock)
        period = field("Clock period (ns)", defaults.get("period", 20))
        in_delay = field("Input delay (ns, or min:max)", _delay_text(defaults.get("input_delay", 2)))
        out_delay = field("Output delay (ns, or min:max)", _delay_text(defaults.get("output_delay", 2)))
        load = field("Output load (pF)", defaults.get("load", ""))
        slew = field("Input slew (ns)", defaults.get("slew", ""))
        for widget in (load, slew):
            widget.setPlaceholderText("not set")
        port_timing = pya.QPlainTextEdit(dialog)
        port_timing.setPlainText(defaults.get("port_timing", ""))
        port_timing.setPlaceholderText("One line per port or bus, e.g.\ncode[3:0] output_delay=1:3 load=0.02\n"
                                       "clk slew=0.05")
        port_timing.setMaximumHeight(90)
        form.addRow("Port timing overrides", port_timing)
        pnr_sdc = field("Expert P&R SDC file", defaults.get("pnr_sdc", ""))
        signoff_sdc = field("Expert signoff SDC file", defaults.get("signoff_sdc", ""))
        for widget in (pnr_sdc, signoff_sdc):
            widget.setPlaceholderText("generated")

        def timing():
            return dict(clock=clock.currentText, period=period.text, input_delay=_delay_value(in_delay.text),
                        output_delay=_delay_value(out_delay.text), port_timing=port_timing.toPlainText(),
                        **{k: float(w.text) for k, w in (("load", load), ("slew", slew)) if w.text.strip()},
                        **{k: w.text.strip() for k, w in (("pnr_sdc", pnr_sdc), ("signoff_sdc", signoff_sdc))
                           if w.text.strip()})
        left, bottom = field("Left (µm)", box.left), field("Bottom (µm)", box.bottom)
        right, top = field("Right (µm)", box.right), field("Top (µm)", box.top)
        if for_comparison:
            for widget in (left, bottom, right, top):
                widget.setReadOnly(True)
        layer_defaults = {"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]} if table.name == "sky130A" else {}
        extra = dict(defaults.get("extra", layer_defaults))
        pdn = pya.QComboBox(dialog)
        pdn.addItems(["Vertical straps", "Multilayer straps", "Multilayer ring"])
        pdn.setCurrentIndex(2 if extra.get("PDN_CORE_RING") else int(bool(extra.get("PDN_MULTILAYER"))))
        form.addRow("Power grid", pdn)
        dimensions = {
            "LEFT_MARGIN_MULT": "Left margin (sites)", "RIGHT_MARGIN_MULT": "Right margin (sites)",
            "BOTTOM_MARGIN_MULT": "Bottom margin (rows)", "TOP_MARGIN_MULT": "Top margin (rows)",
            "PDN_VWIDTH": "Vertical strap width (µm)", "PDN_VSPACING": "Vertical strap spacing (µm)",
            "PDN_VPITCH": "Vertical strap pitch (µm)", "PDN_VOFFSET": "Vertical strap offset (µm)",
            "PDN_HWIDTH": "Horizontal strap width (µm)", "PDN_HSPACING": "Horizontal strap spacing (µm)",
            "PDN_HPITCH": "Horizontal strap pitch (µm)", "PDN_HOFFSET": "Horizontal strap offset (µm)",
        }
        overrides = {key: field(label, extra.pop(key, "")) for key, label in dimensions.items()}
        for widget in overrides.values():
            widget.setPlaceholderText("PDK default")
        reserve = field("Placement reserve (%)", defaults.get("reserve", 15))
        target = field("Suggested-size target utilization (%)", defaults.get("target", 45))
        advanced = field("Additional LibreLane settings (JSON)", json.dumps({
            k: v for k, v in extra.items() if k not in ("PDN_CORE_RING", "PDN_MULTILAYER")}))
        sdc = pya.QPushButton("Preview SDC", dialog)
        sdc.clicked = lambda *_: self._preview_sdc(spec, timing)
        form.addRow(sdc)
        buttons = pya.QHBoxLayout()
        for label, callback in (("Cancel", dialog.reject), ("Compare" if for_comparison else "Save", dialog.accept)):
            button = pya.QPushButton(label, dialog)
            button.clicked = lambda *_, callback=callback: callback()
            buttons.addWidget(button)
        column.addLayout(buttons)
        dialog.resize(570, 620)
        if not dialog.exec_():
            return None
        extra = json.loads(advanced.text)
        if not isinstance(extra, dict):
            raise ValueError("Additional LibreLane settings must be a JSON object")
        rtl.validate_extra(extra)
        for key, widget in overrides.items():
            if widget.text.strip():
                value = float(widget.text)
                if not math.isfinite(value) or value < 0 or ("WIDTH" in key or "PITCH" in key) and value == 0:
                    raise ValueError(f"Invalid value for {dimensions[key]}")
                extra[key] = value
        if pdn.currentIndex:
            extra["PDN_MULTILAYER"] = True
        if pdn.currentIndex == 2:
            extra["PDN_CORE_RING"] = True
        settings = dict(timing(), period=float(period.text), extra=extra,
                        reserve=float(reserve.text), target=float(target.text))
        if not settings["port_timing"].strip():
            del settings["port_timing"]
        for key in ("pnr_sdc", "signoff_sdc"):
            if key in settings and not Path(settings[key]).is_file():
                raise ValueError(f"SDC file not found: {settings[key]}")
        if not for_comparison:
            settings["library"] = library.currentText
            rtl.io_tracks(settings["library"])
        rtl.timing_sdc(spec, settings)
        if not 0 <= settings["reserve"] < 100 or not 0 < settings["target"] <= 100:
            raise ValueError("Enter a reserve from 0 to below 100% and a target above 0 to 100%")
        if for_comparison:
            return settings
        x0, y0, x1, y1 = map(lambda w: float(w.text), (left, bottom, right, top))
        if x0 >= x1 or y0 >= y1:
            raise ValueError("Right and top must exceed left and bottom")
        edited = pya.DBox(x0, y0, x1, y1)
        if edited != box:
            view.transaction(f"Resize RTL room {path}")
            try:
                rtl.resize(layout, cv.cell, sc, path, edited, table.grid)
            finally:
                view.commit()
        spec["rtl"]["settings"] = settings
        self.clear_preview()          # the settings reach the sidecar when the design is saved (PLT-5)
        return settings

    def configure(self, path=None):
        try:
            return self.settings_dialog(path)
        except (RuntimeError, ValueError, OSError, TypeError) as error:
            self.sdl._error("RTL block settings", error)

    def open_openroad(self, path=None):
        """The room's accepted run opened in the OpenROAD GUI, to inspect the block; a separate window."""
        import subprocess
        context = self.choose("Open hardened block in OpenROAD", path)
        if context is None:
            return None
        _, cv, layout, sc, _, path = context
        try:
            run = rtl.resolve(self.sdl._path(cv), sc["instances"][path]["rtl"].get("run"))
            if not run:
                raise ValueError("The block has not been hardened yet")
            command, folder = rtl.openroad_gui(run)
            with (folder / "openroad_gui.log").open("w") as log:
                subprocess.Popen(command, cwd=folder, stdout=log, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, start_new_session=True)
        except (RuntimeError, ValueError, OSError) as error:
            self.sdl._error("Open hardened block in OpenROAD", error)
            return None
        self.sdl.mw.message(f"Opening {path} in OpenROAD ({folder})", 8000)
        return command

    # -- the power grid, drawn (RTL-14) ------------------------------------------------------------------
    PDN_STYLES = ("Vertical straps (met4)", "Straps both ways (met4 and met5)", "Core ring and straps")
    PDN_KEYS = ("PDN_MULTILAYER", "PDN_CORE_RING", "PDN_VWIDTH", "PDN_HWIDTH", "PDN_VSPACING", "PDN_HSPACING",
                "PDN_VPITCH", "PDN_HPITCH", "PDN_VOFFSET", "PDN_HOFFSET", "PDN_CORE_RING_VWIDTH",
                "PDN_CORE_RING_HWIDTH", "PDN_CORE_RING_VSPACING", "PDN_CORE_RING_HSPACING", "PDN_CORE_RING_VOFFSET",
                "PDN_CORE_RING_HOFFSET", "LEFT_MARGIN_MULT", "RIGHT_MARGIN_MULT", "TOP_MARGIN_MULT",
                "BOTTOM_MARGIN_MULT")

    def pdn_setup(self, path=None):
        """A simple power-grid dialog: the room's outline, core area, pins and straps drawn as the few settings
        that matter change; saved as the room's LibreLane PDN settings."""
        context = self.choose("Set up RTL power grid", path)
        if context is None:
            return None
        try:
            return self._pdn_dialog(context)
        except (RuntimeError, ValueError, OSError) as error:
            self.sdl._error("Set up RTL power grid", error)
            return None

    def _pdn_dialog(self, context, exec_dialog=True):
        _, cv, layout, sc, table, path = context
        if table.name != "sky130A":
            raise ValueError("The RTL power grid set-up currently supports sky130A")
        box, inst, spec = rtl.room_instance(layout, cv.cell, sc, path)
        settings = dict(spec["rtl"].get("settings") or {})
        library = settings.get("library", rtl.SCL)
        defaults = rtl.pdn_defaults(library)
        start = dict(defaults)
        start.update(settings.get("extra") or {})
        origin = pya.DVector(box.left, box.bottom)
        pins = [(name, layer, rect.moved(inst.dtrans.disp - origin))
                for name, (layer, rect, _) in rtl.planned_pins(layout, inst).items()]

        dialog = pya.QDialog(self.sdl.mw)
        dialog.setWindowTitle(f"RTL power grid · {path} · {box.width():g} × {box.height():g} µm")
        row = pya.QHBoxLayout(dialog)
        left = pya.QWidget(dialog)
        column = pya.QVBoxLayout(left)
        controls = pya.QWidget(left)
        form = pya.QFormLayout(controls)
        column.addWidget(controls)
        row.addWidget(left)
        picture = pya.QLabel(dialog)
        picture.setMinimumSize(440, 440)
        row.addWidget(picture)
        style = pya.QComboBox(controls)
        style.addItems(list(self.PDN_STYLES))
        style.setCurrentIndex(2 if start.get("PDN_CORE_RING") else int(bool(start.get("PDN_MULTILAYER"))))
        form.addRow("Power grid", style)
        fields = {}

        def number(label, key, low, high, step, decimals=2):
            spin = pya.QDoubleSpinBox(controls)
            spin.setDecimals(decimals)
            spin.setRange(low, high)
            spin.setSingleStep(step)
            spin.setValue(float(start[key]))
            spin.setSuffix(" µm" if decimals else "")
            form.addRow(label, spin)
            fields[key] = spin
            return spin
        number("Strap width", "PDN_VWIDTH", 0.1, 50, 0.1)
        number("Strap pair spacing", "PDN_VSPACING", 0.0, 50, 0.1)
        number("Strap pitch", "PDN_VPITCH", 1, 1000, 1)
        number("First strap offset", "PDN_VOFFSET", 0, 1000, 0.5)
        ring = [number("Ring width", "PDN_CORE_RING_VWIDTH", 0.1, 50, 0.1),
                number("Ring spacing", "PDN_CORE_RING_VSPACING", 0.0, 50, 0.1),
                number("Ring offset from core", "PDN_CORE_RING_VOFFSET", 0, 100, 0.5)]
        side = number("Side margins (sites of %g µm)" % defaults["site"][0], "LEFT_MARGIN_MULT", 0, 500, 1, 0)
        rows = number("Top and bottom margins (rows of %g µm)" % defaults["site"][1], "BOTTOM_MARGIN_MULT",
                      0, 100, 1, 0)
        status = pya.QLabel(left)
        status.setWordWrap(True)
        status.setMinimumWidth(360)
        column.addWidget(status)
        column.addStretch(1)

        def chosen():
            """The settings as LibreLane keys, both directions sharing the strap values."""
            out = {"PDN_MULTILAYER": style.currentIndex >= 1, "PDN_CORE_RING": style.currentIndex == 2}
            for axis in "VH":
                out[f"PDN_{axis}WIDTH"] = fields["PDN_VWIDTH"].value
                out[f"PDN_{axis}SPACING"] = fields["PDN_VSPACING"].value
                out[f"PDN_{axis}PITCH"] = fields["PDN_VPITCH"].value
                out[f"PDN_{axis}OFFSET"] = fields["PDN_VOFFSET"].value
                out[f"PDN_CORE_RING_{axis}WIDTH"] = ring[0].value
                out[f"PDN_CORE_RING_{axis}SPACING"] = ring[1].value
                out[f"PDN_CORE_RING_{axis}OFFSET"] = ring[2].value
            out["LEFT_MARGIN_MULT"] = out["RIGHT_MARGIN_MULT"] = int(side.value)
            out["TOP_MARGIN_MULT"] = out["BOTTOM_MARGIN_MULT"] = int(rows.value)
            return out

        def redraw(*_):
            for spin in ring:
                spin.setEnabled(style.currentIndex == 2)
            plan = rtl.pdn_plan(box.width(), box.height(), chosen(), library)
            picture.setPixmap(pya.QPixmap.fromImage(self._pdn_picture(plan, pins, 440)))
            core = plan["core"]
            text = ("Core %.2f × %.2f µm, %d strap shapes." % (core.width(), core.height(), len(plan["straps"]))
                    if core is not None else "")
            clash = sorted({name for name, layer, rect in pins for metal, strap in plan["straps"]
                            if metal == layer and rect.overlaps(strap) and name not in rtl.SUPPLIES})
            notes = plan["warnings"] + (["Straps cross pins: " + ", ".join(clash)] if clash else [])
            status.setText(text + ("\n" + "\n".join(notes) if notes else "\nNo problems seen."))
        style.currentIndexChanged = redraw
        for spin in fields.values():
            spin.valueChanged = redraw

        def reset(*_):
            style.setCurrentIndex(2 if defaults.get("PDN_CORE_RING") else int(bool(defaults.get("PDN_MULTILAYER"))))
            for key, spin in fields.items():
                spin.setValue(float(defaults[key]))
        bar = pya.QWidget(left)
        buttons = pya.QHBoxLayout(bar)
        for label, callback in (("PDK defaults", reset), ("Cancel", dialog.reject), ("Save", dialog.accept)):
            button = pya.QPushButton(label, bar)
            button.clicked = lambda *_, callback=callback: callback()
            buttons.addWidget(button)
        column.addWidget(bar)
        redraw()
        self.pdn_widgets = dict(style=style, fields=fields, ring=ring, status=status, picture=picture,
                                chosen=chosen, dialog=dialog)
        if not exec_dialog:
            return None
        if not dialog.exec_():
            return None
        return self._save_pdn(spec, settings, chosen(), defaults)

    def _save_pdn(self, spec, settings, chosen, defaults):
        """The power-grid choices kept on the room as LibreLane settings: only what differs from the PDK."""
        extra = {k: v for k, v in (settings.get("extra") or {}).items() if k not in self.PDN_KEYS}
        for key, value in chosen.items():
            if isinstance(value, bool):
                if value != bool(defaults.get(key)):
                    extra[key] = value
            elif abs(float(value) - float(defaults.get(key, value))) > 1e-9:
                extra[key] = value
        rtl.validate_extra(extra)
        spec["rtl"]["settings"] = dict(settings, extra=extra)
        self.clear_preview()          # reaches the sidecar when the design is saved (PLT-5)
        self.sdl.mw.message("RTL power grid saved for the room: %s" % (
            ", ".join("%s %s" % kv for kv in sorted(extra.items()) if kv[0] in self.PDN_KEYS) or "PDK defaults"),
            10000)
        return extra

    @staticmethod
    def _pdn_picture(plan, pins, size):
        """The room drawn to ``size`` pixels: outline, core (green), straps and ring (amber met4, orange met5),
        pins (blue met2, red met3)."""
        image = pya.QImage(size, size, pya.QImage.Format_ARGB32)
        image.fill(pya.QColor(32, 32, 36))
        die = plan["die"]
        margin = 24
        scale = min((size - 2 * margin) / die.width(), (size - 2 * margin) / die.height())

        def rect(b):
            return pya.QRectF(margin + b.left * scale, size - margin - b.top * scale,
                              max(b.width() * scale, 2), max(b.height() * scale, 2))
        p = pya.QPainter(image)
        p.setPen(pya.QPen(pya.QColor(220, 220, 220)))
        p.setBrush(pya.QBrush(pya.QColor(0, 0, 0, 0)))
        p.drawRect(rect(die))
        if plan["core"] is not None:
            p.setPen(pya.QPen(pya.QColor(90, 200, 120)))
            p.setBrush(pya.QBrush(pya.QColor(90, 200, 120, 50)))
            p.drawRect(rect(plan["core"]))
        for layer, strap in plan["straps"]:
            color = pya.QColor(240, 180, 40, 170) if layer == "met4" else pya.QColor(240, 110, 40, 170)
            p.setPen(pya.QPen(color))
            p.setBrush(pya.QBrush(color))
            p.drawRect(rect(strap))
        for _, layer, pin in pins:
            color = pya.QColor(80, 150, 255) if layer == "met2" else pya.QColor(255, 80, 80)
            p.setPen(pya.QPen(color))
            p.setBrush(pya.QBrush(color))
            p.drawRect(rect(pin))
        p.setPen(pya.QPen(pya.QColor(200, 200, 200)))
        p.drawText(pya.QPointF(margin, 16), "room  core (green)  met4 / met5 straps  met2 / met3 pins")
        p.end()
        return image

    def _preview_sdc(self, spec, timing):
        try:
            settings = timing()
            text = rtl.timing_sdc(spec, settings)
            for key, stage in (("pnr_sdc", "P&R"), ("signoff_sdc", "signoff")):
                if settings.get(key):
                    text = f"# {stage} uses the expert file {settings[key]} instead of this\n" + text
            self._show_text("Generated SDC", text)
        except ValueError as error:
            self.sdl._error("Timing constraints", error)

    def harden(self, path=None, settings=None):
        return self._start(path, settings, "harden")

    def estimate(self, path=None):
        return self._start(path, None, "estimate")

    def compare_libraries(self, path=None):
        title = "Compare RTL library fit"
        context = self.choose(title, path)
        if context is None:
            return
        _, cv, layout, sc, table, path = context
        key = self._key(layout, cv, path)
        if key in self.jobs:
            self.status()
            return
        try:
            box, _, spec = rtl.room_instance(layout, cv.cell, sc, path)
            parent = sidecar.work_dir(self.sdl._path(cv))
            installed = rtl.libraries(table.name)
            rows = {}
            pending = []
            settings = spec["rtl"].get("settings")
            if any(not missing for missing in installed.values()) and not settings:
                settings = self.settings_dialog(context=context, for_comparison=True)
                if settings is None:
                    return
            for library, missing in installed.items():
                if missing:
                    detail = missing if isinstance(missing, str) else "\n".join(map(str, missing))
                    rows[library] = ("Missing required views", detail)
                    continue
                # Work folders are made when each estimate starts, so a cancelled comparison leaves none behind.
                pending.append((dict(settings, library=library), box, spec, parent))
            job = Job(None, None, (), layout, cv.cell.cell_index(), path, purpose="library comparison",
                      comparison={"pending": pending, "rows": rows, "size": (box.width(), box.height()),
                                  "pdk": table.name})
            if self._next_library(job):
                self.jobs[key] = job
                self.timer.start()
                self.status()
            else:
                self._show_library_comparison(job)
        except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
            self.sdl._error(title, error)

    @staticmethod
    def _next_library(job):
        pdk = job.comparison["pdk"]
        while job.comparison["pending"]:
            job.settings, box, spec, parent = job.comparison["pending"].pop(0)
            library = job.settings["library"]
            try:
                job.work, config = rtl.prepare_estimate(box, spec, parent, job.settings, pdk=pdk)
                job.signature = rtl.estimate_key(box, spec, job.settings)
            except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
                job.comparison["rows"][library] = (f"Failed: {error}", "")
                continue
            _record(history.start, job.work, job.path, job.purpose, job.settings, job.signature)
            try:
                job.task = rtl.launch(config, library, "OpenROAD.Floorplan", pdk=pdk)
            except (RuntimeError, ValueError, OSError) as error:
                job.comparison["rows"][library] = (f"Failed: {error}", "")
                _record(history.finish, job.work, "failed", str(error))
                continue
            job.started = time.monotonic()
            job.stage, job.utilization, job.milestone = "", "", 0
            return True
        return False

    def _finish_library(self, job, code):
        library = job.settings["library"]
        log = str(job.work / "run.log")
        self.last_work = job.work
        try:
            if job.cancel_at:
                rtl.cancel(job.task, force=True)
                job.comparison["rows"][library] = ("Cancelled", log)
                for settings, *_ in job.comparison["pending"]:
                    job.comparison["rows"][settings["library"]] = ("Skipped after cancellation", "")
                _record(history.finish, job.work, "cancelled")
                return False
            if code:
                raise ValueError(self.reason(job.work))
            result = rtl.read_estimate(job.work)
            area, core = result["area"], result["core_area"]
            utilization = f"{area / core:.1%}" if core > 0 else "—"
            config = result["config"]
            job.comparison["rows"][library] = (
                f"{area:>9.2f}  {core:>9.2f}  {utilization:>11}  "
                f"{config.get('PLACE_SITE') or '—':<10}  {config.get('DEFAULT_CORNER') or '—'}", log)
            _record(history.finish, job.work, "previewed")
        except (RuntimeError, OSError, ValueError, KeyError, StopIteration, TypeError) as error:
            job.comparison["rows"][library] = (f"Failed: {error}", log)
            _record(history.finish, job.work, "failed", str(error))
        return self._next_library(job)

    def _show_library_comparison(self, job):
        width, height = job.comparison["size"]
        title = f"RTL library fit · {job.path}"
        rows = job.comparison["rows"]
        library_width = max(22, max(map(len, rows), default=0))
        lines = [f"{job.comparison['pdk']} · Room {width:g} × {height:g} µm. Each estimate stops after floorplanning.",
                 "Check the library's supply voltage before using it in a mixed-signal design.", "",
                 f"{'Library':<{library_width}}  {'Cell µm²':>9}  {'Core µm²':>9}  {'Utilization':>11}  {'Site':<10}  Corner"]
        for library, (result, _) in sorted(rows.items()):
            lines.append(f"{library:<{library_width}}  {result}")
        lines.extend(f"\n{library}\n{detail}" for library, (_, detail) in sorted(rows.items()) if detail)
        self.last = f"{title} · comparison finished"
        self._show_text(title, "\n".join(lines), monospace=True)

    def generated_pdn(self, path=None):
        return self._start(path, None, "pdn")

    def suggest(self, path=None):
        return self._start(path, None, "suggest")

    def search_size(self, path=None):
        return self._start(path, None, "search")

    def shrink(self, path=None):
        """After hardening: try smaller rooms with the pins moved inwards, each a full LibreLane run, smallest
        first; the smallest that passes can be applied at once with its verified block (no second harden)."""
        context = self.choose("Shrink hardened RTL room", path)
        if context is None:
            return None
        _, cv, layout, sc, _, path = context
        try:
            _, inst, spec = rtl.room_instance(layout, cv.cell, sc, path)
            if not inst.cell.child_instances():
                raise ValueError("Harden the block first: shrinking starts from a hardened room")
        except (RuntimeError, ValueError) as error:
            self.sdl._error("Shrink hardened RTL room", error)
            return None
        moves = {"Move pins in proportionally (keep their spacing ratios)": "proportional",
                 "Pack pins closer (minimum track spacing, may change routing more)": "packed"}
        pick = pya.InputDialog.ask_item("Shrink hardened RTL room", "How should the pins move inwards?", list(moves), 0)
        if not pick:
            return None
        raw = pya.InputDialog.ask_string("Shrink hardened RTL room",
                                         "Sizes to try, as percentages of each side (smallest first wins)",
                                         "60,70,80,90")
        if not raw:
            return None
        try:
            scales = [float(item.strip()) / 100 for item in raw.split(",") if item.strip()]
        except ValueError:
            self.sdl._error("Shrink hardened RTL room", "Enter percentages such as 60,70,80,90")
            return None
        return self._start(path, spec["rtl"].get("settings") or None, "shrink", shrink=(scales, moves[pick]))

    def _apply_shrink(self, context, path, result):
        """The shrink's verified candidate made the block: room resized, pins moved, its GDS imported."""
        view, cv, layout, sc, table, path = context
        view.transaction(f"Shrink RTL room {path}")
        try:
            metrics = rtl.accept_candidate(layout, cv.cell, sc, table, path, result["work"], result["die"],
                                           result["pins"], self.sdl._path(cv))
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            self.sdl._error("Shrink hardened RTL room", error)
            return None
        finally:
            view.commit()
        self.clear_preview()
        die = result["die"]
        self.last = (f"{path} shrunk to {die.width():.2f} × {die.height():.2f} µm with its verified block. "
                     "Route all reconnects the analog wires to moved pins.")
        self.sdl.mw.message(self.last, 15000)
        self.sdl.check(show_browser=False)
        return metrics

    def _start(self, path, settings, purpose, shrink=None):
        context = self.choose("Harden RTL block", path)
        if context is None:
            return
        view, cv, layout, sc, table, path = context
        key = self._key(layout, cv, path)
        if key in self.jobs:
            self.status()
            return
        try:
            spec = sc["instances"][path]
            settings = settings if settings is not None else self.settings_dialog(context=context)
            if settings is None:
                return None
            if purpose in {"harden", "search", "shrink"} and not self._walk_pins(context, settings,
                                                                                    then=purpose):
                return None
            filename = self.sdl._path(cv)
            parent = sidecar.work_dir(filename)
            search = None
            if purpose == "shrink":
                scales, packing = shrink
                signature, candidates, rejected = rtl.prepare_shrink(
                    layout, cv.cell, sc, table, path, scales, parent, settings, packing)
                if not candidates:
                    raise ValueError("No smaller size fits the pins. " + " · ".join(rejected))
                first, *pending = candidates
                work, config, _, _ = first
                search = dict(candidate=first, pending=pending, failures=rejected,
                              module=spec["model"], table=table, result=None)
                stop = None
            elif purpose == "search":
                raw = pya.InputDialog.ask_string("Find a verified RTL size",
                                                  "Try up to five linear size percentages", "85,95,100")
                if not raw:
                    return None
                scales = [float(item.strip()) / 100 for item in raw.split(",")]
                signature, candidates, rejected = rtl.prepare_candidates(
                    layout, cv.cell, sc, table, path, scales, parent, settings)
                if not candidates:
                    raise ValueError("No candidate fits the pin plan. " + " · ".join(rejected))
                first, *pending = candidates
                work, config, _, _ = first
                search = dict(candidate=first, pending=pending, failures=rejected,
                              module=spec["model"], table=table, result=None)
                stop = None
            elif purpose == "harden":
                work, config, signature = rtl.prepare_run(layout, cv.cell, sc, table, path, parent, settings)
                stop = None
            else:
                box, _, _ = rtl.room_instance(layout, cv.cell, sc, path)
                signature = rtl.estimate_key(box, spec, settings)
                target = settings.get("target", 45) if purpose == "suggest" else None
                work, config = rtl.prepare_estimate(box, spec, parent, settings, target)
                stop = "OpenROAD.GeneratePDN" if purpose == "pdn" else "OpenROAD.Floorplan"
            task = rtl.launch(config, settings.get("library", rtl.SCL), stop)
            self.jobs[key] = Job(task, work, signature, layout, cv.cell.cell_index(), path, purpose=purpose,
                                 settings=settings, started=time.monotonic(), search=search)
            spec["rtl"]["settings"] = settings
            size = (search["candidate"][2].width(), search["candidate"][2].height()) if search else None
            _record(history.start, work, path, purpose, settings, signature, size)
            self.last = f"{purpose.capitalize()} · {path}"
            self.last_work = work
            self.sdl.mw.message(self.last, 10000)
            self.timer.start()
            self.status()
            return work
        except (RuntimeError, ValueError, OSError, TypeError) as error:
            self.sdl._error("Harden RTL block", error)
            return None

    @staticmethod
    def reason(work):
        """A failed run's error in plain words (``rtl.explain_failure``), one line."""
        try:
            with (work / "run.log").open(errors="replace") as log:
                found = rtl.explain_failure(log.read())
        except OSError:
            return "LibreLane failed (no log)"
        return found["headline"].rstrip(".")

    def _show_failure(self, job, code):
        """The error dialog for a failed run: what went wrong, what to do, LibreLane's own message, the log."""
        log = job.work / "run.log"
        try:
            with log.open(errors="replace") as stream:
                found = rtl.explain_failure(stream.read())
        except OSError:
            found = {"headline": "LibreLane failed (exit %s)." % code, "advice": "", "step": None, "detail": None}
        box = pya.QMessageBox(self.sdl.mw)
        box.setIcon(pya.QMessageBox.Warning)
        box.setWindowTitle(f"Harden RTL block · {job.path}")
        box.setText(found["headline"])
        box.setInformativeText(found["advice"])
        details = []
        if found["step"]:
            details.append("LibreLane step: " + found["step"])
        if found["detail"]:
            details.append("Error: " + found["detail"])
        details.append("Log: %s" % log)
        box.setDetailedText("\n".join(details))
        box.exec_()

    @staticmethod
    def tail(work):
        with (work / "run.log").open("rb") as log:
            log.seek(max(0, log.seek(0, 2) - 16384))
            return log.read().decode(errors="replace")

    def poll(self):
        view = self.sdl.mw.current_view()
        for key, job in list(self.jobs.items()):
            code = job.task.poll()
            if code is None:
                if job.cancel_at and time.monotonic() - job.cancel_at >= 5:
                    rtl.cancel(job.task, force=True)
                try:
                    stage = re.findall(r"Running '([^']+)'", self.tail(job.work))
                except OSError:
                    continue
                if stage and stage[-1] != job.stage:
                    job.stage = stage[-1]
                    for i, pattern in enumerate(MILESTONES):
                        if re.search(pattern, job.stage) and (i != 4 or job.milestone >= 3):
                            job.milestone = max(job.milestone, i)
                    if not job.utilization:
                        self._utilization(job)
                    self.last = f"{job.path}: {job.stage}{job.utilization}"
                    self.sdl.mw.message(self.last, 8000)
                continue
            if job.comparison is not None:
                if not self._finish_library(job, code):
                    del self.jobs[key]
                    self._show_library_comparison(job)
                continue
            if job.search and not job.cancel_at:
                if not job.search["result"]:
                    if self._advance_search(job, code):
                        continue
                    if not job.search["result"]:
                        self.last = "No candidate passed. " + " · ".join(job.search["failures"])
                        self.last_work = job.work
                        del self.jobs[key]
                        if not job.cancel_at:
                            pya.MessageBox.warning(
                                f"Find a verified RTL size · {job.path}",
                                "No size passed:\n\n" + "\n".join(
                                    "• " + f.split(". Log:")[0] for f in job.search["failures"])
                                + "\n\n" + _BIGGER_HINT, pya.MessageBox.Ok)
                        continue
                code = 0
            self.last_work = job.work
            if code or job.cancel_at:
                if job.cancel_at:
                    rtl.cancel(job.task, force=True)
                self.last = (f"Cancelled {job.path}. Log: {job.work / 'run.log'}" if job.cancel_at else
                             f"{job.path}: {self.reason(job.work)}. Log: {job.work / 'run.log'}")
                _record(history.finish, job.work, "cancelled" if job.cancel_at else "failed", self.last)
                self.sdl.mw.message(self.last, 15000)
                del self.jobs[key]
                if not job.cancel_at:
                    self._show_failure(job, code)
                continue
            if view is None or view.is_transacting():
                continue
            context = self.context(view)
            if context is None:
                continue
            _, cv, layout, sc, table = context
            if layout != job.layout or cv.cell.cell_index() != job.cell_index:
                continue
            del self.jobs[key]
            if job.purpose != "harden":
                try:
                    box, _, spec = rtl.room_instance(layout, cv.cell, sc, job.path)
                    settings = spec["rtl"].get("settings", job.settings)
                    if job.search:
                        if rtl._snapshot(layout, cv.cell, sc, job.path)[2] != job.signature or settings != job.settings:
                            raise ValueError("Inputs changed during the search")
                        result = job.search["result"]
                        result["source_snapshot"] = job.signature
                        job.signature = rtl.estimate_key(box, spec, settings)
                    else:
                        if rtl.estimate_key(box, spec, settings) != job.signature:
                            raise ValueError("Inputs changed during the estimate")
                        result = rtl.read_estimate(job.work)
                        if job.purpose == "pdn":
                            result["generated_pdn"] = rtl.read_generated_pdn(job.work)
                    self.estimates[key] = (job.signature, result, job.purpose)
                    self._show_preview(box, result, job.settings, view, job.path)
                    self.preview = (key, box, result, job.settings, job.purpose)
                    if job.search:
                        self.last = "Smallest verified candidate tested. " + self.last
                    if job.purpose == "shrink":
                        found = job.search["result"]
                        old = box.width() * box.height()
                        new = found["die"].width() * found["die"].height()
                        prompt = (f"{found['die'].width():.2f} × {found['die'].height():.2f} µm passed "
                                  f"({new / old:.0%} of the area). Apply it with its verified block? Moved pins may "
                                  "need their analog wiring rerouted.")
                        if pya.InputDialog.ask_item(f"Shrink hardened RTL room · {job.path}", prompt,
                                                    ["Apply", "Not now"], 0) == "Apply":
                            self._apply_shrink(self.choose("Shrink hardened RTL room", job.path), job.path, found)
                    _record(history.finish, job.work, "previewed")
                except (RuntimeError, OSError, ValueError, KeyError, StopIteration, TypeError, AttributeError) as error:
                    self.markers = []
                    self.preview = None
                    self.last = f"Could not preview {job.path}: {error}. Log: {job.work / 'run.log'}"
                    _record(history.finish, job.work, "failed", self.last)
                continue
            view.transaction(f"Import hardened RTL {job.path}")
            try:
                if sc["instances"][job.path]["rtl"].get("settings", job.settings) != job.settings:
                    raise ValueError("RTL block settings changed during hardening")
                metrics = rtl.accept_run(layout, cv.cell, sc, table, job.path, job.work, job.signature,
                                         self.sdl._path(cv))
                slack = metrics.get("timing__setup__ws")
                hold = metrics.get("timing__hold__ws")
                timing = f" Worst setup slack {slack:.3f} ns." if isinstance(slack, (int, float)) else ""
                timing += f" Worst hold slack {hold:.3f} ns." if isinstance(hold, (int, float)) else ""
                self.last = (f"{job.path} hardened.{timing} Routing, DRC and LVS passed."
                             f"{edge_check.left_behind(layout, cv.cell, table.name, job.path)} "
                             f"Log: {job.work / 'run.log'}")
                _record(history.finish, job.work, "accepted")
            except (RuntimeError, ValueError, OSError, KeyError) as error:
                self.last = f"Could not import hardened {job.path}: {error}. Log: {job.work / 'run.log'}"
                _record(history.finish, job.work, "failed", self.last)
            finally:
                view.commit()
            self.sdl.mw.message(self.last, 15000)
            self.sdl.check(show_browser=False)
        if not self.jobs:
            if self.preview is None:
                self.timer.stop()
        self._update_preview(view)
        self._refresh_panel()

    @staticmethod
    def _advance_search(job, code):
        search = job.search
        work, _, die, pins = search["candidate"]
        try:
            if code:
                raise ValueError(RtlUI.reason(work))
            _, _, metrics = rtl.verified_output(work, search["module"], search["table"], die, pins)
            if any(metrics.get(key, -1) < 0 for key in ("timing__setup__ws", "timing__hold__ws")):
                raise ValueError("setup or hold timing failed")
            search["result"] = dict(rtl.read_estimate(work), pins=pins, work=work)
        except (RuntimeError, OSError, ValueError, TypeError, KeyError, StopIteration) as error:
            search["failures"].append(f"{die.width():.3f} × {die.height():.3f}: {error}. Log: {work / 'run.log'}")
            _record(history.finish, work, "failed", str(error))
            if search["pending"]:
                search["candidate"] = search["pending"].pop(0)
                job.work, config, next_die, _ = search["candidate"]
                try:
                    job.task = rtl.launch(config, job.settings.get("library", rtl.SCL))
                    _record(history.start, job.work, job.path, job.purpose, job.settings, job.signature,
                            (next_die.width(), next_die.height()))
                    job.stage, job.utilization, job.milestone = "", "", 0
                    return True
                except (RuntimeError, OSError, ValueError) as failure:
                    search["failures"].append(str(failure))
        return False

    def run_history(self, path=None):
        """RTL-8: the room's runs, newest first, and the last two compared (or two picked by number)."""
        context = self.choose("RTL run history", path)
        if context is None:
            return
        view, cv, layout, sc, table, path = context
        filename = self.sdl._path(cv)
        records = history.runs(sidecar.work_dir(filename), path) if filename else []
        lines = []
        for i, record in enumerate(records):
            lines.append("%d. %s" % (i + 1, history.table([record]).replace("\n", "\n   ")))
        text = "\n".join(lines) or ("No runs recorded for this room." if filename else
                                     "No runs: the layout is not saved yet, and runs live in its work folder.")
        if len(records) >= 2:
            raw = pya.InputDialog.ask_string(
                "RTL run history", "%d runs of %s. Compare which two (older, newer)?" % (len(records), path),
                "2,1") if len(records) > 2 else "2,1"
            if raw:
                try:
                    a, b = (records[int(x) - 1] for x in raw.split(","))
                    text += "\n\nComparison\n" + history.compare(a, b)
                except (ValueError, IndexError):
                    text += "\n\n(Give two run numbers, such as 2,1.)"
        self._show_text("RTL run history: " + path, text)

    def status(self):
        if self.panel is None:
            self.panel = pya.QDialog(self.sdl.mw)
            self.panel.setWindowTitle("RTL run status")
            layout = pya.QVBoxLayout(self.panel)
            self.stage_label = pya.QLabel("", self.panel)
            self.stage_label.setWordWrap(True)
            layout.addWidget(self.stage_label)
            self.progress = pya.QProgressBar(self.panel)
            layout.addWidget(self.progress)
            self.log_label = pya.QLabel("", self.panel)
            self.log_label.setWordWrap(True)
            layout.addWidget(self.log_label)
            log = pya.QPushButton("View log", self.panel)
            log.clicked = lambda *_: self._show_log()
            layout.addWidget(log)
            clear = pya.QPushButton("Clear floorplan preview", self.panel)
            clear.clicked = lambda *_: self.clear_preview()
            layout.addWidget(clear)
            self.cancel_button = pya.QPushButton("Cancel current run", self.panel)
            self.cancel_button.clicked = lambda *_: self._cancel_current()
            layout.addWidget(self.cancel_button)
            self.panel.resize(450, 180)
        self._refresh_panel()
        self.panel.show()

    def _current_job(self):
        return next(reversed(self.jobs.values()), None)

    def _refresh_panel(self):
        if self.panel is None:
            return
        job = self._current_job()
        if job:
            stage = job.stage or "starting"
            if job.cancel_at:
                stage = "cancelling"
            elif job.comparison is None and job.task.poll() == 0:
                stage = "waiting for the original layout cell"
            run = f"{job.path} · {job.settings['library']}" if job.comparison is not None else job.path
            self.stage_label.setText(f"{run} · {stage}{job.utilization} · {time.monotonic() - job.started:.0f} s")
            self.progress.setRange(0, len(STAGES) if job.stage and job.purpose == "harden" else 0)
            self.progress.setValue(job.milestone)
            self.progress.setFormat(f"{STAGES[job.milestone]} · %v/%m stages")
        else:
            self.stage_label.setText(self.last or "No RTL runs")
            self.progress.hide()
        if job:
            self.progress.show()
        work = job.work if job else self.last_work
        self.log_label.setText(str(work / "run.log") if work else "")
        self.cancel_button.setEnabled(bool(job and job.task.poll() is None and not job.cancel_at))

    def _show_log(self):
        job = self._current_job()
        work = job.work if job else self.last_work
        if work:
            self._show_text("LibreLane log", self.tail(work))

    def _show_text(self, title, text, monospace=False):
        dialog = pya.QDialog(self.sdl.mw)
        dialog.setWindowTitle(title)
        layout = pya.QVBoxLayout(dialog)
        output = pya.QPlainTextEdit(dialog)
        if monospace:
            output.setFont(pya.QFont("monospace"))
        output.setReadOnly(True)
        output.setPlainText(text)
        layout.addWidget(output)
        dialog.resize(800, 500)
        dialog.exec_()

    def _cancel_current(self):
        job = self._current_job()
        if job and job.task.poll() is None:
            job.cancel_at = time.monotonic()
            rtl.cancel(job.task)
            self._refresh_panel()

    def clear_preview(self):
        self.preview = None
        self.markers = []

    def _update_preview(self, view):
        if self.preview is None:
            return
        key, previous, base, settings, purpose = self.preview
        ctx = self.context(view) if view is not None else None
        if ctx is None:
            self.markers = []
            return
        _, cv, layout, sc, _ = ctx
        if self._key(layout, cv, key[2]) != key:
            self.markers = []
            return
        try:
            current, _, _ = rtl.room_instance(layout, cv.cell, sc, key[2])
            if current == previous and self.markers:
                return
            result = base
            resized = current.width() != previous.width() or current.height() != previous.height()
            if purpose in {"estimate", "pdn"} and resized:
                die = pya.DBox(0, 0, current.width(), current.height())
                core = rtl.preview_core(die, base["config"])
                result = dict(base, die=die, core=core, core_area=core.area())
                result.pop("generated_pdn", None)
            self._show_preview(current, result, settings, view, key[2])
            self.preview = (key, current, result, settings, purpose)
        except (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            self.markers = []
            self.last = f"Preview unavailable · {error}"

    def _show_preview(self, box, result, settings, view, path):
        offset = pya.DVector(box.left, box.bottom)
        self.markers = []
        generated = result.get("generated_pdn")
        straps = generated if generated is not None else rtl.pdn_preview(result["core"], result["config"])
        for color, rects in [(0xffffff, [result["die"]]), (0x60cf80, [result["core"]]),
                             (0xffb34f, [rect for _, rect in straps])]:
            for rect in rects:
                marker = pya.Marker(view)
                marker.set(rect.moved(offset))
                marker.color = marker.frame_color = color
                self.markers.append(marker)
        usable = rtl.usable_core_area(result["core"], result["config"])
        ratio = result["area"] / usable if usable > 0 else float("inf")
        reserve = settings.get("reserve", 15) / 100
        self.last = (f"Estimated {result['die'].width():.3f} × {result['die'].height():.3f} µm · "
                     f"{result['area']:.2f} µm² mapped / {result['core_area']:.2f} µm² core "
                     f"({usable:.2f} µm² usable, {ratio:.1%}); "
                     f"{usable * reserve:.2f} µm² placement reserve ({reserve:.0%}).")
        if result["config"].get("DEFAULT_CORNER"):
            self.last += f" Nominal corner {result['config']['DEFAULT_CORNER']}."
        if ratio > 1:
            self.last += f" Mapped cells exceed the usable core by {result['area'] - usable:.2f} µm²."
        elif ratio + reserve > 1:
            needed = result["area"] / (1 - reserve) - usable
            self.last += f" About {needed:.2f} µm² more usable core would meet the reserve."
        if not straps or any(not rect.inside(result["die"]) for _, rect in straps):
            self.last += " Check power grid fit."
        layers = ", ".join(sorted({layer for layer, _ in straps}))
        label = "Nominal" if generated is None else "Generated"
        self.last += f" Preview: die white, core green, {label.lower()} PDN amber ({layers or 'no straps'})."
        context = self.context(view)
        if context is not None:
            _, cv, layout, sc, _ = context
            _, inst, _ = rtl.room_instance(layout, cv.cell, sc, path)
            if "pins" in result:
                pins = [(pin.name, pin.layer, pin.box) for pin in result["pins"]]
            else:
                pins = [(n, layer, rect.moved(inst.dtrans.disp - offset))
                        for n, (layer, rect, _) in rtl.planned_pins(layout, inst).items()]
            conflicts = [name for name, layer, pad in pins
                         if any(layer == metal and pad.overlaps(rect) for metal, rect in straps)]
            if conflicts:
                self.last += " Power preview intersects: " + ", ".join(conflicts) + "."

    def apply_suggestion(self, path=None):
        context = self.choose("Apply RTL size suggestion", path)
        if context is None:
            return
        view, cv, layout, sc, table, path = context
        try:
            box, inst, spec = rtl.room_instance(layout, cv.cell, sc, path)
            result = self.estimates.get(self._key(layout, cv, path))
            if result and result[2] == "shrink" and result[0] == rtl.estimate_key(box, spec, spec["rtl"]["settings"]):
                if rtl._snapshot(layout, cv.cell, sc, path)[2] != result[1]["source_snapshot"]:
                    raise ValueError("Pins changed since the shrink was verified: shrink again")
                self._apply_shrink(context, path, result[1])
                return
            if not result or result[2] not in {"suggest", "search"} or result[0] != rtl.estimate_key(
                    box, spec, spec["rtl"]["settings"]):
                raise ValueError("Run Suggest RTL size with the current settings first")
            candidate = result[1]
            if result[2] == "search" and rtl._snapshot(layout, cv.cell, sc, path)[2] != candidate["source_snapshot"]:
                raise ValueError("Pins changed since the verified size search")
            if rtl.planned_pins(layout, inst):
                prompt = ("Apply the proposed rectangle and pin positions? Changed pins may need analog rewiring."
                          if result[2] == "search" else
                          "Apply the proposed rectangle? Pins that move off an edge or track will need re-placement.")
                if pya.InputDialog.ask_item("Apply RTL size", prompt, ["Cancel", "Apply"], 0) != "Apply":
                    return
            die = result[1]["die"].moved(pya.DVector(box.left, box.bottom))
            view.transaction(f"Apply RTL size suggestion for {path}")
            try:
                rtl.resize(layout, cv.cell, sc, path, die, table.grid)
                if result[2] == "search":
                    rtl.apply_candidate_pins(layout, cv.cell, sc, table, path, candidate["pins"])
            finally:
                view.commit()
            self.clear_preview()
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            self.sdl._error("Apply RTL size", error)

    @staticmethod
    def _utilization(job):
        run = job.work / "runs" / "harden"
        synthesis = next(run.glob("*-yosys-synthesis/state_out.json"), None)
        floorplan = next(run.glob("*-openroad-floorplan/state_out.json"), None)
        if synthesis is not None and floorplan is not None:
            try:
                area = rtl.digital.initial_utilization(synthesis, floorplan)
            except (OSError, ValueError, KeyError):
                return
            job.utilization = f" · {area:.1%} initial utilization"
            if area > 1:
                job.utilization += " (synthesized area exceeds core)"


class PinTool(pya.Plugin):
    def __init__(self, ui, view):
        super().__init__()
        self.ui, self.view = ui, view
        self.markers = []

    def activated(self):
        self.set_cursor(pya.Cursor.Cross)

    def deactivated(self):
        self.markers = []
        if self.ui.arm is not None and self.ui.arm[0] == self.view:
            self.ui.arm = None

    # No drag_cancel: KLayout calls it on every view plugin, active or not
    # (on any tool switch, too), so switching mode there leaves no other tool
    # usable. Esc arrives here only while this tool is active.
    def key_event(self, key, buttons):
        if key == 0x01000000:
            self.ui.resume = None
            self.view.switch_mode("select")
            return True
        return False

    def inputs(self):
        arm = self.ui.arm
        context = self.ui.context(self.view)
        if arm is None or context is None:
            return None
        view, cv, layout, sc, table = context
        if view != arm[0] or layout != arm[1] or cv.cell.cell_index() != arm[2]:
            return None
        return layout, cv.cell, sc, table, *arm[3:]

    def mouse_moved_event(self, point, buttons, prio):
        if not prio:
            return False
        self.markers = []
        inputs = self.inputs()
        if inputs is None:
            return False
        layout, top, sc, table, path, names, pitch, tracks = inputs
        try:
            box, _, spec = rtl.room_instance(layout, top, sc, path)
            origin = pya.DVector(box.left, box.bottom)
            if pitch == SUPPLY_MODE:
                settings = spec["rtl"].get("settings") or {}
                straps = rtl.strap_pairs(box.width(), box.height(), settings)
                for pair in straps["vertical"] + straps["horizontal"]:      # where the grid's straps run
                    for strap in pair:
                        marker = pya.Marker(self.view)
                        marker.set(strap.moved(origin))
                        marker.color = marker.frame_color = 0xf0b428
                        marker.dither_pattern = 9
                        self.markers.append(marker)
                pins = rtl.supply_pin_pair(box, table, settings, point - origin)
            else:
                pins = rtl.edge_pins(box, table, tracks, point, names, pitch)
            for _, _, rect in pins:
                marker = pya.Marker(self.view)
                marker.set(rect.moved(origin))
                marker.color = marker.frame_color = 0xffd000
                self.markers.append(marker)
        except (RuntimeError, ValueError) as error:
            if pitch == SUPPLY_MODE:
                self.ui.sdl.mw.message(str(error), 5000)
        return True

    def mouse_click_event(self, point, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
            self.ui.resume = None
            self.view.switch_mode("select")
            return True
        if not buttons & pya.ButtonState.LeftButton:
            return False
        inputs = self.inputs()
        if inputs is None:
            return False
        layout, top, sc, table, path, names, pitch, tracks = inputs
        self.view.transaction(f"Place RTL pins for {path}")
        try:
            if pitch == SUPPLY_MODE:
                rtl.place_supply_pins(layout, top, sc, table, path, point)
            else:
                rtl.place_pins(layout, top, sc, table, path, names, point, pitch, tracks)
        except (RuntimeError, ValueError) as error:
            self.ui.sdl.mw.message(str(error), 10000)
            return True
        finally:
            self.view.commit()
        self.view.switch_mode("select")
        if self.ui.preview is not None:
            self.ui.markers = []
        stale = edge_check.left_behind(layout, top, table.name, path)
        if stale:
            self.ui.sdl.mw.message("Placed RTL pins for %s.%s" % (path, stale), 9000)
        self.ui.sdl.check(show_browser=False)
        if self.ui.resume is not None:          # the pin check asked for this pin: back to it, after this click
            timer = self.ui.resume_timer = pya.QTimer(self.ui.sdl.mw)
            timer.singleShot = True
            timer.interval = 0
            timer.timeout = self.ui.resume_pins
            timer.start()
        return True


class PinFactory(pya.PluginFactory):
    def __init__(self, ui):
        super().__init__()
        self.ui = ui
        self.register(-997, MODE, "RTL Pins")

    def create_plugin(self, manager, root, view):
        return PinTool(self.ui, view)


class ResizeTool(pya.Plugin):
    """Drag edges of the proposal while the accepted macro stays anchored."""

    def __init__(self, ui, view):
        super().__init__()
        self.ui, self.view = ui, view
        self.drag = None
        self.marker = None

    def activated(self):
        self.set_cursor(pya.Cursor.Cross)

    def drag_cancel(self):
        self.drag = self.marker = None

    def deactivated(self):
        self.drag_cancel()

    def key_event(self, key, buttons):
        if key != 0x01000000:
            return False
        self.drag_cancel()
        self.view.switch_mode("select")
        return True

    def _context(self):
        target = self.ui.resize_target
        context = self.ui.context(self.view)
        if target is None or context is None:
            return None
        view, cv, layout, sc, table = context
        if (view, layout, cv.cell.cell_index()) != target[:3]:
            return None
        return layout, cv.cell, sc, table, target[3]

    def mouse_button_pressed_event(self, point, buttons, prio):
        if not prio or not buttons & pya.ButtonState.LeftButton:
            return False
        context = self._context()
        if context is None:
            return False
        layout, top, sc, table, path = context
        try:
            box, _, _ = rtl.room_instance(layout, top, sc, path)
        except (RuntimeError, ValueError):
            return False
        tolerance = min(max(self.view.box().width(), self.view.box().height()) * 0.015,
                        min(box.width(), box.height()) * 0.25)
        if not box.enlarged(tolerance, tolerance).contains(point):
            return False
        horizontal = min((0, 2), key=lambda i: abs(point.x - (box.left, box.right)[i // 2]))
        vertical = min((1, 3), key=lambda i: abs(point.y - (box.bottom, box.top)[i // 2]))
        bounds = (box.left, box.bottom, box.right, box.top)
        edges = tuple(i for i, coordinate in ((horizontal, point.x), (vertical, point.y))
                      if abs(coordinate - bounds[i]) <= tolerance)
        if not edges:
            return False
        self.drag = (bounds, edges, table.grid, point)
        return True

    def _candidate(self, point):
        bounds, edges, grid, start = self.drag
        bounds = list(bounds)
        for i in edges:
            delta = point.x - start.x if i % 2 == 0 else point.y - start.y
            coordinate = bounds[i] + delta
            bounds[i] = round(round(coordinate / grid) * grid, 9)
        if bounds[0] >= bounds[2] or bounds[1] >= bounds[3]:
            return None
        return pya.DBox(*bounds)

    def mouse_moved_event(self, point, buttons, prio):
        if not prio or self.drag is None:
            return False
        self.marker = None
        candidate = self._candidate(point)
        if candidate is not None:
            self.marker = pya.Marker(self.view)
            self.marker.set(candidate)
            self.marker.color = self.marker.frame_color = 0xffd000
            self.ui.sdl.mw.message(f"RTL room: {candidate.width():.3f} × {candidate.height():.3f} µm", 2000)
        return True

    def mouse_button_released_event(self, point, buttons, prio):
        if self.drag is None:
            return False
        context = self._context()
        candidate = self._candidate(point)
        self.drag_cancel()
        if context is None or candidate is None:
            return True
        layout, top, sc, table, path = context
        self.view.transaction(f"Resize RTL room {path}")
        try:
            rtl.resize(layout, top, sc, path, candidate, table.grid)
        except (RuntimeError, ValueError) as error:
            self.ui.sdl.mw.message(str(error), 10000)
            return True
        finally:
            self.view.commit()
        try:
            spec = sc["instances"][path]
            tracks = rtl.io_tracks(spec["rtl"].get("settings", {}).get("library", rtl.SCL))
            rows = rtl.pin_preflight(layout, top, sc, path, tracks)
            count = sum(status != "Ready" for _, status, _ in rows)
            message = (f"{count} of {len(rows)} RTL pins need attention. Use Check RTL pins."
                       if count else f"All {len(rows)} RTL pins are ready.")
            self.ui.sdl.mw.message(message, 6500)
        except (RuntimeError, ValueError, OSError) as error:
            self.ui.sdl.mw.message(f"RTL pin preflight: {error}", 6500)
        return True


class ResizeFactory(pya.PluginFactory):
    def __init__(self, ui):
        super().__init__()
        self.ui = ui
        self.register(-996, RESIZE_MODE, "Resize RTL Room")

    def create_plugin(self, manager, root, view):
        return ResizeTool(self.ui, view)
