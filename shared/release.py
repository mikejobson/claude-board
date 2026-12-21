"""Claude Board releases on GitHub: find one, download it and check it, unpack it safely.

Used by the board (pi/web/server.py) to update itself when you tap Update, and by each
computer (mac/update.py) to follow the board to the same version. Standard library
only, and Python 3.9 or later (what macOS ships).

A release is a GitHub release tagged vX.Y.Z with two files: claude-board-X.Y.Z.tar.gz
and SHA256SUMS. The tarball is only used if its SHA-256 matches. Everything comes
over HTTPS from GitHub, from the repository below and nowhere else.
"""
import hashlib
import json
import os
import re
import tarfile
import urllib.parse
import urllib.request
from pathlib import Path

REPO = os.environ.get("CLAUDE_BOARD_REPO", "mikejobson/claude-board")
API = "https://api.github.com/repos/" + REPO
UA = "claude-board-updater (+https://github.com/" + REPO + ")"
HOSTS = ("api.github.com", "github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
MAX_BYTES = 20_000_000


class ReleaseError(Exception):
    pass


def parse(v):
    """'v1.2.3' or '1.2.3' -> (1, 2, 3); anything else -> None."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def newer(a, b):
    """Is version a newer than version b? False if either isn't a version."""
    pa, pb = parse(a), parse(b)
    return bool(pa and pb and pa > pb)


def local_version(folder):
    try:
        v = (Path(folder) / "VERSION").read_text().strip()
        return v if parse(v) else None
    except OSError:
        return None


def _get(url, accept="*/*", limit=MAX_BYTES):
    if urllib.parse.urlsplit(url).scheme != "https" or urllib.parse.urlsplit(url).hostname not in HOSTS:
        raise ReleaseError("refusing to download from " + url)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept})
    with urllib.request.urlopen(req, timeout=30) as r:
        final = urllib.parse.urlsplit(r.geturl())
        if final.scheme != "https" or final.hostname not in HOSTS:  # after redirects too
            raise ReleaseError("redirected to " + final.netloc)
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ReleaseError("download too large")
    return data


def _info(r):
    version = (r.get("tag_name") or "").lstrip("v")
    if not parse(version):
        raise ReleaseError("not a version tag: " + str(r.get("tag_name")))
    assets = {a.get("name"): a.get("browser_download_url") for a in r.get("assets") or []}
    notes = []
    for line in (r.get("body") or "").splitlines():
        m = re.match(r"\s*[-*]\s+(.*)", line)
        if m:
            notes.append(re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", m.group(1)).replace("`", "").strip())
    return {"version": version, "published": r.get("published_at"), "url": r.get("html_url"),
            "notes": notes[:40], "tarball": assets.get(f"claude-board-{version}.tar.gz"),
            "sums": assets.get("SHA256SUMS")}


def latest():
    """The newest published release (not drafts or pre-releases)."""
    return _info(json.loads(_get(API + "/releases/latest", "application/vnd.github+json")))


def release(version):
    """The release for one version."""
    if not parse(version):
        raise ReleaseError("not a version: " + str(version))
    return _info(json.loads(_get(API + "/releases/tags/v" + version.lstrip("v"), "application/vnd.github+json")))


def check_sum(data, name, sums):
    """True if SHA256SUMS (as text) lists name with data's SHA-256."""
    digest = hashlib.sha256(data).hexdigest()
    for line in sums.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].lstrip("*") == name:
            return parts[0].lower() == digest
    return False


def download(info, folder):
    """Download a release's tarball into folder, check its SHA-256, return its path."""
    if not info.get("tarball") or not info.get("sums"):
        raise ReleaseError(f"release {info.get('version')} has no claude-board tarball or SHA256SUMS")
    name = f"claude-board-{info['version']}.tar.gz"
    data = _get(info["tarball"])
    sums = _get(info["sums"], limit=100_000).decode("utf-8", "replace")
    if not check_sum(data, name, sums):
        raise ReleaseError("the download doesn't match its checksum")
    path = Path(folder) / name
    path.write_bytes(data)
    return path


def extract(tarball, folder):
    """Unpack a release tarball into folder, refusing anything outside its claude-board-X.Y.Z/ folder,
    links and special files. Returns the unpacked claude-board-X.Y.Z folder."""
    folder = Path(folder).resolve()
    with tarfile.open(tarball, "r:gz") as tar:
        members = tar.getmembers()
        roots = {m.name.split("/")[0] for m in members}
        if len(roots) != 1 or not re.fullmatch(r"claude-board-\d+\.\d+\.\d+", next(iter(roots))):
            raise ReleaseError("unexpected layout in the release")
        for m in members:
            target = (folder / m.name).resolve()
            if not (m.isfile() or m.isdir()) or m.name.startswith("/") or ".." in m.name.split("/") \
                    or (target != folder and folder not in target.parents):
                raise ReleaseError("unsafe entry in the release: " + m.name)
        for m in members:
            target = folder / m.name
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tar.extractfile(m)
            target.write_bytes(src.read() if src else b"")
            os.chmod(target, 0o755 if m.mode & 0o111 else 0o644)
    return folder / next(iter(roots))
