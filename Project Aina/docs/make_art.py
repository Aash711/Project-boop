#!/usr/bin/env python3
"""Makes the little pictures on the host page, and puts them into wall/board.py.

    python3 docs/make_art.py

They are the wall's own scenes with made-up names, all in one small PNG, so that the page needs a single file for them.
"""
import base64, io, os, re, textwrap

import make_images as M
from PIL import Image, ImageDraw

B = M.B
BOARD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "wall", "board.py")
WIDE = 8  # pictures in a row


def icon(back, rows, ink):
    """A picture of sixteen by sixteen big dots."""
    im = Image.new("RGB", (16, 16), back)
    B.sprite(ImageDraw.Draw(im), rows, (16 - max(map(len, rows))) // 2, (16 - len(rows)) // 2, ink)
    return [im.resize((64, 64), Image.NEAREST)]


SPEAKER = ["..wwwwww..", ".wwwwwwww.", "wwwwwwwwww", "wrwwbwwywg", "wwwwwwwwww", ".wwwwwwww.", "..wwwwww..", "", ".k.kk.kk.k"]
BOX = ["....ss....", "....ss....", "..ssssss..", "...ssss...", "....ss....", "", "kw......wk", "kw......wk", "kwwwwwwwwk", "kkkkkkkkkk"]
PULSE = [".rr....rr.", "rrrr..rrrr", "rrrrrrrrrr", "rrrwrrrrrr", "wwwwrwwwww", ".rrrwrrrr.", "..rrrrrr..", "...rrrr...", "....rr...."]


def pictures():
    """Name on the page: the loop, and which of its pictures to use (0 is the first, 1 the last)."""
    s, white = M.scenes(), (255, 255, 255)
    return {
        # one for each scene
        "art": (s["music"], .5), "dates": (s["birthday"], .5), "countdown": (s["countdown"], .5), "trash": (s["trash"], .5),
        "package": (s["package"], .5), "memory": (s["memory"], .2), "match": (s["match"], .3), "cricket": (s["cricket"], .5), "f1": (s["race"], .5), "pit": (s["pit-board"], .5),
        "tennis": (s["tennis-score"], .3), "trains": (s["trains"], .3), "house": (s["house"], .5), "sky": (s["sky"], .5), "flight": (s["flight"], .5),
        "fun": (s["dog-fetch"], .5), "cities": (s["cities"], .5), "game": (s["game"], .5), "message": (s["message"], .5), "trippy": (s["trippy"], .5),
        "facts": (s["worst-goose"], 0), "gifs": (s["cactus"], .5), "divoom": (lambda: B.scene_trippy(4), .5), "photos": (lambda: B.scene_picture(M.holiday()), 0), "guests": (s["drawing"], .5), "clock": (lambda: B.scene_clock(False), .5),
        "scan": (lambda: B.scene_scan("http://192.168.1.50:8080/g"), 0), "morning": (s["sunrise"], .6), "note": (lambda: B.scene_note("Dinner is on me", "Leo"), .7),
        "recap": (s["new-year"], .4),
        # and the tools
        "vote": (s["poll"], .5), "wheel": (s["wheel"], .9), "door": (s["emoji"], .5), "leave": (s["leave"], .3), "focus": (s["focus"], .5), "finds": (s["toaster"], .5),
        "times": (s["goodnight"], .5), "people": (s["house-party"], .5), "follow": (s["goal"], .5), "about": (s["fact"], .5),
        "google": (lambda: icon((93, 214, 240), SPEAKER, {"w": white, "b": (66, 133, 244), "r": (234, 67, 53), "y": (251, 188, 5), "g": (52, 168, 83), "k": B.PLUM}), 0),
        "backup": (lambda: icon((255, 130, 190), BOX, {"s": B.SUN, "w": white, "k": B.PLUM}), 0),
        "health": (lambda: icon((255, 244, 224), PULSE, {"r": B.CORAL, "w": white}), 0),
    }


def main():
    all_of_them = pictures()
    sheet = Image.new("RGB", (64 * WIDE, 64 * -(-len(all_of_them) // WIDE)))
    for n, (draw, when) in enumerate(all_of_them.values()):
        loop = draw()
        one = loop[min(len(loop) - 1, int(when * len(loop)))].convert("RGB").quantize(24, Image.MAXCOVERAGE, dither=Image.Dither.NONE).convert("RGB")
        sheet.paste(one, (n % WIDE * 64, n // WIDE * 64))
    out = io.BytesIO()
    sheet.quantize(256, Image.MAXCOVERAGE, dither=Image.Dither.NONE).save(out, "PNG", optimize=True)
    text = "\n".join(textwrap.wrap(base64.b64encode(out.getvalue()).decode(), 160))
    names = "\n".join(textwrap.wrap(" ".join(all_of_them), 150))
    with open(BOARD, encoding="utf-8") as f:
        code = f.read()
    new, found = re.subn(r'(?s)ART_NAMES = """.*?""".split\(\)\nART = base64\.b64decode\(""".*?"""\)', lambda _: f'ART_NAMES = """{names}""".split()\nART = base64.b64decode("""{text}""")', code)
    if found != 1:
        raise SystemExit("I could not find the place for the pictures in board.py")
    with open(BOARD, "w", encoding="utf-8") as f:
        f.write(new)
    print(len(all_of_them), "pictures,", len(out.getvalue()) // 1024, "KB")
    return sheet


if __name__ == "__main__":
    main()
