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

## 1. The Pi

Clone the repo and run the installer as the user that logs in to the desktop:

```bash
git clone https://github.com/mikejobson/claude-board.git
cd claude-board
./pi/install.sh
```

This puts the board in `~/claude-status`, the kiosk scripts in `~/.local/bin`
and a line in `~/.config/labwc/autostart` so the kiosk starts at login.

Set your location in `~/claude-status/config.json` (find coordinates on any map):

```json
{
  "location": { "name": "Bath", "lat": 51.381, "lon": -2.359 }
}
```

Start the kiosk without logging out:

```bash
~/.local/bin/kiosk-restart.sh
```

### Hide the desktop (optional)

To stop the taskbar and desktop icons appearing around the board, comment out
the panel and file manager in the system autostart. This needs `sudo`:

```bash
sudo cp /etc/xdg/labwc/autostart /etc/xdg/labwc/autostart.orig
sudo sed -i -E 's/^([^#].*(pcmanfm-pi|wf-panel-pi).*)$/# \1/' /etc/xdg/labwc/autostart
```

Undo it with `sudo cp /etc/xdg/labwc/autostart.orig /etc/xdg/labwc/autostart`.

## 2. The Mac

Check you can reach the Pi first (`ssh pi@your-pi true`), then:

```bash
git clone https://github.com/mikejobson/claude-board.git
cd claude-board
./mac/install.sh pi@your-pi
```

This:

- copies `collect.py` and `statusline.py` to `~/.claude-board`
- saves the Pi's address in `~/.claude-board/config.json`
- creates an upload key, `~/.claude-board/push_key`
- runs the collector every 2 minutes with a LaunchAgent, `local.claude-board`
- adds a status line to Claude Code (`~/.claude/settings.json`), unless you
  already have one; it backs up the file first. Besides recording plan
  limits, it starts an upload every 15 seconds at most while you work, so
  the board keeps up with you

It finishes by printing a command for the Pi.

### If you already have a status line

Claude Code allows one status line. The board's status line is what records
your plan limits, so to keep yours as well, have your script pass Claude Code's
input on to the board's script and print your own line. For example:

```bash
#!/bin/bash
input=$(cat)
echo "$input" | /usr/bin/python3 ~/.claude-board/statusline.py >/dev/null
# ...your own status line, using "$input"...
```

## 3. Let the Mac upload

On the Pi, run the command the Mac installer printed. It looks like this:

```bash
./pi/install.sh --push-key "ssh-ed25519 AAAA... claude-board-push"
```

It adds the key to `~/.ssh/authorized_keys` with a forced command, so it can
only replace the usage file.

Within 2 minutes the Usage page fills in. The plan limit boxes fill in after
your next Claude Code reply.

## Configuration reference

| File | Where | What |
|---|---|---|
| `config.json` | Pi, `~/claude-status/` | `location`: `name`, `lat`, `lon` for the weather |
| `config.json` | Mac, `~/.claude-board/` | `host`: the Pi's SSH address, such as `pi@claude-board.local` |

`CLAUDE_BOARD_HOST` overrides the Mac's `host` setting.

Page timing, colours and the like are at the top of the script in
`pi/web/index.html` (`PAGE_MS`, `PIN_MS`, `TICK_MS`).

## Updating

Pull the repo and run the installers again. They keep your settings and data.

```bash
git pull && ./pi/install.sh && ~/.local/bin/kiosk-restart.sh   # Pi
git pull && ./mac/install.sh pi@your-pi                         # Mac
```

After updating `server.py`, restart the server too:
`pkill -f "^/usr/bin/python3 server.py"`. Its supervisor starts it again within
3 seconds.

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
