#!/usr/bin/env python3
"""Keep this computer's Claude Board files at the same version as the board.

After each upload the board says which version it runs. When that's newer than
this computer's, collect.py calls follow(), which downloads that version's
release from GitHub (never from the board), checks its SHA-256, and runs its
installer with --update: new collector, status line and hooks, same pairing and
settings. It only ever moves to a newer version, and tries a version at most
every 6 hours. To turn it off, set "auto_update": false in ~/.claude-board/config.json.

  update.py status     this computer's version, and the last update attempt
"""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BOARD = Path.home() / ".claude-board"
TRIED = BOARD / "update.json"
RETRY = 6 * 3600

try:
    import release
except ImportError:  # running from the repository
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "shared"))
    import release


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def _save(state):
    tmp = TRIED.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(TRIED)


def version():
    return release.local_version(BOARD)


def last_error():
    """The last failed update, for the board's connection check; None once it worked."""
    state = _read(TRIED)
    return state.get("error") if state.get("version") and release.newer(state["version"], version()) else None


def follow(board_version):
    """Update to board_version if it's newer than this computer's. Returns an error message or None."""
    if _read(BOARD / "config.json").get("auto_update") is False:
        return None
    mine = version()
    if not release.newer(board_version, mine):
        if TRIED.exists():  # the board no longer asks for a newer version: forget any old failure
            TRIED.unlink()
        return None
    state = _read(TRIED)
    if state.get("version") == board_version and time.time() - state.get("at", 0) < RETRY:
        return state.get("error")
    _save({"version": board_version, "at": time.time(), "error": None})
    try:
        info = release.release(board_version)
        with tempfile.TemporaryDirectory(prefix="claude-board-") as tmp:
            folder = release.extract(release.download(info, tmp), tmp)
            # A session of its own, so it finishes even if the collector's job is restarted.
            r = subprocess.run(["/bin/bash", str(folder / "mac" / "install.sh"), "--update"], capture_output=True,
                               text=True, timeout=300, start_new_session=True)
            if r.returncode:
                lines = (r.stderr or r.stdout).strip().splitlines()
                raise release.ReleaseError(lines[-1] if lines else "the installer failed")
        print(time.strftime("%Y-%m-%d %H:%M:%S"), f"updated from {mine} to {board_version}", flush=True)
        return None
    except Exception as e:
        error = f"Couldn't update to {board_version}: {e}"
        _save({"version": board_version, "at": time.time(), "error": error})
        print(time.strftime("%Y-%m-%d %H:%M:%S"), error, flush=True)
        return error


if __name__ == "__main__":
    if sys.argv[1:] == ["status"]:
        print("This computer:", version() or "unknown")
        state = _read(TRIED)
        if state:
            print("Last update attempt:", state.get("version"), time.strftime("%Y-%m-%d %H:%M", time.localtime(state.get("at", 0))),
                  "-", state.get("error") or "OK")
        sys.exit(0)
    print(__doc__.strip())
    sys.exit(1)
