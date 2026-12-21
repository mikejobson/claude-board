#!/bin/bash
# Install or update Claude Board on a Raspberry Pi (run on the Pi as the desktop user).
#
#   ./install.sh                         install or update the board and kiosk
#   ./install.sh --start                 also (re)start the board on the screen now
#   ./install.sh --computer "Name" [--computer-id ID] [--platform OS]
#                                        also pair a computer, printing its key on a
#                                        CLAUDE_BOARD_PAIRED line (re-pairs ID if known)
#
# You don't normally run this yourself: ./install.sh on your computer runs it over ssh.
# Safe to run again: it never overwrites config.json, paired computers or their data.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/claude-status"
BIN="$HOME/.local/bin"
AUTOSTART="$HOME/.config/labwc/autostart"
START=0
COMPUTER="" COMPUTER_ID="" PLATFORM=""

while [ $# -gt 0 ]; do
    case "$1" in
        --start) START=1; shift ;;
        --computer) COMPUTER="${2:-}"; shift 2 ;;
        --computer-id) COMPUTER_ID="${2:-}"; shift 2 ;;
        --platform) PLATFORM="${2:-}"; shift 2 ;;
        -h|--help) sed -n '2,11p' "$0"; exit 0 ;;
        *) echo "Unknown option: $1" >&2; exit 1 ;;
    esac
done

for cmd in python3 chromium curl; do
    command -v "$cmd" >/dev/null || { echo "Missing $cmd. Install it first (sudo apt install $cmd)." >&2; exit 1; }
done

echo "Installing the board into $APP"
mkdir -p "$APP/data/machines" "$BIN"
cp "$HERE"/web/*.html "$HERE"/web/*.js "$HERE"/web/*.css "$HERE/web/server.py" "$HERE/../shared/release.py" "$APP/"
rm -rf "$APP/extension.new" && cp -R "$HERE/extension" "$APP/extension.new"
rm -rf "$APP/extension" && mv "$APP/extension.new" "$APP/extension"
cp "$HERE/../VERSION" "$APP/VERSION"
echo "Version $(cat "$APP/VERSION")"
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

# Earlier versions uploaded over ssh with a restricted key. Computers pair with the board now.
if [ -f "$HOME/.ssh/authorized_keys" ] && grep -q "claude-board-push" "$HOME/.ssh/authorized_keys"; then
    { grep -v "claude-board-push" "$HOME/.ssh/authorized_keys" || true; } > "$HOME/.ssh/authorized_keys.new"
    chmod 600 "$HOME/.ssh/authorized_keys.new"
    mv "$HOME/.ssh/authorized_keys.new" "$HOME/.ssh/authorized_keys"
    echo "Removed the old upload key (computers pair with the board now)"
fi

command -v wlopm >/dev/null || echo "Note: without wlopm, night mode can dim the screen but not turn it off (sudo apt install wlopm)."

if [ -n "$COMPUTER" ]; then
    # Pair over this ssh session, which already shows you're allowed on the Pi.
    cd "$APP"
    python3 -c '
import json, sys
import server
name, mid, platform = sys.argv[1:4]
with server.machines_lock:
    ms = server.machines()
    if mid in ms:
        ms[mid]["name"] = server.clean_name(name)
        server.write_json(server.MACHINES, ms, private=True)
        token = ms[mid]["token"]
if mid not in ms:
    mid, token = server.add_machine(name, platform)
print("Paired " + server.clean_name(name) + " with the board")
print("CLAUDE_BOARD_PAIRED " + json.dumps({"id": mid, "token": token, "board": server.host_info()}))
' "$COMPUTER" "$COMPUTER_ID" "$PLATFORM"
    cd - >/dev/null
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
Settings are on the board: More, then Settings.
Optional, hide the taskbar and desktop: see docs/setup.md, "Hide the desktop".
EOF
