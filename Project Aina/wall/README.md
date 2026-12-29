# The wall

`board.py` is the whole program: it draws the pictures, sends them to the Pixoo, and runs the web pages for the host and guests. It needs Python 3 and Pillow, nothing else.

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

## Tests

```bash
./test.sh
```

The tests use made-up people and never touch the internet or a real Pixoo.
