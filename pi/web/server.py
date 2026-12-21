#!/usr/bin/env python3
"""Local server for the Claude status board on the Pi.

Serves the board on port 8080, plus:
  /api/board     everything the board shows from your computers: usage from all of
                 them added up, their Claude Code sessions, and the paired computers.
                 Long-polls: ?v=N waits up to 25 s for something newer than version N.
  /api/news      Claude Code releases (GitHub) and Anthropic news (anthropic.com/news,
                 which has no feed, so its HTML is parsed). Refreshed every 30 minutes.
  /api/weather   weather, forecast and weather warnings, refreshed every 15 minutes.
  /api/settings  the board's settings (config.json next to this file); POST to change.
  /api/geocode   town search for the location setting.
  /api/health    the connection check.
  /api/pair      a computer pairs with the code shown on the board (Settings, Computers).
  /api/push      a paired computer sends its usage and sessions, signed with its key.
  /api/screen    the board turns the screen on and off (night mode).
  /api/update    check for a new release, or install it (Settings, Check).

It listens on the network so that paired computers can send their data. Requests
from other devices can reach nothing but /api/pair (which needs the code the
board shows for 10 minutes after you tap Pair), /api/push (which needs a paired
computer's key), and, with "remote" on, the settings page (which needs the PIN).
Everything else answers only to the Pi itself.
"""
import fcntl
import glob
import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
try:
    import release  # installed next to this file
except ImportError:  # running from the repository
    sys.path.insert(0, str(ROOT.parent.parent / "shared"))
    import release
PORT = int(os.environ.get("PORT", 8080))
BIND = os.environ.get("BIND", "::")        # IPv6 and IPv4; set BIND=0.0.0.0 where IPv6 is off
REFRESH = 30 * 60
UA = "claude-board/1.0 (+https://github.com/mikejobson/claude-board)"
news = {"releases": [], "news": [], "fetched_at": None, "errors": []}
CONFIG = ROOT / "config.json"
MACHINES = ROOT / "machines.json"          # paired computers and their keys; never served
MDATA = ROOT / "data" / "machines"         # the latest upload from each computer
PANEL = ROOT / "data" / "brightness.json"  # the monitors' brightness while they sleep, to put back
UPDATES = ROOT / ".update"                 # downloads, and the outcome of the last update
APP_VERSION = release.local_version(ROOT) or release.local_version(ROOT.parent.parent) or "0.0.0"
UPDATE_EVERY = 12 * 3600
DEFAULT_LOCATION = {"name": "London", "lat": 51.5074, "lon": -0.1278}  # override in config.json
DEFAULTS = {"location": DEFAULT_LOCATION, "units": "metric", "screensaver_minutes": 60,
            "rotate": ["home", "sessions", "usage", "status", "news", "weather"], "remote": False,
            "alert_needs_you": True, "alert_finished": 2,
            "night_mode": "dim", "night_start": "23:00", "night_end": "07:00",
            "weather_alerts": "all", "apps": [], "app_return": 5}
PAGES = ("home", "sessions", "usage", "status", "news", "weather")
SAVER_CHOICES = (0, 15, 30, 60, 120)
FINISHED_CHOICES = (0, 1, 2, 5, 10)
NIGHT_MODES = ("off", "dim", "sleep")
APP_ICONS = ("home", "chart", "camera", "music", "calendar", "globe")
MAX_APPS = 6
RETURN_CHOICES = (1, 2, 5, 15, 0)   # minutes without a touch before an app gives way to the board; 0: never
WX_ALERT_CHOICES = ("all", "official", "off")
STATES = ("working", "needs_you", "done", "idle")
QUIET = 10 * 60                   # computers upload every 2 minutes; silent this long, one is asleep or off
weather = {"location": None, "current": None, "daily": None, "days": [], "hours": [], "alerts": [],
           "fetched_at": None, "error": None, "alerts_error": None}
weather_now = threading.Event()   # set to refetch at once, after a location change
config_lock = threading.Lock()
machines_lock = threading.Lock()
changed = threading.Condition()
version = [1]                     # goes up whenever /api/board would answer differently
pairing = {"code": None, "until": 0, "tries": 0}
screen = {"on": True, "error": None}
screen_lock = threading.Lock()
screen_turn = [0]                 # goes up each time the screen is turned on or off
update = {"latest": None, "checked_at": None, "error": None, "state": "idle", "message": None}
update_now = threading.Event()   # set to check GitHub at once


def bump():
    with changed:
        version[0] += 1
        changed.notify_all()


def get(url, accept="*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write_json(path, obj, private=False):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    if private:  # created owner-only, so the keys are never readable by others even briefly
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(obj, indent=2) + "\n")
    else:
        tmp.write_text(json.dumps(obj, indent=2) + "\n")
    os.replace(tmp, path)


# ---------------------------------------------------------------- news

def releases():
    data = json.loads(get("https://api.github.com/repos/anthropics/claude-code/releases?per_page=8",
                          "application/vnd.github+json"))
    out = []
    for r in data:
        if r.get("draft"):
            continue
        notes = []
        for line in (r.get("body") or "").splitlines():
            m = re.match(r"\s*[-*]\s+(.*)", line)
            if m:
                text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", m.group(1))  # links -> text
                notes.append(re.sub(r"[`*_]", "", text).strip())
        out.append({"version": r.get("tag_name", "").lstrip("v"), "date": r.get("published_at"),
                    "notes": notes[:60]})
    return out[:6]


MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]* \d{1,2}, \d{4}"


