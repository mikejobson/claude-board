# Troubleshooting

## The screen shows the desktop, not the board

- Check the kiosk line is in `~/.config/labwc/autostart`.
- Start it by hand: `~/.local/bin/kiosk-restart.sh`, then check `/tmp/kiosk.log`.
- Check the server: `curl -s http://127.0.0.1:8080/ | head -3`. If it fails,
  see `/tmp/claude-board.log`, or run `cd ~/claude-status && python3 server.py`
  to see errors.

## The board says "Mac offline"

The usage file is more than 10 minutes old. On the Mac:

```bash
launchctl print gui/$(id -u)/local.claude-board | grep -E "state|last exit"
tail ~/.claude-board/collect.log
/usr/bin/python3 ~/.claude-board/collect.py      # run once by hand
```

If the upload fails with `Permission denied (publickey)`, the Pi doesn't have
the push key yet: run the `./pi/install.sh --push-key` step again. A Mac that's
asleep doesn't upload; the board catches up when it wakes.

## The limit boxes say "No data yet"

- The status line must be set up: `~/.claude/settings.json` should have a
  `statusLine` that runs `~/.claude-board/statusline.py`.
- Limits only arrive on Pro and Max plans, after the first reply in a Claude
  Code session. Restart Claude Code after changing settings.
- Check `~/.claude-board/plan.json` exists. If it does, wait for the next
  upload (up to 2 minutes) or run `collect.py` by hand.

## No weather

`curl -s http://127.0.0.1:8080/api/weather` on the Pi shows the last reading
and any error. Check `~/claude-status/config.json` is valid JSON, then restart
the server: `pkill -f "^/usr/bin/python3 server.py"`.

## News or releases are missing

`curl -s http://127.0.0.1:8080/api/news | head -c 500` shows them and any
errors. Anthropic News is read from the anthropic.com/news web page, so a
redesign of that page can break it until the parser in `server.py`
(`anthropic_news`) is updated.

## Touch doesn't work

Check the touchscreen appears in `libinput list-devices`. The board uses
ordinary clicks and taps, so if taps work on the desktop they'll work on the
board.

## Taking a screenshot of the Pi's screen

From an SSH session:

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export WAYLAND_DISPLAY=$(basename "$(ls $XDG_RUNTIME_DIR/wayland-? | head -1)")
grim ~/board.png
```
