# How it works

## Pieces

| Piece | Runs on | Does |
|---|---|---|
| `pi/web/index.html` | Pi, in Chromium | The whole board: layout, animations, touch, polling, screensaver |
| `pi/web/settings.js`, `settings.css` | Pi, in Chromium | The settings, shared by the board's Settings page and `settings.html` |
| `pi/web/settings.html` | Your phone or computer | The settings from another device, behind the PIN |
| `pi/web/server.py` | Pi | Serves the board on port 8080; pairs computers and takes their uploads; adds up usage across them; fetches news, releases, weather and warnings; reads and saves settings; town search; connection check; turns the screen off at night |
| `pi/extension/` | Pi, in Chromium | Lets the board show your own web apps: embedding, swipes from the edges, typing |
| `pi/bin/kiosk-start.sh` | Pi, at login | Starts the server, waits for it, then runs Chromium in kiosk mode and restarts it if it exits |
| `pi/bin/claude-board-server.sh` | Pi | Keeps `server.py` running |
| `pi/bin/kiosk-restart.sh` | Pi, by hand | Restarts the kiosk inside the running desktop session (works over SSH) |
| `mac/statusline.py` | Each computer, run by Claude Code | Saves your plan limits from Claude Code's status line input, and starts an upload while you work |
| `mac/hook.py` | Each computer, run by Claude Code's hooks | Keeps track of each session's state and sends changes to the board straight away |
| `mac/collect.py` | Each computer, every 15 s while you use Claude Code, and every 2 minutes | Totals Claude Code usage from its logs and sends it, with the sessions, to the board |
| `mac/board.py` | Each computer | Pairing, and signed uploads to whichever of the board's addresses answers |
| `mac/update.py` | Each computer, after an upload | Follows the board to a newer version, from GitHub |
| `shared/release.py` | Pi and each computer | Finds, downloads, checks and unpacks a release |
| `pi/bin/claude-board-update.sh` | Pi, when you tap Update | Installs a release, and goes back to the previous version if it doesn't start |

(The `mac/` folder works on Linux too.)

## Where the data comes from

