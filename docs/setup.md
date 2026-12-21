# Setup

There are two halves: the **Pi**, which shows the board, and each **computer**
where you use Claude Code (macOS or Linux), which sends it your usage and
sessions. Each computer pairs with the board once.

## Requirements

- Raspberry Pi 4 or 5 with Raspberry Pi OS (Bookworm or Trixie) with desktop,
  set to log in automatically to the labwc (Wayland) desktop.
- A 1280×800 display. The layout is fixed at that size; touch is optional.
- `python3`, `chromium` and `curl` on the Pi (all included in Raspberry Pi OS
  desktop), and `wlopm` for night mode to turn the screen off (also included).
- Computers with Claude Code and `python3`. Plan limits need a Pro or Max plan.

## 1. Prepare the Pi

Install Raspberry Pi OS with the desktop, set it to log in automatically, and
turn on SSH (Raspberry Pi Imager can do both, or use `sudo raspi-config`).
Check you can reach it:

```bash
ssh pi@your-pi.local true
```

## 2. Install, from your main computer

In Terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- pi@your-pi.local
```

That downloads the latest release from GitHub, checks it against the release's
`SHA256SUMS`, and runs its installer. To read everything first, clone the repo
instead and run `./install.sh pi@your-pi.local` in it; it's the same installer.

On the Pi, in one SSH login (it may ask for the Pi's password), this:

- puts the board in `~/claude-status` and the kiosk scripts in `~/.local/bin`
- adds a line to `~/.config/labwc/autostart` so the board starts at login
- pairs this computer with the board (the SSH login already shows you're
  allowed on the Pi, so there's no code to type)
- starts the board on the screen

Nothing on the Pi needs `sudo`. Then, on this computer, it:

- copies `collect.py`, `statusline.py`, `hook.py` and `board.py` to `~/.claude-board`
- saves the board's addresses and this computer's key in
  `~/.claude-board/config.json` (readable only by you)
- runs the collector every 2 minutes: a LaunchAgent (`local.claude-board`) on
  macOS, a systemd user timer (`claude-board.timer`) on Linux
- adds to Claude Code's `~/.claude/settings.json`, after backing it up:
  - a status line, unless you already have one. It records your plan limits
    and, while you work, starts an upload every 15 seconds at most
  - hooks that report each session's state (see [How it works](how-it-works.md#sessions-and-alerts))

Finally it sends the first upload. Claude Code sessions that were already open
start reporting their state after you restart them.

To name the computer differently on the board, add `--name "Studio"`.

## 3. Add your other computers

No SSH needed. On the board, open **More → Settings → Computers** and tap
**Pair a computer**. It shows a 6-digit code, good for 10 minutes and one
computer, and the command to run. In Terminal on the other computer:

```bash
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- --pair your-pi.local
```

and type the code. That downloads the latest release from GitHub, checks it
against the release's `SHA256SUMS`, and runs its `install.sh --pair`. With a clone
of the repo, `./install.sh --pair your-pi.local` in it does the same. Any of the board's addresses works: its `.local` name, its
IP address or, with Tailscale, its Tailscale name. The computer keeps all of
them and uses whichever answers.

### Tailscale

With [Tailscale](https://tailscale.com) on the Pi and your computers, a laptop
can report to the board from anywhere, and the uploads are encrypted. Install
it on the Pi (this needs `sudo`; run it on the Pi):

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
```

Then the board's pairing screen also lists its Tailscale name, such as
`your-pi.your-tailnet.ts.net`. Pair with that name. A computer that's already
paired picks up the Tailscale name if you pair it again.

## 4. Settings

On the board, open **More → Settings**:

- **Weather:** your location (tap the search box, type a town on the
  on-screen keyboard, tap Search and pick the right place), °C or °F, and
  weather warnings: official and forecast, official only, or off.
