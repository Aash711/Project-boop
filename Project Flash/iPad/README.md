# Pit Wall on an iPad

[← Overview](../README.md) · [Mac version](../Mac/README.md)

Everything runs on the iPad. No computer is needed. Keep Pit Wall on the screen while you race, because iPadOS pauses it when it's hidden. To ask open questions hands-free, use the [Mac version](../Mac/README.md).

1. [Put it on the iPad](#1-put-it-on-the-ipad)
2. [Try the demo race](#2-try-the-demo-race)
3. [Connect the game](#3-connect-the-game)
4. [Your first laps](#4-your-first-laps)
5. [Give it a better voice](#5-give-it-a-better-voice)
6. [Talk to it with Siri](#6-talk-to-it-with-siri)
7. [Use your wheel or controller](#7-use-your-wheel-or-controller)
8. [Update it and keep your laps](#8-update-it-and-keep-your-laps)
9. [Fix problems](#9-fix-problems)
10. [What isn't tested yet](#10-what-isnt-tested-yet)

## 1. Put it on the iPad

1. Install **a-Shell** from the App Store and open it.
2. Type this line and press return. It downloads the app.
   ```bash
   curl -L -o pitwall.py "https://raw.githubusercontent.com/Aash711/Project-boop/main/Project%20Flash/pitwall.py"
   ```
3. Start it. This is the only line you need from now on.
   ```bash
   python pitwall.py
   ```
4. Allow local network access if the iPad asks.
5. The dashboard opens by itself, full screen. Tap **Start the radio** to turn on the voice.

In the iPad's settings, set **Display & Brightness > Auto-Lock** to **Never** while you race.

**No download?** Copy the whole of [pitwall.py](../pitwall.py) on GitHub, then type `pbpaste > pitwall.py` in a-Shell.

## 2. Try the demo race

Open **Setup** and tap **Start demo race**. You join a made-up race on lap 5, with made-up mistakes, so every screen has something to show. Your own laps are kept apart and aren't touched.

## 3. Connect the game

In F1 25, open **Settings > Telemetry Settings** and enter these. Pit Wall's **Setup** page shows your iPad's address.

| Setting | Value |
|---|---|
| UDP Telemetry | On |
| UDP Broadcast Mode | Off |
| UDP IP Address | Your iPad's address |
| UDP Port | 20777 |
| UDP Send Rate | 60 Hz. Use 30 Hz if the picture stutters. |
| UDP Format | 2026. Format 2025 also works. |

Go out on track. The bar at the top turns green when data arrives. Menus and pauses may send nothing, so the bar can say "Signal lost" there.

![The Setup page](../docs/images/setup.png)

## 4. Your first laps

1. Drive **two clean laps**. Comparison needs at least two.
2. Look at the red card on the **Live** page. It names the corner to work on.
3. Between runs, open **Debrief**. Tap a corner to see its graphs, and read the training plan underneath.

A lap isn't used for comparison if it:

- was invalid or went through the pits
- was the first lap of a race, or finished behind a safety car
- was more than 7% slower than your best

**Time Trial or practice gives the cleanest comparison**, because fuel, tyres and traffic all change lap time.

### The five pages

| Page | For |
|---|---|
| Live | The race as it happens |
| Coach | Strategy, your progress, how to take each corner, and patterns in your driving |
| Debrief | One lap in detail, against another |
| History | Every session you've driven. Tap **Analyse** to open an old lap in Debrief. |
| Setup | Settings |

### How much it talks

| Setting | What you hear |
|---|---|
| Full coaching | Everything, including a reminder before your weakest corner |
| Race calls | Lap times, gaps, tyres and strategy. No corner coaching. |
| Essential only | Silence, apart from a safety car, a red flag, rain starting, serious damage, worn-out tyres or your pit stop. It still answers questions. Saying "shut up" does the same. |

**Chase my best** compares you with yourself. **Chase the fastest rival** uses the quickest clean lap by another car in this session, once there is one.

## 5. Give it a better voice

Web pages can't use the natural voices you download to an iPad, so Pit Wall asks iPadOS for them directly.

1. In the iPad's settings, go to **Accessibility > Read & Speak > Voices > English**. Older versions call it **Spoken Content**.
2. Download a voice marked **Premium** or **Enhanced**.
3. In Pit Wall, open **Setup** and tap **Find natural voices**.
4. Tap a voice to hear it. Your choice is remembered.

If this ever closes a-Shell, start Pit Wall again. It notices, and goes back to the page's own voice.

## 6. Talk to it with Siri

**While driving, use a [wheel button](#7-use-your-wheel-or-controller) instead.** It's quicker and noise can't confuse it. Siri is for questions the buttons don't cover.

a-Shell isn't allowed to use the microphone, so Siri does the listening. Build this once in the **Shortcuts** app:

1. Tap **+** and name the shortcut **Race Engineer**.
2. Add **Dictate Text**.
3. Add **URL Encode**. It should use the dictated text.
4. Add **Get Contents of URL**. Clear the field, type the address below as plain text, then add the **URL Encoded Text** variable right after the `=`.
   ```
   http://127.0.0.1:8080/talk?text=
   ```

Open Pit Wall and tap **Start the radio**. Say "Hey Siri, **run** Race Engineer", wait for the microphone, then ask one question. Pit Wall speaks the answer once Siri has closed.

- **The name matters.** "Race radio" started Apple Music, and "Pit Wall" was heard as "Pitbull".
- **Don't make it restart itself.** We tried keeping the conversation open that way, and Siri kept stopping with "Something went wrong".
- **Background sound counts as talking.** Keep the game's volume down, or use headphones with a microphone.

[What you can say](../docs/ENGINEER.md)

## 7. Use your wheel or controller

In F1 25, go to **Settings > Controls, Vibration & Force Feedback**, choose your wheel or controller, then **Edit Mapping**. Scroll to the UDP Actions and give each one you want a spare button.

| Button | Does |
|---|---|
| UDP Action 1 | **Your engineer.** Press for where you're losing time. Press again for why, and again for the next corner. |
| UDP Action 2 | Gaps |
| UDP Action 3 | Tyres |
| UDP Action 4 | Strategy |
| UDP Action 5 | Say again |
| UDP Action 6 | Switch between quiet and coaching |

Pressing while it's talking moves on at once. After 30 seconds without a press, button 1 starts from the top again.

### Ask your own question with the button

Your iPhone can be the microphone. It waits beside your wheel, and button 1 opens it.

1. Start Pit Wall on the iPad. Its **Setup** page shows an address ending in `:8081`.
2. Open that address in Safari on the iPhone, on the same Wi-Fi. It has the two addresses you need, with copy buttons.
3. In **Shortcuts** on the iPhone, make a shortcut called **Team Radio**:

   | Step | Setting |
   |---|---|
   | Repeat | 500 times. The next four steps go inside it. |
   | Get Contents of URL | The address ending in `/wait` |
   | Dictate Text | |
   | URL Encode | Dictated Text |
   | Get Contents of URL | The address ending in `/talk?text=`, then the **URL Encoded Text** variable |

4. Run it before you race and leave it open. Set the iPhone's **Auto-Lock** to **Never** while you drive.

Press button 1, ask, and the iPad answers. While the microphone is open, ordinary calls wait.

- **If you say nothing**, the engineer answers "Where am I losing time?" after 15 seconds. The shortcut may stop, so run it again when you can.
- **If the phone isn't waiting**, button 1 works as described above.
- **If the iPad's address changes**, update both addresses. Reserving the iPad's address in your router avoids this.

## 8. Update it and keep your laps

1. Swipe a-Shell closed and open it again.
2. Run the `curl` line from [step 1](#1-put-it-on-the-ipad), then `python pitwall.py`.

Your laps and settings are in the `pitwall_data` folder beside the app, and updating leaves them alone. Every full lap is kept in its `archive` folder, and laps from older versions are copied in the first time you start. To make a backup, open the **Files** app, find **a-Shell** and copy the `pitwall_data` folder somewhere else. Deleting a-Shell deletes it.

## 9. Fix problems

| What you see | What to do |
|---|---|
| **The dashboard doesn't open** | Press return in a-Shell. If that fails, put Safari beside a-Shell and open `http://localhost:8080`. |
| **Waiting for the game** | Check that telemetry is on and the address matches Setup. The iPad and console must share a network. Then get out on track. |
| **Signal lost** | You may be in a menu. If you're driving, check that the iPad's address hasn't changed. |
| **It stops when I switch apps** | iPadOS pauses a-Shell when it's hidden. Keep it on the screen. |
| **Format is not supported** | Set UDP Format to 2026. |
| **Could not start** | Another copy is running. Swipe a-Shell closed and open it again. |
| **Command not found** | Type one line at a time. a-Shell may not understand `;` between commands. |
| **Siri plays music or searches the web** | Name the shortcut **Race Engineer** and say "run" before it. |
| **"Couldn't convert from Rich Text to URL"** | The address field holds only a variable. Delete that step and add it again, with the address typed as plain text before the variable. |
| **"Session activation failed"** | The **Speak Text** step couldn't use the speaker. Delete it. Pit Wall speaks the answer itself. |
| **Siri says "Something went wrong"** | Remove any second **Dictate Text** and any **Run Shortcut** step, and use version 1.3 or later. |
| **No voice** | Tap **Start the radio**, check the volume, then try **Radio check** in Setup. |
| **"Some packets look different"** | The game's data may have changed in an update. Tap **Show report** in Setup and keep the text. It shows which packets to look at. |

**Why not a normal app?** The first version was made for Apple's Swift Playground. Version 4.7 on iPadOS 27 stops with "Prewarm failed" before any app starts, and there was no fix in January 2027. a-Shell avoids it.

## 10. What isn't tested yet

| Part | Status |
|---|---|
| Receiving data from a PlayStation 5 on an iPad | Works, with real laps recorded at Melbourne |
| Corner analysis and answers | Used on real laps. The advice itself has been checked against simulated mistakes only. |
| Wheel buttons | Tested with simulated button presses only |
| Opening full screen inside a-Shell | Works on an iPad (A16), with a-Shell's own bar along the top |
| Strategy costs, corner guides and history | Tested with simulated races only |
| Natural voices | Tested against a stand-in for Apple's speech engine only |
| The Siri shortcut | Questions reach Pit Wall on an iPad. Siri was unreliable with version 1.2, so 1.3 is simpler. Not confirmed yet. |
| The iPhone as a microphone | The waiting, the button and the answers are tested with a stand-in phone. The shortcut itself isn't. |
| Xbox and PC | Should work the same way. Not tried. |

When something here is confirmed, or turns out to be broken, update this table.
