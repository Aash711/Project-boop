# The whole guide

[← Back to the overview](README.md)

What we built, how it works and how to build it yourself. Swap in your own names, dates and addresses as you go. Anything in `<angle brackets>` is yours to fill in.

1. [How it fits together](#1-how-it-fits-together)
2. [What to buy](#2-what-to-buy)
3. [Set up the Pi](#3-set-up-the-pi)
4. [Install the wall](#4-install-the-wall)
5. [Add your birthdays and anniversaries](#5-add-your-birthdays-and-anniversaries)
6. [Connect the Pixoo and extras](#6-connect-the-pixoo-and-extras)
7. [Bring in your guests](#7-bring-in-your-guests)
8. [Add it to Google Home](#8-add-it-to-google-home)
9. [Keep it safe](#9-keep-it-safe)
10. [Back up and update](#10-back-up-and-update)
11. [Fix problems](#11-fix-problems)
12. [How we built it](#12-how-we-built-it)
13. [What isn't tested yet](#13-what-isnt-tested-yet)

## 1. How it fits together

```mermaid
flowchart LR
    phones["Phones<br/>host and guests"] --> wall
    hub["Google Home hub"] <--> addon
    net["Spotify, weather,<br/>scores, planes, trains"] --> wall
    subgraph pi["Raspberry Pi Zero W"]
        addon["Google Home add-on"] <--> wall["board.py<br/>draws the wall"]
    end
    wall --> pixoo["Pixoo 64"]
```

- **The Pi does the thinking.** `board.py` picks what to show, draws it as 30 small pictures, and sends them to the Pixoo over Wi-Fi. The newer Pixoo 64 II is slower, so it gets the best three or four.
- **The Pixoo is only the screen.** It plays what it gets as a loop.
- **Phones use web pages from the Pi.** There's no app to install.
- **It stays at home.** The Pi goes out to fetch weather, music and scores, but nothing from the internet needs to come in.

**How it picks what to show.** Every second it checks what matters most, roughly in this order: turned off or asleep, time to leave, the focus timer, something a guest sent, a live match, the morning routine, a new song, a plane overhead. Otherwise it draws from a shuffled mix, so nothing repeats back to back. [How it works](docs/HOW-IT-WORKS.md) has the details, with diagrams.

**New Year's Eve.** The wall stays up past its bedtime. It counts down from a quarter to twelve, sets off fireworks at midnight and goes dark at half past. Good night still sends it to bed at once.

## 2. What to buy

| Part | Notes |
|---|---|
| Raspberry Pi Zero W | Slow but enough. A Zero 2 W is faster. |
| microSD card | 8 GB or more |
| Micro-USB power supply | 5 V, 2.5 A |
| Divoom Pixoo 64 | The 64×64 screen. The wall supports the first model and the newer Pixoo 64 II. |
| Google speaker or display | Optional, for Google Home |

You also need a computer with an SD card reader, and 2.4 GHz Wi-Fi. The Zero W can't use 5 GHz.

## 3. Set up the Pi

1. Install [Raspberry Pi Imager](https://www.raspberrypi.com/software/) on your computer.
2. Choose your Pi model, then **Raspberry Pi OS Lite (32-bit)** under "Raspberry Pi OS (other)". The 64-bit one won't start on a Zero W.
3. In the settings, choose a username and a **long, unique password**, enter your Wi-Fi, and turn on SSH.
4. Write the card, put it in the Pi and plug it in. The first start takes several minutes.
5. Find the Pi's address in your router's device list. In your router's settings, reserve that address so it never changes.
6. Log in from Terminal:
   ```bash
   ssh <user>@<pi address>
   ```

## 4. Install the wall

1. On the Pi, install the drawing library:
   ```bash
   sudo apt update && sudo apt install -y python3-pil
   ```
2. On your computer, from the `wall` folder, copy the program over:
   ```bash
   scp board.py <user>@<pi address>:
   ```
3. On the Pi, run setup. Press Return to skip anything you don't have yet. It shows your **host PIN** at the end, so write it down.
   ```bash
   python3 ~/board.py setup
   ```
4. Make it start by itself:
   ```bash
   python3 ~/board.py service | sudo tee /etc/systemd/system/matrix-board.service
   ```
   ```bash
   sudo systemctl enable --now matrix-board
   ```
5. Open `http://<pi address>:8080` on your phone and enter the PIN. You'll see a live preview, even without a Pixoo.

   <img src="docs/images/page-host.png" width="260" alt="The host page with a live preview of the wall">

## 5. Add your birthdays and anniversaries

**For special days with their own scene,** use the private file:

1. In the `wall` folder, copy `personal.example.json` and name the copy `personal.json`.
2. Change the names and dates to yours, and delete any you don't want.
3. Copy it to the Pi and restart the wall:
   ```bash
   scp personal.json <user>@<pi address>:
   ```
   ```bash
   ssh -t <user>@<pi address> "sudo systemctl restart matrix-board"
   ```

[wall/README.md](wall/README.md) explains every setting.

**For friends' birthdays and countdowns,** use the host page. No file needed.

| ![A birthday cake](docs/images/birthday.gif) | ![Days until a trip](docs/images/countdown.gif) | ![The living house](docs/images/house.gif) |
|:---:|:---:|:---:|
| A family birthday | A countdown | Who's home |

**Who's home (optional).** Each person opens the host page on their own phone and taps **This is my phone** under **Setup**, then **People**. The living house then shows who is in. The Pi only checks if that phone is on the Wi-Fi, once a minute, and keeps no history. Someone shows as out after about 20 minutes. Ask everyone first: guests can see the wall too.

## 6. Connect the Pixoo and extras

Connect the Pixoo to your Wi-Fi with the Divoom app first. Then stop the wall, run setup, and start it again:

```bash
sudo systemctl stop matrix-board
```
```bash
python3 ~/board.py setup
```
```bash
sudo systemctl start matrix-board
```

Setup asks for these. All are optional:

| It asks for | You get | Where to get it |
|---|---|---|
| Spotify Client ID | Album art | [developer.spotify.com](https://developer.spotify.com/dashboard). Set the redirect address to `http://127.0.0.1:8080/callback`. |
| GIPHY key | A collection of 150 GIFs that fills itself, with 20 new ones each night | [developers.giphy.com](https://developers.giphy.com/) |
| 511 key | Caltrain times | [511.org](https://511.org/open-data/token) |
| Wi-Fi name and password | A QR code that joins your Wi-Fi | Your router. A guest network is safer, if its guests can still open the Pi's page. |
| Latitude and longitude | Local weather and planes overhead | Any map app |

Weather, planes and scores need no key.

**If the Divoom app gets stuck while adding the Pixoo**
- **At 60%:** it can't join your Wi-Fi. It needs 2.4 GHz, and a name and password with only letters and numbers. If you give 2.4 GHz its own name, teach the Pi the new network *before* you change the router.
- **At 80%:** it's on your Wi-Fi but can't reach Divoom. Restart it, and check that your router hasn't blocked it. Leave the firewall on.

**The newer model is slower.** It takes about 1.5 seconds to receive each picture, and shows an hourglass until they have all arrived. It also has a weak spot: **a single picture sent on top of a moving loop makes it restart**, 5 times out of 5 in our tests. A loop on top of a loop went well every time. So the wall never sends it a single picture. Every scene goes up as one loop of three or four pictures, and a still is a loop of the same picture three times. **Moving scenes** on the host page is off to begin with. **Smoother motion**, below it, plays four close pictures quickly instead of four far apart. After each scene the Pixoo gets a rest of 12 seconds. The wall also says hello every ten seconds, and a number in the Pixoo's answer shows whether it restarted since the last one.

## 7. Bring in your guests

| ![A printable QR card](docs/images/page-card.png) | ![The guest page](docs/images/page-guest.png) | ![A message on the wall](docs/images/message.gif) |
|:---:|:---:|:---:|
| They scan a card | They send something | It's on the wall |

1. Guests join your Wi-Fi. The wall can show a code for that.
2. They scan the guest code, from the wall or a card printed from `http://<pi address>:8080/qr`.
3. They can send a message or drawing, vote, play the mini game or throw emoji.
4. Messages and pictures wait on the host page until you say yes. You can switch that off, or switch guests off completely.

## 8. Add it to Google Home

Follow [google-home/README.md](google-home/README.md). You get on, off, brightness, bedtime, a few categories and your own named photos, by tap or by voice.

Start with "Hey Google":

| Say | What happens |
|---|---|
| "turn on **Party wall**" | The wall comes on |
| "turn off **Party wall**" | Dark, until you turn it on again |
| "set **Party wall** to 50%" | Changes the brightness |
| "turn on **Wall bedtime**" | Good night. Dark until the next morning. |
| "turn off **Wall bedtime**" | Wakes it up again |
| "turn on **Wall fun**" | Random scenes, the living house, trippy art, fun facts and the mini game |
| "turn on **Wall sports**" | Football, cricket, Formula 1 and tennis. If nothing is on, it says so and goes back to the usual mix. |
| "turn on **Wall travel**" | Planes overhead, trains, your flight and the two cities |
| "turn on **Wall guests**" | The guest page's QR code. It takes turns with the Wi-Fi code if you saved your Wi-Fi in setup. |
| "turn on **Mia and Leo**" | A photo you named, for half an hour |

Turn a category or a photo off, and the wall goes back to its usual mix.

**Name a photo:** on the host page, open **Photos**, tap the picture and type a name. It becomes a switch in Google Home. Up to ten photos can have one.

**Choose your switches:** on the host page, open **Setup**, then **Google Home**. You can also tick photos, the living house, next scene, and each QR code on its own. Untick what you don't use, and it goes away.

**Want to say "show" instead of "turn on"?** In the Google Home app, make an automation that starts when you say "show Mia and Leo" and turns on that switch.

If you rename something in the Google Home app, say your own name for it.

**If it says "IPv6 is switched off",** run this on the Pi, then run the installer again. Google Home needs IPv6, and some Pi setups leave it off.

```bash
C=$(nmcli -g GENERAL.CONNECTION device show wlan0); sudo nmcli connection modify "$C" ipv6.method auto && sudo nmcli device reapply wlan0
```

Then limit remote login to your home network's usual addresses, in case your router lets IPv6 in from outside:

```bash
echo "AddressFamily inet" | sudo tee /etc/ssh/sshd_config.d/10-home-only.conf && sudo sshd -t && sudo systemctl restart ssh
```

## 9. Keep it safe

**What's built in**
- The host page needs a 6-digit PIN. Five wrong tries block that phone, for longer each time. All unknown phones together get 20 wrong tries every ten minutes.
- Guests can't reach settings, stored photos, backups or passwords.
- The wall ignores requests that arrive under another website's name.
- Passwords and keys stay in one file that only your user on the Pi can read. They're never in a backup.
- The wall never reads your email.

**What you should do**
- Don't forward any router ports to the Pi.
- Keep your router's firewall on for both IPv4 and IPv6, and its remote management off.
- Turn on 2-Step Verification for your Google account.
- Never share your PIN, `personal.json`, `config.json`, backups or the Google Home pairing code.

**Good to know**
- Anyone on your Wi-Fi can see what's on the wall right now, including photos and the Wi-Fi code while they're showing.
- The pages use plain `http`, so someone skilled on your Wi-Fi could capture the PIN.

## 10. Back up and update

- **Back up** from the host page, under **Setup**, then **Backup**. You get one file with your photos and settings. PIN, passwords, keys, `personal.json` and the Google Home pairing aren't in it.
- **Restore** on the same page.
- **Update** by copying the new `board.py` over and restarting:
  ```bash
  scp board.py <user>@<pi address>:
  ```
  ```bash
  ssh -t <user>@<pi address> "sudo systemctl restart matrix-board"
  ```

## 11. Fix problems

| Problem | Try this |
|---|---|
| The Pixoo restarts or shows its own clock | Use the power adapter it came with. Look at **Setup**, then **Pixoo health** on the host page. After a restart, the wall gives it more rest for two hours. `journalctl -u matrix-board` says what was showing each time. The same lines are in `wall-log.csv` next to `board.py`, which **Download the log (CSV)** fetches. |
| Can't log in to the Pi | Give the first start 5 to 10 minutes. Check that the Wi-Fi is 2.4 GHz. If the password fails, write the card again. |
| `scp` says "No such file" | Go to the folder with the files first. Downloads can also get renamed, like `board (1).py`. |
| The page won't load | `sudo systemctl status matrix-board`, then `journalctl -u matrix-board -n 20 --no-pager` |
| "Too many wrong PINs" | Wait the time it says. Running setup on the Pi shows your PIN again. |
| The Pixoo stays dark | Check that it is on the same Wi-Fi and has 2.4 GHz. The wall looks for its new address by itself after a few tries. If that fails, run setup again. |
| Google Home says offline | Wait two minutes after a restart, then check `journalctl -u party-wall-home -n 20 --no-pager` |
| Special days don't show | Check `personal.json` is next to `board.py`, and look for "could not be read" in the wall's messages |

## 12. How we built it

This was built in conversation with Claude Code: ideas and choices from us, code and tests from Claude.

1. **A spare Pi Zero W.** We got it onto Wi-Fi and looked at what it could do. A small wall screen won.
2. **Choosing the screen.** The Pixoo 64 can be controlled over Wi-Fi without soldering.
3. **A preview first.** The screen hadn't arrived, so every scene was drawn and judged on a web page.
4. **Music, planes and guests.** Album art, flights overhead, then a guest page with host approval.
5. **Personality.** Around 50 scenes, a living house, festivals and special days.
6. **Being useful.** Weather, trash day, packages, trains, leave-on-time alerts and a focus timer.
7. **Party games.** Polls, two truths and a lie, a shared drawing, emoji storms and a spinning wheel.
8. **Easy ways in.** QR codes instead of typing addresses, then Google Home.
9. **A security check.** We attacked our own wall and fixed what we found.

**What we learned**
- **Test the guess.** We first thought the Pi Zero W was too old for Google Home. Running the software on an emulated copy of its chip showed it could work, and it did.
- **Attack your own project.** The PIN had a delay after wrong guesses, but an attacker could just not wait for it. A 4-digit test PIN fell in 3 seconds. Now wrong guesses block the phone itself.
- **Slow is fine if you plan for it.** The Pi draws a loop once and reuses it, and only sends the screen something when it changes.
- **Chance hides bugs.** A test that failed 1 time in 500 turned out to be a real mistake that showed the same scene twice.
- **Keep private things out of the code from day one.** Names and dates began inside the program. Moving them to their own file made it safe to share.

## 13. What isn't tested yet

- **The newer Pixoo 64 II over a long time.** The cause of its restarts is found and avoided, and tests of ten minutes went well. A whole evening still has to prove it.
- **Real Caltrain times.** They need a 511 key.
- **A room full of guests.** Tested with pretend phones only.

Tested for real: the wall and its pages on a Pi Zero W, and pairing and control with Google Home.
