"""The board page itself, in headless Chrome (skipped when Node or Chrome isn't installed)."""
import os
import shutil
import subprocess
import time
import unittest

from support import REPO, Board, usage


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class BrowserTest(unittest.TestCase):
    def test_pages(self):
        board = Board()
        self.addCleanup(board.close)
        now = time.time()
        mid, token = board.pair("Studio")
        board.push(mid, token, {"usage": usage(), "version": "0.1.0", "sessions": [
            {"id": "a", "project": "weather-api", "state": "needs_you", "kind": "permission", "detail": "Run the tests", "since": now - 60},
            {"id": "b", "project": "website", "state": "working", "activity": "Editing index.html", "since": now - 300}]})
        board.local_post("/api/settings", {"remote": True})
        env = {**os.environ, "BOARD_VERSION": board.mod.APP_VERSION, "BOARD_PIN": board.mod.pin()}
        r = subprocess.run(["node", str(REPO / "tests" / "browser" / "smoke.mjs"), f"http://127.0.0.1:{board.port}/",
                            os.environ.get("SMOKE_SHOTS", "")], capture_output=True, text=True, env=env, timeout=240)
        print(r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
