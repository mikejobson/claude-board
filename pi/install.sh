#!/bin/bash
# Install or update Claude Board on a Raspberry Pi (run on the Pi as the desktop user).
#
#   ./install.sh                         install or update the board and kiosk
#   ./install.sh --push-key "ssh-ed25519 AAAA... claude-board-push"
#                                        also allow that key to upload usage data
#
# Safe to run again: it never overwrites config.json or collected data.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/claude-status"
BIN="$HOME/.local/bin"
AUTOSTART="$HOME/.config/labwc/autostart"
PUSH_KEY=""

while [ $# -gt 0 ]; do
    case "$1" in
        --push-key) PUSH_KEY="${2:-}"; shift 2 ;;
        -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 1 ;;
    esac
done

for cmd in python3 chromium curl; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd. Install it first (sudo apt install $cmd)." >&2; exit 1; }
done

echo "Installing the board into $APP"
mkdir -p "$APP/data" "$BIN"
cp "$HERE/web/index.html" "$HERE/web/server.py" "$APP/"
[ -f "$APP/config.json" ] || cp "$HERE/config.example.json" "$APP/config.json"

echo "Installing kiosk scripts into $BIN"
cp "$HERE/bin/kiosk-start.sh" "$HERE/bin/kiosk-restart.sh" "$HERE/bin/claude-board-server.sh" "$BIN/"
chmod +x "$BIN/kiosk-start.sh" "$BIN/kiosk-restart.sh" "$BIN/claude-board-server.sh"

mkdir -p "$(dirname "$AUTOSTART")"
touch "$AUTOSTART"
if ! grep -q "kiosk-start.sh" "$AUTOSTART"; then
    printf '\n# Claude Board kiosk\n%s &\n' "$BIN/kiosk-start.sh" >> "$AUTOSTART"
    echo "Added the kiosk to $AUTOSTART"
fi

if [ -n "$PUSH_KEY" ]; then
    case "$PUSH_KEY" in
        ssh-ed25519\ *|ssh-rsa\ *|ecdsa-*) ;;
        *) echo "--push-key doesn't look like a public key" >&2; exit 1 ;;
    esac
    mkdir -p "$HOME/.ssh"; chmod 700 "$HOME/.ssh"
    touch "$HOME/.ssh/authorized_keys"
    # This key can only replace usage.json: the forced command ignores whatever
    # the client asks to run, and "restrict" turns off shells, forwarding and ttys.
    LINE="restrict,command=\"cat > claude-status/data/usage.json.tmp && mv -f claude-status/data/usage.json.tmp claude-status/data/usage.json\" $PUSH_KEY"
    { grep -v "claude-board-push" "$HOME/.ssh/authorized_keys" || true; echo "$LINE"; } > "$HOME/.ssh/authorized_keys.new"
    mv "$HOME/.ssh/authorized_keys.new" "$HOME/.ssh/authorized_keys"
    chmod 600 "$HOME/.ssh/authorized_keys"
    echo "Allowed the push key (upload of usage.json only)"
fi

cat <<EOF

Done. Next:
  - Set your location in $APP/config.json (name, lat, lon).
  - Start or restart the kiosk now:  $BIN/kiosk-restart.sh
    (it also starts by itself at the next login)
  - Optional, hide the taskbar and desktop: see docs/setup.md, "Hide the desktop".
EOF
