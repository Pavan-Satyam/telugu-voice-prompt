#!/bin/zsh
# Stop Telugu Voice Prompt (and the local language model it started).
cd "$(dirname "$0")"
[ -f logs/app.pid ] && kill "$(cat logs/app.pid)" 2>/dev/null && echo "stopped" || echo "not running"
rm -f logs/app.pid
