"""The board's server: what other devices can reach, pairing, signed uploads, merging, updates."""
import time
import unittest

from support import Board, usage


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.board = Board()
        self.s = self.board.mod

    def tearDown(self):
        self.board.close()

    # ---- what is served, and to whom
    def test_serves_only_page_files(self):
        self.assertEqual(self.board.request("GET", "/")[0], 200)
        self.assertEqual(self.board.request("GET", "/settings.js")[0], 200)
        for path in ("/config.json", "/machines.json", "/server.py", "/release.py", "/VERSION", "/data/machines/x.json",
                     "/.update/result.json", "/../server.py"):
            self.assertEqual(self.board.request("GET", path)[0], 404, path)

    def test_other_devices_reach_nothing_private(self):
        remote = "board.example:8080"  # not a loopback host name, so not the kiosk
        for path in ("/", "/api/board", "/api/health", "/api/settings", "/settings", "/index.html"):
            self.assertEqual(self.board.request("GET", path, host=remote)[0], 404, path)
        for path in ("/api/pair/start", "/api/machines/remove", "/api/screen", "/api/update/install", "/api/settings"):
            status, _ = self.board.request("POST", path, {}, {"X-Board": "1"}, host=remote)
            self.assertEqual(status, 404, path)

    def test_remote_settings_need_the_pin(self):
        self.board.local_post("/api/settings", {"remote": True})
        pin = self.s.pin()
        remote = "board.example:8080"
        self.assertEqual(self.board.request("GET", "/settings", host=remote)[0], 200)
        self.assertEqual(self.board.request("GET", "/api/settings", host=remote)[0], 401)
        status, out = self.board.request("GET", "/api/settings", headers={"X-PIN": pin}, host=remote)
        self.assertEqual(status, 200)
        self.assertNotIn("pin", out)
        self.assertEqual(self.board.request("GET", "/api/board", headers={"X-PIN": pin}, host=remote)[0], 404)

    def test_pin_holders_can_pair_but_not_install(self):
        self.board.local_post("/api/settings", {"remote": True})
        remote, pin = "board.example:8080", self.s.pin()
        post = lambda path, body=None, p=pin: self.board.request("POST", path, body or {}, {"X-Board": "1", "X-PIN": p}, host=remote)
        self.assertEqual(post("/api/pair/start", p="000000" if pin != "000000" else "111111")[0], 401)
        status, out = post("/api/pair/start")
        self.assertEqual(status, 200)
        code = out["pairing"]["code"]
        _, st = self.board.request("GET", "/api/settings", headers={"X-PIN": pin}, host=remote)
        self.assertEqual(st["pairing"]["code"], code)
        self.assertNotIn("pin", st)
        _, h = self.board.request("GET", "/api/health", headers={"X-PIN": pin}, host=remote)
        self.assertEqual(h["pairing"]["code"], code)
        self.assertEqual(post("/api/update/check")[0], 200)
        for path in ("/api/update/install", "/api/screen"):
            self.assertEqual(post(path)[0], 404, path)
        mid, _ = self.board.pair("Desk")
        status, out = post("/api/machines/remove", {"id": mid})
        self.assertEqual((status, out["removed"]), (200, True))
        self.assertEqual(post("/api/pair/stop")[0], 200)
        self.assertIsNone(self.s.pairing_state())

    def test_changes_need_the_board_header(self):
        status, _ = self.board.request("POST", "/api/settings", {"units": "imperial"})
        self.assertEqual(status, 403)

    # ---- the screen
    def test_a_screen_that_comes_back_is_turned_off_again(self):
        import os, tempfile
        from pathlib import Path
        folder = Path(tempfile.mkdtemp())
        state = folder / "state"
        state.write_text("on")
        (folder / "wlopm").write_text(f"""#!/bin/sh
case "$1" in --on) echo on > "{state}";; --off) echo off > "{state}";; *) echo "HDMI-A-1 $(cat "{state}")";; esac
""")
        (folder / "wlopm").chmod(0o755)
        before = dict(os.environ)
        os.environ.update(PATH=f"{folder}:{before['PATH']}", WAYLAND_DISPLAY="wayland-0")
        self.addCleanup(lambda: (os.environ.clear(), os.environ.update(before)))
        now = lambda: state.read_text().strip()
        self.board.local_post("/api/screen", {"on": False})
        self.assertEqual(now(), "off")
        state.write_text("on")   # the monitor reconnected
        for _ in range(40):
            if now() == "off":
                break
            time.sleep(0.1)
        self.assertEqual(now(), "off")
        self.board.local_post("/api/screen", {"on": True})
        time.sleep(1)
        self.assertEqual(now(), "on")   # and it's left alone once it's meant to be on

    def test_the_monitor_sleeps_and_gets_its_brightness_back(self):
        s, panel = self.s, {0x10: 70, 0xD6: 1}
        s.monitors = lambda: ["/dev/i2c-1"]
        s.monitor_get = lambda bus, k: panel[k]
        s.monitor_set = lambda bus, k, v: panel.__setitem__(k, v) or True
        s.backlight(False)
        s.backlight(False)   # again, as when it reconnects: the brightness to put back stays the first one
        self.assertEqual(panel, {0x10: 0, 0xD6: 4})
        self.assertEqual(s.read_json(s.PANEL), {"/dev/i2c-1": 70})
        s.backlight(True)
        self.assertEqual(panel, {0x10: 70, 0xD6: 1})
        self.assertFalse(s.PANEL.exists())
        s.monitor_get = lambda bus, k: None   # one that takes no commands is left alone
        s.backlight(False)
        self.assertEqual(panel, {0x10: 70, 0xD6: 1})
        self.assertFalse(s.PANEL.exists())

    # ---- apps
    def test_apps(self):
        save = lambda apps: self.board.local_post("/api/settings", {"apps": apps})
        status, out = save([{"name": "Home <Assistant>", "url": "homeassistant.local:8123", "icon": "home", "rotate": True}])
        self.assertEqual(status, 200, out)
        app = out["settings"]["apps"][0]
        self.assertEqual((app["name"], app["url"], app["icon"], app["rotate"]),
                         ("Home Assistant", "http://homeassistant.local:8123", "home", True))
        _, out = save([app, {"url": "https://example.org/x?y=1", "icon": "nope", "id": app["id"]}])
        ids = [a["id"] for a in out["settings"]["apps"]]
        self.assertEqual(ids[0], app["id"])   # keeps its id
        self.assertEqual(len(set(ids)), 2)
        self.assertEqual(out["settings"]["apps"][1]["name"], "example.org")
        for bad in ("", "javascript:alert(1)", "javascript://x/%0aalert(1)", "file:///etc/passwd", "http://", "http://a b/",
                    "http://me:secret@example.org", "http://example.org:99999", f"http://127.0.0.1:{self.s.PORT}/", "data:text/html,x"):
            self.assertEqual(save([{"name": "x", "url": bad}])[0], 400, bad)
        self.assertEqual(save([{"url": "http://example.org"}] * 7)[0], 400)
        self.assertEqual(len(self.s.settings()["apps"]), 2)   # refused changes change nothing
        self.assertEqual(self.board.local_post("/api/settings", {"app_return": 3})[0], 400)

    # ---- pairing
    def test_pairing_needs_the_code_once(self):
        status, out = self.board.request("POST", "/api/pair", {"code": "123456", "name": "x"})
        self.assertEqual(status, 403)  # not pairing
        _, start = self.board.local_post("/api/pair/start")
        code = start["pairing"]["code"]
        wrong = "000000" if code != "000000" else "111111"
        self.assertEqual(self.board.request("POST", "/api/pair", {"code": wrong, "name": "x"})[0], 401)
        status, out = self.board.request("POST", "/api/pair", {"code": code, "name": "Studio"})
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(out["token"]), 43)  # 32 random bytes
        self.assertEqual(self.board.request("POST", "/api/pair", {"code": code, "name": "Again"})[0], 403)

    def test_five_wrong_codes_end_pairing(self):
        _, start = self.board.local_post("/api/pair/start")
        code = start["pairing"]["code"]
        wrong = "000000" if code != "000000" else "111111"
        for _ in range(5):
            self.board.request("POST", "/api/pair", {"code": wrong, "name": "x"}, host=None)
        self.assertIsNone(self.s.pairing_state())

    # ---- uploads
    def test_signed_uploads(self):
        mid, token = self.board.pair()
        status, out = self.board.push(mid, token, {"usage": usage(), "version": "0.1.0", "sessions": [
            {"id": "s1", "project": "website", "state": "needs_you", "kind": "permission", "since": time.time(),
             "prompt": "secret words", "command": "rm -rf"}]})
        self.assertEqual(status, 200)
        self.assertEqual(out["board_version"], self.s.APP_VERSION)
        _, board = self.board.request("GET", "/api/board?v=0")
        self.assertEqual(len(board["sessions"]), 1)
        s = board["sessions"][0]
        self.assertNotIn("prompt", s)
        self.assertNotIn("command", s)
        self.assertEqual(s["machine"], "Test computer")
        self.assertEqual(board["machines"][0]["version"], "0.1.0")
        self.assertEqual(board["usage"]["today"]["total"], 1000)

    def test_bad_uploads_are_refused(self):
        mid, token = self.board.pair()
        self.assertEqual(self.board.push(mid, token, {}, sig="0" * 64)[0], 401)
        self.assertEqual(self.board.push(mid, token, {}, stamp=time.time() - 600)[0], 401)
        self.assertEqual(self.board.push("nobody", token, {})[0], 401)
        self.s.remove_machine(mid)
        self.assertEqual(self.board.push(mid, token, {})[0], 401)

    def test_usage_adds_up_across_computers(self):
        a, b = usage(1000, 1.0), usage(500, 0.5)
        old = usage(9999, 9.0, day="2020-01-01")
        merged = self.s.merge_usage([a, b, old])
        self.assertEqual(merged["today"]["total"], 1500)
        self.assertAlmostEqual(merged["today"]["cost"], 1.5)

    def test_a_quiet_computer_isnt_busy(self):
        mid, token = self.board.pair()
        u = usage()
        self.board.push(mid, token, {"usage": u, "sessions": [
            {"id": "a", "state": "working"}, {"id": "b", "state": "needs_you", "kind": "permission"}, {"id": "c", "state": "done"}]})
        st = self.s.board_state()
        self.assertEqual([x["state"] for x in st["sessions"]], ["working", "needs_you", "done"])
        self.assertEqual(st["usage"]["active_sessions"], 1)
        path = self.s.MDATA / f"{mid}.json"
        snap = self.s.read_json(path)
        snap["seen_at"] -= 3600
        snap["usage"]["generated_at"] -= 3600
        self.s.write_json(path, snap)
        st = self.s.board_state()
        self.assertEqual([x["state"] for x in st["sessions"]], ["idle", "idle", "done"])
        self.assertEqual(st["usage"]["active_sessions"], 0)
        self.assertEqual(st["usage"]["today"]["total"], 1000)  # its usage still counts

    # ---- weather
    def test_forecast_alerts(self):
        hours = [{"time": "2026-12-21T%02d:00" % h, "temperature_2m": 4, "precipitation": 0, "snowfall": 0,
                  "wind_gusts_10m": 80 if 10 <= h <= 12 else 20, "weather_code": 3} for h in range(24)]
        alerts = self.s.forecast_alerts(hours, 0)
        self.assertEqual([a["kind"] for a in alerts], ["wind"])
        self.assertEqual(alerts[0]["gust"], 80)

    # ---- updates
    def test_update_state(self):
        self.s.update["latest"] = {"version": "999.0.0", "notes": ["New things"]}
        st = self.s.update_state()
        self.assertTrue(st["available"])
        self.assertEqual(st["version"], self.s.APP_VERSION)
        self.s.update["latest"] = {"version": "0.0.1"}
        self.assertFalse(self.s.update_state()["available"])
        self.s.install_update()  # older: does nothing
        self.assertEqual(self.s.update["state"], "idle")

    def test_update_button_hands_over_to_the_release(self):
        import tarfile, tempfile
        from pathlib import Path
        src = Path(tempfile.mkdtemp())
        root = src / "claude-board-999.0.0"
        (root / "pi" / "bin").mkdir(parents=True)
        (root / "pi" / "bin" / "claude-board-update.sh").write_text("#!/bin/bash\n")
        tb = src / "claude-board-999.0.0.tar.gz"
        with tarfile.open(tb, "w:gz") as t:
            t.add(root, arcname=root.name)
        calls = []
        s = self.s
        real = s.release.download, s.subprocess.Popen
        s.release.download = lambda info, folder: Path(__import__("shutil").copy(tb, folder))
        s.subprocess.Popen = lambda args, **kw: calls.append((args, kw))
        try:
            s.update["latest"] = {"version": "999.0.0"}
            status, _ = self.board.local_post("/api/update/install")
            self.assertEqual(status, 200)
            for _ in range(50):
                if calls or s.update["state"] == "failed":
                    break
                time.sleep(0.1)
        finally:
            s.release.download, s.subprocess.Popen = real
        self.assertEqual(s.update["state"], "installing", s.update["message"])
        args, kw = calls[0]
        self.assertTrue(args[1].endswith("claude-board-999.0.0/pi/bin/claude-board-update.sh"))
        self.assertEqual(args[3], "999.0.0")
        self.assertTrue(kw["start_new_session"])
        self.assertTrue(args[2].startswith(str(s.UPDATES)))

    def test_health_reports_the_version(self):
        _, h = self.board.request("GET", "/api/health")
        self.assertEqual(h["version"], self.s.APP_VERSION)


if __name__ == "__main__":
    unittest.main()
