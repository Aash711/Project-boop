"""Tests for Pit Wall. Run from the Project Flash folder:  python3 tests/test_pitwall.py

They need only Python. The voice test also needs gcc on Linux, and is skipped without it.
"""
import ctypes
import ipaddress
import json
import os
import pathlib
import random
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import build  # noqa: E402
import pitwall as P  # noqa: E402


def race(script, laps, folder=None):
    """Drive a made-up race at full speed, with a clock that only moves with the race."""
    clock = [0.0]
    e = P.Engine(folder, now=lambda: clock[0])
    demo = P.Demo(e)
    demo.SCRIPT = script
    demo.run(lambda: True, warm=99, laps=laps, clock=lambda dt: clock.__setitem__(0, clock[0] + dt))
    return e


class Coaching(unittest.TestCase):
    def test_finds_each_planted_mistake(self):
        cases = [({4: {"early": 26}}, 4, "Braked", "early"), ({7: {"early": 14}}, 7, "Braked", "early"),
                 ({9: {"slow": 10}}, 9, "km/h too slow", "apex"), ({2: {"slow": 9}}, 2, "One gear", "low"),
                 ({12: {"late": 34}}, 12, "Full throttle", "late"), ({1: {"late": 25}}, 1, "Full throttle", "late")]
        for fault, corner, *words in cases:
            with self.subTest(corner=corner):
                e = race([{}, {}, fault, {}], 4)
                lap = e.store.laps[2]
                rows = e.compare(lap, "best")[0]
                worst = max(rows, key=lambda r: r["loss"])
                self.assertEqual(worst["n"], corner)
                for w in words:
                    self.assertIn(w, worst["title"])
                # the corners must add up to the whole lap
                self.assertAlmostEqual(sum(r["loss"] for r in rows), (lap["ms"] - e.store.best["ms"]) / 1000, delta=.01)

    def test_race_start_is_not_a_reference(self):
        e = race([{}, {}, {}], 3)
        self.assertFalse(e.store.laps[0]["clean"])
        self.assertTrue(e.store.laps[1]["clean"])

    def test_flashback_leaves_one_tidy_lap(self):
        trace = P.Demo(P.Engine(None)).drive()
        rec, done = P.Recorder(1.5), None
        for part, lap, last in ((trace[:1500], 1, 0), (trace[1000:], 1, 0), (trace[:5], 2, int(trace[-1][1] * 1000) + 1)):
            for q in part:
                done = rec.add(tuple(q) + (0, 0), lap, last, False, False, 5280) or done
        pts, _, _, _, rewound = done
        self.assertTrue(rewound)
        self.assertTrue(all(a[0] < b[0] for a, b in zip(pts, pts[1:])))


