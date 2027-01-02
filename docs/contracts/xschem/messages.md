# Cross-probe messages

Cross-probing between xschem and a layout in KLayout (SCH-1 in [ROADMAP.md](../../ROADMAP.md)) goes over two
channels:

| Direction | Channel | Status |
|---|---|---|
| KLayout → xschem | xschem's own Tcl server: one Tcl command per connection | Exists (`schematic/xprobe.py`, `schematic/xfollow.py`). Documented below as it is; this contract does not change it |
| xschem → KLayout | A klayout-tools listener: newline-delimited JSON | Exists on both sides (klayout-tools `schematic/listener.py`, SCH-9 and SCH-10 in [ROADMAP.md](../../ROADMAP.md); xschem-tools' Layout menu) |

KLayout's polling of xschem's selection (Follow xschem selection) stays on, alongside the new channel. It is
the existing KLayout → xschem channel used the other way around.

## 1. KLayout → xschem (existing)

### Transport

* xschem's own server (`socket -server` in `setup_tcp_xschem`, xschem 3.4.8RC) starts when an xschemrc sets
  `set xschem_listen_port 2021`. It binds every interface and runs any Tcl it receives, so any host that can
  reach the port can run commands in xschem, and through `exec` on the machine. The PDKs' xschemrc files ship
  that line commented out (`$PDK_ROOT/sky130A/libs.tech/xschem/xschemrc`,
  `$PDK_ROOT/gf180mcuD/libs.tech/xschem/xschemrc`).
* xschem-tools does not set `xschem_listen_port`. In the GUI, its `tcl/xschem_tools.tcl` opens the server on
  `127.0.0.1` only, port `$KT_XSCHEM_PORT`, else 2021, with xschem's own connection handler
  (`socket -server xschem_server -myaddr 127.0.0.1 <port>`), so what it accepts and answers is xschem's. It does
  not open it when the rc sets `xschem_tools_tcl_server 0` before the hook block, or when the rc sets
  `xschem_listen_port` itself (xschem's own server, on every interface, then runs as before). When the port is
  taken, it prints a warning on stderr and xschem starts without a server.
* KLayout connects to `localhost`, port `$KT_XSCHEM_PORT`, else 2021, with a 2 s timeout (0.3 s for the
  selection poll).
* Per command: connect, send one line of Tcl ending in `\n`, shut down the write side, read until xschem
  closes, close. xschem runs the line at global scope (`uplevel #0`) and sends back the result. When the
  command fails, it sends the error message instead, with no status flag. There is no framing and no version.

### Commands klayout-tools sends

Show selection in xschem (`xprobe.show_instance`, `xprobe.show_net`):

| Command | Expected answer |
|---|---|
| `xschem unselect_all` | ignored |
| `xschem select instance {NAME}` | `1` when found, `0` when not |
| `xschem zoom_selected` | ignored |
| `xschem unhilight_all` | ignored |
| `xschem hilight_netname {NET}` | `1` when found |

`NAME` is tried in order: the layout name's first path segment with any `#k` copy suffix removed (`XM1`,
`x1` for `x1/XM1`), then, for a top-level name of `X` followed by a letter, the same without the `X` (`M1`).
A device inside a block instance shows as the block instance on the top schematic.

Follow xschem selection (`xfollow.poll`) sends this query a few times a second while xschem answers, and every
3 s while it doesn't:

```tcl
set o [xschem get sch_path]; append o "\n#h\t" [xschem list_hilights ,];
foreach i [xschem selected_set] {append o "\n" $i "\t" [xschem getprop instance $i lab]}; set o
```

The answer is the hierarchy path (`.` at the top, `.x1.` inside `x1`), a line `#h<TAB>net,net,…` with the
highlighted nets, then one line `<instance><TAB><lab>` per selected instance (`lab` is empty for a device).
`selected_set` gives a vector instance as drawn (`{M5[1:0]}`, checked in xschem 3.4.8RC).

Before klayout-tools adds devices to a sheet's file (`schematic.sheet`, the decap filler), it asks whether the sheet is
open with unsaved changes, in one line:

```tcl
set o "[xschem get schname]\n[xschem get modified]";
for {set i 0} {$i < [xschem get currsch]} {incr i} {append o "\n#up\t" [xschem get schname $i]};
append o "\n" [xschem tab_list]; set o
```

The answer is the path of the sheet shown, `0` or `1` for unsaved changes in it, a line `#up<TAB><path>` per sheet above
it in the hierarchy, and one line `<window> {<path>}` per tab. klayout-tools writes the file only when the sheet is not
open, or is the one shown with `0`; then it sends `xschem reload` (answer ignored) after writing. Checked with xschem
3.4.8RC.

### What xschem-tools must keep working

* The server stays on the port KLayout uses, and the subcommands above keep the answers shown. xschem-tools
  does not redefine `xschem_server`, `xschem_getdata`, or any `xschem` subcommand.
* Anything xschem-tools prints to stdout while a server command runs ends up in that command's answer (xschem
  captures `puts` while it runs one), so hooks on selection must not print.

