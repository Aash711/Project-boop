# Project Flash

**A race engineer for F1 25, on an iPad.** The game sends its live data over Wi-Fi. The iPad turns it into a pit wall that shows the race, finds where you lose time, and tells you what to change. It talks, and you can ask it questions.

No computer is needed while you race. The app on the screen is called **Pit Wall**.

![The live screen during a race](docs/images/live.png)

**[Set it up](GUIDE.md)** · **[What you can say](docs/ENGINEER.md)** · **[How it works](docs/HOW-IT-WORKS.md)** · **[Change the code](src/README.md)**

> All drivers, lap times and the track in these pictures are made up. They come from the built-in demo race.

## What it does

### It finds your lost time

Every lap is recorded and compared corner by corner with your best lap, your best corners, or the fastest rival. Each loss comes with a cause and something to try next lap.

![The debrief with a track map, three corners to fix, graphs and a training plan](docs/images/debrief-full.png)

### It coaches you as you drive

- **Before your weakest corner:** "Corner 4 next. Brake a little later."
- **After it:** "Better! You found 3 tenths in corner 4."
- **At the line:** your lap time, the gap to your best, and where most of it went.

### It runs your race

Gaps, tyre wear, fuel, battery, the pit window, flags, safety cars, penalties, damage and rain. Ordinary calls wait for a straight. Urgent ones don't.

### You can talk to it

One button on your wheel or controller runs a whole conversation: where am I losing, why, what else? You can also use Siri or the box on the screen.

> **You:** Where am I losing time?
> **Engineer:** Corner 4, the slow left one. It costs about 3 tenths a lap. You braked 20 m early. Move your braking point about 10 m later next lap.
> **You:** What else?

**[Everything you can say →](docs/ENGINEER.md)**

## What you need

| Part | Notes |
|---|---|
| F1 25 | On PlayStation, Xbox or PC. Works with the 2026 Season Pack. |
| An iPad | Built for an 11-inch iPad (A16). The page also fits smaller screens. |
| [a-Shell](https://apps.apple.com/app/a-shell/id1473805438) | A free app that runs Python on the iPad |
| Wi-Fi | The iPad and the console on the same home network |

## Start in a minute

In a-Shell on the iPad:

```bash
curl -L -o pitwall.py "https://raw.githubusercontent.com/Aash711/Project-boop/main/Project%20Flash/pitwall.py"
python pitwall.py
```

Tap **Start the radio**, then **Setup > Start demo race** to see it work without the game. The [guide](GUIDE.md) covers the game settings, the voice and Siri.

## What's in this folder

| File | What it is |
|---|---|
| [pitwall.py](pitwall.py) | The whole app in one file. This is what goes on the iPad. |
| [GUIDE.md](GUIDE.md) | Setting it up, using it and fixing problems |
| [docs/ENGINEER.md](docs/ENGINEER.md) | Questions, commands and the calls it makes |
| [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md) | The data, the corner analysis and the limits |
| [src/](src/README.md) | The parts that `pitwall.py` is built from |
| [build.py](build.py) | Joins the parts into `pitwall.py` |
| [tests/](tests/test_pitwall.py) | Automatic tests |

## Private by design

- The dashboard is served to the iPad only. Other devices on your Wi-Fi can reach just one small part, on port 8081: it waits for the wheel button and answers questions, so a phone can be the microphone.
- The app doesn't send your laps or questions anywhere. Siri follows Apple's own privacy rules.
- Your laps are saved in `pitwall_data` beside the app, and Git ignores that folder.

---

A fan project. It isn't connected with EA, Formula 1, the FIA or Ferrari.
