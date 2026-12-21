"""Your own web apps on the board, in Chromium with the extension (skipped when Node or Chromium isn't installed)."""
import os
import shutil
import subprocess
import unittest

from support import REPO, Board


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class AppsTest(unittest.TestCase):
    def test_apps(self):
        board = Board()
        self.addCleanup(board.close)
        r = subprocess.run(["node", str(REPO / "tests" / "browser" / "apps.mjs"), f"http://127.0.0.1:{board.port}/",
                            os.environ.get("SMOKE_SHOTS", "")], capture_output=True, text=True, timeout=240)
        print(r.stdout)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
