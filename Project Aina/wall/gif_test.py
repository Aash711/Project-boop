"""Can the Pixoo play a whole GIF by itself? A small experiment, apart from the wall.

The wall sends its pictures one by one, which is slow on a Pixoo 64 II. Here the Pi draws thirty pictures, packs them into one
GIF, and the Pixoo gets only a link to it. Run it on the Pi, next to board.py:  python3 gif_test.py
It pauses the wall, asks what you see, and starts the wall again. It changes no files of the wall.
"""
import http.server, io, subprocess, sys, threading, time

import board as B
from PIL import Image, ImageDraw

PORT = 8080  # the wall's own door, which is free while the wall is paused
LOOK, REST = 15, 12  # seconds to look at each test, and for the Pixoo to rest after it
SWAPS = 6
SERVICE = "matrix-board"


def drawing(seed, label):
    """One of the wall's own trippy scenes, with a big label to tell the tests apart."""
    frames = []
    for im in B.scene_trippy(seed):
        im = im.convert("RGB")
        d = ImageDraw.Draw(im)
        d.rectangle((20, 22, 43, 41), (0, 0, 0))
        d.text((32, 32), label, (255, 255, 255), anchor="mm", font_size=16)
        frames.append(im)
    return frames


def pack(frames, ms, colours=255):
    """One plain GIF: the same colours and the whole picture every time, so that even a simple player can show it."""
    sheet = Image.new("RGB", (64, 64 * len(frames)))
    for n, im in enumerate(frames):
        sheet.paste(im, (0, 64 * n))
    sheet = sheet.quantize(colours, dither=Image.Dither.NONE)
    flat = [sheet.crop((0, 64 * n, 64, 64 * n + 64)) for n in range(len(frames))]
    for n, im in enumerate(flat):  # two corners that always change keep Pillow from storing only a part of the picture
        for at in ((0, 0), (63, 63)):
            im.putpixel(at, n % 2)
    out = io.BytesIO()
    flat[0].save(out, "GIF", save_all=True, append_images=flat[1:], duration=ms, loop=0, optimize=False)
    return out.getvalue()


class Shelf(http.server.ThreadingHTTPServer):
    """Hands the GIFs to the Pixoo, and to nobody else."""
    daemon_threads = True

    def __init__(self, address, pixoo):
        self.pixoo, self.gifs, self.taken = pixoo, {}, {}
        super().__init__(address, Hand)


