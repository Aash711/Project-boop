#!/bin/bash
# Starts a pretend wall, the add-on and a stand-in for Google's hub, then presses every button. Takes about a minute.
# Run "npm install" in the google-home folder first. Add --no-ipv6 on a computer without IPv6.
cd "$(dirname "$0")"
T=$(mktemp -d); trap 'kill $(jobs -p) 2>/dev/null; wait 2>/dev/null; rm -rf "$T"' EXIT
[ "$1" = --no-ipv6 ] && export NODE_OPTIONS="--require \"$PWD/no-ipv6.cjs\""
python3 wall.py "$T" & sleep 4
WALL_PORT=8099 WALL_CONFIG="$T/config.json" WALL_HOME="$T" NODE_NO_WARNINGS=1 node ../google-home.mjs &
for _ in $(seq 60); do [ -s "$T/google-home/code.txt" ] && break; sleep .5; done
[ -s "$T/google-home/code.txt" ] || { echo "The add-on did not start"; exit 1; }
WALL_PHOTOS="$T/photos" timeout 150 node hub.test.mjs "$(tail -1 "$T/google-home/code.txt" | tr -dc 0-9)" "$T/hub"
