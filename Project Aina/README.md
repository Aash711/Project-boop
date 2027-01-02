# Project Aina

**A party wall for the home.** A tiny Raspberry Pi draws pixel animations and sends them to a 64×64 [Divoom Pixoo 64](https://divoom.com/). It spins the record you're playing, spots the planes flying over, reminds you about the bins, and lets guests join in from their phones.

![Three Pixoo screens playing scenes from the wall](docs/images/hero.gif)

**[See every scene](docs/SCENES.md)** · **[Build your own](GUIDE.md)** · **[How it works](docs/HOW-IT-WORKS.md)**

> All names, songs, scores and photos in these pictures are made up.

## What it does

### It knows what's going on

Planes overhead, the forecast with one useful tip, when to leave, trash day, packages, countdowns, Caltrain times and a focus timer.

| ![A plane over the house](docs/images/sky.gif) | ![Rain in the forecast](docs/images/forecast.gif) | ![Three bins walking to the curb](docs/images/trash.gif) | ![Days until a trip](docs/images/countdown.gif) |
|:---:|:---:|:---:|:---:|
| Planes overhead | Today's forecast | Trash day | Countdowns |

### It plays along

The cover of the song on Spotify, with a record that turns. Live football, Formula 1, tennis and cricket. And when you race in F1 25 yourself, the wall is [your pit board](docs/SCENES.md#your-own-race).

| ![An album cover with a record](docs/images/music.gif) | ![A football score](docs/images/match.gif) | ![Formula 1 running order](docs/images/race.gif) | ![A cricket score](docs/images/cricket.gif) |
|:---:|:---:|:---:|:---:|
| Your music | Football | Formula 1 | Cricket |

### It throws a party

Guests scan a code. No app and no account. They can send a message or a drawing, vote, play a game or make it rain emoji.

| ![A message from a guest](docs/images/message.gif) | ![A poll with bars](docs/images/poll.gif) | ![Hearts and flames falling](docs/images/emoji.gif) | ![A wheel of choices](docs/images/wheel.gif) |
|:---:|:---:|:---:|:---:|
| Messages | Votes | Emoji rain | Spin the wheel |

### It feels like home

A little house that shows who's in, with the real weather outside. A cat, a dog, festivals, your own special days, and about 50 animations that suit the hour and the weather.

| ![The living house](docs/images/house.gif) | ![Diwali](docs/images/diwali.gif) | ![A dog fetching a ball](docs/images/dog-fetch.gif) | ![A house in a thunderstorm](docs/images/cozy-storm.gif) |
|:---:|:---:|:---:|:---:|
| The living house | Festivals | A very good dog | A cozy storm |

**[See all of them →](docs/SCENES.md)**

## Run it from your phone

The Pi serves its own web pages, so there's nothing to install. The host page asks for a PIN. Guests get a page of their own.

| ![The host page with a live preview](docs/images/page-host.png) | ![Choosing scenes](docs/images/page-scenes.png) | ![QR codes and party games](docs/images/page-party.png) | ![The page for guests](docs/images/page-guest.png) |
|:---:|:---:|:---:|:---:|
| What's up now, and what guests are asking | Pick what joins the mix | QR codes and games | What guests see |

### Or just say it

With the [Google Home add-on](google-home/README.md):

- "Hey Google, turn on **Party wall**"
- "Hey Google, set **Party wall** to 50%"
- "Hey Google, turn on **Wall sports**"
- "Hey Google, turn on **Mia and Leo**", or whatever you named a photo

[All the things you can say →](google-home/README.md#what-you-can-say)

## How it fits together

```mermaid
flowchart LR
    phones["📱 Phones<br/>host and guests"] --> wall
    voice["🗣️ Google Home"] <--> addon
    net["🌍 Spotify, weather,<br/>scores, planes, trains"] --> wall
    subgraph pi["Raspberry Pi Zero W"]
        addon["Google Home add-on"] <--> wall["board.py"]
    end
    wall --> pixoo["🟨 Pixoo 64"]
```

The whole wall is one Python file that needs nothing but Pillow. [How it works](docs/HOW-IT-WORKS.md) explains the rest, including how we found out what kept crashing the screen.

## Build your own

You need a Raspberry Pi Zero W or newer and a Pixoo 64.

1. Follow the [step-by-step guide](GUIDE.md). It starts at the shopping list.
2. Want to look first? This runs the wall on your own computer, without a Pixoo. Then open `http://localhost:8080` and enter the PIN that setup shows.
   ```bash
   cd wall && pip install pillow && python3 board.py setup && python3 board.py
   ```

| Read this | For |
|---|---|
| **[GUIDE.md](GUIDE.md)** | What to buy, setup step by step, security, and fixes |
| [docs/SCENES.md](docs/SCENES.md) | Every scene, moving, and when it shows |
| [docs/HOW-IT-WORKS.md](docs/HOW-IT-WORKS.md) | What happens inside, with diagrams |
| [wall/README.md](wall/README.md) | Commands, settings, and adding a scene |
| [google-home/README.md](google-home/README.md) | The add-on, and what you can say |

## What's in the folder

```
Project Aina/
├── GUIDE.md                    the full guide
├── docs/
│   ├── SCENES.md               every scene
│   ├── HOW-IT-WORKS.md         what happens inside
│   ├── make_images.py          makes the moving pictures from the wall's own code
│   ├── make_art.py             makes the little pictures on the host page
│   └── images/
├── wall/
│   ├── board.py                the whole wall, in one file
│   ├── personal.example.json   copy this to add your own names and dates
│   ├── test_board.py           the tests
│   └── test.sh                 runs the tests
└── google-home/
    ├── google-home.sh          installer for the Pi
    ├── google-home.mjs         the add-on, packed and ready to run
    ├── wall.js                 the add-on's source
    ├── build.sh                packs wall.js into google-home.mjs
    ├── THIRD-PARTY.md          licenses of the libraries inside it
    └── test/                   a pretend wall and hub to test with
```

## Your private things stay private

**Everything in this folder is generic.** Yours go in files that stay on the Pi, and `.gitignore` keeps them out of GitHub:

- `personal.json`: your names, birthdays and anniversaries
- `config.json`: your PIN, keys, passwords and settings
- `photos/` and `finds/`: your pictures
- `wall-log.csv` and backups

Never upload these by hand, and leave them out of any screenshots.
