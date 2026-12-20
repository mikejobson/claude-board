# How it works

## Pieces

| Piece | Runs on | Does |
|---|---|---|
| `pi/web/index.html` | Pi, in Chromium | The whole board: layout, animations, touch, polling, screensaver |
| `pi/web/settings.js`, `settings.css` | Pi, in Chromium | The settings, shared by the board's Settings page and `settings.html` |
| `pi/web/settings.html` | Your phone or computer | The settings from another device, behind the PIN |
| `pi/web/server.py` | Pi | Serves the board on port 8080; fetches news, releases and weather; reads and saves settings; town search; connection check |
| `pi/bin/kiosk-start.sh` | Pi, at login | Starts the server, waits for it, then runs Chromium in kiosk mode and restarts it if it exits |
| `pi/bin/claude-board-server.sh` | Pi | Keeps `server.py` running |
| `pi/bin/kiosk-restart.sh` | Pi, by hand | Restarts the kiosk inside the running desktop session (works over SSH) |
| `mac/statusline.py` | Mac, run by Claude Code | Saves your plan limits from Claude Code's status line input, and starts an upload while you work |
| `mac/collect.py` | Mac, every 15 s while you use Claude Code, and every 2 minutes | Totals Claude Code usage from its logs and uploads it to the Pi |

## Where the data comes from

| Data | Source | Refresh |
|---|---|---|
| Plan limits (5-hour, weekly) | Claude Code's status line input (`rate_limits`), saved by `statusline.py` | After each Claude Code reply |
| Claude Code usage | Claude Code session logs, `~/.claude/projects/**/*.jsonl` | Within about 15 s while you use Claude Code; every 2 min otherwise |
| Service status and incidents | `status.claude.com/api/v2` (fetched by the browser) | Every 60 s |
| Claude Code releases | GitHub API, `anthropics/claude-code` releases | Every 30 min |
| Anthropic news | `anthropic.com/news` (no feed exists, so the page is parsed) | Every 30 min |
| Weather | [Open-Meteo](https://open-meteo.com) forecast API | Every 15 min |

While you use Claude Code, the status line starts `collect.py` in the
background at most every 15 seconds, so the board follows your work closely.
The LaunchAgent still runs it every 2 minutes, to catch up after sleep and
when you're idle. A lock stops two runs overlapping.

The page checks the Pi's server for usage every 10 seconds while Claude Code
is active (a reply in the last 5 minutes) and every 30 seconds otherwise,
checks news and weather every 5 minutes, and reloads itself every 6 hours. Tapping empty space
refreshes everything at once.

### Plan limits

Plan limits are only available through Claude Code: its status line receives
`rate_limits.five_hour` and `rate_limits.seven_day`, each with
`used_percentage` and `resets_at`, on Pro and Max plans, once a session has had
its first reply. If you haven't used Claude Code for a while the numbers are
from your last session; the box shows how old they are, and after the reset
time passes it shows the full allowance.

### Usage and cost

`collect.py` reads the assistant messages in Claude Code's logs from the last
7 days. Each message is logged once per content block, so entries are
de-duplicated by message and request ID. A per-file cache keeps reruns fast.

Cost is tokens × API list price for each model (input, output, cache writes
at 1.25× or 2× input, cache reads, and 2× for fast mode). It's what the usage
would cost on the API, not what a Claude plan charges. Prices are in the
`PRICES` table in `collect.py`.

### `usage.json`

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

## The critter

Its mood comes from, in order:

1. **Worried** when Claude services have a major outage or a plan limit has 10% or less left.
2. **Working** when Claude Code replied in the last 5 minutes.
3. **Asleep** after an hour without Claude Code, and between 23:00 and 07:00.
4. **Idle** otherwise: it strolls about and mentions the weather.

The weather picks the scene (WMO weather codes from Open-Meteo). Day and night
follow the sun at your location. It holds an umbrella in rain and shivers at
1° or below.

To preview a scene, add `?wx=<code>` to the board's URL, such as `?wx=63`
(rain), `?wx=73` (snow), `?wx=45` (fog) or `?wx=95` (thunderstorm). `?page=usage`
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

## Settings from other devices

The server listens only on `127.0.0.1` until you turn on **Change settings
from your phone or computer**. Then it restarts listening on your network too,
and requests from other devices:

- reach only the settings page and the settings, town search and connection
  check APIs; everything else, including your usage, answers 404
- need the PIN shown on the Pi's screen; after 5 wrong PINs a device is locked
  out for 10 minutes
- can't make a new PIN; only the Pi's screen can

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
| Pi | api.github.com | Nothing beyond a normal web request |
| Pi | www.anthropic.com | Nothing beyond a normal web request |
| Pi | api.open-meteo.com | Your location's latitude and longitude |
| Pi | geocoding-api.open-meteo.com | The town you search for, when you search |
| Pi | nominatim.openstreetmap.org | The town you search for, only if Open-Meteo didn't find it |

Your Claude Code usage only travels from your Mac to your Pi, over SSH.

## The upload key

`mac/install.sh` creates `~/.claude-board/push_key`, which has no passphrase
so the LaunchAgent can use it unattended. On the Pi it is added as:

```
restrict,command="cat > claude-status/data/usage.json.tmp && mv -f claude-status/data/usage.json.tmp claude-status/data/usage.json" ssh-ed25519 AAAA... claude-board-push
```

The forced command runs instead of anything the client asks for, and `restrict` disables
port, agent and X11 forwarding and terminals. If the key leaked, the worst
anyone could do is put wrong numbers on the board. The collector also bypasses
any SSH agent (`IdentityAgent=none`), so it works when a password manager's
agent is locked.
