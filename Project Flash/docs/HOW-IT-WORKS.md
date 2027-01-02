# How it works

[← Overview](../README.md)

## The path of the data

```mermaid
flowchart LR
    game["F1 25<br/>on the console"] -- "UDP, port 20777<br/>up to 60 times a second" --> engine
    subgraph ipad["iPad, inside a-Shell"]
        engine["Python<br/>reads, records, compares"] --> page["Dashboard<br/>a-Shell's own browser"]
        page -- "questions, settings" --> engine
        engine <--> laps[("pitwall_data<br/>your laps")]
        engine --> voice["iPad voice"]
    end
    siri["Siri shortcut"] <--> engine
    wheel["Wheel buttons"] --> game
```

That's the iPad version. [On a Mac](#on-a-mac-with-claude) the same program runs in Terminal, and Claude joins in.

- **One file, no extras.** `pitwall.py` uses only Python's standard library and serves one web page.
- **Why Python and not just a web page?** A web page can't receive the game's UDP data. A small program has to catch it first.
- **It repairs itself.** iPadOS can close connections while the iPad sleeps. Pit Wall reopens its game connection after about six quiet seconds, and checks its own page every three.

## What it reads

EA publishes the layout of every packet. Pit Wall reads two formats, 2025 and 2026, and tells them apart from the first two bytes.

| Packet | Used for |
|---|---|
| 0 Motion | The track map |
| 1 Session | Track, weather, forecast, pit window, safety car |
| 2 Lap data | Distance around the lap, times, positions, gaps, penalties |
| 3 Event | Start, red flag, finish, fastest lap, wheel buttons |
| 4 Participants | Driver names |
| 6 Car telemetry | Speed, pedals, gear, steering, tyre temperatures |
| 7 Car status | Tyres, fuel, battery, flags |
| 10 Car damage | Tyre wear and front wing |
| 12 Tyre sets | Life and pace of your other tyres, for strategy |
| 16 Car telemetry 2 | Overtake mode (format 2026 only) |

The 2026 format has room for 24 cars, not 22, and some entries changed size. Each packet's length must match exactly or it is ignored and counted in the report. That stops a game update from quietly showing wrong numbers.

