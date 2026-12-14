# Tutorial: a 5T OTA from schematic to signed-off GDS

Roadmap DOC-1, milestone M6. About an hour on sky130A: you start from an empty layout and the OTA's xschem
schematic and end with a routed layout that is clean in both DRC engines and matches its schematic in both LVS
engines. `tests/gui/test_tutorial_gui.py` runs these same steps in KLayout, so they keep working.

The circuit is the reference [5T OTA](../../designs/README.md): an nMOS input pair (XM1, XM2), a pMOS mirror
(XM3, XM4) and a tail source (XM5), ports VINP, VINN, VBIAS, VOUT, VDD and VSS.

## 1. Check the installation

In IIC-OSIC-TOOLS, select the PDK, then ask the doctor:

```sh
sak-pdk sky130A
PYTHONPATH=/foss/designs/klayout-tools/python python3 -m klayout_tools doctor
```

Every line should read `ok`, ending in `Ready.` A `FAIL` line says what to fix (the [README](../../README.md#install)
has the install steps). Inside KLayout the same check is **klayout-tools > Check installation…**.

With xschem installed, the doctor also checks the xschem-tools add-on: its version, whether the xschemrc xschem
reads in the current folder loads it (after the PDK setup), the contract version both sides implement, and the
two ports (KLayout's listener, `KT_LAYOUT_PORT`, 2023 by default; xschem's Tcl server, 2021). Pass
`--project DIR` to check the folder xschem starts in. These lines are warnings or `info` only: the flow runs
without the add-on.

## 2. A new layout

```sh
mkdir -p ~/ota_tutorial
cp /foss/designs/klayout-tools/designs/ota5t/sky130A/ota5t.sch ~/ota_tutorial/
cd ~/ota_tutorial && klayout -e
```

`-e` starts KLayout in edit mode. **File > New Layout…**: technology **sky130** (KLayout's name for sky130A), top
cell `ota5t`. Then **File > Save As…** `ota5t.gds` in `~/ota_tutorial` before importing: the import then keeps
its work files (the netlist xschem writes) in `ota5t.gds.kt/`, and the link to the schematic
(`ota5t.gds.kt.json`) is written next to the layout whenever you save it.

Open **klayout-tools > Layout sidebar**: it has every tool in folders, the live-check switches, and the Rooms,
Opens and Issues tabs this tutorial uses.

## 3. Import the schematic

**klayout-tools > Import schematic…**, pick `ota5t.sch`. KLayout runs xschem in the background to netlist it, then
reports `added: XM1, XM2, XM3, XM4, XM5`. The five devices are Magic-drawn PCells, parked in rows below the cell
origin, and the sidebar's **Rooms** tab lists them.

## 4. Place the devices

Drag each device into place with the Select tool (click it, drag it) or the **Move** tool. Three rows, about 8 µm
apart:

| Row | Devices | Centre (µm) |
|---|---|---|
| Top: the pMOS mirror | XM3, XM4 | (−4, 8), (4, 8) |
| Middle: the input pair | XM1, XM2 | (−4, 0), (4, 0) |
| Bottom: the tail | XM5 | (0, −8) |

The positions need not be exact: Route all also finished this OTA clean with the rows squeezed, spread, moved
around by 2 µm, or left where the import parked them. A clean placement just makes a smaller, tidier layout.
Clicking a device in the Rooms tab selects it in the layout.

## 5. See what is not connected

**klayout-tools > Check connectivity** (Ctrl+Alt+K). Yellow flight lines join the terminals of each net, each
labelled with its net's name; the status reads `30 terminals on 8 nets: 8 open (22 flight lines)`. The **Opens** tab lists every flight line;
clicking one zooms to it. Tick **Live connectivity** in the sidebar to have the lines follow every edit.

With the schematic open in xschem (its xschemrc hooked to the xschem-tools add-on, or with `set xschem_listen_port 2021`), select a device or a wire and
choose **More tools > Schematic > Show selection in xschem** to see it there.

## 6. Route

**klayout-tools > Route all flight lines** (Ctrl+Alt+R) routes every flight line, shortest first, legal by
construction against the PDK's rules. Then **klayout-tools > Label ports** puts a label and pin for each schematic
port on its net's metal, so LVS sees the ports. Check connectivity again: `0 open, 0 short, 0 floating`.

To wire by hand instead, pick **Route** in the toolbar: click on metal, the wire follows the cursor, `1` `2` `3`
change metal, a click on the net's other metal finishes; Ctrl+click a flight line to have the router draw just
that one ([routing.md](routing.md)).

## 7. Verify

- **DRC.** Tick **Live DRC** in the sidebar, or zoom to fit (F2) and run **klayout-tools > More tools > Verify > DRC
  visible area** (Ctrl+Alt+D). Results appear in the **Issues** tab; there should be none.
- **LVS.** **klayout-tools > Run LVS (KLayout deck)** compares the layout with the linked schematic in the
  background. The status bar ends in `LVS: match`; on a mismatch the Issues tab lists each net, device or pin and
  zooms to it ([lvs.md](lvs.md)).

## 8. Save

**File > Save** (Ctrl+S) writes `ota5t.gds` and its link. **klayout-tools > Save tapeout GDS…** writes
`ota5t_tapeout.gds`, a copy without the tool's overlay layers, for submission.

## 9. Sign off in both engines

Magic's DRC and netgen are the second opinion a shuttle expects. From `~/ota_tutorial`:

```sh
PYTHONPATH=/foss/designs/klayout-tools/python python3 - <<'EOF'
import os
from klayout_tools.verify import signoff
os.makedirs("signoff", exist_ok=True)
spice = "ota5t.gds.kt/ota5t.spice"          # the netlist xschem wrote at import
print("KLayout DRC", signoff.klayout_drc("ota5t.gds", "ota5t", "signoff") or "clean")
print("Magic DRC  ", signoff.magic_drc("ota5t.gds", "ota5t", "signoff") or "clean")
print("KLayout LVS", signoff.klayout_lvs("ota5t.gds", "ota5t", spice, "signoff")[0])
print("netgen LVS ", signoff.netgen_compare("ota5t.gds", "ota5t", spice, "signoff")[0])
EOF
```

All four should read `clean` and `True`. **klayout-tools > More tools > Verify > Sign off (Magic DRC, netgen
LVS)** runs the Magic and netgen half from KLayout, and the Magic menu runs the same checks interactively.

## If something goes wrong

| Symptom | Cause and fix |
|---|---|
| No **klayout-tools** menu | The package is not in KLayout's Salt folder: run the doctor |
| "no PDK for technology": import refuses | The layout has no sky130 technology and `$PDK` isn't set: `sak-pdk sky130A` before starting KLayout |
| Devices drawn as empty boxes with "PCell failed" | Magic is missing or klayout-magic-pcells doesn't know the PDK: `python3 -m klayout_tools doctor --magic` |
| Import says "xschem" failed | xschem or the PDK's xschemrc is missing (doctor); importing `ota5t.spice` instead works without xschem |
| Route all leaves some lines | Devices overlap or sit too close for a wire: move them apart and run it again; the message names the nets |
| LVS mismatch after hand edits | The Issues tab names the net; **More tools > Verify > Locate short / Locate open** shows where |

## Next

- Change the schematic (in xschem, widen XM1 and XM2 to W 6), save it, and run **klayout-tools > Update from
  schematic (ECO)…**: placement and routing stay, and Check connectivity shows what the change broke.
  **More tools > Route > Unroute shorted nets** and Route all repair it ([schematic.md](schematic.md#eco-a-changed-schematic-on-a-routed-layout)).
- Extract parasitics with kpex: **More tools > Extract and save > Extract parasitics (kpex)…**
  ([extraction.md](extraction.md)), and simulate the extracted view ([simulation.md](simulation.md)).
- Lay the input pair and the mirror out as common-centroid arrays: **More tools > Matched arrays** (the matched
  OTA, `ota5t_cc`, walks through it in [designs/](../../designs/README.md#5t-ota-with-matched-arrays-ota5t_cc)).
- The other reference designs (LDO, buck, Miller OTA, bandgap, mixed-signal top) are in [designs/](../../designs/README.md).
