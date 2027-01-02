"""What is the smoothest motion that the Pixoo can do? A small experiment, apart from the wall.

It tries faster playing, small pictures that arrive sooner, the custom channel of the Divoom app, and longer loops. The riskiest
one comes last. Run it on the Pi, next to board.py:  python3 motion_test.py
With a number from 1 to 4 it does only that test:  python3 motion_test.py 3
It pauses the wall, asks what you see, and starts the wall again. It changes no files of the wall.
"""
import base64, subprocess, sys, time

import board as B
from PIL import Image, ImageDraw

REST = 12  # seconds for the Pixoo to rest after each loop, like on the wall
SPEEDS = (("A", 150), ("B", 100), ("C", 60))  # milliseconds for each picture
LONGER = (8, 12, 16)  # pictures in a loop; the wall sends 4
SERVICE = "matrix-board"


def label(im, text):
    """A copy of the picture with a small sign in the corner, to tell the loops apart."""
    im = im.convert("RGB")
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 17, 12), (0, 0, 0))
    d.text((9, 6), text, (255, 255, 255), anchor="mm", font_size=12)
    return im


def whole_loop():
    """A GIF from the collection, or a scene of the wall: all its pictures, and how many milliseconds it takes."""
    for name in reversed(B.photos(B.FINDS)):
        try:
            frames = B.load_photo(name, B.FINDS)
        except Exception:
            continue  # a broken one; there are more
        if len(frames) >= 16 and B.burst(frames):
            return list(frames), len(frames) * getattr(frames, "ms", B.STEP_MS)
    frames = B.scene_trippy(3)
    return list(frames), len(frames) * B.STEP_MS


