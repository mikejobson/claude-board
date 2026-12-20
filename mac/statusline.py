#!/usr/bin/env python3
"""Claude Code status line for the Pi status board.

Claude Code pipes session JSON to this script. When it carries plan limits
(`rate_limits`, Pro/Max only), they are saved to ~/.claude-board/plan.json for
collect.py to send to the Pi. Prints a one-line status for Claude Code.

While you use Claude Code it also starts collect.py in the background, at most
once every PUSH_EVERY seconds, so the board updates within seconds instead of
waiting for the 2-minute timer. That never delays the status line.
"""
import json
import os
import subprocess
import sys
import time

BOARD = os.path.expanduser("~/.claude-board")
PUSH_EVERY = 15  # seconds


def push_soon():
    """Start collect.py detached, unless one was started in the last PUSH_EVERY seconds."""
    stamp = os.path.join(BOARD, "last_push")
    try:
        if time.time() - os.path.getmtime(stamp) < PUSH_EVERY:
            return
    except OSError:
        pass
    try:
        with open(stamp, "w"):
            pass
        log = open(os.path.join(BOARD, "collect.log"), "a")
        subprocess.Popen([sys.executable, os.path.join(BOARD, "collect.py")], stdin=subprocess.DEVNULL,
                         stdout=log, stderr=log, start_new_session=True, close_fds=True)
    except OSError:
        pass


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        print("Claude")
        return
    limits = data.get("rate_limits") or {}
    if limits.get("five_hour") or limits.get("seven_day"):
        try:
            tmp = os.path.join(BOARD, "plan.json.tmp")
            with open(tmp, "w") as f:
                json.dump({"rate_limits": limits, "captured_at": time.time()}, f)
            os.replace(tmp, os.path.join(BOARD, "plan.json"))
        except OSError:
            pass

    push_soon()
    parts = [(data.get("model") or {}).get("display_name") or "Claude"]
    for key, label in (("five_hour", "5h"), ("seven_day", "wk")):
        pct = (limits.get(key) or {}).get("used_percentage")
        if pct is not None:
            parts.append(f"{label} {pct:.0f}%")
    print(" · ".join(parts))


if __name__ == "__main__":
    main()
