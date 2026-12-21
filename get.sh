#!/bin/bash
# Install Claude Board on this computer straight from GitHub, without cloning the repo.
# Run it in Terminal on the computer, with your board's address:
#
#   curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- --pair your-pi.local
#
# It downloads the latest release (or the one you name with --version X.Y.Z), checks it
# against the release's SHA256SUMS, and runs that release's install.sh with your options:
#
#   ... | bash -s -- --pair your-pi.local --name "Studio"   pair this computer with a board
#   ... | bash -s -- pi@your-pi.local                       install the board on a Pi, and pair this computer
#   ... | bash -s -- --uninstall                            remove Claude Board from this computer
#
# Works on macOS and Linux. Needs curl, tar and python3.
set -euo pipefail

REPO="${CLAUDE_BOARD_REPO:-mikejobson/claude-board}"
VERSION="" ARGS=()
while [ $# -gt 0 ]; do
    case "$1" in
        --version) VERSION="${2:-}"; shift 2 ;;
        *) ARGS+=("$1"); shift ;;
    esac
done

fail() { echo "Claude Board: $*" >&2; exit 1; }
for tool in curl tar python3; do
    command -v "$tool" >/dev/null || fail "needs $tool. On a Mac, python3 comes with the Command Line Tools: xcode-select --install"
done

if [ -z "$VERSION" ]; then
    # github.com/.../releases/latest redirects to .../releases/tag/vX.Y.Z
    url="$(curl -fsSLI -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest")" \
        || fail "couldn't reach GitHub"
    VERSION="${url##*/v}"
fi
VERSION="${VERSION#v}"
[[ "$VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || fail "no release found (got '$VERSION')"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
NAME="claude-board-$VERSION.tar.gz"
BASE="https://github.com/$REPO/releases/download/v$VERSION"
echo "Downloading Claude Board $VERSION from github.com/$REPO..."
curl -fsSL -o "$TMP/$NAME" "$BASE/$NAME" || fail "couldn't download $NAME"
curl -fsSL -o "$TMP/SHA256SUMS" "$BASE/SHA256SUMS" || fail "couldn't download SHA256SUMS"

want="$(awk -v n="$NAME" '$2 == n || $2 == "*"n {print $1}' "$TMP/SHA256SUMS")"
if command -v sha256sum >/dev/null; then got="$(sha256sum "$TMP/$NAME" | cut -d' ' -f1)"
else got="$(shasum -a 256 "$TMP/$NAME" | cut -d' ' -f1)"; fi
[ -n "$want" ] && [ "$want" = "$got" ] || fail "the download doesn't match its checksum, so it wasn't installed"
echo "Checksum OK."

tar -xzf "$TMP/$NAME" -C "$TMP"
INSTALLER="$TMP/claude-board-$VERSION/install.sh"
[ -f "$INSTALLER" ] || fail "the release has no install.sh"

# With curl | bash, this script is on stdin; give the installer the terminal, so it can ask for the pairing code.
if [ -t 0 ] || ! { : </dev/tty; } 2>/dev/null; then
    bash "$INSTALLER" "${ARGS[@]+"${ARGS[@]}"}"
else
    bash "$INSTALLER" "${ARGS[@]+"${ARGS[@]}"}" </dev/tty
fi
