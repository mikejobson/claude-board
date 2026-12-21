"""Shared test helpers: a board server running from a temporary copy, and signed uploads."""
import hashlib
import hmac
import http.client
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from functools import partial
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "shared"))


def load_server(folder):
    """Import pi/web/server.py from a copy in folder, so its config and data live there."""
    for f in (REPO / "pi" / "web").iterdir():
        if f.suffix in (".py", ".html", ".js", ".css"):
            shutil.copy(f, folder)
    shutil.copy(REPO / "shared" / "release.py", folder)
    shutil.copy(REPO / "VERSION", folder)
    os.environ["BIND"] = "127.0.0.1"
    name = "board_server_" + uuid.uuid4().hex[:8]
    spec = importlib.util.spec_from_file_location(name, Path(folder) / "server.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class Board:
    """A running board server on a free port, from a temporary folder."""

    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="board-")
        self.mod = load_server(self.dir)
        self.mod.MDATA.mkdir(parents=True, exist_ok=True)
        self.httpd = self.mod.Server(("127.0.0.1", 0), partial(self.mod.Handler, directory=self.dir))
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def request(self, method, path, body=None, headers=None, host=None):
        """Returns (status, parsed JSON or raw bytes). host= pretends to come from another device."""
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        h = dict(headers or {})
        if host:
            h["Host"] = host
        raw = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        if raw is not None:
            h.setdefault("Content-Type", "application/json")
        c.request(method, path, body=raw, headers=h)
        r = c.getresponse()
        data = r.read()
        c.close()
        try:
            return r.status, json.loads(data)
        except ValueError:
            return r.status, data

    def local_post(self, path, body=None):
        return self.request("POST", path, body or {}, {"X-Board": "1"})

    def pair(self, name="Test computer"):
        status, out = self.local_post("/api/pair/start")
        assert status == 200, out
        status, out = self.request("POST", "/api/pair", {"code": out["pairing"]["code"], "name": name, "platform": "Linux"})
        assert status == 200, out
        return out["id"], out["token"]

    def push(self, mid, token, payload, stamp=None, sig=None):
        raw = json.dumps(payload).encode()
        stamp = str(int(stamp if stamp is not None else time.time()))
        sig = sig or hmac.new(token.encode(), stamp.encode() + b"\n" + raw, hashlib.sha256).hexdigest()
        return self.request("POST", "/api/push", raw, {"X-Machine": mid, "X-Time": stamp, "X-Sig": sig})


def usage(total=1000, cost=1.0, day=None, plan=True):
    """A computer's usage upload, as collect.py makes it."""
    day = day or time.strftime("%Y-%m-%d")
    now = time.time()
    block = {"input": total // 2, "output": total // 2, "cache_write": 0, "cache_read": 0, "total": total,
             "cost": cost, "messages": 3, "sessions": 1, "models": [{"model": "Opus 5.5", "tokens": total, "cost": cost}]}
    return {"generated_at": now, "today": block, "week": block, "days": [{"date": day, "total": total, "cost": cost}],
            "hourly_today": [0] * 23 + [total], "last_activity": now - 30, "last_model": "Opus 5.5", "active_sessions": 1,
            "plan": {"rate_limits": {"five_hour": {"used_percentage": 38, "resets_at": now + 7200},
                                     "seven_day": {"used_percentage": 61, "resets_at": now + 280000}},
                     "captured_at": now} if plan else None}