def anthropic_news():
    page = get("https://www.anthropic.com/news", "text/html")
    items, seen = [], set()
    for m in re.finditer(r'<a[^>]+href="(/news/[a-z0-9-]+)"[^>]*>', page):
        slug = m.group(1)
        if slug in seen:
            continue
        window = page[m.end():m.end() + 2500]
        texts = [html.unescape(t).strip() for t in re.split(r"<[^>]+>", window)]
        texts = [t for t in texts if t]
        when = next((t for t in texts[:8] if re.fullmatch(MONTHS, t)), None)
        if not texts or not when or len(texts[0]) < 12 or " " not in texts[0]:
            continue  # category links and nav, not articles
        seen.add(slug)
        summary = texts[1] if len(texts) > 1 and len(texts[1]) > 40 else ""
        category = next((t for t in texts[1:6] if len(t) < 25 and t != when and t != summary), "")
        iso = None
        for fmt in ("%b %d, %Y", "%B %d, %Y"):
            try:
                iso = datetime.strptime(when.replace("Sept", "Sep"), fmt).date().isoformat()
                break
            except ValueError:
                pass
        items.append({"title": texts[0], "summary": summary, "category": category,
                      "date": iso, "url": "https://www.anthropic.com" + slug})
    items.sort(key=lambda i: i["date"] or "", reverse=True)
    return items[:10]


def refresh_loop():
    while True:
        errors = []
        for key, fn in (("releases", releases), ("news", anthropic_news)):
            try:
                result = fn()
                if result:
                    news[key] = result
            except Exception as e:  # keep the last good copy
                errors.append(f"{key}: {e}")
        news["fetched_at"] = time.time()
        news["errors"] = errors
        time.sleep(REFRESH if not errors else 120)


# ---------------------------------------------------------------- updates

def update_loop():
    """Look for a newer Claude Board release on GitHub a minute after starting, then twice a day."""
    update_now.wait(60)
    while True:
        update_now.clear()
        try:
            update["latest"] = release.latest()
            update["error"] = None
        except Exception as e:
            update["error"] = f"Couldn't check for updates: {e}"
        update["checked_at"] = time.time()
        bump()
        update_now.wait(UPDATE_EVERY if not update["error"] else 3600)


def update_state():
    """What the board shows about versions: this one, the newest, and how the last update went."""
    latest = update["latest"] or {}
    last = read_json(UPDATES / "result.json")
    if last and time.time() - last.get("at", 0) > 7 * 86400:
        last = None
    return {"version": APP_VERSION, "latest": latest.get("version"), "notes": latest.get("notes", []),
            "published": latest.get("published"), "url": latest.get("url"),
            "available": release.newer(latest.get("version"), APP_VERSION),
            "checked_at": update["checked_at"], "error": update["error"], "state": update["state"],
            "message": update["message"], "last": last, "repo": release.REPO}


def install_update():
    """Download the newest release, check it, and hand over to its updater (which restarts the board)."""
    target = update["latest"] or {}
    if not release.newer(target.get("version"), APP_VERSION) or update["state"] == "installing":
        return
    update.update(state="installing", message=f"Downloading {target['version']}…")
    bump()
    try:
        UPDATES.mkdir(exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="release-", dir=UPDATES))
        tarball = release.download(target, work)
        folder = release.extract(tarball, work)
        tarball.unlink()
        helper = folder / "pi" / "bin" / "claude-board-update.sh"
        if not helper.exists():
            raise release.ReleaseError("the release has no updater")
        log = open(UPDATES / "update.log", "a")
        subprocess.Popen(["/bin/bash", str(helper), str(folder), target["version"]], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, close_fds=True)
        update["message"] = f"Installing {target['version']}. The board restarts in a moment."
    except Exception as e:
        update.update(state="failed", message=f"Update failed: {e}")
    bump()


# ---------------------------------------------------------------- settings

def read_config():
    return read_json(CONFIG, {}) or {}


def settings():
    """The board's settings: config.json over the defaults. The PIN is left out."""
    cfg = read_config()
    out = {k: cfg.get(k, v) for k, v in DEFAULTS.items()}
    out["location"] = {**DEFAULT_LOCATION, **(cfg.get("location") or {})}
    if "rotate" in cfg and "sessions" not in cfg.get("rotate_known", []) and "sessions" not in out["rotate"]:
        out["rotate"] = ["home", "sessions"] + [p for p in out["rotate"] if p != "home"]  # a new page: on to start with
    return out


def pin():
    """The 6-digit PIN for changing settings from another device, made on first use."""
    with config_lock:
        cfg = read_config()
        if not re.fullmatch(r"\d{6}", str(cfg.get("pin", ""))):
            cfg["pin"] = f"{secrets.randbelow(10**6):06d}"
            write_json(CONFIG, cfg)
        return cfg["pin"]


def clock_time(v):
    if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", str(v)):
        raise ValueError("times are HH:MM")
    return v


def clean_apps(items):
    """Your own web apps, shown full screen on the board: [{id, name, url, icon, rotate}]."""
    if not isinstance(items, list) or len(items) > MAX_APPS:
        raise ValueError(f"The board can hold {MAX_APPS} apps")
    out = []
    for a in items:
        if not isinstance(a, dict):
            raise ValueError("an app needs a name and an address")
        url = str(a.get("url") or "").strip()
        if url and "://" not in url:
            url = "http://" + url
        try:
            u = urllib.parse.urlsplit(url)
            host, port = (u.hostname or "").lower(), u.port
        except ValueError:
            host = ""
        if not host or u.scheme not in ("http", "https") or len(url) > 500 or not re.fullmatch(r"[!-~]+", url):
            raise ValueError("That address doesn't look right. It should be like http://homeassistant.local:8123")
        if u.username is not None or u.password is not None:
            raise ValueError("Leave the user name and password out of the address, and sign in on the board")
        if port == PORT and host in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("That's the board itself")
        aid = str(a.get("id") or "")
        if not re.fullmatch(r"[0-9a-f]{8}", aid) or any(x["id"] == aid for x in out):
            aid = secrets.token_hex(4)
        name = re.sub(r"[\x00-\x1f<>]", "", str(a.get("name") or "")).strip()[:24]
        out.append({"id": aid, "name": name or host[:24], "url": url, "rotate": bool(a.get("rotate")),
                    "icon": a.get("icon") if a.get("icon") in APP_ICONS else "globe"})
    return out


