#!/usr/bin/env python3
"""Makes the moving pictures in this folder, straight from the code that draws the wall.

  python3 make_images.py              all of them
  python3 make_images.py sky hero     only these

Everything in them is made up: the names, songs, planes, scores and places. To keep it that way, this program stops
if it finds a personal.json next to board.py. The screenshots of the web pages are not made here.
Needs: python3-pil, like the wall itself.
"""
import datetime, os, random, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
WALL = os.path.join(HERE, "..", "wall")
OUT = os.path.join(HERE, "images")
if os.path.exists(os.path.join(WALL, "personal.json")):
    sys.exit("There is a personal.json next to board.py, and its names would end up in the pictures. Move it away first.")
sys.path.insert(0, WALL)
import board as B
from PIL import Image, ImageDraw

random.seed(7)
DOT, SMALL = 4, 3  # one light of the Pixoo is this many pixels wide in the big picture, and in the small ones
NOW = time.time()
B.today = lambda: datetime.date(2027, 1, 1)  # for the scenes that show a year


# ---------- made-up news ----------
def weather(**changes):
    """The weather on a nice day, with changes."""
    return {"sky": "clear", "temp": 68, "c": 20, "unit": "F", "hour": 13.0, "night": False, "sunset": 19.0, "known": True,
            "high": 72, "low": 55, "rain": 0, "day": (6, 15), **changes}


def song(title, artist, colours, at=70):
    """A stand-in for Spotify with one song. Its cover is drawn here, because real covers belong to somebody."""
    cover = B.gradient(*colours[:2]).copy()
    d = ImageDraw.Draw(cover)
    d.ellipse((14, 8, 50, 44), fill=colours[2])
    for n in range(4):  # hills in front of a sun
        d.polygon([(n * 22 - 18, 64), (n * 22, 36 + n % 2 * 8), (n * 22 + 18, 64)], fill=B.mix(colours[1], (20, 10, 50), .3 + n * .12))
    spotify = B.Spotify({**B.SETTINGS}, None)
    spotify.cover, spotify.track = cover, dict(title=title, artist=artist, at=at, seen=NOW, playing=True, length=210)
    return spotify


def planes():
    """A plane right overhead, and one that somebody follows."""
    f = B.Flights({**B.SETTINGS, "lat": 40.0, "lon": -100.0})
    f.near_at = f.seen = NOW
    f.near = [dict(d=4, x=1, y=2, track=70, alt=31000, name="AB123", code="AB123", to="LIS", city="Lisbon")]
    f.code, f.plane = "AB123", dict(lat=44, lon=-40, alt_baro=36000, gs=468)
    f.route = dict(origin=dict(iata_code="JFK", latitude=40.64, longitude=-73.78), destination=dict(iata_code="LIS", latitude=38.77, longitude=-9.13))
    return f


def side(name, score, colour):
    """One team in a football match."""
    return dict(name=name, score=score, colour=colour)


MATCH = dict(home=side("RED", 2, "d0203c"), away=side("BLU", 1, "2b6cff"), ours="home", theirs="away", clock="67'", cup="PARK CUP", goals=[("MILO", "66")],
             period=2, reds=dict(home=0, away=0), every=[("home", "NICO", "12", ""), ("away", "TEO", "40", "P"), ("home", "MILO", "66", "")], kicks=[], pens=None, kick=NOW + 18000)
RACE = dict(rank=0, kind="RACE", state="in", start=NOW - 3600, lap=31, order=["ANA", "BEN", "CAT", "DAN", "EVE", "FIN"], where="SEASIDE")
TENNIS = dict(id="1", rank=4, start=NOW, state="in", title="CITY OPEN", stage="SEMIFINAL", sides=[dict(name="RIVERA", won=False, sets=[6, 4, 3]), dict(name="LINDEN", won=False, sets=[4, 6, 5])])
CRICKET = dict(id="1", rank=0, state="in", ours=0, kind="T20", at=NOW - 7000, batting="1", said="LIVE", result="", resting=False, sides=[
    dict(id="1", full="LIONS", name="LIO", colour="0033a0", score="187/4 (18.2/20 ov, target 201)", won=False), dict(id="2", full="TIGERS", name="TIG", colour="ffcd00", score="200/6", won=False)])
