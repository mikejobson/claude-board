#!/bin/bash
# Install Claude Board on your Mac and your Raspberry Pi with one command, run on the Mac:
#
#   ./install.sh pi@your-pi.local
#
# The Pi needs Raspberry Pi OS with the desktop, and ssh turned on. See docs/setup.md.
exec "$(cd "$(dirname "$0")" && pwd)/mac/install.sh" "$@"