def clean(change):
    """Check a settings change; returns the accepted fields or raises ValueError."""
    out = {}
    if "location" in change:
        loc = change["location"] or {}
        name = str(loc.get("name", "")).strip()[:80]
        lat, lon = float(loc.get("lat")), float(loc.get("lon"))
        if not name or not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError("location needs a name, lat and lon")
        out["location"] = {"name": name, "lat": round(lat, 4), "lon": round(lon, 4)}
        if loc.get("detail"):
            out["location"]["detail"] = str(loc["detail"])[:120]
        if re.fullmatch(r"[A-Za-z]{2}", str(loc.get("cc", ""))):
            out["location"]["cc"] = loc["cc"].upper()
    if "units" in change:
        if change["units"] not in ("metric", "imperial"):
            raise ValueError("units is metric or imperial")
        out["units"] = change["units"]
    if "screensaver_minutes" in change:
        if int(change["screensaver_minutes"]) not in SAVER_CHOICES:
            raise ValueError(f"screensaver_minutes is one of {SAVER_CHOICES}")
        out["screensaver_minutes"] = int(change["screensaver_minutes"])
    if "rotate" in change:
        pages = [p for p in PAGES if p in (change["rotate"] or [])]
        out["rotate"] = pages or ["home"]
        out["rotate_known"] = list(PAGES)
    if "remote" in change:
        out["remote"] = bool(change["remote"])
    if "alert_needs_you" in change:
        out["alert_needs_you"] = bool(change["alert_needs_you"])
    if "alert_finished" in change:
        if int(change["alert_finished"]) not in FINISHED_CHOICES:
            raise ValueError(f"alert_finished is one of {FINISHED_CHOICES}")
        out["alert_finished"] = int(change["alert_finished"])
    if "night_mode" in change:
        if change["night_mode"] not in NIGHT_MODES:
            raise ValueError(f"night_mode is one of {NIGHT_MODES}")
        out["night_mode"] = change["night_mode"]
    for k in ("night_start", "night_end"):
        if k in change:
            out[k] = clock_time(change[k])
    if "weather_alerts" in change:
        if change["weather_alerts"] not in WX_ALERT_CHOICES:
            raise ValueError(f"weather_alerts is one of {WX_ALERT_CHOICES}")
        out["weather_alerts"] = change["weather_alerts"]
    if "apps" in change:
        out["apps"] = clean_apps(change["apps"])
    if "app_return" in change:
        if int(change["app_return"]) not in RETURN_CHOICES:
            raise ValueError(f"app_return is one of {RETURN_CHOICES}")
        out["app_return"] = int(change["app_return"])
    if "new_pin" in change:
        out["pin"] = f"{secrets.randbelow(10**6):06d}"
    return out


def location():
    return settings()["location"]


# ---------------------------------------------------------------- weather

def weather_loop():
    while True:
        loc = location()
        try:
            url = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                   "&current=temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m,wind_gusts_10m,precipitation,relative_humidity_2m"
                   "&hourly=temperature_2m,weather_code,precipitation_probability,precipitation,snowfall,wind_gusts_10m,is_day"
                   "&daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max"
                   "&timezone=auto&forecast_days=7").format(**loc)
            d = json.loads(get(url, "application/json"))
            daily, hourly = d.get("daily") or {}, d.get("hourly") or {}
            days = [{k: v[i] for k, v in daily.items()} for i in range(len(daily.get("time", [])))]
            # Hourly times are local to the place; start from the current hour there.
            offset = d.get("utc_offset_seconds", 0)
            here = datetime.now(timezone.utc) + timedelta(seconds=offset)
            first = here.strftime("%Y-%m-%dT%H:00")
            times = hourly.get("time", [])
            start = next((i for i, t in enumerate(times) if t >= first), len(times))
            hours = [{k: v[i] for k, v in hourly.items()} for i in range(start, min(start + 24, len(times)))]
            alerts = forecast_alerts(hours, offset)
            try:
                alerts = official_alerts(loc) + alerts
                weather["alerts_error"] = None
            except Exception as e:  # the forecast's own alerts still count
                weather["alerts_error"] = str(e)
            weather.update(location=loc, current=d.get("current"), fetched_at=time.time(), error=None,
                           daily=days[0] if days else None, days=days, hours=hours, alerts=alerts)
            weather_now.wait(15 * 60)
        except Exception as e:  # keep the last good reading
            weather["error"] = str(e)
            weather_now.wait(120)
        weather_now.clear()


def forecast_alerts(hours, offset):
    """Things worth knowing about in the next 24 hours, worked out from the forecast.
    These are not official warnings: the board labels them "Forecast"."""
    if not hours:
        return []
    out = []

    def iso(t):  # "2026-12-20T14:00", local to the place -> UTC ISO time
        return (datetime.fromisoformat(t) - timedelta(seconds=offset)).replace(tzinfo=timezone.utc).isoformat()

    def add(kind, level, title, text, hs, **amount):  # amount: gust (km/h), mm, cm or temp (°C), for the board's units
        out.append({"source": "forecast", "kind": kind, "level": level, "title": title, "text": text, **amount,
                    "start": iso(hs[0]["time"]), "end": iso(hs[-1]["time"]), "from": "Open-Meteo forecast"})

    def val(h, k):
        return h.get(k) or 0

    gusty = [h for h in hours if val(h, "wind_gusts_10m") >= 65]
    if gusty:
        top = max(val(h, "wind_gusts_10m") for h in gusty)
        add("wind", "amber" if top >= 90 else "yellow", "Strong winds", f"Gusts up to {round(top)} km/h", gusty, gust=top)
    rain, burst = sum(val(h, "precipitation") for h in hours), max(val(h, "precipitation") for h in hours)
    if rain >= 15 or burst >= 6:
        wet = [h for h in hours if val(h, "precipitation") >= 1] or hours
        add("rain", "amber" if rain >= 30 or burst >= 12 else "yellow", "Heavy rain",
            f"About {round(rain)} mm in the next 24 hours", wet, mm=rain)
    snow = sum(val(h, "snowfall") for h in hours)
    if snow >= 1:
        add("snow", "amber" if snow >= 5 else "yellow", "Snow", f"About {snow:.0f} cm in the next 24 hours",
            [h for h in hours if val(h, "snowfall") > 0], cm=snow)
    icy = [h for h in hours if h.get("temperature_2m") is not None and h["temperature_2m"] <= 0.5
           and val(h, "precipitation") > 0.1 and val(h, "snowfall") == 0]
    if icy:
        add("ice", "yellow", "Risk of ice", "Rain or drizzle around freezing", icy)
    temps = [h["temperature_2m"] for h in hours if h.get("temperature_2m") is not None]
    if temps and min(temps) <= -3:
        add("frost", "yellow", "Hard frost", f"Down to {round(min(temps))}°C",
            [h for h in hours if (h.get("temperature_2m") or 0) <= -3], temp=min(temps))
    if temps and max(temps) >= 30:
        add("heat", "amber" if max(temps) >= 35 else "yellow", "Heat", f"Up to {round(max(temps))}°C",
            [h for h in hours if (h.get("temperature_2m") or 0) >= 30], temp=max(temps))
    storms = [h for h in hours if (h.get("weather_code") or 0) >= 95]
    if storms:
        add("storm", "yellow", "Thunderstorms", "Thunderstorms in the forecast", storms)
    foggy = [h for h in hours if h.get("weather_code") in (45, 48)]
    if len(foggy) >= 3:
        add("fog", "yellow", "Fog", "Fog for several hours", foggy)
    return out


