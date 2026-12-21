#!/usr/bin/env python3
"""Talk to a Claude Board: pair this computer with it, and send it data.

  board.py pair ADDRESS [--name NAME] [--code 123456]
        Pair with the board at ADDRESS (its name, .local name, IP address or
        Tailscale name). The board shows the code: More, Settings, Computers,
        Pair a computer.
  board.py status
        Show which board this computer sends to, and try it.

collect.py and hook.py import this to send their data. Each upload is signed
with this computer's key (HMAC-SHA256), so the key itself never crosses the
network. The key lives in ~/.claude-board/config.json, readable only by you.
"""
import hashlib
import hmac
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BOARD = Path.home() / ".claude-board"
CONFIG = BOARD / "config.json"
LAST_OK = BOARD / "last_url"
DOWN = BOARD / "board_unreachable"   # while fresh, quick (hook) uploads don't try; the collector still does
PORT = 8080
last_reply = {}                      # the board's answer to the last upload (push)


def config():
    try:
        return json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        return {}


def save_config(cfg):
    BOARD.mkdir(exist_ok=True)
    tmp = CONFIG.with_name("config.json.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f, indent=2)
        f.write("\n")
    os.replace(tmp, CONFIG)


def url_for(address):
    """pi-display.local, user@host, 100.64.1.2, host:8080 or http://host:8080 -> http://host:8080"""
    a = address.strip().rstrip("/")
    if "://" not in a:
        a = "http://" + a.split("@")[-1]
    scheme, _, rest = a.partition("://")
    host = rest.split("/")[0]
    if host.startswith("["):
        has_port = "]:" in host
    else:
        has_port = ":" in host
    return f"{scheme}://{host}" + ("" if has_port else f":{PORT}")


def computer_name():
    if sys.platform == "darwin":
        try:
            name = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True,
                                  timeout=3).stdout.strip()
            if name:
                return name
        except Exception:
            pass
    return socket.gethostname().split(".")[0]


def request(url, body, headers, timeout):
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def push(payload, timeout=8):
    """Send payload to the board, signed. Tries the address that worked last, then the others.
    Returns (ok, message)."""
    b = config().get("board") or {}
    if not b.get("token"):
        return False, "This computer isn't paired with a board. Run: ./install.sh --pair ADDRESS"
    quick = timeout < 8
    try:
        if quick and time.time() - DOWN.stat().st_mtime < 120:
            return False, "the board was unreachable a moment ago"
    except OSError:
        pass
    raw = json.dumps(payload, separators=(",", ":")).encode()
    urls = list(b.get("urls") or [])
    try:
        last = LAST_OK.read_text().strip()
        if last in urls:
            urls.remove(last)
            urls.insert(0, last)
    except OSError:
        pass
    errors = []
    for url in urls:
        stamp = str(int(time.time()))
        sig = hmac.new(b["token"].encode(), stamp.encode() + b"\n" + raw, hashlib.sha256).hexdigest()
        try:
            status, reply = request(url + "/api/push", raw, {"X-Machine": b["id"], "X-Time": stamp, "X-Sig": sig}, timeout)
        except (OSError, ValueError) as e:
            errors.append(f"{url}: {getattr(e, 'reason', e)}")
            continue
        if status == 200:
            last_reply.clear()
            last_reply.update(reply if isinstance(reply, dict) else {})
            try:
                LAST_OK.write_text(url)
                DOWN.unlink(missing_ok=True)
            except OSError:
                pass
            return True, f"sent to {url}"
        return False, f"{url}: {reply.get('error') or status}"  # the board answered; another address won't differ
    try:
        DOWN.touch()
    except OSError:
        pass
    return False, "; ".join(errors) or "no address for the board"


def pair(address, code=None, name=None):
    url = url_for(address)
    name = name or computer_name()
    code = code or input(f"Pairing {name} with the board at {url}.\n"
                         "On the board: More, Settings, Computers, Pair a computer.\n"
                         "Code shown on the board: ").strip()
    try:
        status, reply = request(url + "/api/pair",
                                json.dumps({"code": code, "name": name, "platform": platform.system()}).encode(),
                                {}, 15)
    except (OSError, ValueError) as e:
        sys.exit(f"Couldn't reach the board at {url}: {getattr(e, 'reason', e)}\n"
                 "Check the address, and that this computer and the Pi are on the same network or tailnet.")
    if status != 200:
        sys.exit(f"The board said: {reply.get('error') or status}")
    save_pairing(url, reply, name)
    print(f"Paired. {name} now sends to the board at {url}.")


def save_pairing(url, reply, name):
    """Keep the key, and every address the board can be reached at, the one just used first."""
    host = reply.get("board") or {}
    port = host.get("port") or PORT
    urls = [url]
    for h in (host.get("tailscale_name"), host.get("mdns"), host.get("ip"), host.get("tailscale_ip")):
        if h:
            u = f"http://{h}:{port}"
            if u not in urls:
                urls.append(u)
    cfg = config()
    cfg.pop("host", None)  # from the old ssh upload
    cfg["board"] = {"id": reply["id"], "token": reply["token"], "urls": urls, "name": name}
    save_config(cfg)
    try:
        LAST_OK.write_text(url)
    except OSError:
        pass


def main(argv):
    if len(argv) >= 2 and argv[0] == "pair":
        opts = {"--code": None, "--name": None}
        rest = argv[2:]
        while rest:
            k = rest.pop(0)
            if k in opts and rest:
                opts[k] = rest.pop(0)
            else:
                sys.exit(f"Unknown option {k}")
        return pair(argv[1], opts["--code"], opts["--name"])
    if argv[:1] == ["save-pairing"]:  # install.sh, after pairing over ssh: reply JSON on stdin
        return save_pairing(url_for(argv[1]), json.load(sys.stdin), argv[2])
    if argv[:1] == ["status"]:
        b = config().get("board") or {}
        if not b:
            sys.exit("Not paired with a board.")
        print(f"This computer: {b.get('name')} (id {b.get('id')})")
        print("Board addresses:", ", ".join(b.get("urls") or []))
        ok, msg = push({})
        print(("OK: " if ok else "Failed: ") + msg)
        return 0 if ok else 1
    print(__doc__.strip())
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
