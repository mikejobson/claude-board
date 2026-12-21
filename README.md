# Claude Board

A touchscreen dashboard for a Raspberry Pi that shows what Claude Code is
doing on your computers, tells you when a session needs you, and shows your
Claude plan limits, usage, Claude service status, the latest Claude Code
releases and Anthropic news. It's hosted by a small pixel critter whose sky
matches your local weather.

> Unofficial. This is a personal project and isn't made, endorsed or supported by Anthropic.

![Home: the critter's weather scene with the plan limits at the bottom right](docs/screenshots/home.png)

| Sessions | A session needs you | Weather, with warnings |
|---|---|---|
| ![Sessions page](docs/screenshots/sessions.png) | ![Alert](docs/screenshots/alert.png) | ![Weather page](docs/screenshots/weather.png) |

| Usage | Status | News |
|---|---|---|
| ![Usage page](docs/screenshots/usage.png) | ![Status page](docs/screenshots/status.png) | ![News page](docs/screenshots/news.png) |

| Settings | Screensaver | |
|---|---|---|
| ![Settings page](docs/screenshots/settings.png) | ![Screensaver](docs/screenshots/screensaver.png) | |

*Screenshots use demo data.*

## What it shows

- **Home:** a pixel critter that works, juggles several sessions, waves when
  Claude needs you, celebrates when a long task finishes, idles, sleeps or
  worries, in a scene that follows the weather where you are: sun, moon and
  stars, cloud, rain (it gets an umbrella), snow, fog, wind and
  thunderstorms, and sunglasses on warm days. Your 5-hour and weekly plan
  limits sit in a small panel at the bottom right; tap it for details.
- **Sessions:** every Claude Code session on every paired computer: working
  (and on what, such as "Editing index.html"), waiting for you, finished, or
  idle, with how long, its tokens today and its model.
- **Alerts:** when a session waits for your permission, a question or a plan
  review, the board shows it across the top, wakes from the screensaver or
  night mode, and the critter waves. It can also tell you when a long task
  finishes. Tap to dismiss.
- **Usage:** Claude Code tokens, cost at API list prices, responses and
  sessions, added up across your computers: today, a 7-day chart, today by
  hour, and the split by model.
- **Status:** every service from [status.claude.com](https://status.claude.com),
  with active and recent incidents.
- **More**, a menu with:
  - **News:** the latest Claude Code releases and Anthropic news.
  - **Weather:** conditions now, the next 24 hours, 7 days, and weather
    warnings: official ones from your national weather service (Europe and
    the US), and alerts worked out from the forecast (strong gusts, heavy
    rain, snow, ice, frost, heat).
  - **Settings:** weather location, units, the screensaver, night mode,
    alerts, which pages rotate, pairing computers, changing settings from
    your phone, a connection check that says what's wrong and how to fix it,
    and updates: tap to install a new version, and your computers follow.
- **Ticker:** a rotating headline bar across the top.
- **Screensaver:** after an hour (you choose) with no touches and no Claude
  Code running, a sleeping critter, a large clock and the weather, drifting
  so nothing burns in.
- **Sleep:** under More, turns the screen off until you tap it or Claude needs you.
- **Your own web apps:** Home Assistant or anything else on your network, full
  screen, a swipe away. Alerts still show on top. Add them in Settings, Apps.
- **Night mode:** between the hours you set, the board dims, or turns the
  screen off, and comes back for alerts or a touch.

The pages rotate on their own. Tap a tab or swipe to choose one (it stays for
2 minutes), and tap anything for details.

## How it fits together

```
 Each computer where you use Claude Code            Raspberry Pi (kiosk)
 ───────────────────────────────────────            ─────────────────────────────────────
 Claude Code ─ status line ─▶ plan limits           server.py on port 8080
            └─ hooks ───────▶ session states          ├─ the board (Chromium, kiosk mode)
 ~/.claude/projects/*.jsonl ─▶ usage                  ├─ adds up usage from every computer
                    │                                 ├─ news, releases, weather, warnings
                    ▼                                 └─ /settings (optional, from your phone)
 collect.py / hook.py ── HTTP, signed with this computer's key ──▶ /api/push
```

Claude Code's usage and sessions only exist on the computers where you run
it, so each one runs a small collector and sends them to the Pi. Each
computer pairs with the board once, with a code shown on the screen, and
signs every upload with its own key. It works on your home network or over
[Tailscale](https://tailscale.com).

## Get started

You need a Raspberry Pi with Raspberry Pi OS (desktop, labwc), a 1280×800
screen (ideally touch), and a Mac or Linux computer running Claude Code. The
plan limit boxes need a Pro or Max plan.

Turn on SSH on the Pi, then in Terminal on your computer:

```bash
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- pi@your-pi.local
```

That one command installs the board on the Pi over SSH and starts it, sets up
this computer and pairs it with the board. Then set your weather location on
the board: **More → Settings**.

To add another computer, no SSH needed: on the board open **More → Settings →
Computers → Pair a computer**, then on the other computer:

```bash
curl -fsSL https://raw.githubusercontent.com/mikejobson/claude-board/main/get.sh | bash -s -- --pair your-pi.local
```

(or the board's IP address, or its Tailscale name) and type the code the board shows.

These download the latest release from GitHub, check it against its published
checksums, and run its `install.sh`; nothing is left behind but the install.
Rather read it first, or work from a clone? `git clone` this repo and run
`./install.sh` with the same options. Full steps are in [docs/setup.md](docs/setup.md).

## Docs

- [Setup](docs/setup.md): installing, pairing computers, Tailscale, settings
- [How it works](docs/how-it-works.md): data sources, alerts, security, what leaves your network
- [Troubleshooting](docs/troubleshooting.md)
- [Releasing](docs/releasing.md): versions, updates, and how a release reaches boards and computers

## Privacy and security

- The board's server listens on your network so your computers can send it
  data, but other devices can reach only three things: pairing (needs the
  6-digit code the board shows for 10 minutes after you tap Pair, and works
  once), uploads (need a paired computer's key; each upload is signed, so the
  key never crosses the network) and, only if you turn it on, the settings
  page (needs the PIN on the screen; with it you can change settings and pair or
  remove computers, but not install updates). Everything else, including your usage,
  answers only to the Pi itself.
- What your computers send: usage totals, and for each session the project
  folder's name, its state and a short description of the current step, such
  as "Editing index.html" or the description Claude gives a command. Never
  your prompts, Claude's replies, file contents or the commands themselves.
  On your home network that travels unencrypted; over Tailscale it's
  encrypted.
- The hooks only watch: they print nothing and never change what Claude Code
  does, and run in the background so they never slow it down.
- The Pi calls status.claude.com, api.github.com, anthropic.com, Open-Meteo
  (with your location's coordinates) and MeteoAlarm or the US National
  Weather Service for warnings, and OpenStreetMap when you search for a town
  or to look up your location's country once. See [How it works](docs/how-it-works.md).
- Updates come only from this repository's GitHub releases, over HTTPS, checked against the
  checksums published with them. A board installs one only when you tap Update on its screen;
  computers then follow it, only ever to a newer version.
- Costs are estimates at API list prices, not what a Claude plan charges.

## Licence

[MIT](LICENSE). Claude and Anthropic are trademarks of Anthropic, PBC.
Weather warnings in Europe come from [MeteoAlarm](https://meteoalarm.org)
(CC BY 4.0).