# MeteoAlarm publishes the official warnings of most European weather services
# (the Met Office's for the UK), each with an outline of the area it covers.
METEOALARM = {
    "GB": "united-kingdom", "IE": "ireland", "FR": "france", "DE": "germany", "ES": "spain", "IT": "italy",
    "NL": "netherlands", "BE": "belgium", "LU": "luxembourg", "AT": "austria", "CH": "switzerland",
    "PT": "portugal", "DK": "denmark", "NO": "norway", "SE": "sweden", "FI": "finland", "IS": "iceland",
    "PL": "poland", "CZ": "czechia", "SK": "slovakia", "HU": "hungary", "SI": "slovenia", "HR": "croatia",
    "RS": "serbia", "BA": "bosnia-herzegovina", "ME": "montenegro", "MK": "republic-of-north-macedonia",
    "GR": "greece", "CY": "cyprus", "MT": "malta", "RO": "romania", "BG": "bulgaria", "MD": "moldova",
    "UA": "ukraine", "EE": "estonia", "LV": "latvia", "LT": "lithuania", "IL": "israel",
}
SEVERITY = {"Minor": "yellow", "Moderate": "yellow", "Severe": "amber", "Extreme": "red"}
KINDS = (("wind", "wind"), ("rain", "rain"), ("flood", "rain"), ("snow", "snow"), ("ice", "ice"),
         ("thunder", "storm"), ("storm", "storm"), ("fog", "fog"), ("heat", "heat"), ("high-temp", "heat"),
         ("low-temp", "frost"), ("frost", "frost"), ("cold", "frost"))


def kind_of(text):
    t = text.lower()
    return next((k for word, k in KINDS if word in t), "warning")


def inside(lat, lon, polygon):
    """Point in polygon (ray casting) for a CAP polygon: "lat,lon lat,lon ..."."""
    pts = []
    for pair in polygon.split():
        a, _, b = pair.partition(",")
        pts.append((float(a), float(b)))
    hit = False
    for (y1, x1), (y2, x2) in zip(pts, pts[1:] + pts[:1]):
        if (y1 > lat) != (y2 > lat) and lon < x1 + (lat - y1) * (x2 - x1) / (y2 - y1):
            hit = not hit
    return hit