TRAINS = [dict(at=NOW + 60 * n + 20, kind=kind, late=late, north=n % 2 == 1, to="SF") for n, kind, late in ((9, "LOCAL", 0), (24, "LIMITED", 4), (39, "EXPRESS", 0))]
CITIES = [dict(name=name, hour=hour, sky=sky, night=night, temp=temp, unit="F", weekday="SAT", half="PM", time24=f"{int(hour)}:30", time12=f"{int(hour) - 12}:30")
          for name, hour, sky, night, temp in (("MUMBAI", 20.5, "clear", True, 84), ("LONDON", 15.5, "cloud", False, 54))]


def holiday():
    """A photo for the memory scene: a beach, drawn here."""
    im = B.gradient((120, 200, 255), (255, 220, 170)).copy()
    d = ImageDraw.Draw(im)
    d.rectangle((0, 36, 63, 48), fill=(40, 140, 200))
    d.rectangle((0, 48, 63, 63), fill=(250, 220, 150))
    d.ellipse((44, 8, 56, 20), fill=B.SUN)
    d.polygon([(14, 52), (24, 30), (34, 52)], fill=B.CORAL)
    d.line((24, 30, 24, 60), fill=B.WHITE)
    return [im]


def doodle():
    """The picture that guests draw together: a heart."""
    grid = bytearray(B.PAINT ** 2)
    for y in range(B.PAINT):
        for x in range(B.PAINT):
            u, v = (x - B.PAINT / 2 + .5) / (B.PAINT * .36), (B.PAINT * .45 - y) / (B.PAINT * .36)
            if (u * u + v * v - 1) ** 3 - u * u * v ** 3 <= 0:
                grid[y * B.PAINT + x] = 1
    return grid


