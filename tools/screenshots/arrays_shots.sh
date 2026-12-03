#!/bin/bash
# Make matched array in KLayout's GUI under Xvfb: the pictures of designs/README.md (selection with the
# sidebar's Matched arrays folder, the dialog, the result). Same set-up as cc_shots.sh: this repository linked
# into ~/.klayout/salt. The layout renders are tools/screenshots/designs_shots.py.
#
#   tools/screenshots/arrays_shots.sh            # writes docs/img/designs/arrays-*.png
set -eu
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
OUT="${1:-$REPO/docs/img/designs}"
WORK="$(mktemp -d)"
mkdir -p "$OUT" "$WORK/raw"
env KMP_PDKS=sky130A PDK=sky130A KMP_SHOT_WORK="$WORK" timeout 600 \
  xvfb-run -a -s "-screen 0 1440x900x24 -dpi 96" \
  klayout -nc -e -rm "$REPO/tools/screenshots/arrays_gui.py" > "$WORK/klayout.log" 2>&1 || true
if [ ! -f "$WORK/done-arrays" ]; then
  echo "arrays_gui.py failed:" >&2; tail -n 30 "$WORK/arrays-gui.log" "$WORK/klayout.log" >&2 || true
  echo "work directory: $WORK" >&2; exit 1
fi
cp "$WORK"/raw/arrays-*.png "$OUT"/
rm -rf "$WORK"
