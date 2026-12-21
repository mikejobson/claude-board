#!/bin/bash
# Set up Claude Board on this computer (macOS or Linux), and on the Pi.
#
#   ./install.sh pi@claude-board.local     Install or update the board on the Pi over ssh,
#                                          then set up this computer and pair it with the board.
#   ./install.sh --pair claude-board.local Set up this computer and pair it with a board that's
#                                          already running. The board shows the code: More,
#                                          Settings, Computers, Pair a computer. No ssh needed,
#                                          so use this for your other computers. Any address
#                                          works: .local name, IP address, Tailscale name.
#   ./install.sh --uninstall               Remove Claude Board from this computer.
#   ./install.sh --update                  Install this version's files over an existing setup
#                                          (keeps the pairing). update.py runs this by itself.
#
#   --name "Studio"                        How this computer is named on the board
#                                          (default: its computer name).
#   --code 123456                          The pairing code, instead of typing it when asked.
#
# On this computer it installs into ~/.claude-board, runs the collector every
# 2 minutes, and adds a status line (plan limits) and hooks (session alerts) to
# Claude Code. Safe to run again.
set -euo pipefail

usage() { sed -n '2,22p' "$0"; exit 1; }
HOST="" PAIR="" NAME="" CODE="" UNINSTALL=0 UPDATE=0
while [ $# -gt 0 ]; do
    case "$1" in
        --pair) PAIR="${2:-}"; [ -n "$PAIR" ] || usage; shift 2 ;;
        --name) NAME="${2:-}"; shift 2 ;;
        --code) CODE="${2:-}"; [[ "$CODE" =~ ^[0-9]{6}$ ]] || { echo "--code takes the 6-digit code the board shows" >&2; exit 1; }; shift 2 ;;
        --uninstall) UNINSTALL=1; shift ;;
        --update) UPDATE=1; shift ;;
        -h|--help) usage ;;
        -*) echo "Unknown option: $1" >&2; usage ;;
        *) HOST="$1"; shift ;;
    esac
done
[ -n "$HOST$PAIR" ] || [ "$UNINSTALL" = 1 ] || [ "$UPDATE" = 1 ] || usage

HERE="$(cd "$(dirname "$0")" && pwd)"
BOARD="$HOME/.claude-board"
OS="$(uname -s)"
if [ "$OS" = Darwin ]; then PY=/usr/bin/python3; else PY="$(command -v python3 || true)"; fi
[ -n "$PY" ] && [ -x "$PY" ] || { echo "Needs python3." >&2; exit 1; }
SETTINGS="$HOME/.claude/settings.json"
PLIST="$HOME/Library/LaunchAgents/local.claude-board.plist"
UNIT_DIR="$HOME/.config/systemd/user"

# Claude Code's settings: add (or, with "remove", take out) our status line and hooks.
claude_settings() {
    "$PY" - "$SETTINGS" "$PY $BOARD/statusline.py" "$PY $BOARD/hook.py" "$1" <<'EOF'
import json, os, re, shutil, subprocess, sys
path, status_cmd, hook_cmd, action = sys.argv[1:5]
try:
    settings = json.load(open(path))
except FileNotFoundError:
    settings = {}
before = json.dumps(settings, sort_keys=True)
ours = lambda h: ".claude-board/hook.py" in json.dumps(h)
hooks = settings.get("hooks") or {}
for event in list(hooks):  # take out our old entries, keep everyone else's
    kept = [m for m in hooks[event] if not ours(m)]
    if kept: hooks[event] = kept
    else: del hooks[event]
current = settings.get("statusLine")
def has_interrupt():
    """Claude Code tells hooks about interrupts from 2.1.335; an older one may not know the event's name."""
    for exe in ("claude", os.path.expanduser("~/.local/bin/claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude"):
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=20).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        m = re.match(r"(\d+)\.(\d+)\.(\d+)", out)
        if m:
            return tuple(map(int, m.groups())) >= (2, 1, 335)
    return False
if action == "remove":
    if current and ".claude-board/statusline.py" in json.dumps(current):
        del settings["statusLine"]
else:
    entry = lambda: [{"type": "command", "command": hook_cmd, "async": True, "timeout": 10}]
    for event in ("SessionStart", "SessionEnd", "UserPromptSubmit", "Stop", "Notification", "PermissionRequest"):
        hooks.setdefault(event, []).append({"hooks": entry()})
    if has_interrupt():   # Claude Code runs this one in the foreground whatever "async" says
        hooks.setdefault("Interrupt", []).append({"hooks": entry()})
    for event in ("PreToolUse", "PostToolUse"):
        hooks.setdefault(event, []).append({"matcher": "*", "hooks": entry()})
    if current and "statusline.py" not in json.dumps(current):
        print("Claude Code already has a status line, so it was left alone. To record plan limits,")
        print("have it pass its input to:", status_cmd, "(see docs/setup.md).")
    else:
        settings["statusLine"] = {"type": "command", "command": status_cmd}
if hooks: settings["hooks"] = hooks
else: settings.pop("hooks", None)
if json.dumps(settings, sort_keys=True) != before:
    if os.path.exists(path):
        shutil.copy(path, path + ".claude-board.bak")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".tmp", "w") as f:
        json.dump(settings, f, indent=2); f.write("\n")
    os.replace(path + ".tmp", path)
    print(("Took Claude Board out of " if action == "remove" else "Added Claude Board's status line and hooks to ") + path)
EOF
}