# ---------- one name for every picture ----------
def scenes():
    """File name: a function that draws the loop."""
    night, home = weather(night=True, hour=21.5), ["Alex", "Sam"]
    late = weather(night=True, hour=21.0, c=16)
    return {
        "music": lambda: B.scene_art(song("Paper Lanterns", "The Night Owls", ((255, 150, 90), (120, 40, 120), (255, 224, 130)))),
        "music-2": lambda: B.scene_art(song("Low Tide", "Harbour Lights", ((60, 200, 210), (20, 60, 130), (255, 244, 224)), 150)),
        "house": lambda: B.scene_house(weather(), home, caper="butterfly"),
        "house-party": lambda: B.scene_house(late, home, ["Mia", "Leo"], (255, 80, 160), "Paper Lanterns"),
        "sky": lambda: B.scene_sky(planes(), weather()),
        "flight": lambda: B.scene_flight(planes()),
        "sunrise": lambda: B.scene_sunrise(),
        "forecast": lambda: B.scene_forecast(weather(hour=7.5, sky="rain", c=14, temp=57, high=61, low=50, rain=80)),
        "goodnight": B.scene_goodnight,
        "trash": lambda: B.scene_trash("tonight", list(B.BINS)),
        "package": lambda: B.scene_package("New shoes", 1),
        "countdown": lambda: B.scene_countdown("Trip to Japan", 12),
        "leave": lambda: B.scene_leave("Dentist", 3, weather()),
        "focus": lambda: B.scene_focus("Alex", ("focus", 18, 1, .3), 3, 0),
        "trains": lambda: B.scene_trains("San Francisco", TRAINS),
        "cities": lambda: B.scene_cities(CITIES, False),
        "memory": lambda: B.scene_memory(holiday(), datetime.date(2023, 7, 14)),
        "fact": lambda: B.scene_fact(next(f for f in B.FACTS if "OCTOPUS" in f.upper()), False, False, 1),
        "worst-goose": lambda: B.scene_worst(B.worst_goose), "worst-pan": lambda: B.scene_worst(B.worst_pan), "worst-aliens": lambda: B.scene_worst(B.worst_aliens),
        "match": lambda: B.scene_match(MATCH, "live"),
        "goal": lambda: B.scene_goal(MATCH),
        "race": lambda: B.scene_f1_live(RACE),
        "tennis-score": lambda: B.scene_tennis_score(TENNIS),
        "cricket": lambda: B.scene_cricket(CRICKET, "live"),
        "message": lambda: B.scene_message("Best party ever!", "Mia", 2),
        "poll": lambda: B.scene_poll("What should we eat?", ["Pizza", "Sushi", "Tacos"], [3, 1, 2], False),
        "truths": lambda: B.scene_truths("Leo", ["I met a queen", "I ran a marathon", "I hate cheese"], [2, 1, 0], 1, False),
        "emoji": lambda: B.scene_storm(["heart", "fire", "heart", "party"]),
        "wheel": lambda: B.scene_spin("Mia", ["Pizza", "Sushi", "Tacos"]),
        "drawing": lambda: B.scene_drawing(doodle()),
        "game": lambda: B.scene_game([dict(name="Mia", score=42)]),
        "diwali": B.scene_diwali, "holi": B.scene_holi, "ganesh": B.scene_ganesh, "raksha": B.scene_raksha,
        "navratri": B.scene_navratri, "dussehra": B.scene_dussehra, "new-year": lambda: B.scene_new_year(0), "birthday": B.scene_family_birthday,
        "trippy": lambda: B.scene_trippy(3), "trippy-2": lambda: B.scene_trippy(5),
        # Scenes that the wall invents. The seed decides the colours.
        **{f"made-{n}": (lambda m=m, t=t: B.scene_made(dict(zip(("hero", "act", "place", "hat", "friend", "passing", "seed"), m)), weather(night=t))) for n, (t, *m) in enumerate((
            (False, "AVOCADO", "skate", "paris", "shades", "", "birds", 4), (True, "FOX", "guitar", "moon", "headphones", "cat", "star", 2),
            (False, "CORGI", "surf", "city", "", "", "", 9), (False, "PANDA", "balloons", "blossom", "bow", "", "", 3),
            (True, "ROBOT", "snail", "mushrooms", "crown", "", "", 5), (False, "DUCK", "dj", "candy", "cap", "", "", 8)), 1)},
        # The rest is the FUN list. fun_night_ops becomes night-ops, and so on.
        **{f.__name__[4:].replace("_", "-"): (lambda f=f: f(night if f.__name__ in LATE else weather())) for f in B.FUN if f.__name__ not in ("fun_office", "fun_camera")},  # those two show the words from personal.json
    }


LATE = ("fun_neon_drive", "fun_night_ops", "fun_ufo", "fun_campfire", "fun_frog", "fun_astronaut", "fun_lava_lamp", "fun_fireworks", "fun_tree", "fun_pumpkin")