def country_of(loc):
    """The location's country code, looked up once (OpenStreetMap) and kept in config.json."""
    if loc.get("cc"):
        return loc["cc"]
    req = urllib.request.Request(
        "https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=3&lat={lat}&lon={lon}".format(**loc),
        headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:
        cc = ((json.load(r).get("address") or {}).get("country_code") or "").upper()
    if cc:
        with config_lock:
            cfg = read_config()
            if (cfg.get("location") or {}).get("lat") == loc["lat"]:
                cfg["location"] = {**cfg["location"], "cc": cc}
                write_json(CONFIG, cfg)
    return cc


def official_alerts(loc):
    cc = country_of(loc)
    now = datetime.now(timezone.utc)
    out = []
    if cc in METEOALARM:
        feed = get(f"https://feeds.meteoalarm.org/feeds/meteoalarm-legacy-atom-{METEOALARM[cc]}")
        seen = set()
        for entry in re.findall(r"<entry>(.*?)</entry>", feed, re.S):
            def tag(name):
                m = re.search(rf"<cap:{name}>(.*?)</cap:{name}>", entry, re.S)
                return html.unescape(m.group(1).strip()) if m else ""
            polygons = re.findall(r"<cap:polygon>(.*?)</cap:polygon>", entry, re.S)
            if not any(inside(loc["lat"], loc["lon"], p) for p in polygons):
                continue
            expires = tag("expires")
            try:
                if datetime.fromisoformat(expires) < now:
                    continue
            except ValueError:
                pass
            event = tag("event")
            key = (event, tag("onset"), expires)
            if key in seen:
                continue
            seen.add(key)
            colour = next((c for c in ("red", "amber", "orange", "yellow") if c in event.lower()), None)
            out.append({"source": "official", "kind": kind_of(event), "title": event,
                        "level": "amber" if colour == "orange" else colour or SEVERITY.get(tag("severity"), "yellow"),
                        "text": tag("areaDesc")[:200], "start": tag("onset") or tag("effective"), "end": expires,
                        "from": ("Met Office" if cc == "GB" else "National weather service") + " via MeteoAlarm"})
    elif cc == "US":
        d = json.loads(get("https://api.weather.gov/alerts/active?point={lat},{lon}".format(**loc), "application/geo+json"))
        for f in d.get("features") or []:
            p = f.get("properties") or {}
            out.append({"source": "official", "kind": kind_of(p.get("event", "")), "title": p.get("event", "Alert"),
                        "level": SEVERITY.get(p.get("severity"), "yellow"), "text": (p.get("headline") or "")[:200],
                        "start": p.get("onset") or p.get("effective"), "end": p.get("ends") or p.get("expires"),
                        "from": p.get("senderName") or "National Weather Service"})
    order = {"red": 0, "amber": 1, "yellow": 2}
    return sorted(out, key=lambda a: (order.get(a["level"], 3), a["start"] or ""))


def geocode(q):
    """Places matching q: Open-Meteo's gazetteer first, then OpenStreetMap's for villages it lacks."""
    out = []
    try:
        d = json.loads(get("https://geocoding-api.open-meteo.com/v1/search?count=8&language=en&format=json&name="
                           + urllib.parse.quote(q), "application/json"))
        for r in d.get("results") or []:
            detail = ", ".join(x for x in (r.get("admin2") or r.get("admin1"), r.get("country")) if x)
            out.append({"name": r["name"], "detail": detail, "lat": r["latitude"], "lon": r["longitude"],
                        "cc": r.get("country_code") or ""})
    except Exception:
        pass
    if not out:
        req = urllib.request.Request(
            "https://nominatim.openstreetmap.org/search?format=jsonv2&limit=8&addressdetails=1&q=" + urllib.parse.quote(q),
            headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            for p in json.load(r):
                a = p.get("address") or {}
                name = p.get("name") or p.get("display_name", "").split(",")[0]
                detail = ", ".join(x for x in (a.get("county") or a.get("state"), a.get("country")) if x)
                out.append({"name": name, "detail": detail, "lat": float(p["lat"]), "lon": float(p["lon"]),
                            "cc": (a.get("country_code") or "").upper()})
    seen, unique = set(), []
    for r in out:
        key = (r["name"], r["detail"])
        if key not in seen:
            seen.add(key)
            unique.append(r)
    return unique[:8]


# ---------------------------------------------------------------- computers

def machines():
    return read_json(MACHINES, {}) or {}


def public_machines():
    """The paired computers, without their keys."""
    out = []
    for mid, m in machines().items():
        snap = read_json(MDATA / f"{mid}.json", {}) or {}
        out.append({"id": mid, "name": m.get("name"), "platform": m.get("platform"), "paired_at": m.get("paired_at"),
                    "seen_at": snap.get("seen_at"), "usage_at": snap.get("usage_at"),
                    "hooks_at": snap.get("hooks_at"), "via": snap.get("via"), "version": snap.get("version"),
                    "update_error": snap.get("update_error")})
    return sorted(out, key=lambda m: m["paired_at"] or 0)


def clean_name(name):
    name = re.sub(r"[\x00-\x1f<>]", "", str(name or "")).strip()[:40]
    return name or "Computer"


def add_machine(name, platform=""):
    mid, token = secrets.token_hex(4), secrets.token_urlsafe(32)
    with machines_lock:
        ms = machines()
        ms[mid] = {"name": clean_name(name), "token": token, "platform": str(platform)[:20], "paired_at": time.time()}
        write_json(MACHINES, ms, private=True)
    bump()
    return mid, token


def remove_machine(mid):
    with machines_lock:
        ms = machines()
        if ms.pop(mid, None) is None:
            return False
        write_json(MACHINES, ms, private=True)
    try:
        (MDATA / f"{mid}.json").unlink()
    except OSError:
        pass
    bump()
    return True


def start_pairing():
    pairing.update(code=f"{secrets.randbelow(10**6):06d}", until=time.time() + 600, tries=0)
    bump()
    return pairing_state()


def stop_pairing():
    pairing.update(code=None, until=0, tries=0)
    bump()


def pairing_state():
    if pairing["code"] and time.time() < pairing["until"]:
        return {"code": pairing["code"], "until": pairing["until"]}
    return None


SESSION_TEXT = {"id": 64, "project": 80, "state": 12, "kind": 16, "activity": 120, "detail": 200, "model": 40}
SESSION_NUMS = ("since", "turn_start", "turn_secs", "updated", "tokens_today", "last_activity")


def clean_sessions(items):
    out = []
    for s in (items or [])[:40] if isinstance(items, list) else []:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        c = {k: str(s[k])[:n] for k, n in SESSION_TEXT.items() if s.get(k) is not None}
        for k in SESSION_NUMS:
            if isinstance(s.get(k), (int, float)) and not isinstance(s.get(k), bool):
                c[k] = s[k]
        if c.get("state") not in STATES:
            c["state"] = "idle"
        out.append(c)
    return out


def store_push(mid, payload, via):
    now = time.time()
    path = MDATA / f"{mid}.json"
    with machines_lock:
        snap = read_json(path, {}) or {}
        if isinstance(payload.get("usage"), dict):
            snap["usage"], snap["usage_at"] = payload["usage"], now
        if "sessions" in payload:
            snap["sessions"] = clean_sessions(payload["sessions"])
            if payload.get("from_hook"):
                snap["hooks_at"] = now
        snap["seen_at"], snap["via"] = now, str(via)[:80]
        if release.parse(payload.get("version")):
            snap["version"] = str(payload["version"])
        if "update_error" in payload:
            snap["update_error"] = str(payload["update_error"] or "")[:200] or None
        MDATA.mkdir(parents=True, exist_ok=True)
        write_json(path, snap)
    bump()


def merge_usage(snaps):
    """Usage from several computers added up into one, in the shape collect.py sends."""
    today = date.today()
    dates = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]

    def bucket():
        return {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "total": 0, "cost": 0.0,
                "messages": 0, "sessions": 0, "models": {}}

    def add(a, b):
        for k in ("input", "output", "cache_write", "cache_read", "total", "messages", "sessions", "cost"):
            a[k] += b.get(k) or 0
        for m in b.get("models") or []:
            x = a["models"].setdefault(m.get("model"), {"model": m.get("model"), "cost": 0.0, "tokens": 0})
            x["cost"] += m.get("cost") or 0
            x["tokens"] += m.get("tokens") or 0

    def done(a):
        a["cost"] = round(a["cost"], 2)
        a["models"] = sorted(({**m, "cost": round(m["cost"], 2)} for m in a["models"].values()),
                             key=lambda m: -m["cost"])
        return a

    t, w, days, hourly = bucket(), bucket(), {d: [0, 0.0] for d in dates}, [0] * 24
    out = {"generated_at": 0, "plan": None, "last_activity": None, "last_model": None, "active_sessions": 0}
    for u in snaps:
        if time.time() - (u.get("generated_at") or 0) > 8 * 86400:
            continue
        out["generated_at"] = max(out["generated_at"], u.get("generated_at") or 0)
        ds = u.get("days") or []
        if ds and ds[-1].get("date") == dates[-1]:  # its "today" is today here too
            add(t, u.get("today") or {})
            hourly = [a + (b or 0) for a, b in zip(hourly, (u.get("hourly_today") or [0] * 24))]
            if time.time() - (u.get("generated_at") or 0) < QUIET:
                out["active_sessions"] += u.get("active_sessions") or 0
        add(w, u.get("week") or {})
        for d in ds:
            if d.get("date") in days:
                days[d["date"]][0] += d.get("total") or 0
                days[d["date"]][1] += d.get("cost") or 0
        p = u.get("plan") or {}
        if p.get("rate_limits") and (p.get("captured_at") or 0) > ((out["plan"] or {}).get("captured_at") or 0):
            out["plan"] = p  # the plan is per account: the latest report wins
        la = u.get("last_activity")
        if la and la > (out["last_activity"] or 0):
            out["last_activity"], out["last_model"] = la, u.get("last_model")
    if not out["generated_at"]:
        return None
    out.update(today=done(t), week=done(w), hourly_today=hourly,
               days=[{"date": d, "total": days[d][0], "cost": round(days[d][1], 2)} for d in dates])
    return out


def board_state():
    ms, snaps, sessions = machines(), [], []
    for mid, m in ms.items():
        snap = read_json(MDATA / f"{mid}.json", {}) or {}
        if snap.get("usage"):
            snaps.append(snap["usage"])
        quiet = time.time() - (snap.get("seen_at") or 0) > QUIET
        for s in snap.get("sessions") or []:
            if quiet and s.get("state") in ("working", "needs_you"):
                s = {**s, "state": "idle", "kind": "", "activity": ""}   # until it wakes and says otherwise
            sessions.append({**s, "machine": m.get("name"), "machine_id": mid})
    if not ms:  # uploads from an install made before pairing existed
        legacy = read_json(ROOT / "data" / "usage.json")
        if legacy:
            snaps.append(legacy)
    return {"version": version[0], "now": time.time(), "usage": merge_usage(snaps), "sessions": sessions,
            "machines": public_machines(), "pairing": pairing_state(), "screen": screen, "app": update_state()}


def health():
    """What the connection check on the Settings page shows."""
    b = board_state()
    usage = b["usage"] or {}
    plan = usage.get("plan") or {}
    return {
        "now": time.time(),
        "usage_at": usage.get("generated_at"),
        "last_activity": usage.get("last_activity"),
        "plan_at": plan.get("captured_at") if plan.get("rate_limits") else None,
        "machines": b["machines"],
        "weather_at": weather["fetched_at"], "weather_error": weather["error"],
        "alerts_error": weather["alerts_error"],
        "news_at": news["fetched_at"], "news_errors": news["errors"],
        "host": host_info(),
        "user": os.environ.get("USER") or "pi",
        "version": APP_VERSION, "update": update_state(), "pairing": pairing_state(),
    }


_host = {"at": 0, "info": None}


def host_info():
    """Names and addresses other devices can use to reach this Pi."""
    if _host["info"] and time.time() - _host["at"] < 300:
        return _host["info"]
    ip, tail_ip, tail_name = None, None, None
    try:  # the address this Pi uses on the network; connect() on UDP sends nothing
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
    except OSError:
        pass
    try:
        for a in subprocess.run(["hostname", "-I"], capture_output=True, text=True, timeout=3).stdout.split():
            if ":" not in a and ipaddress.ip_address(a) in ipaddress.ip_network("100.64.0.0/10"):
                tail_ip = a  # Tailscale's address range
    except Exception:
        pass
    if shutil.which("tailscale"):
        try:
            st = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True,
                                           timeout=3).stdout or "{}")
            tail_name = ((st.get("Self") or {}).get("DNSName") or "").rstrip(".") or None
        except Exception:
            pass
    name = socket.gethostname().split(".")[0]
    _host["info"] = {"name": name, "mdns": name + ".local", "ip": ip, "port": PORT,
                     "tailscale_ip": tail_ip if tail_ip != ip else None, "tailscale_name": tail_name}
    _host["at"] = time.time()
    return _host["info"]


