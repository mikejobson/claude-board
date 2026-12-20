#!/usr/bin/env python3
"""Collect Claude Code usage for the Pi status board and send it to the Pi.

Reads Claude Code session logs (~/.claude/projects/**/*.jsonl) for the last
7 days, totals tokens and an API-list-price cost estimate, merges the plan
limits saved by statusline.py, and writes usage.json to the Pi over SSH.
Run by launchd every 2 minutes (local.claude-board.plist).

The Pi's address comes from ~/.claude-board/config.json ({"host": "..."}) or
the CLAUDE_BOARD_HOST environment variable. With neither set it only writes
~/.claude-board/usage.json locally.
"""
import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BOARD = Path.home() / ".claude-board"
PROJECTS = Path.home() / ".claude" / "projects"
CACHE = BOARD / "cache.json"
OUT = BOARD / "usage.json"
DAYS = 7

# USD per million tokens: input, output, cache read. Cache writes are priced
# from input: 1.25x for 5-minute entries, 2x for 1-hour entries.
PRICES = {
    "claude-fable-5-2": (8, 40, 0.20), "claude-mythos-5-2": (8, 40, 0.20),
    "claude-fable-5-1": (10, 50, 1.0), "claude-mythos-5-1": (10, 50, 1.0),
    "claude-fable-5": (10, 50, 1.0),
    "claude-opus-5-5": (4, 20, 0.20), "claude-opus-5": (5, 25, 0.50),
    "claude-opus-4-8": (5, 25, 0.50), "claude-opus-4-7": (5, 25, 0.50),
    "claude-opus-4-6": (5, 25, 0.50),
    "claude-sonnet-5-5": (2, 10, 0.10), "claude-sonnet-5": (2, 10, 0.20),
    "claude-sonnet-4-6": (3, 15, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-haiku-4-5": (1, 5, 0.10),
}
NAMES = {
    "claude-fable-5-2": "Fable 5.2", "claude-mythos-5-2": "Mythos 5.2",
    "claude-fable-5-1": "Fable 5.1", "claude-fable-5": "Fable 5",
    "claude-opus-5-5": "Opus 5.5", "claude-opus-5": "Opus 5", "claude-opus-4-8": "Opus 4.8",
    "claude-sonnet-5-5": "Sonnet 5.5", "claude-sonnet-5": "Sonnet 5",
    "claude-haiku-5-5": "Haiku 5.5", "claude-haiku-4-5": "Haiku 4.5",
}


def pi_host():
    """user@host or host of the Pi, from the environment or ~/.claude-board/config.json."""
    if os.environ.get("CLAUDE_BOARD_HOST"):
        return os.environ["CLAUDE_BOARD_HOST"]
    try:
        return json.loads((BOARD / "config.json").read_text()).get("host")
    except (OSError, ValueError):
        return None


def price_for(model):
    for key in sorted(PRICES, key=len, reverse=True):
        if model.startswith(key):
            return PRICES[key]
    return None


def parse_file(path):
    """Return one row per API message: [id, iso_ts, model, session, in, out, cw5m, cw1h, cr, fast]."""
    rows = {}
    with open(path, "rb") as f:
        for raw in f:
            if b'"usage"' not in raw or b'"assistant"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            m = d.get("message") or {}
            u = m.get("usage") or {}
            model = m.get("model") or ""
            if d.get("type") != "assistant" or not u or not model.startswith("claude"):
                continue
            cc = u.get("cache_creation") or {}
            cw_total = u.get("cache_creation_input_tokens") or 0
            cw1h = cc.get("ephemeral_1h_input_tokens") or 0
            cw5m = cc.get("ephemeral_5m_input_tokens", cw_total - cw1h) or 0
            key = f"{m.get('id')}:{d.get('requestId')}"
            # A message is logged once per content block; keep the last copy (final usage).
            rows[key] = [key, d.get("timestamp"), model, d.get("sessionId") or "",
                         u.get("input_tokens") or 0, u.get("output_tokens") or 0,
                         cw5m, cw1h, u.get("cache_read_input_tokens") or 0,
                         1 if u.get("speed") == "fast" else 0]
    return list(rows.values())


def cost_of(r):
    p = price_for(r[2])
    if not p:
        return 0.0
    pin, pout, pcr = p
    c = (r[4] * pin + r[5] * pout + r[6] * pin * 1.25 + r[7] * pin * 2 + r[8] * pcr) / 1e6
    return c * (2 if r[9] else 1)


def blank():
    return {"input": 0, "output": 0, "cache_write": 0, "cache_read": 0, "total": 0,
            "cost": 0.0, "messages": 0, "sessions": set(), "models": {}}


def add(b, r, c):
    b["input"] += r[4]; b["output"] += r[5]; b["cache_write"] += r[6] + r[7]; b["cache_read"] += r[8]
    b["total"] += r[4] + r[5] + r[6] + r[7] + r[8]
    b["cost"] += c; b["messages"] += 1; b["sessions"].add(r[3])
    name = NAMES.get(r[2], r[2].replace("claude-", ""))
    mm = b["models"].setdefault(name, {"model": name, "cost": 0.0, "tokens": 0})
    mm["cost"] += c; mm["tokens"] += r[4] + r[5] + r[6] + r[7] + r[8]


def finish(b):
    b["sessions"] = len(b["sessions"] - {""})
    b["cost"] = round(b["cost"], 2)
    b["models"] = sorted(({**m, "cost": round(m["cost"], 2)} for m in b["models"].values()),
                         key=lambda m: -m["cost"])
    return b


def main():
    BOARD.mkdir(exist_ok=True)
    # The status line and the LaunchAgent can both start this; one run at a time is enough.
    lock = open(BOARD / "collect.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return
    now = time.time()
    cutoff = now - (DAYS + 1) * 86400
    try:
        cache = json.loads(CACHE.read_text())
    except (OSError, ValueError):
        cache = {}

    new_cache, rows = {}, {}
    for path in PROJECTS.rglob("*.jsonl"):
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            continue
        sig = f"{st.st_mtime_ns}:{st.st_size}"
        entry = cache.get(str(path))
        if not entry or entry["sig"] != sig:
            entry = {"sig": sig, "rows": parse_file(path)}
        new_cache[str(path)] = entry
        for r in entry["rows"]:
            rows[r[0]] = r  # resumed sessions repeat history; dedupe across files

    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(new_cache))
    tmp.replace(CACHE)

    local_now = dt.datetime.now().astimezone()
    today = local_now.date()
    days = [today - dt.timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    per_day = {d: blank() for d in days}
    hourly = [0] * 24
    week, recent_sessions, last_ts, last_model = blank(), set(), None, None

    for r in rows.values():
        try:
            ts = dt.datetime.fromisoformat(r[1].replace("Z", "+00:00")).astimezone()
        except (AttributeError, ValueError):
            continue
        d = ts.date()
        if d not in per_day:
            continue
        c = cost_of(r)
        add(per_day[d], r, c)
        add(week, r, c)
        if d == today:
            hourly[ts.hour] += r[4] + r[5] + r[6] + r[7] + r[8]
        if (local_now - ts).total_seconds() < 15 * 60:
            recent_sessions.add(r[3])
        if last_ts is None or ts > last_ts:
            last_ts, last_model = ts, r[2]

    plan = None
    try:
        plan = json.loads((BOARD / "plan.json").read_text())
    except (OSError, ValueError):
        pass

    out = {
        "generated_at": now,
        "plan": plan,
        "today": finish(per_day[today]),
        "week": finish(week),
        "days": [{"date": d.isoformat(), "total": per_day[d]["total"], "cost": round(per_day[d]["cost"], 2)}
                 for d in days],
        "hourly_today": hourly,
        "last_activity": last_ts.timestamp() if last_ts else None,
        "last_model": NAMES.get(last_model, last_model) if last_model else None,
        "active_sessions": len(recent_sessions - {""}),
    }
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(out))
    tmp.replace(OUT)

    host = pi_host()
    if "--no-push" not in sys.argv and host:
        with open(OUT, "rb") as f:
            subprocess.run(
                # push_key may only overwrite usage.json on the Pi (forced command in authorized_keys)
                ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8",
                 "-o", "IdentityAgent=none", "-o", "IdentitiesOnly=yes",
                 "-i", str(BOARD / "push_key"), host, "push"],
                stdin=f, check=False, timeout=30)


if __name__ == "__main__":
    main()
