#!/bin/bash
# Keeps the Claude board server (127.0.0.1:8080) running.
cd "$HOME/claude-status" || exit 1
while true; do
    /usr/bin/python3 server.py
    echo "[board] server exited, restarting in 3s..."
    sleep 3
done
