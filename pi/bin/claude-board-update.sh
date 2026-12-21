#!/bin/bash
# Install a downloaded, checked Claude Board release on the Pi, and go back to the
# previous version if the new one doesn't start.
#
#   claude-board-update.sh UNPACKED_RELEASE_FOLDER VERSION
#
# The board's server runs this (detached) when you tap Update; it ships inside each
# release, so the new version's own installer and checks are used. It writes the
# outcome to ~/claude-status/.update/result.json, which the restarted server reads.
set -uo pipefail

NEW="$1" WANT="$2"
APP="$HOME/claude-status"
BIN="$HOME/.local/bin"
STATE="$APP/.update"
PREV="$STATE/previous"
mkdir -p "$STATE"

result() {  # ok version message
    printf '{"ok": %s, "version": "%s", "message": "%s", "at": %s}\n' "$1" "$2" "$3" "$(date +%s)" > "$STATE/result.json.tmp"
    mv "$STATE/result.json.tmp" "$STATE/result.json"
}

tidy() {  # remove the unpacked release (the board unpacked it into .update/release-*)
    case "$(dirname "$NEW")" in "$STATE"/release-*) rm -rf "$(dirname "$NEW")" ;; esac
}

healthy() {  # is the board up, on version $1?
    curl -s --max-time 3 http://127.0.0.1:8080/api/health 2>/dev/null \
        | python3 -c 'import json, sys; sys.exit(json.load(sys.stdin).get("version") != sys.argv[1])' "$1" 2>/dev/null
}

OLD="$(cat "$APP/VERSION" 2>/dev/null || echo unknown)"
echo "[update] $(date) installing $WANT over $OLD"

# Keep the current code (not settings or data) to go back to.
rm -rf "$PREV" && mkdir -p "$PREV/bin"
cp "$APP"/*.html "$APP"/*.js "$APP"/*.css "$APP"/*.py "$PREV/" 2>/dev/null
[ -f "$APP/VERSION" ] && cp "$APP/VERSION" "$PREV/"
[ -d "$APP/extension" ] && cp -R "$APP/extension" "$PREV/"
cp "$BIN"/kiosk-start.sh "$BIN"/kiosk-restart.sh "$BIN"/claude-board-server.sh "$PREV/bin/" 2>/dev/null

if bash "$NEW/pi/install.sh"; then
    for _ in $(seq 1 30); do
        if healthy "$WANT"; then
            echo "[update] $WANT is running"
            result true "$WANT" "Updated to $WANT"
            # Chromium only loads the extension (for apps) when it starts.
            if ! diff -rq "$PREV/extension" "$APP/extension" >/dev/null 2>&1 && pgrep -f "kiosk-start\.sh" >/dev/null; then
                echo "[update] restarting the kiosk for its new extension"
                "$BIN/kiosk-restart.sh"
            fi
            tidy
            exit 0
        fi
        sleep 2
    done
    echo "[update] $WANT didn't start"
else
    echo "[update] the installer failed"
fi

# Go back.
cp "$PREV"/* "$APP/" 2>/dev/null   # files only; the extension is a folder
rm -rf "$APP/extension"
[ -d "$PREV/extension" ] && cp -R "$PREV/extension" "$APP/"
[ -f "$PREV/VERSION" ] || rm -f "$APP/VERSION"
cp "$PREV"/bin/*.sh "$BIN/" 2>/dev/null
pkill -f "^/usr/bin/python3 server.py$" || true   # claude-board-server.sh starts the old one again
for _ in $(seq 1 20); do healthy "$OLD" && break; sleep 2; done
result false "$OLD" "Version $WANT didn't start, so the board went back to $OLD"
echo "[update] restored $OLD"
tidy
exit 1
