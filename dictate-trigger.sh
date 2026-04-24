#!/bin/bash
# dictate-trigger.sh — Stateless hotkey script for voxd
# Called by i3/sway keybindings with an optional argument.
#
# Usage:
#   dictate-trigger.sh           # defaults to CPU dictation
#   dictate-trigger.sh cpu       # explicit CPU
#   dictate-trigger.sh cuda      # GPU-boosted (CUDA)
#   dictate-trigger.sh cancel    # interrupt current dictation

SOCKET="/tmp/dictation.sock"
ARG="${1:-cpu}"

if [ "$ARG" = "cancel" ]; then
    echo "cancel" | socat - UNIX-CONNECT:"$SOCKET" 2>/dev/null
    if [ $? -ne 0 ]; then
        dunstify -u normal -t 2000 -r 9731 "Dictation" "No daemon running to cancel."
    fi
else
    echo "dictate $ARG" | socat - UNIX-CONNECT:"$SOCKET" 2>/dev/null
    if [ $? -ne 0 ]; then
        dunstify -u normal -t 3000 -r 9731 "Dictation" "Daemon not running. Start with: dictation-daemon.py"
    fi
fi
