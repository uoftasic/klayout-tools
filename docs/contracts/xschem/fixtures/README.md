# Contract fixtures

Shared test data. Both repositories' tests read these files; neither edits them outside the change process in
[../README.md](../README.md#changing-the-contract).

| Folder | Contents | A test checks |
|---|---|---|
| `messages/valid/` | One message per file, exactly one line, as sent on the wire | Each line parses and passes [messages.schema.json](../messages.schema.json) |
| `messages/invalid/` | Messages a sender must never write; `.txt` files are lines that are not a single JSON object | Each fails to parse as one line, or fails the schema. The file name says why |
| `sim-config/valid/`, `sim-config/invalid/` | Sim configs | Each passes or fails [sim-config.schema.json](../sim-config.schema.json) |
| `pvt-results/valid/`, `pvt-results/invalid/` | PVT batch results files | Each passes or fails [pvt-results.schema.json](../pvt-results.schema.json). The file name says why |
| `xschemrc/` | `hook-block.txt` (the exact block), four project folders with an `xschemrc`: `unhooked`, `hooked` (the result of appending the block to `unhooked`), `hooked-before-pdk`, `created` (what `hook-xschemrc.sh --create` writes); `expected.json` (what doctor reports for each) | The block in `environment.md` is `hook-block.txt`; `hooked` is `unhooked` + empty line + block; xschem-tools' `hook-xschemrc.sh` turns a copy of `unhooked` into `hooked`, leaves `hooked` alone, and with `--create` writes `created` for a missing file |
| `sch/` | `inv.sch` + `inv.sym` (a sky130A inverter DUT), `tb_inv.sch` (its testbench), `tb_inv.sim.json` (the testbench's config) | The DUT imports with no unmapped devices; the testbench's SIMCMD and SIMMODELS markers carry the config's SHA-256; with `lvs_ignore 1` the testbench's sources are not netlisted; the testbench simulates in ngspice and writes `tb_inv.raw` |

`messages/valid/newer_minor.json` carries a later minor version than the contract's: a receiver of this
major must accept it.

`sch/` needs xschem's `devices` and the sky130A `sky130_fd_pr` symbols: netlist it with
`--rcfile $PDK_ROOT/sky130A/libs.tech/xschem/xschemrc` and the `sch/` folder on `XSCHEM_LIBRARY_PATH`.
After editing `tb_inv.sim.json`, update the `sha256=` in both of `tb_inv.sch`'s blocks
(`sha256sum tb_inv.sim.json`).
