#!/usr/bin/env python3
"""Collect Claude Code usage for Claude Board and send it to the board.

Reads Claude Code session logs (~/.claude/projects/**/*.jsonl) for the last
7 days, totals tokens and an API-list-price cost estimate, adds the plan
limits saved by statusline.py and the sessions hook.py keeps track of, and
sends it all to the board this computer is paired with (see board.py).
Runs every 2 minutes (launchd or a systemd timer), and every 15 s or so while
you use Claude Code (started by statusline.py).

  collect.py            collect and send
  collect.py --no-push  only write ~/.claude-board/usage.json
"""
import datetime as dt
import fcntl
import json
import os
import sys
import time
from pathlib import Path

BOARD = Path.home() / ".claude-board"
PROJECTS = Path.home() / ".claude" / "projects"
CACHE = BOARD / "cache.json"
OUT = BOARD / "usage.json"
SESSIONS = BOARD / "sessions"            # one file per session, kept by hook.py
STATS = BOARD / "session_stats.json"     # tokens and model per session, for hook.py's uploads
DAYS = 7
CACHE_VERSION = 2

# USD per million tokens: input, output, cache read. Cache writes are priced
# from input: 1.25x for 5-minute entries, 2x for 1-hour entries.
PRICES = {
    "claude-fable-5-2": (8, 40, 0.20), "claude-mythos-5-2": (8, 40, 0.20),
    "claude-fable-5-1": (10, 50, 1.0), "claude-mythos-5-1": (10, 50, 1.0),
    "claude-fable-5": (10, 50, 1.0),
    "claude-opus-5-6": (4, 20, 0.20), "claude-opus-5-5": (4, 20, 0.20), "claude-opus-5": (5, 25, 0.50),
    "claude-opus-4-8": (5, 25, 0.50), "claude-opus-4-7": (5, 25, 0.50),
    "claude-opus-4-6": (5, 25, 0.50),
    "claude-sonnet-5-6": (2, 10, 0.10), "claude-sonnet-5-5": (2, 10, 0.10), "claude-sonnet-5": (2, 10, 0.20),
    "claude-sonnet-4-6": (3, 15, 0.30),
    "claude-haiku-5-5": (0.10, 0.50, 0.01), "claude-haiku-4-5": (1, 5, 0.10),
}
# Haiku 5.5 costs 5x as much, on every kind of token, when the prompt is over 100k tokens.
LONG_PROMPT = {"claude-haiku-5-5": (100_000, 5)}
NAMES = {
    "claude-fable-5-2": "Fable 5.2", "claude-mythos-5-2": "Mythos 5.2",
    "claude-fable-5-1": "Fable 5.1", "claude-fable-5": "Fable 5",
    "claude-opus-5-6": "Opus 5.6", "claude-opus-5-5": "Opus 5.5", "claude-opus-5": "Opus 5", "claude-opus-4-8": "Opus 4.8",
    "claude-sonnet-5-6": "Sonnet 5.6", "claude-sonnet-5-5": "Sonnet 5.5", "claude-sonnet-5": "Sonnet 5",
    "claude-haiku-5-5": "Haiku 5.5", "claude-haiku-4-5": "Haiku 4.5",
}


def price_for(model):
    for key in sorted(PRICES, key=len, reverse=True):
        if model.startswith(key):
            return PRICES[key]
    return None


def parse_file(path):
    """Return (rows, cwd): one row per API message, [id, iso_ts, model, session, in, out, cw5m, cw1h, cr, fast],
    and the session's working folder."""
    rows, cwd = {}, None
    with open(path, "rb") as f:
        for raw in f:
            if cwd is None and b'"cwd"' in raw:
                try:
                    cwd = json.loads(raw).get("cwd")
                except ValueError:
                    pass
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
    return list(rows.values()), cwd