| Data | Source | Refresh |
|---|---|---|
| Plan limits (5-hour, weekly) | Claude Code's status line input (`rate_limits`), saved by `statusline.py` | After each Claude Code reply |
| Claude Code usage | Claude Code session logs, `~/.claude/projects/**/*.jsonl` | Within about 15 s while you use Claude Code; every 2 min otherwise |
| Service status and incidents | `status.claude.com/api/v2` (fetched by the browser) | Every 60 s |
| Claude Code releases | GitHub API, `anthropics/claude-code` releases | Every 30 min |
| Anthropic news | `anthropic.com/news` (no feed exists, so the page is parsed) | Every 30 min |
| Sessions | Claude Code hooks, run by `hook.py` | As they happen |
| Weather | [Open-Meteo](https://open-meteo.com) forecast API | Every 15 min |
| Official weather warnings | [MeteoAlarm](https://meteoalarm.org) (Europe) or the [US National Weather Service](https://www.weather.gov/documentation/services-web-api) | Every 15 min |

While you use Claude Code, the status line starts `collect.py` in the
background at most every 15 seconds, so the board follows your work closely.
The LaunchAgent still runs it every 2 minutes, to catch up after sleep and
when you're idle. A lock stops two runs overlapping.

The page holds a request open to the Pi's server (`/api/board`), which
answers as soon as any computer sends something new, so a session that needs
you shows within a second or so. It checks news and weather every 5 minutes, and reloads itself every 6 hours. Tapping empty space
refreshes everything at once.

### Plan limits

Plan limits are only available through Claude Code: its status line receives
`rate_limits.five_hour` and `rate_limits.seven_day`, each with
`used_percentage` and `resets_at`, on Pro and Max plans, once a session has had
its first reply. If you haven't used Claude Code for a while the numbers are
from your last session (tap the limits to see how old they are), and after the reset
time passes it shows the full allowance.

### Usage and cost

`collect.py` reads the assistant messages in Claude Code's logs from the last
7 days. Each message is logged once per content block, so entries are
de-duplicated by message and request ID. A per-file cache keeps reruns fast.

Cost is tokens × API list price for each model (input, output, cache writes
at 1.25× or 2× input, cache reads, and 2× for fast mode). It's what the usage
would cost on the API, not what a Claude plan charges. Prices are in the
`PRICES` table in `collect.py`.

### Several computers

Each computer sends its own totals. The board adds them up: today counts a
computer only if its numbers are from today, the week adds up each day, and
plan limits (which are for your account, not a computer) come from whichever
computer saw them last. A computer that hasn't sent anything for 8 days is
left out.

### What a computer sends

`usage` is the shape below. `sessions` is a list of `{id, project, state,
kind, activity, detail, model, since, turn_secs, tokens_today, …}`; the board
drops any other field.

```jsonc
{
  "generated_at": 1797770235.7,          // Unix time
  "plan": { "rate_limits": { "five_hour": { "used_percentage": 38, "resets_at": 1797779400 },
                             "seven_day": { ... } },
            "captured_at": 1797770100.1 },  // null until the status line has seen limits
  "today": { "input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "total": 0,
             "cost": 0.0, "messages": 0, "sessions": 0,
             "models": [ { "model": "Opus 5.5", "tokens": 0, "cost": 0.0 } ] },
  "week": { ...same shape, last 7 days... },
  "days": [ { "date": "2026-12-14", "total": 0, "cost": 0.0 } ],   // 7 entries, oldest first
  "hourly_today": [ 0, ... ],             // 24 token totals
  "last_activity": 1797770200.0,          // last Claude Code reply
  "last_model": "Opus 5.5",
  "active_sessions": 1                    // sessions with a reply in the last 15 min
}
```

## Sessions and alerts

The installer adds hooks to `~/.claude/settings.json` that run `hook.py` on
these Claude Code events. They run in the background (`async`), so Claude
Code never waits for them, and print nothing.

| Event | Session state |
|---|---|
| `UserPromptSubmit` | working |
| `PreToolUse` | working, with the step: "Editing index.html", "Reading notes.md", the description Claude gave a command, "Searching the code" |
| `PreToolUse` for `AskUserQuestion` or `ExitPlanMode` | needs you: a question, or a plan to review |
| `PermissionRequest`, `Notification` (permission or question) | needs you: permission, with the step it's for |
| `PostToolUse` | working again, once you've answered |
| `Stop`, `StopFailure` | finished (or stopped with an error), with how long the reply took |
| `Interrupt` (Claude Code 2.1.335 or later) | idle: you pressed Esc, or turned down a permission |
| `SessionEnd` | removed |

`hook.py` keeps one small file per session in `~/.claude-board/sessions/` and
sends the list when a state changes (new steps at most every 4 seconds). The
collector sends it too, every 2 minutes, and adds sessions with recent replies
that the hooks haven't seen, such as ones started before you installed. A
session that has been "working" for 15 minutes without a sign of life is shown
as idle, and finished sessions count as idle after 30 minutes. If a computer
hasn't sent anything for 10 minutes (it's asleep or off), its sessions show as
idle until it's back.

On the board:

- **Needs you:** after 10 seconds waiting (so a permission you answer
  straight away doesn't flash up), a banner across the top, a badge on the
  Sessions tab and the first ticker item. It wakes the screensaver and night
  mode. Tap it to dismiss it and open Sessions.
- **Finished:** when a reply that took at least the time set in Settings
  finishes, a banner for that session, and the critter celebrates.
- **Sessions page:** comes round in the rotation only while a session is
  working, waiting or recently finished.

## Your own web apps

Each app added in Settings, Apps is a frame over the whole screen, after
Weather in the swipe order. The last two you used stay loaded. An app gives way
to the board after the time you set without a touch, or after 40 seconds when
it came up by itself in the rotation.

A web page can't do this alone: most apps, Home Assistant included, refuse to
be embedded (`X-Frame-Options`), and touches in a frame never reach the page
around it. So the kiosk's Chromium loads a small extension, `pi/extension`:

- `background.js` removes the `X-Frame-Options` header from the answers of the
  apps you added, and only when the board or the app itself asked for them.
  The app's own settings stay as they are, and other browsers aren't affected.
- `app.js` runs inside the apps. It tells the board about swipes that start
  within 36 pixels of an edge, that the screen was touched, and that a text box
  is in use, and types what the board's keyboard sends. It doesn't read the page.

The frames are sandboxed: an app can't replace the board or open windows, and as
another site it can't read the board's data. What it can't do:

- Apps that forbid embedding with `Content-Security-Policy: frame-ancestors`
  don't open. The board leaves that header alone, because it also protects the app.
- Apps that sign in with cookies may not stay signed in, as browsers hold back
  cookies in frames from another site. Home Assistant doesn't use them.

Chromium only loads extensions when it starts, so an update that changes the
extension restarts the kiosk once.

## Night mode

Between the hours set in Settings:

- **Dim** puts a dark layer over the board.
- **Screen off** turns the display off (`wlopm --off`, which most HDMI
  screens treat as standby) once the screensaver has started, and covers the
  page in black in case the screen doesn't go off.

Either way the screensaver starts after 5 minutes without a touch, even if
Claude Code is busy, and an alert or a touch brings the screen back. Add
`?night=1` to the board's URL to see night mode now.

## Sleep

**More, Sleep** turns the screen off straight away, whatever the time or night
mode. A tap wakes it, and does nothing else. So does Claude needing you, if those
alerts are on. Sessions that are busy or finish don't.

Some monitors keep their backlight on without a signal, so the board also tells
the monitor to sleep, over the HDMI cable (DDC/CI: brightness to 0 and power
off), and puts its brightness back when it wakes. Monitors that don't take
commands just lose their signal. Night mode's **Screen off** does the same.

## Weather warnings

- **Official:** in Europe from MeteoAlarm's feed for your country, keeping
  warnings whose area contains your location; in the US from the National
  Weather Service for your point. Your country is looked up once from your
  location (OpenStreetMap) and saved. Elsewhere there are only forecast alerts.
- **Forecast:** worked out from Open-Meteo's next 24 hours: gusts of 65 km/h
  or more, 15 mm of rain in the day or 6 mm in an hour, snow, rain near
  freezing (ice), −3° or below, 30° or above, thunderstorms, and fog for
  3 hours or more.

They show on the Weather page and the Home weather card (tap one for
details), and in the ticker. Settings can limit them to official ones or turn
them off.

## The critter

Its mood comes from, in order:

1. **Alert** (waves, with a "!") when a session needs you.
2. **Worried** when Claude services have a major outage or a plan limit has 10% or less left.
3. **Celebrating** for 2 minutes after a task of a minute or more finishes.
4. **Juggling** (working faster) with more than one session working, or
   **working** when Claude Code is busy.
5. **Asleep** after an hour without Claude Code, and at night.
6. **Idle** otherwise: it strolls about and mentions the weather or a warning.

The weather picks the scene (WMO weather codes from Open-Meteo). Day and night
follow the sun at your location. It holds an umbrella in rain, shivers at 1°
or below, leans into gusts of 45 km/h or more, and wears sunglasses on clear
days of 20° or more.

To preview a scene, add `?wx=<code>` to the board's URL, such as `?wx=63`
(rain), `?wx=73` (snow), `?wx=45` (fog) or `?wx=95` (thunderstorm), and
`?windy=1`, `?shades=1` or `?alert=1` (a sample alert). `?page=usage`
opens on a given page, and `&hold=1` stops the pages rotating. To show a test
URL on the Pi's screen:

```bash
KIOSK_URL="http://127.0.0.1:8080/?page=home&wx=73&hold=1" ~/.local/bin/kiosk-restart.sh
```

## The screensaver

It starts when nobody has touched the screen for the time set in Settings and
Claude Code isn't working (no reply in the last 5 minutes). The rest of the
board is hidden while it runs, so the Pi has almost nothing to draw: a clock
updated every 10 seconds and a critter breathing in steps. Everything on it
moves to a new place every minute so nothing burns into the screen.

A touch wakes it and does nothing else, so you can't tap something by
accident. It also wakes by itself when Claude Code starts working. Add
`?saver=1` to the board's URL to see it straight away.

## Security

The server listens on your network (port 8080, IPv4 and IPv6) so your
computers can reach it. Requests from anywhere but the Pi itself can reach
only:

- **`/api/pair`**, with the 6-digit code the board shows. It works only for 10
  minutes after you tap **Pair a computer**, pairs one computer, and stops
  after 5 wrong codes. A device that gets 5 codes wrong is locked out for 10
  minutes. The answer is the computer's key: 32 random bytes.
- **`/api/push`**, signed: each upload carries the computer's ID, the time,
  and an HMAC-SHA256 of the time and the body made with its key. The board
  refuses a wrong signature, an unknown or removed computer, and a time more
  than 5 minutes out, so a copied upload can't be replayed later. The key
  itself never crosses the network after pairing.
- **The settings page**, only when **Change settings from your phone or
  computer** is on, and only with the PIN shown on the Pi's screen; after 5
  wrong PINs a device is locked out for 10 minutes. With the PIN, another device
  can change the settings, pair and remove computers (the board's ticker shows
  whenever pairing is open) and look for updates. It can't make a new PIN,
  install an update or turn off the screen: those stay on the Pi.

Everything else, including your usage and sessions, answers 404. The board
serves only its own page files; `config.json`, `machines.json` (the keys,
readable only by you) and the data folder aren't served at all.

Uploads are plain HTTP. On your home network anyone who can watch its traffic
could read them (usage numbers, project names and steps, never your prompts
or code) but not forge one. Over Tailscale they're encrypted.

When you set up the Pi from a computer with `./install.sh pi@…`, that
computer is paired over the SSH login instead, without a code.

The page on the Pi itself needs no PIN; the server checks both the client
address and the `Host` header, so a web page can't pretend to be local. Changes
must carry an `X-Board` header, which browsers won't send across sites, so
another site can't change your settings.

## Keeping the Pi cool

A browser that animates continuously redraws 60 times a second, which kept a
Pi 5 above 75°C. So the ambient animations move in steps, at pixel-art frame
rates (the critter about 12 moves a second, clouds about 4, progress bars 2),
and the browser has nothing to draw between steps. Rain, snow and stars are a
few tiled layers rather than one element per drop, and pages off screen
pause. The speech bubble rides inside the walking critter, so it needs no
script to follow it.

Measured on a Pi 5 (Chromium, share of one core): Home with rain went from
155% to 35%, Usage from 113% to 9%, Status from 71% to 13%, News from 59% to
8%. In normal use, with the pages rotating, the browser averages about 17% of
one core (it was about 76%) and the Pi runs around 65°C instead of 76°C. If you add
animations, use `steps()` timing and keep them off hidden pages.

## What leaves your network

| From | To | What is sent |
|---|---|---|
| Pi | status.claude.com | Nothing beyond a normal web request |
| Pi | api.github.com, github.com | Nothing beyond a normal web request: Claude Code releases, and this project's releases (twice a day, and when you tap Update) |
| Computers | api.github.com, github.com | Nothing beyond a normal web request, and only when their board runs a newer version |
| Pi | www.anthropic.com | Nothing beyond a normal web request |
| Pi | api.open-meteo.com | Your location's latitude and longitude |
| Pi | geocoding-api.open-meteo.com | The town you search for, when you search |
| Pi | nominatim.openstreetmap.org | The town you search for, only if Open-Meteo didn't find it; and once, your location's coordinates, to find its country for warnings |
| Pi | feeds.meteoalarm.org | Nothing beyond a normal web request (the whole country's feed is fetched) |
| Pi | api.weather.gov | Your location's latitude and longitude (US only) |

Your Claude Code usage and sessions only travel from your computers to your Pi.

## Updates

See [Releasing](releasing.md#how-updates-work) for how the board and computers update, and
what they trust.
