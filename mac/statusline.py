#!/usr/bin/env python3
"""Claude Code status line for the Pi status board.

Claude Code pipes session JSON to this script. When it carries plan limits
(`rate_limits`, Pro/Max only), they are saved to ~/.claude-board/plan.json for
collect.py to send to the Pi. Prints a one-line status for Claude Code.
"""
import json
import os
import sys
import time

BOARD = os.path.expanduser("~/.claude-board")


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

    parts = [(data.get("model") or {}).get("display_name") or "Claude"]
    for key, label in (("five_hour", "5h"), ("seven_day", "wk")):
        pct = (limits.get(key) or {}).get("used_percentage")
        if pct is not None:
            parts.append(f"{label} {pct:.0f}%")
    print(" · ".join(parts))


if __name__ == "__main__":
    main()
