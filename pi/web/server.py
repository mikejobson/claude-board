#!/usr/bin/env python3
"""Local server for the Claude status board on the Pi.

Serves ~/claude-status on http://127.0.0.1:8080, plus:
  /api/news      Claude Code releases (GitHub) and Anthropic news (anthropic.com/news,
                 which has no feed, so its HTML is parsed). Refreshed every 30 minutes.
  /api/weather   weather and forecast from Open-Meteo, refreshed every 15 minutes.
  /api/settings  the board's settings (config.json next to this file); POST to change.
  /api/geocode   town search for the location setting.
  /api/health    the connection check: are usage, limits, weather and news arriving?

With "remote" on in the settings it also listens on the network, so the settings
page (/settings) can be used from a phone or computer. Those requests need the
PIN shown on the Pi's screen, and can reach nothing but the settings.
"""
import hmac
import html
import json
import os
import re
import secrets
import socket
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PORT = int(os.environ.get("PORT", 8080))
REFRESH = 30 * 60
UA = "claude-status-board/1.0 (personal dashboard)"
news = {"releases": [], "news": [], "fetched_at": None, "errors": []}
CONFIG = ROOT / "config.json"
DEFAULT_LOCATION = {"name": "London", "lat": 51.5074, "lon": -0.1278}  # override in config.json
DEFAULTS = {"location": DEFAULT_LOCATION, "units": "metric", "screensaver_minutes": 60,
            "rotate": ["home", "usage", "status", "news", "weather"], "remote": False}
PAGES = ("home", "usage", "status", "news", "weather")
SAVER_CHOICES = (0, 15, 30, 60, 120)
weather = {"location": None, "current": None, "daily": None, "days": [], "hours": [], "fetched_at": None, "error": None}
weather_now = threading.Event()   # set to refetch at once, after a location change
config_lock = threading.Lock()


def get(url, accept="*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read().decode("utf-8", "replace")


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
        date = next((t for t in texts[:8] if re.fullmatch(MONTHS, t)), None)
        if not texts or not date or len(texts[0]) < 12 or " " not in texts[0]:
            continue  # category links and nav, not articles
        seen.add(slug)
        summary = texts[1] if len(texts) > 1 and len(texts[1]) > 40 else ""
        category = next((t for t in texts[1:6] if len(t) < 25 and t != date and t != summary), "")
        try:
            iso = datetime.strptime(date.replace("Sept", "Sep"), "%b %d, %Y").date().isoformat()
        except ValueError:
            try:
                iso = datetime.strptime(date, "%B %d, %Y").date().isoformat()
            except ValueError:
                iso = None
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


def read_config():
    try:
        return json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def settings():
    """The board's settings: config.json over the defaults. The PIN is left out."""
    cfg = read_config()
    out = {k: cfg.get(k, v) for k, v in DEFAULTS.items()}
    out["location"] = {**DEFAULT_LOCATION, **(cfg.get("location") or {})}
    return out


def pin():
    """The 6-digit PIN for changing settings from another device, made on first use."""
    with config_lock:
        cfg = read_config()
        if not re.fullmatch(r"\d{6}", str(cfg.get("pin", ""))):
            cfg["pin"] = f"{secrets.randbelow(10**6):06d}"
            write_config(cfg)
        return cfg["pin"]


def write_config(cfg):
    tmp = CONFIG.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    os.replace(tmp, CONFIG)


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
    if "remote" in change:
        out["remote"] = bool(change["remote"])
    if "new_pin" in change:
        out["pin"] = f"{secrets.randbelow(10**6):06d}"
    return out


def location():
    return settings()["location"]


def weather_loop():
    while True:
        loc = location()
        try:
            url = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                   "&current=temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m,precipitation,relative_humidity_2m"
                   "&hourly=temperature_2m,weather_code,precipitation_probability,is_day"
                   "&daily=weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,precipitation_probability_max"
                   "&timezone=auto&forecast_days=7").format(**loc)
            d = json.loads(get(url, "application/json"))
            daily, hourly = d.get("daily") or {}, d.get("hourly") or {}
            days = [{k: v[i] for k, v in daily.items()} for i in range(len(daily.get("time", [])))]
            # Hourly times are local to the place; start from the current hour there.
            here = datetime.now(timezone.utc) + timedelta(seconds=d.get("utc_offset_seconds", 0))
            first = here.strftime("%Y-%m-%dT%H:00")
            times = hourly.get("time", [])
            start = next((i for i, t in enumerate(times) if t >= first), len(times))
            hours = [{k: v[i] for k, v in hourly.items()} for i in range(start, min(start + 24, len(times)))]
            weather.update(location=loc, current=d.get("current"), fetched_at=time.time(), error=None,
                           daily=days[0] if days else None, days=days, hours=hours)
            weather_now.wait(15 * 60)
        except Exception as e:  # keep the last good reading
            weather["error"] = str(e)
            weather_now.wait(120)
        weather_now.clear()


