# Project Flash

**A race engineer for F1 25, on an iPad or a Mac.** The game sends its live data over your home network. The app, called **Pit Wall**, shows the race, finds where you lose time, and tells you what to change. It talks, and you can ask it questions.

## Choose your version

| | [iPad](iPad/README.md) | [Mac with Claude](Mac/README.md) |
|---|---|---|
| **Best for** | No computer near your wheel | Talking freely while you drive |
| **Dashboard, coaching and race calls** | Yes | Yes |
| **Ask by voice** | Siri, or an iPhone as the microphone | "Hey engineer", hands-free |
| **Who answers** | Pit Wall, from a set of questions it knows | Pit Wall for quick ones, Claude for anything else |
| **Wheel buttons** | Yes | Yes. Button 1 opens the microphone. |
| **Must stay open** | Pit Wall, on the iPad's screen | The Mac. An iPad is optional. |
| **Also needs** | a-Shell, a free app | Chrome, Claude Code and a paid Claude plan |
| **Start here** | **[iPad guide](iPad/README.md)** | **[Mac guide](Mac/README.md)** |

Both run the same file, so your questions, buttons and settings work the same way.

![The live screen during a race](docs/images/live.png)

**[iPad guide](iPad/README.md)** · **[Mac guide](Mac/README.md)** · **[What you can say](docs/ENGINEER.md)** · **[How it works](docs/HOW-IT-WORKS.md)** · **[Change the code](src/README.md)**

> All drivers, lap times and the track in these pictures are made up. They come from the built-in demo race.

## What it does

### It finds your lost time

Every lap is recorded and compared corner by corner with your best lap, your best corners, or the fastest rival. Each loss comes with a cause and something to try next lap.

![The debrief with a track map, three corners to fix, graphs and a training plan](docs/images/debrief-full.png)

### It shows you how to take each corner

The **Coach** page draws every corner of the track: where to brake, the apex, and where to use full throttle, from the quickest run it has seen. Your own line is on top. A progress bar shows how far you've come, and **patterns** show the habits that cost you time and how to fix them.

![The Coach page with race strategy, progress, a corner guide and driving patterns](docs/images/coach.png)

### It coaches you as you drive

- **Before your weakest corner:** "Corner 4 next. Brake a little later."
- **After it:** "Better! You found 3 tenths in corner 4."
- **At the line:** your lap time, the gap to your best, and where most of it went.

### It runs your race

Gaps, tyre wear, fuel, battery, the pit window, flags, safety cars, penalties, damage and rain. Ordinary calls wait for a straight. Urgent ones don't.

It compares **strategies** and tells you what each one costs: "Plan A, one stop, lap 9 for softs. Plan B, one stop, lap 8 for hards, about 5 seconds slower."

Tell it to shut up and it speaks only when it has to.

### It keeps everything

Every full lap is saved for good, with what the engineer said. Open any old session on the **History** page and go through it corner by corner.

### You can talk to it

One button on your wheel or controller runs a whole conversation: where am I losing, why, what else? On a Mac you can just say "Hey engineer" and ask Claude anything about your laps. On an iPad you can also use Siri or the box on the screen.

> **You:** Where am I losing time?
> **Engineer:** Corner 4, the slow left one. It costs about 3 tenths a lap. You braked 20 m early. Move your braking point about 10 m later next lap.
> **You:** What else?

**[Everything you can say →](docs/ENGINEER.md)**

## What you need

| Part | Notes |
|---|---|
| F1 25 | On PlayStation, Xbox or PC. Works with the 2026 Season Pack. |
| An iPad or a Mac | Built for an 11-inch iPad (A16) and for macOS 13 or newer |
| A home network | The iPad or Mac and the console must share it |

## Start in a minute

**On an iPad**, in [a-Shell](https://apps.apple.com/app/a-shell/id1473805438):

```bash
curl -L -o pitwall.py "https://raw.githubusercontent.com/Aash711/Project-boop/main/Project%20Flash/pitwall.py"
python pitwall.py
```

**On a Mac**, in Terminal:

```bash
mkdir -p ~/PitWall && cd ~/PitWall && curl -fL -o pitwall.py "https://raw.githubusercontent.com/Aash711/Project-boop/main/Project%20Flash/pitwall.py" && python3 pitwall.py
```

Choose **Start the radio**, then **Setup > Start demo race** to see it work without the game. The guides cover the rest.

## What's in this folder

| File | What it is |
|---|---|
| [pitwall.py](pitwall.py) | The whole app in one file, for both the iPad and the Mac |
| [iPad/](iPad/README.md) | Setting it up and using it on an iPad |
| [Mac/](Mac/README.md) | Setting it up and using it on a Mac, with Claude |
| [docs/ENGINEER.md](docs/ENGINEER.md) | Questions, commands and the calls it makes |
| [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md) | The data, the corner analysis and the limits |
| [src/](src/README.md) | The parts that `pitwall.py` is built from |
| [build.py](build.py) | Joins the parts into `pitwall.py` |
| [tests/](tests/test_pitwall.py) | Automatic tests |

## Private by design

- **On an iPad**, nothing leaves your home, apart from what Siri sends to Apple. Other devices at home can reach just one small part, on port 8081, so a phone can be the microphone.
- **On a Mac**, Chrome sends your voice to Google to turn it into text, and open questions go to Claude with a summary of the session. You can switch either one off. Devices at home can see the dashboard but can't use your Claude plan. [Details](Mac/README.md#9-your-claude-plan-and-your-privacy)
- Your laps are saved in `pitwall_data` beside the app, and Git ignores that folder.

---

A fan project. It isn't connected with EA, Formula 1, the FIA, Ferrari or Anthropic.
