"""Can the Pixoo keep the old scene up while the next one loads? A small experiment, apart from the wall.

Before each scene the wall resets the Pixoo's picture counter and waits two seconds. This finds out what the reset does to the
screen, and whether a scene also loads without it. Run it on the Pi, next to board.py:  python3 load_test.py
It pauses the wall, asks what you see, and starts the wall again. It changes no files of the wall.
"""
import base64, subprocess, sys, time

import board as B
from PIL import ImageDraw

REST = 12  # seconds for the Pixoo to rest after each scene, like on the wall
MORE = "EFGH"  # scenes in a row without a reset
SERVICE = "matrix-board"
SEEN = {"1": "hourglass the whole time", "2": "old scene first, then hourglass", "3": "OLD SCENE UNTIL THE NEW ONE", "4": "something else"}


def drawing(letter):
    """One of the wall's own trippy scenes in four pictures, with a big letter to tell them apart."""
    frames, ms = B.burst(B.scene_trippy(ord(letter)))
    out = []
    for im in frames:
        im = im.convert("RGB")
        d = ImageDraw.Draw(im)
        d.rectangle((20, 22, 43, 41), (0, 0, 0))
        d.text((32, 32), letter, (255, 255, 255), anchor="mm", font_size=16)
        out.append(im)
    return out, ms


class Test:
    def __init__(self, cfg):
        self.pixoo, self.notes, self.number = B.Pixoo({**cfg, "moves": True}), [], 0

    def note(self, line):
        self.notes.append(line)
        print("  " + line)

    def watch(self, seconds):
        """Wait, and say hello now and then. Raises if the Pixoo has restarted."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            time.sleep(min(5, max(.1, until - time.monotonic())))
            self.pixoo.command(Command="Channel/GetIndex")

    def reset(self):
        self.pixoo.command(Command="Draw/ResetHttpGifId")
        self.number = 0

    def load(self, letter):
        """Send a scene under the next number, and note how long each picture took."""
        frames, ms = drawing(letter)
        frames, took = self.pixoo.dim(frames, "test"), []
        self.number += 1
        for n, im in enumerate(frames):  # never stop halfway
            began = time.monotonic()
            self.pixoo.command(Command="Draw/SendHttpGif", PicNum=len(frames), PicWidth=64, PicOffset=n, PicID=self.number,
                               PicSpeed=ms, PicData=base64.b64encode(im.tobytes()).decode())
            took.append(time.monotonic() - began)
        self.note(f"{letter}: number {self.number}, pictures took " + ", ".join(f"{t:.1f}" for t in took) + " s")

    def shown(self, letter):
        """Did it come up?"""
        ok = ask(f"  Is {letter} up now, and moving?  1 = yes   2 = no : ", "12") == "1"
        self.note(f"{letter}: " + ("shown" if ok else "NOT SHOWN"))
        return ok

    def change(self, old, new, how):
        """Load a scene on top of another while the person watches. True if it came up."""
        print(f"\n{how}: {new} is going to load on top of {old}. Watch what happens BEFORE {new} comes up.")
        input("  Press Return, then look at the Pixoo... ")
        time.sleep(2)
        self.load(new)
        self.watch(3)
        if not self.shown(new):
            return False
        print("  And while it was loading?")
        saw = ask(f"  1 = hourglass the whole time   2 = {old} for a moment, then the hourglass   3 = {old} until {new} came   4 = something else : ", "1234")
        self.note(f"{new}, {how.lower()}: {SEEN[saw]}")
        self.watch(REST)
        return True

    def run(self):
        self.pixoo.command(Command="Channel/OnOffScreen", OnOff=1)
        time.sleep(3)
        print("\nFirst a scene the usual way, with an A...")
        self.reset()
        time.sleep(2)
        self.load("A")
        self.watch(REST)
        if not self.shown("A"):
            return self.note("Even the usual way does not show, so the Pixoo itself is stuck. Nothing else was tried.")

        print("\nStep 1: only the reset, and nothing after it for 8 seconds. Does A stay up?")
        input("  Press Return, then look at the Pixoo... ")
        time.sleep(2)
        self.reset()
        self.watch(8)
        saw = ask("  What is on the Pixoo?  1 = A, still moving   2 = A, but frozen   3 = an hourglass   4 = black or something else : ", "1234")
        self.note("Reset alone: " + {"1": "A STAYS AND MOVES", "2": "A stays, frozen", "3": "hourglass", "4": "black or something else"}[saw])

        if not self.change("A", "B", "Step 2, reset long before"):
            return self.note("The early reset does not work.")
        if not self.change("B", "C", "Step 3, no reset"):
            self.reset()  # leave it the way the wall expects
            return self.note("Without a reset nothing comes up, so the wall has to keep it.")
        if not self.change("C", "D", "Step 4, no reset again"):
            return self.note("It worked only once.")
        print(f"\nLast step: {', '.join(MORE)} in a row without a reset. About {len(MORE) * 20} seconds. Just count along.")
        for letter in MORE:
            self.load(letter)
            self.watch(REST)
        saw = ask("  Did all of them come up?  1 = yes   2 = some   3 = no : ", "123")
        self.note("In a row: " + {"1": "ALL SHOWN", "2": "some", "3": "none"}[saw])


def ask(question, allowed):
    """One of the allowed keys."""
    while True:
        key = input(question).strip()
        if len(key) == 1 and key in allowed:
            return key


def main():
    cfg = B.load()
    if not cfg["pixoo"]:
        sys.exit("The wall does not know the Pixoo yet.")
    if not hasattr(B, "burst"):
        sys.exit("This needs the version of the wall with Smoother motion.")
    print("Pausing the wall. It comes back by itself after 20 minutes, even if this phone or Mac loses the connection.")
    # First the alarm clock that starts the wall again, and only then the pause.
    subprocess.run(["sudo", "systemd-run", "--quiet", "--collect", "--on-active=20min", "systemctl", "start", SERVICE], check=True)
    test = Test(cfg)
    try:
        subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
        time.sleep(REST)
        test.run()
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as e:  # above all a Pixoo that went away
        why = getattr(e, "reason", e)
        test.note(f"Stopped: {type(why).__name__}, {why}")
    finally:
        print("\nStarting the wall again...")
        subprocess.run(["sudo", "systemctl", "start", SERVICE])
    print("\n----- send this to Claude -----")
    print("\n".join(test.notes).replace(cfg["pixoo"], "(the Pixoo)"))
    print("-------------------------------")


if __name__ == "__main__":
    main()
