#!/usr/bin/env python3
"""Local server for the Claude status board on the Pi.

Serves ~/claude-status on http://127.0.0.1:8080 and /api/news, a cached
digest of Claude Code releases (GitHub) and Anthropic news (anthropic.com/news,
which has no feed, so its HTML is parsed). Refreshed every 30 minutes.
Also /api/weather: current weather from Open-Meteo for the place in
config.json (next to this file), refreshed every 15 minutes.
"""
import html
import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime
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
weather = {"location": None, "current": None, "daily": None, "fetched_at": None, "error": None}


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


def location():
    try:
        return {**DEFAULT_LOCATION, **json.loads(CONFIG.read_text()).get("location", {})}
    except (OSError, ValueError):
        return DEFAULT_LOCATION


def weather_loop():
    while True:
        loc = location()
        try:
            url = ("https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}"
                   "&current=temperature_2m,apparent_temperature,weather_code,is_day,wind_speed_10m,precipitation"
                   "&daily=temperature_2m_max,temperature_2m_min,sunrise,sunset"
                   "&timezone=auto&forecast_days=1").format(**loc)
            d = json.loads(get(url, "application/json"))
            weather.update(location=loc, current=d.get("current"), fetched_at=time.time(), error=None,
                           daily={k: v[0] for k, v in (d.get("daily") or {}).items() if v})
            time.sleep(15 * 60)
        except Exception as e:  # keep the last good reading
            weather["error"] = str(e)
            time.sleep(120)


class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/api/news", "/api/weather"):
            body = json.dumps(news if path == "/api/news" else weather).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    threading.Thread(target=refresh_loop, daemon=True).start()
    threading.Thread(target=weather_loop, daemon=True).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), partial(Handler, directory=str(ROOT))).serve_forever()
