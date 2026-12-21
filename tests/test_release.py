"""Release handling: versions, checksums, and refusing unsafe downloads and tarballs."""
import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path

import support  # noqa: F401  (puts shared/ on the path)
import release


def make_tar(entries):
    """entries: (name, bytes or None for a folder, or ("link", target))."""
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, data in entries:
            info = tarfile.TarInfo(name)
            if data is None:
                info.type = tarfile.DIRTYPE
                tar.addfile(info)
            elif isinstance(data, tuple):
                info.type, info.linkname = tarfile.SYMTYPE, data[1]
                tar.addfile(info)
            else:
                info.size = len(data)
                info.mode = 0o755 if name.endswith(".sh") else 0o644
                tar.addfile(info, io.BytesIO(data))
    return buf.getvalue()


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())

    def test_versions(self):
        self.assertEqual(release.parse("v1.2.3"), (1, 2, 3))
        self.assertIsNone(release.parse("1.2"))
        self.assertIsNone(release.parse("1.2.3; rm -rf /"))
        self.assertTrue(release.newer("0.10.0", "0.9.9"))
        self.assertFalse(release.newer("0.7.0", "0.7.0"))
        self.assertFalse(release.newer("junk", "0.1.0"))
        self.assertFalse(release.newer("1.0.0", None))

    def test_checksums(self):
        data = b"release"
        sums = f"{hashlib.sha256(data).hexdigest()}  claude-board-1.0.0.tar.gz\n"
        self.assertTrue(release.check_sum(data, "claude-board-1.0.0.tar.gz", sums))
        self.assertFalse(release.check_sum(b"tampered", "claude-board-1.0.0.tar.gz", sums))
        self.assertFalse(release.check_sum(data, "other.tar.gz", sums))

    def test_only_github_over_https(self):
        for url in ("http://github.com/x", "https://evil.example/x", "file:///etc/passwd"):
            with self.assertRaises(release.ReleaseError):
                release._get(url)

    def test_download_checks_the_sum(self):
        good = make_tar([("claude-board-1.0.0/", None), ("claude-board-1.0.0/VERSION", b"1.0.0\n")])
        files = {"https://github.com/t": good,
                 "https://github.com/s": f"{hashlib.sha256(good).hexdigest()}  claude-board-1.0.0.tar.gz".encode()}
        real = release._get
        release._get = lambda url, accept="*/*", limit=0: files[url]
        try:
            info = {"version": "1.0.0", "tarball": "https://github.com/t", "sums": "https://github.com/s"}
            path = release.download(info, self.tmp)
            self.assertEqual(path.read_bytes(), good)
            files["https://github.com/t"] = good + b"x"
            with self.assertRaises(release.ReleaseError):
                release.download(info, self.tmp)
        finally:
            release._get = real

    def test_extract(self):
        tb = self.tmp / "ok.tar.gz"
        tb.write_bytes(make_tar([("claude-board-1.0.0/", None), ("claude-board-1.0.0/pi/install.sh", b"#!/bin/bash\n"),
                                 ("claude-board-1.0.0/VERSION", b"1.0.0\n")]))
        out = release.extract(tb, self.tmp / "out")
        self.assertEqual((out / "VERSION").read_text(), "1.0.0\n")
        self.assertTrue((out / "pi" / "install.sh").stat().st_mode & 0o100)

    def test_extract_refuses_unsafe_tarballs(self):
        bad = {
            "escape": [("claude-board-1.0.0/../../evil", b"x")],
            "absolute": [("/tmp/evil", b"x")],
            "link": [("claude-board-1.0.0/", None), ("claude-board-1.0.0/l", ("link", "/etc/passwd"))],
            "two roots": [("claude-board-1.0.0/a", b"x"), ("other/b", b"x")],
            "wrong root": [("something/a", b"x")],
        }
        for name, entries in bad.items():
            tb = self.tmp / (name.replace(" ", "_") + ".tar.gz")
            tb.write_bytes(make_tar(entries))
            with self.assertRaises(release.ReleaseError, msg=name):
                release.extract(tb, self.tmp / ("out-" + name.replace(" ", "_")))
        self.assertFalse((self.tmp / "evil").exists())


if __name__ == "__main__":
    unittest.main()