def cost_of(r):
    p = price_for(r[2])
    if not p:
        return 0.0
    pin, pout, pcr = p
    c = (r[4] * pin + r[5] * pout + r[6] * pin * 1.25 + r[7] * pin * 2 + r[8] * pcr) / 1e6
    for model, (limit, times) in LONG_PROMPT.items():
        if r[2].startswith(model) and r[4] + r[6] + r[7] + r[8] > limit:
            c *= times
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
        if cache.get("version") != CACHE_VERSION:
            cache = {}
    except (OSError, ValueError, AttributeError):
        cache = {}
    files = cache.get("files", {})

    new_cache, rows, cwds = {}, {}, {}
    for path in PROJECTS.rglob("*.jsonl"):
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            continue
        sig = f"{st.st_mtime_ns}:{st.st_size}"
        entry = files.get(str(path))
        if not entry or entry["sig"] != sig:
            entry_rows, cwd = parse_file(path)
            entry = {"sig": sig, "rows": entry_rows, "cwd": cwd}
        new_cache[str(path)] = entry
        if entry.get("cwd"):
            cwds[path.stem] = entry["cwd"]
        for r in entry["rows"]:
            rows[r[0]] = r  # resumed sessions repeat history; dedupe across files

    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version": CACHE_VERSION, "files": new_cache}))
    tmp.replace(CACHE)

    local_now = dt.datetime.now().astimezone()
    today = local_now.date()
    days = [today - dt.timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    per_day = {d: blank() for d in days}
    hourly = [0] * 24
    week, recent_sessions, last_ts, last_model = blank(), set(), None, None
    per_session = {}  # session -> tokens today, last model, last activity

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
        ps = per_session.setdefault(r[3], {"tokens_today": 0, "last_activity": 0, "model": None,
                                           "cwd": cwds.get(r[3])})
        if ts.timestamp() >= ps["last_activity"]:
            ps["last_activity"], ps["model"] = ts.timestamp(), NAMES.get(r[2], r[2].replace("claude-", ""))
        if d == today:
            hourly[ts.hour] += r[4] + r[5] + r[6] + r[7] + r[8]
            ps["tokens_today"] += r[4] + r[5] + r[6] + r[7] + r[8]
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
    per_session.pop("", None)
    tmp = STATS.with_suffix(".tmp")
    tmp.write_text(json.dumps(per_session))
    tmp.replace(STATS)

    if "--no-push" not in sys.argv:
        import board
        import update
        ok, msg = board.push({"usage": out, "sessions": sessions_payload(), "version": update.version(),
                              "update_error": update.last_error()})
        if not ok:
            print(time.strftime("%Y-%m-%d %H:%M:%S"), "upload failed:", msg, flush=True)
        elif board.last_reply.get("board_version"):
            update.follow(board.last_reply["board_version"])  # same version as the board


def sessions_payload():
    """The sessions to show on the board: those hook.py keeps track of, with their token counts,
    plus any session busy in the last 10 minutes that the hook hasn't seen (from the logs alone)."""
    now = time.time()
    try:
        stats = json.loads(STATS.read_text())
    except (OSError, ValueError):
        stats = {}
    out, seen = [], set()
    for path in SESSIONS.glob("*.json") if SESSIONS.exists() else []:
        try:
            s = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        age = now - (s.get("updated") or 0)
        if age > 12 * 3600 or (s.get("state") == "idle" and age > 3 * 3600):
            path.unlink(missing_ok=True)  # closed without telling us, long ago
            continue
        if s.get("state") == "working" and age > 15 * 60:
            s.update(state="idle", activity="")  # interrupted, or Claude Code was closed
        st = stats.get(s.get("id"), {})
        s.update({k: st[k] for k in ("tokens_today", "model", "last_activity") if st.get(k)})
        s.pop("sent", None)
        seen.add(s.get("id"))
        out.append(s)
    for sid, st in stats.items():
        if sid in seen or now - (st.get("last_activity") or 0) > 600:
            continue
        cwd = st.get("cwd") or ""
        busy = now - st["last_activity"] < 120
        home = cwd.rstrip("/") == str(Path.home())
        out.append({"id": sid, "project": "Home folder" if home else os.path.basename(cwd.rstrip("/")) or "Claude Code",
                    "state": "working" if busy else "idle", "activity": "", "since": st["last_activity"],
                    "updated": st["last_activity"], "tokens_today": st.get("tokens_today"),
                    "model": st.get("model"), "last_activity": st["last_activity"]})
    return out


if __name__ == "__main__":
    main()