# ---------- from lights to pictures ----------
def lights(frame, dot=DOT):
    """The 64 by 64 picture made bigger, with thin dark lines between the lights."""
    big = frame.resize((64 * dot, 64 * dot), Image.NEAREST)
    dim = big.point(lambda v: v * 72 // 100)
    mask = Image.new("L", (dot, dot), 0)
    ImageDraw.Draw(mask).line([(0, dot - 1), (dot - 1, dot - 1), (dot - 1, 0)], fill=255)
    tiled = Image.new("L", big.size)
    for x in range(0, big.width, dot):
        tiled.paste(mask, (x, 0))
    row = tiled.crop((0, 0, big.width, dot))
    for y in range(0, big.height, dot):
        tiled.paste(row, (0, y))
    big.paste(dim, (0, 0), tiled)
    return big


def save(name, frames, ms):
    """Write a GIF. All its pictures share one set of colours, which keeps it small and stops it from flickering."""
    strip = Image.new("RGB", (frames[0].width, frames[0].height * min(6, len(frames))))
    for n in range(min(6, len(frames))):
        strip.paste(frames[n * len(frames) // min(6, len(frames))], (0, n * frames[0].height))
    colours = strip.quantize(128, Image.MEDIANCUT)
    small = [f.quantize(palette=colours, dither=Image.Dither.NONE) for f in frames]
    path = os.path.join(OUT, name + ".gif")
    small[0].save(path, save_all=True, append_images=small[1:], duration=ms, loop=0, optimize=False, disposal=1)
    print(f"{name}.gif  {os.path.getsize(path) // 1024} KB")


def hero(all_scenes):
    """The big picture at the top of the README: three walls next to each other, each with a few scenes."""
    size, gap, edge = 64 * DOT, 22, 10  # edge is the black frame around the lights
    wide = 3 * (size + 2 * edge) + 4 * gap
    room = Image.new("RGB", (wide, size + 2 * edge + 2 * gap + 8), (255, 214, 64))
    d = ImageDraw.Draw(room)
    for n in range(3):
        x, y = gap + n * (size + 2 * edge + gap), gap
        d.rounded_rectangle((x + 5, y + 8, x + size + 2 * edge + 4, y + size + 2 * edge + 8), 16, fill=(222, 178, 40))  # a shadow
        d.rounded_rectangle((x, y, x + size + 2 * edge - 1, y + size + 2 * edge - 1), 16, fill=(34, 20, 58))
    frames = []
    for three in (("music", "house-party", "sky"), ("aquarium", "music-2", "diwali")):
        loops = [all_scenes[name]() for name in three]
        for i in range(0, B.FRAMES):
            im = room.copy()
            for n, loop in enumerate(loops):
                im.paste(lights(loop[i % len(loop)]), (gap + n * (size + 2 * edge + gap) + edge, gap + edge))
            frames.append(im)
    save("hero", frames, B.STEP_MS)


def picks(all_scenes):
    """How a loop of thirty pictures becomes the four that go to the newer Pixoo. Not a GIF, so that it can be studied."""
    loop = all_scenes["dog-fetch"]()
    chosen, _ = B.liveliest(loop, B.Pixoo.LOOP)
    wanted = [next(n for n, f in enumerate(loop) if f is c) for c in chosen]
    step, small = 80, 72
    im = Image.new("RGB", (10 * step + 8, 3 * step + 8), (255, 244, 224))
    d = ImageDraw.Draw(im)
    for n, f in enumerate(loop):
        x, y = 8 + n % 10 * step, 8 + n // 10 * step
        f = f.resize((small, small), Image.LANCZOS)
        if n in wanted:
            d.rounded_rectangle((x - 5, y - 5, x + small + 4, y + small + 4), 6, fill=(255, 92, 77))
        else:
            f = Image.blend(f, Image.new("RGB", f.size, (255, 244, 224)), .62)
        im.paste(f, (x, y))
    im.save(os.path.join(OUT, "picks.png"), optimize=True)
    print("picks.png")


def main():
    """Make what was asked for, or everything."""
    os.makedirs(OUT, exist_ok=True)
    all_scenes, wanted = scenes(), sys.argv[1:]
    for name, draw in all_scenes.items():
        if not wanted or name in wanted:
            loop = draw()
            save(name, [f.resize((64 * SMALL, 64 * SMALL), Image.NEAREST) for f in loop], getattr(loop, "ms", B.STEP_MS))
    if not wanted or "hero" in wanted:
        hero(all_scenes)
    if not wanted or "picks" in wanted:
        picks(all_scenes)


if __name__ == "__main__":
    main()
