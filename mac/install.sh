#!/bin/bash
# Set up Claude Board: this Mac, and the Pi over ssh.
#
#   ./install.sh pi@claude-board.local              everything, Mac and Pi
#   ./install.sh pi@claude-board.local --mac-only   just this Mac
#
# On the Mac: installs into ~/.claude-board, creates an upload key there, runs
# the collector every 2 minutes with launchd, and adds the status line to
# Claude Code if you don't already have one.
# On the Pi (one ssh login, which may ask for the Pi's password): installs the
# board and kiosk, allows the upload key, and starts the board on the screen.
# Safe to run again.
set -euo pipefail

HOST="${1:-}"
case "$HOST" in ""|-*) sed -n '2,13p' "$0"; exit 1 ;; esac
MAC_ONLY=0
[ "${2:-}" = "--mac-only" ] && MAC_ONLY=1

HERE="$(cd "$(dirname "$0")" && pwd)"
BOARD="$HOME/.claude-board"
PLIST="$HOME/Library/LaunchAgents/local.claude-board.plist"
PY=/usr/bin/python3
SETTINGS="$HOME/.claude/settings.json"

mkdir -p "$BOARD" "$(dirname "$PLIST")"
cp "$HERE/collect.py" "$HERE/statusline.py" "$BOARD/"
chmod +x "$BOARD/collect.py" "$BOARD/statusline.py"
printf '{\n  "host": "%s"\n}\n' "$HOST" > "$BOARD/config.json"

if [ ! -f "$BOARD/push_key" ]; then
    ssh-keygen -q -t ed25519 -N '' -C claude-board-push -f "$BOARD/push_key"
    echo "Created the upload key $BOARD/push_key"
fi

cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>local.claude-board</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>$BOARD/collect.py</string></array>
  <key>StartInterval</key><integer>120</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$BOARD/collect.log</string>
  <key>StandardErrorPath</key><string>$BOARD/collect.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)/local.claude-board" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$PLIST"
echo "Collector scheduled every 2 minutes (LaunchAgent local.claude-board)"

"$PY" - "$SETTINGS" "$PY $BOARD/statusline.py" <<'EOF'
import json, os, shutil, sys
path, command = sys.argv[1], sys.argv[2]
try:
    settings = json.load(open(path))
except FileNotFoundError:
    settings = {}
current = settings.get("statusLine")
if current and "statusline.py" not in json.dumps(current):
    print("Claude Code already has a status line, so it was left alone. To record plan limits,")
    print("have it pass its input to:", command, "(see docs/setup.md).")
else:
    if os.path.exists(path):
        shutil.copy(path, path + ".claude-board.bak")
    settings["statusLine"] = {"type": "command", "command": command}
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f, indent=2); f.write("\n")
    os.replace(path + ".tmp", path)
    print("Added the Claude Board status line to", path)
EOF

PUB="$(cat "$BOARD/push_key.pub")"
if [ "$MAC_ONLY" = 1 ]; then
    cat <<EOF

Last step: let this Mac upload to the Pi. On the Pi, from the repo, run:

  ./pi/install.sh --push-key "$PUB"

That key can only replace the board's usage file. Nothing else.
EOF
    exit 0
fi

echo
echo "Installing on $HOST over ssh (it may ask for the Pi's password)..."
# Send the pi/ folder and run its installer, in one ssh session.
COPYFILE_DISABLE=1 tar --no-xattrs --no-mac-metadata -C "$HERE/.." -czf - pi | ssh "$HOST" \
    "set -e; d=\$(mktemp -d); tar -xzf - -C \"\$d\"; bash \"\$d/pi/install.sh\" --start --push-key '$PUB'; rm -rf \"\$d\""

echo
echo "Sending the first usage upload..."
if "$PY" "$BOARD/collect.py"; then echo "Uploaded."; else echo "That failed; see $BOARD/collect.log. It retries every 2 minutes."; fi

cat <<EOF

All set. On the board, open More, then Settings, to set your weather location and
check the connection. To change settings from this Mac instead, turn on
"Change settings from your phone or computer" there and open the address it shows.
EOF
