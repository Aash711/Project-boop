# Changing Pit Wall

[← Overview](../README.md)

**Edit the files in this folder, never `pitwall.py`.** It's built from them, and the next build would undo your change.

| File | What it is |
|---|---|
| [app.py](app.py) | Everything in Python: packets, laps, coaching, answers, voice, demo race and web server |
| [page.html](page.html) | The dashboard: layout, style and script |

## Make a change

Run these from the `Project Flash` folder on a computer with Python 3.9 or newer.

```bash
python3 build.py                 # join the parts into pitwall.py
python3 tests/test_pitwall.py    # about 15 seconds
python3 pitwall.py               # then open http://localhost:8080
```

Commit `pitwall.py` together with the source. A test fails if it's out of date.

If the pictures need to change, install [Playwright](https://playwright.dev/python/) and run `python3 docs/make_images.py`. It takes them from the demo race.

## Where things are in app.py

| To change | Look at |
|---|---|
| Which packets are read | `layout` and `Engine.handle` |
| How corners are found | `find_corners` |
| The cause and the advice | `features` and `diagnose` |
| When the engineer speaks | `on_status`, `on_damage`, `race_call`, `live_coach` |
| What it understands | `Engine.answer` |
| How messages are pronounced | `spoken` |
| The wheel buttons | `BUTTONS` |
| The made-up race | `Demo` |

## Rules worth keeping

- **Standard library only.** The iPad may not be able to install anything else.
- **Python 3.9 syntax.** The build checks this.
- **One bad packet must never stop a race.** Ignore it, count it and carry on.
- **Urgent calls interrupt. Everything else waits for a straight.**
- **Serve the dashboard to the iPad only.** It listens on `127.0.0.1`. The phone server on port 8081 may wait and answer questions, and nothing else.
- **Player names are untrusted text.** Online players choose their own, so always use `esc()` before showing one.
- **Never commit `pitwall_data`.** It holds somebody's laps.

## What the tests cover

- Six planted driving mistakes, each found at the right corner with the right cause
- Corner losses that add up to the lap time
- Flashbacks, race starts and laps saved between sessions
- Questions, wheel buttons and the crash guard for the voice
- Packet sizes for both formats, real network delivery and 3,000 packets of rubbish

Tests use simulated races, so they can't prove that the advice feels right on track. The [guide](../GUIDE.md#10-what-isnt-tested-yet) lists what still needs trying on an iPad.