# Some monitors leave the backlight on when their signal stops. Most take commands over the HDMI cable
# (DDC/CI): brightness is setting 0x10; power is 0xD6, where 1 is on and 4 off.
BRIGHTNESS, POWER = 0x10, 0xD6


def monitors():
    """The i2c devices of the connected monitors, such as ["/dev/i2c-13"]."""
    out = []
    for link in sorted(glob.glob("/sys/class/drm/card*-*/ddc")):
        try:
            if (Path(link).parent / "status").read_text().strip() == "connected":
                out.append("/dev/" + os.path.basename(os.path.realpath(link)))
        except OSError:
            pass
    return out


def ddc(bus, message, answer=0):
    """Send a DDC/CI message; returns the answer, or None if the monitor doesn't take them."""
    data = [0x51, 0x80 | len(message), *message]
    check = 0x6E
    for b in data:
        check ^= b
    for _ in range(4):   # monitors miss one now and then
        try:
            fd = os.open(bus, os.O_RDWR)
            try:
                fcntl.ioctl(fd, 0x0703, 0x37)   # I2C_SLAVE: the monitor's address
                os.write(fd, bytes(data + [check]))
                time.sleep(0.06)
                return os.read(fd, answer) if answer else b""
            finally:
                os.close(fd)
        except OSError:
            time.sleep(0.1)
    return None


