#!/bin/bash
# Kiosk launcher for the Claude status board; restarts Chromium if it crashes.
KIOSK_URL="${KIOSK_URL:-http://127.0.0.1:8080/}"   # override to test a page, e.g. ...?page=usage&hold=1
SERVER_URL="http://127.0.0.1:8080/"
pgrep -f "claude-board-server\.sh" >/dev/null || \
    setsid nohup "$HOME/.local/bin/claude-board-server.sh" >/tmp/claude-board.log 2>&1 </dev/null &
for _ in $(seq 60); do curl -sf -o /dev/null "$SERVER_URL" && break; sleep 1; done
# Shows your own web apps on the board (Settings, Apps). Chromium needs the switch turned back on in some builds.
APPS="$HOME/claude-status/extension"
command -v wlopm >/dev/null && wlopm --on "*"   # left off if the board was restarted while asleep
while true; do
    # shellcheck disable=SC2086  # KIOSK_FLAGS is meant to split into several options
    chromium \
        --kiosk --noerrdialogs --disable-infobars --no-first-run \
        --ozone-platform=wayland --enable-wayland-ime \
        --touch-events=enabled --disable-pinch --overscroll-history-navigation=0 \
        --disable-features=TranslateUI,DisableLoadExtensionCommandLineSwitch --check-for-update-interval=31536000 \
        --disable-session-crashed-bubble --password-store=basic \
        --load-extension="$APPS" \
        $KIOSK_FLAGS --app="$KIOSK_URL"   # KIOSK_FLAGS: extra Chromium options, for testing
    echo "[kiosk] Chromium exited, restarting in 3s..."
    sleep 3
done
