# How it works

[← Back to the overview](../README.md)

1. [The big picture](#the-big-picture)
2. [Who gets the wall](#who-gets-the-wall)
3. [How a scene is drawn](#how-a-scene-is-drawn)
4. [Thirty pictures become four](#thirty-pictures-become-four)
5. [The mystery of the restarting screen](#the-mystery-of-the-restarting-screen)
6. [Guests, and staying safe](#guests-and-staying-safe)
7. [How it's tested](#how-its-tested)
8. [Finding your way in the code](#finding-your-way-in-the-code)

## The big picture

```mermaid
flowchart TB
    subgraph services["Asking for news, each in its own thread"]
        s1[Spotify]
        s2[Weather]
        s3[Planes]
        s4[Scores]
        s5[Trains]
    end
    services --> board
    phones[Phones] --> web["Web pages<br/>handler()"] --> board
    google[Google Home] --> addon[Add-on] --> web
    board["Decide, once a second<br/>Board.direct()"] --> draw["Draw 30 pictures<br/>Board.draw()"]
    draw --> show["Send a few of them<br/>Pixoo.show()"] --> pixoo[Pixoo 64]
```

- **The Pi does the thinking.** The Pixoo only plays what it's sent.
- **Every service has its own thread.** If the train times are slow, the music doesn't wait.
- **Nothing on the internet can start a conversation with the wall.** It asks, and they answer.

## Who gets the wall

Once a second, the wall goes through these questions from the top. The first "yes" wins.

| | The question | If yes |
|:---:|---|---|
| 1 | Is it switched off, or night? | Dark |
| 2 | Must somebody leave within ten minutes? | Time to go |
| 3 | Is the focus timer running? | The plant grows |
| 4 | Is a game on, or did a guest send something? | Guests |
| 5 | Is somebody racing in the F1 game? | The pit board |
| 6 | Did the host pick one scene? | That scene |
| 7 | Is it New Year, a live match, or the morning? | The big moment |
| 8 | Is there a new song, or a plane right overhead? | Show it now |
| 9 | None of these? | The mix: the album cover, what matters today, and a shuffled bag |

If the host picked something else by hand, the pit board doesn't take over. An alarm, a running timer, music, guests, a match or a race in the F1 game can keep the wall up past bedtime. The bag holds one of every scene that has something to show, plus extras that suit the moment. It's emptied before it's filled again, so you see everything before anything repeats too often.

## How a scene is drawn

Each scene is a small function that paints one picture. `i` counts from 0 to 29, and `turn` goes around a circle exactly once, so the last picture runs smoothly into the first.

```python
def fun_astronaut(w):
    """Floating in space."""
    def paint(im, d, i, turn):
        stars(d, i, 46)
        x, y = 27 + round(3 * math.sin(turn)), 22 + round(3 * math.cos(turn))   # a slow circle
        ...
    return animate(gradient((16, 12, 50), (60, 30, 110)), paint)
```

| ![An astronaut on a rope](images/astronaut.gif) | ![Blobs in a lava lamp](images/lava-lamp.gif) | ![The skyline of Mumbai over London](images/cities.gif) | ![A tennis court with a crowd](images/tennis.gif) |
|:---:|:---:|:---:|:---:|
| Circles made of sine and cosine | Each light gets its heat from the blobs near it | The sky for the hour in each city | A wide court, and a camera that follows the ball |

Letters are 3 dots wide and 5 high. Every word is cut out once and then stamped, because drawing letter by letter was most of the Pi's work.

## Thirty pictures become four

A Pixoo 64 II needs about 1.5 seconds to receive each picture, and shows an hourglass until all have arrived. Thirty pictures would mean 45 seconds of hourglass. So the wall sends **four**.

Four at even distances can all catch a waving arm in the same place, and then nothing seems to move. So `liveliest()` compares the pictures and keeps the four that differ the most. Here are all thirty of one scene, with its choice in red:

![Thirty small pictures of a running dog, four of them marked in red](images/picks.png)

Random scenes, trippy art and GIFs can do something smoother with the same four. `burst()` looks for four pictures close together whose end meets their start, and plays them about five times as fast, the way old video games did. Seven scenes and some of the trippy art go one better: `pace()` lets them draw four pictures in which everything that repeats moves on by a quarter of the distance to the next one, so the fifth picture is the first again. If that fails, `burst()` takes over, and after a restart of the Pixoo the slow way does. Scenes that tell a story, and captions that take turns, keep their four moments.

What counts as moving is what you can see: `visible()` ignores film grain, so a GIF that is nearly frozen never stays in the collection. `Finds.check()` also goes through the ones that came in before that rule. A GIF with two or three pictures plays as it is, and one in the year in review moves like any other.

**The custom channel** is the one way to get every picture of an animation. The Pixoo already has those GIFs, because the host put them there in the Divoom app, so `Pixoo.channel()` sends one small command and there is no hourglass. The Pi cannot add GIFs to it. If the Pixoo refuses, the wall carries on with its own scenes and asks again after an hour. It is the **Smoother motion** switch on the host page.

Two shortcuts that do not work on this model, both tested: it fetches a GIF from a link but never shows it, and a scene sent without resetting the picture counter first does not come up. The reset itself is harmless. The old scene keeps playing until the new pictures start to arrive, so there is no time to save there.

Football badges come with the scores. The Pi fetches the other team's badge once, makes it 19 points wide and keeps it in `badges/`, which never goes into this repository. Without it, the team has a plain shield in its colours.

Album covers send three, because a record looks the same after half a turn. The first Pixoo 64 gets all thirty.

## The mystery of the restarting screen

The Pixoo 64 II kept restarting in the middle of a scene. We had plenty of theories.

| We suspected | What we did | What it turned out to be |
|---|---|---|
| Too bright, too much power | Dimmed the pictures and checked the adapter | Good habits, but not the cause |
| Too many pictures, too fast | Sent less, with longer rests | It still restarted |
| A full memory | Counted what we had sent | It restarted at any number |
| **One picture sent on top of a moving loop** | Tested every combination, one at a time | **This was it** |

What gave it away was a test that did one thing at a time and wrote down everything:

| On the screen | Then we sent | Result |
|---|---|---|
| A moving loop | One still picture | **Restarted 5 times out of 5** |
| A moving loop | Another loop | Fine, 15 out of 15 |
| A still picture | A loop | Fine, 4 out of 4 |
| A still picture | Another still | Fine, 6 out of 6 |

The fix is one simple rule: **never send a single picture.** A still scene goes up as a loop of the same picture three times.

```mermaid
sequenceDiagram
    participant W as The wall
    participant P as Pixoo 64 II
    W->>P: Start a new loop
    loop 3 or 4 pictures, about 1.5 s each
        W->>P: Picture
        P-->>W: OK, and a number that counts up
    end
    Note over P: The hourglass goes, the scene plays
    Note over W: Rests 12 seconds
    loop Every 10 seconds
        W->>P: Hello?
        P-->>W: OK, and the next number
    end
    Note over W: If the number jumps, it restarted.<br/>Send the scene again, and go easier for two hours.
```

**What we'd tell anybody with a bug like this:** change one thing at a time, write everything down, and don't trust a fix until you can make the problem happen on purpose.

## Guests, and staying safe

```mermaid
sequenceDiagram
    participant G as Guest's phone
    participant W as The wall
    participant H as Host's phone
    G->>W: "Best party ever!"
    W-->>G: Sent! It goes up as soon as the host says yes.
    H->>W: Anything new? (with the PIN)
    W-->>H: One message from Mia
    H->>W: Put it up
    Note over W: On the wall
```

- **Guests need no PIN, and can't reach anything private.** Settings, stored photos and backups are all behind it.
- **Guessing the PIN doesn't work.** After five wrong tries a phone has to wait, longer each time.
- **Pictures are never kept as they came.** The guest page shrinks them first and sends only the colours. Uploads from the host are opened, cut and written anew.
- **Everything has a limit:** the size of a message, how many wait, how many visitors at once.

The [guide](../GUIDE.md#9-keep-it-safe) says what you can do yourself.

## How it's tested

[`test_board.py`](../wall/test_board.py) has 102 tests. They never touch the internet or a real Pixoo. Instead there are stand-ins, such as a pretend Pixoo that restarts exactly the way the real one does. If somebody breaks the rule about single pictures, a test fails.

```bash
cd wall && ./test.sh
```

## Finding your way in the code

[`board.py`](../wall/board.py) is one long file on purpose: updating the wall means copying one file. It opens with a map, and every part starts with a line of dashes that you can search for.

| Search for | You'll find |
|---|---|
| `- settings -` | What is remembered, and how it survives a power cut |
| `- drawing -` | Letters, colours and helpers that all scenes use |
| `- the party scenes -` | The first of the animations |
| `- the living house -` | The house, the people and the cat |
| `- Pixoo 64 -` | Everything about talking to the screen |
| `- the board -` | `class Board`: what is up, and why |
| `def handler` | The web server and its rules |

To add a scene of your own, see [wall/README.md](../wall/README.md#add-a-scene).