def geocode(q):
    """Places matching q: Open-Meteo's gazetteer first, then OpenStreetMap's for villages it lacks."""
    out = []
    try:
        d = json.loads(get("https://geocoding-api.open-meteo.com/v1/search?count=8&language=en&format=json&name="
                           + urllib.parse.quote(q), "application/json"))
        for r in d.get("results") or []:
            detail = ", ".join(x for x in (r.get("admin2") or r.get("admin1"), r.get("country")) if x)
            out.append({"name": r["name"], "detail": detail, "lat": r["latitude"], "lon": r["longitude"]})
    except Exception:
        pass
    if not out:
        req = urllib.request.Request(
            "https://nominatim.openstreetmap.org/search?format=jsonv2&limit=8&addressdetails=1&q=" + urllib.parse.quote(q),
            headers={"User-Agent": "claude-board/1.0 (+https://github.com/mikejobson/claude-board)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            for p in json.load(r):
                a = p.get("address") or {}
                name = p.get("name") or p.get("display_name", "").split(",")[0]
                detail = ", ".join(x for x in (a.get("county") or a.get("state"), a.get("country")) if x)
                out.append({"name": name, "detail": detail, "lat": float(p["lat"]), "lon": float(p["lon"])})
    seen, unique = set(), []
    for r in out:
        key = (r["name"], r["detail"])
        if key not in seen:
            seen.add(key); unique.append(r)
    return unique[:8]


def file_age(path):
    try:
        return time.time() - path.stat().st_mtime
    except OSError:
        return None


def health():
    """What the connection check on the Settings page shows."""
    usage = None
    try:
        usage = json.loads((ROOT / "data" / "usage.json").read_text())
    except (OSError, ValueError):
        pass
    plan = (usage or {}).get("plan") or {}
    return {
        "now": time.time(),
        "usage_at": (usage or {}).get("generated_at"),
        "last_activity": (usage or {}).get("last_activity"),
        "plan_at": plan.get("captured_at") if plan.get("rate_limits") else None,
        "weather_at": weather["fetched_at"], "weather_error": weather["error"],
        "news_at": news["fetched_at"], "news_errors": news["errors"],
        "host": host_info(),
        "user": os.environ.get("USER") or "pi",
    }


def host_info():
    ip = None
    try:  # the address this Pi uses on the network; connect() on UDP sends nothing
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))
            ip = s.getsockname()[0]
    except OSError:
        pass
    name = socket.gethostname().split(".")[0]
    return {"name": name, "mdns": name + ".local", "ip": ip, "port": PORT}


REMOTE_PATHS = {"/settings", "/settings.html", "/settings.js", "/settings.css",
                "/api/settings", "/api/geocode", "/api/health"}
failures = {}  # ip -> [times of wrong PINs], to slow down guessing


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def local(self):
        """The kiosk itself: a loopback client that asked for a loopback host (not a rebound DNS name)."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
        return self.client_address[0] in ("127.0.0.1", "::1") and host in ("127.0.0.1", "localhost", "[::1]")

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def allowed(self, path):
        """Local requests may do anything. Others only reach the settings, with the PIN."""
        if self.local():
            return True
        if path not in REMOTE_PATHS or not settings()["remote"]:
            self.send_error(404)
            return False
        if not path.startswith("/api/"):
            return True  # the settings page itself; it asks for the PIN
        ip, now = self.client_address[0], time.time()
        recent = [t for t in failures.get(ip, []) if now - t < 600]
        failures[ip] = recent
        if len(recent) >= 5:
            self.send_json({"error": "Too many wrong PINs. Try again in 10 minutes."}, 429)
            return False
        if hmac.compare_digest(self.headers.get("X-PIN", ""), pin()):
            return True
        recent.append(now)
        self.send_json({"error": "Wrong PIN"}, 401)
        return False

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        path = url.path
        if not self.allowed(path):
            return
        if path in ("/api/news", "/api/weather"):
            return self.send_json(news if path == "/api/news" else weather)
        if path == "/api/settings":
            out = {"settings": settings(), "host": host_info(), "pages": PAGES, "saver_choices": SAVER_CHOICES}
            if self.local():
                out["pin"] = pin()
            return self.send_json(out)
        if path == "/api/health":
            return self.send_json(health())
        if path == "/api/geocode":
            q = (urllib.parse.parse_qs(url.query).get("q") or [""])[0].strip()[:100]
            if len(q) < 2:
                return self.send_json({"results": []})
            try:
                return self.send_json({"results": geocode(q)})
            except Exception as e:
                return self.send_json({"error": f"Search failed: {e}"}, 502)
        if path == "/settings":
            self.path = "/settings.html"
        if any(part.startswith(".") for part in path.split("/")) or path.endswith(".tmp"):
            return self.send_error(404)
        super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path != "/api/settings":
            return self.send_error(404)
        if not self.allowed(path):
            return
        # A custom header can't be sent cross-site without CORS, which this server never allows.
        if self.headers.get("X-Board") != "1":
            return self.send_json({"error": "missing X-Board header"}, 403)
        try:
            n = int(self.headers.get("Content-Length") or 0)
            change = clean(json.loads(self.rfile.read(min(n, 10_000)) or b"{}"))
        except (ValueError, TypeError) as e:
            return self.send_json({"error": str(e)}, 400)
        if "pin" in change and not self.local():
            return self.send_json({"error": "A new PIN can only be made on the Pi's screen"}, 403)
        with config_lock:
            cfg = read_config()
            before = settings()
            cfg.update(change)
            write_config(cfg)
        after = settings()
        if after["location"] != before["location"]:
            weather_now.set()
        out = {"settings": after, "host": host_info()}
        if self.local():
            out["pin"] = pin()
        self.send_json(out)
        if after["remote"] != before["remote"]:
            # Listen on the network, or stop: restart (claude-board-server.sh starts it again).
            threading.Timer(0.5, os._exit, [0]).start()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=refresh_loop, daemon=True).start()
    threading.Thread(target=weather_loop, daemon=True).start()
    bind = "0.0.0.0" if settings()["remote"] else "127.0.0.1"
    ThreadingHTTPServer((bind, PORT), partial(Handler, directory=str(ROOT))).serve_forever()