Sources: [EA's specification](https://forums.ea.com/blog/f1-games-game-info-hub-en/ea-sports%E2%84%A2-f1%C2%AE25-2026-season-pack-udp-specification/12187347), version 1.2 for the 2026 format.

## From packets to a lap

1. Distance and pedals arrive in different packets. They're joined by the game's frame number, so both describe the same instant.
2. Each lap becomes a list of points along the track. If you use a flashback, the points after the rewind are removed.
3. A finished lap is turned into one value every **5 metres**: time, speed, throttle, brake, steering, gear and position. Two laps can then be compared at the same place, whatever their speed.

## Finding corners

A corner is where speed drops by more than 11 km/h and recovers. The track is split into sections, one for each corner:

- A section starts shortly before the braking zone and ends just before the next one.
- So a slow exit counts against the corner that caused it, all the way down the straight.
- The sections cover the whole lap, so the losses add up to the real difference in lap time. A test checks this.

**Corner numbers may differ from the official ones**, because flat-out kinks aren't counted.

## Working out why

For each corner it compares your braking point, brake pressure, where you came off the brake, slowest speed, gear, when you reached full throttle, coasting, and any lift on the way out. It also splits the loss into entry, middle and exit. Then it picks the cause that fits.

| What it sees | What it says |
|---|---|
| Braked earlier, lost time on entry | Brake later, by about half the difference |
| Braked later, then slower or late on throttle | Overshot: brake a little earlier |
| Same place, less brake pressure | Hit the brake harder, then ease off |
| Slower in the middle, on the brake for longer | Release the brake sooner |
| Slower in the middle, lower gear | Use the higher gear |
| Slower in the middle, nothing else | Carry more speed |
| Full throttle later | Finish turning sooner |
| Faster in the middle, full throttle later | Slow in, early throttle |
| Throttle on, off, on again | Wait, then squeeze once |
| On neither pedal | Stop coasting |

It asks for only part of the difference at a time, 5 to 15 metres when it moves your braking point.

## Choosing what to work on

It averages each corner over your last four clean laps against your quickest run through it. The biggest average loss becomes the focus. A corner you get wrong every lap matters more than one bad moment.

**Your best corners put together** adds the quickest run through every corner. It shows a time you've already driven, just not all in one lap.

## The corner guide

For each corner, the **Coach** page draws the quickest run Pit Wall has seen there, yours or a rival's. Red is braking, yellow is rolling and turning, green is full throttle. Your last clean lap is drawn on top in dashes, from the car positions the game sends.

- It's the best run **seen so far**, not the perfect line. It gets better as you or your rivals do.
- The grey band only shows the direction of the road. The game doesn't send the edges of the track.
- The picture is turned so that you always arrive from the bottom.

## Progress and patterns

- **Progress** goes from your first pace at a track (the middle of your first three clean laps) to your best corners put together. Your current pace is the middle of your last three. The target moves when you find time, so the percentage can drop after a great corner.
- **Patterns** look at every corner of your last six clean laps, and group the causes. A habit must show up at least twice.

## Race strategy

For each plan it adds up the time lost to tyres and to pit stops over the laps that are left:

| Part | Where it comes from |
|---|---|
| Pace of each tyre set | The game's own figure, against the set on the car |
| How fast tyres wear | Your laps in this stint, scaled by the game's life for each compound |
| What wear costs | Our estimate: 0.02 s a lap for each percent, and much more above 70% |
| What a stop costs | Measured from every car that stops. Until then, 22 seconds. |
| A stop behind a safety car | Our estimate: 55% of a normal one |

If the game plans a stop, every plan includes one and uses a second compound. When two plans are within 1.5 seconds, it picks the lap the game suggests. Traffic, overtaking and damage aren't included. In the wet it uses the game's pit window only.

## Keeping your laps

`pitwall_data/archive` holds a folder for each session. Each full lap is its own compressed file of about 12 KB, so 1,000 laps take about 12 MB. `session.json` holds the lap list and the radio. Pit Wall never deletes anything there. A lap that you don't finish, or the part before a flashback, isn't kept.

## What it can't know

- It only finds time against a lap it has seen. If you've always been slow somewhere, compare with a rival.
- It can compare your line with another lap, but it can't see the track's edges or the car's setup.
- Rivals controlled by the computer may not use the pedals as a person would.
- In online races, other players may hide their data, and then they can't be used for comparison.
- The diagnosis comes from fixed rules, not from artificial intelligence. The same lap always gets the same one. On a Mac, Claude explains those results in its own words and can make mistakes.

## On a Mac, with Claude

```mermaid
flowchart LR
    game["F1 25<br/>on the console"] -- "UDP" --> engine
    subgraph mac["Mac"]
        engine["Pit Wall<br/>does all the maths"] --> chrome["Chrome<br/>listens, shows and speaks"]
        chrome -- "your words" --> route{"Quick<br/>question?"}
        route -- "yes" --> engine
        route -- "no" --> code["Claude Code<br/>signed in with your plan"]
        engine -- "summary of the session" --> code
        code -- "a short answer" --> chrome
    end
    code <--> claude["Claude"]
    engine -.-> ipad["iPad<br/>optional screen"]
```

- **Pit Wall measures, Claude talks.** Claude never gets raw telemetry. It gets the finished results: lost time by corner, causes, lap times, tyres, gaps, strategy and the last few radio messages.
- **Quick questions skip Claude.** Gaps, tyres, fuel and commands are answered at once.
- **One process stays ready.** Starting Claude Code for every question would be slow. Pit Wall keeps one open, and replaces it after six questions so they stay small.
- **The newest question wins.** If you ask again before an answer arrives, the older one is dropped.
- **You always get an answer.** If Claude is signed out, at its limit or silent for 25 seconds, Pit Wall answers instead.
- **Claude has no tools.** Other players choose their own names, and those reach Claude in the summary. With every tool off, a silly name can't do more than confuse an answer.

Chrome stops listening after a silence, so the page starts it again each time. While you're asking something, ordinary radio calls wait.

## Talking through Siri

The shortcut turns your words into text and sends them to `/talk`. Pit Wall replies at once, because Siri gives up on slow shortcuts. The page then speaks the answer about a second later, when Siri has let go of the speaker.

## The phone as a microphone

The phone asks `/wait`, and Pit Wall holds that request open until button 1 is pressed, sending a space every three seconds so the phone doesn't give up. Then the phone listens and sends your words to `/talk`. The engineer stays quiet for up to 15 seconds while you speak. If no question arrives, it answers the usual one.

## The voice

Pages on an iPad can use only its built-in voices, and some of those sound very robotic. Pit Wall skips those. With **Find natural voices**, Python talks to Apple's speech engine directly and can use downloaded ones.

A fault at that level could close a-Shell. So a marker file is written first and removed after four seconds. If the marker is still there at the next start, the natural voice is switched off.