def monitor_get(bus, setting):
    r = ddc(bus, [0x01, setting], 12)
    return r[8] << 8 | r[9] if r and len(r) >= 10 and r[2] == 2 and r[3] == 0 and r[4] == setting else None


def monitor_set(bus, setting, value):
    return ddc(bus, [0x03, setting, value >> 8, value & 255]) is not None


def backlight(on, power=True):
    """Put the monitors to sleep, backlight and all, or wake them with the brightness they had.
    power=False only dims them."""
    saved = read_json(PANEL, {}) or {}
    if on:
        for bus, value in list(saved.items()):
            monitor_set(bus, POWER, 1)
            for _ in range(5):   # it may need a moment to wake up
                monitor_set(bus, BRIGHTNESS, value)
                if monitor_get(bus, BRIGHTNESS) == value:
                    del saved[bus]
                    break
                time.sleep(0.3)
        if saved:
            write_json(PANEL, saved)   # try again next time
        else:
            PANEL.unlink(missing_ok=True)
        return
    for bus in monitors():
        now = monitor_get(bus, BRIGHTNESS)
        if now is None:
            continue   # doesn't take commands
        if now and bus not in saved:
            saved[bus] = now
            write_json(PANEL, saved)   # first, as the monitor remembers its brightness through a power cut
        if bus in saved:
            monitor_set(bus, BRIGHTNESS, 0)
            if power:
                monitor_set(bus, POWER, 4)


def wlopm(*args):
    return subprocess.run(["wlopm", *args], capture_output=True, text=True, timeout=5)


def set_screen(on):
    """Wake or sleep the display (DPMS) with wlopm, for Sleep and the board's night mode."""
    with screen_lock:
        screen["on"] = bool(on)
        screen_turn[0] += 1
        if not shutil.which("wlopm") or not os.environ.get("WAYLAND_DISPLAY"):
            screen["error"] = "wlopm or the desktop session isn't available"
        else:
            try:
                if not on:   # dim it first: monitors ignore commands for a few seconds around losing the signal
                    backlight(False, power=False)
                screen["error"] = wlopm("--on" if on else "--off", "*").stderr.strip()[:200] or None
                if on:
                    backlight(True)
                if not on:
                    threading.Thread(target=keep_off, args=(screen_turn[0],), daemon=True).start()
            except Exception as e:
                screen["error"] = str(e)[:200]
    bump()


def keep_off(turn):
    """Some monitors disconnect for a moment a few seconds after their signal stops, and the desktop turns
    them on when they're back. Turn the screen off again when that happens, until someone wakes it."""
    again, asked, quick, look = 0, 0, time.time() + 15, time.time() + 4
    while again < 10:   # one that won't stay off shouldn't flash all night
        time.sleep(0.2 if time.time() < quick else 2)
        with screen_lock:
            if screen_turn[0] != turn:
                return
            try:   # wlopm lists each output and its state: "HDMI-A-1 on"
                if any(line.split()[-1:] == ["on"] for line in wlopm().stdout.splitlines()):
                    wlopm("--off", "*")
                    again, quick, look = again + 1, time.time() + 15, time.time() + 4
                elif time.time() > look and asked < 10:   # it has settled: switch it off, and see that it stays so
                    look = time.time() + 4
                    if any(monitor_get(bus, POWER) == 1 for bus in monitors()):
                        backlight(False)
                        asked += 1
            except Exception:
                pass
    screen["error"] = "The screen keeps turning itself back on"
    bump()


# ---------------------------------------------------------------- HTTP

REMOTE_PATHS = {"/settings", "/settings.html", "/settings.js", "/settings.css",
                "/api/settings", "/api/geocode", "/api/health",
                # with the PIN: pair and remove computers, and look for updates (installing one stays on the Pi)
                "/api/pair/start", "/api/pair/stop", "/api/machines/remove", "/api/update/check"}
OPEN_PATHS = {"/api/pair", "/api/push"}   # each has its own check: the pairing code, a computer's key
STATIC = (".html", ".js", ".css")
failures = {}  # ip -> [times of wrong PINs or pairing codes], to slow down guessing


def too_many(ip):
    now = time.time()
    recent = [t for t in failures.get(ip, []) if now - t < 600]
    failures[ip] = recent
    return len(recent) >= 5