### Known limits (current behaviour)

* A bit of a vector instance is not found: `xschem select instance {M5[1]}` answers `0` when the schematic
  draws `M5[1:0]` (checked in xschem 3.4.8RC). The layout's `XM5[1]` therefore cannot be shown in xschem yet.
* Only the top-level part of a hierarchical name is shown (the block instance, not the device inside).

## 2. xschem → KLayout

### Transport

| Item | Value |
|---|---|
| Protocol | TCP. klayout-tools listens, xschem-tools connects |
| Address | `127.0.0.1` only. The listener never binds another interface |
| Port | `$KT_LAYOUT_PORT`, else **2023**. Both sides read the same variable ([README.md](README.md#ports), [environment.md](environment.md)) |
| When it listens | From when klayout-tools loads in KLayout's GUI until KLayout exits. If the port is taken, klayout-tools says so once (message and log) and does not listen. It does not try another port |
| Encoding | UTF-8 without a BOM. One JSON object per line, ending in `\n` (a `\r` before it is tolerated). JSON escapes any newline inside a string, so a line is always one message |
| Size | At most 65,536 bytes per line, `\n` included. A longer line gets `error` `too_large`, and the connection is closed |
| Requests per connection | One or more. Each request gets exactly one reply line, in order. The client closes the connection when it is done |
| Timeouts | Client: connect 1 s, each reply 2 s. Server: replies within 1 s (work that takes longer is queued and acknowledged, see `push_to_layout`), and closes a connection that has been idle for 10 s |
| Threading | klayout-tools handles messages on KLayout's GUI thread, between events. xschem-tools does not block xschem's event loop longer than the timeouts above while waiting (`socket -async` and `fileevent`, or a timeout) |

### When the other side is not running

* **KLayout is not listening** (connection refused or timed out): xschem-tools reports it once per attempt in
  xschem's status line or Tcl console, for example "KLayout is not listening on port 2023: open the layout in
  KLayout with klayout-tools". It does not retry in a loop and does not open a modal dialog.
* **xschem is not listening**: unchanged. Show selection in xschem reports that xschem is not listening on its
  port. Follow xschem selection keeps polling every 3 s.
* `ping` checks the channel without side effects. xschem-tools may send one before showing a command as
  available.

### Envelope

Every message has:

| Field | Type | Meaning |
|---|---|---|
| `version` | string | The contract version the sender implements, `MAJOR.MINOR.PATCH`. A receiver accepts any version with its own major and answers another major with `bad_version` |
| `type` | string | One of the types below. Any other type is answered with `unknown_type` |
| `id` | string, 1–64 chars, optional | Set by the sender of a request. The reply's `in_reply_to` repeats it |

Receivers ignore fields they do not know. Senders write only the fields of their contract version
([messages.schema.json](messages.schema.json) checks this strictly).

### Types

#### `ping` → `pong`

```json
{"version": "0.1.0", "type": "ping", "id": "1"}
{"version": "0.1.0", "type": "pong", "in_reply_to": "1", "app": "klayout-tools", "app_version": "0.13.1"}
```

`app` is the answering program. `app_version` is its package version, not the contract version.

#### `select_instances` → `ack` | `error`

Shows schematic instances in the layout: selects them and zooms to them, as Follow xschem selection does.

```json
{"version": "0.1.0", "type": "select_instances", "id": "3", "schematic": "/foss/designs/demo/top.sch",
 "instances": ["x2[1]/M1", "M5[0]"]}
```

* `schematic`: the absolute path of the top schematic of the xschem window, the file at `sch_path` `.`, even
  while the user is inside a sub-schematic. It selects the layout: the open layout with a cell linked to that
  file (comparing real paths). See [Choosing the layout](#choosing-the-layout).
* `instances`: instance paths from that top schematic, rules in [Instance names](#3-instance-names). An empty
  list clears the selection in the layout.

The reply is an `ack` listing which paths matched (`found`) and which did not (`missing`), and the layout used:

```json
{"version": "0.1.0", "type": "ack", "in_reply_to": "3", "found": ["x2[1]/M1"], "missing": ["M5[0]"],
 "layout": {"file": "/foss/designs/demo/top.gds", "cell": "top"}}
```

`file` is null for a layout that has not been saved. A request whose paths all match nothing is still an
`ack` (all of them in `missing`), not an error.

When xschem-tools sends it: on an explicit command (a hotkey or menu item, "Show in layout"), with the current
selection. In this version it does **not** send `select_instances` on every selection change. Follow xschem
selection already polls for that, and sending on every change too would show each selection twice and could
echo selections KLayout made through Show selection in xschem.

#### `push_to_layout` → `ack` | `error`

Runs Update from schematic (ECO) on the layout linked to this schematic, without the file dialog.

```json
{"version": "0.1.0", "type": "push_to_layout", "id": "4", "schematic": "/foss/designs/demo/inv.sch"}
```

* `schematic`: as in `select_instances`, the top schematic of the xschem window.
* The file on disk is what gets imported. xschem-tools saves the schematic before sending, or refuses to send
  while it has unsaved changes. Checked with xschem 3.4.8RC: `xschem get modified` answers `1` after an edit and
  `0` after `xschem save`, which writes the file without asking.
* klayout-tools replies `ack` once the update is queued, then runs it on the GUI thread as **one undo step**:
  the linked `.sch` is netlisted again, `Session.update` runs, the report is shown in KLayout, and Check
  connectivity runs, as from the menu item. The outcome is shown in KLayout, not sent back.
* A testbench is never linked to a layout, so pushing one gets `not_linked`. xschem-tools also does not offer
  Push to layout on a schematic that has a SIMCMD block ([sim-config.md](sim-config.md)).
* A second `push_to_layout` while one is queued or running gets `busy`.

#### `ack`

Answers `select_instances` and `push_to_layout`. Fields: `in_reply_to`; for `select_instances`, `found` and
`missing`; `layout` {`file`, `cell`}.

xschem-tools decides how much of an `ack` to show; a silent `ack` is fine. Its fields may change in a later
minor version if reporting them turns out to interrupt the user too much.

#### `error`

```json
{"version": "0.1.0", "type": "error", "in_reply_to": "4", "code": "not_linked",
 "message": "no open layout is linked to /foss/designs/demo/tb_inv.sch"}
```

| `code` | When |
|---|---|
| `bad_json` | The line is not one JSON object. `in_reply_to` is null |
| `bad_message` | A required field is missing or has the wrong type |
| `bad_version` | `version` is missing, not `MAJOR.MINOR.PATCH`, or of another major |
| `unknown_type` | `type` is not one this side knows |
| `too_large` | The line is longer than 65,536 bytes. The connection is closed after the reply |
| `not_linked` | No open layout has a cell linked to `schematic` |
| `ambiguous` | Several open layouts are linked to it and none of them is the active one |
| `busy` | A `push_to_layout` is already queued or running |
| `failed` | Anything else. `message` says what |

`message` is for people. Programs act on `code`. Either side may send `error`; xschem-tools does so only if it
ever accepts requests itself, which no message type in this version needs.

### Choosing the layout

1. The active layout view's current cell, if its link (sidecar `<layout>.kt.json`, or the session's link for
   an unsaved layout) names the same schematic file. A link to a netlist (`ota5t.spice`; also `.sp`, `.cir`,
   `.cdl`, `.net`) also names the `.sch` of the same name in the same folder, when there is one. A
   `push_to_layout` on such a layout updates it from that `.sch`, and the link names the `.sch` afterwards.
2. Otherwise, the one open layout view with a cell linked to it.
3. Several and none active: `ambiguous`. None: `not_linked`.

A cell that is a block of the top (a sub-schematic kept as a cell, with its own link) matches its own
schematic, so pushing a block's schematic updates that block cell.

## 3. Instance names

xschem, the netlist and the layout spell the same instance differently.

| Where | Example | Separator |
|---|---|---|
| xschem, as drawn | `M1`, `M5[1:0]`, `x2[1:0]` | sch_path `.x2[1].` after descending into bit 1 of `x2[1:0]` (checked in xschem 3.4.8RC) |
| Netlist (LVS mode), flattened by the importer | `XM1`, `XM5[1]`, `x2[1]/XM1` | `/` |
| Layout (instance property `sdl:<name>` and sidecar keys) | `XM1`, `XM1#2` (copies, m > 1), `x2[1]/XM1` | `/` |
| ngspice and the sim config's `instances` | `X1.XOTA` | `.` |

### What xschem-tools sends (`select_instances.instances`)

* One string per instance: the names from the top schematic down to the instance, joined by **`/`**. For
  example `x2[1]/M1` is `M1` inside bit 1 of the block instance `x2[1:0]`.
* Each segment is the instance's `name` as drawn in xschem, **without** its SPICE prefix. xschem-tools does not
  guess the netlister's prefix (`M1`, not `XM1`).
* **Vectors are expanded to one bit per entry.** `M5[1:0]` is sent as `M5[1]` and `M5[0]`. xschem-tools gets
  the bits from `xschem expandlabel {M5[1:0]}`, which answers `M5[1],M5[0] 2` (the list, then the count;
  checked in xschem 3.4.8RC). A list name `A,B` expands the same way.
* Segments never contain `/`, whitespace, `,`, `#`, `:` or `.`. A name that would needs renaming in xschem
  before it can be cross-probed.
* Selected net labels and pins are not instances and are not sent. Nets are a possible later minor version.

### How klayout-tools matches them

The same rules as Follow xschem selection (`xfollow.targets`):

1. The path is taken relative to the linked cell. The segments before the last are block instance names as the
   netlist writes them (`x2[1]`). The importer keeps them as written, with no prefix added.
2. The last segment is tried as written, then with `X` in front (`M1` → `XM1`). A name that already starts with
   `x` or `X` followed by a non-letter (`x1`, `X2`) is tried only as written.
3. Every copy of an `m > 1` device matches (`XM1#1`, `XM1#2`, …), and so does the matched array holding the
   device.
4. When the device sits inside a block kept as a cell (not flattened), the block's instance matches instead.
5. Names are compared exactly, case included. TODO(verify): whether a case-insensitive fallback is needed for
   SPICE, which ignores case.

xschem prepends `spiceprefix` even to a name that already starts with it: `XM9` with `spiceprefix=X` is
netlisted as `XXM9` (checked in xschem 3.4.8RC). Matching still finds it (rule 2 tries `XXM9`), and
klayout-tools' position reader (`schematic/xschem.py`) records the position under `XXM9` as well.

## 4. Examples on the wire

A session from xschem-tools, one line each way per request (`>` sent, `<` received):

```text
> {"version": "0.1.0", "type": "ping", "id": "a1"}
< {"version": "0.1.0", "type": "pong", "in_reply_to": "a1", "app": "klayout-tools", "app_version": "0.14.0"}
> {"version": "0.1.0", "type": "select_instances", "id": "a2", "schematic": "/foss/designs/demo/inv.sch", "instances": ["M1"]}
< {"version": "0.1.0", "type": "ack", "in_reply_to": "a2", "found": ["M1"], "missing": [], "layout": {"file": "/foss/designs/demo/inv.gds", "cell": "inv"}}
```

More, valid and invalid, in [fixtures/messages](fixtures/messages/). Each `valid/*.json` is exactly one line,
as sent. Each `invalid/*` fails the schema or is not a single JSON line.
