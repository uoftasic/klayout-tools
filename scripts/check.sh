#!/bin/bash
# Run the tests in this container (no docker needed), with the PDK variables the tests expect.
#
#   scripts/check.sh              the fast tier: no Magic, netgen, xschem or GUI runs
#   scripts/check.sh full         every suite, then tests/verify
#   scripts/check.sh schematic route    named suites (folders under tests/; verify is tests/verify/run.py)
#   scripts/check.sh times        every test module on its own, slowest first (to revise the fast tier)
#   scripts/check.sh -j 2 ...     test modules run side by side, 4 by default ($KT_JOBS); -j 1 one at a time
#
# Prints one line per suite with its time, result and skip count, then the skipped tests by name, and exits
# non-zero if any module failed. A run can pass while skipping what matters: read the skips.
# scripts/run_tests.py does the running (parallel jobs, deck threads, TMPDIR, leftover processes).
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

# Each run's logs and scratch files go under out/logs (made here; a missing folder used to stop a run), unless
# TMPDIR names another folder.
export TMPDIR="${TMPDIR:-$(pwd)/out/logs}"
mkdir -p "$TMPDIR" || exit 1

exec python3 scripts/run_tests.py "$@"
