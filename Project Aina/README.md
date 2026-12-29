# Project Aina

A party wall for the home. A small Raspberry Pi draws tiny pixel animations and sends them to a 64×64 [Divoom Pixoo 64](https://divoom.com/) screen. Guests join in by scanning a code with their phone, and Google Home can control it.

![Twelve of the scenes the wall can show](docs/scenes.gif)

## What it does

- **Music:** the cover of the song playing on Spotify, spinning like a record
- **Guests:** scan a code to send a message or drawing, vote in polls, play a game or throw emoji. The host approves messages and pictures first.
- **Everyday help:** weather, planes overhead, Caltrain times, trash day, packages, countdowns, leave-on-time alerts and a focus timer
- **Sports:** football, Formula 1, tennis and cricket
- **Fun:** about 50 animated scenes, a living pixel house, photos, Indian festivals and your own special days
- **Google Home:** on, off, brightness, bedtime and QR codes, by tap or by voice

## Where to start

| Read this | For |
|---|---|
| **[GUIDE.md](GUIDE.md)** | The whole story: what to buy, setup step by step, how it works, security and fixes |
| [wall/README.md](wall/README.md) | The program that draws the wall |
| [google-home/README.md](google-home/README.md) | The add-on for Google Home |

## What's in the folder

```
Project Aina/
├── GUIDE.md                    the full guide
├── docs/scenes.gif             the picture above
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

**Everything in this folder is generic.** Names and dates here are made up. Yours go in files that stay on the Pi, and `.gitignore` keeps them out of GitHub:

- `personal.json`: your names, birthdays and anniversaries
- `config.json`: your PIN, keys, passwords and settings
- `photos/` and `finds/`: your pictures
- backups

Never upload these by hand, and leave them out of any screenshots.
