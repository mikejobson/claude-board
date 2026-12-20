#!/bin/bash
# Install or update Claude Board on a Raspberry Pi (run on the Pi as the desktop user).
#
#   ./install.sh                         install or update the board and kiosk
#   ./install.sh --push-key "ssh-ed25519 AAAA... claude-board-push"
#                                        also allow that key to upload usage data
#   ./install.sh --start                 also (re)start the board on the screen now
#
# You don't normally run this yourself: ./install.sh on your Mac runs it over ssh.
# Safe to run again: it never overwrites config.json or collected data.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/claude-status"
BIN="$HOME/.local/bin"
AUTOSTART="$HOME/.config/labwc/autostart"
PUSH_KEY=""
START=0

while [ $# -gt 0 ]; do
    case "$1" in
        --push-key) PUSH_KEY="${2:-}"; shift 2 ;;
        --start) START=1; shift ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 1 ;;
    esac
done

for cmd in python3 chromium curl; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd. Install it first (sudo apt install $cmd)." >&2; exit 1; }
done

echo "Installing the board into $APP"
mkdir -p "$APP/data" "$BIN"
cp "$HERE"/web/*.html "$HERE"/web/*.js "$HERE"/web/*.css "$HERE/web/server.py" "$APP/"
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

# A running server keeps the old code; claude-board-server.sh starts the new one.
pkill -f "^/usr/bin/python3 server.py$" 2>/dev/null && echo "Restarted the board's server" || true

if [ "$START" = 1 ]; then
    if ls /run/user/"$(id -u)"/wayland-? >/dev/null 2>&1; then
        "$BIN/kiosk-restart.sh"
        echo "Started the board on the screen"
    else
        echo "No desktop session yet: the board starts at the next login."
    fi
fi

cat <<EOF

Done. The board starts by itself at each login. To restart it: $BIN/kiosk-restart.sh
Set your weather location on the board: More, then Settings.
Optional, hide the taskbar and desktop: see docs/setup.md, "Hide the desktop".
EOF
