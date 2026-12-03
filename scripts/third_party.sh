#!/bin/bash
# Salt packages adopted as-is (roadmap Phase 0.6) that the iic-osic-tools image
# does not ship. The image already carries the JKU productivity suite (align,
# move, pin, library manager, auto-backup, layer shortcuts, NetlistImport) in
# ~/.klayout/salt; this adds mwolodzk's instance browser and instance freeze at
# pinned commits. Clones once into $THIRD_PARTY (default: next to this repo,
# so it persists under /foss/designs), then links into ~/.klayout/salt.
#
#   scripts/third_party.sh            # clone if missing, check out the pins, link
#
# Shortcuts: instance browser Ctrl+Alt+I; freeze Ctrl+Alt+F / Ctrl+Alt+Shift+F /
# Ctrl+Alt+G. None clash with ours (live verify Ctrl+Alt+D / Ctrl+Alt+L) or the
# JKU suite (Ctrl+Shift+N/O/S/M).
# Caveat: a freeze does not survive a save (GDS drops property keys over 65535,
# OASIS reads them back as strings); see tests/schematic/test_props.py.
set -eu
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${THIRD_PARTY:-$(dirname "$REPO")/third_party}"
mkdir -p "$DEST" ~/.klayout/salt
while read -r name sha; do
  dir="$DEST/$name"
  if [ ! -d "$dir/.git" ]; then
    git clone -q "https://github.com/mwolodzk/$name" "$dir"
  fi
  git -c safe.directory='*' -C "$dir" checkout -q "$sha" 2>/dev/null || {
    git -c safe.directory='*' -C "$dir" fetch -q origin && git -c safe.directory='*' -C "$dir" checkout -q "$sha"; }
  ln -sfn "$dir" ~/.klayout/salt/"$name"
  echo "third_party: $name @ ${sha:0:7}"
done <<'PINS'
klayout-instance-browser-plugin 2c795ae0c90e76af71693e6cc74f632a238bba41
klayout-instance-freeze-plugin 7a2229cbc8125c47f95e3abaefb0177dccdd1182
PINS
