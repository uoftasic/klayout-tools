"""KLayout controls for the RTL edge pin tool and the background hardening run."""

from dataclasses import dataclass
import json
import math
import re
import time

import pdk_rules
import pya

from . import rtl

MODE = "sdl_rtl_pin"
RESIZE_MODE = "sdl_rtl_resize"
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


class RtlUI:
    def __init__(self, sdl):
        self.sdl = sdl
        self.arm = None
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
            ports = {f"{name}  ·  {direction.lower()}  ·  {'placed' if name in existing else 'unplaced'}": name
                     for name, direction in directions.items()}
            buses = {}
            for name in directions:
                match = re.fullmatch(r"(.+)\[(-?\d+)\]", name)
                if match:
                    buses.setdefault(match[1], []).append((int(match[2]), name))
            for name, bits in buses.items():
                if len(bits) > 1:
                    ordered = [bit for _, bit in sorted(bits, reverse=True)]
                    ports[f"{name} · bus · {sum(bit in existing for bit in ordered)}/{len(bits)} placed"] = ",".join(ordered)
            pick = pya.InputDialog.ask_item(f"RTL pins for {path}", "Port", [group, *ports], 0)
            if not pick:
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
            library = spec["rtl"].get("settings", {}).get("library", rtl.SCL)
            self._arm_pins(context, names, pitch, rtl.io_tracks(library), box)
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
        self.sdl.mw.message("Click the room edge to place %s. Esc cancels." % ", ".join(names), 10000)

    def pin_preflight(self, path=None):
        context = self.choose("Check RTL pins", path)
        if context is None:
            return
        try:
            _, cv, layout, sc, _, path = context
            settings = sc["instances"][path]["rtl"].get("settings", {})
            self._pin_preflight(context, settings)
        except (RuntimeError, ValueError, OSError) as error:
            self.sdl._error("Check RTL pins", error)

    def _pin_preflight(self, context, settings, blocking=False):
        _, cv, layout, sc, table, path = context
        if table.name != "sky130A":
            raise ValueError("RTL pin preflight currently supports sky130A")
        library = settings.get("library", rtl.SCL)
        tracks = rtl.io_tracks(library)
        rows = rtl.pin_preflight(layout, cv.cell, sc, path, tracks)
        problems = sum(status != "Ready" for _, status, _ in rows)
        if blocking and not problems:
            return True
        title = f"RTL pins · {path} · {library}"
        if not problems:
            pya.MessageBox.info(title, f"All {len(rows)} pins are ready.", pya.MessageBox.Ok)
            return True
        ordered = sorted(rows, key=lambda row: row[1] == "Ready")
        choices = {f"{name} · {status}": (name, status, rect) for name, status, rect in ordered}
        groups = rtl.edge_repairs(layout, cv.cell, sc, path, tracks)
        repairs = {f"Move pins to resized {edge} edge ({len(pins)})": edge for edge, pins in sorted(groups.items())}
        pick = pya.InputDialog.ask_item(
            title, f"{problems} of {len(rows)} pins need attention. Pick an edge to move or a pin to place.",
            [*repairs, *choices], 0,
        )
        if pick in repairs:
            edge = repairs[pick]
            self._move_edge_pins(context, edge, tracks, groups[edge])
            return False
        if pick:
            name, status, rect = choices[pick]
            if status != "Ready":
                box, inst, _ = rtl.room_instance(layout, cv.cell, sc, path)
                focus = box if rect is None else self._pin_focus(box, rect, rtl.planned_pins(layout, inst)[name][0])
                self._arm_pins(context, [name], 1, tracks, focus)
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
        self.sdl.mw.message(f"Moved {len(proposed)} planned pins to the {edge} edge. "
                            f"{remaining} pins need attention.{rerun}", 6500)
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

    def settings_dialog(self, path=None, context=None):
        context = context or self.choose("RTL block settings", path)
        if context is None:
            return None
        view, cv, layout, sc, table, path = context
        if table.name != "sky130A":
            raise ValueError("RTL settings currently support sky130A")
        box, _, spec = rtl.room_instance(layout, cv.cell, sc, path)
        defaults = spec["rtl"].get("settings") or {}
        dialog = pya.QDialog(self.sdl.mw)
        dialog.setWindowTitle(f"RTL block settings · {path}")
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

        library = pya.QComboBox(dialog)
        installed = rtl.libraries()
        choices = [name for name, missing in installed.items() if not missing]
        choices.sort(key=lambda name: name != rtl.SCL)
        library.addItems(choices)
        library.setCurrentIndex(max(0, library.findText(defaults.get("library", rtl.SCL))))
        form.addRow("Standard-cell library", library)
        form.addRow(pya.QLabel("HD is qualified for hardening. Other installed libraries are experimental.", content))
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
        in_delay = field("Input delay (ns)", defaults.get("input_delay", 2))
        out_delay = field("Output delay (ns)", defaults.get("output_delay", 2))
        left, bottom = field("Left (µm)", box.left), field("Bottom (µm)", box.bottom)
        right, top = field("Right (µm)", box.right), field("Top (µm)", box.top)
        extra = dict(defaults.get("extra", {"RT_MAX_LAYER": "met4", "CLOCK_WIRE_RC_LAYERS": ["met4"]}))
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
        sdc.clicked = lambda *_: self._preview_sdc(spec, clock.currentText, period.text, in_delay.text, out_delay.text)
        form.addRow(sdc)
        buttons = pya.QHBoxLayout()
        for label, callback in (("Cancel", dialog.reject), ("Save", dialog.accept)):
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
        settings = dict(library=library.currentText, clock=clock.currentText, period=float(period.text),
                        input_delay=float(in_delay.text), output_delay=float(out_delay.text), extra=extra,
                        reserve=float(reserve.text), target=float(target.text))
        rtl.io_tracks(settings["library"])
        rtl.timing_sdc(spec, settings)
        if not 0 <= settings["reserve"] < 100 or not 0 < settings["target"] <= 100:
            raise ValueError("Enter a reserve from 0 to below 100% and a target above 0 to 100%")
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
        self.clear_preview()
        if self.sdl._path(cv):
            self.sdl.session.save(layout, self.sdl._path(cv))
        return settings

    def configure(self, path=None):
        try:
            return self.settings_dialog(path)
        except (RuntimeError, ValueError, OSError, TypeError) as error:
            self.sdl._error("RTL block settings", error)

    def _preview_sdc(self, spec, clock, period, input_delay, output_delay):
        try:
            text = rtl.timing_sdc(spec, dict(clock=clock, period=period, input_delay=input_delay,
                                             output_delay=output_delay))
            self._show_text("Generated SDC", text)
        except ValueError as error:
            self.sdl._error("Timing constraints", error)

    def harden(self, path=None, settings=None):
        return self._start(path, settings, "harden")

    def estimate(self, path=None):
        return self._start(path, None, "estimate")

    def generated_pdn(self, path=None):
        return self._start(path, None, "pdn")

    def suggest(self, path=None):
        return self._start(path, None, "suggest")

    def search_size(self, path=None):
        return self._start(path, None, "search")

    def _start(self, path, settings, purpose):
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
            if purpose in {"harden", "search"} and not self._pin_preflight(context, settings, blocking=True):
                return None
            filename = self.sdl._path(cv)
            parent = self.sdl.session.work_dir(filename)
            search = None
            if purpose == "search":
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
            if job.search and not job.cancel_at:
                if not job.search["result"]:
                    if self._advance_search(job, code):
                        continue
                    if not job.search["result"]:
                        self.last = "No candidate passed. " + " · ".join(job.search["failures"])
                        self.last_work = job.work
                        del self.jobs[key]
                        continue
                code = 0
            self.last_work = job.work
            if code or job.cancel_at:
                if job.cancel_at:
                    rtl.cancel(job.task, force=True)
                self.last = (f"Cancelled {job.path}. Log: {job.work / 'run.log'}" if job.cancel_at else
                             f"LibreLane failed for {job.path} (exit {code}). Log: {job.work / 'run.log'}")
                self.sdl.mw.message(self.last, 15000)
                del self.jobs[key]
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
                except (RuntimeError, OSError, ValueError, KeyError, StopIteration, TypeError, AttributeError) as error:
                    self.markers = []
                    self.preview = None
                    self.last = f"Could not preview {job.path}: {error}. Log: {job.work / 'run.log'}"
                continue
            view.transaction(f"Import hardened RTL {job.path}")
            try:
                if sc["instances"][job.path]["rtl"].get("settings", job.settings) != job.settings:
                    raise ValueError("RTL block settings changed during hardening")
                metrics = rtl.accept_run(layout, cv.cell, sc, table, job.path, job.work, job.signature)
                if self.sdl._path(cv):
                    self.sdl.session.save(layout, self.sdl._path(cv))
                slack = metrics.get("timing__setup__ws")
                hold = metrics.get("timing__hold__ws")
                timing = f" Worst setup slack {slack:.3f} ns." if isinstance(slack, (int, float)) else ""
                timing += f" Worst hold slack {hold:.3f} ns." if isinstance(hold, (int, float)) else ""
                self.last = (f"{job.path} hardened.{timing} Routing, DRC and LVS passed. "
                             f"Log: {job.work / 'run.log'}")
            except (RuntimeError, ValueError, OSError, KeyError) as error:
                self.last = f"Could not import hardened {job.path}: {error}. Log: {job.work / 'run.log'}"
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
                raise ValueError(f"LibreLane exited {code}")
            _, _, metrics = rtl.verified_output(work, search["module"], search["table"], die, pins)
            if any(metrics.get(key, -1) < 0 for key in ("timing__setup__ws", "timing__hold__ws")):
                raise ValueError("setup or hold timing failed")
            search["result"] = dict(rtl.read_estimate(work), pins=pins)
        except (RuntimeError, OSError, ValueError, TypeError, KeyError, StopIteration) as error:
            search["failures"].append(f"{die.width():.3f} × {die.height():.3f}: {error}. Log: {work / 'run.log'}")
            if search["pending"]:
                search["candidate"] = search["pending"].pop(0)
                job.work, config, _, _ = search["candidate"]
                try:
                    job.task = rtl.launch(config, job.settings.get("library", rtl.SCL))
                    job.stage, job.utilization, job.milestone = "", "", 0
                    return True
                except (RuntimeError, OSError, ValueError) as failure:
                    search["failures"].append(str(failure))
        return False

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
            elif job.task.poll() == 0:
                stage = "waiting for the original layout cell"
            self.stage_label.setText(f"{job.path} · {stage}{job.utilization} · {time.monotonic() - job.started:.0f} s")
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

    def _show_text(self, title, text):
        dialog = pya.QDialog(self.sdl.mw)
        dialog.setWindowTitle(title)
        layout = pya.QVBoxLayout(dialog)
        output = pya.QPlainTextEdit(dialog)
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
            box, _, _ = rtl.room_instance(layout, top, sc, path)
            for _, _, rect in rtl.edge_pins(box, table, tracks, point, names, pitch):
                marker = pya.Marker(self.view)
                marker.set(rect.moved(pya.DVector(box.left, box.bottom)))
                marker.color = marker.frame_color = 0xffd000
                self.markers.append(marker)
        except (RuntimeError, ValueError):
            pass
        return True

    def mouse_click_event(self, point, buttons, prio):
        if not prio:
            return False
        if buttons & pya.ButtonState.RightButton:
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
            rtl.place_pins(layout, top, sc, table, path, names, point, pitch, tracks)
        except (RuntimeError, ValueError) as error:
            self.ui.sdl.mw.message(str(error), 10000)
            return True
        finally:
            self.view.commit()
        self.view.switch_mode("select")
        if self.ui.preview is not None:
            self.ui.markers = []
        self.ui.sdl.check(show_browser=False)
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
