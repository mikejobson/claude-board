#!/bin/bash
# Kiosk launcher for the Claude status board; restarts Chromium if it crashes.
KIOSK_URL="http://127.0.0.1:8080/"
pgrep -f "claude-board-server\.sh" >/dev/null || \
    setsid nohup "$HOME/.local/bin/claude-board-server.sh" >/tmp/claude-board.log 2>&1 </dev/null &
for i in $(seq 60); do curl -sf -o /dev/null "$KIOSK_URL" && break; sleep 1; done
while true; do
    chromium \
        --kiosk --noerrdialogs --disable-infobars --no-first-run \
        --ozone-platform=wayland --enable-wayland-ime \
        --touch-events=enabled --disable-pinch --overscroll-history-navigation=0 \
        --disable-features=TranslateUI --check-for-update-interval=31536000 \
        --disable-session-crashed-bubble --password-store=basic \
        --app="$KIOSK_URL"
    echo "[kiosk] Chromium exited, restarting in 3s..."
    sleep 3
done
