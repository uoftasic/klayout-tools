# Device-parameter translation layer

Roadmap: **PDK-2** (1–2 weeks). Status: plan only; plan the adapters in detail before building.
Open decisions: none yet.

Today each PDK speaks its own PCell parameters. The `sdl` maps (`sdl/maps/<pdk>.json`) turn netlist values into
them, and each layout script carries a `PROFILE` per PDK (`conn_gates`, `botc`/`topc`, `guard` on sky130A;
`glc`/`grc`/`gtc`/`gbc` and a turned device on gf180mcuD). A neutral description of a device (kind and voltage
class, W, L, fingers, multiplier, where the gate contacts go, whether gates are joined, guard ring and its sides,
body tie, S/D metal) with one adapter per PDK would let a design, a generator or a profile name what it wants
once. With IHP SG13G2 as a third PDK (PDK-1), this pays off three ways.

- **PDKs don't have the same parameters.** Each adapter declares, per neutral parameter, one of: maps to these
  PCell parameters (with a unit or scale), emulated by the adapter (e.g. joined gates drawn as a metal bar where the PDK's
  cell has no `conn_gates`), or not available (reported, with the closest the PDK offers). PDK-only parameters
  keep the PDK's default unless asked for by name (pass-through), so nothing is lost.
- **Equivalence, not identity:** minimum L, voltage classes and model names differ (sky130 `nfet_01v8` L 0.15
  against gf180 `nfet_03v3` L 0.28); the adapter says which device is the counterpart and what was rounded, so
  porting a schematic or a layout script between PDKs is a reviewed step, not a silent one.
- **Used by:** the importer (the maps become generated from it), the designs' profiles, CC_ARRAY's unit cells,
  the router's knowledge of where a device's terminals can be reached, the power FET ports (PWR-7, PWR-8) and
  per-instance power device choice (SCH-2), whose W-to-(nx, ny) and finger/waffle maps are the first two
  adapters.

**Exit:** the OTA's two `PROFILE`s collapse into one neutral description plus the adapters, and its layouts on
both PDKs come out as now.
