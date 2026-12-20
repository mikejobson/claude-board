# Claude Board

A touchscreen dashboard for a Raspberry Pi that shows your Claude plan limits,
Claude Code usage, Claude service status and the latest Claude Code releases
and Anthropic news, hosted by a small pixel critter whose sky matches your
local weather.

> Unofficial. This is a personal project and isn't made, endorsed or supported by Anthropic.

![Home: the critter's weather scene and the plan limits as battery boxes](docs/screenshots/home.png)

| Usage | Status | Weather |
|---|---|---|
| ![Usage page](docs/screenshots/usage.png) | ![Status page](docs/screenshots/status.png) | ![Weather page](docs/screenshots/weather.png) |

| News | Settings | Screensaver |
|---|---|---|
| ![News page](docs/screenshots/news.png) | ![Settings page](docs/screenshots/settings.png) | ![Screensaver](docs/screenshots/screensaver.png) |

*Screenshots use demo usage data.*

## What it shows

- **Home:** a pixel critter that works, idles, sleeps or worries depending on
  what you're doing, in a scene that follows the weather where you are: sun,
  moon and stars, cloud, rain (it gets an umbrella), snow, fog and
  thunderstorms. Your 5-hour and weekly plan limits are battery-style boxes.
- **Usage:** today's Claude Code tokens, cost at API list prices, responses
  and sessions, a 7-day chart, today by hour, and the split by model.
- **Status:** every service from [status.claude.com](https://status.claude.com),
  with active and recent incidents.
- **More**, a menu with:
  - **News:** the latest Claude Code releases and Anthropic news.
  - **Weather:** conditions now, the next 24 hours and 7 days.
  - **Settings:** weather location (search by town, with an on-screen
    keyboard), °C or °F, the screensaver, which pages rotate, changing
    settings from your phone, and a connection check that says what's wrong
    and how to fix it.
- **Ticker:** a rotating headline bar across the top.
- **Screensaver:** after an hour (you choose) with no touches and no Claude
  Code running, the screen goes dark apart from a sleeping critter, a large
  clock and the weather, drifting slowly so nothing burns in. A touch, or
  Claude Code starting work, wakes it.

The pages rotate on their own. Tap a tab or swipe to choose one (it stays
for 2 minutes), and tap anything for details.

## How it fits together

```
 Mac (where you use Claude Code)                  Raspberry Pi (kiosk)
 ───────────────────────────────                  ─────────────────────────────────
 Claude Code ─ status line ─▶ plan.json           server.py on port 8080   
 ~/.claude/projects/*.jsonl  │ (starts uploads)     ├─ serves the board (index.html)
        │                    ▼                      ├─ /api/news    GitHub releases + anthropic.com/news
        ▼                                           ├─ /api/weather Open-Meteo
                                                    └─ /settings    (optional, from your phone, with a PIN)
 collect.py (≤15 s while working, else 2 min) ── ssh, upload-only key ─▶ data/usage.json
                                                   Chromium in kiosk mode ◀─ status.claude.com
```

Claude Code's usage only exists on the computer where you run it, so a small
collector on your Mac totals it and uploads one JSON file to the Pi. The key it
uses can only replace that file. Everything else is fetched by the Pi.

## Get started

You need a Raspberry Pi with Raspberry Pi OS (desktop, labwc), a 1280×800
screen (ideally touch), and a Mac running Claude Code. The plan limit boxes
need a Pro or Max plan.

Turn on SSH on the Pi, then on your Mac:

```bash
git clone https://github.com/mikejobson/claude-board.git
cd claude-board
./install.sh pi@your-pi.local
```

That one command sets up the Mac, installs the board on the Pi over SSH, lets
the Mac upload to it, and starts the board on the screen. Then set your
weather location on the board: **More → Settings**.

Full steps are in [docs/setup.md](docs/setup.md).

## Docs

- [Setup](docs/setup.md): Pi and Mac installation, hiding the desktop, configuration
- [How it works](docs/how-it-works.md): data sources, refresh times, what leaves your network
- [Troubleshooting](docs/troubleshooting.md)

## Privacy and security

- The board's server listens on `127.0.0.1` only, unless you turn on
  changing settings from another device. Then it also listens on your network,
  but other devices can reach only the settings page, and only with the PIN
  shown on the Pi's screen (5 wrong tries lock that device out for 10
  minutes). They can never see your usage.
- The Mac uploads with its own SSH key, which the Pi restricts to replacing
  `usage.json`: no shell, no other commands, no forwarding.
- Usage data stays between your Mac and your Pi. The Pi calls
  status.claude.com, api.github.com, anthropic.com and Open-Meteo (with your
  location's coordinates), and OpenStreetMap only when you search for a town. See [How it works](docs/how-it-works.md).
- Costs are estimates at API list prices, not what a Claude plan charges.

## Licence

[MIT](LICENSE). Claude and Anthropic are trademarks of Anthropic, PBC.
