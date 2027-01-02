# Changing Pit Wall

[← Overview](../README.md)

**Edit the files in this folder, never `pitwall.py`.** It's built from them, and the next build would undo your change.

| File | What it is |
|---|---|
| [app.py](app.py) | Everything in Python: packets, laps, coaching, answers, voice, Claude, demo race and web server |
| [page.html](page.html) | The dashboard: layout, style and script |

## Make a change

Run these from the `Project Flash` folder on a computer with Python 3.9 or newer.

```bash
python3 build.py                 # join the parts into pitwall.py
python3 tests/test_pitwall.py    # about 45 seconds
python3 pitwall.py               # then open http://localhost:8080
python3 pitwall.py --mac         # the Mac version, on any computer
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
| How Claude sounds and its rules | `PROMPT` |
| What Claude is told | `Engine.facts` |
| What skips Claude | `QUICK` and `FILLER` |
| How Claude Code is run | `Claude` |
| "Hey engineer" | `WAKE` in [page.html](page.html) |
| Race strategy | `Engine.strategies` |
| Corner guide, progress and patterns | `Engine.guide`, `progress`, `patterns`, and `HABITS` |
| The permanent history | `Archive` |
| The made-up race | `Demo` |

## Rules worth keeping

- **Standard library only.** The iPad may not be able to install anything else.
- **Python 3.9 syntax.** The build checks this.
- **One bad packet must never stop a race.** Ignore it, count it and carry on.
- **Urgent calls interrupt. Everything else waits for a straight.** Only `vital` ones are made after "shut up", so keep that list short.
- **Never delete from the archive.** People rely on it.
- **On an iPad, serve the dashboard to the iPad only.** It listens on `127.0.0.1`. The phone server on port 8081 may wait and answer questions, and nothing else.
- **On a Mac, the home network may look but not spend.** Only the Mac itself may reach Claude and the microphone. `allowed` checks this, and keeps other websites out.
- **Never give Claude tools or an API key.** It uses the owner's plan, and `env` removes any key.
- **Claude must never leave a question unanswered.** If it fails, `Engine.answer` takes over.
- **Player names are untrusted text.** Online players choose their own, so always use `esc()` before showing one.
- **Never commit `pitwall_data`.** It holds somebody's laps.

## What the tests cover

- Six planted driving mistakes, each found at the right corner with the right cause
- Corner losses that add up to the lap time
- Flashbacks, race starts and laps saved between sessions
- Questions, wheel buttons and the crash guard for the voice
- The Mac version with a stand-in for Claude: routing, follow-ups, limits, sign-in, time-outs and who may reach it
- Packet sizes for both formats, real network delivery and 3,000 packets of rubbish

Tests use simulated races, so they can't prove that the advice feels right on track. The [iPad](../iPad/README.md#10-what-isnt-tested-yet) and [Mac](../Mac/README.md#12-what-isnt-tested-yet) guides list what still needs trying.
