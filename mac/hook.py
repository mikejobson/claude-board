#!/usr/bin/env python3
"""Claude Code hook for Claude Board: tells the board what each session is doing.

Claude Code runs this (in the background, "async") on session, prompt, tool,
permission, notification and stop events, with the event as JSON on stdin. It
keeps one small file per session in ~/.claude-board/sessions/ and, when a
session changes state (working, needs you, finished), sends the sessions to the
board straight away, so alerts appear within a second or two.

It only watches: it prints nothing and always exits 0, so it never changes what
Claude Code does. What it sends: the project folder's name, the state, and a
short description of the current step, such as "Editing index.html". Never your
prompts, Claude's replies, file contents or commands.
"""
import fcntl
import json
import os
import sys
import time
from pathlib import Path

BOARD = Path.home() / ".claude-board"
SESSIONS = BOARD / "sessions"
SEND_EVERY = 4  # seconds: at most this often for a new step within the same state


def base(path):
    return os.path.basename(str(path or "").rstrip("/")) or ""


def step(tool, inp):
    """A short, plain description of a tool call."""
    inp = inp if isinstance(inp, dict) else {}
    f = base(inp.get("file_path") or inp.get("notebook_path") or inp.get("path"))
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return f"Editing {f}" if f else "Editing files"
    if tool == "Read":
        return f"Reading {f}" if f else "Reading files"
    if tool == "Bash":
        d = str(inp.get("description") or "").strip()
        return d[:80] if d else "Running a command"
    if tool in ("Grep", "Glob", "LS"):
        return "Searching the code"
    if tool == "WebSearch":
        return "Searching the web"
    if tool == "WebFetch":
        return "Reading a web page"
    if tool in ("Agent", "Task"):
        d = str(inp.get("description") or "").strip()
        return f"Helper agent: {d[:60]}" if d else "Running a helper agent"
    if tool == "TodoWrite":
        return "Planning"
    if tool == "Skill":
        return "Using a skill"
    if tool.startswith("mcp__"):
        return "Using " + tool.split("__")[1].replace("_", " ")
    return tool


def project_of(cwd):
    if not cwd:
        return "Claude Code"
    if os.path.realpath(cwd) == os.path.realpath(str(Path.home())):
        return "Home folder"
    return base(cwd)


def start_dir(ev):
    """The folder the session started in: the first cwd in its transcript, else the current one."""
    try:
        with open(ev.get("transcript_path") or "", encoding="utf-8") as f:
            for _, line in zip(range(40), f):
                cwd = json.loads(line).get("cwd")
                if cwd:
                    return cwd
    except (OSError, ValueError):
        pass
    return ev.get("cwd")


def update(s, ev, now):
    """Apply one hook event to session s. Returns True if the board should hear about it now."""
    name = ev.get("hook_event_name")
    before = (s.get("state"), s.get("kind"))
    tool = ev.get("tool_name") or ""
    if name == "SessionStart":
        s.setdefault("state", "idle")
        s.setdefault("since", now)
        model = ev.get("model")
        if isinstance(model, dict):
            model = model.get("display_name") or model.get("id")
        if model:
            s["model"] = str(model)
    elif name == "UserPromptSubmit":
        s.update(state="working", kind="", since=now, turn_start=now, activity="Thinking", detail="")
    elif name == "PreToolUse":
        if tool == "AskUserQuestion":
            s.update(state="needs_you", kind="question", since=now, detail="Has a question for you")
        elif tool == "ExitPlanMode":
            s.update(state="needs_you", kind="plan", since=now, detail="Has a plan for you to review")
        else:
            if s.get("state") != "working":
                s.update(state="working", kind="", since=now)
                s.setdefault("turn_start", now)
            s["activity"] = step(tool, ev.get("tool_input"))
    elif name == "PermissionRequest":
        s.update(state="needs_you", kind="permission", since=now,
                 detail=step(tool, ev.get("tool_input")) if tool else "")
    elif name == "PostToolUse":
        if s.get("state") == "needs_you":
            s.update(state="working", kind="", since=now, detail="")
    elif name == "Notification":
        kind = ev.get("notification_type") or ""
        if kind == "permission_prompt" and s.get("state") != "needs_you":
            s.update(state="needs_you", kind="permission", since=now, detail="")
        elif kind in ("elicitation_dialog", "elicitation_url_dialog", "agent_needs_input") and s.get("state") != "needs_you":
            s.update(state="needs_you", kind="question", since=now, detail="Has a question for you")
    elif name in ("Stop", "StopFailure"):
        start = s.get("turn_start")
        s.update(state="done", kind="error" if name == "StopFailure" else "", since=now,
                 turn_secs=round(now - start) if start else None,
                 activity="Stopped with an error" if name == "StopFailure" else "Finished", detail="")
        s.pop("turn_start", None)
    elif name == "Interrupt":   # stopped, or a permission turned down: nothing is waiting any more
        s.update(state="idle", kind="", since=now, activity="", detail="")
        s.pop("turn_start", None)
    if not s.get("project"):   # named after the folder the session started in, and keeps that name
        s["project"] = project_of(start_dir(ev))
    s["updated"] = now
    return (s.get("state"), s.get("kind")) != before


def main():
    try:
        ev = json.load(sys.stdin)
        sid = str(ev.get("session_id") or "")
        if not sid or "/" in sid or sid.startswith("."):
            return
        SESSIONS.mkdir(parents=True, exist_ok=True)
        path = SESSIONS / f"{sid}.json"
        now = time.time()
        with open(SESSIONS / ".lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)  # hooks can run side by side
            if ev.get("hook_event_name") == "SessionEnd":
                path.unlink(missing_ok=True)
                send_now = True
            else:
                try:
                    s = json.loads(path.read_text())
                except (OSError, ValueError):
                    s = {"id": sid}
                send_now = update(s, ev, now)
                if not send_now and now - s.get("sent", 0) >= SEND_EVERY and ev.get("hook_event_name") == "PreToolUse":
                    send_now = True  # a new step, now and then
                if send_now:
                    s["sent"] = now
                tmp = path.with_name(path.name + ".tmp")
                tmp.write_text(json.dumps(s))
                os.replace(tmp, path)
        if send_now:
            sys.path.insert(0, str(BOARD))
            import collect  # noqa: E402  (sessions with their token counts)
            import board  # noqa: E402
            board.push({"sessions": collect.sessions_payload(), "from_hook": True}, timeout=4)
    except Exception:
        pass  # never get in Claude Code's way


if __name__ == "__main__":
    main()
