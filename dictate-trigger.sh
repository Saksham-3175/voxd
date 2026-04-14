#!/bin/bash
# Trigger dictation — called by i3/sway hotkey
# Sends command to the running daemon via unix socket

SOCKET="/tmp/dictation.sock"

echo "dictate" | socat - UNIX-CONNECT:$SOCKET 2>/dev/null

if [ $? -ne 0 ]; then
    dunstify -u normal -t 3000 "Dictation" "Daemon not running. Start with: dictation-daemon.py"
fi
