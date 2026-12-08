#!/bin/bash
# Run the tests in this container (no docker needed), with the PDK variables the tests expect.
#
#   scripts/check.sh              the fast tier: no Magic, netgen, xschem or GUI runs (about a minute)
#   scripts/check.sh full         every suite, then tests/verify (about 25 minutes)
#   scripts/check.sh schematic route    named suites (folders under tests/; verify is tests/verify/run.py)
#   scripts/check.sh times        every test module on its own, slowest first (to revise the fast tier)
#
# Prints one line per step with its time, result and skip count, and exits non-zero if any step failed.
# A run can pass while skipping what matters: read the skip counts.
set -u
cd "$(dirname "$0")/.."

# The container's default is PDK=ihp-sg13g2; the tests are written for sky130A (gf180mcuD cases pick their own).
export PDK=sky130A KMP_PDKS=sky130A KMP_PDK=sky130A
export KMP_REPO="${KMP_REPO:-$(cd .. && pwd)/klayout-magic-pcells}"
[ -d "$KMP_REPO/python/klayout_magic_pcells" ] ||
  echo "warning: no klayout-magic-pcells at $KMP_REPO (set KMP_REPO); tests that need it will skip" >&2
# tests/gui runs KLayout with the Salt packages installed; link both checkouts there unless a package of that name
# is already installed (as in the pinned image, which has neither).
SALT="$HOME/.klayout/salt"
if mkdir -p "$SALT" 2>/dev/null; then
  [ -e "$SALT/klayout-tools" ] || ln -s "$(pwd)" "$SALT/klayout-tools"
  [ -e "$SALT/klayout-magic-pcells" ] || [ ! -d "$KMP_REPO" ] || ln -s "$KMP_REPO" "$SALT/klayout-magic-pcells"
fi

SUITES="docs core pdk schematic rtl route designs gui power matching gen lvs pex sim"

# The fast tier: every module that ran in under 10 s on its own with nothing skipped (scripts/check.sh times,
# Nov 29, 2026; about 40 s together). The rest build devices through Magic, run the PDK decks, netgen,
# xschem or LibreLane, or drive the GUI: full or the named suite covers them. Re-time when a module grows.
FAST="
tests.docs.test_docs tests.docs.test_contract_xschem
tests.core.test_core tests.core.test_overlay_store tests.gui.test_klayout_env tests.core.test_imports tests.core.test_install_script
tests.pdk.test_tables tests.pdk.test_lyp
tests.schematic.test_sdl tests.schematic.test_session tests.schematic.test_props tests.schematic.test_eco tests.schematic.test_overrides
tests.schematic.test_passives tests.schematic.test_stdcells tests.schematic.test_xschem tests.rtl.test_rtl tests.rtl.test_pin_editing tests.rtl.test_supply_pins tests.rtl.test_digital tests.rtl.test_history tests.schematic.test_abstract
tests.schematic.test_net_tracer tests.schematic.test_constraints
tests.route.test_maze tests.route.test_move tests.route.test_nets
tests.matching.test_pattern tests.matching.test_checker
tests.power.test_unit tests.power.test_ron tests.power.test_gate tests.power.test_erc
tests.pex.test_pex.TestNetlist tests.sim.test_config.TestAssemble tests.sim.test_power_stage.TestTemplate
tests.lvs.test_signoff_results.TestNetgenMatched tests.lvs.test_signoff_results.TestTclWord
tests.designs.test_density tests.designs.test_magic_logs.TestMagicFailureLines tests.designs.test_receipts tests.sim.test_pvt tests.sim.test_runner
"

LOG=$(mktemp -d "${TMPDIR:-/tmp}/check.XXXXXX")
failed=0
summary=()

step() {   # step <label> <command...>
  local label=$1; shift
  local log="$LOG/${label//\//_}.log" t0=$SECONDS rc
  "$@" > "$log" 2>&1; rc=$?
  local result
  result=$(grep -E '^(OK|FAILED)' "$log" | tail -1)     # "OK (skipped=N)" carries the skip count
  [ -n "$result" ] || result="rc=$rc (no unittest summary)"
  if [ $rc -ne 0 ]; then
    failed=1
    result="$result  -> $log"
  fi
  summary+=("$(printf '%-34s %5ss  %s' "$label" $((SECONDS - t0)) "$result")")
  printf '%-34s %5ss  %s\n' "$label" $((SECONDS - t0)) "$result"
}

suite() {
  if [ "$1" = verify ]; then
    step verify python3 tests/verify/run.py
  elif [ -d "tests/$1" ]; then
    step "tests/$1" python3 -m unittest discover -s "tests/$1" -t .
  else
    echo "unknown suite: $1 (have: $SUITES verify)" >&2
    exit 2
  fi
}

mode=${1:-fast}
case $mode in
  fast)
    # shellcheck disable=SC2086
    step fast python3 -m unittest $FAST
    ;;
  full)
    for s in $SUITES verify; do suite "$s"; done
    ;;
  times)
    for f in tests/*/test_*.py; do m=${f%.py}; step "${m//\//.}" python3 -m unittest "${m//\//.}"; done
    step verify python3 tests/verify/run.py
    printf '%s\n' "${summary[@]}" | sort -k2 -n -r > "$LOG/times.txt"
    summary=(); echo "--"; cat "$LOG/times.txt"
    ;;
  -h|--help)
    sed -n '2,11p' "$0"; exit 0
    ;;
  *)
    for s in "$@"; do suite "$s"; done
    ;;
esac

if [ ${#summary[@]} -gt 1 ]; then
  echo "--"
  printf '%s\n' "${summary[@]}"
fi
if [ $failed -ne 0 ]; then
  echo "FAILED (logs in $LOG)"
  exit 1
fi
rm -rf "$LOG"
echo "passed"