if [ "$UNINSTALL" = 1 ]; then
    if [ "$OS" = Darwin ]; then
        launchctl bootout "gui/$(id -u)/local.claude-board" 2>/dev/null || true
        rm -f "$PLIST"
    elif [ -f "$UNIT_DIR/claude-board.timer" ]; then
        systemctl --user disable --now claude-board.timer 2>/dev/null || true
        rm -f "$UNIT_DIR/claude-board.timer" "$UNIT_DIR/claude-board.service"
        systemctl --user daemon-reload 2>/dev/null || true
    fi
    [ -f "$SETTINGS" ] && claude_settings remove
    rm -rf "$BOARD"
    echo "Removed Claude Board from this computer. To take it off the board too: More, Settings, Computers."
    exit 0
fi

mkdir -p "$BOARD"
chmod 700 "$BOARD"
if [ "$UPDATE" = 1 ] && [ ! -f "$BOARD/config.json" ]; then
    echo "Claude Board isn't set up on this computer yet. Run ./install.sh --pair ADDRESS." >&2; exit 1
fi
# Each file is copied then renamed into place, so a hook starting meanwhile never reads half a file.
for f in "$HERE/collect.py" "$HERE/statusline.py" "$HERE/board.py" "$HERE/hook.py" "$HERE/update.py" \
         "$HERE/../shared/release.py" "$HERE/../VERSION"; do
    cp "$f" "$BOARD/.$(basename "$f").new" && mv -f "$BOARD/.$(basename "$f").new" "$BOARD/$(basename "$f")"
done
chmod +x "$BOARD"/*.py
echo "Claude Board $(cat "$BOARD/VERSION") on this computer"
rm -f "$BOARD/push_key" "$BOARD/push_key.pub"   # the old ssh upload key, no longer used
[ -n "$NAME" ] || NAME="$("$PY" -c 'import sys; sys.path.insert(0, sys.argv[1]); import board; print(board.computer_name())' "$BOARD")"

if [ "$OS" = Darwin ]; then
    mkdir -p "$(dirname "$PLIST")"
    [ -f "$PLIST" ] && cp "$PLIST" "$PLIST.prev"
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
    if [ "$UPDATE" = 0 ] || ! cmp -s "$PLIST" "$PLIST.prev"; then  # an update leaves a running collector be
        launchctl bootout "gui/$(id -u)/local.claude-board" 2>/dev/null || true
        launchctl bootstrap "gui/$(id -u)" "$PLIST"
    fi
    rm -f "$PLIST.prev"
    echo "Collector scheduled every 2 minutes (LaunchAgent local.claude-board)"
elif systemctl --user show-environment >/dev/null 2>&1; then
    mkdir -p "$UNIT_DIR"
    cat > "$UNIT_DIR/claude-board.service" <<EOF
[Unit]
Description=Claude Board collector

[Service]
Type=oneshot
ExecStart=$PY $BOARD/collect.py
StandardOutput=append:$BOARD/collect.log
StandardError=append:$BOARD/collect.log
EOF
    cat > "$UNIT_DIR/claude-board.timer" <<EOF
[Unit]
Description=Run the Claude Board collector every 2 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable --now claude-board.timer >/dev/null
    echo "Collector scheduled every 2 minutes (systemd user timer claude-board.timer)"
else
    echo "No launchd or systemd user session here. Run $PY $BOARD/collect.py every 2 minutes"
    echo "some other way, such as cron:  */2 * * * * $PY $BOARD/collect.py >> $BOARD/collect.log 2>&1"
fi

claude_settings add

if [ "$UPDATE" = 1 ]; then
    echo "Updated. Claude Code sessions pick up any changes to the hooks when they restart."
    exit 0
fi

if [ -n "$HOST" ]; then
    echo
    echo "Installing on $HOST over ssh (it may ask for the Pi's password)..."
    ID="$("$PY" -c 'import json,sys; print((json.load(open(sys.argv[1])).get("board") or {}).get("id",""))' "$BOARD/config.json" 2>/dev/null || true)"
    if [ "$OS" = Darwin ]; then TARFLAGS="--no-xattrs --no-mac-metadata"; else TARFLAGS=""; fi
    OUT="$(mktemp)"
    # Send the pi/ folder and run its installer in one ssh session. That also pairs this
    # computer: a line of its output carries the key, which goes into config.json, not onto the screen.
    # shellcheck disable=SC2086
    COPYFILE_DISABLE=1 tar $TARFLAGS -C "$HERE/.." -czf - pi shared VERSION \
        | ssh "$HOST" "set -e; d=\$(mktemp -d); tar -xzf - -C \"\$d\"; bash \"\$d/pi/install.sh\" --start --computer $(printf %q "$NAME") --computer-id '$ID' --platform $OS; rm -rf \"\$d\"" \
        | tee "$OUT" | { grep -v '^CLAUDE_BOARD_PAIRED ' || true; }
    PAIRED="$(grep '^CLAUDE_BOARD_PAIRED ' "$OUT" | cut -d' ' -f2- || true)"
    rm -f "$OUT"
    [ -n "$PAIRED" ] || { echo "The Pi didn't pair this computer; see the messages above." >&2; exit 1; }
    printf '%s' "$PAIRED" | "$PY" "$BOARD/board.py" save-pairing "$HOST" "$NAME"
    echo "Paired $NAME with the board."
else
    echo
    "$PY" "$BOARD/board.py" pair "$PAIR" --name "$NAME" ${CODE:+--code "$CODE"}
fi

echo
echo "Sending the first upload..."
if "$PY" "$BOARD/collect.py" && "$PY" "$BOARD/board.py" status >/dev/null; then echo "Uploaded."
else echo "That failed; see $BOARD/collect.log. It retries every 2 minutes."; fi

cat <<EOF

All set. On the board, open More, then Settings, to set your weather location,
alerts and night mode, and to check the connection. To add another computer, run
this on it (the board shows the code: More, Settings, Computers, Pair a computer):
  curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- --pair <the board's address>
Restart any Claude Code sessions that are already open, so they pick up the hooks.
EOF