class Test:
    def __init__(self, cfg):
        self.pixoo, self.notes = B.Pixoo({**cfg, "moves": True}), []

    def note(self, line):
        self.notes.append(line)
        print("  " + line)

    def watch(self, seconds):
        """Wait, and say hello now and then. Raises if the Pixoo has restarted."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            time.sleep(min(5, max(.1, until - time.monotonic())))
            self.pixoo.command(Command="Channel/GetIndex")

    def load(self, name, frames, ms, size=64):
        """Send a loop the way the wall does, and note how long the pictures took."""
        frames, took = self.pixoo.dim(frames, "test"), []
        self.pixoo.command(Command="Draw/ResetHttpGifId")
        time.sleep(2)
        for n, im in enumerate(frames):  # never stop halfway
            im, began = im if size == 64 else im.resize((size, size), Image.BOX), time.monotonic()
            self.pixoo.command(Command="Draw/SendHttpGif", PicNum=len(frames), PicWidth=size, PicOffset=n, PicID=1,
                               PicSpeed=ms, PicData=base64.b64encode(im.tobytes()).decode())
            took.append(time.monotonic() - began)
        self.note(f"{name}: {len(frames)} pictures of {size}x{size} at {ms} ms, sent in {sum(took):.1f} s (slowest {max(took):.1f} s)")
        self.watch(REST)

    def judge(self, name):
        """What does it look like? True if it came up."""
        saw = ask(f"  Look at {name}.  1 = smooth   2 = a bit choppy   3 = very choppy   4 = flickers   5 = it is not up : ", "12345")
        self.note(f"{name}: " + {"1": "SMOOTH", "2": "a bit choppy", "3": "very choppy", "4": "flickers", "5": "NOT SHOWN"}[saw])
        return saw != "5"

    def speeds(self):
        """The same four pictures, faster and faster. True if the first one came up."""
        print("\nTest 1 of 4: the same picture at three speeds, A, B and C. Each takes about 20 seconds.")
        frames, _ = B.burst(B.scene_trippy(0))
        for name, ms in SPEEDS:
            self.load(name, [label(f, name) for f in frames], ms)
            if not self.judge(name) and name == "A":
                self.note("Even the usual way does not show, so the Pixoo itself is stuck. Nothing else was tried.")
                return False
        best = ask("  Which one did you like best?  1 = A   2 = B   3 = C   4 = all the same : ", "1234")
        self.note("Best speed: " + {"1": "A", "2": "B", "3": "C", "4": "all the same"}[best])
        return True

    def small(self):
        """Pictures with a quarter of the dots. Do they arrive sooner?"""
        print("\nTest 2 of 4: blocky pictures with a quarter of the dots, which may arrive faster.")
        frames, _ = B.burst(B.scene_trippy(0))
        self.load("S", [label(f, "S") for f in frames], 150, 32)
        if self.judge("S"):
            size = ask("  Does S fill the whole screen?  1 = yes   2 = no : ", "12")
            self.note("S " + ("fills the screen" if size == "1" else "does not fill the screen"))

    def channel(self):
        """The custom channel of the Divoom app."""
        print("\nTest 3 of 4: the custom channel. It needs 2 or 3 GIFs that you have put on a custom channel in the Divoom app.")
        if ask("  Are they there?  1 = yes   2 = no, skip this : ", "12") == "2":
            return self.note("Custom channel: skipped")
        input("  Press Return, then look at the Pixoo... ")
        time.sleep(2)
        try:
            self.pixoo.command(Command="Channel/SetIndex", SelectIndex=3)
        except B.Refused:
            return self.note("Custom channel: refused")
        self.watch(30)
        saw = ask("  What came up?  1 = my GIFs   2 = something else from Divoom   3 = nothing new : ", "123")
        self.note("Custom channel: " + {"1": "MY GIFS", "2": "something else", "3": "nothing new"}[saw])
        if saw == "1":
            self.judge("the custom channel")
            wait = ask("  Was there an hourglass?  1 = no   2 = a short one   3 = a long one : ", "123")
            self.note("Hourglass: " + {"1": "NONE", "2": "short", "3": "long"}[wait])

    def bundle(self):
        """A harmless knock: does it know several commands in one message?"""
        try:
            self.pixoo.ask(Command="Draw/CommandList", CommandList=[{"Command": "Channel/OnOffScreen", "OnOff": 1}] * 2)
            self.note("Bundles: it said yes")
        except B.Refused:
            self.note("Bundles: refused")
        time.sleep(3)

    def longer(self):
        """More and more pictures of one GIF."""
        print("\nTest 4 of 4: one GIF with 8, then 12, then 16 pictures. The hourglass gets longer each time.\nThe Pixoo may restart here. That does no harm, and the test then stops by itself.")
        frames, length = whole_loop()
        for count in LONGER:
            print(f"\n  {count} pictures, about {count * 1.5 + 2:.0f} seconds of hourglass...")
            some = [label(frames[n * len(frames) // count], str(count)) for n in range(count)]
            self.load(str(count), some, max(60, round(length / count / 10) * 10))
            if not self.judge(str(count)):
                return
            worth = ask("  Was it worth the longer hourglass?  1 = yes   2 = no : ", "12")
            self.note(f"{count} pictures: " + ("WORTH IT" if worth == "1" else "not worth it"))

    def run(self, only=""):
        self.pixoo.command(Command="Channel/OnOffScreen", OnOff=1)
        time.sleep(3)
        if only:
            return {"1": self.speeds, "2": self.small, "3": self.channel, "4": self.longer}[only]()
        if self.speeds():
            self.small()
            self.channel()
            self.bundle()
            self.longer()


def ask(question, allowed):
    """One of the allowed keys."""
    while True:
        key = input(question).strip()
        if len(key) == 1 and key in allowed:
            return key


def main(only=""):
    if only not in ("", "1", "2", "3", "4"):
        sys.exit("The number of the test is 1, 2, 3 or 4.")
    if not hasattr(B, "burst"):
        sys.exit("This needs the version of the wall with Smoother motion.")
    cfg = B.load()
    if not cfg["pixoo"]:
        sys.exit("The wall does not know the Pixoo yet.")
    print("Pausing the wall. It comes back by itself after 30 minutes, even if this phone or Mac loses the connection.")
    # First the alarm clock that starts the wall again, and only then the pause.
    subprocess.run(["sudo", "systemd-run", "--quiet", "--collect", "--on-active=30min", "systemctl", "start", SERVICE], check=True)
    test = Test(cfg)
    try:
        subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
        time.sleep(REST)
        test.run(only)
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as e:  # above all a Pixoo that went away
        why = getattr(e, "reason", e)
        test.note(f"Stopped, the Pixoo may have restarted: {type(why).__name__}, {why}")
    finally:
        print("\nStarting the wall again...")
        subprocess.run(["sudo", "systemctl", "start", SERVICE])
    print("\n----- send this to Claude -----")
    print("\n".join(test.notes).replace(cfg["pixoo"], "(the Pixoo)"))
    print("-------------------------------")


if __name__ == "__main__":
    main("".join(sys.argv[1:2]))
