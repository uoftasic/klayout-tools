#!/bin/sh
# The plugin test suites in the pinned image, besides tests/power (scripts/test_power.sh runs that one):
#   tests/docs          the docs: relative links resolve, design docs tied to the roadmap
#   tests/pdk         the shared rule table: legacy-table equality, gLayout export, rule probes
#   tests/schematic           schematic-driven layout: import, update, terminals, opens/shorts (5T OTA)
#   tests/route         click-and-route: the engine, and the reference designs routed from placement
#   tests/designs       reference designs: schematics vs build.py, sdl mapping, ngspice testbenches
#   tests/gui           Tools > Schematic-driven layout under Xvfb (skips without klayout-tools in ~/.klayout/salt)
#   tests/matching      CC_ARRAY: pattern core, placement, routing with Magic + netgen LVS
#   tests/gen           sky130_gen / gf180mcu_gen guard rings and via stacks
#   tests/lvs           the PDKs' KLayout LVS decks on PCell inverters and routed arrays
#   tests/verify   live DRC: clipping, tier 0, the PDK deck as tier 1
# The image carries every PDK, so the gf180mcuD tests in these suites
# (test_gf180.py, the gf180mcuD inverter) run in the same job; each one skips
# only if its PDK files are missing.
exec "$(dirname "$0")/in_image.sh" 'set -e
export KMP_PDK=sky130A KMP_PDKS=sky130A PYTHONPATH=python${PYTHONPATH:+:$PYTHONPATH}
for s in docs core pdk schematic rtl route designs gui matching gen lvs; do
  echo "== tests/$s"
  python3 -m unittest discover -s tests/$s -t . "$@"
done
echo "== tests/verify"
python3 tests/verify/run.py' "$@"