def failed(ip):
    failures.setdefault(ip, []).append(time.time())


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def local(self):
        """The kiosk itself: a loopback client that asked for a loopback host (not a rebound DNS name)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return (self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")
                and host in ("127.0.0.1", "localhost", "[::1]"))

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self, limit):
        n = int(self.headers.get("Content-Length") or 0)
        if n > limit:
            raise ValueError("too large")
        return self.rfile.read(n)

    def allowed(self, path):
        """Local requests may do anything. Others reach pairing, uploads and (with the PIN) the settings."""
        if self.local():
            return True
        if path not in REMOTE_PATHS or not settings()["remote"]:
            self.send_error(404)
            return False
        if not path.startswith("/api/"):
            return True  # the settings page itself; it asks for the PIN
        ip = self.client_address[0]
        if too_many(ip):
            self.send_json({"error": "Too many wrong PINs. Try again in 10 minutes."}, 429)
            return False
        if hmac.compare_digest(self.headers.get("X-PIN", ""), pin()):
            return True
        failed(ip)
        self.send_json({"error": "Wrong PIN"}, 401)
        return False

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        if not self.allowed(path):
            return
        query = urllib.parse.parse_qs(url.query)
        if path == "/api/board":
            try:
                seen = int((query.get("v") or ["0"])[0])
            except ValueError:
                seen = 0
            with changed:
                changed.wait_for(lambda: version[0] != seen, timeout=25)
            return self.send_json(board_state())
        if path in ("/api/news", "/api/weather"):
            return self.send_json(news if path == "/api/news" else weather)
        if path == "/api/settings":
            out = {"settings": settings(), "host": host_info(), "pages": PAGES, "saver_choices": SAVER_CHOICES,
                   "finished_choices": FINISHED_CHOICES, "return_choices": RETURN_CHOICES, "max_apps": MAX_APPS,
                   "machines": public_machines(), "local": self.local(),
                   "pairing": pairing_state()}
            if self.local():
                out["pin"] = pin()
            return self.send_json(out)
        if path == "/api/health":
            return self.send_json(health())
        if path == "/api/geocode":
            q = (query.get("q") or [""])[0].strip()[:100]
            if len(q) < 2:
                return self.send_json({"results": []})
            try:
                return self.send_json({"results": geocode(q)})
            except Exception as e:
                return self.send_json({"error": f"Search failed: {e}"}, 502)
        if path in ("/", "/settings"):
            self.path = "/index.html" if path == "/" else "/settings.html"
        elif path.startswith("/.") or "/" in path[1:] or not path.endswith(STATIC):
            return self.send_error(404)  # the board's own pages and scripts are the only files served
        super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path == "/api/pair":
            return self.pair()
        if path == "/api/push":
            return self.push()
        if not self.allowed(path):
            return
        # A custom header can't be sent cross-site without CORS, which this server never allows.
        if self.headers.get("X-Board") != "1":
            return self.send_json({"error": "missing X-Board header"}, 403)
        try:
            body = json.loads(self.body(10_000) or b"{}")
        except (ValueError, TypeError) as e:
            return self.send_json({"error": str(e)}, 400)
        if path == "/api/settings":
            return self.save_settings(body)
        if path == "/api/pair/start":
            return self.send_json({"pairing": start_pairing(), "host": host_info()})
        if path == "/api/pair/stop":
            stop_pairing()
            return self.send_json({"pairing": None})
        if path == "/api/machines/remove":
            return self.send_json({"removed": remove_machine(str(body.get("id", ""))), "machines": public_machines()})
        if path == "/api/screen":
            set_screen(body.get("on", True))
            return self.send_json({"screen": screen})
        if path == "/api/update/check":
            update_now.set()
            return self.send_json({"update": update_state()})
        if not self.local():
            return self.send_error(404)
        if path == "/api/update/install":
            threading.Thread(target=install_update, daemon=True).start()
            return self.send_json({"update": update_state()})
        self.send_error(404)

    def save_settings(self, body):
        try:
            change = clean(body)
        except (ValueError, TypeError) as e:
            return self.send_json({"error": str(e)}, 400)
        if "pin" in change and not self.local():
            return self.send_json({"error": "A new PIN can only be made on the Pi's screen"}, 403)
        with config_lock:
            cfg = read_config()
            before = settings()
            cfg.update(change)
            write_json(CONFIG, cfg)
        after = settings()
        if after["location"] != before["location"]:
            weather_now.set()
        out = {"settings": after, "host": host_info()}
        if self.local():
            out["pin"] = pin()
        bump()
        self.send_json(out)

    def pair(self):
        """A computer asks to pair, with the code the board is showing."""
        ip = self.client_address[0]
        if too_many(ip):
            return self.send_json({"error": "Too many wrong codes. Try again in 10 minutes."}, 429)
        try:
            body = json.loads(self.body(4_000) or b"{}")
        except (ValueError, TypeError):
            return self.send_json({"error": "bad request"}, 400)
        if not pairing_state():
            return self.send_json({"error": "The board isn't pairing right now. On the board, open More, then "
                                            "Settings, then Computers, and tap Pair a computer."}, 403)
        if not hmac.compare_digest(str(body.get("code", "")).strip(), pairing["code"]):
            failed(ip)
            pairing["tries"] += 1
            if pairing["tries"] >= 5:
                stop_pairing()
                return self.send_json({"error": "Wrong code too many times. Start pairing again on the board."}, 401)
            return self.send_json({"error": "That's not the code on the board."}, 401)
        mid, token = add_machine(body.get("name"), body.get("platform", ""))
        stop_pairing()
        self.send_json({"id": mid, "token": token, "board": host_info()})

    def push(self):
        """Usage and sessions from a paired computer, signed with its key: HMAC-SHA256 of "time\\nbody"."""
        try:
            raw = self.body(512_000)
            mid, stamp = self.headers.get("X-Machine", ""), self.headers.get("X-Time", "")
            age = abs(time.time() - float(stamp))
        except (ValueError, TypeError):
            return self.send_json({"error": "bad request"}, 400)
        m = machines().get(mid)
        if not m:
            return self.send_json({"error": "This computer isn't paired with the board. Pair it again."}, 401)
        if age > 300:
            return self.send_json({"error": "This computer's clock and the board's differ by over 5 minutes."}, 401)
        want = hmac.new(m["token"].encode(), stamp.encode() + b"\n" + raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(self.headers.get("X-Sig", ""), want):
            return self.send_json({"error": "Bad signature. Pair this computer again."}, 401)
        try:
            payload = json.loads(raw or b"{}")
            assert isinstance(payload, dict)
        except (ValueError, AssertionError):
            return self.send_json({"error": "bad JSON"}, 400)
        store_push(mid, payload, self.headers.get("Host", ""))
        self.send_json({"ok": True, "name": m.get("name"), "board_version": APP_VERSION})

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True
    address_family = socket.AF_INET6 if ":" in BIND else socket.AF_INET

    def server_bind(self):
        if self.address_family == socket.AF_INET6:  # take IPv4 as well
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        super().server_bind()

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):  # a page that went away
            super().handle_error(request, client_address)


if __name__ == "__main__":
    MDATA.mkdir(parents=True, exist_ok=True)
    if PANEL.exists():   # stopped while the monitor was asleep
        threading.Thread(target=backlight, args=(True,), daemon=True).start()
    threading.Thread(target=refresh_loop, daemon=True).start()
    threading.Thread(target=weather_loop, daemon=True).start()
    threading.Thread(target=update_loop, daemon=True).start()
    Server((BIND, PORT), partial(Handler, directory=str(ROOT))).serve_forever()
