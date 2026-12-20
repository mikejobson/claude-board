# Setup

There are two halves: the **Pi**, which shows the board, and the **Mac** where
you use Claude Code, which sends it your usage. They need to reach each other
over SSH on your network.

## Requirements

- Raspberry Pi 4 or 5 with Raspberry Pi OS (Bookworm or Trixie) with desktop,
  set to log in automatically to the labwc (Wayland) desktop.
- A 1280×800 display. The layout is fixed at that size; touch is optional.
- `python3`, `chromium` and `curl` on the Pi (all included in Raspberry Pi OS desktop).
- A Mac with Claude Code. Plan limits need a Pro or Max plan.

## 1. Prepare the Pi

Install Raspberry Pi OS with the desktop, set it to log in automatically, and
turn on SSH (Raspberry Pi Imager can do both, or use `sudo raspi-config`).
Check you can reach it from the Mac:

```bash
ssh pi@your-pi.local true
```

## 2. Install, from the Mac

```bash
git clone https://github.com/mikejobson/claude-board.git
cd claude-board
./install.sh pi@your-pi.local
```

On the Mac, this:

- copies `collect.py` and `statusline.py` to `~/.claude-board`
- saves the Pi's address in `~/.claude-board/config.json`
- creates an upload key, `~/.claude-board/push_key`
- runs the collector every 2 minutes with a LaunchAgent, `local.claude-board`
- adds a status line to Claude Code (`~/.claude/settings.json`), unless you
  already have one; it backs up the file first. Besides recording plan
  limits, it starts an upload every 15 seconds at most while you work, so
  the board keeps up with you

Then, in one SSH login to the Pi (it may ask for the Pi's password), it:

- puts the board in `~/claude-status` and the kiosk scripts in `~/.local/bin`
- adds a line to `~/.config/labwc/autostart` so the board starts at login
- allows the upload key, restricted so it can only replace the usage file
- starts the board on the screen

Finally it sends the first usage upload. Nothing on the Pi needs `sudo`.

To set up only the Mac (say, to point a second Mac at the same Pi), add
`--mac-only`; it prints the one command to run on the Pi. To install on the Pi
by hand, clone the repo there and run `./pi/install.sh --start`.

## 3. Settings

On the board, open **More → Settings**:

- **Weather location:** tap the search box, type a town on the on-screen
  keyboard, tap Search and pick the right place. Small places that Open-Meteo
  doesn't know are looked up on OpenStreetMap.
- **Units:** °C and km/h, or °F and mph.
- **Screensaver after:** off, 15 minutes, 30 minutes, 1 hour or 2 hours with
  no touches. It never starts while Claude Code is working.
- **Pages that rotate:** leave any page out of the rotation. It's still a tap
  away.
- **Change settings from your phone or computer:** when on, the board shows an
  address and a PIN. Open the address on any device on your network and enter
  the PIN. Tap **New PIN** to lock out everyone who had the old one.
- **Connection check:** whether usage, plan limits, weather, news and the
  status page are arriving, and how to fix whichever isn't.

Settings are saved in `~/claude-status/config.json` on the Pi.

## Hide the desktop (optional)

To stop the taskbar and desktop icons appearing around the board, comment out
the panel and file manager in the system autostart. This needs `sudo`, so run
it on the Pi:

```bash
sudo cp /etc/xdg/labwc/autostart /etc/xdg/labwc/autostart.orig
sudo sed -i -E 's/^([^#].*(pcmanfm-pi|wf-panel-pi).*)$/# \1/' /etc/xdg/labwc/autostart
```

Undo it with `sudo cp /etc/xdg/labwc/autostart.orig /etc/xdg/labwc/autostart`.

## If you already have a status line

Claude Code allows one status line. The board's status line is what records
your plan limits, so to keep yours as well, have your script pass Claude Code's
input on to the board's script and print your own line. For example:

```bash
#!/bin/bash
input=$(cat)
echo "$input" | /usr/bin/python3 ~/.claude-board/statusline.py >/dev/null
# ...your own status line, using "$input"...
```

Within 2 minutes the Usage page fills in. The plan limit boxes fill in after
your next Claude Code reply.

## Configuration reference

| File | Where | What |
|---|---|---|
| `config.json` | Pi, `~/claude-status/` | Written by the Settings page: `location` (`name`, `lat`, `lon`), `units`, `screensaver_minutes`, `rotate`, `remote`, `pin` |
| `config.json` | Mac, `~/.claude-board/` | `host`: the Pi's SSH address, such as `pi@claude-board.local` |

`CLAUDE_BOARD_HOST` overrides the Mac's `host` setting.

Page timing, colours and the like are at the top of the script in
`pi/web/index.html` (`PAGE_MS`, `PIN_MS`, `TICK_MS`).

## Updating

Pull the repo and run the installers again. They keep your settings and data.

```bash
git pull && ./install.sh pi@your-pi.local
```

That updates both machines and restarts the board.

## Uninstall

Pi:

```bash
pkill -f kiosk-start.sh; pkill -f claude-board-server.sh; pkill -f "^/usr/bin/python3 server.py"
rm -rf ~/claude-status ~/.local/bin/{kiosk-start,kiosk-restart,claude-board-server}.sh
sed -i '/kiosk-start.sh\|Claude Board kiosk/d' ~/.config/labwc/autostart
sed -i '/claude-board-push/d' ~/.ssh/authorized_keys
```

Mac:

```bash
launchctl bootout gui/$(id -u)/local.claude-board
rm ~/Library/LaunchAgents/local.claude-board.plist
rm -rf ~/.claude-board
```

Then remove the `statusLine` entry from `~/.claude/settings.json`.
