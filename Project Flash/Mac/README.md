# Pit Wall on a Mac, with Claude

[← Overview](../README.md) · [iPad version](../iPad/README.md)

The Mac collects the game's data, listens to you and talks back. Say "Hey engineer, why am I slow in corner 8?" and Claude answers from your own laps, using the Claude plan you already have. The iPad becomes an optional extra screen.

1. [What you need](#1-what-you-need)
2. [Install it](#2-install-it)
3. [Connect Claude](#3-connect-claude)
4. [Connect the game](#4-connect-the-game)
5. [Set up your headphones](#5-set-up-your-headphones)
6. [Talk to it](#6-talk-to-it)
7. [Use your wheel buttons](#7-use-your-wheel-buttons)
8. [Use the iPad as a screen](#8-use-the-ipad-as-a-screen)
9. [Your Claude plan and your privacy](#9-your-claude-plan-and-your-privacy)
10. [Update it and keep your laps](#10-update-it-and-keep-your-laps)
11. [Fix problems](#11-fix-problems)
12. [What isn't tested yet](#12-what-isnt-tested-yet)

## 1. What you need

| Part | Notes |
|---|---|
| A Mac with macOS 13 or newer | On the same home network as the console. Plug it in while you race. |
| [Google Chrome](https://www.google.com/chrome/) | Safari can show the dashboard, but the hands-free microphone is made for Chrome. |
| A Claude plan | Pro, Max, Ultra, Team or Enterprise. Without one, Pit Wall still works and answers its own questions. |
| Headphones and a microphone | So the engineer isn't heard by the microphone |

## 2. Install it

1. Open **Terminal**. Press Command and Space, type `Terminal`, then press return.
2. Paste this and press return. It makes a `PitWall` folder in your home folder and starts the app.
   ```bash
   mkdir -p ~/PitWall && cd ~/PitWall && curl -fL -o pitwall.py "https://raw.githubusercontent.com/Aash711/Project-boop/main/Project%20Flash/pitwall.py" && python3 pitwall.py
   ```
3. If the Mac offers to install **command line developer tools**, accept, wait for it to finish, then paste the line again. That's how a Mac gets Python.
4. If the Mac asks whether Python may **accept incoming connections** or find devices on your **local network**, allow it. Otherwise the game's data can't get in.
5. Chrome opens the dashboard. Click **Start the radio**, then allow the microphone.

From then on, this starts it:

```bash
python3 ~/PitWall/pitwall.py
```

Leave the Terminal window and the Chrome tab open. Pit Wall keeps the Mac awake while it runs, but closing a laptop's lid still puts it to sleep. To stop, press Control-C in Terminal.

**Try it first:** open **Setup** and click **Start demo race**. You can ask Claude about the demo too.

## 3. Connect Claude

Pit Wall talks to Claude through **Claude Code**, Anthropic's own app for Terminal. Open a second Terminal window for these two steps.

1. Install it:
   ```bash
   curl -fsSL https://claude.ai/install.sh | bash
   ```
2. Open a new Terminal window and sign in with the account that has your plan:
   ```bash
   claude auth login
   ```
3. In Pit Wall, open **Setup** and click **Check again**. It should say **Claude is ready, using your own plan.**

![Setup on a Mac, with Claude ready and the microphone on](../docs/images/mac-setup.png)

| Choice | What it does |
|---|---|
| Claude answers | Open questions go to Claude |
| Pit Wall only | Nothing goes to Claude |
| Fastest | Claude Haiku. Best while driving, and lightest on your plan. |
| Deeper | Claude Sonnet. Better for working through a debrief, and uses your plan faster. |

## 4. Connect the game

In F1 25, open **Settings > Telemetry Settings**. Pit Wall's **Setup** page shows your Mac's address.

| Setting | Value |
|---|---|
| UDP Telemetry | On |
| UDP Broadcast Mode | Off |
| UDP IP Address | Your **Mac's** address, not the iPad's |
| UDP Port | 20777 |
| UDP Send Rate | 60 Hz |
| UDP Format | 2026. Format 2025 also works. |

Go out on track. The bar at the top turns green when data arrives. Drive **two clean laps** and it can compare corners.

### The five pages

| Page | For |
|---|---|
| Live | The race as it happens |
| Coach | Strategy, your progress, how to take each corner, and patterns in your driving |
| Debrief | One lap in detail, against another |
| History | Every session you've driven. Tap **Analyse** to open an old lap in Debrief. |
| Setup | Settings |

## 5. Set up your headphones

You want the game and the engineer in your ears together.

### Logitech A50 X

The A50 X can [mix Bluetooth sound in with the console](https://www.logitechg.com/en-in/discover/learn/best-headset-xbox-ps5). Leave it set up with the PlayStation as it is now, and add the Mac by Bluetooth:

1. Turn the headset on and hold its **Bluetooth button** for 3 seconds. The Bluetooth light on the base station flashes.
2. On the Mac, open **System Settings > Bluetooth** and connect to **A50 X**.
3. In **System Settings > Sound**, set **Output** to **A50 X**.
4. For **Input**, try the **Mac's own microphone** first if the Mac is close to you. Bluetooth sound gets worse while a headset's microphone is in use, so this keeps the engineer's voice clear. If the Mac is too far away or has no microphone, choose **A50 X**.

Don't rely on the base station's USB connection to the Mac for this. The PLAYSYNC button switches between the PlayStation and the Mac, so you'd hear one or the other.

### Other headphones

If they can't play from two devices, wear one earbud connected to the Mac and keep the game on the TV or your headset.

### A more human voice

1. Open **System Settings > Accessibility > Read & Speak**. Older versions call it **Spoken Content**.
2. Next to the system voice, open **Manage Voices** and download an English voice marked **Premium** or **Enhanced**.
3. Quit Chrome completely and open it again. Choose the voice in **Setup**.

## 6. Talk to it

Say **"Hey engineer"** and your question in one go.

> **You:** Hey engineer, why am I slow in corner 8?
> **You:** And what about the exit?

- **Follow up:** for 8 seconds after an answer, you don't need to say "Hey engineer".
- **Only the name:** say "Hey engineer", wait for "Go ahead", then ask.
- **Interrupt:** say "Hey engineer" while it's talking and it stops.
- **Everything else is ignored**, so you can talk to people in the room.

Short questions such as "gaps", "how are my tyres" and "where am I losing time" are answered at once by Pit Wall. The rest go to Claude. If Claude takes more than 3 seconds you hear "Checking." If it can't answer, Pit Wall does.

[What you can say](../docs/ENGINEER.md)

## 7. Use your wheel buttons

In F1 25, go to **Settings > Controls, Vibration & Force Feedback**, choose your wheel or controller, then **Edit Mapping**. Give a spare button to each UDP Action you want.

| Button | Does |
|---|---|
| UDP Action 1 | **Opens the microphone.** Ask anything, without "Hey engineer". Say nothing for 15 seconds and it tells you where you're losing time. |
| UDP Action 2 | Gaps |
| UDP Action 3 | Tyres |
| UDP Action 4 | Strategy |
| UDP Action 5 | Say again |
| UDP Action 6 | Switch between quiet and coaching |

If the microphone is off, button 1 works as it does on the iPad: where you're losing time, then why, then what else.

## 8. Use the iPad as a screen

This is optional. Open Safari on the iPad and go to the address that Terminal shows, such as `http://192.168.1.20:8080`. a-Shell isn't needed. Close it whenever you like, because nothing depends on it.

The iPad shows everything but stays silent, so you don't hear the engineer twice. Questions typed there are answered by Pit Wall and never use your Claude plan.

## 9. Your Claude plan and your privacy

**Your plan**

- Questions count towards your plan's normal limits, shared with your other Claude use. [Anthropic explains how](https://support.claude.com/en/articles/15036540-use-the-claude-agent-sdk-with-your-claude-plan).
- Pit Wall ignores API keys and won't use Claude Code if it's signed in with an API account, so it can't create a separate API bill. If you've turned on extra usage for your plan, that could still apply after you reach a limit.
- At the limit, Pit Wall answers by itself and tries Claude again every 5 minutes.
- Use your own plan only. Anyone else who uses this project signs in with theirs.

**What leaves your Mac**

| What | Goes to | When |
|---|---|---|
| Your voice | Google, which turns it into text for Chrome | All the time the microphone is on. Turn it off in Setup. |
| Your question and a summary of the session, including drivers' names | Anthropic | Only when Claude answers |
| Your laps | Nowhere | They stay in `pitwall_data` |

**What others can reach.** Devices on your home network can open the dashboard, see your history, type a question and change how much the engineer talks. They can't use your microphone or your Claude plan. Don't run it on public Wi-Fi.

Claude runs with every tool switched off. It can't open files, run commands or browse. It only sees the summary and your words.

## 10. Update it and keep your laps

1. Press Control-C in Terminal.
2. Paste the line from [step 2](#2-install-it) again.

Your laps and settings are in `~/PitWall/pitwall_data`, and updating leaves them alone. Every full lap is kept in its `archive` folder, and **History > Save as a spreadsheet** exports a session.

The Mac and the iPad keep separate laps. To move them, stop Pit Wall and copy the whole `pitwall_data` folder to the other one before its first race. Include it in your backups.

## 11. Fix problems

| What you see | What to do |
|---|---|
| **Waiting for the game** | Check that the game has the **Mac's** address. Then open **System Settings > Network > Firewall** and allow Python, or turn the firewall off for a minute to see if it's the cause. |
| **Signal lost** | You may be paused or in a menu. |
| **It doesn't hear "Hey engineer"** | Check that Setup says the microphone is on, and that the Mac's **Sound > Input** level moves when you speak. |
| **Chrome may not use the microphone** | Click the icon beside the address and allow it. Also check **System Settings > Privacy & Security > Microphone** for Chrome. |
| **It hears the wrong words** | Try the other microphone, or press button 1 and speak after the click. |
| **No voice** | Check **Sound > Output**, then click **Radio check** in Setup. |
| **Claude Code isn't installed** | Do [step 3](#3-connect-claude), then click **Check again**. |
| **Claude isn't signed in** | Run `claude auth login`, then click **Check again**. |
| **Your Claude plan's limit is reached** | Wait for it to reset. Pit Wall keeps answering. |
| **Could not start** | Pit Wall is already open in another Terminal window, or another app uses the same port. |
| **The iPad can't open the page** | Use the full address, with `http://` and `:8080`. Both must be on the same network. |

## 12. What isn't tested yet

This version is new. It hasn't been run on a real Mac yet.

| Part | Status |
|---|---|
| Questions, follow-ups, interruptions, the wheel button and the fallbacks | Tested with simulated speech and a stand-in for Claude |
| Claude Code's options | Accepted by the real app, version 2.1.358, but not with a signed-in account |
| Claude's real answers and how fast they come | Not tried |
| Chrome's speech recognition and the Mac's voices | Not tried |
| The A50 X mixing the PlayStation and a Mac over Bluetooth | Logitech describes it for phones. Not tried with a Mac. |
| Strategy costs, corner guides and history | Tested with simulated races |
| The iPad as a second screen | Tested with a browser of the same size |

When something here is confirmed, or turns out to be broken, update this table.
