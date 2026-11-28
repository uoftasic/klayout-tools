#!/bin/bash
# Run tools/live_verify/gui_check.py in KLayout under Xvfb with this package's macros.
set -eu
REPO="$(cd "$(dirname "$0")/../.." && pwd)"
WORK="${1:-$(mktemp -d)}"
mkdir -p "$WORK"
launcher=(xvfb-run -a -s "-screen 0 1400x900x24 -dpi 96")
if [ "${QT_QPA_PLATFORM:-}" = offscreen ]; then
  launcher=()
fi
status=0
QTDRIVE_DIR="${QTDRIVE_DIR:-${KMP_REPO:-$REPO/../klayout-magic-pcells}/tools/screenshots}" LV_WORK="$WORK" timeout 300 \
  "${launcher[@]}" \
  klayout -e -rm "$REPO/pymacros/live_verify.lym" -rm "$REPO/tools/live_verify/gui_check.py" > "$WORK/klayout.log" 2>&1 || status=$?
cat "$WORK/notes.json" 2>/dev/null || { tail -n 30 "$WORK/gui.log" "$WORK/klayout.log"; exit 1; }
echo
echo "work: $WORK"
if [ "$status" -ne 0 ]; then
  tail -n 30 "$WORK/gui.log" "$WORK/klayout.log"
  exit "$status"
fi
