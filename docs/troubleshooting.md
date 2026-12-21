# Troubleshooting

## The screen shows the desktop, not the board

- Check the kiosk line is in `~/.config/labwc/autostart`.
- Start it by hand: `~/.local/bin/kiosk-restart.sh`, then check `/tmp/kiosk.log`.
- Check the server: `curl -s http://127.0.0.1:8080/ | head -3`. If it fails,
  see `/tmp/claude-board.log`, or run `cd ~/claude-status && python3 server.py`
  to see errors.

## The board says a computer is offline

Nothing has arrived from any computer for 10 minutes. **More → Settings →
Check** lists each computer and when it last sent. On the computer:

```bash
/usr/bin/python3 ~/.claude-board/board.py status   # tries each address and says what happened
tail ~/.claude-board/collect.log
launchctl print gui/$(id -u)/local.claude-board | grep -E "state|last exit"   # macOS
systemctl --user status claude-board.timer                                     # Linux
```

- **"this computer isn't paired" / "unknown computer":** it was removed on the
  board, or the board was reinstalled. Pair again: `./install.sh --pair <board>`.
- **"timed out" or "connection refused" for every address:** the computer
  can't reach the Pi. Check they're on the same network (or both on
  Tailscale), and that `curl http://<board>:8080/api/pair` from the computer
  answers at all (a 400 or 403 there is fine, it means it's reachable).
- **"clock is out":** the computer's or the Pi's clock is more than 5 minutes
  wrong. Both normally set it from the internet.

A computer that's asleep doesn't send; the board catches up when it wakes.

## Sessions don't show, or show as idle

- Sessions that were already open when you installed only report after you
  restart them. Until then the collector shows recent ones as idle or working
  from their logs.
- Check the hooks are in `~/.claude/settings.json` (look for
  `.claude-board/hook.py`), or run the installer again.
- **Check** on the board says, for each computer, whether session alerts are
  working (it has heard from the hooks in the last day).

## The pairing code is refused

Codes work once, for 10 minutes, and 5 wrong tries end the pairing: tap
**Pair a computer** again for a new code. Type the code the board shows now,
not an earlier one.

## Night mode doesn't turn the screen off

Screen off uses `wlopm`. Check it's installed (`which wlopm`; to install it:
`sudo apt install wlopm`). Some HDMI screens ignore the standby signal: then
the board shows black instead, which uses little power on most panels.

## The backlight stays on when the screen is off

The board tells the monitor to sleep over the HDMI cable. That needs a monitor
with DDC/CI (sometimes a setting in its own menu) and the Pi's user in the `i2c`
group: `sudo usermod -aG i2c $USER`, then restart the Pi.

## The screen comes back on by itself

Some monitors disconnect for a moment a few seconds after they're turned off, and
the desktop then turns them on again. The board notices and turns the screen off
again, so you may see it light up once. If a monitor keeps doing it, the board
gives up after 10 tries and only shows black.

## The limit boxes say "No data yet"

- The status line must be set up: `~/.claude/settings.json` should have a
  `statusLine` that runs `~/.claude-board/statusline.py`.
- Limits only arrive on Pro and Max plans, after the first reply in a Claude
  Code session. Restart Claude Code after changing settings.
- Check `~/.claude-board/plan.json` exists. If it does, wait for the next
  upload (up to 2 minutes) or run `collect.py` by hand.

## No weather warnings

Official warnings cover Europe (MeteoAlarm) and the US. Elsewhere only
forecast alerts appear. **Check** shows if the warnings couldn't be fetched.
Settings can also have them limited or turned off: **More → Settings → Weather**.

## Start with the connection check

On the board, open **More → Settings**. The connection check says whether
usage, plan limits, weather, news and the status page are arriving, and what
to do about any that aren't.

## No weather

`curl -s http://127.0.0.1:8080/api/weather` on the Pi shows the last reading
and any error. If `~/claude-status/config.json` was edited by hand, check it's
valid JSON, then restart the server: `pkill -f "^/usr/bin/python3 server.py"`.

## The settings page doesn't open on my phone

- Turn on **Change settings from your phone or computer** in Settings on the
  board, and use the address it shows. If the `.local` name doesn't work on
  your phone, use the number address.
- "Too many wrong PINs": wait 10 minutes.
- Your phone must be on the same network as the Pi.

## News or releases are missing

`curl -s http://127.0.0.1:8080/api/news | head -c 500` shows them and any
errors. Anthropic News is read from the anthropic.com/news web page, so a
redesign of that page can break it until the parser in `server.py`
(`anthropic_news`) is updated.

## Touch doesn't work

Check the touchscreen appears in `libinput list-devices`. The board uses
ordinary clicks and taps, so if taps work on the desktop they'll work on the
board.

## An app doesn't open

- **"Apps start working once the board has restarted":** Chromium hasn't loaded
  the board's extension yet. Run `~/.local/bin/kiosk-restart.sh` on the Pi, or
  turn it off and on.
- **"… didn't open":** open the same address in a browser on another device. If
  it works there, use the app's IP address in case the Pi can't look up its name.
  Some apps forbid being shown inside another page; those can't be used here.

## Taking a screenshot of the Pi's screen

From an SSH session:

```bash
export XDG_RUNTIME_DIR=/run/user/$(id -u)
export WAYLAND_DISPLAY=$(basename "$(ls $XDG_RUNTIME_DIR/wayland-? | head -1)")
grim ~/board.png
```
