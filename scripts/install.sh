#!/usr/bin/env bash
# Install klayout-tools and klayout-magic-pcells into KLayout without Salt Mine (until DOC-2 lists them).
# What it does and its options: usage() below, or run it with --help.
set -euo pipefail

KT_URL=https://github.com/uoftasic/klayout-tools.git
KMP_URL=https://github.com/uoftasic/klayout-magic-pcells.git
DIR="${XDG_DATA_HOME:-$HOME/.local/share}/klayout-tools-src"
REF=main

# The help text is here rather than read back from this file, so --help also works under curl | bash.
usage() {
  cat <<'EOF'
Install klayout-tools and klayout-magic-pcells into KLayout without Salt Mine (until DOC-2 lists them).

Clones both repositories (or updates existing clones), checks out the klayout-magic-pcells version that
klayout-tools' grain.xml names, links both into KLayout's Salt folder and runs the installation check.
Run it again to update.

  scripts/install.sh                       # klayout-tools main, into ~/.local/share/klayout-tools-src
  scripts/install.sh --ref v0.12.0         # a tagged release instead of main
  scripts/install.sh --dir ~/src           # where the clones go
  curl -fsSL https://raw.githubusercontent.com/uoftasic/klayout-tools/main/scripts/install.sh | bash
  curl -fsSL https://raw.githubusercontent.com/uoftasic/klayout-tools/main/scripts/install.sh | bash -s -- --help

KLAYOUT_HOME (default ~/.klayout) is honoured. An existing install that is not a link into the --dir folder
(a Salt Mine install, a folder, a link to a checkout of your own) is left alone, and the script stops and says so.
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --dir) DIR="$2"; shift 2 ;;
    --ref) REF="$2"; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2 ;;
  esac
done

# The links in the Salt folder point into $DIR: a relative --dir would make them relative to the Salt folder.
case "$DIR" in
  /*) ;;
  *) DIR="$PWD/$DIR" ;;
esac
while [ "${DIR%/}" != "$DIR" ] && [ "$DIR" != / ]; do DIR="${DIR%/}"; done
while case "$DIR" in */./*) true ;; *) false ;; esac; do DIR="${DIR%%/./*}/${DIR#*/./}"; done
case "$DIR" in */.) DIR="${DIR%/.}" ;; esac

say() { printf '\n== %s\n' "$*"; }
die() { printf 'install.sh: %s\n' "$*" >&2; exit 1; }

command -v git >/dev/null || die "git is needed"
command -v klayout >/dev/null || echo "note: klayout is not on PATH; KLayout 0.30.5 or newer is needed"

SALT="${KLAYOUT_HOME:-$HOME/.klayout}/salt"
# same_dir: whether folders $1 and $2 are the same folder (both exist), however they are written
same_dir() {
  [ -d "$1" ] && [ -d "$2" ] && [ "$(cd "$1" && pwd -P)" = "$(cd "$2" && pwd -P)" ]
}
# check_link: stop unless $SALT/$1 is free or a link this script made: one into $DIR, however $DIR is written,
# or a relative link to <folder>/$1 (what versions before 0.16 made from a relative --dir; it dangles)
check_link() {
  local link="$SALT/$1" current
  if [ -L "$link" ]; then
    current=$(readlink "$link")
    case "$current" in
      "$DIR"/*) ;;
      /*/"$1") same_dir "${current%/*}" "$DIR" || die "$link links to $current, not into $DIR. Remove the link (or run with --dir set to the folder it points into), then run this again" ;;
      /*) die "$link links to $current, not into $DIR. Remove the link (or run with --dir set to the folder it points into), then run this again" ;;
      */"$1"|"$1") ;;
      *) die "$link links to $current, not into $DIR. Remove the link (or run with --dir set to the folder it points into), then run this again" ;;
    esac
  elif [ -e "$link" ]; then
    die "$link already exists and is not a link (a Salt Mine install?). Remove it in Tools > Manage Packages, then run this again"
  fi
}
# before anything is cloned, so a refused run changes nothing
for name in klayout-magic-pcells klayout-tools; do check_link "$name"; done

# fetch: clone $1 into $2, or update the clone there; then check out $3
fetch() {
  local url="$1" dest="$2" ref="$3"
  if [ -d "$dest/.git" ]; then
    if [ -n "$(git -C "$dest" status --porcelain --untracked-files=no)" ]; then
      die "$dest has local changes; commit or stash them, or use another --dir"
    fi
    git -C "$dest" fetch --quiet --tags origin
  elif [ -e "$dest" ]; then
    die "$dest exists and is not a git clone"
  else
    git clone --quiet "$url" "$dest"
  fi
  if git -C "$dest" show-ref --verify --quiet "refs/remotes/origin/$ref"; then
    git -C "$dest" checkout --quiet -B "$ref" "origin/$ref"          # a branch: follow it
  else
    git -C "$dest" checkout --quiet "$ref"                          # a tag or commit
  fi
  echo "$(basename "$dest"): $(git -C "$dest" describe --tags --always)"
}

mkdir -p "$DIR"
say "klayout-tools ($REF)"
fetch "$KT_URL" "$DIR/klayout-tools" "$REF"

# the klayout-magic-pcells version klayout-tools depends on, from its grain.xml
KMP_VERSION=$(sed -n '/<depends>/,/<\/depends>/s:.*<version>\(.*\)</version>.*:\1:p' "$DIR/klayout-tools/grain.xml" | head -n1)
[ -n "$KMP_VERSION" ] || die "no klayout-magic-pcells version in grain.xml"
say "klayout-magic-pcells (v$KMP_VERSION)"
fetch "$KMP_URL" "$DIR/klayout-magic-pcells" "v$KMP_VERSION"

mkdir -p "$SALT"
say "linking into $SALT"
for name in klayout-magic-pcells klayout-tools; do
  target="$DIR/$name"
  link="$SALT/$name"
  check_link "$name"
  ln -sfn "$target" "$link"
  echo "$link -> $target"
done

say "checking the installation"
if command -v python3 >/dev/null && PYTHONPATH="$DIR/klayout-tools/python${PYTHONPATH:+:$PYTHONPATH}" \
    python3 -m klayout_tools doctor; then
  :
else
  echo "Some checks failed (above). The packages are installed; fix what the check names, or run"
  echo "klayout-tools > Check installation... inside KLayout, which uses KLayout's own Python."
fi

say "done"
echo "Restart KLayout: the klayout-tools menu appears in the menu bar. Run this script again to update."
# This script edits no xschemrc (docs/contracts/xschem/environment.md, rules 1 and 2).
echo "Cross-probing with xschem through xschem-tools: hook each project's xschemrc with"
echo "  xschem-tools/scripts/hook-xschemrc.sh <project>/xschemrc"
echo "(see docs/contracts/xschem/environment.md in klayout-tools)."
