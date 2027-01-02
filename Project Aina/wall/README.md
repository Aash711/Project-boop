# The wall

`board.py` is the whole program: it draws the pictures, sends them to the Pixoo, and runs the web pages for the host and guests. It needs Python 3 and Pillow, nothing else.

| ![The living house](../docs/images/house.gif) | ![An album cover](../docs/images/music.gif) | ![The dog](../docs/images/dog.gif) | ![The dragon](../docs/images/dragon.gif) |
|---|---|---|---|

[Every scene](../docs/SCENES.md) · [How it works](../docs/HOW-IT-WORKS.md) · [The full guide](../GUIDE.md)

## Commands

| Command | What it does |
|---|---|
| `python3 board.py setup` | Finds the Pixoo and asks for the optional keys. Run it again any time to change them. |
| `python3 board.py` | Runs the wall |
| `python3 board.py service` | Prints the file that starts the wall when the Pi starts |

## Pages

| Address | Who it's for |
|---|---|
| `http://<pi address>:8080` | The host. Needs the PIN. |
| `http://<pi address>:8080/g` | Guests. No PIN. |
| `http://<pi address>:8080/qr` | Printable QR cards |

The host page has five tabs. The player at the top always shows what's on the wall.

| Tab | What's in it |
|---|---|
| **Wall** | Your shortcuts and every scene. **Show one now** puts a scene up. **Edit the mix** picks which ones take turns. |
| **Party** | QR codes, votes, the wheel, messages, love notes and guests |
| **Plans** | Leaving, focus, countdowns, trash, packages, trains and flights |
| **Photos** | Your pictures and the daily GIF finds. Tap a picture to show, name or remove it. |
| **Setup** | Bedtime, people, Google Home, teams, backup and Pixoo health |

Tap a tile to open it. **Pin** adds it to the shortcuts on your phone.

| ![Host page, plans](../docs/images/page-plans.png) | ![Host page, photos](../docs/images/page-photos.png) | ![Host page, setup](../docs/images/page-setup.png) | ![The guests' mini game](../docs/images/page-guest-game.png) |
|:---:|:---:|:---:|:---:|
| Plans: leaving, focus, packages | Photos and daily GIFs | Setup: people, times, backup | Guests: beat the high score |

## Add your names, birthdays and anniversaries

1. Copy `personal.example.json` to `personal.json`, in the same folder as `board.py`.
2. Put in your own names and dates. Dates are written year-month-day.
3. Restart the wall.

| Setting | What it's for |
|---|---|
| `names` | Two names, used on the spinning wheel and in greetings |
| `dog` | The dog's name, up to 7 letters |
| `station` | Your Caltrain station |
| `signs` | The words under the security camera and office scenes |
| `days` → `met`, `court`, `wedding`, `proposal` | Anniversaries. Each has its own scene and counts the years. `text` adds a line to `court` and `proposal`. |
| `days` → `birthday` | A family birthday. `name` is up to 7 letters. |

Delete any day you don't want. Without `personal.json`, the wall uses made-up names and has no special days. More birthdays and countdowns can be added on the host page.

**Never upload `personal.json`.** `.gitignore` already leaves it out.

## Add a scene

A scene is a function that returns 30 pictures of 64×64 pixels, which play as a loop:

```python
def fun_sunrise(w):
    """w is the weather now, such as w["temp"] and w["night"]."""
    def paint(im, d, i, turn):              # i counts 0 to 29, turn goes once around a circle
        y = 40 - round(8 * math.sin(turn))
        d.ellipse((22, y - 10, 42, y + 10), fill=SUN)
        centre(d, "GOOD MORNING", 57, WHITE)
    return animate(blank((255, 140, 120))[0], paint)
```

Then add it to the `FUN` list with a number for how often it should come up, such as `fun_sunrise: lambda w: 1,`.

**Or add one piece to the scene maker.** It mixes heroes, acts and places into new scenes. Add a line to `HEROES`, `ACTS` or `PLACES` in `board.py`, and your piece shows up in combination with all the others. This one is a red panda:

```python
"RED PANDA": ((200, 90, 50), (255, 240, 226), "round", (70, 40, 50), ""),
```

## Tests

```bash
./test.sh
```

The tests use made-up people and never touch the internet or a real Pixoo.
