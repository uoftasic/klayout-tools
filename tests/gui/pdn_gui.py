# KLayout macro (klayout -e -rm tests/gui/pdn_gui.py, under Xvfb) for tests/gui/test_pdn_gui.py: the RTL power-grid
# dialog on the buck controller's RTL room: drawn with the PDK defaults, redrawn and warned as values change, and
# saved as the room's LibreLane settings (only what differs from the PDK). Writes $OUT (JSON), ends with os._exit.
import os, json, traceback, time, pya
OUT=os.environ["OUT"]; notes={}
def run():
    try:
        mw=pya.Application.instance().main_window(); mw.load_layout(os.environ["GDS"], 0)
        for _ in range(20): pya.QApplication.processEvents(); time.sleep(0.05)
        from klayout_tools.schematic import ui
        u=ui._instance
        ctx=u.rtl.choose("x", "x1")
        u.rtl._pdn_dialog(ctx, exec_dialog=False)
        w=u.rtl.pdn_widgets
        notes["start"]=w["status"].text
        w["dialog"].show(); w["dialog"].resize(900,520)
        for _ in range(10): pya.QApplication.processEvents()
        w["style"].setCurrentIndex(2)
        w["fields"]["PDN_VPITCH"].setValue(20); w["fields"]["PDN_VOFFSET"].setValue(8)
        for _ in range(10): pya.QApplication.processEvents()
        notes["edited"]=w["status"].text
        sc=ctx[3]; spec=sc["instances"]["x1"]
        from klayout_tools.rtl import blocks as rtl
        saved=u.rtl._save_pdn(spec, dict(spec["rtl"].get("settings") or {}), w["chosen"](), rtl.pdn_defaults())
        notes["saved"]={k:v for k,v in saved.items() if k.startswith(("PDN","LEFT","TOP"))}
        notes["stored"]=spec["rtl"]["settings"]["extra"].get("PDN_VPITCH")
        w["dialog"].hide()
    except Exception:
        notes["error"]=traceback.format_exc()
    json.dump(notes, open(OUT,"w"), indent=1); os._exit(0)
t=pya.QTimer(pya.Application.instance().main_window()); t.singleShot=True; t.interval=1500; t.timeout=run; t.start()
