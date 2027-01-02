"""Tools > Schematic-driven layout in the KLayout GUI (under Xvfb): the menu
is installed and "Check connectivity" works on the routed 5T OTA, clean and
with a cut track; click-and-route closes the opens again: one Ctrl+click (and
its undo), a wire drawn by hand over a cut, and "Route all flight lines"
(tests/gui/sdl_gui.py drives it).

    python3 -m unittest tests.gui.test_sdl_gui
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests.power._util import HAVE_MAGIC, REPO
from tests.gui import klayout_env

from klayout_tools.core import sidecar  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SALT = os.path.expanduser("~/.klayout/salt/klayout-tools")


@unittest.skipUnless(HAVE_MAGIC and shutil.which("xvfb-run") and os.path.isdir(SALT),
                     "needs klayout, Magic, sky130A, xvfb-run and klayout-tools in ~/.klayout/salt")
class TestSdlGui(unittest.TestCase):
    @unittest.skipUnless(shutil.which("rustdrc"), "needs RustDRC on PATH")
    def test_live_rust_drc(self):
        with tempfile.TemporaryDirectory(prefix="live_rust_drc_gui_") as work:
            gds = os.path.join(work, "ota5t.gds")
            shutil.copyfile(os.path.join(REPO, "designs", "ota5t", "sky130A", "ota5t.gds"), gds)
            out = os.path.join(work, "result.txt")
            env = klayout_env(work, RUST_LIVE_GDS=gds, RUST_LIVE_OUT=out, PDK="sky130A")
            macro = os.path.join(HERE, "live_rust_drc_gui.py")
            proc = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", macro],
                                  env=env, capture_output=True, text=True, timeout=100)
            self.assertTrue(os.path.isfile(out), (proc.stdout + proc.stderr)[-2000:])
            with open(out) as report:
                self.assertEqual(report.read(), "ok")

    def test_menu_and_check(self):
        work = tempfile.mkdtemp(prefix="sdl_gui_")
        try:
            src = os.path.join(REPO, "designs", "ota5t", "sky130A")
            gds = os.path.join(work, "ota5t.gds")
            shutil.copy(os.path.join(src, "ota5t.gds"), gds)
            shutil.copy(os.path.join(src, "ota5t.gds.kt.json"), sidecar.path(gds))
            shutil.copy(os.path.join(src, "ota5t.spice"), os.path.join(work, "ota5t.spice"))
            out = os.path.join(work, "out.json")
            env = klayout_env(work, SDL_GUI_OUT=out, SDL_GUI_GDS=gds, PDK="sky130A",
                              SDL_GUI_REPO=os.path.join(REPO, "tests"))
            p = subprocess.run(["xvfb-run", "-a", "klayout", "-nc", "-e", "-rm", os.path.join(HERE, "sdl_gui.py")],
                               env=env, capture_output=True, text=True, timeout=900)
            self.assertTrue(os.path.isfile(out), (p.stdout + p.stderr)[-2000:])
            with open(out) as f:
                notes = json.load(f)
            self.assertNotIn("error", notes, notes.get("error"))
            route = ["Route tool", "Route all flight lines", "Trunk with taps", "Route width...", "Routing order...", "Net rules...", "Shield a net...", "Maze to destination", "Unroute branch", "Unroute connection",
                     "Unroute shorted nets", "Remove stubs", "Reconnect floating rings", "Reconnect changed devices", "Make wiring editable",
                     "Move with routing", "Drag route segment", "Show spacing while editing", "See-through shading",
                     "Label ports",
                     "Grow small metal to minimum area", "Fix antennas with jumps"]
            folders = [
                ["Schematic", ["New layout from template...", "Import schematic...",
                               "Update from schematic (ECO)...", "Check connectivity",
                               "Live connectivity", "Show connectivity", "Clear flight lines", "Show selection in xschem", "Follow xschem selection",
                               "Device setup…", "Fill area with decaps…", "Show device names"]],
                ["Matched arrays", ["Make matched array from selection", "Make matched arrays from constraints",
                                    "Split matched array"]],
                ["Rooms", ["Select room", "Reconnect room after a move", "Show room outlines", "Copy room...", "Make block from room",
                           "Generate shared well and taps…", "Place again…",
                           "Fit room to devices", "Abut selected transistors", "Chain selected transistors in a row",
                           "Fold transistors to a height…", "Place standard cells in rows…"]],
                ["RTL block", ["Resize RTL room...", "RTL block settings...", "Set up RTL power grid...", "Estimate RTL fit and preview PDN...",
                               "Compare RTL library fit...", "Preview generated RTL PDN...", "Suggest RTL size...",
                               "Find verified RTL size...", "Shrink hardened RTL room...",
                               "Apply RTL size suggestion...", "Place RTL pins...", "Check RTL pins...",
                               "Harden RTL block...", "RTL hardening status", "RTL run history...", "Open hardened block in OpenROAD"]],
                ["Route", route],
                ["Verify", ["DRC visible area", "Live DRC", "Clear live DRC markers", "Locate short", "Locate open",
                            "Run LVS (KLayout deck)", "Sign off (Magic DRC, netgen LVS)", "Power ERC",
                            "Power ERC with a simulation...", "Tapeout checks (density, antenna)",
                            "Draw fill keepout", "Layout limits...", "Check against template...", ["Experimental Rust", ["Run RustDRC", "Live RustDRC", "Run RustLVS..."]]]],
                ["Generators", ["Place cell (CC_ARRAY, RES_STRING, GUARD_RING, VIA_STACK...)...", "Metal mesh over selection (or edit selected mesh)...", "Via wall around selection..."]],
                ["Extract and save", ["Extract parasitics (kpex)...", "Save tapeout GDS...",
                                      "Save tapeout GDS with fill..."]],
            ]
            self.assertEqual(notes["menu"], [
                "Manual mode", "Import schematic...", "Update from schematic (ECO)...", "Check connectivity",
                "Route all flight lines", "Label ports", "Live connectivity", "Show connectivity", "Live DRC", "Run LVS (KLayout deck)",
                "Save tapeout GDS...", "", ["More tools", folders], "Layout sidebar", "Check installation...",
            ])
            # the sidebar's tree has the same folders and tools (workbench.menu.FOLDERS); RTL only for an RTL room
            self.assertEqual([[k, len(v)] for k, v in notes["sidebar_tools"].items()],
                             [[title, len(ids)] for title, ids in folders])
            self.assertEqual(notes["rust_sidebar"], ["Verify", "Experimental Rust",
                                                    ["verify.rust_drc", "verify.drc_live_rust", "verify.rust_lvs"]])
            self.assertTrue(notes["rtl_folder_hidden"])
            self.assertEqual(notes["toolbar"], ["Route"])
            self.assertEqual(notes["old_menus"], [])
            # every menu action is registered by ID (core.actions); the sidebar and this test use the IDs
            self.assertEqual(notes["actions"], sorted([
                "schematic.template", "schematic.import", "schematic.check", "schematic.locate_short", "schematic.locate_open", "schematic.live", "schematic.eco",
                "schematic.clear", "schematic.xprobe", "schematic.xfollow", "schematic.device_setup", "schematic.decap_fill", "schematic.names", "schematic.show", "rooms.outlines", "rooms.select", "rooms.reconnect", "rooms.copy", "rooms.make_block",
                "rooms.well_group", "rooms.place_again", "rooms.fit", "rooms.abut", "rooms.chain", "rooms.fold", "rooms.place_in_row",
                "matching.make_array", "matching.from_constraints", "matching.split_array",
                "rtl.resize", "rtl.settings", "rtl.pdn_setup", "rtl.estimate", "rtl.compare_libraries",
                "rtl.preview_pdn", "rtl.suggest", "rtl.search_size", "rtl.shrink",
                "rtl.apply_size", "rtl.place_pins", "rtl.check_pins", "rtl.harden", "rtl.status", "rtl.history", "rtl.open_openroad",
                "route.show_spacing", "route.see_through", "route.tool", "route.all", "route.trunk", "route.width", "route.order", "route.rules", "route.shield", "route.maze_destination", "route.unroute_branch", "route.unroute_connection", "route.unroute_shorted", "route.remove_stubs", "route.reconnect_rings", "route.reconnect_changed", "route.adopt_wiring", "route.move_routed", "route.drag_segment",
                "route.label_ports", "route.grow_small_metal", "route.fix_antennas",
                "verify.drc_visible", "verify.drc_live", "verify.drc_clear", "verify.save_tapeout", "verify.lvs",
                "verify.rust_drc", "verify.rust_lvs", "verify.drc_live_rust",
                "verify.pex", "verify.erc", "verify.erc_simulation", "verify.signoff", "verify.tapeout_checks", "verify.fill_keepout", "verify.limits", "verify.template", "verify.save_filled", "workbench.sidebar", "workbench.doctor",
                "gen.place_cell", "gen.metal_mesh", "gen.via_wall",
                "workbench.manual_mode", "workbench.flatten_instances", "verify.lvs_reference",
            ]))
            self.assertTrue(notes["clean"]["clean"], notes["clean"])
            self.assertEqual(notes["lvs"], {"status": "done", "matched": True, "message": "LVS: match", "browser": True})
            self.assertEqual(notes["signoff"], {"status": "done", "message": "Sign off: Magic DRC clean, netgen LVS match",
                                                "issues": [], "shown": 1})
            self.assertEqual(notes["erc"], [])
            tc = notes["tapeout_checks"]                                # PLT-6
            self.assertIsNone(tc["error"], tc)
            self.assertTrue(tc["antenna_ok"], tc)
            self.assertFalse(tc["windows"])                             # the OTA is smaller than one window
            self.assertTrue({"Density", "Antenna"} <= set(tc["rdbs"]), tc)
            sf = notes["save_filled"]                                   # PLT-6: fill in the background
            self.assertIsNone(sf["error"], sf)
            self.assertTrue(sf["written"] and sf["shapes"] > 0 and sf["has_fill_cell"], sf)
            self.assertEqual(notes["keepout"], {"layer": [255, 40], "mode": "box", "grouped": True, "undone": True})
            self.assertEqual((notes["pex"]["status"], notes["pex"]["netlist"], notes["pex"]["nets"]),
                             ("done", "ota5t_C.spice", True), notes["pex"])
            self.assertEqual(notes["clean"]["markers"], 0)
            self.assertFalse(notes["cut"]["clean"])
            self.assertTrue(notes["cut"]["opens"])
            self.assertGreater(notes["cut"]["markers"], 0)
            self.assertEqual(notes["show_conn"], {"hidden": True, "back": True})
            labels = notes["labels"]                                 # SCH-7: a net name on every flight line
            self.assertEqual(labels["nets"], notes["cut"]["opens"])
            self.assertEqual(labels["count"], labels["lines"])
            self.assertAlmostEqual(labels["zoom_ratio"], 2.0, places=2)   # zoomed in 2x: half the height in um
            self.assertIn("SDL connectivity", notes["cut"]["rdbs"])
            self.assertGreaterEqual(notes["locate_open"][0], 2)
            self.assertTrue(notes["locate_open"][1])
            self.assertEqual(notes["modes_bounced"], {})           # no plugin throws other tools back to Select
            self.assertTrue(notes["route_tool"])
            self.assertEqual(notes["route_plugin"], "RoutePlugin")
            n0, n1, n2 = notes["route"]["lines"]
            self.assertEqual(notes["route"]["clicked"], 1)
            self.assertEqual(n1, n0 - 1)                    # the click routed one flight line
            self.assertEqual(n2, n0)                        # and undo took it back
            self.assertTrue(notes["route"]["clean"], notes["route"]["after_all"])
            self.assertEqual(notes["route"]["small_left"], [0, 0])
            self.assertEqual(notes["overlay_panel"], {"group": [["Rooms  255/20"]], "loose": []})     # Route all grew the unrouted pads (RTE-8)
            wire = notes["wire"]
            self.assertTrue(wire["started"])
            self.assertGreater(wire["markers"], 0)                 # the preview follows the cursor
            self.assertEqual(notes["key_clashes"], {})             # no key of the tool is a KLayout shortcut
            self.assertEqual(wire["layers"], ["met3", "met2"])      # 2: down to met2 (a via at the start)
            self.assertEqual(wire["right"], [True, True])           # right click: wire ended, still in Route
            self.assertEqual(wire["esc"], [True, True, True])       # Esc: wire ended, back to Select
            rooms = notes["rooms"]
            self.assertEqual(rooms["rooms"], ["x1", "x2"])
            self.assertGreaterEqual(rooms["selected"], 4)          # rectangle, label and two devices
            self.assertEqual(sorted(rooms["placed"]), ["x2/XM1", "x2/XM2"])
            self.assertTrue(rooms["same"])                         # x2 arranged as x1, relative to its room
            self.assertTrue(notes["room_overlay"])
            self.assertTrue(notes["rtl_pin_tool"])
            self.assertTrue(notes["rtl_library_comparison"])
            self.assertTrue(notes["rtl_failure_dialog"])
            if os.environ.get("SDL_GUI_RTL_HARDEN"):
                self.assertIn("x1 hardened", notes["rtl_harden"])
            self.assertTrue(notes["sidebar"])
            self.assertTrue(notes["bandgap_sidebar"])
            # SCH-9, SCH-10: a select_instances over the socket selects XM1; a push runs the update once
            self.assertEqual(notes["xschem_sibling"], ["not_linked", "ota5t"])   # no .sch, then the .sch beside it
            sel = notes["xschem_select"]
            self.assertEqual((sel["reply"].get("type"), sel["reply"].get("found"), sel["reply"].get("missing")),
                             ("ack", ["M1"], ["M404"]), sel["reply"])
            self.assertEqual(sel["selected"], 1)
            self.assertEqual(notes["xschem_push"], {"cell": "ota5t", "busy": "busy", "reports": 1, "pending": None,
                                                    "unlinked": "not_linked"})
            unlinked = notes["unlinked_tools"]
            for aid in ("gen.place_cell", "gen.metal_mesh", "gen.via_wall", "verify.pex"):
                self.assertTrue(unlinked[aid][0], aid)
            self.assertEqual(notes["place_cell"], {"offered": True, "placed": ["sky130_tools", "CC_ARRAY"],
                                                   "mode": "instance", "lib": "sky130_tools", "cell": "CC_ARRAY"})
            self.assertEqual(unlinked["route.all"], [False, "Needs a schematic link: Import schematic first"])
            self.assertTrue(notes["well_group_undo"])
            self.assertTrue(notes["place_again_undo"])
            self.assertTrue(notes["routing_order"])
            self.assertEqual(notes["names"], {"labels": True, "follow": True, "shown": ["XM1", "XM2"], "off": True})
            self.assertTrue(notes["fit_room"])
            self.assertEqual(notes["metal_mesh"], {"made": True, "kept_away": True, "undone": True, "edit_undone": True,
                                                   "edited": {"found": True, "prefilled": True, "more": True,
                                                              "kept_away": True, "stored": True}})
            self.assertTrue(notes["mesh_reopened"])
            self.assertTrue(notes["mesh_slit_polygon"])
            from klayout_tools.verify import signoff
            mesh_gds = os.path.join(work, "ota_with_mesh.gds")
            mesh_top = notes["mesh_drc_top"]
            self.assertEqual(signoff.klayout_drc(mesh_gds, mesh_top, work), {})
            self.assertEqual(signoff.magic_drc(mesh_gds, mesh_top, work), {})
            polygon_gds = os.path.join(work, "slit_polygon.gds")
            self.assertEqual(signoff.klayout_drc(polygon_gds, "SLIT_POLYGON", work), {})
            self.assertEqual(signoff.magic_drc(polygon_gds, "SLIT_POLYGON", work), {})
            self.assertEqual(notes["via_wall"], {"made": True, "outside": True, "undone": True})
            self.assertEqual(notes["device_setup"], {"detected": True, "file": True, "kinds": True, "shaped": True, "redrawn": True,
                                                     "decaps": {"blocks": True, "shaped": True, "refused": True, "wide": True,
                                                                "drawn": [["XCD", "DECAP"], ["XMD", "DECAP"]]}})
            self.assertTrue(notes["cc_array_placement"])          # CC_ARRAY by drag, with its defaults
            self.assertEqual(notes["block"]["cell"], "inv")         # x1's room made into a block cell, placed
            self.assertEqual(notes["block"]["replaced"], ["x1", "x2"])     # for both rooms
            self.assertEqual(notes["block"]["instances"], [["x1", "block"], ["x2", "block"]])
            self.assertTrue(wire["done"])                          # the click on the other half ended it
            self.assertEqual(wire["lines"][1], wire["lines"][0] - 1)
        finally:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
