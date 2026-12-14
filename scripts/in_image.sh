#!/bin/sh
# Run a shell command inside the pinned iic-osic-tools image, with this
# repository mounted at /repo and the working directory set to it, and
# klayout-magic-pcells mounted at /kmp.
#
#   scripts/in_image.sh 'python3 tools/build_manifest.py --all --check'
#   KMP_IMAGE_PDK=gf180mcuD scripts/in_image.sh 'python3 -m klayout_magic_pcells doctor'
#
# KMP_IMAGE overrides the image. KMP_IMAGE_PDK (default sky130A) is the
# image's PDK variable inside the container: the image's login profile sets
# KLAYOUT_PATH and the PDK's KLayout setup from it. The login shell (bash -l)
# matters: PATH and the PDK variables come from the image's /etc/profile.d
# script.
set -eu
IMAGE="${KMP_IMAGE:-hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# klayout-magic-pcells (the dependency), mounted at /kmp: $KMP_REPO, else a sibling checkout.
KMP="$(cd "${KMP_REPO:-$REPO/../klayout-magic-pcells}" && pwd)"
# Create out/ before docker mounts the repository, so nothing is created as root.
mkdir -p "$REPO/out"
CMD="$1"
shift
# $RUSTEDA_BIN: a folder with rustdrc and rustlvs, mounted read-only and named in $KT_RUSTEDA_BIN inside
RUST_ARGS=""
if [ -n "${RUSTEDA_BIN:-}" ]; then
  RUSTEDA_BIN="$(cd "$RUSTEDA_BIN" && pwd)"
  RUST_ARGS="yes"
fi
exec docker run --rm --user "$(id -u):$(id -g)" \
  ${RUST_ARGS:+-v "$RUSTEDA_BIN:/opt/rusteda:ro" -e KT_RUSTEDA_BIN=/opt/rusteda} \
  -e PDK="${KMP_IMAGE_PDK:-sky130A}" -e KMP_IMAGE="$IMAGE" -e KMP_CACHE_DIR=/repo/out/cache \
  -e KMP_REPO=/kmp -v "$KMP:/kmp:ro" \
  -v "$REPO:/repo" -w /repo "$IMAGE" --skip \
  bash -lc "$CMD" kmp "$@"
