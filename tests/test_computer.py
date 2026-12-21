"""The computer side: hooks, the collector, and install -> upload -> update -> uninstall,
each in a throwaway home folder. launchctl is replaced by a stand-in, so a Mac running
these tests is left alone."""
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

from support import REPO, Board

MAC = REPO / "mac"


class Home:
    def __init__(self):
        self.dir = Path(tempfile.mkdtemp(prefix="home-"))
        self.bin = self.dir / "stub-bin"
        self.bin.mkdir()
        for tool in ("launchctl", "systemctl"):  # stand-ins: leave this machine's real services alone
            (self.bin / tool).write_text("#!/bin/sh\nexit 0\n")
            (self.bin / tool).chmod(0o755)
        self.claude("2.1.354")
        self.env = {**os.environ, "HOME": str(self.dir), "PATH": f"{self.bin}:{os.environ['PATH']}"}

    def claude(self, version):
        """A stand-in for Claude Code that only knows its version."""
        (self.bin / "claude").write_text(f'#!/bin/sh\necho "{version} (Claude Code)"\n')
        (self.bin / "claude").chmod(0o755)

    def run(self, args, stdin="", check=True):
        r = subprocess.run(args, input=stdin, capture_output=True, text=True, env=self.env, timeout=120)
        if check and r.returncode:
            raise AssertionError(f"{args} failed:\n{r.stdout}\n{r.stderr}")
        return r

    def hook(self, event, **fields):
        r = self.run([sys.executable, str(MAC / "hook.py")],
                     json.dumps({"session_id": "s-1", "hook_event_name": event, "cwd": "/work/website", **fields}))
        self.assertEmpty = r.stdout
        return r

    def session(self):
        p = self.dir / ".claude-board" / "sessions" / "s-1.json"
        return json.loads(p.read_text()) if p.exists() else None

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class ComputerTest(unittest.TestCase):
    def setUp(self):
        self.home = Home()

    def tearDown(self):
        self.home.close()

    def test_hook_tracks_a_session_and_prints_nothing(self):
        h = self.home
        steps = [("UserPromptSubmit", {}, "working"),
                 ("PreToolUse", {"tool_name": "Edit", "tool_input": {"file_path": "/work/website/index.html"}}, "working"),
                 ("PermissionRequest", {"tool_name": "Bash", "tool_input": {"command": "secret", "description": "Run tests"}}, "needs_you"),
                 ("PostToolUse", {"tool_name": "Bash"}, "working"),
                 ("Stop", {"last_assistant_message": "private reply"}, "done")]
        for event, fields, state in steps:
            r = h.hook(event, **fields)
            self.assertEqual(r.stdout, "", event)
            self.assertEqual(h.session()["state"], state, event)
        s = h.session()
        self.assertEqual(s["project"], "website")
        self.assertNotIn("secret", json.dumps(s))
        self.assertNotIn("private reply", json.dumps(s))
        h.hook("SessionEnd")
        self.assertIsNone(h.session())

    def test_interrupting_a_permission_prompt_clears_it(self):
        h = self.home
        h.hook("UserPromptSubmit")
        h.hook("PermissionRequest", tool_name="Bash", tool_input={})
        self.assertEqual(h.session()["state"], "needs_you")
        r = h.hook("Interrupt", source="user", reason="permission_denied")
        self.assertEqual(r.stdout, "")
        self.assertEqual(h.session()["state"], "idle")
        self.assertNotIn("turn_start", h.session())

    def test_prices(self):
        sys.path.insert(0, str(MAC))
        self.addCleanup(sys.path.remove, str(MAC))
        import collect
        row = lambda model, inp, out, cr=0, fast=0: ["id", "", model, "s", inp, out, 0, 0, cr, fast]
        M = 1_000_000
        self.assertAlmostEqual(collect.cost_of(row("claude-opus-5-6", M, M, M)), 24.2)
        self.assertAlmostEqual(collect.cost_of(row("claude-opus-5-6", M, M, 0, 1)), 48)
        self.assertAlmostEqual(collect.cost_of(row("claude-sonnet-5-6", M, M, M)), 12.1)
        self.assertAlmostEqual(collect.cost_of(row("claude-haiku-5-5", 100_000, 0)), 0.01)
        self.assertAlmostEqual(collect.cost_of(row("claude-haiku-5-5", 100_000, M, 100_000)), 0.05 + 2.5 + 0.005)
        self.assertEqual(collect.NAMES["claude-opus-5-6"], "Opus 5.6")

    def test_collector_totals_logs(self):
        h = self.home
        logs = h.dir / ".claude" / "projects" / "-work-website"
        logs.mkdir(parents=True)
        now = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - 60))
        rows = [{"type": "assistant", "timestamp": now, "sessionId": "s-1", "cwd": "/work/website", "requestId": f"r{i}",
                 "message": {"id": f"m{i}", "model": "claude-opus-5-5",
                             "usage": {"input_tokens": 100, "output_tokens": 50, "cache_read_input_tokens": 0,
                                       "cache_creation_input_tokens": 0}}} for i in range(3)]
        (logs / "s-1.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\n")
        (h.dir / ".claude-board").mkdir()
        h.run([sys.executable, str(MAC / "collect.py"), "--no-push"])
        out = json.loads((h.dir / ".claude-board" / "usage.json").read_text())
        self.assertEqual(out["today"]["total"], 450)
        self.assertEqual(out["today"]["messages"], 3)

    def test_install_upload_update_uninstall(self):
        h, board = self.home, Board()
        self.addCleanup(board.close)
        # Install and pair with the code the board shows.
        _, start = board.local_post("/api/pair/start")
        r = h.run(["bash", str(MAC / "install.sh"), "--pair", f"127.0.0.1:{board.port}", "--name", "CI"],
                  stdin=start["pairing"]["code"] + "\n")
        self.assertIn("Uploaded.", r.stdout)
        cb = h.dir / ".claude-board"
        version = (REPO / "VERSION").read_text().strip()
        self.assertEqual((cb / "VERSION").read_text().strip(), version)
        self.assertEqual(oct((cb / "config.json").stat().st_mode & 0o777), "0o600")
        settings = json.loads((h.dir / ".claude" / "settings.json").read_text())
        self.assertIn("statusline.py", settings["statusLine"]["command"])
        self.assertEqual(len(settings["hooks"]), 9)
        self.assertIn("Interrupt", settings["hooks"])
        _, b = board.request("GET", "/api/board?v=0")
        self.assertEqual([(m["name"], m["version"]) for m in b["machines"]], [("CI", version)])

        # A newer release appears: the computer follows the board to it.
        newer = "99.0.0"
        stage = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, stage, True)
        root = stage / f"claude-board-{newer}"
        for part in ("mac", "pi", "shared"):
            shutil.copytree(REPO / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
        (root / "VERSION").write_text(newer + "\n")
        tarball = stage / f"claude-board-{newer}.tar.gz"
        with tarfile.open(tarball, "w:gz") as tar:
            tar.add(root, arcname=root.name)
        script = f"""
import sys, shutil
sys.path.insert(0, {str(cb)!r})
import release, update
release.release = lambda v: {{"version": v, "tarball": "x", "sums": "y"}}
release.download = lambda info, folder: shutil.copy({str(tarball)!r}, folder) and __import__("pathlib").Path(folder) / {tarball.name!r}
print(update.follow({newer!r}))
"""
        r = h.run([sys.executable, "-c", script])
        self.assertEqual(r.stdout.strip().splitlines()[-1], "None", r.stdout + r.stderr)
        self.assertEqual((cb / "VERSION").read_text().strip(), newer)
        self.assertTrue((cb / "config.json").exists())  # still paired
        settings = json.loads((h.dir / ".claude" / "settings.json").read_text())
        self.assertEqual(len(settings["hooks"]), 9)  # not doubled
        self.assertEqual({len(v) for v in settings["hooks"].values()}, {1})
        h.claude("2.1.300")  # an older Claude Code isn't given an event it doesn't know
        h.run(["bash", str(MAC / "install.sh"), "--update"])
        self.assertNotIn("Interrupt", json.loads((h.dir / ".claude" / "settings.json").read_text())["hooks"])
        (cb / "VERSION").write_text(newer + "\n")

        # The board running an older version never moves a computer back.
        r = h.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(cb)!r}); import update; print(update.follow('0.0.1'))"])
        self.assertEqual(r.stdout.strip(), "None")
        self.assertEqual((cb / "VERSION").read_text().strip(), newer)
        self.assertFalse((cb / "update.json").exists())  # no old failure left to report

        # Uninstall takes it all out.
        h.run(["bash", str(MAC / "install.sh"), "--uninstall"])
        self.assertFalse(cb.exists())
        settings = json.loads((h.dir / ".claude" / "settings.json").read_text())
        self.assertNotIn("hooks", settings)
        self.assertNotIn("statusLine", settings)


    def test_get_script(self):
        """get.sh, with a stand-in curl serving a local release: installs a good one, refuses a tampered one."""
        h = self.home
        rel = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, rel, True)
        root = rel / "claude-board-1.2.3"
        for part in ("mac", "pi", "shared"):
            shutil.copytree(REPO / part, root / part, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(REPO / "install.sh", root)
        (root / "VERSION").write_text("1.2.3\n")
        tarball = rel / "claude-board-1.2.3.tar.gz"
        with tarfile.open(tarball, "w:gz") as tar:
            tar.add(root, arcname=root.name)
        import hashlib
        sums = rel / "SHA256SUMS"
        sums.write_text(f"{hashlib.sha256(tarball.read_bytes()).hexdigest()}  {tarball.name}\n")
        (h.bin / "curl").write_text(f"""#!/bin/bash
# stand-in for curl: latest -> v1.2.3, downloads come from {rel}
out="" url="" eff=0
while [ $# -gt 0 ]; do case "$1" in -o) out="$2"; shift 2;; -w) eff=1; shift 2;; -*) shift;; *) url="$1"; shift;; esac; done
if [ $eff = 1 ]; then printf '%s' "https://github.com/x/y/releases/tag/v1.2.3"; exit 0; fi
cp "{rel}/${{url##*/}}" "$out"
""")
        (h.bin / "curl").chmod(0o755)
        board = Board()
        self.addCleanup(board.close)
        _, start = board.local_post("/api/pair/start")
        r = h.run(["bash", str(REPO / "get.sh"), "--pair", f"127.0.0.1:{board.port}", "--name", "Fetched",
                   "--code", start["pairing"]["code"]])  # the code in the command, as the settings page gives it
        self.assertIn("Checksum OK", r.stdout)
        self.assertEqual((h.dir / ".claude-board" / "VERSION").read_text().strip(), "1.2.3")
        with open(tarball, "ab") as f:
            f.write(b"tampered")
        r = h.run(["bash", str(REPO / "get.sh"), "--uninstall"], check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("doesn't match its checksum", r.stderr)
        self.assertTrue((h.dir / ".claude-board").exists())  # nothing ran

if __name__ == "__main__":
    unittest.main()