- **Screen:** the screensaver delay, which pages rotate, and night mode:
  off, dim, or screen off, between the hours you set (30-minute steps). At
  night the screensaver comes on after 5 minutes even while Claude Code is
  busy; with screen off, the screen then turns off. A touch or an alert
  brings it back.
- **Alerts:** whether to show sessions that need you, and whether to show
  finished tasks, for replies that took at least 1, 2, 5 or 10 minutes.
- **Computers:** the paired computers and when each last reported, **Pair a
  computer**, and **Remove** (tap twice). Also **Change settings from your
  phone or computer**: when on, the board shows an address and a PIN. Open the
  address on any device on your network and enter the PIN. **New PIN** locks
  out everyone who had the old one. On a computer the page has the board's
  layout, and you can pair from it: **Pair a computer** there gives a command
  with the code already in it and a **Copy** button, so on the computer you're
  adding it's one paste into Terminal. The page says when it has paired.
- **Apps:** your own web apps, full screen on the board. Give one a name and
  an address (for Home Assistant, such as `homeassistant.local:8123`), then swipe
  left past Weather, or right from Home. In an app, swipe in from the left or right
  edge for the next one, or up from the bottom edge to go back to the board.
  **Rotates** makes it come round with the other pages. Sign in on the board's
  screen once; anyone at the screen can use the app, so give it a user without
  admin rights.
- **Check:** whether each computer, plan limits, weather, news and the status
  page are arriving, and how to fix whichever isn't.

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

Hooks don't have this limit: the installer adds its own alongside any you have.

## Configuration reference

| File | Where | What |
|---|---|---|
| `config.json` | Pi, `~/claude-status/` | Written by the Settings page: `location` (`name`, `lat`, `lon`, `cc`), `units`, `screensaver_minutes`, `rotate`, `night_mode` (`off`, `dim`, `sleep`), `night_start`, `night_end`, `alert_needs_you`, `alert_finished` (minutes, 0 is off), `weather_alerts` (`all`, `official`, `off`), `remote`, `pin` |
| `machines.json` | Pi, `~/claude-status/` | The paired computers: name and key. Owner-only. |
| `data/machines/` | Pi, `~/claude-status/` | The latest upload from each computer |
| `config.json` | Computer, `~/.claude-board/` | `board`: this computer's `id`, `token` (its key), `name` and the board's `urls`. Owner-only. |
| `sessions/` | Computer, `~/.claude-board/` | One small file per Claude Code session, kept by `hook.py` |

Page timing and the like are at the top of the script in `pi/web/index.html`
(`PAGE_MS`, `PIN_MS`, `TICK_MS`).

## Updating

When a new version is out, the board says so in the ticker and in **More → Settings → Check**.
Tap **Update now** on the board's screen. It takes about a minute, and if the new version
doesn't start, the board goes back to the one it had. Your settings, paired computers and data
are kept. Your computers then update themselves to the same version after their next upload;
**Check** shows which version each one is on. See [Releasing](releasing.md#how-updates-work)
for the details.

To update by hand instead, run the installer again. It keeps your pairing:

```bash
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- --update             # a computer, already paired
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- pi@your-pi.local     # the Pi and this computer
```

or, from a clone, `git pull` and then `./install.sh --update` or `./install.sh pi@your-pi.local`.

Installs from before pairing existed uploaded over SSH. Running the new
installer pairs the computer and removes the old upload key from the Pi.

## Uninstall

A computer:

```bash
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- --uninstall
```

(or `./install.sh --uninstall` from a clone).
That removes the collector, the status line, the hooks and `~/.claude-board`.
Then remove it from the board: **More → Settings → Computers → Remove**.

The Pi:

```bash
pkill -f kiosk-start.sh; pkill -f claude-board-server.sh; pkill -f "^/usr/bin/python3 server.py"
rm -rf ~/claude-status ~/.local/bin/{kiosk-start,kiosk-restart,claude-board-server}.sh
sed -i '/kiosk-start.sh\|Claude Board kiosk/d' ~/.config/labwc/autostart
```