class Hand(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        raw = self.server.gifs.get(self.path)
        if not raw or self.client_address[0] != self.server.pixoo:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", "image/gif")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)
        self.server.taken[self.path] = time.monotonic()

    def log_message(self, *a):
        pass


class Test:
    def __init__(self, cfg):
        self.pixoo = B.Pixoo({**cfg, "moves": True})
        self.here = B.socket.socket(B.socket.AF_INET, B.socket.SOCK_DGRAM)
        self.here.connect((cfg["pixoo"], 9))  # sends nothing, but tells which of our addresses the Pixoo can reach
        self.home = self.here.getsockname()[0]
        self.here.close()
        self.shelf = Shelf((self.home, PORT), cfg["pixoo"])
        threading.Thread(target=self.shelf.serve_forever, daemon=True).start()
        self.notes, self.count = [], 0

    def note(self, line):
        self.notes.append(line)
        print("  " + line)

    def play(self, gif):
        """Tell the Pixoo where the GIF is. Returns in how many seconds it had fetched it, or None."""
        self.count += 1
        path = f"/{self.count}.gif"
        self.shelf.gifs[path] = gif
        began = time.monotonic()
        # Divoom's own code adds the ReturnCode for the newer model. The link has to be short, and http.
        # It may answer only after the download, so a slow answer is no sign of a restart here.
        self.pixoo.ask(Command="Device/PlayTFGif", FileType=2, FileName=f"http://{self.home}:{PORT}{path}", ReturnCode=0)
        self.pixoo.check()
        while path not in self.shelf.taken and time.monotonic() - began < 20:
            time.sleep(.2)
        return self.shelf.taken[path] - began if path in self.shelf.taken else None

    def watch(self, seconds):
        """Wait, and say hello now and then. Raises if the Pixoo has restarted."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            time.sleep(5)
            self.pixoo.command(Command="Channel/GetIndex")

    def usual(self, label):
        """Three pictures sent the way the wall does it. True if they come up: otherwise the other tests mean nothing."""
        print(f"\nChecking with pictures sent the usual way, labelled {label}...")
        frames = self.pixoo.dim(drawing(40, label), "test")
        self.pixoo.upload([frames[i] for i in (0, 10, 20)], 500)
        self.watch(REST)
        saw = ask(f"  Do you see a {label} in the middle?  1 = yes   2 = no : ", "12")
        self.note(f"Usual way {label}: " + {"1": "shown", "2": "NOT SHOWN"}[saw])
        return saw == "1"

    def attempt(self, n, how, before, count, colours):
        """One way to play a GIF. Returns what the person saw: 1 smooth, 2 choppy, 3 nothing."""
        print(f"\nTest {n}: {how}. Drawing and packing...")
        frames = self.pixoo.dim(drawing(40 + n, str(n)), "test")[::30 // count]  # no brighter than the wall ever is
        gif = pack(frames, B.STEP_MS * 30 // count, colours)
        before()
        took = self.play(gif)
        self.note(f"Test {n}: {len(frames)} pictures, {len(gif) // 1024} KB, " + (f"fetched in {took:.1f}s" if took is not None else "never fetched"))
        print(f"  Look at the Pixoo for {LOOK} seconds. A big {n} should be in the middle of a moving pattern.")
        self.watch(LOOK)
        saw = ask(f"  Do you see the {n}?  1 = yes, smooth   2 = yes, but choppy or odd   3 = no : ", "123")
        self.note(f"Test {n}: " + {"1": "SMOOTH", "2": "choppy or odd", "3": "not shown"}[saw])
        return saw

    def swaps(self):
        """Does it also survive one GIF after the other?"""
        print(f"\nIt plays! Now {SWAPS} GIFs in a row, about {SWAPS * 20 // 60 + 1} minutes. Count along on the Pixoo: A to {chr(64 + SWAPS)}.")
        for n in range(SWAPS):
            took = self.play(pack(self.pixoo.dim(drawing(60 + n, chr(65 + n)), "test"), B.STEP_MS))
            self.note(f"{chr(65 + n)}: " + (f"fetched in {took:.1f}s" if took is not None else "never fetched"))
            self.watch(LOOK)
        saw = ask("  Did all the letters come up?  1 = yes, smooth   2 = some, or choppy   3 = no : ", "123")
        self.note("In a row: " + {"1": "ALL SMOOTH", "2": "some, or choppy", "3": "not shown"}[saw])

    def run(self):
        self.pixoo.command(Command="Channel/OnOffScreen", OnOff=1)
        time.sleep(3)
        if not self.usual("X"):
            return self.note("Even the usual way does not show, so the Pixoo itself is stuck. Nothing else was tried.")
        nothing = lambda: None
        ways = (("a big GIF", nothing, 30, 255), ("a tiny GIF", nothing, 6, 15),
                ("a tiny GIF on the custom channel", lambda: self.pixoo.command(Command="Channel/SetIndex", SelectIndex=3), 6, 15))
        for n, way in enumerate(ways, 1):
            if self.attempt(n, *way) in "12":
                return self.swaps()
            print("  Resting...")
            time.sleep(REST)
        self.usual("Z")
        self.note("No GIF came up, so the wall stays as it is.")


def ask(question, allowed):
    """One of the allowed keys."""
    while True:
        key = input(question).strip()
        if key and key in allowed:
            return key


def main():
    cfg = B.load()
    if not cfg["pixoo"]:
        sys.exit("The wall does not know the Pixoo yet.")
    print("Pausing the wall. It comes back by itself after 20 minutes, even if this phone or Mac loses the connection.")
    # First the alarm clock that starts the wall again, and only then the pause.
    subprocess.run(["sudo", "systemd-run", "--quiet", "--collect", "--on-active=20min", "systemctl", "start", SERVICE], check=True)
    test = None
    try:
        subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
        time.sleep(REST)
        test = Test(cfg)
        test.run()
    except KeyboardInterrupt:
        print("\nStopped.")
    except Exception as e:  # above all a Pixoo that went away
        why = getattr(e, "reason", e)
        line = f"Stopped: {type(why).__name__}, {why}"
        test.note(line) if test else print(line)
    finally:
        if test:
            test.shelf.shutdown()
            test.shelf.server_close()
        print("\nStarting the wall again...")
        subprocess.run(["sudo", "systemctl", "start", SERVICE])
    if test:
        print("\n----- send this to Claude -----")
        print("\n".join(test.notes).replace(cfg["pixoo"], "(the Pixoo)").replace(test.home, "(the Pi)"))
        print("-------------------------------")


if __name__ == "__main__":
    main()