class Race(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.e = race(P.Demo.SCRIPT, 6, cls.tmp)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_debrief_adds_up(self):
        for mode in ("best", "ideal", "rival"):
            d = self.e.debrief(None, mode)
            self.assertAlmostEqual(sum(r["loss"] for r in d["rows"]), (d["ms"] - d["refMs"]) / 1000, delta=.02)
            json.dumps(d)

    def test_laps_survive_a_restart(self):
        time.sleep(.5)
        again = P.Store(self.tmp, self.e.storeKey, 5280)
        self.assertEqual(again.best["ms"], self.e.store.best["ms"])

    def test_answers(self):
        e, lost = self.e, "didn't get that"
        expect = {"where am i losing time": "Corner 4", "why?": "quickest run", "what else": "Then corner", "what about turn 12?": "Corner 12",
                  "corner twenty two": "no corner 22", "who's behind me": "Brandt", "gap to the car in front": "Kovac", "should I box this lap?": "Ideal stop",
                  "box this lap": "Copy", "is it going to rain": "dry", "how are my tires": "wear", "how much fuel do we have": "Fuel",
                  "how many laps left": "laps to go", "where is Rivera faster": "Rivera", "how was that lap": "1:26", "any damage?": "car is good"}
        for q, want in expect.items():
            with self.subTest(q=q):
                self.assertIn(want, e.talk(q))
        self.assertIn(lost, e.talk("tell me a joke"))
        for q in expect:                                # with no data at all it must still reply
            self.assertTrue(P.Engine(None).talk(q))

    def test_wheel_buttons(self):
        e = self.e

        def press(mask):
            b = bytearray(45)
            P.HEADER.pack_into(b, 0, 2026, 25, 1, 0, 1, 3, 77, 0, 1, 1, 3, 255)
            b[29:33] = b"BUTN"
            struct.pack_into("<I", b, 33, mask)
            e.handle(bytes(b))
        e.talk("coach me")
        before = e.msgId
        press(1 << 20)
        press(1 << 20 | 1)                              # still held: must not ask twice
        press(0)
        self.assertEqual(e.msgId, before + 1)
        heard = [e.messages[-1]["heard"]]
        for _ in range(3):                              # the same button carries the conversation on
            press(1 << 20)
            press(0)
            heard.append(e.messages[-1]["heard"])
        self.assertEqual(heard, ["where am i losing time", "why", "what else", "why"])
        self.assertNotIn("didn't get", e.lastSaid)
        e.pressedAt -= 31                               # after a pause it starts again
        press(1 << 20)
        press(0)
        self.assertEqual(e.messages[-1]["heard"], "where am i losing time")
        press(1 << 25)
        self.assertEqual(e.level, "quiet")
        press(0)
        press(1 << 25)
        self.assertEqual(e.level, "coach")
        press(0)


class Safety(unittest.TestCase):
    def test_rubbish_never_raises(self):
        e = P.Engine(None)
        rng = random.Random(1)
        for _ in range(3000):
            n = rng.choice([0, 5, 29, 45, 753, 926, 1399, 1448, 1445, 1133, 1325, 1470, 269])
            b = bytearray(rng.getrandbits(8) for _ in range(n))
            if n >= 29:
                struct.pack_into("<HBBBBB", b, 0, 2026, 25, 1, 0, 1, rng.choice([0, 1, 2, 3, 4, 6, 7, 10, 16]))
            e.handle(bytes(b))
        e.view(), e.debrief(None, "best"), e.report()

    def test_packet_sizes_match_ea(self):
        ea = {2026: {0: 1325, 2: 1399, 4: 1470, 6: 1448, 7: 1445, 10: 1133, 16: 269},
              2025: {0: 1349, 2: 1285, 4: 1284, 6: 1352, 7: 1239, 10: 1041}}
        for fmt, sizes in ea.items():
            for pid, size in sizes.items():
                self.assertEqual(P.layout(pid, fmt)[2], size)

    def test_over_the_network(self):
        app = P.App(tempfile.mkdtemp())
        try:
            sock = app.open_udp()
        except OSError:
            self.skipTest("port %d is in use" % P.UDP_PORT)
        threading.Thread(target=app.listen, args=(sock,), daemon=True).start()
        demo, out, sent = P.Demo(P.Engine(None)), socket.socket(socket.AF_INET, socket.SOCK_DGRAM), 0
        for k in range(30):
            for p in demo.packets(1, [(demo.drive(), 0)] * 4, 5 + k / 60, [0] * 4, 3):
                out.sendto(p, ("127.0.0.1", P.UDP_PORT))
                sent += 1
            time.sleep(1 / 60)
        time.sleep(.3)
        out.close()
        self.assertEqual(app.real.total, sent)
        self.assertEqual(app.real.sizes, {})

    def test_siri_gets_a_quick_reply(self):
        app = P.App(tempfile.mkdtemp())
        web = P.Web(("127.0.0.1", 0), P.make_handler(app))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        base = "http://127.0.0.1:%d/talk?text=" % web.server_port
        start = time.time()
        self.assertEqual(urllib.request.urlopen(base + "radio%20check").read(), b"Loud and clear.")
        self.assertEqual(urllib.request.urlopen(base).read(), b"")
        self.assertLess(time.time() - start, 1)
        last = app.engine.view()["messages"][-1]
        self.assertTrue(last["say"] and last["radio"])  # the page speaks it
        web.shutdown()
        web.server_close()

    def test_button_opens_the_phone(self):
        app = P.App(tempfile.mkdtemp())
        e, clock = app.real, [0.0]
        e.now = lambda: clock[0]
        web = P.Web(("127.0.0.1", 0), P.make_phone_handler(app))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        base, got = "http://127.0.0.1:%d" % web.server_port, []

        def press():
            for mask in (1 << 20, 0):
                b = bytearray(45)
                P.HEADER.pack_into(b, 0, 2026, 25, 1, 0, 1, 3, 77, 0, 1, 1, 3, 255)
                b[29:33] = b"BUTN"
                struct.pack_into("<I", b, 33, mask)
                e.handle(bytes(b))

        def wait_on_phone():
            t = threading.Thread(target=lambda: got.append(urllib.request.urlopen(base + "/wait").read()), daemon=True)
            t.start()
            while not app.phones:
                time.sleep(.01)
            return t
        press()                                         # no phone: the usual conversation
        self.assertEqual(e.messages[-1]["heard"], "where am i losing time")
        before, t = e.msgId, wait_on_phone()
        time.sleep(3.5)                                 # long enough for a keep-alive
        press()
        t.join(2)
        self.assertTrue(got[-1].endswith(b"go") and e.view()["listening"])
        self.assertEqual(e.msgId, before)               # it stays quiet while you talk
        urllib.request.urlopen(base + "/talk?text=any%20damage").read()
        self.assertEqual(e.messages[-1]["heard"], "any damage")
        self.assertFalse(e.view()["listening"])
        t = wait_on_phone()                             # press, then say nothing
        press()
        t.join(2)
        clock[0] += P.LISTEN + 1
        press()
        self.assertIn(e.messages[-1]["heard"], ("where am i losing time", "why", "what else"))
        for path in ("/set?level=quiet", "/debrief", "/report", "/events"):
            with self.assertRaises(urllib.error.HTTPError):
                urllib.request.urlopen(base + path)     # a phone can't reach anything else
        web.shutdown()
        web.server_close()

    def test_built_file_is_up_to_date(self):
        self.assertEqual((ROOT / "pitwall.py").read_text(), build.build(), "run: python3 build.py")


class Mac(unittest.TestCase):
    """The Mac version, with a stand-in for Claude Code."""

    def app(self, mode=""):
        self.tmp = tempfile.mkdtemp()
        os.symlink(ROOT / "tests/fake_claude.py", self.tmp + "/claude")
        env = {"PATH": self.tmp + ":" + os.environ["PATH"], "FAKE_CLAUDE": mode, "FAKE_LOG": self.tmp + "/log", "ANTHROPIC_API_KEY": "never-use-this"}
        patch = unittest.mock.patch.dict(os.environ, env)
        patch.start()
        self.addCleanup(patch.stop)
        app = P.App(self.tmp + "/data", mac=True)
        self.addCleanup(app.claude.stop)
        self.wait(lambda: app.claude.state != "checking")
        return app

    def wait(self, test, seconds=8):
        end = time.time() + seconds
        while not test():
            self.assertLess(time.time(), end, "took too long")
            time.sleep(.01)

    def ask(self, app, words):
        n = app.engine.msgId
        app.question(words)
        self.wait(lambda: app.engine.msgId > n and not app.thinking)
        return app.engine.messages[-1]

    def test_claude_answers_open_questions(self):
        app = self.app()
        self.assertEqual(app.claude.state, "ready")
        m = self.ask(app, "should I be braver into the chicane")
        self.assertEqual(m["text"], "Turn 1. You asked: should I be braver into the chicane. Corner 4 at unknown.")
        self.assertEqual((m["heard"], m["urgent"]), ("should I be braver into the chicane", True))
        self.assertEqual(app.engine.topic, 4)           # so "why" works on a quick answer too
        self.assertTrue(self.ask(app, "radio check")["text"].startswith("Loud and clear"))     # instant, no Claude
        for i in range(2, 7):
            self.assertIn("Turn %d." % i, self.ask(app, "and then what number %d" % i)["text"])
        self.assertIn("Turn 1.", self.ask(app, "a fresh start please")["text"])                # a new process after 6
        log = [json.loads(x) for x in pathlib.Path(self.tmp, "log").read_text().splitlines()]
        self.assertEqual(len(log), 2)
        for x in log:
            self.assertEqual(x["keys"], [])             # an API key must never reach Claude Code
            self.assertEqual(x["args"][x["args"].index("--tools") + 1], "")

    def test_newest_question_wins(self):
        app = self.app()
        app.question("a slow one about setup")
        time.sleep(.1)
        m = self.ask(app, "a newer one about setup")
        time.sleep(1)
        self.assertIn("newer", m["text"])
        self.assertFalse([x for x in app.engine.messages if "slow" in x["text"]])

    def test_pit_wall_steps_in(self):
        for mode, state, note in (("limit", "ready", "limit"), ("signedout", "signin", "auth login"), ("api", "signin", "bills separately")):
            with self.subTest(mode):
                app = self.app(mode)
                self.assertEqual(self.ask(app, "tell me how worn these tyres are getting")["kind"], "answer")
                self.assertEqual(app.claude.state, state)
                self.assertIn(note, app.claude.note)
                self.assertFalse(app.claude.ready())
        app = self.app("hang")
        app.claude.WAIT = .3
        self.assertEqual(self.ask(app, "do we have any damage on this car")["text"], "No wing damage. The car is good.")

    def test_facts_are_complete_and_small(self):
        e = race([{}, {}, {7: {"early": 14}}, {}], 4)
        text = json.dumps(e.facts())
        self.assertLess(len(text), 14000)
        f = json.loads(text)
        self.assertEqual(f["session"], "Race")
        self.assertTrue(f["best_lap"] and f["last_laps"] and f["race_order"] and f["summary"]["tyres"])
        self.assertIn("Corner 7", [x["corner"] for x in f["work_on_next"]])

    def test_quick_questions(self):
        e = P.Engine(None)
        for words in ("gaps", "What's the gap ahead?", "how are my tyres", "Fuel?", "box this lap", "radio check", "Where am I losing time?", "how is my pace", "laps to go"):
            self.assertTrue(e.quick(words), words)
        for words in ("why", "why am I slow in corner 8", "should I box", "what else", "can I catch him", "are my tyres better than his"):
            self.assertFalse(e.quick(words), words)

    def test_button_opens_chrome(self):
        app = self.app()
        e, clock = app.real, [0.0]
        e.now = lambda: clock[0]
        self.assertFalse(app.open_mic())
        app.mic_alive()
        for mask in (1 << 20, 0):
            b = bytearray(45)
            P.HEADER.pack_into(b, 0, 2026, 25, 1, 0, 1, 3, 77, 0, 1, 1, 3, 255)
            b[29:33] = b"BUTN"
            struct.pack_into("<I", b, 33, mask)
            e.handle(bytes(b))
        self.assertTrue(e.view()["listening"])
        clock[0] = P.LISTEN - 1
        app.mic_alive(hearing=True)                     # still talking, so wait longer
        clock[0] = P.LISTEN + 1
        self.assertTrue(e.view()["listening"])
        clock[0] += 10
        e.flush()
        self.assertEqual(e.messages[-1]["heard"], "where am i losing time")
        n = e.msgId
        app.mic_alive(wake=True)                        # "hey engineer", then silence: say nothing
        clock[0] += 20
        e.flush()
        self.assertEqual((e.msgId, e.listenUntil), (n, 0))

    def test_who_may_reach_it(self):
        app = self.app()
        web = P.Web(("", 0), P.make_handler(app))
        threading.Thread(target=web.serve_forever, daemon=True).start()

        def code(host, path, post=False, **headers):
            r = urllib.request.Request("http://%s:%d%s" % (host, web.server_port, path), method="POST" if post else "GET", headers={k.replace("_", "-"): v for k, v in headers.items()})
            try:
                return urllib.request.urlopen(r, timeout=5).status
            except urllib.error.HTTPError as error:
                return error.code
        self.assertEqual(code("127.0.0.1", "/"), 200)
        self.assertEqual(code("127.0.0.1", "/claude", True), 200)
        self.assertEqual(code("127.0.0.1", "/ask?q=hi", True, Origin="https://example.com"), 403)
        self.assertEqual(code("127.0.0.1", "/talk?text=hi", Sec_Fetch_Site="cross-site"), 403)
        self.assertEqual(code("127.0.0.1", "/report", Host="evil.example:8080"), 403)
        ip = P.wifi_address()
        if ip and ipaddress.ip_address(ip).is_private:  # as an iPad at home sees it
            self.assertEqual(code(ip, "/"), 200)
            for path in ("/claude", "/mic", "/voice", "/say?text=hi"):
                self.assertEqual(code(ip, path, True), 403)
            with unittest.mock.patch.object(app, "question") as q:
                self.assertEqual(code(ip, "/ask?q=why%20so%20slow%20there", True), 200)
                q.assert_not_called()                   # only the Mac uses the owner's plan
        web.shutdown()
        web.server_close()


@unittest.skipUnless(sys.platform == "linux" and shutil.which("gcc"), "needs gcc on Linux")
class Voice(unittest.TestCase):
    def test_natural_voice_and_crash_guard(self):
        tmp, real = tempfile.mkdtemp(), ctypes.CDLL
        lib = os.path.join(tmp, "speech.so")
        subprocess.check_call(["gcc", "-shared", "-fPIC", "-w", "-o", lib, str(ROOT / "tests/fake_speech.c")])
        data = os.path.join(tmp, "data")
        a = P.App(data)
        a.try_voice()                                   # no Apple engine here: falls back, no crash marker left
        self.assertFalse(a.apple)
        self.assertFalse(os.path.exists(a.marker))
        ctypes.CDLL = lambda *args, **kw: real(lib)
        try:
            a.try_voice()
            self.assertIn("Jamie", a.voiceList[0][1])   # Premium first, robotic voices left out
            self.assertEqual(len(a.voiceList), 3)
            self.assertTrue(a.say("Box, box", True))
            self.assertTrue(os.path.exists(a.marker))   # as if a-Shell died right now
            b = P.App(data)
            self.assertEqual(b.voiceId, "")
            self.assertFalse(os.path.exists(b.marker))
        finally:
            ctypes.CDLL = real

    def test_spoken_words(self):
        self.assertEqual(P.spoken("1:26.748. You braked 20 m early at 96 km/h. P4."),
                         "1 26 point 7. You braked 20 metres early at 96 kilometres an hour. P 4.")


if __name__ == "__main__":
    unittest.main()
