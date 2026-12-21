# Releasing

Boards update from GitHub releases, so a release is how a change reaches everyone's Pi and
computers.

1. Put the version in `VERSION` (such as `0.8.0`), and add a `## 0.8.0` section at the top of
   `CHANGELOG.md`: a few short lines about what changes for people. The board shows the first
   five when it offers the update.
2. Commit, and push to `main`. Wait for CI to pass.
3. Tag and push the tag:

   ```bash
   git tag v0.8.0 && git push origin v0.8.0
   ```

The Release workflow checks the tag matches `VERSION`, runs the tests, builds
`claude-board-0.8.0.tar.gz` with `git archive` (without tests, CI files and screenshots), writes
its `SHA256SUMS`, and publishes the release with the changelog section as its notes.

Within 12 hours each board shows **Update available** (or straight away with **Check now** in
Settings, Check). Once a board is updated, its computers follow on their next upload.

## How updates work

- **Board:** `server.py` asks the GitHub API for the latest release. When you tap **Update now**
  it downloads the tarball and `SHA256SUMS` from GitHub over HTTPS, checks the checksum, unpacks
  it (refusing links and anything outside its folder), and starts the release's own
  `pi/bin/claude-board-update.sh`. That copies the current version aside, runs the new
  `pi/install.sh` (settings, paired computers and data are kept), and waits for the board to
  answer as the new version. If it doesn't within a minute, it puts the old files back. The page
  reloads itself when the version changes.
- **Computers:** the board's answer to each upload carries its version. When it's newer,
  `collect.py` calls `update.py`, which downloads that version's release from GitHub (not from
  the board), checks it the same way, and runs its `mac/install.sh --update`: new files, same
  pairing. Computers only ever move forward, and try a version at most every 6 hours. To stop a
  computer updating itself, add `"auto_update": false` to `~/.claude-board/config.json`.
- **Trust:** updates come only from this repository's releases, over HTTPS, and must match the
  checksum published with them. That's the same trust as `git pull` from this repository. Only
  the Pi's own screen can start a board update.

To test against a fork, set `CLAUDE_BOARD_REPO=owner/name` in the environment of the board's
server.
