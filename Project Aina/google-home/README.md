# The Google Home add-on

This makes the wall show up in the Google Home app. It uses Matter, the shared smart home standard, so it talks to your Google speaker or display directly over your home Wi-Fi.

| ![Good night](../docs/images/goodnight.gif) | ![The living house](../docs/images/house-party.gif) |
|:---:|:---:|
| "Turn on Wall bedtime" | "Turn on Wall fun" |

| In Google Home | What it does |
|---|---|
| **Party wall** | On, off and brightness, like a light |
| **Wall bedtime** | Dark until the next morning |
| **Wall fun**, **Wall sports**, **Wall travel** | Scenes of one kind, taking turns |
| **Wall guests** | The QR codes for your guests |
| **Your named photos** | That photo, for half an hour |

## What you can say

Start with "Hey Google":

| Say | What happens |
|---|---|
| "turn on **Party wall**" | The wall comes on |
| "turn off **Party wall**" | Dark, until you turn it on again |
| "set **Party wall** to 50%" | Changes the brightness |
| "turn on **Wall bedtime**" | Good night. Dark until the next morning. |
| "turn off **Wall bedtime**" | Wakes it up again |
| "turn on **Wall fun**" | Random scenes, the living house, trippy art, fun facts and the mini game |
| "turn on **Wall sports**" | Football, cricket, Formula 1, tennis and your own F1 game. If nothing is on, it says so and goes back to the usual mix. |
| "turn on **Wall travel**" | Planes overhead, trains, your flight and the two cities |
| "turn on **Wall guests**" | The guest page's QR code. It takes turns with the Wi-Fi code if you saved your Wi-Fi in setup. |
| "turn on **Mia and Leo**" | A photo you named, for half an hour |

Turn a category or a photo off, and the wall goes back to its usual mix.

**Name a photo:** on the host page, open **Photos**, tap the picture and type a name. It becomes a switch in Google Home. Up to ten photos can have one.

**Choose your switches:** on the host page, open **Setup**, then **Google Home**. You can also tick photos, the living house, next scene, and each QR code on its own. Untick what you don't use, and it goes away.

**Want to say "show" instead of "turn on"?** In the Google Home app, make an automation that starts when you say "show Mia and Leo" and turns on that switch.

If you rename something in the Google Home app, say your own name for it.

## Install

You need a Google speaker or display that works as a [Matter hub](https://support.google.com/googlehome/answer/12391458), and a wall that's already running.

1. Copy both files to the Pi:
   ```bash
   scp google-home.sh google-home.mjs <user>@<pi address>:
   ```
2. Run the installer. It can take 5 to 10 minutes on a Pi Zero:
   ```bash
   ssh -t <user>@<pi address> "bash google-home.sh"
   ```
3. In the Google Home app, tap **Devices**, **Add**, **Matter-enabled device**, and scan the square it shows.
4. Accept the "uncertified device" warning. It's normal for something home-made.

**Keep the pairing code private.** Don't put it in a screenshot or an issue.

| Command, on the Pi | What it does |
|---|---|
| `bash google-home.sh code` | Shows the pairing code again, if it isn't paired yet |
| `bash google-home.sh remove` | Takes the add-on off. The wall stays. |
| `journalctl -u party-wall-home -n 20 --no-pager` | Shows its latest messages |

## How it works

`wall.js` asks the wall which switches there should be and makes one for each. It checks every 5 seconds and tells Google what changed. When you press something in Google Home, it tells the wall right away. It reads the PIN from the wall's own settings on the same Pi, so you never type it in.

- **Why it's packed into one file:** a Pi Zero is slow at installing lots of small pieces.
- **Why it downloads its own Node.js:** the usual one no longer supports the first Pi Zero, but [volunteers build one that does](https://github.com/nodejs/unofficial-builds). The installer checks the download before using it.
- **Why it's separate from the wall:** if it crashes or the Pi runs low on memory, the wall keeps going.

## Change it

```bash
npm install
./build.sh
./test/run.sh
```

`test/run.sh` starts a pretend wall and a stand-in for Google's hub, pairs them and presses every button. Add `--no-ipv6` if your computer has no IPv6.
