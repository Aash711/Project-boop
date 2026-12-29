#!/bin/bash
# Puts the party wall in Google Home.
#   bash google-home.sh          set it up, or update it
#   bash google-home.sh code     show the pairing code again
#   bash google-home.sh remove   take it off this Pi
set -euo pipefail
DIR="$HOME/google-home"
UNIT=party-wall-home
NODE=v22.24.0
HERE="$(cd "$(dirname "$0")" && pwd)"
stop() { echo; echo "STOPPED: $1"; exit 1; }

show_code() {
    if [ -s "$DIR/code.txt" ]; then
        echo; cat "$DIR/code.txt"; echo
        echo "In the Google Home app: Devices, Add, Matter-enabled device, then scan the square."
    elif systemctl is-active --quiet $UNIT; then
        echo "No code is waiting. Either it is still starting (try again in a minute), or it is already in Google Home."
    else
        echo "It is not running. To see why:  journalctl -u $UNIT -n 20 --no-pager"
    fi
}

case "${1:-}" in
code) show_code; exit ;;
remove)
    sudo systemctl disable --now $UNIT 2>/dev/null || true
    sudo rm -f /etc/systemd/system/$UNIT.service
    sudo systemctl daemon-reload
    rm -rf "$DIR"
    echo "Removed. The wall itself is untouched. If Party wall is still in the Google Home app, remove it there too."
    exit ;;
"") ;;
*) stop "I only know:  code  and  remove" ;;
esac

[ "$(id -u)" != 0 ] || stop "Run this without sudo. It asks for your password when it needs to."
[ -f "$HERE/google-home.mjs" ] || stop "google-home.mjs should be next to this file. Copy it over too."
[ -f "$HOME/config.json" ] || stop "The wall is not set up yet. Do that first."
said=$(curl -s -m 20 -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/power || true)
case "$said" in
403) ;;
404) stop "The wall needs the newest board.py first. Copy it over and restart the wall." ;;
*) stop "The wall is not answering. Start it with:  sudo systemctl start matrix-board" ;;
esac
grep -q '^fe80.* wlan0$' /proc/net/if_inet6 2>/dev/null || stop "IPv6 is switched off on this Pi, and Google Home needs it."

case "$(uname -m)-$(getconf LONG_BIT)" in
armv6l-32) kind=armv6l; site=https://unofficial-builds.nodejs.org/download/release; sum=4d376418de29b9897f231957cbdcf86ac0ae9e59d53bd365dcab5d011e742402 ;;
aarch64-64) kind=arm64; site=https://nodejs.org/dist; sum=2c80687029b236cb3db838be270e061391b6cee0bf32ac9aa303a3f15c405152 ;;
*-32) kind=armv7l; site=https://nodejs.org/dist; sum=94948a384274ed827f2c4cdb0e1c0a903fea0dd115d3b26b7118d40df06c6eb7 ;;
*) stop "I do not know this kind of computer: $(uname -m)" ;;
esac

mkdir -p "$DIR"
if [ "$(cat "$DIR/node.version" 2>/dev/null || true)" != "$NODE-$kind" ]; then
    [ "$(df -Pm "$DIR" | awk 'NR==2 {print $4}')" -gt 400 ] || stop "The SD card needs 400 MB free."
    echo "1 of 3: Downloading Node.js (about 27 MB)..."
    name="node-$NODE-linux-$kind"
    curl -fL --retry 3 --progress-bar -o "$DIR/node.tar.xz" "$site/$NODE/$name.tar.xz" || stop "The download failed. Check the Wi-Fi and run this again."
    echo "$sum  $DIR/node.tar.xz" | sha256sum -c --quiet || { rm -f "$DIR/node.tar.xz"; stop "The download is damaged. Run this again."; }
    echo "2 of 3: Unpacking. This takes a few minutes on a Pi Zero..."
    # Only the program itself is needed, not the tools around it.
    tar -xJf "$DIR/node.tar.xz" -C "$DIR" --strip-components=2 "$name/bin/node"
    rm -f "$DIR/node.tar.xz"
    echo "$NODE-$kind" > "$DIR/node.version"
fi
"$DIR/node" -e 0 2>/dev/null || {
    echo "Adding one small library Node.js needs..."
    sudo apt-get install -y -qq libatomic1 >/dev/null || true
    "$DIR/node" -e 0 || { rm -f "$DIR/node.version"; stop "Node.js does not run on this Pi. Send me the lines above."; }
}
cp "$HERE/google-home.mjs" "$DIR/google-home.mjs"

echo "3 of 3: Starting it (your password may be needed)..."
sudo tee /etc/systemd/system/$UNIT.service >/dev/null <<UNITFILE
[Unit]
Description=Party wall in Google Home
Wants=network-online.target
After=network-online.target matrix-board.service

[Service]
User=$(id -un)
Environment=NODE_NO_WARNINGS=1 NODE_COMPILE_CACHE=$DIR/cache
ExecStart=$DIR/node --max-old-space-size=112 --max-semi-space-size=1 --v8-pool-size=1 $DIR/google-home.mjs
Restart=always
RestartSec=30
# The wall always comes first.
Nice=10
OOMScoreAdjust=800
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
UNITFILE
sudo systemctl daemon-reload
sudo systemctl enable --quiet $UNIT
begun=$(date +%s)
sudo systemctl restart $UNIT
echo "Waiting for it to wake up. The first time can take a few minutes."
for _ in $(seq 100); do
    sleep 3; printf .
    if journalctl -u $UNIT --since "@$begun" -o cat --no-pager 2>/dev/null | grep -q '^ready after'; then echo; show_code; exit; fi
done
echo; stop "It did not start in 5 minutes. To see why:  journalctl -u $UNIT -n 20 --no-pager"
