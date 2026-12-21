#!/bin/bash
# Restart the kiosk inside the running desktop session.
# Pattern is anchored to the loop's own command line so it can't match an ssh/bash wrapper.
pkill -f "^/bin/bash $HOME/\.local/bin/kiosk-start\.sh" ; pkill -x chromium ; sleep 2
XDG_RUNTIME_DIR="/run/user/$(id -u)"
WAYLAND_DISPLAY="$(basename "$(ls "$XDG_RUNTIME_DIR"/wayland-? | head -1)")"
export XDG_RUNTIME_DIR WAYLAND_DISPLAY
setsid nohup "$HOME/.local/bin/kiosk-start.sh" >/tmp/kiosk.log 2>&1 </dev/null &
