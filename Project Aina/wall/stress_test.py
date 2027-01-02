"""How many pictures can a loop have before the Pixoo gives up, and how long does each take to load? A test that needs nobody to watch.

Loops of 4, 6, 8 and 12 pictures take turns, so that a bad spell hits all of them alike. Run it on the Pi, next to board.py:
    python3 stress_test.py       half an hour
    python3 stress_test.py 60    an hour
It pauses the wall, starts it again at the end, and carries on when the phone or Mac loses the connection. The result is also in stress-result.txt.
"""
import base64, os, signal, subprocess, sys, time

import board as B

COUNTS = (4, 6, 8, 12)
REST = 12  # seconds that each loop is up: the least the wall gives it
WAKE, MOST = 60, 6  # seconds to settle after a restart, and how many restarts are enough
SERVICE, ALARM = "matrix-board", "wall-comes-back"
RESULT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "stress-result.txt")


def say(line=""):
    """Print, and do not mind if nobody is connected any more."""
    try:
        print(line, flush=True)
    except OSError:
        pass


class Test:
    def __init__(self, cfg, minutes):
        self.pixoo, self.minutes = B.Pixoo({**cfg, "moves": True}), minutes
        self.loads = {n: [] for n in COUNTS}  # the seconds each loop took to arrive
        self.slowest = dict.fromkeys(COUNTS, 0)
        self.falls, self.ended = [], "ran to the end"

    def load(self, count, seed):
        """Send one loop the way the wall does."""
        frames = B.scene_trippy(seed)
        frames = self.pixoo.dim([frames[n * len(frames) // count] for n in range(count)], "test")
        began = time.monotonic()
        self.pixoo.command(Command="Draw/ResetHttpGifId")
        time.sleep(2)
        for n, im in enumerate(frames):
            start = time.monotonic()
            self.pixoo.command(Command="Draw/SendHttpGif", PicNum=count, PicWidth=64, PicOffset=n, PicID=1, PicSpeed=150,
                               PicData=base64.b64encode(im.tobytes()).decode())
            self.slowest[count] = max(self.slowest[count], time.monotonic() - start)
        self.loads[count].append(time.monotonic() - began)

    def watch(self, seconds):
        """Let it play, and say hello now and then. Raises if the Pixoo has restarted."""
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            time.sleep(min(4, max(.1, until - time.monotonic())))
            self.pixoo.command(Command="Channel/GetIndex")

    def recover(self):
        """Wait for the Pixoo to come back. False if it stays away for five minutes."""
        p = self.pixoo
        for _ in range(30):
            time.sleep(10)
            p.door, p.number, p.jumped = None, None, False
            try:
                p.ask(Command="Channel/GetIndex")
            except Exception:
                continue
            time.sleep(WAKE)
            p.number, p.jumped = None, False
            return True
        return False

    def alone(self):
        """The wall must not join in: at night it would switch the screen off. So stop it again if something has started it."""
        if subprocess.run(["systemctl", "is-active", "--quiet", SERVICE]).returncode == 0:
            say("  Something started the wall. Pausing it again...")
            subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
            time.sleep(REST)
            self.pixoo.command(Command="Channel/OnOffScreen", OnOff=1)
            time.sleep(3)

    def run(self):
        began, turn = time.monotonic(), 0
        self.pixoo.command(Command="Channel/OnOffScreen", OnOff=1)
        time.sleep(3)
        while time.monotonic() - began < self.minutes * 60:
            # Each round starts with another number, so none of them always follows the biggest.
            count = COUNTS[(turn + turn // len(COUNTS)) % len(COUNTS)]
            doing = "loading"
            try:
                self.alone()
                self.load(count, turn)
                doing = "playing"
                self.watch(REST)
                say(f"  {(time.monotonic() - began) / 60:4.1f} min   {count:2} pictures   {self.loads[count][-1]:4.1f} s to load   fine")
            except Exception as e:
                why = getattr(e, "reason", e)
                self.falls.append((count, doing))
                say(f"  {(time.monotonic() - began) / 60:4.1f} min   {count:2} pictures   RESTARTED while {doing} ({type(why).__name__}). Waiting for it...")
                if len(self.falls) >= MOST:
                    self.ended = f"stopped after {MOST} restarts"
                    return
                if not self.recover():
                    self.ended = "stopped, because the Pixoo did not come back. Unplug it for ten seconds"
                    return
            turn += 1

    def report(self):
        """The result as a few lines of text."""
        out = ["pictures  loops  average load  longest load  slowest picture  restarts"]
        for n in COUNTS:
            took, mine = self.loads[n], [doing for count, doing in self.falls if count == n]
            times = f"{sum(took) / len(took):10.1f} s {max(took):11.1f} s {self.slowest[n]:14.1f} s" if took else f"{'-':>12} {'-':>13} {'-':>16}"
            out.append(f"{n:8} {len(took):6} {times} {len(mine):9}" + (f"  ({', '.join(mine)})" if mine else ""))
        return "\n".join(out + [f"The test {self.ended}."])


def main(minutes="30"):
    if not minutes.isdigit() or not 1 <= int(minutes) <= 240:
        sys.exit("How many minutes? A number from 1 to 240.")
    cfg = B.load()
    if not cfg["pixoo"]:
        sys.exit("The wall does not know the Pixoo yet.")
    signal.signal(signal.SIGHUP, signal.SIG_IGN)  # carry on when the connection is lost
    B.LOG.say = lambda *_, **__: None  # it prints too, and a lost connection must not look like a restart
    test = Test(cfg, int(minutes))
    say(f"Pausing the wall for about {minutes} minutes. You can close this window; the result will be in stress-result.txt.\nCtrl-C stops early.\n")
    # First the alarm clock that starts the wall again whatever happens, and only then the pause.
    # An alarm from an earlier test must not go off in the middle of this one.
    subprocess.run(["sudo", "systemctl", "stop", ALARM + ".timer", "run-*.timer"], stderr=subprocess.DEVNULL)
    subprocess.run(["sudo", "systemd-run", "--quiet", "--collect", "--unit", ALARM, f"--on-active={int(minutes) + 15}min", "systemctl", "start", SERVICE], check=True)
    try:
        subprocess.run(["sudo", "systemctl", "stop", SERVICE], check=True)
        time.sleep(REST)
        test.run()
    except KeyboardInterrupt:
        test.ended = "was stopped by hand"
    except Exception as e:
        test.ended = f"stopped: {type(e).__name__}"  # no address in here
    finally:
        text = test.report()
        with open(RESULT, "w") as f:
            f.write(text + "\n")
        say("\nStarting the wall again...")
        subprocess.run(["sudo", "systemctl", "start", SERVICE])
        subprocess.run(["sudo", "systemctl", "stop", ALARM + ".timer"], stderr=subprocess.DEVNULL)
    say("\n----- send this to Claude -----\n" + text + "\n-------------------------------")


if __name__ == "__main__":
    main(*sys.argv[1:2])
