#!/bin/sh
# Run the test suites in the pinned iic-osic-tools image from a clean clone, on any Linux machine with Docker.
# TESTING.md explains the tiers, what they cover and how to add a test.
#
#   scripts/test_in_docker.sh                 the fast tier (about a minute)
#   scripts/test_in_docker.sh full            every suite, then tests/verify (35 to 75 minutes on 6 cores)
#   scripts/test_in_docker.sh gui sim         named suites (folders under tests/)
#   scripts/test_in_docker.sh -j 2 full       options go to scripts/check.sh (-j: modules side by side)
#
# What it does:
# * klayout-magic-pcells: $KMP_REPO if set, else ../klayout-magic-pcells if it is a checkout of the version
#   grain.xml pins, else a shallow clone of that version into out/kmp-<version> (made once, reused).
# * The image: the iic-osic-tools 2026.11 digest scripts/in_image.sh pins (pulled when missing).
# * Logs go to out/logs/check.*; the JUnit summary to out/logs/junit.xml ($KT_JUNIT overrides).
# * GUI tests run KLayout under xvfb-run with a KLayout home of their own (tests/gui/__init__.py, klayout_env), so
#   no other Salt package (the image's LayerShortcutsPlugin asks "Shortcut Conflict" in a modal box) can stop them.
# * $RUSTEDA_BIN: a folder with rustdrc and rustlvs (scripts/install.sh --with-rust builds them), put on PATH in the
#   image for the experimental Rust checks' tests; without it those tests skip.
#
# Exits non-zero if a module failed. Read the skip list at the end of the output: a pass can hide skips.
set -eu
REPO="$(cd "$(dirname "$0")/.." && pwd)"
cd "$REPO"
command -v docker >/dev/null || { echo "test_in_docker.sh: docker is needed" >&2; exit 2; }
command -v git >/dev/null || { echo "test_in_docker.sh: git is needed" >&2; exit 2; }

KMP_VERSION=$(sed -n '/<depends>/,/<\/depends>/s:.*<version>\(.*\)</version>.*:\1:p' grain.xml | head -n1)
[ -n "$KMP_VERSION" ] || { echo "test_in_docker.sh: no klayout-magic-pcells version in grain.xml" >&2; exit 2; }
mkdir -p out/logs
if [ -z "${KMP_REPO:-}" ]; then
  sibling="$REPO/../klayout-magic-pcells"
  if [ -d "$sibling/.git" ] && [ "$(git -C "$sibling" describe --tags --exact-match 2>/dev/null)" = "v$KMP_VERSION" ]; then
    KMP_REPO="$sibling"
  else
    KMP_REPO="$REPO/out/kmp-$KMP_VERSION"
    if [ ! -d "$KMP_REPO/.git" ]; then
      echo "== klayout-magic-pcells v$KMP_VERSION into $KMP_REPO"
      git clone --quiet --depth 1 --branch "v$KMP_VERSION" \
        "${KMP_URL:-https://github.com/uoftasic/klayout-magic-pcells.git}" "$KMP_REPO"
    fi
  fi
fi
export KMP_REPO

JUNIT="${KT_JUNIT:-out/logs/junit.xml}"
case "$JUNIT" in
  /*|*..*|*[!A-Za-z0-9._/-]*) echo "test_in_docker.sh: KT_JUNIT must be a plain relative path inside the repository" >&2
                             exit 2 ;;
esac
# in_image.sh passes the arguments after the command on to it as "$@" (after a placeholder $0)
exec scripts/in_image.sh 'set -e
if [ -n "${KT_RUSTEDA_BIN:-}" ]; then export PATH="$KT_RUSTEDA_BIN:$PATH"; fi
export TMPDIR=/repo/out/logs
mkdir -p "$TMPDIR"
exec scripts/check.sh --junit /repo/'"$JUNIT"' "$@"' "$@"
