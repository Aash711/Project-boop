#!/usr/bin/env python3
"""A party wall for a Divoom Pixoo 64, run on a Raspberry Pi: album art, planes, guest
pictures, a mini game, fun facts and little animations.

  python3 board.py setup     find the Pixoo and connect Spotify
  python3 board.py           run it; hosts open http://<pi>:8080, guests http://<pi>:8080/g
  python3 board.py service   print a systemd unit that starts it at boot

Images are sent to the Pixoo over Wi-Fi. A home-made board can fetch /frame.rgb
instead: 64*64*3 bytes, RGB, top-left first.
Needs: sudo apt install python3-pil

HOW IT WORKS
  1. Services (Spotify, Flights, Football, Weather...) each have a thread that asks the internet for news.
  2. Board.direct() runs every second and decides which kind of scene is up. Its rules are in order of importance.
  3. Board.draw() turns that kind of scene into a loop: a list of thirty 64 by 64 pictures.
     Every scene_... and fun_... function returns such a loop, and most of them only describe one picture, in paint().
  4. Pixoo.show() sends as little of it as it can: three or four pictures that stand for the whole loop, because every picture takes it a second or two.
  5. handler() is the web server: the host page, the guest page and what they send back.

WHERE TO FIND THINGS (search for the line of dashes)
  the people who live here, network, settings       names from personal.json, fetch(), config.json
  Spotify, flights, match day, cricket, trains...   one class for each service, next to the scenes that show it
  drawing                                           text, gradients and little helpers that every scene uses
  the party scenes to festivals                     the pictures themselves
  Pixoo 64                                          talking to the display
  the board                                         class Board: what is up, and why
  commands                                          setup, service and run

THE SCENE MAKER invents scenes out of HEROES, ACTS and PLACES. Add one entry to any of them, and it mixes with all the rest.
TO ADD A SCENE: write fun_something(w), where w is the weather, and add it to FUN with how well it suits the moment.
"""
import base64, calendar, copy, csv, datetime, functools, getpass, gzip, hashlib, hmac, io, ipaddress, itertools, json, math, os, random, re, secrets, shutil, signal, socket, sys, tempfile, threading, time, types, unicodedata, zipfile, zoneinfo
import http.client, urllib.error, urllib.parse, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageStat

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(HERE, "config.json")
MEDIA = os.path.join(HERE, "photos")
FINDS = os.path.join(HERE, "finds")  # waiting for the host to pick
ROLL = 300


# ---------- the people who live here ----------
def read_personal(path):
    """Names and dates that are nobody else's business live in personal.json, next to this file. See personal.example.json."""
    ours = {"names": ["Alex", "Sam"], "station": "San Francisco", "days": {}, "signs": ["ON CAMERA", "OFFICE DAY"], "dog": "BISCUIT"}
    try:
        with open(path) as f:
            told = json.load(f)
        names = [str(n).strip()[:12] for n in told.get("names", []) if str(n).strip()][:2]
        ours["names"] = names if len(names) == 2 else ours["names"]
        ours["dog"] = str(told.get("dog") or ours["dog"]).strip().upper()[:7]
        ours["station"] = str(told.get("station") or ours["station"])[:30]
        signs = [str(n).strip().upper()[:13] for n in told.get("signs", []) if str(n).strip()][:2]  # under the camera and office scenes
        ours["signs"] = signs if len(signs) == 2 else ours["signs"]
        for k, day in told.get("days", {}).items():
            when = datetime.date.fromisoformat(day["date"])
            ours["days"][k] = {"date": when, "text": str(day.get("text") or "").upper()[:15], "name": str(day.get("name") or "")[:7]}
    except FileNotFoundError:
        pass
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        print("personal.json could not be read in full:", repr(e), flush=True)
    return ours


OURS = read_personal(os.path.join(HERE, "personal.json"))
PICTURES = threading.Lock()  # one at a time, to spare the Pi's memory
PORT = 8080
REDIRECT = "http://127.0.0.1:8080/callback"
SETTINGS = {"mode": "auto", "flight": "", "lat": None, "lon": None,
            "client_id": "", "refresh_token": "", "pixoo": "", "animate": True, "moves": False, "clock24": False, "celsius": False,
            "message": "", "off": [], "house_facts": [], "family": [], "phones": {}, "birthdays": [], "countdowns": [], "tennis": [],
            "trash_day": None, "bins": {}, "trash_done": "", "trash_late": "", "packages": [], "leaving": [], "taken": {}, "called": {}, "voice": ["bed", "mix-fun", "mix-sports", "mix-travel", "mix-guests"], "cricket": ["India", "India Women"], "notes": [], "years": {},
            "wheels": ["Dinner: Biryani, Tacos, Pizza, Sushi, Pasta, Dosa", f"Dishes: {', '.join(OURS['names'])}", f"Movie pick: {', '.join(OURS['names'])}"],
            "wake": "07:00", "wake_weekend": "08:30", "sleep": "23:30", "routine": True, "bright": 80, "giphy_key": "",
            "topics": ["funny animals", "cute dog", "pixel art", "cozy", "football goal", "formula 1"], "every": 15, "guests": True, "approve": True,
            "scores": [], "pin": "",
            "wifi_name": "", "wifi_password": "", "transit_key": "", "station": OURS["station"], "trains": "both", "backed_up": "", "dark": False, "lively": False}
CODES = {"host": "hostcode", "wifi": "wifi"}  # codes that show for a minute. The host one still asks for the PIN.
# A few scenes that take turns under one name, so that one switch is enough for all of them.
MIXES = {"mix-fun": ("fun", "house", "trippy", "facts", "game"), "mix-sports": ("match", "cricket", "f1", "tennis"),
         "mix-travel": ("sky", "trains", "flight", "cities"), "mix-photos": ("photos", "memory", "guests"), "mix-guests": ("scan", "wifi")}
EMPTY = {"mix-sports": "No sports right now", "mix-photos": "No photos yet"}  # what to say when there is nothing to show
# The switches that Google Home can have, next to Party wall itself and the named photos. The host ticks the ones to keep.
VOICE = {"bed": "Wall bedtime", "mix-fun": "Wall fun", "mix-sports": "Wall sports", "mix-travel": "Wall travel", "mix-guests": "Wall guests",
         "mix-photos": "Wall photos", "house": "Wall living house", "next": "Wall next scene", "scan": "Wall guest code", "wifi": "Wall Wi-Fi code", "host": "Wall host code"}
NAMED, FRAMED = 10, 1800  # how many photos can have a name to ask for them by, and how many seconds such a photo stays up
# Never part of a backup: a lost file should not open any doors.
PRIVATE = ("phones", "client_id", "refresh_token", "giphy_key", "transit_key", "wifi_name", "wifi_password", "pin", "pixoo", "backed_up", "dark")
# Aircraft broadcast three-letter airline codes; tickets use two.
AIRLINES = {"AA": "AAL", "AC": "ACA", "AF": "AFR", "AI": "AIC", "AS": "ASA", "B6": "JBU",
            "BA": "BAW", "DL": "DAL", "EK": "UAE", "EY": "ETD", "F9": "FFT", "HA": "HAL",
            "KL": "KLM", "LH": "DLH", "NK": "NKS", "QR": "QTR", "SQ": "SIA", "UA": "UAL",
            "VS": "VIR", "WN": "SWA", "6E": "IGO"}

GLYPHS = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-:?!'.,&/+",
    ("25755 65656 34443 65556 74647 74644 34553 55755 72227 11152 55655 44447 57755 "
     "65555 25552 65644 25563 65655 34216 72222 55557 55552 55775 55255 55222 71247 "
     "75557 26227 61247 61216 55711 74616 34757 71122 75757 75716 00700 02020 61202 22202 22000 00002 00024 25253 11244 02720").split()))
WHITE, BLUE, ORANGE, YELLOW, PINK = (255, 255, 255), (95, 208, 255), (255, 179, 71), (255, 217, 92), (255, 143, 168)


# ---------- network ----------
# Everything that leaves the house goes through fetch() (the internet) or post_whole() (the Pixoo), always with a time limit.
class Log:
    """What went wrong and when, for the service's own log and as a small CSV file that opens in any spreadsheet."""
    COLUMNS = ("time", "part", "event", "showing", "pictures", "light_percent", "minutes_up", "pictures_sent", "careful_level", "moving_scenes")
    FULL = 1_000_000

    def __init__(self):
        self.path, self.cfg, self.lock, self.last = None, {}, threading.Lock(), {}

    def say(self, part, event, **more):
        """Print a line, and add it to the CSV file unless it just said the same."""
        event = " ".join(str(event).split())[:300]
        for k in PRIVATE:  # an error message must never carry a key out
            v = self.cfg.get(k)
            if isinstance(v, str) and len(v) >= 6 and k != "pixoo" and k != "backed_up":
                event = event.replace(v, "***").replace(urllib.parse.quote_plus(v), "***")
        print(f"{part}: {event}", flush=True)
        now = time.time()
        with self.lock:
            if not self.path or self.last.get(part, ("", 0))[0] == event and now - self.last[part][1] < 600:
                return  # the same trouble again: one line every ten minutes will do
            self.last[part] = (event, now)
            try:
                if os.path.exists(self.path) and os.path.getsize(self.path) > self.FULL:
                    os.replace(self.path, self.path + ".old")
                new = not os.path.exists(self.path)
                with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", newline="") as f:
                    w = csv.writer(f)
                    if new:
                        w.writerow(self.COLUMNS)
                    w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), part, event] + [more.get(c, "") for c in self.COLUMNS[3:]])
            except OSError as e:
                print("log:", e, flush=True)


LOG = Log()


def figure(x, spare=None):
    """A number from somebody else's data, or the spare when it is not one."""
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) and abs(x) < 1e9 else spare


def fetch(url, data=None, headers=None, limit=5_000_000):
    """Return (status, body, headers). HTTP errors are returned, not raised."""
    body = data if isinstance(data, bytes) else urllib.parse.urlencode(data).encode() if data else None
    req = urllib.request.Request(url, body, {"User-Agent": "matrix-board/1.0", "Accept-Encoding": "gzip", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            body = r.read(limit)
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.GzipFile(fileobj=io.BytesIO(body)).read(limit)
            return r.status, body, r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(10_000), e.headers


NO_ANSWER = OSError, http.client.HTTPException  # no connection, too slow, or cut off halfway
WHO = {"music": "Spotify", "flights": "The plane tracker", "weather": "The weather service", "football": "The football scores", "tennis": "The tennis scores",
       "f1": "The Formula 1 scores", "cricket": "The cricket scores", "trains": "The train times"}


def in_words(name, e):
    """Trouble with a service, the way the host page says it. The log keeps the technical words."""
    if isinstance(e, RuntimeError):  # one of our own, so it is clear already
        return str(e)
    return f"{WHO[name]} did not answer, trying again soon" if isinstance(e, NO_ANSWER) else f"{WHO[name]} sent something the wall cannot read"


def post_whole(url, body):
    """POST in one piece. Python normally sends the headers and the body apart, and the newer Pixoo now and then
    reads a request before its second half is there, and refuses it."""
    to = urllib.parse.urlsplit(url)
    head = (f"POST {to.path} HTTP/1.1\r\nHost: {to.netloc}\r\nContent-Type: application/json\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode()
    try:
        line = socket.create_connection((to.hostname, to.port or 80), timeout=15)
    except OSError as e:
        raise urllib.error.URLError(e) from e
    with line:
        line.sendall(head + body)
        answer = http.client.HTTPResponse(line, method="POST")
        answer.begin()
        return answer.status, answer.read(100_000)


# ---------- settings ----------
# Settings live in config.json. The host page changes them, and save() writes them so that a power cut cannot spoil them.
def load():
    """The settings; or the copy from the save before, if a power cut spoiled the newest file."""
    spoiled = None
    for path in (CONFIG, CONFIG + ".bak"):
        try:
            with open(path) as f:
                cfg = {**copy.deepcopy(SETTINGS), **json.load(f)}
            if spoiled:
                print("The newest settings were damaged, so the wall is using the ones from the save before.", flush=True)
                save(cfg)
            return cfg
        except FileNotFoundError:
            pass
        except (ValueError, TypeError) as e:
            spoiled = e
    if spoiled:
        raise spoiled
    return copy.deepcopy(SETTINGS)


def liven(cfg):
    """Once only: take the plain scenes out of the auto mix. True if something changed, and what the host picks later stays."""
    if cfg["lively"] is True and "facts" in cfg["off"]:  # an earlier version took the facts out too
        cfg["off"], cfg["lively"] = [k for k in cfg["off"] if k != "facts"], 2
        return True
    if cfg["lively"]:
        return False
    cfg["off"], cfg["lively"] = [k for k in SCENES if k in cfg["off"] or k in PLAIN], 2
    return True


def save(cfg):
    """Write the settings so that a power cut at any moment leaves a good file: a new one first, then swap."""
    tmp = CONFIG + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(cfg, f, indent=1)
        f.flush()
        os.fsync(f.fileno())  # really on the card before it takes the old one's place
    try:
        with open(CONFIG) as f:
            if not isinstance(json.load(f), dict):  # only a good file may become the spare
                raise ValueError
        os.replace(CONFIG, CONFIG + ".bak")
    except (OSError, ValueError):
        pass
    os.replace(tmp, CONFIG)


def clean_flight(s):
    """A flight number without spaces or odd characters."""
    return re.sub(r"[^A-Z0-9]", "", str(s).upper())[:8]


# ---------- Spotify ----------
# Spotify only tells us what is playing. The wall cannot start or stop music.
class Spotify:
    """What is playing, and its cover."""
    TOKEN = "https://accounts.spotify.com/api/token"
    NOW = "https://api.spotify.com/v1/me/player/currently-playing?additional_types=track,episode"

    def __init__(self, cfg, lock):
        self.cfg, self.lock = cfg, lock
        self.access, self.expires = None, 0
        self.track, self.cover, self.cover_url, self.error = None, None, None, ""

    def refresh(self):
        """Get a new pass for the next hour."""
        code, body, _ = fetch(self.TOKEN, {"grant_type": "refresh_token",
            "refresh_token": self.cfg["refresh_token"], "client_id": self.cfg["client_id"]})
        if code != 200:
            raise RuntimeError(f"Spotify sign-in failed ({code}); run setup again if this continues")
        d = json.loads(body)
        self.access, self.expires = d["access_token"], time.time() + d["expires_in"] - 60
        if d.get("refresh_token"):  # Spotify may replace it each time
            with self.lock:
                self.cfg["refresh_token"] = d["refresh_token"]
                save(self.cfg)

    def poll(self):
        """Update what is playing. Returns seconds to wait before the next poll."""
        if not self.cfg["refresh_token"]:
            self.error = "Spotify is not connected"
            return 30
        # Spotify's key works for about an hour.
        if time.time() > self.expires:
            self.refresh()
        code, body, head = fetch(self.NOW, headers={"Authorization": f"Bearer {self.access}"})
        # 429: we asked too often, and it says how long to wait. 401: time for a new key. 204: nothing is playing.
        if code == 429:
            return int(head.get("Retry-After") or 30) + 1
        if code == 401:
            self.expires = 0
            return 2
        if code == 204:
            self.track, self.error = None, ""
            return 5
        if code != 200:
            raise RuntimeError(f"Spotify answered {code}")
        d = json.loads(body)
        item = d.get("item")
        if not item:
            self.track, self.error = None, ""
            return 5
        images = (item.get("album") or {}).get("images") or item.get("images") or []
        # The smallest image that is still sharper than the board.
        big = [i for i in images if (i.get("width") or 0) >= 128] or images
        url = min(big, key=lambda i: i.get("width") or 0)["url"] if big else None
        asked = time.time()
        # The cover is only fetched when it is another one.
        cover, known = self.cover, self.cover_url
        if url != known:
            cover, known = None, None
            if url:
                code, raw, _ = fetch(url)
                if code == 200:
                    known = url
                    try:
                        cover = Image.open(io.BytesIO(raw)).convert("RGB").resize((64, 64), Image.LANCZOS)
                    except (OSError, ValueError, SyntaxError):  # a spoiled cover should not hide the song
                        LOG.say("spotify", "a cover could not be read")
        track = {"title": str(item.get("name") or ""), "playing": bool(d.get("is_playing")),
                 "artist": ", ".join(str(a["name"]) for a in item.get("artists") or [] if a.get("name")),
                 "at": figure(d.get("progress_ms"), 0) / 1000, "seen": asked,
                 "length": figure(item.get("duration_ms"), 0) / 1000}
        with self.lock:  # all at once: a new cover with the old title would look like one more new song
            self.cover, self.cover_url, self.track, self.error = cover, known, track, ""
        return 5

    def playing(self):
        """True while music plays. Old news does not count."""
        t = self.track
        return bool(t and t["playing"] and time.time() - t["seen"] < 90)


# ---------- flights ----------
# Planes come from a public tracker. One flight can be followed across the world; the others are the ones near home.
def km(a, b):
    """The distance between two (latitude, longitude) points over the globe."""
    la, lo, lb, mo = map(math.radians, (*a, *b))
    h = math.sin((lb - la) / 2) ** 2 + math.cos(la) * math.cos(lb) * math.sin((mo - lo) / 2) ** 2
    return 12742 * math.asin(min(1, math.sqrt(h)))


class Flights:
    """One flight to follow, and the planes overhead."""
    PLANES = "https://api.adsb.lol/v2"
    ROUTES = "https://api.adsbdb.com/v0/callsign/"
    RADIUS_KM = 45

    def __init__(self, cfg):
        self.cfg = cfg
        self.code, self.route, self.route_at, self.plane, self.seen = "", None, 0, None, 0
        self.near, self.near_at, self.error = [], 0, ""
        self.routes = {}  # callsign: where it is going, looked up once

    @staticmethod
    def tidy(p):
        """A plane with sound numbers, or None."""
        if not isinstance(p, dict) or figure(p.get("lat")) is None or figure(p.get("lon")) is None:
            return None
        alt = p.get("alt_baro")
        return {**p, "alt_baro": alt if alt == "ground" else figure(alt), "gs": figure(p.get("gs")), "track": figure(p.get("track"))}

    @staticmethod
    def tidy_route(route):
        """A route with two real airports, or None."""
        ends = [route.get(k) for k in ("origin", "destination")] if isinstance(route, dict) else [None]
        if not all(isinstance(e, dict) and isinstance(e.get("iata_code"), str) and None not in (figure(e.get("latitude")), figure(e.get("longitude"))) for e in ends):
            return None
        return {**route, "callsign_icao": route.get("callsign_icao") if isinstance(route.get("callsign_icao"), str) else ""}

    def callsign(self):
        """The code to look for: from the route if known, else from the airline table."""
        if self.route and self.route.get("callsign_icao"):
            return self.route["callsign_icao"]
        two = AIRLINES.get(self.code[:2])
        return two + self.code[2:] if two and self.code[2:].isdigit() else self.code

    def poll_one(self):
        """Find the flight the host wants to follow."""
        code = clean_flight(self.cfg["flight"])
        if code != self.code:
            self.code, self.route, self.route_at, self.plane, self.seen = code, None, 0, None, 0
        if not code:
            return
        if not self.route and time.time() - self.route_at > 900:
            self.route_at = time.time()
            status, body, _ = fetch(self.ROUTES + code)
            if status == 200:
                found = json.loads(body)["response"]
                self.route = self.tidy_route(found.get("flightroute")) if isinstance(found, dict) else None
        status, body, _ = fetch(f"{self.PLANES}/callsign/{self.callsign()}")
        if status != 200:
            raise RuntimeError("The plane tracker is busy, so planes can be a few minutes old" if status == 429 else f"Flight data answered {status}")
        planes = [p for p in map(self.tidy, json.loads(body).get("ac") or []) if p]
        if planes:
            self.plane, self.seen = planes[0], time.time()
        self.error = ""

    def poll_near(self):
        """Find the planes around the house, nearest first."""
        lat, lon = self.cfg["lat"], self.cfg["lon"]
        if lat is None or lon is None:
            return
        status, body, _ = fetch(f"{self.PLANES}/point/{lat}/{lon}/{math.ceil(self.RADIUS_KM / 1.852)}")
        if status != 200:
            raise RuntimeError("The plane tracker is busy, so planes can be a few minutes old" if status == 429 else f"Flight data answered {status}")
        out = []
        for p in map(self.tidy, json.loads(body).get("ac") or []):
            if not p or p["alt_baro"] == "ground":
                continue
            d = km((lat, lon), (p["lat"], p["lon"]))
            if d <= self.RADIUS_KM:
                east = ((p["lon"] - lon + 180) % 360 - 180) * math.cos(math.radians(lat)) * 111.32
                out.append({"d": d, "x": east, "y": (p["lat"] - lat) * 110.57,
                            "track": p.get("track"), "alt": p.get("alt_baro"),
                            "name": str(p.get("flight") or p.get("r") or "").strip()})
        out.sort(key=lambda p: p["d"])
        for p in out[:3]:
            name = p["name"].upper()
            if re.fullmatch(r"[A-Z]{3}\d[A-Z0-9]{0,4}", name):
                if name not in self.routes:
                    self.routes[name] = self.look_up(name)
                p.update(self.routes[name])
        if len(self.routes) > 500:
            self.routes.clear()
        self.near, self.near_at, self.error = out, time.time(), ""

    def look_up(self, name):
        """The ticket number and destination for a callsign, or nothing if unknown."""
        try:
            status, body, _ = fetch(self.ROUTES + name)
            route = json.loads(body)["response"]["flightroute"] if status == 200 else None
            return {"code": str(route.get("callsign_iata") or name), "to": str(route["destination"]["iata_code"]),
                    "city": str(route["destination"].get("municipality") or "")} if route else {}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def trip(self):
        """(fraction flown, km left) or None."""
        if not (self.route and self.plane):
            return None
        me = (self.plane["lat"], self.plane["lon"])
        a, b = (km(me, (e["latitude"], e["longitude"])) for e in (self.route["origin"], self.route["destination"]))
        return (a / (a + b) if a + b else 0), b


# ---------- drawing ----------
# Everything is drawn on pictures of 64 by 64 with a font of 3 by 5 pixels. (0, 0) is the top left corner.
@functools.lru_cache(maxsize=512)
def stencil(text, k):
    """The shape of a word, k dots to a pixel. Drawing letter by letter was most of the Pi's work,
    and a scene writes the same few words thirty times, so each word is cut out once and kept."""
    im = Image.new("L", (len(text) * 4 * k, 5 * k))
    d = ImageDraw.Draw(im)
    for n, ch in enumerate(text):
        for row, bits in enumerate(GLYPHS.get(ch, "00000")):
            for column in range(3):
                if int(bits) & (4 >> column):
                    x, y = (n * 4 + column) * k, row * k
                    d.rectangle((x, y, x + k - 1, y + k - 1), fill=255)
    return im


def write(d, s, x, y, colour, k=1):
    """Write in the 3 by 5 pixel font, k times as large, from (x, y) at the top left."""
    if s := str(s).upper():
        d.bitmap((x, y), stencil(s, k), fill=colour)


def centre(d, s, y, colour, k=1):
    """Write a line in the middle."""
    write(d, s, (64 - (len(s) * 4 - 1) * k) // 2, y, colour, k)


def blank(colour=(0, 0, 0)):
    """An empty picture, and the pen to draw on it."""
    im = Image.new("RGB", (64, 64), colour)
    return im, ImageDraw.Draw(im)


# Each scene is a list of images that loops smoothly. The Pixoo plays the loop itself,
# so the Pi only sends a new one when something changes.
FRAMES, STEP_MS = 30, 100
TURN = 2 * math.pi


def mix(a, b, t):
    """A colour between a (t = 0) and b (t = 1)."""
    return tuple(round(x + (y - x) * t) for x, y in zip(a, b))


def plain(text):
    """Text reduced to what the pixel font can draw."""
    text = unicodedata.normalize("NFKD", ("" if text is None else str(text)).replace("\u2019", "'").replace("\u2018", "'")).upper()
    return " ".join("".join(c if c in GLYPHS or c == " " else "" for c in text).split())


SKIES = ((0, (4, 6, 26), (22, 22, 66)), (5, (12, 14, 48), (70, 40, 96)), (6.5, (52, 60, 130), (255, 132, 84)),
         (9, (36, 120, 214), (150, 212, 250)), (16, (36, 112, 206), (160, 214, 246)),
         (18.5, (70, 44, 120), (255, 120, 60)), (20.5, (12, 12, 48), (76, 34, 92)), (24, (4, 6, 26), (22, 22, 66)))


def sky_at(hour, height):
    """A gradient for the time of day, and whether it is dark enough for stars."""
    for (h0, a0, b0), (h1, a1, b1) in zip(SKIES, SKIES[1:]):
        if h0 <= hour <= h1:
            t = (hour - h0) / (h1 - h0)
            top, low = mix(a0, a1, t), mix(b0, b1, t)
            break
    im, d = blank()
    for y in range(height):
        d.line((0, y, 63, y), fill=mix(top, low, y / (height - 1)))
    return im, hour < 6 or hour > 19.5


STARS = [(random.Random(n).randrange(64), random.Random(n + 99).randrange(46)) for n in range(34)]


def stars(d, i, below):
    """Twinkling stars, down to a certain line."""
    for n, (x, y) in enumerate(STARS):
        if y >= below:
            continue
        glow = .35 + .65 * (.5 + .5 * math.sin(TURN * (i / FRAMES * (1 + n % 2) + n * .37)))
        d.point((x, y), fill=mix((30, 34, 80), (255, 250, 225), glow))


def lines_of(text, most, width=15):
    """All of the text in up to `most` lines that stay still. Extras like (feat. X) go first if it is too long."""
    def fold(t):
        out = [""]
        for w in plain(t).split():
            while len(w) > width:  # a very long word breaks where the line ends
                if out[-1]:
                    out.append("")
                out[-1], w = w[:width], w[width:]
                out.append("")
            if len(out[-1]) + len(w) + bool(out[-1]) > width:
                out.append("")
            out[-1] = (out[-1] + " " + w).strip()
        return [x for x in out if x]
    short = re.sub(r"\s*[(\[].*?[)\]]|\s+-\s.*$", "", text).strip()
    whole = fold(text)
    if len(whole) > most and fold(short):
        whole = fold(short)
    if len(whole) > most:
        whole = whole[:most]
        whole[-1] = whole[-1][:width - 2].rstrip() + ".."
    return whole


def scene_art(sp):
    """The album cover with a turning record, the title and how far the song is."""
    t = sp.track
    if not t:
        im, d = blank((12, 8, 20))
        d.ellipse((17, 9, 47, 39), fill=(28, 26, 34), outline=(60, 56, 70))
        d.ellipse((28, 20, 36, 28), fill=PINK)
        centre(d, "NO MUSIC", 48, WHITE)
        return [im]
    cover = sp.cover or Image.new("RGB", (64, 64), (90, 60, 140))
    back = ImageEnhance.Brightness(cover.filter(ImageFilter.GaussianBlur(9))).enhance(.42)
    accent = accent_of(cover)
    title = lines_of(t["title"], 4)
    artist = lines_of(t["artist"], max(1, min(2, 5 - len(title))))
    top = 58 - 6 * (len(title) + len(artist))  # the more words, the smaller the record
    size = min(38, top - 4)
    small = cover.resize((size, size), Image.LANCZOS)
    at = t["at"] + (time.time() - t["seen"] if t["playing"] else 0)
    done = min(1, max(0, at / t["length"])) if t["length"] else 0
    radius = size // 2
    cx, cy = 62 - radius, 2 + radius
    out = []
    for i in range(FRAMES if t["playing"] else 1):
        im = back.copy()
        d = ImageDraw.Draw(im)
        # The record looks the same after half a turn, so a loop of only four pictures still spins evenly.
        half = 180 * i / FRAMES
        d.ellipse((cx - radius, cy - radius, cx + radius, cy + radius), fill=(20, 19, 24), outline=(74, 70, 84))
        for ring in range(radius - 2, 6, -3):
            box = (cx - ring, cy - ring, cx + ring, cy + ring)
            d.ellipse(box, outline=(46, 43, 54))
            for side in (0, 180):  # light catching the grooves
                a = half + side
                d.arc(box, a, a + 40, fill=mix((46, 43, 54), mix(accent, WHITE, .4), .85))
        d.ellipse((cx - 5, cy - 5, cx + 5, cy + 5), fill=accent)
        for side in (0, 180):
            a = math.radians(half + side)
            x, y = round(cx + 3 * math.cos(a)), round(cy + 3 * math.sin(a))
            d.rectangle((x - 1, y - 1, x, y), fill=mix(accent, WHITE, .75))
        d.point((cx, cy), fill=(0, 0, 0))
        im.paste(small, (2, 2))
        d.line((2 + size, 3, 2 + size, 2 + size), fill=(6, 6, 8))
        d.line((3, 2 + size, 2 + size, 2 + size), fill=(6, 6, 8))
        for n, text in enumerate(title + artist):
            centre(d, text, top + 6 * n, WHITE if n < len(title) else mix(accent, WHITE, .35))
        d.rectangle((2, 60, 61, 61), fill=mix(back.getpixel((32, 60)), WHITE, .18))
        x = 2 + round(59 * done)
        d.rectangle((2, 60, x, 61), fill=accent)
        d.rectangle((max(2, x - 1), 59, min(61, x + 1), 62), fill=mix(accent, WHITE, .8))
        out.append(im)
    return out


PLANE = ("....TT......................",
         "....TTT.....................",
         "....TTTT....................",
         "....TTTTT...................",
         ".WWWWWWWWWWWWWWWWWWWWWWW....",
         "WWWWWWoWoWoWoWoWoWoWoWBBWW..",
         ".WWWWWWWWWWWWWWWWWWWWWWWWWW.",
         "...ggggggggGGGGGgggggggggg..",
         "..........GGGGGG............",
         ".........GGGGGrr............",
         "........GGGG.rrr............",
         ".......GGG..................")


def draw_plane(d, x, y, tail, night):
    """The airliner, seen from the side."""
    ink = {"W": (246, 248, 252), "g": (178, 188, 206), "G": (120, 132, 156), "T": tail, "r": (86, 94, 116),
           "B": (60, 90, 140), "o": (255, 222, 120) if night else (70, 100, 150)}
    for j, row in enumerate(PLANE):
        for i, c in enumerate(row):
            if c != ".":
                d.point((x + i, y + j), fill=ink[c])


def roll(im, layer, shift):
    """Put a see-through layer on the picture, rolled to the left. What leaves on one side comes back on the other."""
    layer = ImageChops.offset(layer, -round(shift), 0)
    im.paste(layer, (0, 0), layer)


def turns(lines, i):
    """Lines that take turns. The first one is up halfway: that is the moment a still shows, and often the only one."""
    return lines[(i * len(lines) // FRAMES - len(lines) // 2) % len(lines)]


def cloud(d, x, y, size, colour):
    """A cloud of four circles."""
    for dx, dy, r in ((0, 0, 3), (4, -2, 4), (9, -1, 3), (13, 1, 2)):
        r = r * size
        d.ellipse((x + dx * size - r, y + dy * size - r * .8, x + dx * size + r, y + dy * size + r * .8), fill=colour)


def scene_flight(fl):
    """The followed flight: where it is between two airports, how high, and how long it still takes."""
    code, p = fl.code, fl.plane
    # No news of the plane for a quarter of an hour: show a night sky with a light that searches.
    if not code or not p or time.time() - fl.seen > 900:
        im, night = sky_at(21, 64)
        d = ImageDraw.Draw(im)
        out = []
        for i in range(FRAMES):
            f = im.copy()
            d = ImageDraw.Draw(f)
            stars(d, i, 44)
            centre(d, code or "NO FLIGHT", 8, WHITE, 2 if code and len(code) <= 7 else 1)
            for k in range(3):  # searching pulse
                lit = max(0, math.cos(TURN * (i / FRAMES - k / 3)))
                d.rectangle((25 + k * 6, 30, 27 + k * 6, 32), fill=mix((60, 50, 100), YELLOW, lit))
            centre(d, "SEARCHING" if code else "SET ONE", 42, YELLOW)
            centre(d, "NOT IN THE AIR" if code and not p else "LOST SIGNAL" if code else "IN THE APP", 51, BLUE)
            out.append(f)
        return out
    # The sky is the one over the plane, not the one at home.
    now = time.gmtime()
    hour = (now.tm_hour + now.tm_min / 60 + p["lon"] / 15) % 24  # solar time where the plane is
    back, night = sky_at(hour, 46)
    d = ImageDraw.Draw(back)
    if night:
        d.ellipse((50, 13, 58, 21), fill=(250, 244, 214))
        d.ellipse((47, 11, 55, 19), fill=back.getpixel((40, 15)))
    else:
        d.ellipse((49, 12, 59, 22), fill=(255, 170, 90) if hour < 8 or hour > 17 else (255, 236, 150))
    # Clouds take their colour from the sky near the horizon, so they suit day and night.
    low = back.getpixel((0, 44))
    near, far = mix(low, WHITE, .25 if night else .8), mix(low, WHITE, .1 if night else .4)
    # The two letters of the airline choose the colour of the tail, so one airline always looks the same.
    tail = [(232, 50, 74), (40, 120, 230), (255, 150, 40), (30, 170, 150)][sum(map(ord, code[:2])) % 4]
    # The height in feet, and the time left at this speed. One knot is 1.852 kilometres per hour.
    trip, alt, speed = fl.trip(), p.get("alt_baro"), p.get("gs")
    ground = alt == "ground"
    if ground:
        facts = "ON GROUND"
    else:
        facts = f"{alt}FT" if alt is not None else ""
        if trip and speed and speed > 80:
            m = round(trip[1] / (speed * 1.852) * 60)
            facts += f" {m // 60}H{m % 60:02d}M"
    out = []
    for i in range(FRAMES):
        im = back.copy()
        d = ImageDraw.Draw(im)
        turn = TURN * i / FRAMES
        if night:
            stars(d, i, 34)
        bob = 0
        if ground:
            # a runway
            d.rectangle((0, 38, 63, 45), fill=(52, 54, 62))
            for x in range(4, 64, 15):
                d.line((x, 42, x + 7, 42), fill=(220, 220, 210))
        else:
            # far clouds drift at half the speed of the near ones, which gives depth
            for x in range(-30, 90, 30):
                cloud(d, x - i + 6, 41, .7, far)
            bob = round(math.sin(turn))
            for x in range(20):  # vapour trail
                if (x + i * 2) % 5:
                    d.point((19 - x, 31 + bob), fill=mix(near, im.getpixel((19 - x, 31 + bob)), x / 20))
        draw_plane(d, 19, 27 + bob if not ground else 28, tail, night)
        # a red light blinks twice in a loop
        if i % 15 < 2:
            d.rectangle((18, 31 + bob, 19, 32 + bob), fill=(255, 60, 60))
        if not ground:
            for x in (0, 60, 120):
                cloud(d, x - i * 2 + 4, 45, 1, near)
        # the flight number, with a shadow so that it can be read over clouds
        write(d, code, 3, 4, mix(low, (0, 0, 0), .75), 2 if len(code) <= 7 else 1)
        write(d, code, 2, 3, WHITE, 2 if len(code) <= 7 else 1)
        d.rectangle((0, 46, 63, 63), fill=(8, 10, 22))
        # The strip below: from where, to where, and a line between them that fills up on the way.
        if fl.route:
            write(d, fl.route["origin"]["iata_code"], 2, 49, BLUE)
            write(d, fl.route["destination"]["iata_code"], 51, 49, ORANGE)
        if trip:
            x = 16 + round(31 * trip[0])
            # a glint runs along the part that is done
            for q in range(16, 48):
                lit = max(0, 1 - abs((16 + i * 32 / FRAMES) - q) / 4)
                base = mix(BLUE, ORANGE, (q - 16) / 31) if q <= x else (46, 50, 74)
                d.point((q, 51), fill=mix(base, WHITE, lit * (.8 if q <= x else 0)))
            d.rectangle((x - 1, 50, x + 1, 52), fill=WHITE)
        centre(d, facts, 57, YELLOW)
        out.append(im)
    return out


def scene_clock(clock24):
    """The date and time over a skyline."""
    now = time.localtime()
    hour = now.tm_hour + now.tm_min / 60
    back, night = sky_at(hour, 64)
    digits = time.strftime("%H:%M" if clock24 else "%I:%M", now)
    digits = digits if clock24 else digits.lstrip("0")
    # The buildings: left edge, top and width.
    towers = ((0, 48, 8), (8, 42, 7), (15, 51, 6), (21, 45, 9), (30, 53, 6), (36, 40, 8), (44, 49, 7), (51, 44, 8), (59, 52, 5))
    out = []
    for i in range(FRAMES):
        im = back.copy()
        d = ImageDraw.Draw(im)
        if night:
            stars(d, i, 40)
            if i < 9:  # shooting star
                for k in range(7):
                    d.point((8 + i * 6 - k * 2, 1 + i * 2 - round(k * .7)), fill=mix(WHITE, back.getpixel((0, 4)), k / 7))
        else:
            for x in (0, 60, 120):
                cloud(d, x - i * 2 + 8, 38, .8, mix(back.getpixel((0, 38)), WHITE, .5))
        # every other building is a little lighter
        for n, (x, y, w) in enumerate(towers):
            d.rectangle((x, y, x + w - 1, 63), fill=((6, 6, 18), (12, 11, 28))[n % 2] if night else ((44, 62, 104), (54, 76, 122))[n % 2])
            for wx in range(x + 1, x + w - 1, 2):
                for wy in range(y + 2, 63, 3):
                    # Lit windows look random but follow from their place, so they do not flicker. A few go dark halfway.
                    seed = (wx * 31 + wy * 17 + n * 7) % 11
                    if seed < 5 and not (seed == 0 and i % 30 > 14):
                        d.point((wx, wy), fill=(255, 206, 104) if night else (150, 190, 226))
        shade = mix(back.getpixel((0, 20)), (0, 0, 0), .7)
        # Digits three times as large as usual, and a colon that blinks.
        x = (64 - (len(digits) * 4 - 1) * 3) // 2
        text = digits if i % 10 < 6 else digits.replace(":", " ")
        write(d, text, x + 1, 15, shade, 3)
        write(d, text, x, 14, WHITE, 3)
        centre(d, plain(time.strftime("%a %d %b", now)), 4, YELLOW if night else WHITE)
        out.append(im)
    return out


# ---------- the party scenes ----------
# The colours most scenes share, then the facts and questions, and the first animations.
CORAL, AQUA, SUN, CREAM, PLUM, MINT, BUBBLE = (
    (255, 92, 77), (38, 200, 196), (255, 214, 64), (255, 244, 224), (58, 28, 92), (120, 230, 160), (255, 130, 190))
POP = (CORAL, AQUA, SUN, BUBBLE, MINT)

FACTS = ("Octopuses have three hearts", "Bananas are berries but strawberries are not", "Wombat poop is cube shaped",
         "A day on Venus is longer than its year", "Sea otters sometimes hold hands while they nap",
         "Scotland's national animal is the unicorn", "A group of flamingos is a flamboyance",
         "The Eiffel Tower grows taller in summer", "Sharks are older than trees",
         "Oxford University is older than the Aztec Empire", "Butterflies taste with their feet",
         "Astronauts get taller in space")
QUESTIONS = ("Window seat or aisle?", "Pineapple on pizza?", "What song is always a yes?", "Best snack of all time?",
             "Beach or mountains?", "What was your first concert?", "Who here would get lost first?",
             "Last thing that made you laugh?", "What is your go-to karaoke song?", "Best trip you ever took?",
             "Messi or Ronaldinho?", "Best Barca goal ever?")


class Loop(list):
    """Frames, and how long each one shows."""
    def __init__(self, frames, ms=STEP_MS):
        super().__init__(frames)
        self.ms = ms


def animate(back, paint):
    """A loop of FRAMES pictures. `paint(im, d, i, turn)` draws number i on a copy of the background; `turn` goes round once, so sin(turn) loops without a jump."""
    out = Loop([])
    for i in range(FRAMES):
        im = back.copy()
        paint(im, ImageDraw.Draw(im), i, TURN * i / FRAMES)
        out.append(im)
    return out


def look(w):
    """Dice for the scenes that were drawn by hand. The first choice is how the scene has always looked, and the board asks for others with w["look"]."""
    dice = random.Random(w["look"]) if w and "look" in w else None
    return lambda *choices: dice.choice(choices) if dice else choices[0]


def gradient(*stops):
    """A background that fades from one colour to the next, top to bottom."""
    im, d = blank()
    n = len(stops) - 1
    for y in range(64):
        k = min(n - 1, y * n // 64)
        d.line((0, y, 63, y), fill=mix(stops[k], stops[k + 1], y * n / 64 - k))
    return im


def sprite(d, rows, x, y, ink):
    """Draw a small picture made of letters, where `ink` says which letter is which colour."""
    for j, row in enumerate(rows):
        for i, c in enumerate(row):
            if c in ink:
                d.point((x + i, y + j), fill=ink[c])


def pop(d, s, x, y, colour, k=1, shade=PLUM):
    """Text with a shadow, so that it can be read on anything."""
    write(d, s, x + 1, y + 1, shade, k)
    write(d, s, x, y, colour, k)


def pop_centre(d, s, y, colour, k=1, shade=PLUM):
    """The same, in the middle."""
    pop(d, s, (64 - (len(s) * 4 - 1) * k) // 2, y, colour, k, shade)


def confetti(d, i, seed, count=22):
    """Falling paper. The same seed always gives the same confetti."""
    rnd = random.Random(seed)
    for n in range(count):
        x, y, speed = rnd.randrange(64), rnd.randrange(64), rnd.choice((1, 1, 2))
        y = (y + i * 64 * speed // FRAMES) % 64
        x += round(2 * math.sin(TURN * i / FRAMES + n))
        d.rectangle((x, y, x + (i // 4 + n) % 2, y + (i // 4 + n + 1) % 2), fill=POP[n % 5])


def bday(name):
    """A birthday greeting that fits across the board, whole name first."""
    name = plain(name)
    return next((t for t in (f"HAPPY BDAY {name}", f"BDAY: {name}") if len(t) <= 16), name[:16].strip())


def wrap(text, width, most):
    """Split a text over lines of at most `width` letters."""
    lines, words = [""], plain(text).split()
    for w in words:
        w = w[:width]
        if len(lines[-1]) + len(w) + bool(lines[-1]) <= width:
            lines[-1] = (lines[-1] + " " + w).strip()
        else:
            lines.append(w)
    return lines[:most]


def heart(d, x, y, colour):
    """A small heart."""
    sprite(d, ("#.#", "###", ".#."), x, y, {"#": colour})


def scene_message(text, who="", seed=0):
    """A message in big letters, page by page if it is long."""
    words = plain(text).split()
    big = 0 < len(words) <= (3 if who else 4) and all(len(w) <= 7 for w in words)
    lines = words if big else wrap(text, 15, 6 if who else 7)
    k, gap = (2, 13) if big else (1, 7)
    room = 54 if who else 64
    top = (room - len(lines) * gap + 2) // 2
    ground = ((255, 120, 100), (30, 176, 178), (120, 90, 210), (240, 100, 160))[seed % 4]

    def paint(im, d, i, turn):
        for ray in range(12):  # slow sunburst
            a = TURN * (ray + i / FRAMES) / 12
            d.polygon([(32, 32)] + [(32 + 60 * math.cos(a + e), 32 + 60 * math.sin(a + e)) for e in (0, .26)],
                      fill=mix(ground, WHITE, .16))
        confetti(d, i, seed)
        for n, line in enumerate(lines):
            x = (64 - (len(line) * 4 - 1) * k) // 2
            for c, ch in enumerate(line):  # the letters ride a wave
                lift = round(math.sin(turn - c * .7 - n) * (1.4 if big else .6))
                pop(d, ch, x + c * 4 * k, top + n * gap + lift, SUN if big and n % 2 else WHITE, k)
        if who:
            d.rectangle((0, 55, 63, 63), fill=PLUM)
            centre(d, f"FROM {plain(who)[:10]}", 57, SUN)
    return animate(blank(ground)[0], paint)


def scene_fact(text, asking, house, seed):
    """A fun fact, a question for the room, or a fact about this house."""
    lines = wrap(text, 15, 6)
    colour, dark = ((AQUA, (10, 92, 104)), (CORAL, (150, 34, 52)), (BUBBLE, (150, 40, 110)), ((110, 120, 240), (44, 40, 130)))[seed % 4]
    head = "ICE BREAKER" if asking else "ABOUT US" if house else "FUN FACT"

    def paint(im, d, i, turn):
        for n in range(7):
            x, y = (n * 23 + 9) % 64, (n * 29 + 50 - i * 64 // FRAMES * (1 + n % 2)) % 64
            d.ellipse((x, y, x + 5, y + 5), outline=mix(colour, WHITE, .35))
        bob = round(math.sin(turn))
        d.rounded_rectangle((3, 2 + bob, 60, 11 + bob), 3, fill=SUN)
        centre(d, head, 5 + bob, PLUM)
        top = 15 + (49 - len(lines) * 7) // 2
        for n, line in enumerate(lines):
            pop_centre(d, line, top + n * 7, WHITE, 1, dark)
    return animate(blank(colour)[0], paint)


# ---------- worst case scenarios ----------
# Survival tips with a bit of drama. Each is a little comic of four pages: the disaster, and three things to do.
# `p` is the page, from 0 to 3. A page has 36 rows for the drawing, and the words go underneath.
FACE, JEANS, FUR = (255, 206, 160), (50, 60, 130), (120, 74, 44)


def someone(d, x, y, coat=CORAL, arms="down", legs=True):
    """A person, eleven pixels high. (x, y) is the top left of the head."""
    d.rectangle((x, y, x + 3, y + 3), fill=FACE)
    d.line((x, y, x + 3, y), fill=(70, 40, 40))
    d.point([(x, y + 2), (x + 3, y + 2)], fill=PLUM)
    d.rectangle((x, y + 4, x + 3, y + 7), fill=coat)
    dx, dy = {"down": (0, 3), "up": (1, -3), "out": (3, 0)}[arms]
    d.line((x - 1, y + 4, x - 1 - dx, y + 4 + dy), fill=FACE)
    d.line((x + 4, y + 4, x + 4 + dx, y + 4 + dy), fill=FACE)
    if legs:
        for leg in (x, x + 3):
            d.line((leg, y + 8, leg, y + 10), fill=JEANS)


def lying(d, x, y, coat=CORAL):
    """The same person flat on their back, head on the left."""
    d.rectangle((x, y, x + 3, y + 3), fill=FACE)
    d.line((x, y, x, y + 3), fill=(70, 40, 40))
    d.rectangle((x + 4, y, x + 8, y + 3), fill=coat)
    d.rectangle((x + 9, y + 1, x + 13, y + 2), fill=JEANS)


def ground(d, sky, land, at=25):
    """Two colours: up here and down there."""
    d.rectangle((0, 0, 63, at), fill=sky)
    d.rectangle((0, at, 63, 35), fill=land)


def pine(d, x, y):
    """A small tree, with its foot at (x, y)."""
    d.rectangle((x - 1, y - 3, x, y), fill=FUR)
    d.polygon([(x - 6, y - 4), (x, y - 17), (x + 5, y - 4)], fill=(36, 120, 84))


def beast(d, x, y, colour, ears=True):
    """Something big on four legs that looks to the left. (x, y) is the top left of its head."""
    d.rounded_rectangle((x + 5, y + 2, x + 23, y + 12), 3, fill=colour)
    d.rounded_rectangle((x, y, x + 9, y + 8), 2, fill=colour)
    for leg in (x + 6, x + 10, x + 17, x + 21):
        d.rectangle((leg, y + 12, leg + 1, y + 16), fill=mix(colour, PLUM, .3))
    if ears:
        d.rectangle((x + 2, y - 2, x + 3, y), fill=colour)
        d.rectangle((x + 7, y - 2, x + 8, y), fill=colour)
    d.point([(x + 2, y + 3), (x + 6, y + 3)], fill=WHITE)
    d.rectangle((x, y + 5, x + 2, y + 6), fill=PLUM)


def worst_quicksand(d, p):
    ground(d, (255, 190, 110), (214, 160, 84), 18)
    d.ellipse((8, 20, 56, 34), fill=(176, 122, 60))
    d.line((3, 19, 3, 8), fill=(40, 140, 90))
    d.line((3, 11, 6, 11), fill=(40, 140, 90))
    if p < 2:
        someone(d, 30, 16, arms="up", legs=False)
        d.rectangle((22, 24, 44, 28), fill=(176, 122, 60))
        if p:  # the bag flies off
            d.rounded_rectangle((44, 8, 51, 15), 2, fill=AQUA)
    elif p == 2:
        lying(d, 24, 24)
    else:
        lying(d, 42, 18)
        d.line((30, 26, 40, 22), fill=(120, 80, 40))


def worst_goose(d, p):
    ground(d, (140, 214, 246), (104, 196, 110))
    x = (30, 34, 40, 46)[p]
    d.ellipse((x + 2, 17, x + 15, 26), fill=WHITE)
    d.polygon([(x + 13, 19), (x + 17, 15), (x + 15, 23)], fill=WHITE)
    d.rectangle((x, 8, x + 2, 20), fill=WHITE)
    d.rectangle((x - 1, 6, x + 3, 9), fill=WHITE)
    d.rectangle((x - 4, 8, x - 2, 8 + (p == 0)), fill=ORANGE)
    d.point((x, 7), fill=PLUM)
    for leg in (x + 6, x + 10):
        d.line((leg, 27, leg, 29), fill=ORANGE)
    if p == 0:
        write(d, "HONK!", 4, 5, CORAL)
    someone(d, (16, 16, 11, 5)[p], 18, AQUA, "up" if p == 0 else "out" if p == 3 else "down")


def worst_shark(d, p):
    ground(d, (150, 220, 250), (24, 120, 180), 14)
    d.rectangle((0, 28, 63, 35), fill=(16, 90, 150))
    x = (30, 34, 42, 24)[p]
    d.polygon([(x, 16), (x + 8, 6), (x + 10, 16)], fill=(110, 124, 144))
    d.ellipse((x - 8, 15, x + 18, 25), fill=(110, 124, 144))
    d.polygon([(x + 16, 20), (x + 24, 14), (x + 22, 26)], fill=(110, 124, 144))
    d.point((x - 3, 18), fill=WHITE)
    for n in range(3):
        d.point((x - 6 + n * 2, 22), fill=WHITE)
    if p == 2:
        d.polygon([(0, 13), (14, 13), (4, 35), (0, 35)], fill=(250, 220, 150))
    someone(d, 8 if p != 3 else 9, 11, SUN, "up" if p == 0 else "out", legs=False)


def worst_bear(d, p):
    ground(d, (170, 222, 236), (92, 170, 96))
    pine(d, 57, 24)
    pine(d, 7, 24)
    beast(d, (24, 28, 32, 38)[p], 13, FUR)
    if p == 0:
        write(d, "GRR", 24, 4, CORAL)
    if p == 2:
        write(d, "HI BEAR", 2, 3, PLUM)
    someone(d, (13, 13, 14, 5)[p], 19, CORAL, ("up", "down", "out", "down")[p])


def worst_lion(d, p):
    ground(d, (255, 176, 120), (190, 130, 70))
    d.polygon([(34, 25), (48, 8), (63, 4), (63, 25)], fill=(150, 90, 70))
    x = (34, 34, 38, 44)[p]
    beast(d, x, 14, (226, 176, 104))
    d.line((x + 24, 17, x + 27, 10), fill=(226, 176, 104))
    someone(d, 12, 19, AQUA, ("up", "down", "up", "out")[p])
    if p == 2:
        d.polygon([(8, 27), (6, 17), (10, 21), (17, 21), (21, 17), (19, 27)], outline=SUN)  # an open jacket makes anybody big
        write(d, "HEY!", 21, 4, WHITE)
    if p == 3:
        d.rectangle((26, 17, 29, 19), fill=(120, 120, 130))  # a stone, on its way


def worst_current(d, p):
    d.rectangle((0, 0, 63, 35), fill=(30, 150, 200))
    d.rectangle((0, 29, 63, 35), fill=(250, 220, 150))
    for x in (4, 12, 48, 56):
        d.line((x, 24, x + 5, 24), fill=WHITE)
        d.line((x + 2, 15, x + 6, 15), fill=(130, 214, 240))
    d.rectangle((24, 0, 40, 28), fill=(70, 190, 224))
    for y in (20, 11):
        d.line((28, y + 3, 32, y - 1), fill=WHITE)
        d.line((32, y - 1, 36, y + 3), fill=WHITE)
    if p < 2:
        someone(d, 30, (9, 5)[p], arms="up" if p == 0 else "out", legs=False)
    elif p == 2:
        lying(d, 44, 7)
        d.line((36, 9, 42, 9), fill=SUN)
        d.line((40, 7, 42, 9, 40, 11), fill=SUN)
    else:
        someone(d, 50, 8, arms="up", legs=False)
        someone(d, 8, 24, SUN, "up", legs=False)


def worst_lift(d, p):
    d.rectangle((0, 0, 63, 35), fill=(96, 104, 130))
    d.rectangle((10, 3, 53, 33), fill=(190, 198, 214))
    d.line((31, 3, 31, 33), fill=(96, 104, 130))
    d.rectangle((56, 14, 60, 24), fill=PLUM)
    d.rectangle((57, 16, 59, 18), fill=SUN if p == 1 else (120, 60, 60))
    write(d, "4", 34, 5, CORAL)
    write(d, "3", 26, 5, CORAL)
    if p == 1:
        write(d, "RING", 14, 13, PLUM)
    if p == 2:
        d.line((24, 14, 39, 29), fill=CORAL, width=2)
        d.line((39, 14, 24, 29), fill=CORAL, width=2)
    if p == 3:
        write(d, "HA HA", 22, 13, (180, 40, 60))
    someone(d, 16, 22, AQUA, "up" if p == 0 else "down")
    someone(d, 44, 22, BUBBLE, "out" if p == 1 else "up" if p in (0, 3) else "down")


def worst_lightning(d, p):
    ground(d, (44, 40, 84), (50, 92, 80), 26)
    d.rounded_rectangle((8, 0, 52, 7), 3, fill=(110, 110, 150))
    if p != 3:
        d.line((44, 8, 39, 14, 44, 15, 40, 23), fill=SUN, width=2)
    if p == 1:
        d.rounded_rectangle((8, 20, 32, 28), 2, fill=CORAL)
        d.rectangle((13, 14, 27, 20), fill=CORAL)
        d.rectangle((15, 16, 25, 20), fill=(170, 224, 246))
        d.rectangle((18, 17, 21, 20), fill=FACE)
        for x in (11, 25):
            d.ellipse((x, 26, x + 5, 31), fill=PLUM)
    elif p == 2:
        pine(d, 44, 28)
        d.line((36, 12, 52, 28), fill=CORAL, width=2)
        d.line((52, 12, 36, 28), fill=CORAL, width=2)
        someone(d, 14, 18, AQUA, "out")
    else:
        someone(d, 16, 18, AQUA, "up" if p == 0 else "down")
        if p == 0:  # hair that stands on end
            for x in range(15, 22, 2):
                d.line((x, 14, x, 17), fill=(120, 80, 60))
        else:
            d.ellipse((34, 10, 50, 26), fill=WHITE, outline=PLUM)
            d.line((42, 18, 42, 12), fill=PLUM)
            d.line((42, 18, 42, 24), fill=CORAL)


def worst_quake(d, p):
    tilt = 2 if p == 0 else 0
    d.rectangle((0, 0, 63, 35), fill=(250, 214, 170))
    d.rectangle((0, 30, 63, 35), fill=(150, 96, 70))
    d.rectangle((6, 5 + tilt, 17, 13 + tilt), fill=AQUA, outline=PLUM)
    d.line((52, 0, 52 - tilt * 2, 6), fill=PLUM)
    d.polygon([(47 - tilt * 2, 11), (57 - tilt * 2, 11), (52 - tilt * 2, 5)], fill=CORAL)
    if p == 0:
        d.line((40, 35, 44, 30, 41, 26, 46, 21), fill=PLUM)
    d.rectangle((20, 16, 46, 18), fill=(120, 70, 50))
    for x in (21, 44):
        d.rectangle((x, 18, x + 1, 30), fill=(120, 70, 50))
    if p == 0:
        someone(d, 8, 19, CORAL, "up")
    elif p == 1:
        lying(d, 3, 27)
    else:
        d.rounded_rectangle((28, 22, 37, 30), 3, fill=CORAL)
        d.rectangle((26, 22, 30, 26), fill=FACE)
        d.point((27, 24), fill=PLUM)
        if p == 3:
            d.line((30, 28, 23, 25), fill=FACE, width=2)


def worst_bees(d, p):
    ground(d, (160, 224, 246), (120, 200, 104))
    if p == 2:
        d.rectangle((3, 9, 25, 30), fill=(255, 236, 210))
        d.polygon([(0, 10), (14, 1), (28, 10)], fill=CORAL)
        d.rectangle((9, 17, 18, 30), fill=(90, 60, 120))
        d.rectangle((12, 19, 15, 22), fill=FACE)
    elif p == 3:
        d.ellipse((2, 22, 32, 34), fill=(50, 140, 210))
        d.line((8, 20, 26, 34), fill=CORAL, width=2)
        d.line((26, 20, 8, 34), fill=CORAL, width=2)
    else:
        someone(d, (24, 12)[p], 19, AQUA, "up")
    for n in range(14):
        x, y = 34 + (n * 11 + p * 5) % 27, 4 + (n * 7 + p * 3) % 20
        d.line((x, y, x + 2, y), fill=SUN)
        d.point((x + 1, y), fill=PLUM)
        d.point((x + 1, y - 1), fill=WHITE)


def worst_skunk(d, p):
    ground(d, (70, 60, 130), (60, 110, 90))
    d.ellipse((50, 3, 57, 10), fill=(255, 244, 200))
    if p == 3:  # a bucket full of foam
        d.rectangle((24, 18, 40, 31), fill=AQUA)
        for x in range(23, 40, 5):
            d.ellipse((x, 13, x + 6, 19), fill=WHITE)
        someone(d, 10, 19, CORAL, "out")
        return
    x = (32, 32, 36)[p]
    d.ellipse((x, 20, x + 14, 28), fill=(30, 26, 40))
    d.line((x + 2, 21, x + 12, 21), fill=WHITE)
    d.rectangle((x - 4, 21, x + 1, 26), fill=(30, 26, 40))
    d.point((x - 3, 23), fill=WHITE)
    d.rounded_rectangle((x + 12, 9 if p == 0 else 13, x + 17, 24), 2, fill=(30, 26, 40))
    d.line((x + 14, 10 if p == 0 else 14, x + 14, 22), fill=WHITE)
    if p == 2:
        for n in range(4):
            d.ellipse((4 + n * 7, 12 + n % 2 * 5, 9 + n * 7, 17 + n % 2 * 5), fill=(170, 210, 90))
    someone(d, (18, 10, 8)[p], 19, CORAL, ("up", "down", "up")[p])


def worst_pan(d, p):
    d.rectangle((0, 0, 63, 35), fill=(255, 224, 170))
    d.rectangle((14, 26, 63, 35), fill=(210, 214, 226))
    d.ellipse((24, 29, 28, 33), fill=(90, 96, 120) if p else CORAL)
    d.rectangle((26, 22, 46, 25), fill=(60, 60, 76))
    d.line((46, 23, 55, 21), fill=(60, 60, 76), width=2)
    if p in (0, 1, 3):
        high = (16, 9, 0, 21)[p]
        for n, x in enumerate((26, 31, 36, 41)):
            d.polygon([(x - 1, 21), (x + 2, 21 - high + n % 2 * 4), (x + 5, 21)], fill=(255, 120, 50))
            d.polygon([(x + 1, 21), (x + 2, 21 - high // 2), (x + 4, 21)], fill=SUN)
    else:
        d.rectangle((25, 19, 47, 21), fill=(150, 156, 176))
        d.rectangle((35, 16, 37, 18), fill=(150, 156, 176))
    someone(d, 5, 20, AQUA, "up" if p in (0, 3) else "out")


def worst_aliens(d, p):
    ground(d, (24, 20, 70), (50, 110, 90))
    for n in range(12):
        d.point((n * 23 % 64, n * 13 % 22), fill=(200, 200, 255))
    d.polygon([(38, 10), (50, 10), (60, 28), (30, 28)], fill=(80, 140, 130))
    d.ellipse((38, 2, 50, 10), fill=(160, 240, 250))
    d.ellipse((30, 6, 58, 13), fill=(180, 184, 210))
    for n in range(4):
        d.rectangle((34 + n * 6, 9, 35 + n * 6, 10), fill=(SUN, CORAL)[(n + p) % 2])
    d.rectangle((42, 17, 47, 21), fill=(120, 230, 110))
    d.rectangle((43, 22, 46, 28), fill=(120, 230, 110))
    d.point([(43, 19), (46, 19)], fill=PLUM)
    someone(d, 14, 18, CORAL, ("up", "up", "out", "down")[p])
    if p == 1:
        write(d, "HI!", 5, 8, WHITE)
    if p == 2:  # pizza
        d.polygon([(23, 18), (32, 18), (27, 27)], fill=SUN)
        d.point([(26, 20), (29, 20), (27, 23)], fill=CORAL)
    if p == 3:
        d.line((25, 19, 25, 28), fill=(90, 90, 110))
        d.ellipse((23, 15, 27, 19), fill=(200, 200, 214))
        write(d, "LA LA", 5, 8, BUBBLE)


def worst_zombies(d, p):
    ground(d, (60, 40, 90), (60, 90, 70))
    d.ellipse((46, 2, 56, 12), fill=(250, 240, 190))
    if p == 2:
        d.rectangle((4, 6, 30, 28), fill=(150, 96, 70))
        for y in (12, 18, 24):
            d.line((4, y, 30, y), fill=(110, 66, 50))
        someone(d, 15, 0, AQUA, "up", legs=False)
    else:
        someone(d, (10, 8, 0, 14)[p], 18, AQUA, ("up", "out", "", "out")[p])
        if p == 1:
            d.rectangle((16, 20, 20, 25), fill=(90, 190, 230))  # water
            d.rectangle((17, 18, 19, 19), fill=WHITE)
        if p == 3:
            someone(d, 26, 18, BUBBLE, "out")
    for n, x in enumerate((40, 48, 56)):
        y = 18 + n % 2
        d.rectangle((x, y, x + 3, y + 3), fill=(130, 190, 120))
        d.point([(x, y + 2), (x + 3, y + 2)], fill=CORAL)
        d.rectangle((x, y + 4, x + 3, y + 7), fill=(100, 90, 110))
        d.line((x - 4, y + 5, x - 1, y + 5), fill=(130, 190, 120))
        for leg in (x, x + 3):
            d.line((leg, y + 8, leg, y + 10), fill=(60, 60, 90))


# What happens, and three things to do. The words fit in three lines of fifteen letters. The last two are only for fun.
WORST = {
    worst_quicksand: ("Quicksand! You are sinking!", "Drop the heavy bag. Bye bag!", "Lean back and float", "Wiggle your legs out slowly"),
    worst_goose: ("A goose picks a fight!", "Look it in the eye. Stay cool", "Back away slowly. No running", "Arms wide. You are the goose now"),
    worst_shark: ("A shark swims over!", "Keep your eyes on it", "Back to shore, nice and smooth", "It bites? Hit its eyes and gills"),
    worst_bear: ("A bear on the trail!", "Never run. It is faster", "Talk to it in a calm voice", "Step back and give it room"),
    worst_lion: ("Mountain lion wants a snack!", "Do not run or crouch", "Open your jacket. Be big, be loud", "It attacks? Fight back!"),
    worst_current: ("The sea pulls you out!", "Do not fight it. Float", "Swim along the beach, then in", "Tired? Wave and shout for help"),
    worst_lift: ("The elevator is stuck!", "Press the call button and wait", "Never pry the doors open", "Now tell your best joke"),
    worst_lightning: ("Your hair is standing up!", "Lightning! Get in a car or house", "Stay away from trees", "Wait 30 min after thunder"),
    worst_quake: ("The floor is dancing!", "Drop to your hands and knees", "Get under a strong table", "Hold on until it stops"),
    worst_bees: ("The bees are very angry!", "Run! Cover your face", "Get inside and shut the door", "Do not jump in a pond"),
    worst_skunk: ("A skunk lifts its tail!", "Freeze. Then back off quietly", "Too late? Skip the tomato juice", "Wash with soap, not with tears"),
    worst_pan: ("The frying pan is on fire!", "Turn off the heat. No water!", "Slide a lid on and leave it", "Too big? Get out and call 911"),
    worst_aliens: ("Aliens land in the garden!", "Smile and wave", "Offer them a slice of pizza", "Hide the karaoke machine"),
    worst_zombies: ("Zombies! Here they come!", "Pack water, snacks, socks", "Go upstairs. They hate stairs", "Be faster than one friend"),
}
PAGE_MS = 3200  # long enough to read a page


def scene_worst(art):
    """A worst case scenario: four pages, and round again."""
    out = Loop([], PAGE_MS)
    out.pages = True  # every page counts, so the wall must not leave any out
    for p, words in enumerate(WORST[art]):
        im, d = blank(PLUM)
        art(d, p)
        d.rectangle((0, 36, 63, 63), fill=PLUM if p else (170, 30, 50))
        for x in range(-4, 64, 8):  # warning tape
            d.polygon([(x, 38), (x + 2, 36), (x + 6, 36), (x + 4, 38)], fill=SUN)
        lines = wrap(words, 15, 3)
        for n, line in enumerate(lines):
            pop_centre(d, line, 42 + (3 - len(lines)) * 7 // 2 + n * 7, WHITE if p else SUN, 1, (24, 10, 40))
        if p:
            d.rounded_rectangle((55, 0, 63, 8), 2, fill=SUN)
            write(d, str(p), 58, 2, PLUM)
        out.append(im)
    return out


def scene_picture(frames, who=""):
    """A photo gets a slow zoom; an animation plays as it is."""
    out = Loop([], getattr(frames, "ms", STEP_MS))
    for i in range(FRAMES if len(frames) == 1 else len(frames)):
        if len(frames) == 1:
            w = frames[0].width
            m = w * .09 * (.5 - .5 * math.cos(TURN * i / FRAMES))
            im = frames[0].resize((64, 64), Image.BILINEAR, (m, m, w - m, w - m))
        else:
            im = frames[i].copy()
        if who:
            d = ImageDraw.Draw(im)
            d.rectangle((0, 55, 63, 63), fill=PLUM)
            centre(d, f"FROM {plain(who)[:10]}", 57, SUN)
        out.append(im)
    return out


def scene_trippy(seed):
    """One picture of numbers whose colours move round, which costs the Pi almost nothing."""
    kind, field = seed % 5, bytearray(4096)
    for y in range(64):
        for x in range(64):
            u, v = x - 31.5, y - 31.5
            r, a = math.hypot(u, v), math.atan2(v, u)
            if kind == 0:    # spiral
                n = r * 5 + a / TURN * 240 * 3
            elif kind == 1:  # melting plasma
                n = 60 * (math.sin(x / 7) + math.sin(y / 6 + math.sin(x / 9) * 2) + math.sin(r / 5))
            elif kind == 2:  # kaleidoscope
                f = abs((a / TURN * 8) % 2 - 1)
                n = r * 6 + 90 * math.sin(f * 5 + r / 7)
            elif kind == 3:  # tunnel
                n = 2600 / (r + 6) + (120 if int((a / TURN * 12) % 2) else 0)
            else:            # petals
                n = 8 * r / (1.4 + .5 * math.cos(a * 6))
            field[y * 64 + x] = int(n) % 240
    base = Image.frombytes("P", (64, 64), bytes(field))
    ramps = ((CORAL, SUN, AQUA, (110, 70, 220)), (BUBBLE, CREAM, (90, 200, 255), (130, 70, 220)),
             (SUN, CORAL, (170, 40, 140), (30, 180, 190)), (MINT, (20, 130, 190), BUBBLE, SUN))
    ramp = ramps[seed // 5 % 4]
    colours = [mix(ramp[n // 60], ramp[(n // 60 + 1) % 4], n % 60 / 60) for n in range(240)]
    out = Loop([])
    for i in range(FRAMES):
        turned = colours[i * 8:] + colours[:i * 8]
        base.putpalette([c for rgb in turned for c in rgb] + [0] * 48)
        out.append(base.convert("RGB"))
    return out


BIRD = ("...yyyy...", "..yyywwy..", ".yyyywkwy.", "ppyyywwoo.", "pppyyyoooo", ".ppyyyyoo.", "..yyyyy...")
INK = {"y": SUN, "w": WHITE, "k": PLUM, "o": CORAL, "p": BUBBLE}


def scene_game(best):
    """A bird that plays itself. Guests play the real one on their phones."""
    gaps = (18, 32)

    def paint(im, d, i, turn):
        for x in (-30, 0, 30, 60):
            cloud(d, x - i + 8, 14, .7, WHITE)
        for n in range(4):
            x = n * 30 + 40 - i * 2 - 30
            top = gaps[n % 2]
            for a, b in ((0, top - 10), (top + 12, 56)):
                d.rectangle((x, a, x + 8, b), fill=CORAL)
                d.line((x + 1, a, x + 1, b), fill=mix(CORAL, WHITE, .5))
                d.line((x + 8, a, x + 8, b), fill=(190, 50, 60))
            d.rectangle((x - 1, top - 13, x + 9, top - 10), fill=(255, 130, 110))
            d.rectangle((x - 1, top + 12, x + 9, top + 15), fill=(255, 130, 110))
        d.rectangle((0, 56, 63, 63), fill=(255, 196, 110))
        d.line((0, 56, 63, 56), fill=MINT)
        # The low gap reaches the bird at frame 12.5 and the high one half a loop later.
        y = 25 + 7 * math.cos(turn - TURN * 12.5 / FRAMES)
        rows = BIRD if i % 6 < 3 else BIRD[:3] + ("..yyywwoo.", "..yyyyoooo", "pppyyyyoo.", "pppyyyy...")
        sprite(d, rows, 14, round(y) - 3, INK)
        text = f"BEST {best[0]['score']} {plain(best[0]['name'])[:6]}" if best else "PLAY ON PHONE"
        centre(d, text, 58, PLUM)
    return animate(gradient((92, 214, 240), (190, 244, 236)), paint)


def scene_best(name, score):
    """Somebody beat the high score."""
    def paint(im, d, i, turn):
        for ray in range(10):
            a = TURN * (ray + i / FRAMES) / 10
            d.polygon([(32, 30)] + [(32 + 60 * math.cos(a + e), 30 + 60 * math.sin(a + e)) for e in (0, .31)], fill=(255, 176, 70))
        confetti(d, i, 5, 34)
        pop_centre(d, "NEW BEST!", 5, WHITE)
        pop_centre(d, str(score), 18 + round(math.sin(turn * 2) * 2), WHITE, 4 if score < 1000 else 3, CORAL)
        pop_centre(d, plain(name)[:7] or "GUEST", 48, SUN, 2)
    return animate(blank((255, 140, 80))[0], paint)


def fun_runner(w):
    """A jump-and-run game: coins ahead."""
    skin, cap, coat, leg = (255, 206, 160), AQUA, SUN, PLUM
    # Two pictures of the runner, one for each step. Every letter stands for a colour in `ink`.
    ink = {"c": cap, "s": skin, "k": PLUM, "j": coat, "l": leg}
    run = (("..cccc..", ".ccccccc", ".sssks..", ".sssss..", "..jjjj..", ".sjjjjs.", "..jjjj..", "..l..ll.", ".ll...l."),
           ("..cccc..", ".ccccccc", ".sssks..", ".sssss..", "..jjjj..", "..jjss..", "..jjjj..", "...ll...", "...lll.."))

    def paint(im, d, i, turn):
        # clouds, hills with eyes, and the ground: the hills are far away, so they move slowest
        for x in (0, 60, 120):
            cloud(d, x - i * 2 + 10, 12, 1, WHITE)
        for x in (-30, 0, 30, 60, 90):
            d.ellipse((x - i, 36, x - i + 34, 70), fill=(110, 214, 140))
            d.point((x - i + 12, 41), fill=WHITE)
            d.point((x - i + 20, 41), fill=WHITE)
        d.rectangle((0, 53, 63, 63), fill=(226, 130, 84))
        d.line((0, 53, 63, 53), fill=(70, 190, 110))
        d.line((0, 54, 63, 54), fill=(70, 190, 110))
        for x in range(0, 72, 6):
            d.line((x - i * 2 % 6, 57, x - i * 2 % 6, 63), fill=(196, 100, 66))
        for x in (0, 60, 120):
            c = x - i * 2 + 20
            # the box to jump over, with a heart on it
            d.rectangle((c, 45, c + 7, 52), fill=(190, 110, 230))
            d.rectangle((c, 45, c + 7, 45), fill=(226, 170, 255))
            heart(d, c + 3, 48, WHITE)
            # three coins that spin, because each gets narrower and wider; they are gone once the runner is there
            for k in range(3):
                w = round(2 * abs(math.cos(turn * 2 + k)))
                if not (c + k * 8 - 5 < 24 and c + k * 8 > -20 and i > 0 and c < 24):
                    d.ellipse((c + k * 8 - 5 - w, 24 + abs(k - 1) * 3, c + k * 8 - 5 + w, 29 + abs(k - 1) * 3), fill=SUN)
        t = (i - 24 + 30) % 30  # jump so that the box passes underneath
        lift = round(20 * math.sin(math.pi * t / 14)) if t < 14 else 0
        sprite(d, run[(i // 2) % 2 if not lift else 0], 18, 44 - lift, ink)
    return animate(gradient((112, 214, 255), (210, 246, 255)), paint)


def fun_sunset(w):
    """A whole evening in a few seconds: the sun goes down, the stars come out, and round again."""
    def paint(im, d, i, turn):
        # 1 is day and 0 is night. Nearly every colour below is a mix of one for each.
        day = .5 + .5 * math.cos(turn)
        sky = [mix(n, s, day) for n, s in (((12, 14, 52), (96, 120, 210)), ((40, 26, 90), (255, 130, 130)), ((96, 46, 110), (255, 200, 110)))]
        im.paste(gradient(*sky, sky[-1]), (0, 0))
        if day < .5:
            stars(d, i, 32)
        # the sun sinks while the moon climbs
        sun, moon = 12 + 34 * (1 - day), 12 + 34 * day
        # a crescent is a circle with another circle cut out of it
        crescent = Image.new("L", (64, 64))
        m = ImageDraw.Draw(crescent)
        m.ellipse((10, moon - 7, 24, moon + 7), fill=255)
        m.ellipse((6, moon - 9, 19, moon + 4), fill=0)
        im.paste(CREAM, (0, 0), crescent)
        d.ellipse((27, sun - 11, 49, sun + 11), fill=mix((255, 120, 70), (255, 238, 150), day))
        # the sea, which glitters under the sun or the moon
        d.rectangle((0, 34, 63, 63), fill=mix((22, 30, 84), (66, 130, 190), day))
        for n in range(6):
            wide = 10 - n + 3 * math.sin(turn * 3 + n * 1.7)
            x = 38 if day > .4 else 17
            d.line((x - wide, 35 + n * 2, x + wide, 35 + n * 2), fill=mix((200, 200, 240), (255, 200, 120), day))
        # a sailing boat goes by
        sail = 64 - (i / FRAMES * 84)
        d.polygon([(sail, 36), (sail + 12, 36), (sail + 9, 39), (sail + 3, 39)], fill=CREAM)
        d.polygon([(sail + 6, 24), (sail + 6, 35), (sail + 13, 35)], fill=CORAL)
        # the hill they sit on, and birds until it gets dark
        d.ellipse((-16, 44, 80, 90), fill=mix((30, 16, 50), (74, 40, 92), day))
        for n in range(3):
            x, y = (n * 11 + i * 64 // FRAMES) % 72 - 6, 8 + n * 5
            if day > .35:
                sprite(d, ("#...#", ".#.#.", "..#..") if (i // 3 + n) % 2 else (".....", ".###.", "#...#"), x, y, {"#": PLUM})
        # two people on a bench
        ink = {"h": (40, 22, 40), "H": (190, 80, 50), "a": CORAL, "b": AQUA, "s": (255, 200, 160)}
        sway = 1 if 8 < i < 24 else 0  # they lean in once it gets dark
        sprite(d, (".hhh.", "hhhhh", ".hss.", ".aaa.", "aaaaa", "aaaaa"), 24 + sway, 40, ink)
        sprite(d, (".HHH.", "HHHHH", ".ssHH", ".bbbH", "bbbbb", "bbbbb"), 32 - sway, 40, ink)
        d.rectangle((20, 46, 41, 47), fill=(190, 120, 70))
        d.line((20, 50, 41, 50), fill=(190, 120, 70))
        for x in (22, 39):
            d.line((x, 46, x, 54), fill=(190, 120, 70))
        # hearts float up, a third of a loop apart
        for k in range(3):
            t = (i / FRAMES + k / 3) % 1
            heart(d, 29 + round(6 * math.sin(t * 6 + k * 2)), round(38 - t * 32), mix(BUBBLE, (255, 200, 170), t))
    return animate(blank()[0], paint)


def fun_neon_drive(w):
    """A car on a glowing road at night."""
    # a palm tree of size s, leaning a little
    def palm(d, x, base, s, c):
        d.line((x, base, x + s // 5, base - s), fill=c)
        for a in (-2.9, -2.3, -1.2, -.6, -.1, 3.3):
            d.line((x + s // 5, base - s, x + s // 5 + math.cos(a) * s * .5, base - s + math.sin(a) * s * .35 + 1), fill=c)

    def paint(im, d, i, turn):
        # a sun with stripes
        d.ellipse((17, 8, 47, 38), fill=(255, 214, 90))
        for n in range(5):
            y = 22 + n * 3
            d.line((16, y, 48, y), fill=(255, 100, 140))
        # the city on the horizon
        for x, h, w in ((0, 9, 7), (8, 15, 5), (46, 12, 6), (53, 18, 5), (59, 8, 6)):
            d.rectangle((x, 34 - h, x + w, 34), fill=(84, 34, 120))
            for wy in range(36 - h, 33, 3):
                if (wy + x + i // 10) % 3:
                    d.point((x + 2, wy), fill=AQUA)
        # the ground, and a road that gets narrower far away
        d.rectangle((0, 34, 63, 63), fill=(44, 20, 78))
        d.polygon([(29, 34), (34, 34), (62, 63), (1, 63)], fill=(70, 54, 104))
        for n in range(4):  # lane marks rush towards you
            t = ((n + i / FRAMES * 2) % 4 / 4) ** 2
            y = 34 + t * 30
            d.line((31.5, y, 31.5, y + 1 + t * 5), fill=CREAM)
        # palms on both sides. The square makes them slow far away and fast close by, as in real life.
        for n in range(3):
            t = ((n + i / FRAMES) % 3 / 3) ** 2
            if t > .02:
                palm(d, round(26 - t * 40), round(35 + t * 28), round(5 + t * 40), (22, 10, 46))
                palm(d, round(37 + t * 40), round(35 + t * 28), round(5 + t * 40), (22, 10, 46))
        # the car sways and shakes: roof, two heads, body, lights and wheels
        x, y = 23 + round(2 * math.sin(turn)), 47 + (i // 3) % 2
        d.rounded_rectangle((x + 3, y - 4, x + 15, y + 3), 2, fill=(40, 26, 70))
        d.rectangle((x + 5, y - 3, x + 7, y), fill=(255, 206, 160))
        d.rectangle((x + 11, y - 3, x + 13, y), fill=(150, 90, 60))
        d.rounded_rectangle((x, y, x + 18, y + 7), 2, fill=BUBBLE)
        d.line((x + 1, y + 1, x + 17, y + 1), fill=(255, 200, 226))
        for a in (x + 1, x + 14):
            d.rectangle((a, y + 3, a + 3, y + 4), fill=(255, 40, 60))
            d.rectangle((a, y + 7, a + 3, y + 9), fill=(20, 10, 30))
    return animate(gradient((76, 32, 140), (240, 70, 150), (255, 160, 100), (255, 160, 100)), paint)


def fun_night_ops(w):
    """A helicopter with a searchlight, seen through night glasses."""
    def paint(im, d, i, turn):
        stars(d, i, 24)
        # where the helicopter is, and where its light points
        x, y = 16 + round(7 * math.sin(turn)), 13 + round(2 * math.sin(turn * 2))
        aim = 34 + round(20 * math.sin(turn - 1))
        # The beam is a mask: it lights up the sky, and then the hills at half the strength.
        beam = Image.new("L", (64, 64))
        ImageDraw.Draw(beam).polygon([(x + 18, y + 9), (aim - 8, 54), (aim + 9, 54)], fill=110)
        im.paste((200, 255, 190), (0, 0), beam)
        dark = (8, 30, 26)
        d.polygon([(0, 46), (12, 38), (24, 47), (38, 41), (52, 48), (63, 40), (63, 63), (0, 63)], fill=(18, 62, 48))
        im.paste((90, 170, 110), (0, 0), beam.point(lambda v: v // 2))
        d.rectangle((0, 54, 63, 63), fill=dark)
        # the helicopter: body, tail, fin, window and skid
        d.ellipse((x + 8, y, x + 24, y + 9), fill=dark)
        d.rectangle((x - 5, y + 3, x + 10, y + 4), fill=dark)
        d.rectangle((x - 6, y, x - 4, y + 5), fill=dark)
        d.rectangle((x + 19, y + 3, x + 22, y + 5), fill=(120, 220, 170))
        d.line((x + 10, y + 11, x + 23, y + 11), fill=dark)
        # four lengths in turn look like a rotor that spins
        w = (15, 9, 4, 11)[i % 4]
        d.line((x + 16 - w, y - 2, x + 16 + w, y - 2), fill=(150, 220, 180))
        if i % 10 < 3:
            d.point((x - 6, y), fill=(255, 60, 60))
        for n, sx in enumerate((10, 24, 45)):  # the squad jogs on the spot
            s = (i // 3 + n) % 2
            sprite(d, (".##.", "####", ".##.", "####", "####", ".##.", "#..#" if s else ".##.", "#..#" if s else ".#.#"), sx, 47, {"#": (4, 16, 16)})
            d.point((sx + 3, 48), fill=(120, 255, 170))
        # grass in the wind
        for sx in range(2, 64, 9):
            d.line((sx, 56, sx + round(math.sin(turn + sx)), 53), fill=(30, 80, 56))
    return animate(gradient((6, 34, 40), (22, 88, 76), (60, 140, 100)), paint)


def fun_cactus(w):
    """A cactus dances on a coloured floor."""
    def paint(im, d, i, turn):
        # a dance floor of tiles that swap colours to the beat
        for n in range(16):
            for m in range(4):
                d.rectangle((n * 8 - 32 + (m % 2) * 4, 48 + m * 4, n * 8 - 29 + (m % 2) * 4, 51 + m * 4), fill=POP[(n + m + i // 8 % 2) % 5])
        # The stem is drawn line by line: the higher the line, the further it leans.
        lean = math.sin(turn * 2) * 5
        for y in range(18, 48):
            x = 32 + lean * ((48 - y) / 30) ** 1.5
            d.line((x - 6, y, x + 6, y), fill=(52, 190, 120))
            d.point((x - 3, y), fill=(140, 236, 170))
            if y % 5 == 0:
                d.point((x + 3, y), fill=CREAM)
        x = 32 + lean
        # the head, with a flower on top
        d.ellipse((x - 6, 12, x + 6, 24), fill=(52, 190, 120))
        d.ellipse((x - 3, 9, x + 3, 13), fill=BUBBLE)
        # one arm goes up while the other goes down
        up = round(4 * math.sin(turn * 2))
        for side in (-1, 1):
            m = 32 + lean * .5
            d.line((m + side * 6, 33, m + side * 13, 33), fill=(52, 190, 120), width=4)
            d.line((m + side * 13, 33, m + side * 14, 24 + side * up), fill=(52, 190, 120), width=4)
        d.rectangle((x - 5, 19, x + 5, 21), fill=PLUM)  # sunglasses
        d.point((x - 3, 19), fill=WHITE)
        d.point((x + 2, 19), fill=WHITE)
        d.arc((x - 3, 21, x + 3, 27), 10, 170, fill=PLUM)
        # the pot
        d.polygon([(23, 47), (41, 47), (38, 60), (26, 60)], fill=CORAL)
        d.rectangle((22, 45, 42, 48), fill=(255, 140, 120))
        # music notes float up
        for k in range(3):
            t = (i / FRAMES + k / 3) % 1
            nx, ny = (8, 50, 12)[k] + round(3 * math.sin(t * 7)), round(40 - t * 34)
            sprite(d, (".##", ".#.", "##.", "##."), nx, ny, {"#": PLUM})
    return animate(gradient((255, 220, 90), (255, 176, 90)), paint)


def fun_ufo(w):
    """A flying saucer borrows a cow."""
    def paint(im, d, i, turn):
        stars(d, i, 44)
        d.ellipse((-10, 50, 74, 90), fill=(60, 170, 120))
        x = 32 + round(3 * math.sin(turn))
        beam = Image.new("L", (64, 64))
        ImageDraw.Draw(beam).polygon([(x - 5, 18), (x + 5, 18), (45, 54), (19, 54)], fill=130 + round(40 * math.sin(turn * 3)))
        im.paste((255, 244, 150), (0, 0), beam)
        t = .5 - .5 * math.cos(turn)
        y = round(45 - t * 20)
        sprite(d, (".........kk", "wkwwwkww.wwb", "wwwkkwwwwwwp", "kwwwwwkw....", "w.w..w.w....", "k.k..k.k...."),
               26 + round(math.sin(turn * 2)), y, {"w": WHITE, "k": PLUM, "p": BUBBLE, "b": PLUM})
        d.ellipse((x - 6, 5, x + 6, 16), fill=(170, 240, 255))
        d.rectangle((x - 1, 9, x + 1, 11), fill=MINT)
        d.ellipse((x - 14, 11, x + 14, 19), fill=(190, 170, 230))
        for n in range(5):
            d.rectangle((x - 11 + n * 5, 15, x - 10 + n * 5, 16), fill=POP[(n + i // 3) % 5])
    return animate(gradient((44, 24, 100), (130, 70, 170)), paint)


def scene_sky(fl, w, turn_no=0):
    """A plane that is nearby right now. It stays in the middle, where it can be read, and the world rushes by."""
    if fl.cfg["lat"] is None:
        return scene_message("Set your location")
    # The hour and the weather are the real ones outside.
    back, night = sky_at(w["hour"], 64)
    grey = w["sky"] in ("rain", "storm", "snow", "fog", "cloud")
    if grey:
        back = gradient(*weather_sky({**w, "night": night}))
    # After two minutes without news, the plane is somewhere else.
    planes = fl.near[:3] if time.time() - fl.near_at < 120 else []
    p = planes[turn_no % len(planes)] if planes else None
    puff = mix(back.getpixel((0, 40)), WHITE, .22 if night else .7)
    west, plane, code, strip = False, None, "", "CLEAR SKIES"
    if p:
        code = plain(p.get("code") or p["name"])[:8] or "HELLO!"
        # `track` is the way it flies, in degrees. From 180 to 360 is westward.
        west = (p.get("track") or 0) % 360 >= 180
        city = plain(p.get("city") or "")
        # The strip names the city if that fits, or else the airport, or else just the direction.
        way = "GOING WEST" if west else "GOING EAST"
        strip = next((t for t in (f"TO {city}", city) if city and len(t) <= 15), f"TO {p['to']}" if p.get("to") else way)
        tail = (CORAL, (40, 120, 230), (255, 150, 40), (30, 170, 150), (200, 70, 190))[sum(map(ord, code[:2])) % 5]
        # The plane is drawn once at twice the size, and turned around if it goes west.
        plane = Image.new("RGBA", (max(map(len, PLANE)), len(PLANE)))
        draw_plane(ImageDraw.Draw(plane), 0, 0, tail, night)
        plane = plane.resize((plane.width * 2, plane.height * 2), Image.NEAREST)
        if west:
            plane = plane.transpose(Image.FLIP_LEFT_RIGHT)

    # The street below: one piece that comes round again, with home in the middle of it.
    street = Image.new("RGBA", (64, 64))
    d = ImageDraw.Draw(street)
    grass, leaf = ((34, 92, 84), (30, 110, 92)) if night else ((104, 206, 120), (52, 172, 104))
    d.rectangle((0, 50, 63, 63), fill=grass)
    for x, r in ((8, 6), (55, 7)):
        d.rectangle((x - 1, 45, x, 52), fill=(110, 70, 60))
        d.ellipse((x - r, 36, x + r, 48), fill=leaf)
        d.ellipse((x - r + 2, 37, x, 42), fill=mix(leaf, WHITE, .22))
    d.rectangle((39, 34, 42, 42), fill=(170, 74, 84))
    d.rectangle((21, 44, 43, 54), fill=(206, 186, 206) if night else CREAM)
    d.polygon([(17, 45), (32, 35), (47, 45)], fill=(190, 66, 84) if night else CORAL)
    for x in (23, 36):
        d.rectangle((x, 46, x + 5, 51), fill=PLUM)
        d.rectangle((x + 1, 47, x + 4, 50), fill=mix(SUN, WHITE, .25) if night else (130, 210, 240))
    d.rectangle((30, 47, 34, 54), fill=AQUA)
    fur = (255, 170, 80)  # the cat on the roof, watching it go by
    d.rectangle((23, 35, 26, 39), fill=fur)
    d.rectangle((22, 32, 27, 35), fill=fur)
    d.point([(22, 31), (27, 31)], fill=fur)

    def paint(im, d, i, turn):
        go = i / FRAMES * 64 * (-1 if west else 1)
        if night and not grey:
            stars(d, i, 34)
        for x in (-64, 0, 64):  # far clouds, then near ones
            cloud(d, x + 40 - go, 15, .7, mix(puff, back.getpixel((0, 15)), .4))
            cloud(d, x + 8 - go, 30, 1, puff)
        fall(d, i, w, (0, 0, 63, 54))
        roll(im, street, go)
        if plane:
            bob = round(2 * math.sin(turn))
            x, y = (64 - plane.width) // 2, 14 + bob
            for n in range(5):  # wind
                q = (n * 29 - go * 2) % 84 - 14
                d.line((q, 13 + n * 5, q + 7, 13 + n * 5), fill=mix(puff, WHITE, .4))
            im.paste(plane, (x, y), plane)
            # a red light on the plane blinks
            if i % 15 < 8:
                lamp = x + (plane.width - 10 if west else 8)
                d.rectangle((lamp, y - 1, lamp + 1, y), fill=(255, 50, 60))
            k = 2 if len(code) <= 7 else 1
            pop_centre(d, code, 1 if k == 2 else 4, SUN, k)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, strip, 57, SUN)
    return animate(back, paint)


def weather_sky(w):
    """Colours for the sky outside, top and bottom."""
    if w["night"]:
        return {"rain": ((24, 26, 62), (50, 56, 104)), "storm": ((22, 18, 48), (60, 46, 96)), "snow": ((40, 44, 92), (96, 104, 160)),
                "cloud": ((30, 32, 72), (66, 68, 118)), "fog": ((62, 66, 100), (110, 112, 146))}.get(w["sky"], ((18, 16, 58), (70, 50, 128)))
    return {"rain": ((86, 112, 170), (140, 164, 204)), "storm": ((60, 62, 104), (112, 104, 150)), "snow": ((156, 184, 220), (220, 232, 246)),
            "cloud": ((130, 170, 210), (200, 218, 234)), "fog": ((176, 190, 204), (220, 226, 232))}.get(w["sky"], ((70, 180, 246), (190, 236, 255)))


def fall(d, i, w, box):
    """Rain or snow inside a box, looping smoothly."""
    x0, y0, x1, y1 = box
    wide, high = x1 - x0 + 1, y1 - y0 + 1
    if w["sky"] in ("rain", "storm"):
        for n in range(wide * high // 95):
            rnd = random.Random(n * 7 + 1)
            x, y = x0 + rnd.randrange(wide), y0 + (rnd.randrange(high) + i * high * rnd.choice((2, 3)) // FRAMES) % high
            d.line((x, y, x, min(y1, y + 2)), fill=(190, 220, 255))
    elif w["sky"] == "snow":
        for n in range(wide * high // 70):
            rnd = random.Random(n * 5 + 2)
            x = x0 + (rnd.randrange(wide) + round(2 * math.sin(TURN * i / FRAMES + n))) % wide
            d.point((x, y0 + (rnd.randrange(high) + i * high // FRAMES) % high), fill=WHITE)


def fun_window_cat(w):
    """A cat at the window, watching the real weather outside."""
    top, low = weather_sky(w)
    back = gradient(top, low, low)
    wall = (112, 76, 140) if w["night"] else (255, 176, 140)

    def paint(im, d, i, turn):
        # The sky: moon and stars, the sun, or clouds.
        if w["sky"] == "clear" and w["night"]:
            stars(d, i, 30)
            moon = Image.new("L", (64, 64))
            m = ImageDraw.Draw(moon)
            m.ellipse((40, 8, 50, 18), fill=255)
            m.ellipse((37, 6, 47, 16), fill=0)
            im.paste(CREAM, (0, 0), moon)
        elif w["sky"] == "clear":
            for k in range(8):
                a = TURN * (k + i / FRAMES) / 8
                d.line((44 + 8 * math.cos(a), 14 + 8 * math.sin(a), 44 + 10 * math.cos(a), 14 + 10 * math.sin(a)), fill=SUN)
            d.ellipse((39, 9, 49, 19), fill=SUN)
        else:
            for x in (-60, 0, 60):
                cloud(d, x + i * 2 + 10, 12, .9, mix(top, WHITE, .3))
        # houses across the street, with their lights on in bad weather and at night
        for x, h in ((9, 14), (18, 22), (28, 12), (37, 20), (47, 15)):
            d.rectangle((x, 44 - h, x + 7, 44), fill=mix(low, PLUM, .55))
            for y in range(47 - h, 43, 4):
                if (x + y) % 3:
                    d.point((x + 2 + y % 3, y), fill=SUN if w["night"] or w["sky"] in ("rain", "storm") else mix(low, WHITE, .5))
            if w["sky"] == "snow":
                d.line((x, 44 - h, x + 7, 44 - h), fill=WHITE)
        if w["sky"] == "storm" and 3 <= i <= 7:  # one soft bolt per loop, never a strobe
            d.line([(46, 6), (42, 14), (46, 15), (41, 25)], fill=mix(SUN, top, abs(i - 5) / 4))
        # leaves blow past
        if w["sky"] == "wind":
            for n in range(5):
                x = 9 + (n * 17 + i * 90 // FRAMES) % 45
                d.rectangle((x, 12 + n * 6 + round(2 * math.sin(turn + n)), x + 1, 12 + n * 6 + round(2 * math.sin(turn + n))), fill=(CORAL, SUN)[n % 2])
        if w["sky"] == "fog":
            for n in range(4):
                x = round(4 * math.sin(turn + n * 2))
                d.rounded_rectangle((10 + x, 22 + n * 6, 52 + x, 24 + n * 6), 1, fill=mix(low, WHITE, .4))
        fall(d, i, w, (9, 6, 54, 43))
        # The wall and the window frame come last, so that everything so far is outside.
        for box in ((0, 0, 63, 2), (0, 0, 5, 47), (58, 0, 63, 47)):
            d.rectangle(box, fill=wall)
        for box in ((6, 3, 57, 5), (6, 44, 57, 47), (6, 3, 8, 46), (55, 3, 57, 46), (31, 5, 32, 44)):
            d.rectangle(box, fill=CREAM)
        # the sill
        d.rectangle((0, 48, 63, 63), fill=(150, 70, 110) if w["night"] else (214, 96, 96))
        fur, dark = (255, 170, 80), (226, 130, 50)
        # a butterfly on the other side of the glass, and a cat who really wants it
        bx, by = 32 + 17 * math.cos(turn), 14 + 5 * math.sin(turn * 2)
        flap = 1 + 2 * (i // 2 % 2)
        d.ellipse((bx - 1 - flap, by - 3, bx - 1, by + 2), fill=BUBBLE)
        d.ellipse((bx + 1, by - 3, bx + 1 + flap, by + 2), fill=BUBBLE)
        d.line((bx, by - 2, bx, by + 2), fill=PLUM)
        # the cat follows the butterfly, and jumps for it twice in a loop
        cx, up = round(10 * math.cos(turn)), round(7 * abs(math.sin(turn)))
        # from back to front: tail, body, head and ears
        for k in range(14):
            y = 45 - up - k * .8 - 4 * math.sin(k / 3 + turn * 2)
            d.rectangle((25 + cx + k * .7, y, 27 + cx + k * .7, y + 2), fill=dark)
        d.ellipse((17 + cx, 28 - up, 31 + cx, 47 - up // 2), fill=fur)
        d.ellipse((17 + cx, 17 - up, 31 + cx, 29 - up), fill=fur)
        d.polygon([(17 + cx, 21 - up), (18 + cx, 13 - up), (23 + cx, 18 - up)], fill=fur)
        d.polygon([(31 + cx, 21 - up), (30 + cx, 13 - up), (25 + cx, 18 - up)], fill=fur)
        for side in (-1, 1):  # paws up
            px = 24 + cx + side * 7
            d.line((px, 34 - up, px + side * 2, 24 - up - (4 if (i * 4 // FRAMES + side) % 4 < 2 else 0)), fill=fur, width=3)
        for y in (33, 37, 41):
            d.line((21 + cx, y - up, 27 + cx, y - up), fill=dark)
        if w["sky"] == "snow":  # a scarf for the cold
            d.rectangle((18 + cx, 28 - up, 30 + cx, 30 - up), fill=CORAL)
        # a mug of something hot
        d.ellipse((42, 38, 49, 45), fill=AQUA)
        d.rectangle((42, 38, 49, 40), fill=CREAM)
        d.rectangle((42, 39, 49, 41), fill=AQUA)
        d.arc((47, 39, 52, 44), -90, 90, fill=AQUA)
        for k in range(5):
            d.point((45 + round(math.sin(turn + k)), 36 - k), fill=WHITE)
        # the weather in one word, and the temperature
        words = {"rain": "RAINY", "storm": "STORMY", "snow": "SNOW DAY", "cloud": "CLOUDY", "fog": "FOGGY", "wind": "WINDY"}.get(w["sky"], "CLEAR" if w["night"] else "SUNNY")
        centre(d, f"{words} {w['temp']}{w['unit']}" if w.get("temp") is not None else words, 53, CREAM)
    return animate(back, paint)


def fun_rainy_duck(w):
    """A duck enjoys the rain."""
    duck = ("....yyyy.....", "...yyyyyy....", "...yyykyyoo..", "...yyyyyyooo.", "....yyyy.....", "y..yyyyyy....", "yyyyyyyyyyy..",
            "yyywwwwyyyy..", ".yywwwyyyyy..", "..yyyyyyyy...", "...yyyyyy....")

    def paint(im, d, i, turn):
        # clouds, rain and a pond
        for x in (-60, 0, 60):
            cloud(d, x + i * 2 + 6, 7, 1.1, (150, 170, 214))
        fall(d, i, {"sky": "rain"}, (0, 12, 63, 50))
        d.rectangle((0, 51, 63, 63), fill=(70, 130, 190))
        # rings where drops fall on the water
        for n in range(4):
            t = (i / FRAMES * 2 + n * .27) % 1
            x, y = (9, 52, 26, 44)[n], (54, 57, 60, 61)[n]
            d.ellipse((x - 5 * t, y - 1.5 * t, x + 5 * t, y + 1.5 * t), outline=mix((200, 230, 255), (70, 130, 190), t))
        # the umbrella bobs along with the duck
        y = round(math.sin(turn * 2))
        d.line((41, 18 + y, 41, 42 + y), fill=PLUM)
        d.pieslice((14, 6 + y, 58, 36 + y), 180, 360, fill=CORAL)
        d.pieslice((25, 6 + y, 47, 36 + y), 180, 360, fill=CREAM)
        d.pieslice((31, 6 + y, 41, 36 + y), 180, 360, fill=CORAL)
        # the duck is drawn small and shown twice as big
        big = Image.new("RGBA", (13, 11))
        sprite(ImageDraw.Draw(big), duck, 0, 0, {**INK, "w": (255, 188, 40)})
        big = big.resize((26, 22), 0)
        im.paste(big, (20, 31 + y), big)
        d.line((22, 53, 44, 53), fill=(130, 180, 226))
    return animate(gradient((96, 116, 176), (170, 190, 222)), paint)


def fun_snowman(w):
    """A snowman on skis."""
    def paint(im, d, i, turn):
        if w["night"]:
            stars(d, i, 30)
        go = i / FRAMES * 64
        slope = lambda x: 44 + x * .22
        for x in (-64, 0, 64):
            for off, h in ((4, 26), (26, 18), (46, 30)):
                tx = x + off + 64 - go
                y = slope(tx) + 2
                for k in range(3):
                    top, half = y - h + k * h // 4, 4 + k * 2
                    d.polygon([(tx, top), (tx - half, top + h // 2), (tx + half, top + h // 2)], fill=(40, 130, 116))
                    d.line((tx - 1, top + 1, tx + 1, top + 1), fill=WHITE)
        d.polygon([(0, slope(0)), (63, slope(63)), (63, 63), (0, 63)], fill=(240, 246, 255))
        for n in range(6):
            x = (n * 23 - go * 2) % 76 - 10
            y = slope(x) + 4 + n % 3 * 4
            d.line((x, y, x + 8, y + 2), fill=(170, 194, 236), width=2)
        hop = round(9 * max(0, math.sin(turn)))  # over a bump
        y, lean = 1 - hop, round(2 * math.sin(turn + 1))
        d.line((14, 52 + y, 48, 59 + y), fill=CORAL, width=2)
        d.line((48, 59 + y, 51, 57 + y), fill=CORAL, width=2)
        d.ellipse((19, 33 + y, 41, 55 + y), fill=WHITE, outline=(196, 212, 240))
        x = lean + 2
        for k in range(12):  # the scarf streams out behind
            sy = 33 + y + 3 * math.sin(k / 2.5 - turn * 3)
            d.rectangle((23 + x - k * 1.6, sy, 25 + x - k * 1.6, sy + 2), fill=CORAL)
        d.ellipse((21 + x, 17 + y, 39 + x, 35 + y), fill=WHITE, outline=(196, 212, 240))
        d.rectangle((23 + x, 32 + y, 38 + x, 35 + y), fill=CORAL)
        d.rectangle((20 + x, 16 + y, 40 + x, 18 + y), fill=PLUM)
        d.rectangle((24 + x, 7 + y, 36 + x, 16 + y), fill=PLUM)
        d.rectangle((24 + x, 13 + y, 36 + x, 14 + y), fill=AQUA)
        for e in (29, 35):
            d.rectangle((e + x, 23 + y, e + 1 + x, 24 + y), fill=PLUM)
        d.polygon([(33 + x, 25 + y), (33 + x, 28 + y), (42 + x, 27 + y)], fill=(255, 150, 50))
        reach = round(8 * math.sin(turn * 2))
        d.line((39, 41 + y, 50, 36 + y - reach), fill=(130, 80, 60), width=2)
        d.line((21, 41 + y, 10, 38 + y + reach), fill=(130, 80, 60), width=2)
        if not hop:
            for n in range(7):  # powder
                q = (i / 7 + n / 7) % 1
                d.ellipse((14 - q * 14, 52 - q * 9 + n % 3 * 2, 16 - q * 14, 54 - q * 9 + n % 3 * 2), fill=WHITE)
        fall(d, i, {"sky": "snow"}, (0, 0, 63, 63))
    return animate(gradient((60, 60, 130), (150, 150, 210)) if w["night"] else gradient((110, 176, 236), (190, 222, 250)), paint)


def fun_cozy_storm(w):
    """Safe inside while it thunders."""
    def paint(im, d, i, turn):
        # Lightning that swells and fades once per loop. A sudden flash would be no fun in a dark room.
        lit = max(0, 1 - abs(i - 6) / 4)
        for x in (-60, 0, 60):
            cloud(d, x + i * 2 + 4, 8, 1.4, mix((78, 66, 118), (170, 160, 220), lit * .5))
            cloud(d, x + i * 2 + 34, 12, 1.1, (62, 52, 100))
        if 3 <= i <= 9:
            d.line([(52, 15), (47, 25), (52, 26), (46, 39)], fill=mix(SUN, (60, 50, 100), 1 - lit), width=2)
        # a house on a hill
        d.ellipse((-20, 46, 84, 90), fill=(44, 84, 92))
        d.rectangle((17, 32, 43, 52), fill=(236, 150, 110))
        d.polygon([(12, 33), (30, 17), (48, 33)], fill=(170, 60, 90))
        d.rectangle((38, 18, 42, 27), fill=(120, 60, 80))
        # smoke from the chimney
        for k in range(4):
            t = (i / FRAMES + k / 4) % 1
            r = 1 + t * 2
            x, y = 40 + math.sin(t * 5) * 3, 17 - t * 14
            d.ellipse((x - r, y - r, x + r, y + r), fill=mix((190, 180, 210), (70, 60, 106), t))
        # windows that glow like a fire
        warm = mix((255, 196, 80), (255, 226, 130), .5 + .5 * math.sin(turn * 2))
        for x in (20, 34):
            d.rectangle((x, 36, x + 6, 42), fill=warm)
            d.line((x + 3, 36, x + 3, 42), fill=(170, 60, 90))
            d.line((x, 39, x + 6, 39), fill=(170, 60, 90))
        d.rectangle((28, 43, 32, 52), fill=PLUM)
        heart(d, 29, 28, warm)
        # the rain is in front of everything
        fall(d, i, {"sky": "rain"}, (0, 14, 63, 63))
    return animate(gradient((44, 36, 78), (92, 80, 134)), paint)


def fun_beach_dog(w):
    """Surf's up, and the dog is good at it."""
    def paint(im, d, i, turn):
        go = i / FRAMES
        for k in range(10):
            a = TURN * (k + go) / 10
            d.line((52 + 9 * math.cos(a), 11 + 9 * math.sin(a), 52 + 13 * math.cos(a), 11 + 13 * math.sin(a)), fill=SUN, width=2)
        d.ellipse((45, 4, 59, 18), fill=SUN)
        for x in (0, 64):
            cloud(d, x + 10 - go * 64, 9, 1, WHITE)
            ix = x + 34 - go * 64  # an island with a palm tree
            d.ellipse((ix - 12, 28, ix + 12, 42), fill=(255, 222, 150))
            d.line((ix, 29, ix + 2, 17), fill=(150, 100, 70), width=2)
            for px, py in ((-7, 17), (-4, 12), (7, 12), (10, 18)):
                d.line((ix + 2, 16, ix + px, py), fill=(50, 170, 100), width=2)
        sea = lambda x, k: 42 + k * 9 + (6 - k) * math.sin(x / 64 * TURN * (1 if k == 0 else 2) + turn * (1 + k) + k * 2)
        d.polygon([(x, sea(x, 0)) for x in range(64)] + [(63, 63), (0, 63)], fill=(30, 170, 210))
        d.line([(x, sea(x, 0)) for x in range(64)], fill=WHITE, width=2)
        y = round(sea(32, 0)) - 6
        tilt = round((sea(44, 0) - sea(20, 0)) * .5)
        fur, ear = (236, 176, 106), (180, 112, 60)
        d.line((11, y + 7 - tilt, 53, y + 7 + tilt), fill=BUBBLE, width=5)
        d.line((14, y + 7 - tilt, 50, y + 7 + tilt), fill=CREAM)
        for x, t in ((21, -tilt // 2), (36, tilt // 2)):
            d.line((x, y - 4, x, y + 4 + t), fill=mix(fur, WHITE, .3), width=4)
        d.rounded_rectangle((18, y - 12, 41, y - 1), 5, fill=fur)
        wag = 6 if i * 4 // FRAMES % 2 else -4
        d.line((19, y - 9, 12, y - 13 - wag), fill=fur, width=3)
        hy = y - 27 + round(math.sin(turn * 2))
        d.ellipse((32, hy, 48, hy + 16), fill=fur)
        fly = 4 if i * 4 // FRAMES % 2 else 0  # ears in the wind
        d.polygon([(33, hy + 2), (37, hy + 4), (31 - fly, hy + 14 - fly), (27 - fly, hy + 11 - fly)], fill=ear)
        d.rounded_rectangle((44, hy + 2, 48, hy + 12), 2, fill=ear)
        d.rectangle((34, hy + 5, 46, hy + 7), fill=PLUM)
        for x in (35, 42):
            d.rectangle((x, hy + 6, x + 3, hy + 9), fill=PLUM)
            d.point((x + 1, hy + 6), fill=WHITE)
        d.rectangle((39, hy + 10, 41, hy + 11), fill=PLUM)
        d.rectangle((39, hy + 13, 41, hy + 16), fill=(255, 120, 140))
        for k, c in ((1, (24, 140, 196)), (2, (20, 112, 172))):
            d.polygon([(x, sea(x, k)) for x in range(64)] + [(63, 63), (0, 63)], fill=c)
            d.line([(x, sea(x, k)) for x in range(64)], fill=(170, 236, 246))
        for n in range(8):  # spray
            q = (go * 3 + n / 8) % 1
            sx, sy = 12 - q * 12, y + 6 - 12 * math.sin(q * math.pi) + n % 3
            d.rectangle((sx, sy, sx + 1, sy + 1), fill=WHITE)
    return animate(gradient((60, 190, 246), (180, 238, 255)), paint)


def fun_kite(w):
    """Running with a kite: legs going, hills rolling by, and the kite looping all over the sky."""
    def paint(im, d, i, turn):
        go = i / FRAMES
        for x in (0, 64):
            cloud(d, x + 14 - go * 64, 9, 1, WHITE)
            cloud(d, x + 46 - go * 64, 25, .7, (226, 246, 255))
        for x in (0, 64, 128):  # the hills and a tree run past the other way
            d.ellipse((x - 20 - go * 64, 45, x + 30 - go * 64, 80), fill=(110, 214, 130))
        d.rectangle((0, 54, 63, 63), fill=(80, 190, 116))
        for x in (0, 64):
            tx = round(x + 40 - go * 64)
            d.rectangle((tx - 1, 47, tx + 1, 56), fill=(130, 84, 60))
            d.ellipse((tx - 7, 34, tx + 7, 49), fill=(52, 156, 98))
            d.ellipse((tx - 5, 36, tx, 41), fill=(110, 200, 130))
        for n in range(6):
            x = round(n * 11 - go * 128) % 66 - 1
            d.line((x, 58 + n % 3 * 2, x + 2, 58 + n % 3 * 2), fill=(CREAM, SUN, BUBBLE)[n % 3])
        # the kite flies a lying eight, and leans into every turn
        x, y = 42 + 14 * math.cos(turn), 16 + 7 * math.sin(turn * 2)
        lean = .75 * math.cos(turn + .6)
        spin = lambda px, py: (x + px * math.cos(lean) - py * math.sin(lean), y + px * math.sin(lean) + py * math.cos(lean))
        up, right, down, left, mid = spin(0, -10), spin(7, 0), spin(0, 10), spin(-7, 0), spin(0, 0)
        hop = i * 4 // FRAMES % 2
        hand = (20, 41 - hop)
        d.line([(hand[0] + (mid[0] - hand[0]) * t, hand[1] + (mid[1] - hand[1]) * t + 5 * math.sin(math.pi * t)) for t in (0, .25, .5, .75, 1)], fill=PLUM)
        d.polygon([up, right, down, left], fill=CORAL)
        d.polygon([up, right, mid], fill=SUN)
        d.polygon([down, left, mid], fill=AQUA)
        for k in range(4):  # the tail trails behind
            tx, ty = spin(-lean * k * 3, 13 + k * 4)
            heart(d, round(tx + 2 * math.sin(turn * 2 - k)), round(ty), POP[k])
        # the kid
        y = 40 - hop
        for k in range(8):  # scarf
            d.point((9 - k, y + 2 + round(1.5 * math.sin(turn * 4 - k * .8))), fill=SUN)
        for leg, colour in ((0, (70, 40, 110)), (1, PLUM)):
            step = 4 if (leg + hop) % 2 else -4
            d.line((13, y + 10, 13 + step, y + 14), fill=colour, width=2)
            d.line((13 + step, y + 15, 14 + step, y + 15), fill=CORAL)
        d.rectangle((10, y + 2, 16, y + 10), fill=BUBBLE)
        d.line((15, y + 4, hand[0], hand[1]), fill=(255, 206, 160), width=2)
        d.ellipse((9, y - 6, 17, y + 2), fill=(255, 206, 160))
        d.pieslice((8, y - 8, 18, y + 2), 180, 360, fill=(120, 60, 60))
        d.point((15, y - 2), fill=PLUM)
    return animate(gradient((90, 200, 250), (206, 244, 255)), paint)


def fun_coffee(w):
    """A mug that is far more awake than you are."""
    def paint(im, d, i, turn):
        for k in range(12):
            a = TURN * (k + i / FRAMES) / 12
            d.polygon([(32, 40)] + [(32 + 70 * math.cos(a + e), 40 + 70 * math.sin(a + e)) for e in (0, .26)], fill=(255, 226, 120))
        d.rectangle((0, 52, 63, 63), fill=(170, 84, 70))
        x, y = round(6 * math.sin(turn)), -round(9 * abs(math.sin(turn * 2)))
        d.ellipse((12, 48, 52, 55), fill=CREAM)
        d.arc((38 + x, 30 + y, 54 + x, 44 + y), -100, 100, fill=CORAL, width=3)
        d.rounded_rectangle((14 + x, 26 + y, 44 + x, 52 + y), 6, fill=CORAL)
        d.ellipse((14 + x, 22 + y, 44 + x, 31 + y), fill=(255, 140, 120))
        d.ellipse((16 + x, 24 + y, 42 + x, 30 + y), fill=(110, 62, 50))
        for n in range(3):  # a splash when it lands
            q = (i / FRAMES * 2 + n * .1) % 1
            d.ellipse((22 + x + n * 7, 21 + y - 12 * math.sin(q * math.pi), 24 + x + n * 7, 23 + y - 12 * math.sin(q * math.pi)), fill=(130, 74, 56))
        for e in (22, 34):
            d.rectangle((e + x, 36 + y, e + 2 + x, 40 + y), fill=PLUM)
            d.point((e + x, 36 + y), fill=WHITE)
        d.chord((24 + x, 39 + y, 34 + x, 48 + y), 0, 180, fill=PLUM)
        for e in (18, 37):
            d.line((e + x, 43 + y, e + 2 + x, 43 + y), fill=(255, 170, 170))
        for side in (0, 1):  # jazz hands
            ax, up = (14, 44)[side] + x, (i * 4 // FRAMES + side) % 2
            d.line((ax, 40 + y, ax + (9 if side else -9), (28 if up else 46) + y), fill=PLUM, width=2)
        centre(d, "GOOD MORNING", 57, WHITE)
    return animate(gradient((255, 140, 90), (255, 176, 90)), paint)


def fun_fireworks(w):
    """Fireworks over the city."""
    # In December it already greets the new year.
    now = time.localtime()
    words = f"HAPPY {now.tm_year + (now.tm_mon == 12)}" if now.tm_mon in (1, 12) else "HOORAY!"

    def paint(im, d, i, turn):
        stars(d, i, 40)
        # Four rockets: where each one bursts, and at which picture.
        for n, (x, y, at) in enumerate(((16, 19, 0), (48, 16, 8), (32, 26, 15), (10, 30, 23))):
            t = ((i - at) % FRAMES) / FRAMES
            if t > .75:  # going up
                k = (t - .75) / .25
                d.line((x, 56 - (56 - y) * k, x, 62 - (56 - y) * k), fill=SUN, width=2)
            elif t < .55:
                # The burst opens fast, slows down, and then sinks and fades.
                k = t / .55
                r, fade = 25 * (1 - (1 - k) ** 2), max(0, (k - .5) * 1.7)
                one, two = (mix(mix(POP[(n * 2 + q) % 5], WHITE, .25), (30, 20, 74), fade) for q in (0, 1))
                # sixteen streaks in two colours, long and short in turn
                for a in range(16):
                    c, s = math.cos(TURN * a / 16), math.sin(TURN * a / 16)
                    out = r * (1 if a % 2 else .7)
                    d.line((x + c * out * k * .8, y + s * out * k * .8 + t * t * 14, x + c * out, y + s * out + t * t * 14), fill=(one, two)[a % 2], width=2)
                    d.rectangle((x + c * out, y + s * out + t * t * 14, x + c * out + 1, y + s * out + t * t * 14 + 1), fill=mix(WHITE, (30, 20, 74), fade))
        # the city below
        for x, h in ((0, 10), (9, 16), (17, 8), (25, 13), (35, 9), (43, 18), (52, 12)):
            d.rectangle((x, 53 - h, x + 8, 53), fill=(18, 12, 44))
            for y in range(56 - h, 52, 3):
                d.point((x + 2 + y % 4, y), fill=SUN)
        d.rectangle((0, 54, 63, 63), fill=PLUM)
        centre(d, words, 57, SUN)
    return animate(gradient((16, 12, 54), (70, 36, 110)), paint)


def fun_tree(w):
    """The tree has a dance, and the presents hop along."""
    def paint(im, d, i, turn):
        # beams of light turn behind the tree
        for k in range(8):
            a = TURN * (k + i / FRAMES) / 8
            d.polygon([(32, 34)] + [(32 + 70 * math.cos(a + e), 34 + 70 * math.sin(a + e)) for e in (0, .4)], fill=(136, 78, 150))
        d.rectangle((0, 52, 63, 63), fill=(150, 80, 80))
        # the top sways the most, and the foot not at all
        sway = lambda y: (52 - y) / 42 * 9 * math.sin(turn)
        d.rectangle((29, 48, 35, 56), fill=(120, 70, 50))
        # three layers of branches
        for k, (y, half) in enumerate(((10, 10), (20, 16), (31, 22))):
            top, low = 32 + sway(y), 32 + sway(y + 18)
            d.polygon([(top, y), (low - half, y + 18), (low + half, y + 18)], fill=mix((30, 140, 96), (50, 170, 110), k / 3))
        # lights, of which every third is on
        for n in range(15):
            y = 19 + n * 28 // 15
            x = 32 + sway(y) + math.sin(n * 2.4) * (y - 8) * .4
            on = (n + i * 6 // FRAMES) % 3 == 0
            d.ellipse((x - 1, y - 1, x + 1, y + 1), fill=mix(POP[n % 5], WHITE, .5) if on else mix((40, 110, 90), POP[n % 5], .55))
        # a star that twinkles
        star = ("..y..", ".yyy.", "yyyyy", ".yyy.", ".y.y.") if i * 4 // FRAMES % 2 else ("y...y", ".yyy.", ".yyy.", ".yyy.", "y...y")
        sprite(d, star, round(30 + sway(8)), 5, {"y": SUN})
        # the presents hop one after the other
        for n, (x, wide, c, r) in enumerate(((3, 12, CORAL, SUN), (47, 13, AQUA, CREAM), (17, 9, BUBBLE, PLUM))):
            y = 61 - round(7 * abs(math.sin(turn + n * 1.1)))
            d.rectangle((x, y - wide, x + wide, y), fill=c)
            d.line((x + wide // 2, y - wide, x + wide // 2, y), fill=r)
            d.line((x, y - wide // 2, x + wide, y - wide // 2), fill=r)
    return animate(gradient((60, 44, 100), (110, 60, 120)), paint)


def fun_pumpkin(w):
    """Boing, says the pumpkin, and the bats fly up."""
    # The bat with its wings down and up, as masks, in two sizes.
    bat = [Image.new("L", (7, 4)), Image.new("L", (7, 4))]
    for m, rows in zip(bat, (("#.....#", "##.#.##", ".#####.", "...#..."), ("..#.#..", ".#####.", "#######", "#..#..#"))):
        sprite(ImageDraw.Draw(m), rows, 0, 0, {"#": 255})
    big = [m.resize((21, 12), Image.NEAREST) for m in bat]
    small = [m.resize((14, 8), Image.NEAREST) for m in bat]

    def paint(im, d, i, turn):
        stars(d, i, 34)
        # the moon and a hill
        d.ellipse((38, 2, 60, 24), fill=(255, 232, 160))
        d.ellipse((-20, 50, 84, 90), fill=(46, 34, 70))
        # two jumps in a loop, one to each side
        jump = abs(math.sin(turn))
        x, y = round(5 * math.sin(turn)), 2 - round(16 * jump)
        flat = round(3 * (1 - min(1, jump * 2.5)))  # a squash on landing
        # the shadow shrinks while the pumpkin is in the air
        shade = 14 - 6 * jump
        d.ellipse((32 + x - shade, 57, 32 + x + shade, 61), fill=(30, 20, 50))
        glow = (255, 240, 140)
        # the stalk, and three ribs that make it round
        d.rectangle((30 + x, 23 + y + flat, 34 + x, 32 + y), fill=(80, 140, 70))
        for x0, x1, c in ((9, 31, (226, 104, 30)), (33, 55, (226, 104, 30)), (17, 47, (255, 134, 44))):
            d.ellipse((x0 + x - (flat if x0 < 30 else 0), 28 + y + flat * 2, x1 + x + (flat if x1 > 32 else 0), 57 + y), fill=c)
        # eyes, and a mouth that opens wide in the air
        for e in (22, 36):
            d.polygon([(e + x, 42 + y + flat), (e + 3 + x, 35 + y + flat), (e + 6 + x, 42 + y + flat)], fill=glow)
        wide = round(4 * jump)
        d.polygon([(19 + x, 45 + y), (45 + x, 45 + y), (39 + x, 50 + wide + y), (25 + x, 50 + wide + y)], fill=glow)
        # two teeth
        for e in (24, 36):
            d.rectangle((e + x, 45 + y, e + 3 + x, 47 + y), fill=(255, 134, 44))
        # one big bat and two small ones
        flap = i * 4 // FRAMES % 2
        for n, (kind, start, high) in enumerate(((big, 0, 4), (small, 34, 20), (small, 60, 10))):
            bx = (start + i * 86 // FRAMES) % 86 - 21
            m = kind[(flap + n) % 2]
            im.paste((26, 12, 40), (bx, high + round(4 * math.sin(turn * 2 + n))), m)
    return animate(gradient((60, 34, 110), (190, 80, 120)), paint)


def scene_aquarium(seed, night):
    """The reef: a turtle, a jellyfish, a shoal and a shy octopus. It glows after dark."""
    ramp = ((12, 20, 74), (18, 60, 120), (20, 90, 130)) if night else ((70, 214, 232), (30, 150, 214), (20, 96, 178))
    clown = ("..ooo....", "o.owwoo..", "oooowooko", "oooowoooo", "o.owwoo..", "..ooo....")
    tang = ("..bbbb...", "y.bbbbbb.", "yybkkbbkb", "yybbkkbbb", "y.bbbbbb.", "..bbbb...")
    angel = ("...y...", "..yy...", "y.yypyy", "yyyypyk", "y.yypyy", "..yy...", "...y...")
    ink = {"o": (255, 134, 50), "w": WHITE, "k": PLUM, "b": (60, 90, 240), "y": SUN, "p": BUBBLE}
    corals = ((4, CORAL), (18, BUBBLE), (50, (255, 170, 80)), (59, (190, 120, 250)))

    def paint(im, d, i, turn):
        beam = Image.new("L", (64, 64))
        b = ImageDraw.Draw(beam)
        for n in range(4):
            x = n * 19 - 4 + 4 * math.sin(turn + n)
            b.polygon([(x, 0), (x + 6, 0), (x + 20, 54), (x + 6, 54)], fill=16 if night else 38)
        im.paste(WHITE, (0, 0), beam)
        for n in range(9):  # a far shoal, turning together
            x = (n * 5 + (n % 3) * 3 - i * 84 // FRAMES) % 84 - 10
            y = 9 + (n * 4) % 11 + round(2 * math.sin(turn + n * .3))
            d.line((x, y, x + 2, y), fill=mix(ramp[0], WHITE, .55))
        # Jellyfish
        x, puff = 52, .5 + .5 * math.sin(turn * 2)
        y = 16 + round(3 * math.sin(turn))
        for k in range(4):
            for q in range(10):
                d.point((x - 4 + k * 3 + round(1.5 * math.sin(turn * 2 - q * .7 + k)), y + 3 + q), fill=mix((255, 190, 230), ramp[1], q / 11))
        d.pieslice((x - 6 - puff, y - 6, x + 6 + puff, y + 8), 180, 360, fill=(255, 160, 214))
        d.point((x - 2, y - 2), fill=WHITE)
        d.point((x - 3, y - 1), fill=WHITE)
        # Turtle
        x, y = i * 96 // FRAMES % 96 - 18, 30 + round(2 * math.sin(turn))
        flap = round(3 * math.sin(turn * 3))
        d.polygon([(x + 10, y + 5), (x + 5, y + 10 + flap), (x + 9, y + 11 + flap), (x + 14, y + 6)], fill=(90, 200, 120))
        d.polygon([(x + 1, y + 4), (x - 3, y + 7 - flap // 2), (x + 3, y + 6)], fill=(90, 200, 120))
        d.ellipse((x + 14, y, x + 20, y + 5), fill=(120, 220, 140))
        d.point((x + 18, y + 2), fill=PLUM)
        d.pieslice((x, y - 5, x + 16, y + 11), 180, 360, fill=(36, 130, 100))
        for q in (4, 8, 12):
            d.point((x + q, y - 1), fill=(130, 210, 130))
            d.point((x + q - 1, y + 1), fill=(130, 210, 130))
        # The regulars
        for n, (rows, speed, y) in enumerate(((clown, 1, 42), (tang, -1, 23), (angel, -1, 36), (clown, 1, 8))):
            x = (n * 31 + seed * 11 + speed * i * 80 // FRAMES) % 80 - 10
            sprite(d, rows if speed > 0 else [r[::-1] for r in rows], x, y + round(1.6 * math.sin(turn + n * 2)), ink)
        d.ellipse((-14, 54, 40, 76), fill=(240, 206, 140) if not night else (90, 84, 130))
        d.ellipse((24, 56, 80, 76), fill=(255, 222, 156) if not night else (106, 98, 146))
        for n, (x, c) in enumerate(corals):
            c = mix(c, WHITE, .25 + .2 * math.sin(turn + n)) if night else c
            if n % 2:
                for a, h in ((-3, 6), (0, 9), (3, 7)):
                    d.line((x, 58, x + a, 58 - h), fill=c, width=2)
            else:
                d.pieslice((x - 6, 49, x + 6, 63), 180, 360, fill=c)
                for q in (-3, 0, 3):
                    d.line((x + q, 51, x + q, 56), fill=mix(c, WHITE, .35))
        for x, h in ((11, 13), (26, 10), (44, 15)):
            for q in range(h):
                sx = x + round(1.7 * math.sin(turn + q / 3 + x))
                d.line((sx, 58 - q, sx + 1, 58 - q), fill=(40, 180, 130) if not night else (40, 210, 190))
        peek = round(3 * max(0, math.sin(turn)))  # the octopus peers out of its pot
        d.ellipse((29, 48 - peek, 39, 59 - peek), fill=(190, 110, 240))
        for x in (31, 35):
            d.rectangle((x, 51 - peek, x + 1, 53 - peek), fill=WHITE)
            d.point((x + 1, 52 - peek), fill=PLUM)
        d.rounded_rectangle((28, 55, 41, 63), 2, fill=(206, 100, 70))
        d.rectangle((27, 54, 42, 55), fill=(236, 130, 96))
        for n in range(9):
            x, y = 34 + (n * 19) % 28 - n % 3 * 9, (n * 11 - i * 64 // FRAMES) % 64
            d.point((x, y), fill=(220, 250, 255)) if n % 2 else d.ellipse((x, y, x + 2, y + 2), outline=(200, 244, 255))
    return animate(gradient(*ramp), paint)


# ---------- more random scenes ----------
# Two cities far away, and animations that come up by chance.
CITIES = (("MUMBAI", "Asia/Kolkata", 19.08, 72.88), ("LONDON", "Europe/London", 51.51, -0.13))


def scene_cities(places, clock24):
    """Mumbai over London: the time, the weather and a bit of each skyline, lit for the hour there."""
    # Each city has its own sky in its own half. A clear one has the colours of the hour there.
    back, d = blank()
    for n, p in enumerate(places):
        if p["sky"] == "clear":
            back.paste(sky_at(p["hour"], 32)[0].crop((0, 0, 64, 32)), (0, n * 32))
        else:
            top, low = weather_sky(p)
            for y in range(32):
                d.line((0, n * 32 + y, 63, n * 32 + y), fill=mix(top, low, y / 31))

    def paint(im, d, i, turn):
        for n, p in enumerate(places):
            # y is where this city starts: 0 or 32. lit() darkens a colour at night.
            y, night, sky = n * 32, p["night"], p["sky"]
            lit = lambda c: mix(c, (14, 14, 46), .5 if night else 0)
            glow = (255, 214, 120) if night else (110, 140, 170)
            # stars
            if night and sky in ("clear", "wind"):
                for k in range(9):
                    if (i // 5 + k) % 4:
                        d.point((k * 23 % 64, y + 1 + k * 7 % 17), fill=(220, 220, 250))
            if sky in ("cloud", "rain", "storm", "snow", "wind"):
                shade = mix(back.getpixel((0, y + 12)), WHITE, .25 if night else .55)
                for x in (-64, 0, 64):
                    cloud(d, x + i * 64 // FRAMES + 8, y + 16, .8, shade)
            if n == 0:  # the Sea Link, the sea and the Gateway of India
                d.rectangle((0, y + 28, 63, y + 31), fill=lit((40, 130, 160)))
                d.line((0, y + 27, 44, y + 27), fill=lit((214, 220, 230)))
                for x in (12, 32):
                    d.line((x, y + 20, x, y + 29), fill=lit((240, 240, 246)))
                    for k in (4, 8):
                        d.line((x, y + 20, x - k, y + 26), fill=lit((190, 200, 214)))
                        d.line((x, y + 20, x + k, y + 26), fill=lit((190, 200, 214)))
                # the Gateway: four small towers, a dome and three arches
                sand, dark = lit((232, 188, 120)), lit((120, 80, 60))
                d.rectangle((46, y + 17, 62, y + 29), fill=sand)
                for x in (46, 50, 57, 61):
                    d.rectangle((x, y + 14, x + 1, y + 17), fill=sand)
                    d.point((x, y + 13), fill=sand)
                d.ellipse((51, y + 13, 57, y + 18), fill=sand)
                d.rectangle((52, y + 21, 56, y + 29), fill=glow if night else dark)
                d.line((53, y + 20, 55, y + 20), fill=glow if night else dark)
                for x in (48, 59):
                    d.rectangle((x, y + 23, x + 1, y + 29), fill=glow if night else dark)
                d.line((46, y + 19, 62, y + 19), fill=dark)
                # waves
                for k in range(5):
                    d.line(((k * 14 + i * 14 // FRAMES) % 70 - 4, y + 30, (k * 14 + i * 14 // FRAMES) % 70 - 1, y + 30), fill=lit((130, 210, 220)))
                x = i * 60 // FRAMES - 10  # a black and yellow taxi on the bridge
                if x < 44:
                    d.rectangle((x + 1, y + 23, x + 4, y + 24), fill=SUN)
                    d.rectangle((x, y + 25, x + 6, y + 26), fill=(24, 22, 30))
                    d.point((x + 6, y + 25), fill=WHITE)
            else:  # the Eye, Westminster and a red bus
                stone, dark = lit((206, 170, 110)), lit((96, 76, 70))
                # the big wheel turns
                cx, cy, r = 11, y + 25, 5
                d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=lit((230, 236, 246)))
                for k in range(8):
                    a = TURN * (k + i / FRAMES) / 8
                    d.line((cx, cy, cx + 4 * math.cos(a), cy + 4 * math.sin(a)), fill=lit((150, 164, 190)))
                    d.point((round(cx + r * math.cos(a)), round(cy + r * math.sin(a))), fill=(BUBBLE if night else AQUA))
                d.line((cx, cy, cx - 4, y + 31), fill=lit((230, 236, 246)))
                d.line((cx, cy, cx + 4, y + 31), fill=lit((230, 236, 246)))
                # the long building with its windows, then the clock tower
                d.rectangle((24, y + 23, 54, y + 31), fill=stone)
                for x in range(25, 54, 3):
                    d.point((x, y + 22), fill=stone)
                    d.point((x, y + 25), fill=glow)
                d.rectangle((55, y + 14, 61, y + 31), fill=stone)
                d.polygon([(55, y + 13), (61, y + 13), (58, y + 8)], fill=dark)
                d.rectangle((56, y + 15, 60, y + 19), fill=(255, 250, 220))
                d.line((58, y + 17, 58, y + 15), fill=PLUM)
                d.line((58, y + 17, 59, y + 17), fill=PLUM)
                d.line((57, y + 22, 57, y + 27), fill=dark)
                d.line((59, y + 22, 59, y + 27), fill=dark)
                d.rectangle((0, y + 30, 63, y + 31), fill=lit((90, 96, 112)))
                # the bus
                x = 66 - i * 84 // FRAMES
                d.rectangle((x, y + 24, x + 10, y + 30), fill=(224, 40, 44))
                for row in (25, 28):
                    for k in range(1, 10, 2):
                        d.point((x + k, y + row), fill=(255, 236, 170))
                d.point([(x + 2, y + 31), (x + 8, y + 31)], fill=(20, 20, 30))
            if sky == "fog":
                for k in range(4):
                    x = round(5 * math.sin(turn + k))
                    d.line((x + k * 9, y + 19 + k * 3, x + 30 + k * 9, y + 19 + k * 3), fill=mix(back.getpixel((0, y + 20)), WHITE, .4))
            fall(d, i, p, (0, y, 63, y + 29))
            if sky == "storm" and i in (6, 7, 9):
                d.line([(44, y + 9), (41, y + 15), (45, y + 15), (42, y + 22)], fill=SUN)
            # The name and the day, the temperature, and the time in big digits.
            pop(d, f"{p['name']} {p['weekday']}", 2, y + 1 + n, SUN)
            text = "--" if p["temp"] is None else f"{p['temp']}{p['unit']}"
            pop(d, text, 62 - len(text) * 4 + 1, y + 1 + n, WHITE)
            digits = p["time24"] if clock24 else p["time12"]
            pop(d, digits if i % 10 < 6 else digits.replace(":", " "), 2, y + 8 + n, WHITE, 2)
            if not clock24:
                pop(d, p["half"], 3 + len(digits) * 8, y + 8 + n, WHITE)
        d.line((0, 32, 63, 32), fill=PLUM)
    return animate(back, paint)


def fun_aquarium(w):
    """The fish tank."""
    return scene_aquarium(random.randrange(100), w["night"])


def fun_astronaut(w):
    """Floating in space."""
    def paint(im, d, i, turn):
        stars(d, i, 46)
        # a big planet with craters, and a small one with a ring
        d.ellipse((38, 38, 78, 78), fill=(255, 140, 110))
        for x, y, r in ((50, 46, 3), (60, 52, 4), (47, 57, 2)):
            d.ellipse((x - r, y - r, x + r, y + r), fill=(226, 104, 90))
        d.ellipse((6, 44, 16, 54), fill=AQUA)
        d.line((1, 52, 21, 46), fill=SUN)
        # floating in a slow circle, on a rope
        x, y = 27 + round(3 * math.sin(turn)), 22 + round(3 * math.cos(turn))
        rope = [(63, 8), (54, 12 + 3 * math.sin(turn)), (46, 24 - 3 * math.sin(turn)), (x + 6, y + 6)]
        d.line(rope, fill=(200, 200, 220))
        # backpack, suit, helmet, visor and buttons
        d.rounded_rectangle((x - 8, y + 1, x + 8, y + 14), 3, fill=(170, 176, 204))
        d.rounded_rectangle((x - 6, y + 2, x + 6, y + 14), 3, fill=WHITE)
        d.ellipse((x - 8, y - 13, x + 8, y + 3), fill=WHITE)
        d.ellipse((x - 6, y - 10, x + 6, y), fill=PLUM)
        d.arc((x - 5, y - 9, x + 5, y - 1), 190, 260, fill=AQUA)
        d.rectangle((x - 3, y + 6, x + 1, y + 9), fill=AQUA)
        d.point((x + 3, y + 7), fill=CORAL)
        # one arm waves
        up = round(4 * math.sin(turn * 3))
        d.line((x - 7, y + 4, x - 13, y - 2 + up), fill=WHITE, width=3)
        d.line((x + 7, y + 5, x + 12, y + 9), fill=WHITE, width=3)
        for s in (-1, 1):
            d.line((x + s * 3, y + 14, x + s * 4 + round(s * math.sin(turn)), y + 21), fill=WHITE, width=4)
    return animate(gradient((16, 12, 50), (60, 30, 110)), paint)


def fun_ramen(w):
    """The longest noodles in town."""
    def paint(im, d, i, turn):
        go = i / FRAMES
        for x in range(-28, 72, 14):  # the lights of the street go by
            lx = x + go * 28
            d.ellipse((lx, 17, lx + 7, 26), fill=(255, 120, 90) if x // 14 % 2 else (255, 200, 90))
            d.line((lx + 3, 9, lx + 3, 17), fill=PLUM)
        for k in range(-2, 5):
            x = k * 14 + round(go * 28)
            c = (CORAL, CREAM)[k % 2]
            d.rectangle((x - 2, 0, x + 11, 8), fill=c)
            d.ellipse((x - 2, 4, x + 11, 13), fill=c)
        d.rectangle((0, 54, 63, 63), fill=(150, 84, 70))
        b = round(3 * math.sin(turn * 2))
        lift = 9 + 9 * math.sin(turn)
        side = 5 * math.sin(turn * 2)
        for n in range(6):
            points = [(35 + n * 2 + side * (36 + b - y) / 18 + 1.5 * math.sin(y / 2.5 + turn * 3), y) for y in range(round(28 - lift), 37 + b, 2)]
            if len(points) > 1:
                d.line(points, fill=((255, 226, 140), (250, 206, 110))[n % 2])
        for x in (0, 4):
            d.line((66, 14 - lift + x, 33 + side, 29 - lift + x // 2), fill=(200, 110, 70), width=2)
        d.pieslice((7, 14 + b, 57, 60), 0, 180, fill=CORAL)
        d.rectangle((7, 36 + b, 57, 38 + b), fill=(255, 130, 110))
        d.ellipse((9, 31 + b, 55, 41 + b), fill=(240, 160, 70))
        for n in range(6):
            x = 14 + n * 6 + round(2 * math.sin(turn * 2 + n))
            d.arc((x, 33 + n % 2 + b, x + 7, 39 + n % 2 + b), 180, 360, fill=(255, 226, 140))
        e = round(3 * math.sin(turn * 2 + 1))  # the toppings go for a swim
        d.ellipse((13 + e, 30 + b, 22 + e, 38 + b), fill=WHITE)
        d.ellipse((15 + e, 32 + b, 20 + e, 37 + b), fill=(255, 170, 40))
        d.ellipse((25 - e, 31 + b, 32 - e, 37 + b), fill=WHITE)
        d.arc((26 - e, 32 + b, 31 - e, 36 + b), 0, 300, fill=BUBBLE)
        for x in (23, 38):
            d.rectangle((x, 44 + b // 2, x + 2, 47 + b // 2), fill=PLUM)
        d.chord((27, 43, 37, 46 + round(3 + 3 * math.sin(turn))), 0, 180, fill=PLUM)
        for n in range(6):  # steam in big soft puffs
            q = (go * 2 + n / 6) % 1
            r = 1 + 3 * q
            x, y = 14 + n % 3 * 6 + 3 * math.sin(q * 5 + n), 28 - q * 22
            d.ellipse((x - r, y - r, x + r, y + r), fill=mix(WHITE, (110, 70, 130), q))
    return animate(gradient((70, 44, 106), (150, 84, 130)), paint)


def fun_campfire(w):
    """Two bears dancing around a proper fire."""
    def paint(im, d, i, turn):
        stars(d, i, 34)
        t = i / FRAMES * 2.2
        if t < 1:  # a shooting star
            d.line((60 - t * 60, 3 + t * 16, 70 - t * 60, 3 + t * 13), fill=CREAM)
        # pine trees and a hill
        for x, h in ((4, 26), (14, 20), (50, 22), (60, 28)):
            d.polygon([(x, 46 - h), (x - 8, 47), (x + 8, 47)], fill=(18, 58, 66))
        d.ellipse((-20, 43, 84, 90), fill=(36, 84, 70))
        # the light on the grass pulses with the fire
        beat = math.sin(turn * 2)
        glow = 22 + 7 * beat
        d.ellipse((32 - glow, 53 - glow * .4, 32 + glow, 53 + glow * .4), fill=(150, 130, 70))
        # two crossed logs
        d.line((23, 57, 41, 52), fill=(130, 74, 50), width=3)
        d.line((23, 52, 41, 57), fill=(160, 94, 60), width=3)
        # Three flames inside each other, from big and red to small and yellow. Their tips sway.
        for size, c, k in ((11, CORAL, 0), (8, (255, 160, 50), .5), (4, SUN, 1)):
            tall = size * 2.4 + 7 * math.sin(turn * 2 + k)
            tip = 8 * math.sin(turn + k)
            d.polygon([(32 - size, 53), (32 - size * .9 + tip * .2, 46 - size * .4), (32 - size * .3 + tip * .4, 46 - tall * .5), (32 + tip, 47 - tall),
                       (32 + size * .5 + tip * .4, 46 - tall * .4), (32 + size * .9 + tip * .2, 46 - size * .4), (32 + size, 53)], fill=c)
        # One brown bear and one white one, who jump in turn.
        for n, (x, c, s) in enumerate(((5, (150, 96, 60), 1), (49, (240, 240, 250), -1))):
            x += round(4 * math.sin(turn + n * math.pi))
            y = -round(8 * abs(math.sin(turn + n * math.pi / 2)))
            for side in (0, 1):  # arms in the air
                ax = x + side * 10
                d.line((ax, 43 + y, ax + (4 if side else -4), 33 + y + (6 if (i * 4 // FRAMES + side) % 2 else 0)), fill=c, width=3)
            for leg in (2, 8):
                d.line((x + leg, 53 + y, x + leg, 57 + y // 2), fill=c, width=3)
            d.ellipse((x, 38 + y, x + 10, 55 + y), fill=c)
            d.ellipse((x, 28 + y, x + 10, 39 + y), fill=c)
            for e in (-1, 8):
                d.ellipse((x + e, 26 + y, x + e + 3, 29 + y), fill=c)
            for e in (3, 7):
                d.point((x + e, 33 + y), fill=PLUM)
            d.line((x + 4, 36 + y, x + 6, 36 + y), fill=PLUM)
        # sparks rise and fade
        for n in range(9):
            t = (i / FRAMES + n / 9) % 1
            x, y = 32 + 14 * math.sin(n * 2 + t * 4), 30 - t * 28
            d.rectangle((x, y, x + (t < .5), y + (t < .5)), fill=mix(SUN, (60, 30, 80), t))
    return animate(gradient((16, 18, 56), (54, 44, 110)), paint)


def fun_invaders(w):
    """An arcade classic."""
    # The three kinds of invaders.
    foes = (("..#..#..", ".######.", "##.##.##", "########", ".#.##.#.", "#......#"), ("..####..", ".######.", "##.##.##", "########", "..#..#..", ".#.##.#."),
            ("#..##..#", "########", "#.####.#", "########", ".##..##.", "#..##..#"))

    def paint(im, d, i, turn):
        stars(d, i, 46)
        side = round(5 * math.sin(turn))
        # at picture 12 a shot hits the one in the middle
        hit = 12 <= i < 18
        for r in range(3):
            for c in range(5):
                x, y = 5 + c * 11 + side, 5 + r * 10 + (i // 5 % 2)
                if r == 2 and c == 2 and i >= 12:
                    # it bursts, and leaves a gap
                    if hit:
                        for a in range(6):
                            q = i - 11
                            d.point((x + 4 + q * math.cos(a), y + 3 + q * math.sin(a)), fill=SUN)
                    continue
                sprite(d, foes[r], x, y, {"#": (BUBBLE, AQUA, MINT)[r]})
        # our ship
        ship = 31 + round(12 * math.sin(turn - 1.6))
        d.polygon([(ship, 50), (ship - 5, 57), (ship + 5, 57)], fill=CORAL)
        d.rectangle((ship - 6, 57, ship + 6, 59), fill=CREAM)
        if i < 12:
            d.line((33, 50 - i * 2.4, 33, 46 - i * 2.4), fill=SUN)
        # shots from above
        for n in range(3):
            y = (n * 23 + i * 64 // FRAMES) % 64
            if y > 34:
                d.line((12 + n * 19, y, 12 + n * 19, y + 2), fill=BUBBLE)
        # a row of shelters
        for x in (8, 28, 48):
            d.rounded_rectangle((x, 62, x + 8, 63), 1, fill=MINT)
    return animate(gradient((20, 10, 50), (50, 20, 90)), paint)


def fun_dino_skate(w):
    """A dinosaur on a skateboard."""
    # g is green, w is the belly, k is the eye.
    dino = (".........ggggg..", ".........gkgggg.", ".........gggggg.", ".........ggggg..", ".........gggww..", "g.......ggggg...", "gg....gggggggg..",
            "ggg..ggggggg.g..", ".gggggggwwgg....", "..ggggggwwg.....", "...ggggggg......", "....ggg.ggg.....", "....gg...gg.....")

    def paint(im, d, i, turn):
        d.ellipse((42, 5, 58, 21), fill=(255, 240, 160))
        # Houses pass by. The row is drawn three times, so there is never a gap.
        for x in (-64, 0, 64):
            for k, h in ((2, 20), (15, 14), (29, 24), (45, 16)):
                bx = x + k - i * 64 // FRAMES + 64
                d.rectangle((bx, 48 - h, bx + 11, 48), fill=(240, 120, 150))
                for wy in range(51 - h, 46, 4):
                    d.point((bx + 3, wy), fill=CREAM)
                    d.point((bx + 7, wy), fill=CREAM)
        d.rectangle((0, 48, 63, 63), fill=(110, 90, 170))
        # marks on the road
        for x in range(-16, 80, 16):
            d.line((x - i * 64 // FRAMES % 16, 58, x + 7 - i * 64 // FRAMES % 16, 58), fill=CREAM)
        # t runs from 0 to 1 during the jump, which is timed so that the cone passes underneath
        t = (i - 6) / 16
        hop = round(17 * math.sin(math.pi * t)) if 0 < t < 1 else 0
        x = 72 - i * 128 // FRAMES
        d.polygon([(x, 41), (x - 4, 53), (x + 4, 53)], fill=(255, 140, 50))
        d.line((x - 2, 47, x + 2, 47), fill=WHITE)
        y = 34 - hop
        sprite(d, dino, 20, y, {"g": (70, 200, 120), "w": (200, 250, 190), "k": PLUM})
        # a cap, worn backwards
        d.rectangle((29, y - 2, 34, y - 1), fill=CORAL)
        d.rectangle((33, y - 1, 36, y - 1), fill=CORAL)
        # the board turns around once in the air
        board = Image.new("RGBA", (24, 24))
        b = ImageDraw.Draw(board)
        b.rounded_rectangle((2, 10, 21, 12), 1, fill=(*SUN, 255))
        for wx in (5, 17):
            b.rectangle((wx, 13, wx + 1, 14), fill=(*PLUM, 255))
        if hop:
            board = board.rotate(-360 * t, Image.NEAREST)
        im.paste(board, (16, y + 3 + (3 if hop else 0)), board)
    return animate(gradient((255, 150, 130), (255, 210, 150)), paint)


def fun_karts(w):
    """A kart race."""
    # one kart and its driver
    def kart(d, x, y, c, face):
        d.rounded_rectangle((x, y + 5, x + 17, y + 10), 2, fill=c)
        d.rectangle((x + 13, y + 4, x + 17, y + 6), fill=mix(c, WHITE, .5))
        d.ellipse((x + 5, y - 2, x + 11, y + 4), fill=face)
        d.pieslice((x + 4, y - 4, x + 12, y + 4), 180, 360, fill=mix(c, WHITE, .3))
        d.point((x + 9, y + 1), fill=PLUM)
        for wx in (x + 1, x + 12):
            d.ellipse((wx, y + 7, wx + 5, y + 12), fill=PLUM)
            d.point((wx + 2, y + 9), fill=WHITE)

    def paint(im, d, i, turn):
        for x in (-60, 0, 60):
            cloud(d, x - i * 2 + 66, 8, .9, WHITE)
        # hills
        for x in (-30, 0, 30, 60, 90):
            d.ellipse((x - i, 18, x - i + 32, 50), fill=(120, 220, 140))
        # the road, with red and white kerbs on both sides
        d.rectangle((0, 32, 63, 63), fill=(120, 116, 150))
        for x in range(-12, 76, 6):
            c = (CORAL, WHITE)[(x // 6) % 2]
            sx = x - i * 24 // FRAMES % 12
            d.rectangle((sx, 31, sx + 5, 33), fill=c)
            d.rectangle((sx, 61, sx + 5, 63), fill=c)
        for x in range(-20, 84, 20):
            d.rectangle((x - i * 60 // FRAMES % 20, 47, x + 9 - i * 60 // FRAMES % 20, 48), fill=CREAM)
        # the kart in front
        kart(d, 34 + round(9 * math.sin(turn)), 34 + i % 2, AQUA, (255, 206, 160))
        # a banana peel on the road, and the kart that slips on it
        bx = 84 - i * 100 // FRAMES
        sprite(d, ("..y.", ".yy.", "yy.y", "y..y"), bx, 54, {"y": SUN})
        spin = 20 <= i < 27
        kart(d, 9 + round(8 * math.cos(turn)), 48 + (0 if not spin else -2 - i % 2), CORAL, (150, 220, 130))
        if spin:
            for a in range(3):
                d.point((18 + 6 * math.cos(i + a * 2), 42 + 2 * math.sin(i + a * 2)), fill=SUN)
        # exhaust
        for n in range(4):
            q = (i / 10 + n / 4) % 1
            d.point((8 + round(8 * math.cos(turn)) - q * 8, 58 - q * 3), fill=WHITE)
    return animate(gradient((92, 200, 255), (200, 242, 255)), paint)


def fun_blocks(w):
    """The long block falls into the gap, and the rows are gone."""
    # How high each of the eight columns is. One of them is empty, and the long block fits there.
    skyline = (3, 5, 4, 6, 6, 0, 5, 3)
    piece = ((0, 0), (0, 1), (0, 2), (0, 3), (0, 4), (0, 5))

    # one square, lighter at the top and left, darker below
    def block(d, x, y, c):
        d.rectangle((x, y, x + 5, y + 5), fill=c)
        d.line((x, y, x + 5, y), fill=mix(c, WHITE, .5))
        d.line((x, y, x, y + 5), fill=mix(c, WHITE, .5))
        d.line((x, y + 5, x + 5, y + 5), fill=mix(c, PLUM, .4))

    def paint(im, d, i, turn):
        d.rectangle((6, 0, 57, 63), fill=(30, 20, 60))
        d.rectangle((7, 0, 56, 62), fill=(44, 30, 84))
        # It falls in whole steps, faster and faster, and lands at picture 17.
        fallen = min(1, i / 17)
        drop = -36 + round(62 * fallen ** 1.5 / 6) * 6
        # The three full rows flash, then disappear, and what is above them drops down.
        flash = 18 <= i < 24
        gone = i >= 24
        for c, h in enumerate(skyline):
            for r in range(h):
                full = r < 3
                if gone and full:
                    continue
                y = 56 - r * 6 + (18 if gone else 0)
                colour = POP[(c * 2 + r * 3) % 5]
                block(d, 8 + c * 6, y, mix(colour, WHITE, .5 + .5 * math.sin((i - 18) / 6 * math.pi)) if flash and full else colour)
        # the long block
        for _, r in piece[:4]:
            if gone and r < 3:
                continue
            y = 56 - r * 6 + (18 if gone else 0) if i >= 17 else drop + 18 - r * 6 + 12
            block(d, 38, y, mix(AQUA, WHITE, .6) if flash and r < 3 else AQUA)
        if i >= 18:
            y = 24 - (i - 18)
            pop_centre(d, "NICE!", y, SUN, 2)
    return animate(gradient((110, 80, 210), (240, 110, 170)), paint)


def fun_car_chase(w):
    """The police are right behind."""
    # One car. The police car has a white door, and lights that take turns.
    def car(d, x, y, c, cop=False, i=0):
        d.rounded_rectangle((x + 4, y - 4, x + 14, y + 2), 2, fill=PLUM)
        d.rectangle((x + 6, y - 3, x + 8, y), fill=AQUA)
        d.rectangle((x + 10, y - 3, x + 12, y), fill=AQUA)
        d.rounded_rectangle((x, y, x + 20, y + 5), 1, fill=c)
        if cop:
            d.rectangle((x + 7, y, x + 13, y + 5), fill=WHITE)
            d.rectangle((x + 8, y - 5, x + 9, y - 5), fill=CORAL if i // 5 % 2 else (90, 40, 50))
            d.rectangle((x + 10, y - 5, x + 11, y - 5), fill=(60, 60, 110) if i // 5 % 2 else (90, 150, 255))
        d.point((x + 20, y + 2), fill=SUN)
        for wx in (x + 2, x + 14):
            d.ellipse((wx, y + 3, wx + 4, y + 7), fill=(20, 12, 34))

    def paint(im, d, i, turn):
        # a low sun, and the city passing by
        d.ellipse((36, 12, 58, 34), fill=(255, 224, 130))
        for x in (-64, 0, 64):
            for k, h in ((0, 18), (11, 26), (23, 14), (34, 22), (48, 17)):
                bx = x + k - i * 64 // FRAMES + 64
                d.rectangle((bx, 43 - h, bx + 9, 43), fill=(130, 50, 140))
                for wy in range(46 - h, 42, 4):
                    d.point((bx + 2 + wy % 3, wy), fill=SUN)
        # palm trees
        for x in (-32, 0, 32, 64, 96):
            px = x - i * 64 // FRAMES
            d.line((px + 10, 46, px + 12, 28), fill=(40, 18, 62), width=2)
            for a in (-2.8, -2.1, -1, -.3, .3, 3.4):
                d.line((px + 12, 28, px + 12 + 8 * math.cos(a), 29 + 5 * math.sin(a)), fill=(30, 110, 100))
        d.rectangle((0, 45, 63, 63), fill=(66, 46, 96))
        for x in range(-16, 80, 16):
            d.rectangle((x - i * 128 // FRAMES % 16, 56, x + 7 - i * 128 // FRAMES % 16, 57), fill=SUN)
        # the distance between the cars changes a little
        gap = round(4 * math.sin(turn))
        car(d, 38 + gap, 46 + i % 2, BUBBLE)
        car(d, 6 - gap, 51 - i % 2, (40, 40, 80), True, i)
        for n in range(4):  # loose notes from the getaway car
            q = (i / 15 + n / 4) % 1
            d.rectangle((36 + gap - q * 34, 42 - 8 * math.sin(q * 3) + n, 38 + gap - q * 34, 43 - 8 * math.sin(q * 3) + n), fill=MINT)
    return animate(gradient((90, 40, 150), (255, 90, 140), (255, 180, 100)), paint)


def fun_airdrop(w):
    """Parachutes come down over the hills."""
    def paint(im, d, i, turn):
        d.ellipse((6, 8, 24, 26), fill=(255, 220, 150))
        # the plane
        px = 78 - i * 110 // FRAMES
        dark = (56, 44, 50)
        d.rounded_rectangle((px, 6, px + 22, 11), 2, fill=dark)
        d.polygon([(px + 18, 7), (px + 23, 1), (px + 23, 8)], fill=dark)
        d.polygon([(px + 7, 9), (px + 13, 9), (px + 17, 15), (px + 12, 15)], fill=mix(dark, WHITE, .15))
        # Three parachutes, a third of a loop apart. The one in the middle carries a crate.
        for n, (x, at, c) in enumerate(((13, 2, MINT), (31, 12, SUN), (50, 22, CORAL))):
            t = ((i - at) % FRAMES) / FRAMES
            y = 10 + t * 42
            sx = x + 3 * math.sin(turn * 2 + n)
            d.pieslice((sx - 7, y - 8, sx + 7, y + 6), 180, 360, fill=c)
            d.pieslice((sx - 3, y - 8, sx + 3, y + 6), 180, 360, fill=mix(c, WHITE, .5))
            for q in (-6, 6):
                d.line((sx + q, y - 1, sx, y + 6), fill=dark)
            if n == 1:
                d.rectangle((sx - 3, y + 6, sx + 3, y + 11), fill=(150, 100, 60))
                d.line((sx, y + 6, sx, y + 11), fill=CREAM)
            else:
                d.rectangle((sx - 1, y + 5, sx + 1, y + 7), fill=dark)
                d.rectangle((sx - 1, y + 8, sx + 1, y + 11), fill=(90, 100, 70))
        # two rows of hills
        d.polygon([(0, 50), (14, 44), (30, 51), (46, 45), (63, 51), (63, 63), (0, 63)], fill=(210, 140, 90))
        d.polygon([(0, 56), (20, 52), (40, 57), (63, 53), (63, 63), (0, 63)], fill=(170, 100, 74))
        for x in (6, 56):  # a camp waiting for supplies
            d.polygon([(x - 6, 59), (x, 52), (x + 6, 59)], fill=(96, 108, 70))
            d.line((x, 54, x, 59), fill=dark)
        # pink smoke marks the spot
        for k in range(12):
            d.point((31 + round(2 * math.sin(turn + k * .4) * k / 6), 58 - k), fill=mix(BUBBLE, (210, 140, 90), k / 14))
    return animate(gradient((255, 150, 110), (255, 214, 150)), paint)


def fun_penguins(w):
    """Penguins on the ice, under the northern lights."""
    # one penguin, with its wings up or down
    def penguin(d, x, y, flap, scarf):
        d.ellipse((x, y, x + 10, y + 15), fill=(40, 44, 84))
        d.ellipse((x + 2, y + 4, x + 8, y + 15), fill=WHITE)
        d.point((x + 3, y + 3), fill=WHITE)
        d.point((x + 7, y + 3), fill=WHITE)
        d.rectangle((x + 4, y + 4, x + 6, y + 5), fill=(255, 160, 40))
        d.rectangle((x + 1, y + 6, x + 9, y + 7), fill=scarf)
        for s, bx in ((-1, x), (1, x + 10)):
            d.line((bx, y + 7, bx + s * 3, y + 11 - flap * 5), fill=(40, 44, 84), width=2)
        d.line((x + 2, y + 16, x + 4, y + 16), fill=(255, 160, 40))
        d.line((x + 6, y + 16, x + 8, y + 16), fill=(255, 160, 40))

    def paint(im, d, i, turn):
        for k in range(3):  # northern lights
            for x in range(64):
                y = 8 + k * 5 + 4 * math.sin(x / 9 + turn + k * 2)
                d.line((x, y, x, y + 5), fill=mix((90, 240, 190), (60, 50, 140), .45 + .18 * k))
        stars(d, i, 30)
        # mountains, and a frozen lake
        d.polygon([(0, 40), (12, 30), (24, 41), (44, 29), (63, 40), (63, 50), (0, 50)], fill=(150, 200, 240))
        d.rectangle((0, 42, 63, 63), fill=(226, 242, 255))
        d.ellipse((6, 50, 58, 62), fill=(170, 214, 246))
        # they hop one after the other
        for n, x in enumerate((9, 27, 45)):
            hop = abs(math.sin(turn * 2 + n * 1.05))
            penguin(d, x, 38 - round(hop * 5), hop > .5, POP[n])
            d.line((x + 2, 57, x + 8, 57), fill=(140, 184, 224))
    return animate(gradient((24, 22, 80), (90, 80, 170)), paint)


def fun_sushi(w):
    """Sushi on a belt."""
    def paint(im, d, i, turn):
        # a striped awning
        for k in range(8):
            d.rectangle((k * 8, 0, k * 8 + 7, 5 + k % 2 * 3), fill=(CORAL, CREAM)[k % 2])
        # two paper lanterns
        for x in (12, 50):
            y = 13 + round(math.sin(turn + x) * .7)
            d.line((x, 5, x, y), fill=PLUM)
            d.ellipse((x - 5, y, x + 5, y + 9), fill=CORAL)
            d.line((x - 4, y + 4, x + 4, y + 4), fill=(255, 150, 130))
        # the cook is a cat with a red headband
        cat = CREAM
        d.ellipse((22, 14, 41, 32), fill=cat)
        d.polygon([(22, 21), (23, 11), (30, 16)], fill=cat)
        d.polygon([(41, 21), (40, 11), (33, 16)], fill=cat)
        d.rectangle((22, 17, 41, 19), fill=CORAL)
        for x in (27, 35):
            d.arc((x, 21, x + 3, 25), 180, 360, fill=PLUM)
        d.point((32, 25), fill=BUBBLE)
        d.arc((29, 24, 32, 28), 0, 180, fill=PLUM)
        d.arc((32, 24, 35, 28), 0, 180, fill=PLUM)
        d.line((41, 30, 45, 24 + round(3 * math.sin(turn * 2))), fill=cat, width=4)  # come in!
        d.rectangle((18, 31, 45, 40), fill=(70, 100, 190))
        # the counter and the belt
        d.rectangle((0, 38, 63, 41), fill=(210, 150, 100))
        d.rectangle((0, 42, 63, 57), fill=(120, 74, 84))
        for x in range(-8, 72, 8):
            d.line((x + i * 64 // FRAMES % 8, 55, x + i * 64 // FRAMES % 8, 57), fill=(90, 50, 66))
        # Plates go by. A hundred steps for five plates 20 apart, so the loop has no jump.
        for n in range(5):
            x = (n * 20 + i * 100 // FRAMES) % 100 - 18
            d.ellipse((x, 50, x + 15, 54), fill=(WHITE, AQUA, SUN)[n % 3])
            if n % 3 == 2:
                d.ellipse((x + 3, 43, x + 11, 51), fill=(30, 60, 60))
                d.ellipse((x + 4, 44, x + 10, 50), fill=WHITE)
                d.rectangle((x + 6, 46, x + 8, 48), fill=(CORAL, MINT)[n % 2])
            else:
                d.rounded_rectangle((x + 2, 47, x + 12, 51), 1, fill=WHITE)
                d.rounded_rectangle((x + 1, 44, x + 13, 48), 2, fill=((255, 140, 100), (255, 90, 110), SUN)[n % 3])
                for q in (4, 8):
                    d.line((x + q, 44, x + q + 1, 47), fill=(255, 210, 180))
        d.rectangle((0, 58, 63, 63), fill=(90, 54, 70))
    return animate(blank((255, 206, 140))[0], paint)


def fun_balloons(w):
    """Hot air balloons."""
    def paint(im, d, i, turn):
        d.ellipse((24, 22, 48, 46), fill=(255, 244, 190))
        for x in (-60, 0, 60):
            cloud(d, x + i * 2 + 4, 10, .8, (255, 226, 214))
            cloud(d, x + i * 2 + 34, 30, 1, (255, 236, 226))
        d.polygon([(0, 50), (16, 40), (30, 50), (48, 38), (63, 48), (63, 63), (0, 63)], fill=(190, 120, 170))
        d.polygon([(0, 58), (20, 50), (42, 58), (63, 52), (63, 63), (0, 63)], fill=(120, 80, 150))
        for n, (x, y, r, a, b) in enumerate(((47, 14, 7, AQUA, WHITE), (9, 26, 6, SUN, BUBBLE), (27, 21, 13, CORAL, SUN))):
            y += round(3 * math.sin(turn + n * 2))
            x += round(1.5 * math.cos(turn + n))
            d.ellipse((x - r, y - r, x + r, y + r), fill=a)
            d.ellipse((x - r * .55, y - r, x + r * .55, y + r), fill=b)
            d.ellipse((x - r * .2, y - r, x + r * .2, y + r), fill=a)
            d.polygon([(x - r * .75, y + r * .65), (x + r * .75, y + r * .65), (x + r * .25, y + r * 1.4), (x - r * .25, y + r * 1.4)], fill=a)
            low = y + r * 1.4
            d.rectangle((x - r * .25, low + 2, x + r * .25, low + 2 + r * .4), fill=(140, 84, 60))
            if i % 10 < 4:
                d.point((x, low + 1), fill=SUN)
    return animate(gradient((130, 170, 250), (255, 190, 190), (255, 224, 170)), paint)


def fun_toaster(w):
    """Breakfast jumps out of the toaster."""
    # one slice of toast, with a face
    def toast(d, x, y, happy):
        d.rounded_rectangle((x, y, x + 13, y + 14), 3, fill=(200, 124, 60))
        d.rounded_rectangle((x + 1, y + 1, x + 12, y + 13), 3, fill=(255, 212, 140))
        for e in (4, 9):
            d.rectangle((x + e, y + 5, x + e, y + 6), fill=PLUM)
        d.arc((x + 4, y + 5, x + 9, y + 10), 10, 170, fill=PLUM) if happy else d.ellipse((x + 6, y + 8, x + 7, y + 10), fill=PLUM)
        d.point((x + 3, y + 8), fill=(255, 150, 130))
        d.point((x + 10, y + 8), fill=(255, 150, 130))

    def paint(im, d, i, turn):
        # kitchen tiles and a counter
        for y in range(0, 64, 8):
            for x in range((y // 8 % 2) * 8, 64, 16):
                d.rectangle((x, y, x + 7, y + 7), fill=(150, 226, 224))
        d.rectangle((0, 52, 63, 63), fill=CREAM)
        d.line((0, 52, 63, 52), fill=(220, 200, 170))
        # t runs from 0 to 1 while the toast is in the air
        t = (i - 8) / 20
        jump = 17 * math.sin(math.pi * t) if 0 < t < 1 else 0
        toast(d, 17, round(29 - jump), jump > 5)
        toast(d, 33, round(29 - jump * .82), jump > 5)
        # the toaster trembles before it pops
        shake = round(math.sin(i * 2)) if i < 8 else 0
        d.rounded_rectangle((11 + shake, 32, 52 + shake, 55), 5, fill=CORAL)
        d.rectangle((15 + shake, 32, 48 + shake, 34), fill=PLUM)
        d.rounded_rectangle((15 + shake, 38, 48 + shake, 50), 3, fill=(255, 126, 108))
        for x in (24, 37):
            d.rectangle((x + shake, 42, x + 1 + shake, 44), fill=PLUM)
        d.arc((28 + shake, 42, 34 + shake, 47), 0, 180, fill=PLUM)
        # the lever goes up together with the toast
        lever = 46 if i < 8 else 38
        d.rectangle((53 + shake, lever, 56 + shake, lever + 2), fill=PLUM)
        for x in (15, 45):
            d.rectangle((x, 55, x + 3, 57), fill=PLUM)
        if 0 < t < .4:
            pop_centre(d, "POP!", 0, SUN, 2, CORAL)
    return animate(blank((120, 210, 214))[0], paint)


def fun_lava_lamp(w):
    """Blobs that melt together. The nearer a pixel is to the blobs, the hotter its colour."""
    def paint(im, d, i, turn):
        glow = Image.new("L", (64, 64))
        for r in range(30, 8, -4):
            ImageDraw.Draw(glow).ellipse((32 - r, 28 - r, 32 + r, 28 + r), fill=120 - r * 3)
        im.paste((255, 120, 160), (0, 0), glow)
        field = [(32 + 5 * math.sin(n * 2.3 + turn), 27 + 17 * math.sin(turn * (1 if n % 2 else -1) + n * 1.5), 3.2 + n % 3 * 1.3) for n in range(6)]
        for y in range(6, 49):
            half = 6 + (y - 6) * .17
            # What is the same for the whole row is worked out once.
            row = [(a, r * r, (y - b) ** 2 + .5) for a, b, r in field]
            ends, wax = 3 / (49.5 - y) + 3 / (y - 4), mix((110, 40, 150), (220, 60, 140), y / 50)
            for x in range(round(32 - half), round(32 + half) + 1):
                v = ends
                for a, rr, up in row:
                    v += rr / ((x - a) ** 2 + up)
                d.point((x, y), fill=(255, 236, 120) if v > 2.6 else (255, 150, 70) if v > 1.35 else wax)
        d.polygon([(27, 1), (37, 1), (39, 6), (25, 6)], fill=(210, 214, 230))
        d.polygon([(18, 49), (46, 49), (40, 55), (24, 55)], fill=(210, 214, 230))
        d.polygon([(25, 55), (39, 55), (46, 62), (18, 62)], fill=(160, 166, 196))
        d.line((22, 50, 27, 54), fill=WHITE)
    return animate(blank((52, 24, 84))[0], paint)


def fun_frog(w):
    """From pad to pad to pad."""
    def paint(im, d, i, turn):
        d.ellipse((42, 5, 56, 19), fill=(255, 240, 180))
        stars(d, i, 26)
        # How far the world has moved. The frog itself stays in the middle.
        go = i / FRAMES * 64
        # cattails
        for x in (0, 64):
            for off, h in ((8, 24), (14, 17), (44, 21)):
                rx = x + off - go
                d.line((rx, 42, rx, 42 - h), fill=(50, 150, 100), width=2)
                d.rectangle((rx - 1, 42 - h, rx + 2, 49 - h), fill=(170, 104, 70))
        # water with ripples
        d.rectangle((0, 38, 63, 63), fill=(30, 90, 130))
        for n in range(7):
            x = (n * 19 - go * 2) % 76 - 10
            d.line((x, 40 + n * 3, x + 9, 40 + n * 3), fill=(90, 160, 200))
        t = i / FRAMES * 2 % 1  # two leaps in a loop
        # lily pads, one for each landing
        for x in range(-32, 128, 32):
            px = x + 28 - go
            d.ellipse((px - 14, 50, px + 14, 59), fill=(60, 180, 110))
            d.polygon([(px, 54), (px + 13, 49), (px + 14, 55)], fill=(30, 90, 130))
            d.ellipse((px - 9, 50, px - 6, 53), fill=BUBBLE)
        # it is highest and longest halfway through a leap
        high = math.sin(math.pi * t)
        y, long = -round(20 * high), round(6 * high)
        green, dark = (120, 220, 100), (80, 180, 80)
        air = high > .35
        if air:  # legs stretched out behind
            d.line([(18, 48 + y), (9, 52 + y), (3, 58 + y)], fill=dark, width=4)
            d.line([(37, 46 + y), (44, 43 + y), (49, 45 + y)], fill=dark, width=3)
        # body, belly and eyes
        d.ellipse((15 - long // 2, 36 + y + long // 3, 40 + long // 2, 54 + y - long // 3), fill=green)
        d.ellipse((20, 43 + y, 36, 54 + y - long // 3), fill=(220, 250, 170))
        for x in (17, 31):
            d.ellipse((x, 30 + y, x + 8, 38 + y), fill=green)
            d.ellipse((x + 1, 31 + y, x + 6, 36 + y), fill=WHITE)
            d.rectangle((x + 4, 32 + y, x + 5, 34 + y), fill=PLUM)
        if air:
            d.chord((23, 37 + y, 34, 46 + y), 0, 180, fill=(200, 70, 90))
        else:
            d.arc((20, 34 + y, 36, 44 + y), 15, 165, fill=PLUM)
            d.ellipse((11, 48, 21, 54), fill=dark)
            d.ellipse((34, 48, 44, 54), fill=dark)
        # a fly that should be careful
        fx, fy = 54 + 5 * math.sin(turn * 2), 26 + 7 * math.cos(turn)
        d.line((fx - 3, fy, fx + 2, fy), fill=CORAL)
        d.rectangle((fx - 1, fy - (3 if i // 2 % 2 else -1), fx, fy + (0 if i // 2 % 2 else 3)), fill=WHITE)
    return animate(gradient((30, 30, 90), (80, 80, 160)), paint)


def fun_train(w):
    """A train through the mountains."""
    def paint(im, d, i, turn):
        d.ellipse((8, 6, 22, 20), fill=(255, 236, 160))
        # mountains, some with snow
        for x in (-60, 0, 60):
            m = x - i * 2 + 60
            d.polygon([(m - 6, 44), (m + 12, 16), (m + 30, 44)], fill=(120, 130, 200))
            d.polygon([(m + 7, 24), (m + 12, 16), (m + 17, 24)], fill=WHITE)
            d.polygon([(m + 20, 44), (m + 36, 24), (m + 56, 44)], fill=(150, 160, 220))
        d.rectangle((0, 42, 63, 63), fill=(104, 200, 120))
        # trees and sleepers are near, so they go by faster
        for n in range(8):
            x = (n * 11 - i * 128 // FRAMES) % 88 - 10
            d.polygon([(x, 38), (x - 4, 47), (x + 4, 47)], fill=(40, 140, 100))
        for x in range(-8, 72, 8):
            d.rectangle((x - i * 128 // FRAMES % 8, 57, x + 3 - i * 128 // FRAMES % 8, 58), fill=(140, 90, 70))
        d.line((0, 56, 63, 56), fill=(90, 80, 110))
        # two carriages and an engine rattle along
        y = 44 + (i // 2) % 2
        for n, c in enumerate((AQUA, SUN)):
            x = 2 + n * 17
            d.rounded_rectangle((x, y, x + 15, y + 9), 2, fill=c)
            for q in (3, 9):
                d.rectangle((x + q, y + 2, x + q + 3, y + 5), fill=PLUM)
                d.point((x + q + 1, y + 3), fill=(255, 206, 160))
        d.rectangle((36, y - 5, 45, y + 9), fill=CORAL)
        d.rectangle((38, y - 3, 43, y + 1), fill=(180, 236, 255))
        d.rounded_rectangle((45, y + 1, 59, y + 9), 3, fill=CORAL)
        d.rectangle((52, y - 4, 55, y + 1), fill=PLUM)
        d.point((59, y + 4), fill=SUN)
        # wheels
        for x in (4, 12, 21, 29, 38, 47, 54):
            d.ellipse((x, 52, x + 4, 56), fill=PLUM)
            d.point((x + 2 + (i // 2 % 2), 54), fill=WHITE)
        # steam
        for n in range(6):
            q = (i / FRAMES * 2 + n / 6) % 1
            r = 2 + q * 4
            sx, sy = 53 - q * 46, 38 - 12 * q + math.sin(q * 6)
            d.ellipse((sx - r, sy - r, sx + r, sy + r), fill=mix(WHITE, (190, 220, 246), q))
    return animate(gradient((100, 190, 250), (206, 240, 255)), paint)


def fun_dragon(w):
    """Out for a flight over the kingdom, with a burst of fire on the way."""
    def paint(im, d, i, turn):
        go = i / FRAMES * 64
        for x in (0, 64):
            cloud(d, x + 6 - go, 10, 1, CREAM)
            cloud(d, x + 40 - go, 22, .8, (255, 220, 235))
        # A castle far away and trees near by. Each has its own layer, which comes round again.
        far, near = Image.new("RGBA", (64, 64)), Image.new("RGBA", (64, 64))
        f, n = ImageDraw.Draw(far), ImageDraw.Draw(near)
        f.rectangle((34, 38, 56, 63), fill=(150, 130, 190))
        for x, top in ((32, 32), (42, 26), (53, 32)):
            f.rectangle((x, top, x + 6, 63), fill=(170, 150, 210))
            f.polygon([(x - 1, top), (x + 3, top - 8), (x + 7, top)], fill=CORAL)
            f.rectangle((x + 2, top + 5, x + 4, top + 8), fill=SUN)
        for x in (4, 14, 24, 60):
            n.polygon([(x, 44), (x - 6, 60), (x + 6, 60)], fill=(40, 120, 110))
        n.rectangle((0, 58, 63, 63), fill=(60, 150, 120))
        roll(im, far, go)
        roll(im, near, go)
        # From back to front: far wing, tail, body, legs, neck, head and near wing.
        g, belly = (110, 210, 130), (250, 240, 170)
        y = 32 + round(5 * math.sin(turn))
        beat = math.sin(turn * 2 + .8)
        # one wing, which beats up and down
        wing = lambda x, c: d.polygon([(x, y - 2), (x - 10, y - 2 - 20 * beat), (x - 16, y - 15 * beat), (x - 13, y - 5 * beat), (x - 11, y + 1)], fill=c)
        wing(27, (220, 110, 70))
        d.line([(12, y + 2), (6, y + 3 * math.sin(turn * 2)), (1, y + 6 * math.sin(turn * 2 + 1))], fill=g, width=3)
        d.ellipse((9, y - 5, 31, y + 8), fill=g)
        d.ellipse((14, y + 1, 29, y + 8), fill=belly)
        for x in (15, 24):
            d.line((x, y + 7, x - 3, y + 10), fill=g, width=2)
        d.line((28, y, 35, y - 6), fill=g, width=6)
        d.ellipse((30, y - 14, 43, y - 3), fill=g)
        d.ellipse((37, y - 10, 47, y - 3), fill=g)
        for x in (31, 35):
            d.polygon([(x, y - 12), (x - 2, y - 18), (x + 3, y - 13)], fill=SUN)
        d.rectangle((38, y - 12, 40, y - 9), fill=WHITE)
        d.point((40, y - 10), fill=PLUM)
        d.point((45, y - 8), fill=PLUM)
        wing(24, (255, 150, 90))
        # it breathes fire for half of the loop
        if 9 <= i < 24:
            size = math.sin((i - 8) / 16 * math.pi)
            for n in range(8):
                q = (i / 6 + n / 8) % 1
                r = (1 + q * 6) * size
                fx, fy = 48 + q * 12, y - 5 + math.sin(n * 2 + i) * q * 3
                d.ellipse((fx - r, fy - r, fx + r, fy + r), fill=(SUN, (255, 160, 60), CORAL)[n % 3])
    return animate(gradient((140, 110, 230), (255, 170, 190)), paint)


# ---------- for the Barcelona fans ----------
# The club's colours are stripes of BLAU (blue) and GRANA (dark red).
BLAU, GRANA, GOLD = (20, 70, 180), (180, 20, 70), (255, 200, 40)


def stripes(d, x0, y0, x1, y1, wide=2, first=0):
    """Upright stripes in the club's colours."""
    for k, x in enumerate(range(x0, x1 + 1, wide)):
        d.rectangle((x, y0, min(x1, x + wide - 1), y1), fill=(BLAU, GRANA)[(k + first) % 2])


def fun_barca_goal(w):
    """A shot, the net, and a crowd that goes wild."""
    def paint(im, d, i, turn):
        rnd = random.Random(4)
        goal = i >= 13
        for y in range(6, 27, 3):  # the crowd, which jumps when it goes in
            for x in range(0, 64, 3):
                hop = (i // 2 + x + y) % 2 if goal else 0
                d.rectangle((x, y - hop, x + 1, y + 1 - hop), fill=mix(rnd.choice((BLAU, GRANA, GOLD, (240, 190, 150))), (10, 10, 40), .25))
        for x in (5, 57):
            d.rectangle((x - 3, 0, x + 3, 3), fill=(255, 255, 220))
        d.rectangle((0, 27, 63, 31), fill=PLUM)
        for k in range(5):
            d.rectangle((k * 16 - i * 16 // FRAMES, 28, k * 16 + 7 - i * 16 // FRAMES, 30), fill=GOLD)
        for k in range(6):
            d.rectangle((0, 32 + k * 6, 63, 37 + k * 6), fill=((60, 170, 90), (74, 190, 102))[k % 2])
        bulge = max(0, 3 - abs(i - 15)) if goal else 0
        for x in range(33, 62, 4):  # net
            d.line((x, 17, x + (bulge if x > 48 else 0), 41), fill=(200, 210, 230))
        for y in range(20, 42, 4):
            d.line((32, y, 61, y), fill=(200, 210, 230))
        for box in ((31, 15, 62, 16), (31, 15, 32, 42), (61, 15, 62, 42)):
            d.rectangle(box, fill=WHITE)
        # Keeper dives the right way, a moment too late
        t = max(0, min(1, (i - 8) / 7))
        kx, ky = 43 + 6 * t, 33 - 4 * math.sin(math.pi * t * .7)
        body = Image.new("RGBA", (15, 15))
        b = ImageDraw.Draw(body)
        b.rectangle((6, 1, 8, 3), fill=(255, 206, 160, 255))
        b.rectangle((5, 4, 9, 9), fill=(*MINT, 255))
        b.line((4, 5, 2, 1), fill=(*MINT, 255))
        b.line((10, 5, 12, 1), fill=(*MINT, 255))
        b.line((6, 10, 6, 14), fill=(*PLUM, 255))
        b.line((8, 10, 8, 14), fill=(*PLUM, 255))
        body = body.rotate(-65 * t, Image.NEAREST)
        im.paste(body, (round(kx - 7), round(ky - 7)), body)
        # The striker
        run = min(i, 6)
        x, y = 4 + run, 40
        d.rectangle((x + 2, y - 1, x + 6, y), fill=(70, 40, 40))
        d.rectangle((x + 2, y + 1, x + 6, y + 4), fill=(226, 160, 116))
        stripes(d, x + 1, y + 5, x + 7, y + 11, 1)
        d.rectangle((x + 1, y + 12, x + 7, y + 14), fill=(24, 34, 90))
        kick = 6 <= i < 11
        arms = 4 if goal else 0
        d.line((x, y + 6, x - 2, y + 9 - arms * 2), fill=(226, 160, 116))
        d.line((x + 8, y + 6, x + 10, y + 9 - arms * 2), fill=(226, 160, 116))
        d.line((x + 2, y + 15, x + (0 if i % 4 < 2 and i < 6 else 2), y + 19), fill=(24, 34, 90), width=2)
        d.line((x + 6, y + 15, x + (12 if kick else 6), y + (15 if kick else 19)), fill=(24, 34, 90), width=2)
        # The ball, into the top corner
        if i < 7:
            bx, by = 19, 58
        else:
            q = min(1, (i - 7) / 7)
            bx, by = 19 + 38 * q, 58 - 38 * q - 6 * math.sin(math.pi * q)
            if q == 1:
                by += min(18, (i - 14) * 2.5)
        d.ellipse((bx - 2, by - 2, bx + 2, by + 2), fill=WHITE)
        d.point((bx + i % 2, by), fill=PLUM)
        if goal:
            for n in range(20):
                cx, cy = (n * 29 + 5) % 64, (n * 17 + (i - 13) * 3) % 64
                d.rectangle((cx, cy, cx + 1, cy), fill=(BLAU, GRANA, GOLD)[n % 3])
            pop_centre(d, "GOOOL!", 3 + i // 2 % 2, GOLD, 2, GRANA)
    return animate(gradient((14, 18, 60), (30, 40, 100)), paint)


def fun_barca_tifo(w):
    """The whole stand holding up coloured cards."""
    def paint(im, d, i, turn):
        for x in (8, 32, 56):
            for r in (5, 4, 3):
                d.ellipse((x - r * 1.6, 3 - r, x + r * 1.6, 3 + r), fill=mix((24, 28, 80), (255, 255, 224), (6 - r) / 3))
        for y in range(9, 49, 2):
            for x in range(0, 64, 2):
                lift = math.sin(turn * 2 - x / 7)  # a wave runs along the stand
                c = (BLAU, GRANA)[x // 8 % 2]
                d.rectangle((x, y, x + 1, y + 1), fill=mix(c, WHITE, max(0, lift) * .28 + ((x * 7 + y * 5) % 4) * .03))
        d.rectangle((3, 14, 60, 42), fill=(14, 40, 120))
        d.rectangle((3, 14, 60, 14), fill=GOLD)
        d.rectangle((3, 42, 60, 42), fill=GOLD)
        for text, y, c in (("VISCA", 17, WHITE), ("BARCA", 30, GOLD)):
            x = 13
            for k, ch in enumerate(text):
                pop(d, ch, x + k * 8, y + round(math.sin(turn * 2 - k * .8)), c, 2, GRANA)
        d.line((38, 41, 37, 41), fill=GOLD)
        d.rectangle((0, 49, 63, 51), fill=PLUM)
        for k in range(3):
            d.rectangle((0, 52 + k * 4, 63, 55 + k * 4), fill=((60, 170, 90), (74, 190, 102))[k % 2])
        d.arc((22, 52, 42, 70), 180, 360, fill=WHITE)
        for n in range(4):  # flags in the front row
            x = 6 + n * 17
            d.line((x, 44, x, 54), fill=CREAM)
            for q in range(8):
                y = 44 + round(math.sin(turn * 3 - q * .8 + n))
                d.line((x + 1 + q, y, x + 1 + q, y + 5), fill=(BLAU, GRANA)[q // 2 % 2] if n % 2 else (GOLD, (220, 40, 40))[(q // 2) % 2])
    return animate(gradient((12, 14, 50), (30, 34, 96)), paint)


def fun_barcelona_city(w):
    """Sunset over the city, with a mosaic lizard keeping an eye on things."""
    # one tower of the basilica: narrow at the top, with a golden cross
    def spire(d, x, top, wide, c, tip):
        for y in range(top, 46):
            half = wide * min(1, ((y - top) / (46 - top)) ** .55)
            d.line((x - half, y, x + half, y), fill=c)
        for y in range(top + 7, 40, 4):
            d.point((x, y), fill=mix(c, PLUM, .6))
        d.line((x, top - 2, x, top), fill=tip)
        d.point((x - 1, top - 1), fill=tip)
        d.point((x + 1, top - 1), fill=tip)

    # The skyline is drawn once, and then only moves.
    skyline = Image.new("RGBA", (64, 64))
    s = ImageDraw.Draw(skyline)
    for x, h, c in ((0, 9, (190, 90, 120)), (36, 7, (170, 80, 120)), (43, 11, (200, 100, 120)), (52, 8, (180, 84, 124))):
        s.rectangle((x, 46 - h, x + 8, 46), fill=c)
        for y in range(48 - h, 45, 3):
            s.point((x + 2, y), fill=SUN)
            s.point((x + 5, y), fill=SUN)
    stone = (196, 132, 108)
    for x, top, wide, k in ((11, 18, 3, 0), (31, 18, 3, 0), (16, 12, 3, .12), (26, 12, 3, .12), (21, 5, 4, .24)):
        spire(s, x, top, wide, mix(stone, WHITE, k), GOLD)
    s.pieslice((17, 37, 25, 53), 180, 360, fill=PLUM)
    s.ellipse((20, 33, 22, 35), fill=AQUA)
    s.line((60, 30, 60, 46), fill=PLUM)

    def paint(im, d, i, turn):
        go = i / FRAMES
        # clouds, the sea and the skyline
        d.ellipse((38, 12, 58, 32), fill=(255, 236, 150))
        for x in (0, 64):
            cloud(d, x + 14 - go * 64, 9, .9, (255, 200, 180))
        d.rectangle((0, 38, 63, 46), fill=(60, 120, 190))
        roll(im, skyline, go * 64)
        for q in range(8):  # club colours on the terrace
            y = 30 + round(math.sin(turn * 2 + q * .7))
            x = (59 - q - round(go * 64)) % 64
            d.line((x, y, x, y + 5), fill=(BLAU, GRANA)[q // 2 % 2])
        d.rectangle((0, 46, 63, 63), fill=(240, 226, 210))
        for n in range(17):  # broken-tile bench
            x = n * 4 - round(go * 80) % 20 % 4
            tile = n + round(go * 80) // 4
            d.rectangle((x, 46, x + 2, 50), fill=POP[tile * 3 % 5])
        for n in range(4):
            x = (n * 16 - round(go * 64)) % 64
            d.line((x, 51, x - 6, 63), fill=(206, 184, 168))
        # The lizard, late for something
        sway = 1.5 * math.sin(turn * 2)
        # the tail waves behind it
        for q in range(16):
            y = 57 + 4 * math.sin(q / 3 + turn * 2)
            half = .4 + q * .13
            d.line((3 + q, y - half, 3 + q, y + half), fill=(AQUA, SUN, BLAU)[q // 2 % 3])
        step = 1 if i * 4 // FRAMES % 2 else -1
        # legs that run
        for x, way in ((22, step), (37, -step)):
            d.line((x, 59, x + 5 * way, 63), fill=(30, 140, 170), width=3)
            d.line((x + 4, 59, x + 4 - 5 * way, 63), fill=(50, 180, 200), width=3)
        # the body, with tiles that change colour, and the head
        d.ellipse((17, 51, 43, 61), fill=AQUA)
        for n in range(16):
            d.rectangle((20 + (n * 7) % 19, 53 + (n * 5) % 7, 21 + (n * 7) % 19, 53 + (n * 5) % 7), fill=(SUN, CORAL, BLAU, WHITE)[(n + i * 4 // FRAMES) % 4])
        d.ellipse((40, 48 + sway, 54, 58 + sway), fill=(50, 180, 200))
        d.rectangle((48, 50 + sway, 50, 52 + sway), fill=WHITE)
        d.point((50, 52 + sway), fill=PLUM)
        d.arc((43, 50 + sway, 53, 57 + sway), 20, 90, fill=PLUM)
        # out comes the tongue
        if i * 4 // FRAMES % 2:
            d.line((54, 55 + sway, 60, 53 + sway), fill=CORAL, width=2)
    return animate(gradient((90, 80, 190), (255, 130, 130), (255, 200, 130)), paint)


# ---------- racket sports ----------
# Tennis and badminton share their players.
def racket_player(d, x, feet, facing, shirt, skin, swing, hair):
    """Side view. `swing` runs from 0 (ready) to 1 (follow through)."""
    d.rectangle((x - 1, feet - 17, x + 2, feet - 14), fill=skin)
    d.rectangle((x - 1, feet - 18, x + 2, feet - 17), fill=hair)
    d.rectangle((x - 2, feet - 13, x + 3, feet - 7), fill=shirt)
    d.rectangle((x - 2, feet - 6, x + 3, feet - 5), fill=WHITE)
    d.line((x - 1, feet - 4, x - 2, feet), fill=skin)
    d.line((x + 2, feet - 4, x + 3, feet), fill=skin)
    d.point((x - 2 + (facing > 0), feet), fill=WHITE)
    d.point((x + 3 + (facing > 0), feet), fill=WHITE)
    a = math.radians(-150 + swing * 170)
    sx, sy = x + (3 if facing > 0 else -2), feet - 12
    hx, hy = sx + facing * math.cos(a) * 4, sy + math.sin(a) * 4
    d.line((sx, sy, hx, hy), fill=skin)
    rx, ry = hx + facing * math.cos(a) * 5, hy + math.sin(a) * 5
    d.line((hx, hy, rx, ry), fill=PLUM)
    d.ellipse((rx - 2, ry - 3, rx + 2, ry + 3), outline=CORAL, fill=(250, 240, 220))


def swing_at(i, hit):
    """How far a racket has swung, from 0 to 1, when it hits the ball in picture `hit`."""
    away = (i - hit + 15) % 30 - 15
    return max(0, min(1, (away + 3) / 5)) if away < 6 else max(0, 1 - (away - 5) / 5)


def fun_tennis(w):
    """The camera follows the ball."""
    # The same number every time, so the crowd does not change from picture to picture.
    rnd = random.Random(8)
    faces = [rnd.choice(((255, 214, 176), (198, 134, 92), (140, 88, 60), (240, 186, 140))) for _ in range(200)]
    shirts = [rnd.choice((CORAL, SUN, AQUA, BUBBLE, CREAM)) for _ in range(200)]
    # The court is 104 wide, and the wall shows the 64 around the ball.
    sky = gradient((90, 190, 250), (200, 238, 255)).resize((104, 64))

    def paint(im, d, i, turn):
        wide = sky.copy()
        c = ImageDraw.Draw(wide)
        # The ball goes right in the first half of the loop, and left in the second.
        t = (i % 15) / 15
        out = i < 15
        x = 24 + 55 * t if out else 80 - 55 * t
        look = max(0, min(40, x - 32))
        c.rectangle((0, 10, 103, 27), fill=(40, 90, 80))
        for n in range(78):  # the crowd does the wave
            fx, row = n % 26 * 4, n // 26
            up = 3 if (fx / 104 - i / FRAMES) % 1 < .25 else 0
            c.rectangle((fx, 16 + row * 5 - up, fx + 2, 19 + row * 5 - up), fill=shirts[n])
            c.rectangle((fx, 13 + row * 5 - up, fx + 2, 15 + row * 5 - up), fill=faces[n])
        c.rectangle((0, 27, 103, 34), fill=(26, 70, 70))
        # the clay court and its lines
        c.rectangle((0, 35, 103, 63), fill=(214, 108, 66))
        c.polygon([(12, 40), (91, 40), (100, 60), (3, 60)], fill=(240, 140, 90), outline=WHITE)
        c.line((30, 40, 24, 60), fill=WHITE)
        c.line((73, 40, 79, 60), fill=WHITE)
        run = round(6 * math.sin(turn))
        racket_player(c, 18 + run, 56, 1, AQUA, (226, 160, 116), swing_at(i, 0), (70, 40, 40))
        racket_player(c, 85 + run, 56, -1, BUBBLE, (140, 88, 60), swing_at(i, 15), (40, 26, 40))
        # the net
        for y in range(42, 60):
            for nx in range(51, 54):
                c.point((nx, y), fill=WHITE if y < 44 else (90, 80, 100) if (nx + y) % 2 else (200, 190, 200))
        # How high the ball is: an arc over the net, a bounce, and a smaller arc.
        y = 43 - 17 * math.sin(math.pi * min(1, t / .72)) + 13 * min(1, t / .72) if t < .72 else 56 - 13 * math.sin((t - .72) / .28 * math.pi / 2)
        c.line((x - 1, 58, x + 2, 58), fill=(170, 80, 50))
        c.line((x - (7 if out else -7), y + 1, x, y), fill=(250, 220, 150))
        c.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(220, 255, 70))
        # what the camera sees
        im.paste(wide.crop((round(look), 0, round(look) + 64, 64)), (0, 0))
        write(d, "40", 5, 29, SUN)
        write(d, "LOVE", 44, 29, SUN)
    return animate(blank()[0], paint)


def fun_badminton(w):
    """A rally with a shuttlecock."""
    def paint(im, d, i, turn):
        for x in range(0, 64, 9):
            d.rectangle((x, 0, x + 7, 33), fill=(92, 74, 170))
        for x in (12, 32, 52):
            d.rectangle((x - 5, 2, x + 5, 3), fill=(255, 255, 224))
        d.rectangle((0, 34, 63, 63), fill=(30, 150, 120))
        d.polygon([(7, 40), (56, 40), (63, 60), (0, 60)], fill=(44, 176, 136))
        d.line((7, 40, 56, 40), fill=WHITE)
        d.line((0, 60, 63, 60), fill=WHITE)
        d.line((7, 40, 0, 60), fill=WHITE)
        d.line((56, 40, 63, 60), fill=WHITE)
        smash = max(0, 1 - abs(i - 15) / 5)
        racket_player(d, 9, 56, 1, SUN, (198, 134, 92), swing_at(i, 0), (40, 26, 40))
        racket_player(d, 53, 56 - round(9 * smash), -1, CORAL, (240, 186, 140), swing_at(i, 15), (110, 60, 40))
        d.line((31, 32, 31, 58), fill=PLUM)
        for y in range(33, 45):
            for x in range(29, 35):
                if y == 33 or (x + y) % 2:
                    d.point((x, y), fill=WHITE if y == 33 else (200, 200, 230))
        if i < 15:  # a high, floaty clear...
            t = i / 15
            x, y = 17 + 30 * t, 40 - 60 * t * (1 - t) - 9 * t
            dx, dy = 1, -1.6 + 3.2 * t
        else:  # ...and a flat, fast smash
            t = min(1, (i - 15) / 9)
            x, y = 47 - 31 * t, 31 + 21 * t
            dx, dy = -1.4, 1
            if i >= 24:
                x, y = 16, 55
            else:
                for k in range(1, 5):
                    d.point((x + k * 1.6 + 1, y - k * 1.1), fill=mix(WHITE, (92, 74, 170), k / 5))
        n = math.hypot(dx, dy)
        dx, dy = dx / n, dy / n
        for k in range(1, 5):  # feathers trail behind the cork
            s = k * .55
            d.line((x - dx * k - dy * s, y - dy * k + dx * s, x - dx * k + dy * s, y - dy * k - dx * s), fill=WHITE)
        d.rectangle((x - .5, y - .5, x + .5, y + .5), fill=CORAL)
        if 15 <= i < 23:
            pop_centre(d, "SMASH!", 9, SUN, 2)
    return animate(blank((72, 56, 140))[0], paint)


# ---------- lights out ----------
# Formula 1: a car from the side, a car from the front, and three scenes with them.
def f1_side(d, x, y, colour, helmet, i):
    """A racing car from the side, 30 pixels long, nose to the right. y is the road."""
    dark, light = mix(colour, PLUM, .4), mix(colour, WHITE, .4)
    d.rectangle((x, y - 11, x + 1, y - 4), fill=dark)
    d.rectangle((x - 1, y - 12, x + 5, y - 10), fill=colour)
    d.polygon([(x + 2, y - 3), (x + 2, y - 6), (x + 8, y - 9), (x + 11, y - 9), (x + 13, y - 6), (x + 28, y - 3), (x + 28, y - 2), (x + 2, y - 2)], fill=colour)
    d.line((x + 13, y - 5, x + 24, y - 3), fill=light)
    d.ellipse((x + 12, y - 10, x + 16, y - 6), fill=helmet)
    d.line((x + 14, y - 8, x + 16, y - 8), fill=PLUM)
    d.line((x + 11, y - 10, x + 17, y - 7), fill=PLUM)
    d.rectangle((x + 25, y - 1, x + 31, y - 1), fill=dark)
    for wx in (x + 2, x + 20):
        d.ellipse((wx, y - 6, wx + 6, y), fill=(20, 16, 30))
        d.ellipse((wx + 2, y - 4, wx + 4, y - 2), fill=(SUN, CORAL)[i // 2 % 2])


def f1_front(d, x, y, colour, size=1.0):
    """The same car head on. (x, y) is the middle of the road under it."""
    s = lambda v: v * size
    d.rectangle((x - s(9), y - s(13), x + s(9), y - s(11)), fill=mix(colour, PLUM, .4))
    for side in (-1, 1):
        a, b = sorted((x + side * s(13), x + side * s(8)))
        d.rounded_rectangle((a, y - s(9), b, y), 1, fill=(20, 16, 30))
        d.line((x + side * s(8), y - s(5), x + side * s(3), y - s(6)), fill=(150, 150, 170))
    d.polygon([(x - s(6), y - s(2)), (x - s(4), y - s(9)), (x + s(4), y - s(9)), (x + s(6), y - s(2))], fill=colour)
    d.ellipse((x - s(2.5), y - s(12), x + s(2.5), y - s(7)), fill=SUN)
    d.line((x - s(2), y - s(9.5), x + s(2), y - s(9.5)), fill=PLUM)
    d.polygon([(x - s(2), y - s(6)), (x + s(2), y - s(6)), (x + s(1.5), y), (x - s(1.5), y)], fill=mix(colour, WHITE, .35))
    d.rectangle((x - s(12), y - s(1.5), x + s(12), y), fill=mix(colour, WHITE, .15))


F1_COLOURS = (AQUA, (255, 140, 40), (225, 30, 50), (40, 90, 220), (30, 150, 100), BUBBLE, SUN, (130, 90, 220), (236, 236, 246))
F1_SKIES = (((70, 170, 250), (200, 238, 255)), ((60, 30, 110), (255, 130, 90)), ((12, 12, 48), (60, 40, 110)), ((110, 130, 170), (190, 204, 220)), ((255, 150, 160), (255, 226, 190)))


def f1_look(w):
    """Which cars, which sky and which track today."""
    pick = look(w)
    cars = (AQUA, (255, 140, 40), (225, 30, 50))
    if w and "look" in w:
        cars = random.Random(w["look"]).sample(F1_COLOURS, 3)
    return pick, cars, pick(*F1_SKIES), pick("", "city", "sea", "desert", "hills")


def f1_track(d, place, y, dark):
    """What stands behind the track, down to line y."""
    if place == "city":
        for k in range(8):
            high = 5 + k * 7 % 11
            d.rectangle((k * 8, y - high, k * 8 + 6, y), fill=(70, 60, 130))
            d.point([(k * 8 + 2, y - high + 2), (k * 8 + 4, y - high + 5)], fill=SUN)
    elif place == "sea":
        d.rectangle((0, y - 5, 63, y), fill=(40, 130, 200))
        for x in (6, 28, 49):
            d.polygon([(x - 1, y - 3), (x + 10, y - 3), (x + 8, y), (x + 1, y)], fill=WHITE)
            d.line((x + 4, y - 3, x + 4, y - 9), fill=WHITE)
    elif place == "desert":
        for x in (0, 22, 46):
            d.ellipse((x - 12, y - 8, x + 20, y + 14), fill=mix((240, 196, 120), PLUM, .4 * dark))
    elif place == "hills":
        for x in (4, 30, 56):
            d.polygon([(x - 18, y), (x, y - 12), (x + 18, y)], fill=mix((90, 180, 120), PLUM, .4 * dark))


def fun_f1_start(w):
    """Five red lights, and they are off."""
    pick, (third, second, first), sky, place = f1_look(w)
    shout = pick("GO GO GO!", "LIGHTS OUT!", "AND AWAY!", "SEND IT!", "FULL GAS!")
    def paint(im, d, i, turn):
        # a crowd that jumps when it starts
        for x in range(0, 64, 3):
            for y in (18, 21, 24):
                d.point((x + y % 2, y - (i // 3 + x) % 2 * (i >= 20)), fill=POP[(x + y) % 5])
        d.rectangle((0, 27, 63, 63), fill=(96, 94, 116))
        # the kerbs, which get wider closer to us
        for side in (0, 1):
            for k in range(6):
                y = 28 + k * 6
                e = (k + 1) * 1.4
                d.rectangle((0, y, e, y + 5) if not side else (63 - e, y, 63, y + 5), fill=(CORAL, WHITE)[k % 2])
        # picture 20: lights out, and away
        go = i >= 20
        rush = (i - 20) / 9 if go else 0
        for n in range(5):  # lights come on one at a time, then all go out
            x = 9 + n * 10
            d.rounded_rectangle((x, 2, x + 7, 15), 2, fill=(26, 20, 40))
            lit = not go and i >= 2 + n * 3
            for y in (4, 10):
                d.ellipse((x + 2, y, x + 5, y + 3), fill=(255, 50, 60) if lit else (70, 40, 60))
        d.line((0, 1, 63, 1), fill=(150, 150, 170))
        if not go:
            for x, y in ((18, 33), (46, 41)):
                d.line((x - 8, y + 1, x + 8, y + 1), fill=WHITE)
        # the cars tremble while they wait
        shake = i % 2 if 12 < i < 20 else 0
        # After the start each car grows and moves outwards, so it seems to drive past us.
        for x, y, c, size in ((46, 34, third, .55), (20, 41, second, .75), (40, 53, first, 1.0)):
            grow = 1 + rush * 1.6 * size
            f1_front(d, x + (x - 32) * rush * 1.4 + shake * .6, y + rush * 34 * size, c, size * grow)
        if go:
            pop_centre(d, shout if i % 4 < 3 else "", 28, SUN, 1)
        else:
            # warm air above the engines
            for k in range(3):
                q = (i / 8 + k / 3) % 1
                d.point((28 + k * 9, 52 - q * 6), fill=(190, 190, 210))
    back = gradient(*(sky if w and "look" in w else ((90, 180, 250), (210, 240, 255))))
    f1_track(ImageDraw.Draw(back), place, 20, sum(sky[0]) < 250)
    return animate(back, paint)


def fun_f1_race(w):
    """Two cars, wheel to wheel."""
    pick, (upper, _, lower), sky, place = f1_look(w)
    helmets, wet, dark = (pick(WHITE, CORAL, MINT, BUBBLE), pick(SUN, WHITE, AQUA)), pick(False, False, False, True), sum(sky[0]) < 250
    ahead = pick(1, 1, -1)  # who is in front at the start
    def paint(im, d, i, turn):
        for x in (-60, 0, 60):
            cloud(d, x - i * 2 + 66, 8, .8, mix(WHITE, sky[0], .6) if dark else WHITE)
        f1_track(d, place, 15, dark)
        for x in range(0, 64, 2):  # a blur of fans
            n = (x + i * 4) % 64
            for y in (16, 19, 22):
                d.rectangle((x, y, x + 1, y + 1), fill=mix(POP[(n // 2 + y) % 5], (60, 70, 130), .35))
        d.rectangle((0, 25, 63, 29), fill=WHITE)
        for k in range(5):
            x = k * 16 - i * 48 // FRAMES % 16
            d.rectangle((x, 26, x + 8, 28), fill=(CORAL, (40, 110, 220))[k % 2 == 0])
        d.rectangle((0, 30, 63, 33), fill=(80, 190, 110))
        d.rectangle((0, 34, 63, 63), fill=(96, 94, 116))
        for k in range(-1, 10):
            x = k * 8 - i * 64 // FRAMES % 16
            d.rectangle((x, 34, x + 7, 35), fill=(CORAL, WHITE)[k % 2])
            d.rectangle((x, 61, x + 7, 63), fill=(CORAL, WHITE)[k % 2])
        for n in range(6):
            x = (n * 23 - i * 128 // FRAMES) % 80 - 12
            d.line((x, 38 + n * 4, x + 6, 38 + n * 4), fill=(124, 122, 146))
        pass_by = ahead * math.sin(turn)
        ax, bx = 24 + 12 * pass_by, 9 - 9 * pass_by
        f1_side(d, round(ax), 47, upper, helmets[0], i)
        f1_side(d, round(bx), 59 + i // 2 % 2, lower, helmets[1], i + 1)
        for n in range(7):  # sparks from the floor
            q = (i / 6 + n / 7) % 1
            d.point((bx + 2 - q * 14, 58 - 5 * math.sin(q * 3 + n)), fill=mix(SUN, CORAL, q))
        for n in range(4):
            y = 40 + n * 5
            d.line((ax - 4 - n * 3, y - 4, ax - 10 - n * 2, y - 4), fill=(200, 200, 220))
        if wet:
            fall(d, i, {"sky": "rain"}, (0, 0, 63, 63))
    return animate(gradient(*sky), paint)


def fun_f1_pit(w):
    """In for new tyres."""
    pick, (_, _, car), _, _ = f1_look(w)
    goal, done, wall = pick(2.1, 1.9, 2.4, 2.6, 3.1), pick("BOX DONE!", "GO GO GO!", "PERFECT!", "NEW TYRES!"), pick((60, 66, 120), (110, 50, 80), (40, 100, 110), (90, 70, 50))
    # one mechanic
    def crew(d, x, y, colour, busy, flip=1):
        d.ellipse((x - 2, y - 11, x + 2, y - 7), fill=colour)
        d.line((x - 1, y - 9, x + 1, y - 9), fill=PLUM)
        d.rectangle((x - 2, y - 6, x + 2, y - 2), fill=colour)
        d.rectangle((x - 2, y - 1, x - 1, y), fill=PLUM)
        d.rectangle((x + 1, y - 1, x + 2, y), fill=PLUM)
        d.line((x, y - 5, x + flip * 5, y - 4 + busy), fill=(200, 200, 220), width=2)

    def paint(im, d, i, turn):
        # the garage, with tyres
        d.rectangle((0, 0, 63, 27), fill=wall)
        for x in (2, 23, 44):
            d.rectangle((x, 9, x + 17, 27), fill=(34, 32, 70))
            for k in range(3):
                d.rectangle((x + 2 + k * 5, 20, x + 5 + k * 5, 26), fill=((20, 16, 30), CORAL, (20, 16, 30))[k])
        d.rectangle((0, 28, 63, 63), fill=(110, 108, 130))
        d.line((0, 34, 63, 34), fill=SUN)
        # In, still, and away
        x = 17 - 60 * max(0, 1 - i / 6) ** 2 if i < 6 else 17 if i < 23 else 17 + (i - 22) ** 2 * 1.5
        stopped = 6 <= i < 22
        # up on the jack
        lift = 2 if 8 <= i < 20 else 0
        f1_side(d, round(x), 52 - lift, car, SUN, i if not stopped else 0)
        # the old wheels come off and the new ones go on, with sparks
        if stopped:
            for wx in (22, 40):
                off = 11 <= i < 15
                if off:
                    d.ellipse((wx - 3, 46 - lift, wx + 3, 52 - lift), fill=(110, 108, 130))
                    d.point((wx, 49 - lift), fill=(200, 200, 220))
                if i % 2 and not off:
                    d.point((wx + 3, 46 - lift), fill=SUN)
        # the crew steps back before the car leaves
        away = 0 if stopped else 3
        for n, cx in enumerate((16, 30, 46)):
            crew(d, cx, 60 + away // 2, (CORAL, WHITE, CORAL)[n], i % 2 if stopped else 0, 1 if n < 2 else -1)
        crew(d, 56, 47 - away, WHITE, 0, -1)
        d.rounded_rectangle((13, 0, 50, 7), 1, fill=(20, 16, 40))
        # the stopwatch
        spent = max(0, min(goal, (i - 6) * .13 * goal / 2.1))
        centre(d, f"{spent:.1f} SEC", 1, MINT if i >= 22 else SUN)
        if i >= 23:
            pop_centre(d, done, 12, SUN)
    return animate(blank((110, 108, 130))[0], paint)


# ---------- a very good dog ----------
# The dog is drawn from round curls, and turns up in several scenes.
WOOL, WOOL_SHADE, SPOT = (255, 252, 244), (222, 214, 214), (168, 104, 60)


def curls(d, blobs, colour):
    """Fluffy fur: a shaded edge below, then bright curls."""
    for x, y, r in blobs:
        d.ellipse((x - r, y - r + 1, x + r, y + r + 1), fill=mix(colour, PLUM, .2))
    for x, y, r in blobs:
        d.ellipse((x - r, y - r, x + r, y + r), fill=colour)


def dog(d, x, y, i, wag=1, run=False, ball=False):
    """the dog from the side, about 26 pixels long. (x, y) is between the front paws."""
    # front and back legs swing against each other
    beat = math.sin(TURN * i / 10)
    legs = ((0, beat), (-4, -beat), (-14, -beat), (-18, beat))
    for lx, s in legs:
        foot = x + lx + (round(3 * s) if run else 0)
        d.line((x + lx, y - 8, foot, y - 2), fill=WOOL_SHADE, width=3)
        d.ellipse((foot - 2, y - 4, foot + 2, y), fill=WOOL)
    # a tail that wags
    tail = round(3 * math.sin(TURN * i / 6)) * wag
    d.line((x - 19, y - 12, x - 23, y - 18 + tail), fill=WOOL, width=2)
    curls(d, ((x - 23, y - 19 + tail, 3),), WOOL)
    # the body is a row of curls with two brown spots
    curls(d, ((x - 17, y - 11, 5), (x - 11, y - 12, 5), (x - 5, y - 12, 5), (x, y - 12, 5), (x + 1, y - 16, 4)), WOOL)
    d.ellipse((x - 16, y - 15, x - 10, y - 10), fill=SPOT)
    d.ellipse((x - 5, y - 11, x - 2, y - 8), fill=SPOT)
    # head, snout, nose and eye
    curls(d, ((x + 5, y - 21, 6), (x + 3, y - 26, 4), (x + 7, y - 27, 4)), WOOL)
    d.rounded_rectangle((x + 8, y - 21, x + 14, y - 17), 2, fill=WOOL)
    d.rectangle((x + 13, y - 21, x + 14, y - 20), fill=PLUM)
    d.point((x + 8, y - 22), fill=PLUM)
    d.point((x + 8, y - 23), fill=PLUM)
    # the ears flop while it runs
    flop = round(beat) if run else 0
    curls(d, ((x + 1, y - 21 + flop, 3), (x, y - 17 + flop, 3)), SPOT)
    # the collar
    d.line((x - 1, y - 13, x + 5, y - 15), fill=AQUA)
    if ball:
        d.ellipse((x + 12, y - 19, x + 16, y - 15), fill=(220, 255, 70))
    else:
        d.rectangle((x + 10, y - 17, x + 11, y - 15 + i // 4 % 2), fill=(255, 120, 140))


def fun_dog(w):
    """A portrait, with the famous head tilt."""
    pick = look(w)
    wall, rays = pick(((90, 200, 214), (116, 214, 226)), ((250, 150, 170), (255, 176, 190)), ((120, 110, 210), (146, 136, 230)), ((250, 180, 80), (255, 200, 110)), ((100, 190, 130), (130, 212, 156)), ((60, 50, 120), (84, 72, 150)))
    scarf, hat, praise = pick(CORAL, AQUA, SUN, (90, 110, 230), BUBBLE), pick("", "", "shades", "bow", "flower"), pick("GOOD DOG!", "BEST FRIEND", "VERY FLUFFY", "SNACK TIME?", "WALKIES?", "WHO IS CUTE?", "BOOP THE SNOOT", "TREAT PLEASE", "TEN OUT OF TEN")
    def paint(im, d, i, turn):
        # beams of light turn behind it
        for ray in range(12):
            a = TURN * (ray + i / FRAMES) / 12
            d.polygon([(32, 30)] + [(32 + 60 * math.cos(a + e), 30 + 60 * math.sin(a + e)) for e in (0, .26)], fill=rays)
        # The head is drawn on its own layer, so that it can tilt.
        head = Image.new("RGBA", (64, 64))
        h = ImageDraw.Draw(head)
        curls(h, ((20, 47, 9), (32, 49, 10), (44, 47, 9)), WOOL)
        h.ellipse((38, 46, 47, 54), fill=SPOT)
        # the ears
        perk = round(1.5 * math.sin(turn * 2))
        curls(h, ((16, 22 - perk, 6), (13, 29, 6), (14, 35, 5)), SPOT)
        curls(h, ((48, 22 + perk, 6), (51, 29, 6), (50, 35, 5)), SPOT)
        # a fluffy head with a brown patch
        curls(h, ((24, 24, 9), (40, 24, 9), (32, 30, 12), (24, 13, 6), (32, 10, 7), (40, 13, 6)), WOOL)
        h.ellipse((36, 17, 46, 29), fill=SPOT)
        for x, y in ((28, 8), (35, 6), (24, 14), (40, 12), (32, 14), (21, 24)):
            h.arc((x - 3, y - 2, x + 2, y + 3), 200, 340, fill=WOOL_SHADE)
        curls(h, ((28, 33, 5), (36, 33, 5)), WOOL)
        # eyes that blink
        blink = i in (20, 21)
        for x in (24, 38):
            if blink:
                h.line((x, 25, x + 3, 25), fill=PLUM)
            else:
                h.ellipse((x, 22, x + 4, 27), fill=PLUM)
                h.point((x + 1, 23), fill=WHITE)
        # nose, mouth and tongue
        h.ellipse((28, 27, 36, 32), fill=PLUM)
        h.point((30, 28), fill=WHITE)
        h.line((32, 32, 32, 35), fill=PLUM)
        h.arc((26, 31, 32, 37), 20, 150, fill=PLUM)
        h.arc((32, 31, 38, 37), 30, 160, fill=PLUM)
        h.rounded_rectangle((30, 36, 34, 41 + (i // 4) % 2), 2, fill=(255, 120, 140))
        put_hat(h, hat, 32, 15 if hat == "shades" else 5, scarf, i)
        # it tilts to one side, stays there a moment, and then tries the other
        tilt = 12 * max(-1, min(1, 1.8 * math.sin(turn)))
        head = head.rotate(tilt, Image.NEAREST, center=(32, 46))
        im.paste(head, (0, 1), head)
        # a bandana
        d.polygon([(19, 45), (45, 45), (32, 55)], fill=scarf)
        d.line((19, 45, 45, 45), fill=(255, 150, 130) if scarf == CORAL else mix(scarf, WHITE, .4))
        d.rectangle((0, 54, 63, 63), fill=PLUM)
        centre(d, plain(OURS["dog"]) if i < 15 else praise, 57, SUN)
        for k in range(2):
            t = (i / FRAMES + k / 2) % 1
            heart(d, (4, 57)[k], round(44 - t * 34), mix(CORAL, wall, t))
    return animate(blank(wall)[0], paint)


def fun_dog_fetch(w):
    """The dog brings something back."""
    pick = look(w)
    # a season: the sky, the sun or moon, clouds, hills, leaves, leaves in the light, and grass
    sky, sun, puff, hill, leaf, light, grass = pick(
        (((96, 204, 255), (210, 244, 255)), SUN, WHITE, (130, 224, 140), (60, 180, 110), (120, 214, 140), (90, 200, 110)),
        (((120, 190, 240), (255, 230, 190)), SUN, CREAM, (236, 190, 110), (236, 120, 50), (255, 170, 80), (210, 160, 80)),
        (((150, 190, 236), (230, 240, 255)), CREAM, WHITE, (210, 226, 246), (170, 200, 226), WHITE, (236, 244, 255)),
        (((90, 50, 140), (255, 140, 110)), CORAL, (255, 190, 170), (150, 90, 150), (90, 60, 130), (130, 90, 160), (110, 90, 150)),
        (((16, 16, 60), (70, 60, 140)), CREAM, (90, 90, 150), (50, 80, 110), (30, 90, 90), (50, 120, 110), (40, 110, 90)),
        (((140, 210, 250), (255, 226, 240)), SUN, WHITE, (170, 226, 150), (255, 170, 205), (255, 210, 230), (130, 210, 120)))
    toy, shout = pick("ball", "stick", "disc", "bone", "duck"), pick(f"RUN {OURS['dog']} RUN!", f"GO {OURS['dog']} GO!", "GOT IT!", "ZOOMIES!", "AGAIN! AGAIN!", "MINE! MINE!", "CATCH ME!")
    def paint(im, d, i, turn):
        d.ellipse((44, 5, 58, 19), fill=sun)
        for x in (-60, 0, 60):
            cloud(d, x - i * 2 + 66, 9, .8, puff)
        # hills, then trees, then grass: the nearer, the faster
        for x in (-30, 0, 30, 60, 90):
            d.ellipse((x - i, 32, x - i + 32, 66), fill=hill)
        for x in (-60, 0, 60):
            t = x - i * 2 + 60
            d.rectangle((t + 8, 32, t + 10, 46), fill=(130, 84, 60))
            d.ellipse((t, 16, t + 18, 36), fill=leaf)
            d.ellipse((t + 3, 18, t + 9, 25), fill=light)
        d.rectangle((0, 46, 63, 54), fill=grass)
        for x in range(-12, 76, 12):
            q = x - i * 60 // FRAMES % 12
            d.point((q, 48), fill=WHITE)
            d.point((q + 5, 51), fill=SUN)
            d.line((q + 8, 53, q + 9, 50), fill=mix(grass, PLUM, .2) if "look" in w else (60, 170, 90))
        # it bounces as it runs, over its shadow
        hop = round(3 * abs(math.sin(TURN * i / 10)))
        d.ellipse((12, 52, 42, 54), fill=mix(grass, PLUM, .2) if "look" in w else (66, 170, 92))
        dog(d, 35, 53 - hop, i, run=True, ball=toy == "ball")
        x, y = 49, 36 - hop  # what it carries
        if toy == "stick":
            d.line((x - 7, y + 2, x + 8, y - 1), fill=(120, 76, 50), width=2)
        elif toy == "disc":
            d.ellipse((x - 3, y - 1, x + 10, y + 3), fill=CORAL)
            d.line((x, y, x + 6, y), fill=(255, 160, 140))
        elif toy == "bone":
            d.line((x - 2, y + 1, x + 8, y + 1), fill=CREAM, width=2)
            for bx in (x - 3, x + 8):
                d.rectangle((bx, y - 1, bx + 1, y + 3), fill=CREAM)
        elif toy == "duck":
            d.ellipse((x - 1, y - 1, x + 7, y + 5), fill=SUN)
            d.ellipse((x + 4, y - 5, x + 9, y), fill=SUN)
            d.line((x + 9, y - 2, x + 10, y - 2), fill=(255, 130, 40))
        # bits of grass fly up behind it
        for k in range(4):
            q = (i / 10 + k / 4) % 1
            d.point((12 - q * 9, 52 - q * 5), fill=mix(CREAM, grass, q))
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, plain(shout)[:15], 57, SUN)
    return animate(gradient(*sky), paint)


# ---------- match day ----------
# Football, Formula 1 and tennis: for each a class that reads the scores, and the scenes that show them.
def short_minute(text):
    """90'+4' becomes 90+4."""
    return text.replace("'", "").strip()


class Football:
    """Barcelona's matches: a look ahead every few hours, then every half minute once one is on."""
    HOME = "https://site.api.espn.com/apis/site/v2/sports/soccer/"
    LEAGUES = {"esp.1": "LA LIGA", "uefa.champions": "CHAMPIONS", "esp.copa_del_rey": "COPA DEL REY",
               "esp.super_cup": "SUPERCOPA", "uefa.super_cup": "SUPER CUP", "fifa.cwc": "CLUB WORLD CUP", "club.friendly": "FRIENDLY"}
    TEAM = "83"

    def __init__(self):
        self.match, self.looked_at, self.ended_at, self.error = None, 0, 0, ""
        self.heard, self.news, self.said = (None, set()), [], {}  # what the commentary has told us, and what is worth showing

    @staticmethod
    def surname(name):
        """The name on the shirt, with its DE or VAN."""
        words = plain(str(name).split(". ")[-1]).split()
        return " ".join(words[-2:] if len(words) > 1 and words[-2] in ("DE", "VAN", "TER", "TEN", "DI", "DA", "EL", "LE", "LO", "LA") else words[-1:])

    def moments(self, commentary):
        """Cards, penalties and VAR from the written commentary, and the kicks of a shootout as (ours, scored)."""
        out, kicks = [], []
        for c in commentary:
            try:
                text, play = c.get("text") or "", c.get("play") or {}
                kind = (play.get("type") or {}).get("text") or ""
                minute = short_minute((c.get("time") or {}).get("displayValue") or "")
                # Somebody is written as "Player (Team)" somewhere in the sentence.
                who = re.search(r"(?:^|conceded by |card to |upgraded |VAR: |[.!0-9] |by )([^.!:()]+?) \(([^()]+)\)", text)
                name, ours = (self.surname(who[1]), who[2] == "Barcelona") if who else ("", None)
                # Period 5 is the shootout. Its kicks are counted, and are not moments of their own.
                if kind.startswith("Penalty - ") and ((play.get("period") or {}).get("number") == 5 or play["type"].get("id") in ("104", "115")):
                    kicks.append((ours, kind.endswith("Scored")))
                    continue
                told = None
                # What to tell: the kind of picture, and the big words on it.
                if kind in ("Yellow Card", "Red Card"):
                    told = "yellow" if kind[0] == "Y" else "red", "2ND YELLOW" if text.startswith("Second yellow") else kind.upper()
                elif text.startswith("Penalty conceded"):
                    told, name, ours = ("penalty", "PENALTY!"), "", None if ours is None else not ours
                elif kind in ("Penalty - Saved", "Penalty - Missed"):
                    told = "missed", "PEN SAVED!" if kind.endswith("Saved") else "PEN MISSED!"
                elif text.startswith("GOAL OVERTURNED"):
                    told = "var", "NO GOAL!"
                elif text.startswith("VAR Decision:"):
                    # the first beginning that fits
                    verdict = text[13:].strip(" .")
                    told = "var", next((say for start, say in (("No Goal", "NO GOAL!"), ("Goal", "GOAL STANDS"), ("No Penalty", "NO PENALTY"), ("Penalty", "PENALTY!"), ("Card upgraded", "RED CARD?")) if verdict.startswith(start)), "DECISION IN")
                    if told[1] == "RED CARD?":
                        told = "var", "CARD UPGRADE"
                    if told[1] in ("NO GOAL!", "GOAL STANDS"):  # "Goal Home 1-0 Away (Scorer)"
                        scorer = re.search(r"\(([^()]+)\)$", verdict)
                        name, ours = self.surname(scorer[1]) if scorer else "", None
                    if "PENALTY" in told[1]:
                        ours = verdict.endswith("Barcelona")
                elif "VAR checking" in text:
                    told, name, ours = ("var", "CHECKING..."), "", None
                if told:
                    out.append({"id": str(play.get("id") or minute + text[:90]), "kind": told[0], "big": told[1], "who": name[:15], "ours": ours, "minute": minute})
            except (KeyError, TypeError, AttributeError, IndexError):
                # one odd sentence should not hide the others
                continue
        return out, kicks

    def listen(self, m):
        """Read the commentary of a live match. New moments go into self.news."""
        code, body, _ = fetch(self.HOME + f"{m['league']}/summary?event={m['id']}")
        if code != 200:
            return
        found, m["kicks"] = self.moments(json.loads(body).get("commentary") or [])
        known = self.heard[1] if self.heard[0] == m["id"] else None  # just joined: what happened before is old news
        now = time.time()
        for f in found:
            if known is not None and f["id"] not in known and now - self.said.get((f["kind"], f["big"], f["who"] if f["kind"] != "var" else ""), 0) > 150:
                self.said[f["kind"], f["big"], f["who"] if f["kind"] != "var" else ""] = now  # the feed often tells the same decision twice
                self.news.append(f)
        self.heard = m["id"], {f["id"] for f in found} | (known or set())
        self.news = self.news[-4:]

    def read(self, event, league):
        """One match from the feed, or None if it is not ours."""
        game = event["competitions"][0]
        # The home and the away team, and which of them is ours.
        sides = {c["homeAway"]: c for c in game["competitors"]}
        ours = next((k for k, c in sides.items() if str(c["team"].get("id")) == self.TEAM), None)
        if not ours or len(sides) != 2:
            return None
        status = event.get("status") or game["status"]
        # the few things the wall needs to know about a team
        side = lambda c: {"name": plain(c["team"].get("abbreviation") or c["team"]["displayName"])[:3],
                          "score": int(float(c["score"])) if isinstance(c.get("score"), (str, int, float)) else 0, "colour": c["team"].get("color") or ""}
        theirs = "away" if ours == "home" else "home"
        # `goals` are ours, for the celebration. `every` has all of them, for the list.
        goals, every, reds = [], [], {"home": 0, "away": 0}
        for g in game.get("details") or []:
            if g.get("shootout"):
                continue
            at = "home" if str((g.get("team") or {}).get("id")) == str(sides["home"]["team"].get("id")) else "away"
            if g.get("redCard"):
                reds[at] += 1
            if g.get("scoringPlay"):
                who = (g.get("athletesInvolved") or [{}])[0]
                every.append((at, self.surname(who.get("shortName") or who.get("displayName") or ""), short_minute((g.get("clock") or {}).get("displayValue", "")),
                              "OG" if g.get("ownGoal") else "P" if g.get("penaltyKick") else ""))
            if g.get("scoringPlay") and str((g.get("team") or {}).get("id")) == self.TEAM and not g.get("shootout"):
                who = (g.get("athletesInvolved") or [{}])[0]
                goals.append((plain(who.get("shortName") or who.get("displayName") or "").split(".")[-1].strip(),
                              (g.get("clock") or {}).get("displayValue", "")))
        # The feed gives the start in UTC.
        kick = calendar.timegm(time.strptime(event["date"][:16], "%Y-%m-%dT%H:%M"))
        kind = status["type"]
        off = kind.get("name", "") in ("STATUS_POSTPONED", "STATUS_CANCELED", "STATUS_ABANDONED")
        return {"id": event["id"], "league": league, "cup": self.LEAGUES.get(league, "FOOTBALL"), "kick": kick, "state": "off" if off else kind["state"],
                "clock": kind.get("shortDetail") if kind.get("shortDetail") in ("HT", "FT", "AET") else status.get("displayClock", ""),
                "home": side(sides["home"]), "away": side(sides["away"]), "ours": ours, "theirs": theirs, "goals": goals,
                "every": every, "reds": reds, "period": figure(status.get("period"), 0), "kicks": [],
                "pens": tuple(int(sides[k]["shootoutScore"]) for k in ("home", "away")) if all(sides[k].get("shootoutScore") is not None for k in sides) else None}

    def matches(self, path, league=""):
        """Our matches from one address of the feed."""
        code, body, _ = fetch(self.HOME + path)
        if code != 200:
            raise RuntimeError(f"Scores answered {code}")
        out = []
        for event in json.loads(body).get("events") or []:
            try:
                m = self.read(event, (event.get("league") or {}).get("slug") or league)
            except (KeyError, IndexError, TypeError, ValueError):
                continue  # one odd entry should not hide the rest
            if m and m["state"] != "off":
                out.append(m)
        return out

    def poll(self):
        """Returns (seconds until the next look, a new Barcelona goal or None)."""
        now, m = time.time(), self.match
        day = lambda t: time.strftime("%Y%m%d", time.gmtime(t - 5 * 3600))  # the feed keeps New York dates
        if m and m["state"] != "post" and now > m["kick"] - 900 and now < m["kick"] + 4 * 3600:
            fresh = next((n for n in self.matches(f"{m['league']}/scoreboard?dates={day(m['kick'])}", m["league"]) if n["id"] == m["id"]), None)
            self.error = ""
            if not fresh:
                return 60, None
            goal = None
            if fresh["state"] == "in" and m["state"] == "in" and fresh[fresh["ours"]]["score"] > m[m["ours"]]["score"]:
                goal = fresh
            if fresh["state"] == "post":
                self.ended_at = now
            if fresh["state"] == "in":
                try:
                    self.listen(fresh)
                except Exception as e:  # the score matters more than the story
                    LOG.say("commentary", type(e).__name__)
            self.match = fresh
            return 30, goal
        if now - self.looked_at > 4 * 3600 or not self.looked_at:
            found = self.matches(f"all/teams/{self.TEAM}/schedule?fixture=true")
            if not self.looked_at:  # just switched on: a match may already be under way
                found += [n for n in self.matches(f"all/scoreboard?dates={day(now)}&limit=500", "all") if n["state"] == "in"]
            self.looked_at, self.error = now, ""
            coming = sorted((n for n in found if n["state"] != "post" and n["kick"] > now - 4 * 3600), key=lambda n: n["kick"])
            if coming and not (m and m["state"] == "post" and now - self.ended_at < 2700):
                self.match = coming[0]
        if self.match and self.match["state"] == "post" and now - self.ended_at > 2700:
            self.match, self.looked_at = None, 0
        soon = self.match["kick"] - 900 - now if self.match and self.match["state"] == "pre" else 900
        return max(20, min(900, soon)), None

    def phase(self):
        """'live', 'today' (within a day), 'over' (just finished) or ''."""
        m, now = self.match, time.time()
        if not m:
            return ""
        if m["state"] == "in":
            return "live"
        if m["state"] == "post":
            return "over" if now - self.ended_at < 2700 else ""
        return "today" if -3600 < m["kick"] - now < 86400 else ""


class Racing:
    """F1 weekends: qualifying, sprints and races."""
    URL = "https://site.api.espn.com/apis/site/v2/sports/racing/f1/scoreboard"
    KINDS = {"Race": "RACE", "Qual": "QUALI", "SR": "SPRINT", "Sprint": "SPRINT"}

    def __init__(self):
        self.show, self.error = None, ""

    def poll(self):
        """Pick the session worth showing. Returns seconds until the next look."""
        code, body, _ = fetch(self.URL)
        if code != 200:
            raise RuntimeError(f"F1 answered {code}")
        now, best, soonest = time.time(), None, 4 * 3600
        for event in json.loads(body).get("events") or []:
            for c in event.get("competitions") or []:
                kind = self.KINDS.get((c.get("type") or {}).get("abbreviation"))
                if not kind:
                    continue
                start = calendar.timegm(time.strptime(c["date"][:16], "%Y-%m-%dT%H:%M"))
                state = c["status"]["type"]["state"]
                keep = 6 * 3600 if kind == "RACE" else 3 * 3600
                # What is worth showing: 0 is on now, 1 is a fresh result, 2 starts within a day, and 9 is not worth it.
                rank = 0 if state == "in" else 1 if state == "post" and now - start < keep else 2 if state == "pre" and -3600 < start - now < 86400 else 9
                if state == "pre" and start > now:
                    soonest = min(soonest, start - now)
                if rank < 9 and (best is None or (rank, -start) < (best["rank"], -best["start"])):
                    # the running order, with three letters for every driver
                    order = sorted((x for x in c.get("competitors") or [] if x.get("order")), key=lambda x: x["order"])
                    names = [plain((x.get("athlete") or {}).get("shortName") or "").split(".")[-1].strip()[:3] for x in order]
                    where = ((event.get("circuit") or {}).get("address") or {})
                    best = {"rank": rank, "kind": kind, "state": state, "start": start, "lap": c["status"].get("period") or 0,
                            "order": [n for n in names if n][:6], "where": plain(where.get("city") or where.get("country") or "")[:15].strip()}
        self.show, self.error = best, ""
        # during a session every 45 seconds, and otherwise when the next one starts
        return 45 if best and best["state"] == "in" else max(30, min(4 * 3600, soonest))

    def live_race(self):
        """True during a race, not during qualifying."""
        return bool(self.show and self.show["state"] == "in" and self.show["kind"] != "QUALI")


def scene_f1_live(m):
    """The running order, the podium, or a countdown."""
    left = max(0, m["start"] - time.time())
    top, post = m["order"], m["state"] == "post"
    # Before the start, or without names yet: a race with the countdown on top.
    if m["state"] == "pre" or len(top) < 3:
        notes = [f"{m['kind']} {int(left // 3600)}H{int(left % 3600 // 60):02d}M" if left >= 60 else f"{m['kind']} TIME!", m["where"] or "F1 WEEKEND"]
        out = fun_f1_race(None)
        for i, im in enumerate(out):
            d = ImageDraw.Draw(im)
            d.rectangle((0, 0, 63, 9), fill=PLUM)
            centre(d, turns(notes, i), 2, SUN)
        return out

    # a chequered flag between two heights
    def flag(d, y0, y1, i):
        for y in range(y0, y1, 4):
            for x in range(0, 64, 4):
                d.rectangle((x, y, x + 3, y + 3), fill=((240, 240, 250), (30, 26, 46))[(x // 4 + y // 4 + i // 5) % 2])

    # after the race: the best three
    def podium(im, d, i, turn):
        confetti(d, i, 11, 26)
        # second, third, and then the winner in the middle
        for x, h, n, name, c in ((3, 14, 2, top[1], (200, 206, 224)), (43, 10, 3, top[2], (214, 140, 90)), (22, 22, 1, top[0], GOLD)):
            y = 54 - h
            d.rectangle((x, y, x + 18, 54), fill=c)
            d.line((x, y, x + 18, y), fill=mix(c, WHITE, .6))
            write(d, str(n), x + 7, y + 3, PLUM, 2 if h > 13 else 1)
            hop = round(abs(math.sin(turn * 2 + n))) if n == 1 else 0
            person(d, x + 7, y - 1 - hop, name, "dance", i)
            pop(d, name, x + 4, y - 17 - hop, WHITE)
        flag(d, 0, 4, i)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, turns((f"{m['kind']} RESULT", m["where"] or "WHAT A RACE!"), i), 57, SUN)

    # during the race: the first five
    def order(im, d, i, turn):
        d.rectangle((0, 0, 63, 9), fill=(220, 30, 50))
        centre(d, (f"LAP {m['lap']}" if m["lap"] and m["kind"] != "QUALI" else m["kind"]), 2, WHITE)
        for n, name in enumerate(top[:5]):
            y = 12 + n * 8
            d.rounded_rectangle((3, y, 60, y + 6), 1, fill=(44, 40, 76))
            d.rectangle((3, y, 9, y + 6), fill=(GOLD, (200, 206, 224), (214, 140, 90), (90, 96, 140), (90, 96, 140))[n])
            write(d, str(n + 1), 5, y + 1, PLUM if n < 3 else WHITE)
            write(d, name, 13, y + 1, WHITE)
            # a little car drives along each line
            x = 28 + (i * 2 + n * 9) % 30
            d.rectangle((x, y + 2, x + 3, y + 3), fill=POP[n])
            d.point((x - 2, y + 3), fill=(150, 150, 180))
        flag(d, 56, 64, i)
    return animate(gradient((26, 24, 66), (70, 40, 110)), podium if post else order)


class Tennis:
    """Singles worth stopping for: players you follow, the big rounds, and top-ten names at the Slams."""
    URL = "https://site.api.espn.com/apis/site/v2/sports/tennis/{}/scoreboard"
    COURTS = {"WIMBLEDON": ((50, 140, 70), (70, 164, 84)), "ROLAND GARROS": ((206, 100, 60), (226, 122, 76)), "FRENCH OPEN": ((206, 100, 60), (226, 122, 76))}
    SHORT = {"AUSTRALIAN OPEN": "AUS OPEN"}

    def __init__(self, cfg):
        self.cfg, self.shows, self.error = cfg, [], ""

    def rank(self, event, c, people):
        """How much this match matters; 0 means leave it out."""
        names = [plain((p.get("athlete") or {}).get("displayName") or "") for p in people]
        if any(f and f in n.split() or f == n for f in map(plain, self.cfg["tennis"]) for n in names if f):
            return 5
        stage = ((c.get("round") or {}).get("displayName") or "").lower()
        final, semi, quarter = stage == "final", stage.startswith("semi"), stage.startswith("quarter")
        if event.get("major"):
            top = min(((p.get("curatedRank") or {}).get("current") or 99) for p in people)
            return 4 if final else 3 if semi else 2 if quarter else 1 if top <= 10 else 0
        return 2 if final else 0

    def poll(self):
        """Look at both tours. Returns the seconds until the next look."""
        found, soonest, bad = {}, 3600, None
        now = time.time()
        for tour in ("atp", "wta"):
            # trouble with one tour should not hide the other
            try:
                code, body, _ = fetch(self.URL.format(tour), limit=40_000_000)
                if code != 200:
                    raise RuntimeError(f"Tennis answered {code}")
                events = json.loads(body).get("events") or []
            except Exception as e:
                bad = e
                continue
            for event in events:
                for group in event.get("groupings") or []:
                    # singles only
                    if not (group.get("grouping") or {}).get("slug", "").endswith("singles"):
                        continue
                    for c in group.get("competitions") or []:
                        try:
                            m = self.read(event, c, now)
                        except (KeyError, IndexError, TypeError, ValueError):
                            continue
                        if m and m["state"] == "pre":
                            soonest = min(soonest, max(60, m["start"] - now))
                        elif m:
                            found[m["id"]] = m
        if bad and not found:
            raise bad
        # Matches that are on come first, then the most important ones. Three will do.
        live = [m for m in found.values() if m["state"] == "in"]
        self.shows = sorted(live or found.values(), key=lambda m: (-m["rank"], -m["start"]))[:3]
        self.error = ""
        # at 90 seconds while somebody plays
        return 90 if live else soonest

    def read(self, event, c, now):
        """One match from the feed, or None if there is nothing to show."""
        status = c["status"]["type"]
        people = c["competitors"]
        start = calendar.timegm(time.strptime(c["date"][:16], "%Y-%m-%dT%H:%M"))
        state = status["state"]
        if len(people) != 2 or not -8 * 3600 < start - now < 86400 or (state == "post" and not status.get("completed")):
            return None  # far away, or an unplayed slot, which the feed marks as cancelled
        rank = self.rank(event, c, people)
        if not rank:
            return None
        sides = []
        for p in sorted(people, key=lambda p: p.get("order") or 9):
            name = plain((p.get("athlete") or {}).get("shortName") or "")
            if name in ("", "TBD"):
                return None
            sides.append({"name": name.split(".", 1)[-1].strip(), "won": bool(p.get("winner")), "sets": [int(s.get("value") or 0) for s in p.get("linescores") or []][:5]})
        title = plain(event.get("shortName") or event.get("name") or "")
        title = self.SHORT.get(title, title)
        while len(title) > 15 and " " in title:
            title = title.rsplit(" ", 1)[0]
        return {"id": c["id"], "rank": rank, "start": start, "state": state, "title": title[:15], "sides": sides,
                "stage": plain((c.get("round") or {}).get("displayName") or "")[:15]}

    def big(self):
        """True if a match is big enough to interrupt the mix."""
        return bool(self.shows and self.shows[0]["state"] == "in" and self.shows[0]["rank"] >= 4)


def scene_tennis_score(m):
    """The sets of one match, and who won."""
    # Each big tournament has the colours of its own court.
    court, lit = next((v for k, v in Tennis.COURTS.items() if k in m["title"]), ((30, 100, 190), (46, 124, 214)))
    over = m["state"] == "post"
    # how many sets have been played
    played = max(len(s["sets"]) for s in m["sides"])
    notes = ([f"{next((s['name'] for s in m['sides'] if s['won']), '')[:10]} WINS!"] if over else [f"LIVE SET {max(1, played)}"]) + ([m["stage"]] if m["stage"] else [])

    def paint(im, d, i, turn):
        # the court and the net
        for k in range(4):
            d.rectangle((k * 16, 34, k * 16 + 15, 54), fill=(court, lit)[k % 2])
        d.line((0, 36, 63, 36), fill=WHITE)
        d.line((0, 53, 63, 53), fill=WHITE)
        for y in range(38, 55):
            for x in (31, 32):
                d.point((x, y), fill=WHITE if y == 38 else (200, 206, 220) if (x + y) % 2 else PLUM)
        # the ball goes back and forth, and bounces once on each side
        t = i % 15 / 15
        x = 6 + 52 * t if i < 15 else 58 - 52 * t
        y = 46 - 9 * math.sin(math.pi * min(1, t / .7)) + 5 * min(1, t / .7) if t < .7 else 51 - 5 * math.sin((t - .7) / .3 * math.pi / 2)
        d.point((x, 52), fill=PLUM)
        d.rectangle((x - 1, y - 1, x + 1, y + 1), fill=(220, 255, 70))
        # a racket on each side
        for px, c in ((3, CORAL), (60, SUN)):
            reach = 1 if (i < 3 or i > 27) == (px < 30) else 0
            d.ellipse((px - 2, 42 - reach, px + 2, 48 - reach), fill=CREAM, outline=c)
        d.rectangle((0, 0, 63, 9), fill=court)
        centre(d, m["title"], 2, WHITE)
        # The names, and the games of each set. The set that is being played pulses.
        for n, s in enumerate(m["sides"]):
            y = 12 + n * 11
            d.rounded_rectangle((1, y, 62, y + 8), 1, fill=(44, 40, 82) if not (over and s["won"]) else (120, 80, 30))
            write(d, s["name"][:7], 3, y + 2, SUN if over and s["won"] else WHITE)
            for k, games in enumerate(s["sets"]):
                other = m["sides"][1 - n]["sets"]
                now_playing = not over and k == played - 1
                ahead = k < len(other) and games > other[k]
                colour = mix(SUN, WHITE, .5 + .5 * math.sin(turn * 2)) if now_playing else WHITE if ahead else (140, 140, 180)
                write(d, str(games), 60 - (played - k) * 6 + 1, y + 2, colour)
        if over:
            confetti(d, i, 3, 14)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, turns(notes, i), 57, SUN)
    out = animate(gradient((22, 20, 60), (40, 40, 96)), paint)
    out.ms = 130
    return out


def shield(d, x, y, side, ours, i=0):
    """A plain shield in the team's colours."""
    try:
        base = tuple(int(side["colour"][k:k + 2], 16) for k in (0, 2, 4))
    except ValueError:
        base = POP[sum(map(ord, side["name"])) % 5]  # no colour given yet
    if sum(base) < 120:
        base = mix(base, WHITE, .3)
    for r in range(18):
        half = 8 if r < 10 else round(8 * math.cos((r - 9) / 9 * math.pi / 2) ** .8)
        d.line((x - half - 1, y + r, x + half + 1, y + r), fill=GOLD if ours else WHITE)
        for q in range(-half, half + 1):
            if ours:
                c = (BLAU, GRANA)[(q + 9) // 3 % 2]
            else:
                c = base if (q + 9) // 6 % 2 else mix(base, WHITE, .25)
            if 0 < r < 17:
                d.point((x + q, y + r), fill=c)
    gleam = i * 2 - 12
    if abs(gleam - 6) < 14:
        for r in range(2, 12):
            q = gleam - r // 2 - 6
            if -7 <= q <= 7:
                d.point((x + q, y + r), fill=WHITE)


def scene_live(m):
    """The whole match at a glance: time, score, scorers, red cards, and the kicks of a shootout."""
    period, half = m.get("period", 0), m["clock"] == "HT"
    minute = short_minute(m["clock"])
    top = "PENALTIES" if period == 5 else "EXTRA TIME HT" if half and period > 2 else "HALF TIME" if half else f"EXTRA TIME {minute}" if period > 2 else f"LIVE {minute}'" if minute else "LIVE"
    # Goals, the newest first, four on a page and at most three pages.
    goals = m.get("every") or []
    newest = goals[::-1]
    pages = [newest[n:n + 4] for n in range(0, len(goals), 4)][:3] or [[]]
    # Our colour is always blue. The other team's is made lighter, so it can be read on green.
    colour = {}
    for k in ("home", "away"):
        c = m[k]["colour"]
        colour[k] = (110, 150, 255) if k == m["ours"] else mix(tuple(int(c[n:n + 2], 16) for n in (0, 2, 4)), WHITE, .55) if re.fullmatch("[0-9a-fA-F]{6}", c) else (255, 190, 150)

    def paint(im, d, i, turn):
        # the grass, the strip on top, the shields and the score
        for k in range(5):
            d.rectangle((0, 33 + k * 7, 63, 39 + k * 7), fill=((20, 66, 44), (24, 76, 50))[k % 2])
        d.rectangle((0, 0, 63, 6), fill=PLUM)
        centre(d, top, 1, SUN)
        shield(d, 9, 8, m["home"], m["ours"] == "home", i)
        shield(d, 54, 8, m["away"], m["ours"] == "away", i)
        text = f"{m['home']['score']}-{m['away']['score']}"
        k = 2 if len(text) < 4 else 1
        pop(d, text, 32 - (len(text) * 4 - 1) * k // 2, 11 if k == 2 else 14, WHITE, k, PLUM)
        # a light that pulses while they play
        if not half:
            d.rectangle((31, 24, 32, 25), fill=mix((90, 20, 50), CORAL, .5 + .5 * math.sin(turn * 2)))
        for k, x in (("home", 4), ("away", 49)):
            write(d, m[k]["name"], x, 27, WHITE)
            for n in range(min(3, m.get("reds", {}).get(k, 0))):  # one little card for each player sent off
                cx = x + 13 + n * 4 if k == "home" else x - 4 - n * 4
                d.rectangle((cx, 27, cx + 2, 31), fill=(240, 40, 50))
        # In a shootout every kick is a block: green when it went in, red when it did not.
        if period == 5:
            if m.get("pens"):
                centre(d, f"{m['pens'][0]}-{m['pens'][1]} ON PENS", 35, SUN)
            for row, k in enumerate(("home", "away")):
                write(d, m[k]["name"], 2, 44 + row * 9, colour[k])
                took = [ok for ours, ok in m.get("kicks", ()) if ours == (k == m["ours"])][-7:]
                for n, ok in enumerate(took):
                    d.rectangle((17 + n * 6, 44 + row * 9, 21 + n * 6, 48 + row * 9), fill=(90, 230, 120) if ok else (240, 60, 70))
            return
        page = pages[(i * 3 // FRAMES - 1) % len(pages)]  # the middle of the loop is what a Pixoo with stills shows first
        # One line for each goal: who, "OG" for an own goal or "P" for a penalty, and when.
        for n, (k, name, at, tag) in enumerate(page):
            y = 35 + n * 7
            d.rectangle((0, y, 1, y + 4), fill=colour[k])
            room = (59 - len(at) * 4) // 4
            write(d, (name[:room - 3].strip() + f" {tag}" if tag else name[:room]).strip(), 4, y, WHITE)
            write(d, at, 64 - len(at) * 4, y, colour[k])
        if not goals:
            centre(d, m["cup"], 40, WHITE)
            centre(d, "NO GOALS YET", 49, SUN)
    out = animate(gradient((14, 18, 60), (40, 50, 120)), paint)
    out.ms = 130
    return out


def scene_moment(m, e):
    """A card, a penalty or a word from the VAR."""
    kind, good = e["kind"], e["ours"]
    # Each kind of moment has its own background.
    back = {"yellow": ((120, 84, 8), (60, 40, 10)), "red": ((120, 14, 30), (50, 8, 24)), "var": ((16, 30, 84), (10, 12, 40))}.get(kind, ((20, 90, 60), (10, 50, 40)))
    # The team and the minute go at the bottom.
    team = m[m["ours"] if good else m["theirs"]]["name"] if good is not None else ""
    foot = f"{team} {e['minute']}'".strip() if e["minute"] else team

    def paint(im, d, i, turn):
        lift = round(math.sin(turn * 2))
        # the card, with its shadow
        if kind in ("yellow", "red"):
            d.polygon([(24, 6 + lift), (41, 4 + lift), (43, 28 + lift), (26, 30 + lift)], fill=(60, 10, 20) if kind == "red" else (70, 50, 10))
            d.polygon([(23, 4 + lift), (40, 2 + lift), (42, 26 + lift), (25, 28 + lift)], fill=(250, 40, 56) if kind == "red" else (255, 220, 50))
            # the first yellow one, behind it
            if e["big"] == "2ND YELLOW":
                d.polygon([(14, 8 + lift), (22, 7 + lift), (24, 25 + lift), (16, 26 + lift)], fill=(255, 220, 50))
        elif kind == "var":
            # the referee's screen
            d.rounded_rectangle((13, 3, 50, 27), 2, fill=(200, 210, 230))
            d.rectangle((15, 5, 48, 25), fill=(14, 20, 50))
            pop_centre(d, "VAR", 10, mix((120, 220, 255), WHITE, .5 + .5 * math.sin(turn * 2)), 2, (10, 60, 110))
            d.rectangle((28, 28, 35, 30), fill=(200, 210, 230))
        else:
            # a goal with a net, and the ball in it or wide of it
            d.rectangle((12, 4, 13, 26), fill=WHITE)
            d.rectangle((50, 4, 51, 26), fill=WHITE)
            d.rectangle((12, 4, 51, 5), fill=WHITE)
            for q in range(17, 50, 5):
                d.line((q, 6, q, 25), fill=(90, 140, 120))
            for q in range(9, 26, 5):
                d.line((14, q, 49, q), fill=(90, 140, 120))
            bx, by = (56, 10) if kind == "missed" and "MISS" in e["big"] else (32, 21 + lift)
            d.ellipse((bx - 3, by - 3, bx + 3, by + 3), fill=WHITE)
            d.point((bx, by), fill=PLUM)
            if "SAVED" in e["big"]:  # a pair of gloves on the ball
                d.rectangle((bx - 7, by - 3, bx - 4, by + 3), fill=SUN)
                d.rectangle((bx + 4, by - 3, bx + 7, by + 3), fill=SUN)
        d.rectangle((0, 33, 63, 63), fill=PLUM)
        pop_centre(d, e["big"], 36, SUN, 1, (0, 0, 0))
        if e["who"]:
            centre(d, e["who"], 45, WHITE)
        centre(d, foot, 55 if e["who"] else 50, (110, 150, 255) if good else (255, 190, 150))
    out = animate(gradient(*back), paint)
    out.ms = 100
    return out


def scene_match(m, phase):
    """The football match: before, during and after."""
    if phase == "live":
        return scene_live(m)
    # Who won? After penalties the shootout decides.
    home, away, ours, theirs = m["home"], m["away"], m[m["ours"]], m[m["theirs"]]
    won, lost = ours["score"] > theirs["score"], ours["score"] < theirs["score"]
    if m.get("pens") and not won and not lost:
        us, them = m["pens"] if m["ours"] == "home" else m["pens"][::-1]
        won, lost = us > them, us < them
    if phase == "over":
        notes = ["VISCA BARCA!" if won else "NEXT TIME..." if lost else "A POINT EACH", "FULL TIME"]
        if m.get("pens"):
            notes.insert(0, f"{m['pens'][0]}-{m['pens'][1]} ON PENS")
    else:
        left = max(0, m["kick"] - time.time())
        local = time.localtime(m["kick"])
        notes = [f"IN {int(left // 3600)}H{int(left % 3600 // 60):02d}M" if left >= 60 else "KICKOFF!",
                 time.strftime("%a %I:%M%p", local).upper().replace(" 0", " "), m["cup"]]

    def paint(im, d, i, turn):
        # the pitch, the floodlights and the shields
        for k in range(3):
            d.rectangle((0, 38 + k * 6, 63, 43 + k * 6), fill=((60, 170, 90), (74, 190, 102))[k % 2])
        d.arc((16, 44, 48, 70), 180, 360, fill=(190, 240, 200))
        for x in (6, 57):
            for r in (6, 4, 2):
                d.ellipse((x - r, 2 - r // 2, x + r, 2 + r // 2), fill=mix((30, 40, 100), (255, 255, 224), (8 - r) / 6))
        lift = round(math.sin(turn)) if phase != "over" else 0
        shield(d, 13, 6 + lift, home, m["ours"] == "home", i)
        shield(d, 50, 6 - lift, away, m["ours"] == "away", i)
        write(d, home["name"], 8, 28, WHITE)
        write(d, away["name"], 45, 28, WHITE)
        # before the match a bouncing ball, and afterwards the score
        if phase == "today":
            pop_centre(d, "V", 12, GOLD, 2, PLUM)
            bx, by = 32, 50 - abs(math.sin(turn * 2)) * 9
            d.ellipse((bx - 4, 53, bx + 4, 55), fill=(46, 140, 74))
            d.ellipse((bx - 4, by - 4, bx + 4, by + 4), fill=WHITE)
            for a in range(3):
                q = turn + a * TURN / 3
                d.rectangle((bx + 2.4 * math.cos(q), by + 2.4 * math.sin(q), bx + 2.4 * math.cos(q) + 1, by + 2.4 * math.sin(q) + 1), fill=PLUM)
        else:
            text = f"{home['score']}-{away['score']}"
            k = 3 if len(text) <= 5 else 2
            x = (64 - (len(text) * 4 - 1) * k) // 2
            pop(d, text, x, 37, WHITE, k, PLUM)
        # won: confetti in the club's colours. Lost: a small cloud with rain
        if phase == "over" and won:
            for n in range(26):
                x, y = (n * 29 + 7) % 64, (n * 17 + i * 64 * (1 + n % 2) // FRAMES) % 64
                d.rectangle((x, y, x + (n + i // 4) % 2, y + 1), fill=(BLAU, GRANA, GOLD)[n % 3])
        elif phase == "over" and lost:
            cloud(d, 25, 8, 1, (150, 160, 200))
            fall(d, i, {"sky": "rain"}, (22, 12, 42, 34))
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, turns(notes, i), 57, SUN)
    out = animate(gradient((14, 18, 60), (40, 50, 120)), paint)
    out.ms = 170 if len(notes) > 2 else 130
    return out


def scene_goal(m):
    """The goal scene, with who scored and the new score."""
    name, minute = m["goals"][-1] if m["goals"] else ("", "")
    line = f"{name[:10]} {minute}".strip() or "BARCA SCORE!"
    out = fun_barca_goal(None)
    for i, im in enumerate(out):
        if i >= 13:
            d = ImageDraw.Draw(im)
            d.rectangle((0, 55, 63, 63), fill=PLUM)
            centre(d, line if i < 23 else f"{m['home']['name']} {m['home']['score']}-{m['away']['score']} {m['away']['name']}", 57, GOLD)
    out.ms = 130
    return out


# ---------- the living house ----------
# A house cut open, with the people who are home, guests at a party, and a cat with plans of its own.
def accent_of(cover):
    """The most colourful part of an album cover, brightened."""
    c = max(cover.resize((8, 8), Image.BOX).getdata(), key=lambda c: (max(c) - min(c)) * 2 + max(c))
    return mix((0, 0, 0), c, min(3, 255 / max(1, *c)))


def person(d, x, feet, name, pose="stand", i=0, light=1.0):
    """Somebody five pixels wide. The same name always gets the same look."""
    # The name starts the random numbers, so the same name always gives the same choices.
    rnd = random.Random("look" + name)
    skin = rnd.choice(((255, 214, 176), (240, 186, 140), (198, 134, 92), (140, 88, 60), (96, 60, 44)))
    hair = rnd.choice(((50, 30, 40), (112, 62, 40), (190, 110, 50), (240, 200, 100), (170, 60, 60), (90, 80, 100)))
    shirt, legs = rnd.choice(POP + ((90, 110, 240), CREAM)), rnd.choice((PLUM, (50, 70, 130), (120, 70, 90)))
    skin, hair, shirt, legs = (mix((18, 16, 50), c, light) for c in (skin, hair, shirt, legs))
    long_hair, step = rnd.random() < .5, i // 3 % 2
    # dancers hop, and somebody who sits is lower
    if pose == "dance":
        feet -= (i // 3 + len(name)) % 2
    drop = 2 if pose == "sit" else 0
    top = feet - 9 + drop
    # hair, face and shirt
    d.rectangle((x + 1, top, x + 3, top + 1), fill=hair)
    d.rectangle((x + 1, top + 1, x + 3, top + 2), fill=skin)
    d.point((x + 1, top + 1), fill=hair)
    if long_hair:
        d.line((x, top + 1, x, top + 3), fill=hair)
    d.rectangle((x + 1, top + 3, x + 3, top + 6), fill=shirt)
    # arms
    if pose == "dance":
        up = (i // 3 + len(name)) % 2
        d.line((x, top + 3, x, top + 1 if up else top + 5), fill=skin)
        d.line((x + 4, top + 3, x + 4, top + 5 if up else top + 1), fill=skin)
    elif pose == "wave":
        d.line((x + 4, top + 3, x + 4 + (i // 3 % 2), top), fill=skin)
        d.line((x, top + 3, x, top + 5), fill=skin)
    else:
        d.point((x, top + 4), fill=skin)
        d.point((x + 4, top + 4), fill=skin)
    # legs
    if pose == "sit":
        d.line((x + 1, feet - 0, x + 5, feet - 0), fill=legs)
    elif pose == "walk" and step:
        d.line((x + 1, top + 7, x, feet), fill=legs)
        d.line((x + 3, top + 7, x + 4, feet), fill=legs)
    else:
        d.line((x + 1, top + 7, x + 1, feet), fill=legs)
        d.line((x + 3, top + 7, x + 3, feet), fill=legs)


def small_cat(d, x, feet, i, flip=False, run=False, light=1.0):
    """The cat of the house, standing on line `feet`."""
    fur = mix((18, 16, 50), (255, 170, 80), light)
    rows = (("......#.#", "......###", "#.....###", ".#######.", "..#####..", ("..#...#.." if i // 2 % 2 else ".#.....#.") if run else "..#.#.#.."))
    for j, row in enumerate(rows):
        row = row[::-1] if flip else row
        for k, c in enumerate(row):
            if c == "#":
                d.point((x + k, feet - 5 + j), fill=fur)


def small_dog(d, x, feet, i, flip=False):
    """A visiting dog."""
    rows = ("........wbw", "w.......www", ".w......bwwk", ".wwbbwwwbw..", "..wwbwwwww..", "..wwwwwww...", "..w.w..w.w.." if i // 2 % 2 else ".w..w.w...w.")
    ink = {"w": WOOL, "b": SPOT, "k": PLUM}
    sprite(d, [r.ljust(12, ".")[::-1] if flip else r for r in rows], x - 6, feet - 6 - i // 2 % 2, ink)


CAPERS = ("roof", "butterfly", "ufo", "fish", "sofa", "dog")


def scene_house(w, family, guests=(), accent=None, song="", arrival=None, birthday="", caper="roof"):
    """Your home, cut open like a doll's house. `accent` is set while music plays."""
    hour, (month, day) = w["hour"], w["day"]
    _, dark = sky_at(hour, 64)
    grey = w["sky"] in ("rain", "storm", "snow", "fog", "cloud")
    back = gradient(*weather_sky({**w, "night": dark})) if grey else sky_at(hour, 58)[0]
    family = ["host one", "host two"] if family is None else [n for n in list(family)[:4] if n != arrival]
    party = bool(accent)
    asleep = (hour < 6 or hour >= 23.5) and not party and not guests and not arrival
    morning, dinner = 6 <= hour < 10, 17.5 <= hour < 20.5
    december, october = month == 12, month == 10 and day >= 10
    light = .45 if asleep else 1.0
    puff = mix(back.getpixel((0, 8)), WHITE, .15 if dark else .6)

    # Who is where: (x, floor, name, pose)
    crowd, spots = [], []
    if not asleep:
        up, down = 33, 52
        if party:
            places = [(46, down), (38, down), (52, down), (40, up), (48, up), (12, down), (20, up), (24, down), (10, up), (33, down), (54, up), (17, down)]
            crowd = [(x, y, n, "dance") for (x, y), n in zip(places, family + list(guests)[-8:])]
        else:
            jobs = ([(13, down, "wave"), (0, 53, "water"), (22, down, "stand"), (22, up, "wave")] if morning else
                    [(13, down, "wave"), (22, down, "stand"), (41, down - 1, "sit"), (47, down - 1, "sit")] if dinner else
                    [(41, down - 1, "sit"), (39, up, "stand"), (47, down - 1, "sit"), (13, down, "stand")])
            crowd = [(x, y, n, p) for (x, y, p), n in zip(jobs, family)]
            spots = [(27 if december else 33, down), (22, up), (53, up), (17, down), (12, up), (54, down), (46, up), (18, up)]
            crowd += [(x, y, n, "wave" if k % 2 else "stand") for k, ((x, y), n) in enumerate(zip(spots, reversed(guests)))]
    lines = []
    if birthday:
        lines.append(bday(birthday))
    if arrival:
        lines = [f"{plain(arrival)[:10]} IS IN!"] + lines
    elif caper == "fish":
        lines.append("HEY! MY FISH!")
    elif caper == "ufo":
        lines.append("CATS GONE AGAIN")
    elif caper == "dog" and not asleep:
        lines.append(plain(f"{OURS['dog']} IS HERE!"))
    if asleep:
        lines.append("SHHH... SLEEPY")
    elif party and not arrival:
        lines.append(plain(song)[:16].strip() or "DANCE PARTY")
    if guests and not arrival:
        lines.append(f"{len(guests)} GUEST{'S' if len(guests) > 1 else ''} HERE")
    if not lines:
        lines.append("GOOD MORNING" if morning else "WHATS COOKING?" if dinner else "HOME SWEET HOME")
    lines = lines[:2]

    def paint(im, d, i, turn):
        beat = .5 + .5 * math.sin(turn * 2)
        if dark and not grey:
            stars(d, i, 24)
        for x in (-64, 0, 64):
            cloud(d, x + i * 64 / FRAMES + 6, 5, 1, puff)
        if not grey and not asleep:
            fly = i / FRAMES * 88 - 12
            if dark:  # a shooting star, or a balloon by day
                d.line((fly * 1.4, 2 + fly / 8, fly * 1.4 - 7, 1 + fly / 8), fill=CREAM)
            else:
                d.ellipse((60 - fly, 1, 68 - fly, 9), fill=SUN)
                d.line((64 - fly, 1, 64 - fly, 9), fill=CORAL, width=2)
                d.rectangle((63 - fly, 11, 65 - fly, 12), fill=(150, 90, 60))
        d.rectangle((0, 53, 63, 55), fill=(40, 104, 84) if dark else (96, 196, 110))
        d.line((9, 5, 9, 16), fill=CREAM)  # club flag
        for q in range(8):
            y = 5 + round(math.sin(turn * 2 - q * .8) * 1.6)
            d.line((8 - q, y, 8 - q, y + 4), fill=(BLAU, GRANA)[q // 2 % 2])
        # Roof and attic
        d.rectangle((45, 5, 48, 14), fill=(170, 74, 84))
        if not asleep:
            for k in range(3):
                q = (i / FRAMES + k / 3) % 1
                x, y, r = 46 + 3 * math.sin(q * 6), 5 - q * 7, 1 + 2 * q
                d.ellipse((x - r, y - r, x + r, y + r), fill=mix(puff, WHITE, .3))
        d.polygon([(4, 18), (32, 4), (59, 18)], fill=(176, 60, 80) if dark else CORAL)
        if w["sky"] == "snow":
            d.line([(4, 18), (32, 4), (59, 18)], fill=WHITE, width=2)
        d.ellipse((29, 9, 35, 15), fill=CREAM)
        d.ellipse((30, 10, 34, 14), fill=mix(PLUM, SUN, 0 if asleep else .9))
        # Rooms
        d.rectangle((7, 19, 57, 53), fill=CREAM if not dark else (206, 190, 210))
        for n, (x0, y0, x1, y1, wall) in enumerate(((9, 20, 31, 34, (190, 160, 240)), (33, 20, 55, 34, (130, 214, 210)),
                                                    (9, 36, 31, 53, (255, 210, 130)), (33, 36, 55, 53, (255, 170, 180)))):
            if asleep:
                wall = mix((22, 20, 60), wall, .2)
            elif party:  # one slow swell per loop, each room in turn
                wall = mix(mix(accent, PLUM, .35), mix(accent, WHITE, .35), .5 + .5 * math.sin(turn + n * 1.6))
            elif dark:
                wall = mix(wall, (255, 190, 90), .25)
            d.rectangle((x0, y0, x1, y1), fill=wall)
        shade = lambda c: mix((18, 16, 50), c, light)
        # Bedroom
        d.rectangle((10, 30, 20, 32), fill=shade(CORAL))
        d.rectangle((10, 28, 12, 30), fill=shade(WHITE))
        d.line((10, 33, 10, 34), fill=shade(PLUM))
        d.line((20, 33, 20, 34), fill=shade(PLUM))
        d.rectangle((24, 22, 29, 27), fill=shade(WHITE))
        d.rectangle((25, 23, 28, 26), fill=mix(back.getpixel((0, 6)), WHITE, 0 if dark else .3))
        # Study: books and a plant
        for n in range(7):
            d.line((35 + n, 23 + n % 3 % 2, 35 + n, 26), fill=shade(POP[n % 5]))
        d.line((34, 27, 42, 27), fill=shade((150, 90, 70)))
        d.rectangle((51, 31, 54, 34), fill=shade(CORAL))
        d.ellipse((50, 25 + round(math.sin(turn) * .5), 55, 31), fill=shade((60, 180, 110)))
        # Kitchen
        d.rectangle((9, 46, 11, 52), fill=shade(WHITE))
        d.rectangle((25, 45, 31, 52), fill=shade(AQUA))
        d.rectangle((26, 47, 30, 50), fill=shade(PLUM if not dinner else SUN))
        if morning or dinner:
            d.rectangle((26, 43, 29, 44), fill=PLUM)
            for k in range(4):
                d.point((27 + round(math.sin(turn * 2 - k)), 42 - k), fill=WHITE)
        # Living room: the wall has a tiny Pixoo on it, of course
        d.rectangle((48, 38, 54, 44), fill=PLUM)
        for n in range(9):
            c = POP[(n * 2 + i // 6) % 5] if not asleep else (40, 36, 80)
            d.rectangle((49 + n % 3 * 2 - (n % 3 == 2), 39 + n // 3 * 2 - (n // 3 == 2), 49 + n % 3 * 2, 39 + n // 3 * 2), fill=c)
        if party:
            d.line((40, 36, 40, 38), fill=PLUM)
            d.ellipse((38, 38, 42, 42), fill=mix((200, 210, 240), WHITE, beat))
            for n in range(6):
                a = turn + n
                d.point((40 + round(8 * math.cos(a)), 42 + round(5 * math.sin(a * 2))), fill=WHITE)
        else:
            d.rounded_rectangle((38, 47, 53, 52), 2, fill=shade((120, 90, 210)))
            d.rectangle((40, 49, 51, 52), fill=shade((160, 130, 240)))
        if december:
            for k in range(3):
                d.polygon([(35, 40 + k * 3), (33, 44 + k * 3), (37, 44 + k * 3)], fill=shade((40, 160, 100)))
            d.point((35, 40), fill=SUN)
            for k in range(4):
                d.point((34 + k * 3 % 4, 44 + k * 2), fill=shade(POP[(k + i // 8) % 5]))
        for x in (32,):
            d.line((x, 19, x, 53), fill=CREAM if not dark else (206, 190, 210))
        d.line((7, 35, 57, 35), fill=CREAM if not dark else (206, 190, 210))
        # People
        if asleep:
            person_light = .6
            for n, name in enumerate(family[:2]):
                rnd = random.Random("look" + name)
                skin = rnd.choice(((255, 214, 176), (240, 186, 140), (198, 134, 92), (140, 88, 60), (96, 60, 44)))
                d.rectangle((11 + n * 3, 28, 12 + n * 3, 29), fill=mix((18, 16, 50), skin, person_light))
            for k in range(2):
                q = (i / FRAMES + k / 2) % 1
                write(d, "Z", 17 + round(q * 4), round(27 - q * 6), mix(WHITE, (60, 56, 120), q))
        for n, (x, floor, name, pose) in enumerate(crowd):
            if pose in ("stand", "wave"):  # nobody stands still at home: a few steps each way, within the room
                x, pose = max(10 if x < 32 else 34, min(26 if x < 32 else 50, x + round(7 * math.sin(turn + n * 2)))), "walk" if abs(math.cos(turn + n * 2)) > .5 else pose
            elif pose == "sit":
                floor -= round(2 * abs(math.sin(turn + n)))
            if pose == "water":
                person(d, x, floor, name, "stand", i)
                d.rectangle((x + 5, floor - 6, x + 6, floor - 5), fill=AQUA)
                for k in range(3):
                    q = (i / 10 + k / 3) % 1
                    d.point((x + 7, floor - 5 + round(q * 5)), fill=(190, 230, 255))
            else:
                person(d, x, floor, name, pose, i)
        for n, (x, c) in enumerate(((2, BUBBLE), (60, SUN), (62, CORAL))):  # garden flowers
            d.line((x, 51, x, 53), fill=(40, 140, 90))
            d.rectangle((x - 1, 49 + round(math.sin(turn + n) * .5), x + 1, 50), fill=c)
        if october:
            d.ellipse((57, 48, 63, 53), fill=(255, 130, 44))
            d.point((59, 50), fill=SUN)
            d.point((61, 50), fill=SUN)
        if december:  # lights along the roof
            for k in range(14):
                q = k / 13
                x, y = 4 + q * 55, 18 - (1 - abs(q * 2 - 1)) * 13.5
                d.rectangle((x, y, x + 1, y + 1), fill=POP[(k + i * 4 // FRAMES) % 5])
        if birthday:
            for n, x in enumerate((2, 8, 56, 62)):
                y = 30 + n % 2 * 5 + round(math.sin(turn + n * 2))
                d.line((x, y + 3, x, y + 9), fill=CREAM)
                d.ellipse((x - 2, y - 3, x + 2, y + 3), fill=POP[n])
            d.rectangle((25, 40, 31, 44), fill=BUBBLE)
            d.line((25, 41, 31, 41), fill=WHITE)
            d.line((28, 38, 28, 39), fill=mix(SUN, CORAL, beat))
        if arrival:  # up the path, through the side of the house, and a wave
            t = i / FRAMES
            if t < .5:
                person(d, round(66 - t * 2 * 24), 52, arrival, "walk", i)
            else:
                person(d, 42, 52, arrival, "wave", i)
                heart(d, 43, 39 - i % 4 // 2, CORAL)
        # The secret life of the cat
        if asleep and caper in ("butterfly", "sofa"):
            small_cat(d, 14, 26, 0, light=.7)
        elif caper == "butterfly":
            x = 32 + 38 * math.sin(turn)
            going_left = math.cos(turn) < 0
            small_cat(d, round(x) - 4, 54, i, going_left, True)
            bx, by = x + (-8 if going_left else 8), 44 + 3 * math.sin(turn * 5)
            d.rectangle((bx - 1 - i // 2 % 2, by - 1, bx + 1 + i // 2 % 2, by), fill=BUBBLE if i // 2 % 2 else WHITE)
        elif caper == "ufo":
            x = round(-14 + i * 92 / FRAMES)
            y = 6 + round(2 * math.sin(turn * 2))
            beam = Image.new("L", (64, 64))
            ImageDraw.Draw(beam).polygon([(x - 2, y + 3), (x + 2, y + 3), (x + 7, y + 15), (x - 7, y + 15)], fill=120)
            im.paste((255, 244, 150), (0, 0), beam)
            small_cat(d, x - 4, y + 12, i, light=1)
            d.ellipse((x - 3, y - 4, x + 3, y + 2), fill=(170, 240, 255))
            d.ellipse((x - 8, y - 1, x + 8, y + 3), fill=(190, 170, 230))
            for n in range(3):
                d.point((x - 5 + n * 5, y + 1), fill=POP[(n + i // 3) % 5])
        elif caper == "fish":
            x = round(72 - i * 88 / FRAMES)
            small_cat(d, x, 54, i, True, True)
            sprite(d, ("oo.o", "oooo", "oo.o"), x - 4, 49, {"o": (255, 134, 50)})
        elif caper == "dog" and not asleep:  # the cat keeps to the roof
            small_cat(d, 16, 10, i)
            x = 31 + 34 * math.sin(turn)
            small_dog(d, round(x), 54, i, math.cos(turn) < 0)
        elif caper == "sofa" and not party:
            small_cat(d, 43, 47, 0)
        else:
            x = 13 + round(9 * math.sin(turn))  # up and down the roof
            small_cat(d, x, 17 - x // 2, i, math.cos(turn) < 0, True)
        fall(d, i, w, (0, 0, 63, 18))
        fall(d, i, w, (0, 19, 6, 53))
        fall(d, i, w, (58, 19, 63, 53))
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, turns(lines, i), 57, SUN)
    out = animate(back, paint)
    out.ms = 130
    return out


# ---------- the daily routine ----------
# What the wall shows from waking up to going dark.
def scene_sunrise(name=""):
    """Good morning, or happy birthday."""
    today = plain(time.strftime("%A", time.localtime()))
    lines = [bday(name) if name else "GOOD MORNING", f"HAPPY {today}"[:16]]

    def paint(im, d, i, turn):
        # The sun comes up, smiles for a while, and goes down before the loop starts again.
        rise = 34 - 10 * math.sin(min(1, i / 14) * math.pi / 2) if i < 24 else 24 + (i - 24) * 1.7
        # its beams
        for ray in range(14):
            a = TURN * (ray + i / FRAMES) / 14
            d.polygon([(32, rise)] + [(32 + 70 * math.cos(a + e), rise + 70 * math.sin(a + e)) for e in (0, .22)], fill=(255, 206, 130))
        d.ellipse((17, rise - 15, 47, rise + 15), fill=SUN)
        d.ellipse((20, rise - 12, 44, rise + 12), fill=(255, 232, 120))
        # a face that wakes up, and blinks once
        blink = i in (17, 18)
        for x in (25, 36):
            if blink or i < 6:
                d.line((x, rise - 1, x + 3, rise - 1), fill=PLUM)
            else:
                d.rectangle((x, rise - 3, x + 2, rise), fill=PLUM)
        d.arc((26, rise - 1, 38, rise + 8), 10, 170, fill=PLUM)
        for x in (21, 40):
            d.line((x, rise + 3, x + 2, rise + 3), fill=CORAL)
        for x in (-60, 0, 60):
            cloud(d, x + i * 2 + 5, 8, .8, WHITE)
        # three hills, then birds
        for x, y, r, c in ((8, 62, 24, (110, 214, 130)), (54, 64, 26, (84, 196, 120)), (32, 72, 26, (130, 226, 146))):
            d.ellipse((x - r, y - r, x + r, y + r), fill=c)
        for n in range(3):
            x = (n * 27 + i * 64 // FRAMES) % 76 - 6
            up = (i // 3 + n) % 2
            sprite(d, ("#...#", ".#.#.", "..#..") if up else (".....", "##.##", "..#.."), x, 14 + n * 5, {"#": PLUM})
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, turns(lines, i), 57, SUN)
    return animate(gradient((255, 170, 150), (255, 220, 150)), paint)


def scene_forecast(w):
    """Today at a glance, with one useful tip."""
    top, low = weather_sky({**w, "night": False})
    sky, wet, hot = w["sky"], w.get("wet") or 0, w["c"]
    if not w["known"]:
        return scene_message("Set your location")
    # One tip: the first of these that fits.
    tip = ("SNOW BOOTS!" if sky == "snow" else "TAKE UMBRELLA!" if sky in ("rain", "storm") or wet >= 50 else "GRAB A COAT" if hot < 7 else
           "SUNSCREEN DAY" if hot >= 26 else "HOLD YOUR HAT!" if sky == "wind" else "NICE DAY OUT" if sky == "clear" else "LIGHT JACKET" if hot < 16 else "ENJOY TODAY")
    notes = [tip]
    if w.get("high") is not None:
        notes.append(f"HIGH {w['high']} LOW {w['low']}")

    def paint(im, d, i, turn):
        # the sun, and in front of it a cloud with whatever falls from it
        if sky in ("clear", "wind"):
            for k in range(8):
                a = TURN * (k + i / FRAMES) / 8
                d.line((32 + 14 * math.cos(a), 16 + 14 * math.sin(a), 32 + 17 * math.cos(a), 16 + 17 * math.sin(a)), fill=SUN, width=2)
            d.ellipse((21, 5, 43, 27), fill=SUN)
            d.ellipse((24, 8, 40, 24), fill=(255, 232, 120))
        if sky != "clear":
            sway = round(2 * math.sin(turn))
            cloud(d, 21 + sway, 17, 2, mix(WHITE, top, .25) if sky in ("rain", "storm") else WHITE)
            if sky == "storm" and 4 <= i <= 9:
                d.line([(34, 23), (29, 30), (34, 30), (29, 37)], fill=SUN, width=2)
            fall(d, i, w, (10, 24, 54, 34))
            if sky == "wind":
                for n in range(3):
                    x = (n * 21 + i * 64 // FRAMES) % 64
                    d.line((x, 26 + n * 3, x + 9, 26 + n * 3), fill=WHITE)
            if sky == "fog":
                for n in range(3):
                    d.line((12 + round(3 * math.sin(turn + n)), 27 + n * 3, 50 + round(3 * math.sin(turn + n)), 27 + n * 3), fill=WHITE)
        # the temperature, as large as it fits
        text = f"{w['temp']}{w['unit']}"
        pop_centre(d, text, 37, WHITE, 3 if len(text) <= 4 else 2)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, turns(notes, i), 57, SUN)
    return animate(gradient(top, low), paint)


def fun_brush_teeth(w):
    """Two minutes, please."""
    def paint(im, d, i, turn):
        # bathroom tiles and a mirror
        for y in range(0, 64, 8):
            for x in range(0, 64, 8):
                d.rectangle((x, y, x + 6, y + 6), fill=(150, 226, 232) if (x + y) // 8 % 2 else (134, 214, 224))
        d.rounded_rectangle((6, 3, 57, 52), 6, fill=CREAM)
        d.rounded_rectangle((9, 6, 54, 49), 5, fill=(196, 240, 250))
        d.line((13, 18, 21, 10), fill=WHITE, width=2)
        skin, bob = (240, 186, 140), round(math.sin(turn * 2))
        # somebody who is not quite awake
        d.rectangle((22, 42 + bob, 42, 49), fill=CORAL)
        d.ellipse((18, 14 + bob, 46, 44 + bob), fill=skin)
        for x, y, r in ((22, 15, 5), (30, 11, 6), (39, 13, 6), (44, 19, 4), (19, 21, 3)):  # bed hair
            d.ellipse((x - r, y - r + bob, x + r, y + r + bob), fill=(112, 62, 40))
        for x in (25, 36):
            if i % 15 in (12, 13):
                d.line((x, 26 + bob, x + 3, 26 + bob), fill=PLUM)
            else:
                d.ellipse((x, 23 + bob, x + 3, 28 + bob), fill=PLUM)
        # teeth, a brush and foam
        d.rounded_rectangle((25, 33 + bob, 39, 39 + bob), 2, fill=PLUM)
        d.rectangle((26, 34 + bob, 38, 37 + bob), fill=WHITE)
        scrub = round(4 * math.sin(turn * 5))
        d.rectangle((29 + scrub, 33 + bob, 36 + scrub, 35 + bob), fill=AQUA)
        d.line((36 + scrub, 36 + bob, 58, 41 + bob), fill=BUBBLE, width=2)
        for n in range(6):
            r = 1 + (i // 3 + n) % 2
            x, y = 24 + n * 3, 38 + bob + n % 2 * 2
            d.ellipse((x - r, y - r, x + r, y + r), fill=WHITE)
        # bubbles float up
        for n in range(5):
            t = (i / FRAMES + n / 5) % 1
            x, y = 12 + n * 9 + 3 * math.sin(t * 7), 46 - t * 40
            d.ellipse((x - 2, y - 2, x + 2, y + 2), outline=WHITE)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, "SCRUB SCRUB!" if i < 15 else "TWO MINUTES!", 57, SUN)
    return animate(blank((134, 214, 224))[0], paint)


def fun_stretch(w):
    """Yoga, with the dog showing how a downward dog is done."""
    def paint(im, d, i, turn):
        # a window, and two yoga mats
        d.rounded_rectangle((34, 4, 60, 28), 2, fill=CREAM)
        d.rectangle((36, 6, 58, 26), fill=(255, 220, 150))
        d.ellipse((42, 12, 54, 24), fill=SUN)
        d.line((47, 6, 47, 26), fill=CREAM)
        d.rectangle((0, 46, 63, 54), fill=(200, 140, 110))
        d.polygon([(2, 53), (29, 53), (26, 48), (5, 48)], fill=AQUA)
        d.polygon([(33, 53), (62, 53), (59, 48), (36, 48)], fill=BUBBLE)
        # The legs stay where they are, and everything above leans to the side.
        skin, lean = (198, 134, 92), 5 * math.sin(turn)
        d.line((13, 49, 13, 40), fill=PLUM, width=3)
        d.line((18, 49, 18, 40), fill=PLUM, width=3)
        d.line((15.5, 40, 15.5 + lean * .5, 30), fill=CORAL, width=7)
        hx, hy = 15.5 + lean, 23
        d.ellipse((hx - 4, hy - 4, hx + 4, hy + 4), fill=skin)
        d.pieslice((hx - 5, hy - 6, hx + 5, hy + 4), 180, 360, fill=(50, 30, 40))
        d.point((hx - 1, hy + 1), fill=PLUM)
        d.point((hx + 2, hy + 1), fill=PLUM)
        for s in (-1, 1):
            d.line([(15.5 + lean * .5 + s * 3, 29), (hx + s * 6, 21), (hx + lean * .8 + s, 12)], fill=skin, width=2)
        # The dog: front paws and head low, back high.
        push = round(1.5 * math.sin(turn))
        for x, y0 in ((40, 42), (43, 42)):
            d.line((x, y0, x - 3, 51), fill=WOOL, width=3)
        for x in (54, 57):
            d.line((x, 38, x, 51), fill=WOOL_SHADE if x == 54 else WOOL, width=3)
        curls(d, ((56, 34 - push, 5), (52, 37 - push, 5), (47, 41, 5), (43, 43, 4)), WOOL)
        d.ellipse((50, 34 - push, 55, 38 - push), fill=SPOT)
        wag = round(3 * math.sin(turn * 4))
        d.line((59, 31 - push, 61 + wag // 3, 25 - push), fill=WOOL, width=2)
        curls(d, ((61 + wag // 2, 24 - push, 2),), WOOL)
        curls(d, ((38, 46, 4),), WOOL)
        curls(d, ((41, 46, 2),), SPOT)
        d.point((36, 46), fill=PLUM)
        d.rectangle((33, 47, 34, 48), fill=PLUM)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, "BIG STRETCH" if i < 15 else "DOWNWARD DOG", 57, SUN)
    return animate(blank((190, 160, 240))[0], paint)


def fun_make_bed(w):
    """The blanket goes flat, and the day can start."""
    def paint(im, d, i, turn):
        # wallpaper, a picture on the wall, and the bed
        for x in range(0, 64, 8):
            d.rectangle((x, 0, x + 3, 45), fill=(255, 196, 150))
        d.rounded_rectangle((20, 4, 44, 18), 1, fill=CREAM)
        d.polygon([(22, 16), (30, 8), (36, 14), (39, 11), (42, 16)], fill=MINT)
        d.rectangle((0, 46, 63, 54), fill=(180, 110, 96))
        d.rectangle((4, 22, 8, 50), fill=(150, 90, 70))
        d.rectangle((56, 32, 60, 50), fill=(150, 90, 70))
        d.rectangle((8, 40, 57, 47), fill=WHITE)
        # the pillow gets a pat
        fluff = max(0, math.sin(i / 12 * math.pi)) if i < 12 else 0
        d.rounded_rectangle((9, 31 - fluff * 4, 22, 40 - fluff * 4), 3, fill=WHITE, outline=(214, 220, 240))
        # The blanket flies up and lands flat. It is drawn as 39 upright lines, each as high as the wave is there.
        lift = 13 * math.sin(math.pi * i / 14) if i < 14 else 0
        top = []
        for x in range(20, 59):
            wave = math.sin((x - 20) / 38 * math.pi)
            y = 37 - lift * wave * (1 + .15 * math.sin(x / 3 + i))
            if i >= 14:  # somebody is still under there
                lump = 19 + 26 * (.5 - .5 * math.cos((i - 14) / 16 * TURN))
                y -= 5 * math.exp(-((x - lump - 4) / 4) ** 2)
            top.append((x, y))
        for x, y in top:
            d.line((x, y, x, 48 - (lift * .25)), fill=(AQUA, (90, 220, 214))[x // 5 % 2])
            d.point((x, y), fill=WHITE)
        # and out comes the cat
        if i >= 25 or i < 2:
            for x in (15, 21):
                d.polygon([(x, 33), (x + 1, 29), (x + 3, 33)], fill=(255, 170, 80))
            d.ellipse((14, 31, 25, 40), fill=(255, 170, 80))
            for x in (17, 21):
                d.point((x, 35), fill=PLUM)
            d.point((19, 37), fill=BUBBLE)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, "MAKE THE BED" if i < 14 else "WAIT... CAT?", 57, SUN)
    return animate(blank((255, 208, 166))[0], paint)


def fun_breakfast_pets(w):
    """Two very hungry friends and a bag that is raining breakfast."""
    def paint(im, d, i, turn):
        # kitchen wall and floor
        for y in range(0, 44, 8):
            d.rectangle((0, y, 63, y + 6), fill=(170, 230, 200))
        d.rectangle((0, 44, 63, 54), fill=(250, 214, 160))
        for x in range(0, 64, 8):
            d.rectangle((x, 44 + x // 8 % 2 * 5, x + 7, 48 + x // 8 % 2 * 5), fill=(240, 196, 140))
        # they jump in turn
        up = round(14 * abs(math.sin(turn)))
        cat = round(14 * abs(math.cos(turn)))
        dog(d, 22, 54 - up, i)
        # the cat: tail, body, head, ears, eyes and an open mouth
        fur, y = (255, 170, 80), -cat
        d.line([(62, 50 + y), (63, 42 + y)], fill=(226, 130, 50), width=2)
        d.ellipse((52, 37 + y, 63, 54 + y), fill=fur)
        d.ellipse((48, 28 + y, 61, 40 + y), fill=fur)
        for x in (49, 56):
            d.polygon([(x, 31 + y), (x + 1, 24 + y), (x + 5, 29 + y)], fill=fur)
        for x in (51, 56):
            d.rectangle((x, 33 + y, x + 1, 34 + y), fill=PLUM)
        d.chord((52, 34 + y, 56, 39 + y), 0, 180, fill=CORAL)
        # somebody shakes the bag, and breakfast falls out
        shake = round(3 * math.sin(turn * 2))
        d.polygon([(28 + shake, 0), (48 + shake, 0), (45 + shake, 12), (31 + shake, 12)], fill=AQUA)
        d.rectangle((33 + shake, 3, 43 + shake, 8), fill=WHITE)
        for n in range(11):
            y = 12 + (n * 13 + i * 36 // FRAMES * 1) % 36
            x = 31 + (n * 7) % 15
            d.rectangle((x, y, x + 2, y + 2), fill=(150, 90, 60))
        # the bowl
        d.polygon([(28, 54), (50, 54), (47, 46), (31, 46)], fill=CORAL)
        heart(d, 38, 49, WHITE)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, "BREAKFAST!" if i < FRAMES // 2 else "NOM NOM NOM", 57, SUN)
    return animate(blank((150, 214, 184))[0], paint)


def scene_goodnight():
    """The last thing before the wall goes dark."""
    def paint(im, d, i, turn):
        stars(d, i, 46)
        sway = 1.5 * math.sin(turn)
        # a crescent moon that rocks
        moon = Image.new("L", (64, 64))
        m = ImageDraw.Draw(moon)
        m.ellipse((12, 5 + sway, 52, 45 + sway), fill=255)
        m.ellipse((23, -2 + sway, 59, 34 + sway), fill=0)
        im.paste((255, 240, 180), (0, 0), moon)
        # the cat sleeps on it. It breathes, and its tail hangs down
        fur, y = (255, 170, 80), 35 + sway
        breath = .6 * math.sin(turn)
        d.ellipse((24, y - 7 - breath, 42, y + 3), fill=fur)
        d.ellipse((20, y - 6, 29, y + 2), fill=fur)
        for x in (20, 25):
            d.polygon([(x, y - 4), (x + 1, y - 9), (x + 4, y - 5)], fill=fur)
        d.line((22, y - 2, 23, y - 2), fill=PLUM)
        d.line((26, y - 2, 27, y - 2), fill=PLUM)
        d.line([(41, y - 1), (45, y + 3), (44, y + 8 + sway)], fill=fur, width=2)
        # three Zs float up
        for k in range(3):
            t = (i / FRAMES + k / 3) % 1
            write(d, "Z", 17 - round(t * 8), round(24 - t * 17 + sway), mix(WHITE, (40, 34, 100), t))
        # clouds below
        for x in (-60, 0, 60):
            cloud(d, x + i * 2 + 10, 51, 1, (80, 70, 150))
        d.rectangle((0, 55, 63, 63), fill=(24, 18, 60))
        centre(d, "GOOD NIGHT" if i < 15 else "SLEEP TIGHT", 57, (200, 190, 255))
    return animate(gradient((14, 12, 48), (56, 44, 120)), paint)


# ---------- work, and the days that matter ----------
# Two scenes for work days, and special days from personal.json. The dates of those are never in this file.
SKIN, HAIR, GOLD, MARIGOLD = (206, 146, 104), (40, 26, 34), (255, 206, 90), (255, 150, 30)


def caption(d, i, *lines):
    """A strip along the bottom that takes turns between a few short lines."""
    d.rectangle((0, 55, 63, 63), fill=PLUM)
    centre(d, turns(lines, i), 57, SUN)


MONTHS = ("JAN", "FEB", "MAR", "APR", "MAY", "JUNE", "JULY", "AUG", "SEPT", "OCT", "NOV", "DEC")


def our_day(key):
    """One of our days from personal.json: its date and the words that go with it."""
    return OURS["days"].get(key) or {"date": datetime.date(2020, 1, 1), "text": "", "name": ""}


def since(day):
    """'4 YEARS TODAY!' on the day itself, or the full date on any other day."""
    t = time.localtime()
    n = t.tm_year - day.year
    if (t.tm_mon, t.tm_mday) == (day.month, day.day) and n > 0:
        return f"{n} YEAR{'S' * (n > 1)} TODAY!"
    return f"{MONTHS[day.month - 1]} {day.day} {day.year}"


def big_heart(d, x, y, r, colour):
    """A heart of any size."""
    if r < 1:
        return
    for side in (-1, 1):
        cx = x + side * r * .5
        d.ellipse((cx - r * .56, y - r * .8, cx + r * .56, y + r * .32), fill=colour)
    d.polygon([(x - r * 1.0, y), (x + r * 1.0, y), (x, y + r)], fill=colour)


def hearts_up(d, i, x, y, count=4, rise=34, colours=(CORAL, BUBBLE, WHITE)):
    """Little hearts that float up."""
    for k in range(count):
        t = (i / FRAMES + k / count) % 1
        heart(d, round(x + 7 * math.sin(t * 5 + k * 2.1)) - 1, round(y - t * rise), colours[k % len(colours)])


def head(d, x, y, look, long=False, shades=False, blink=False):
    """A face six pixels wide, looking left (-1) or right (1), with its chin at y."""
    d.rounded_rectangle((x - 3, y - 7, x + 3, y), 2, fill=HAIR)
    if long:
        d.rectangle((x - 3 if look > 0 else x, y - 4, x if look > 0 else x + 3, y + 5), fill=HAIR)
    a, b = (x - 1, x + 3) if look > 0 else (x - 3, x + 1)
    d.rectangle((a, y - 4, b, y), fill=SKIN)
    if shades:
        d.rectangle((a, y - 3, b, y - 2), fill=(16, 14, 26))
        d.point((x + look * 2, y - 3), fill=(150, 170, 220))
    elif not blink:
        d.point((x + look * 2, y - 3), fill=PLUM)
        d.point((x, y - 3), fill=PLUM)
    d.point((x + look, y - 1), fill=(170, 60, 70))


def suited(d, x, feet, look, top, legs, stride=0, reach=0):
    """Somebody in a shirt or suit, standing. `reach` lifts the front arm."""
    d.line((x - 1, feet - 8, x - 1 - stride, feet), fill=legs, width=2)
    d.line((x + 2, feet - 8, x + 2 + stride, feet), fill=mix(legs, (0, 0, 0), .15), width=2)
    d.rounded_rectangle((x - 3, feet - 16, x + 3, feet - 8), 1, fill=top)
    d.line((x + look * 2, feet - 14, x + look * 6, feet - 9 - reach), fill=mix(top, (0, 0, 0), .12), width=2)
    d.point((x + look * 6, feet - 9 - reach), fill=SKIN)
    head(d, x, feet - 17, look)


def dressed(d, x, feet, look, dress, dots=(), stride=0, reach=0, shades=False, sway=0, trim=None):
    """Somebody in a dress. `dots` are flower colours."""
    for side in (-1, 1):
        d.line((x + side * 2, feet - 4, x + side * (2 + stride), feet), fill=SKIN)
    d.rectangle((x - 2, feet - 16, x + 2, feet - 9), fill=dress)
    d.polygon([(x - 2, feet - 10), (x + 2, feet - 10), (x + 5 + sway, feet - 3), (x - 5 + sway, feet - 3)], fill=dress)
    if trim:
        d.line((x - 5 + sway, feet - 3, x + 5 + sway, feet - 3), fill=trim)
    for n, (a, b) in enumerate(((-1, -14), (1, -12), (-2, -8), (2, -7), (0, -5), (-4, -4), (4, -4)) if dots else ()):
        d.point((x + a + (sway if b > -6 else 0), feet + b), fill=dots[n % len(dots)])
    d.line((x + look * 2, feet - 14, x + look * 6, feet - 9 - reach), fill=SKIN)
    head(d, x, feet - 17, look, True, shades)


def fun_camera(w):
    """The security camera has one job, and one cat."""
    def paint(im, d, i, turn):
        x = 26 + round(15 * math.sin(turn))
        left = math.cos(turn) < 0
        eye, green = (32, 19), (90, 240, 170)
        d.polygon([eye, (x - 9, 53), (x + 13, 53)], fill=(58, 82, 112))
        for n in range(3):  # shelves and a plant
            d.rectangle((3, 15 + n * 8, 13, 16 + n * 8), fill=(80, 96, 130))
            for k in range(3):
                d.rectangle((4 + k * 3, 11 + n * 8, 5 + k * 3, 14 + n * 8), fill=POP[(n + k) % 5])
        d.rectangle((54, 45, 59, 52), fill=CORAL)
        for a, b in ((52, 38), (56, 35), (61, 39)):
            d.line((56, 45, a, b), fill=MINT, width=2)
        d.rectangle((0, 53, 63, 63), fill=(38, 46, 70))
        d.rectangle((26, 10, 38, 13), fill=(225, 232, 242))  # the camera
        d.pieslice((23, 4, 41, 23), 0, 180, fill=(245, 248, 252))
        d.ellipse((27, 12, 37, 22), fill=(20, 24, 40))
        look = round(3 * math.sin(turn))
        d.ellipse((30 + look, 15, 34 + look, 19), fill=(70, 130, 240))
        d.point((31 + look, 16), fill=WHITE)
        if i // 5 % 2:
            d.point((25, 14), fill=CORAL)
        small_cat(d, x - 3, 52, i, left, True)
        for a, b, h, v in ((x - 7, 43, 1, 1), (x + 10, 43, -1, 1), (x - 7, 54, 1, -1), (x + 10, 54, -1, -1)):
            d.line((a, b, a + h * 3, b), fill=green)
            d.line((a, b, a, b + v * 3), fill=green)
        write(d, "CAT", min(50, max(1, x - 4)), 36, green)
        centre(d, plain(OURS["signs"][0]), 57, WHITE)
        if i // 8 % 2 == 0:
            d.ellipse((58, 2, 61, 5), fill=(255, 60, 60))
        write(d, "REC", 45, 1, WHITE)
    return animate(gradient((30, 38, 66), (48, 62, 98)), paint)


def fun_office(w):
    """Four tiles drop in over a green hill, and a paperclip says hello."""
    tiles = ((242, 80, 34), (127, 186, 0), (0, 164, 239), (255, 185, 0))

    def paint(im, d, i, turn):
        # clouds and hills
        for x in (-64, 0, 64):
            cloud(d, x + i * 64 // FRAMES + 6, 7, .8, WHITE)
        d.ellipse((-30, 38, 60, 100), fill=(96, 190, 70))
        d.ellipse((10, 42, 110, 110), fill=(70, 166, 64))
        # the tiles fall, bounce a little, and fly off at the end
        for n, c in enumerate(tiles):
            t = i - (n ^ 2) * 3  # the bottom two land first
            drop = -30 if t < 0 else -30 * (1 - t / 5) ** 2 if t < 5 else -3 * math.sin((t - 5) / 4 * math.pi) if t < 9 else 0
            if i > 26:
                drop = -(i - 26) * 14
            x, y = 13 + n % 2 * 13, 9 + n // 2 * 13 + round(drop)
            d.rectangle((x, y, x + 11, y + 11), fill=c)
        # the paperclip: one rounded frame inside another, with eyes
        bob, blink = round(math.sin(turn * 2)), i in (12, 13)
        steel = (110, 122, 150)
        for box in ((46, 21 + bob, 57, 51 + bob), (49, 26 + bob, 55, 46 + bob)):
            d.rounded_rectangle(box, 4, outline=steel, width=2 if box[0] == 46 else 1)
        for x in (45, 53):
            d.ellipse((x, 27 + bob, x + 6, 33 + bob), fill=WHITE)
            if blink:
                d.line((x + 1, 30 + bob, x + 5, 30 + bob), fill=PLUM)
            else:
                d.rectangle((x + 1, 29 + bob, x + 2, 31 + bob), fill=PLUM)
        # what it says
        if 10 < i < 26:
            d.rounded_rectangle((41, 8, 60, 18), 3, fill=CREAM)
            d.polygon([(50, 18), (54, 18), (52, 21)], fill=CREAM)
            write(d, "HI!", 46, 11, PLUM)
        d.rectangle((0, 55, 63, 63), fill=(32, 60, 120))
        centre(d, plain(OURS["signs"][1]), 57, WHITE)
    return animate(gradient((70, 150, 240), (150, 210, 255)), paint)


def scene_met(w=None):
    """Two people walk into the same evening."""
    def paint(im, d, i, turn):
        t = min(1, i / 13)
        for n in range(5):  # fairy lights
            for k in range(4):
                x = n * 14 + k * 3.5
                d.point((x, 9 + 3 * math.sin(k / 4 * math.pi)), fill=SUN if (n + k + i // 5) % 3 else WHITE)
        d.rectangle((0, 46, 63, 54), fill=(150, 72, 130))
        for x in (5, 58):
            d.line((x, 26, x, 47), fill=PLUM)
            d.ellipse((x - 2, 22, x + 2, 26), fill=(255, 236, 150))
        walking = t < 1
        step = (1 if i // 2 % 2 else -1) if walking else 0
        if not walking:
            big_heart(d, 32, 19, 7 + 1.5 * math.sin(turn * 4), CORAL)
        suited(d, round(3 + 21 * t), 52, 1, (90, 130, 240), (50, 56, 96), step, 0 if walking else 2)
        dressed(d, round(60 - 21 * t), 52, -1, SUN, (), step, 0 if walking else 2)
        if not walking:
            hearts_up(d, i, 32, 26, 5, 24)
        caption(d, i, since(our_day("met")["date"]), "THE DAY WE MET")
        if i > 26 or i < 2:  # a heart closes the scene and opens it again
            big_heart(d, 32, 26, (18, 38, 62)[i - 27] if i > 26 else (62, 30)[i], BUBBLE)
    return animate(gradient((86, 60, 160), (230, 100, 160), (255, 170, 130)), paint)


def scene_city_hall(w=None):
    """A city hall wedding, under a big gold-trimmed dome."""
    stone, shade, roof = (236, 228, 214), (188, 178, 172), (96, 124, 146)
    back = gradient((80, 170, 236), (190, 230, 250))
    hall = Image.new("RGBA", (64, 64))
    b = ImageDraw.Draw(hall)
    b.rectangle((0, 32, 63, 46), fill=stone)  # wings
    b.rectangle((0, 30, 63, 32), fill=shade)
    for x in range(2, 64, 5):
        if not 21 <= x <= 41:
            b.rectangle((x, 35, x + 1, 45), fill=shade)
    b.polygon([(19, 31), (32, 25), (45, 31)], fill=stone)
    b.line([(19, 31), (32, 25), (45, 31)], fill=shade)
    b.rectangle((20, 32, 44, 46), fill=stone)
    for x in range(21, 45, 4):
        b.rectangle((x, 33, x + 1, 45), fill=(255, 250, 240))
        b.rectangle((x + 2, 33, x + 2, 45), fill=shade)
    b.rectangle((23, 19, 41, 25), fill=stone)  # drum
    for x in range(24, 42, 3):
        b.line((x, 20, x, 24), fill=shade)
    b.pieslice((22, 6, 42, 32), 180, 360, fill=roof)
    for x in (25, 28, 32, 36, 39):
        b.line((32 + (x - 32) // 3, 7, x, 18), fill=GOLD)
    b.rectangle((22, 18, 42, 19), fill=GOLD)
    b.rectangle((30, 3, 34, 7), fill=GOLD)
    b.line((32, 0, 32, 3), fill=GOLD)
    for n in range(3):  # steps
        b.rectangle((0, 46 + n * 3, 63, 48 + n * 3), fill=mix((214, 206, 200), (170, 162, 166), n / 2))

    def paint(im, d, i, turn):
        for x in (0, 64):
            cloud(d, x + 4 - i / FRAMES * 64, 8, 1, WHITE)
            cloud(d, x + 40 - i / FRAMES * 64, 21, .8, (236, 246, 252))
        im.paste(hall, (0, 0), hall)

        def couple(d):
            together = 1 if 10 < i < 20 else 0
            lift = 3 + round(2 * abs(math.sin(turn)))
            suited(d, 25 + together, 53, 1, (44, 62, 120), (34, 44, 88), 0, lift)
            d.line((26 + together, 37, 26 + together, 40), fill=WHITE)  # shirt front
            for x in (23, 27):  # brown shoes
                d.rectangle((x + together, 52, x + together + 2, 53), fill=(150, 86, 44))
            k, ivory, fold, pink = 40 - together, (255, 246, 222), (226, 208, 178), (255, 96, 160)
            d.line((k + 3, 38, k + 4, 50), fill=fold, width=2)  # the dupatta, over one shoulder
            dressed(d, k, 53, -1, ivory, (), 0, lift)
            d.line((k - 2, 43, k + 2, 43), fill=SKIN)
            d.polygon([(k - 2, 44), (k + 2, 44), (k + 7, 53), (k - 7, 53)], fill=ivory)  # a full lehenga skirt
            for a, b2 in ((-1, -3), (1, 3)):
                d.line((k + a, 46, k + b2, 52), fill=fold)
            for a, b2 in ((-2, 38), (-1, 40), (-2, 42), (-2, 44), (0, 44), (2, 44), (0, 47), (-3, 49), (3, 49), (0, 50)):
                d.point((k + a, b2), fill=pink)
            for a in range(-6, 7, 2):  # beads along the hem, catching the light
                d.point((k + a, 52), fill=WHITE if (a // 2 + i // 3) % 7 == 0 else pink)
            for k, c in enumerate((CORAL, BUBBLE, SUN)):  # flowers held between them
                d.rectangle((31 + k % 2 * 2 - 1, 41 - lift + k, 32 + k % 2 * 2 - 1, 42 - lift + k), fill=c)
        moved(im, 7 * math.sin(turn), -5 * abs(math.sin(turn * 2)), couple)  # a little dance on the steps
        confetti(d, i, 13, 34)
        for n in range(2):  # doves
            x, y = 70 - (i / FRAMES * 84 + n * 26) % 84, 9 + n * 7 + 3 * math.sin(turn * 2 + n)
            sprite(d, ("#...#", "##.##", ".###.") if (i // 3 + n) % 2 else (".....", ".###.", "##.##"), round(x), round(y), {"#": WHITE})
        hearts_up(d, i, 32, 25, 3, 24, (CORAL, BUBBLE, CORAL))
        caption(d, i, since(our_day("court")["date"]), "COURT WEDDING", *filter(None, [our_day("court")["text"]]))
    return animate(back, paint)


def scene_wedding(w=None):
    """The wedding: turns around the fire, on the round white stage in front of the stone villa."""
    red, ivory, orange, cream = (206, 28, 50), (255, 244, 220), (255, 122, 24), (255, 252, 246)
    stone, plaster, slate, glass, dark = (226, 208, 176), (238, 206, 148), (104, 108, 116), (84, 104, 124), (66, 54, 52)
    back = gradient((112, 160, 214), (158, 192, 228), (196, 214, 232))
    b = ImageDraw.Draw(back)
    cloud(b, 1, 9, .7, WHITE)
    for x in (12, 49):  # chimneys
        b.rectangle((x, 9, x + 3, 17), fill=stone)
        b.rectangle((x, 8, x + 3, 9), fill=slate)
    b.polygon([(0, 18), (8, 14), (56, 14), (63, 18)], fill=slate)
    b.rectangle((0, 18, 63, 26), fill=plaster)
    b.rectangle((0, 26, 63, 38), fill=stone)
    b.line((0, 25, 63, 25), fill=(150, 120, 90))  # balcony rail
    for x in (2, 9, 15, 45, 51, 58):
        b.rectangle((x, 20, x + 3, 24), fill=glass)
        b.line((x + 1, 20, x + 1, 24), fill=cream)
    for x in (1, 8, 15, 44, 51, 58):  # arches along the ground floor
        b.rectangle((x, 30, x + 4, 37), fill=(150, 112, 80))
        b.line((x + 1, 29, x + 3, 29), fill=(150, 112, 80))
    b.polygon([(19, 13), (24, 10), (40, 10), (45, 13)], fill=slate)
    b.rectangle((21, 13, 43, 38), fill=mix(stone, WHITE, .3))
    b.line((20, 13, 44, 13), fill=dark)
    for x0, x1, y0, y1 in ((23, 25, 17, 30), (39, 41, 17, 30), (29, 35, 17, 20)):
        b.rectangle((x0, y0, x1, y1), fill=glass)
        b.line((x0 + 1, y0 - 1, x1 - 1, y0 - 1), fill=glass)
        for y in range(y0 + 2, y1, 3):
            b.line((x0, y, x1, y), fill=cream)
    b.rectangle((27, 24, 37, 25), fill=dark)
    b.rectangle((29, 27, 35, 38), fill=dark)
    b.rectangle((0, 38, 63, 54), fill=(196, 146, 108))
    rnd = random.Random(816)

    def blooms(count, x0, x1, y0, y1):
        for _ in range(count):
            x, y = rnd.randint(x0, x1), rnd.randint(y0, y1)
            b.rectangle((x, y, x + 1, y + 1), fill=rnd.choice((MARIGOLD, MARIGOLD, SUN, (240, 116, 30), (70, 120, 60))))
    blooms(46, 6, 56, 37, 40)
    b.ellipse((3, 39, 60, 57), fill=(214, 206, 204))
    b.ellipse((3, 38, 60, 55), fill=cream)
    blooms(34, 0, 7, 41, 53)
    blooms(34, 55, 62, 41, 53)

    def garland(d, x, feet, look):
        """The mundavalya: a string of pearls over the forehead that hangs down both sides of the face."""
        a, c = (x - 1, x + 3) if look > 0 else (x - 3, x + 1)
        y = feet - 17
        for n in range(a, c + 1):
            d.point((n, y - 4), fill=GOLD if n == (a + c) // 2 else WHITE)
        for e in (a, c):
            d.point([(e, y - 2), (e, y)], fill=WHITE)
            d.point((e, y + 1), fill=MARIGOLD)

    def paint(im, d, i, turn):
        for y0, x0, x1, y1 in ((0, 36, 0, 21), (0, 54, 30, 17)):  # strings of lights
            pts = [(x0 + (x1 - x0) * t / 12, y0 + (y1 - y0) * t / 12 + 4 * math.sin(t / 12 * math.pi)) for t in range(13)]
            d.line(pts, fill=(86, 92, 108))
            for n, p in enumerate(pts[1::2]):
                d.point(p, fill=WHITE if (n + i // 4) % 3 else SUN)
        couple = []
        for lag, who in ((0, "groom"), (-1.35, "bride")):
            t = turn + lag
            couple.append((math.sin(t), 32 + round(15 * math.cos(t)), -1 if math.sin(t) > 0 else 1, who))
        spots = {who: (x, 48 + round(4 * y)) for y, x, _, who in couple}

        def one(y, x, look, who):
            feet, step = 48 + round(4 * y), 1 if i // 2 % 2 else -1
            if who == "groom":
                suited(d, x, feet, look, ivory, (214, 192, 150), step)
                d.rectangle((x - 3, feet - 10, x + 3, feet - 6), fill=ivory)  # the long sherwani
                d.line((x - 3, feet - 6, x + 3, feet - 6), fill=GOLD)
                d.line((x + look, feet - 15, x + look, feet - 11), fill=GOLD)
                d.line((x - look * 3, feet - 16, x + look * 3, feet - 9), fill=red, width=2)  # red sash
                d.line((x - look * 3, feet - 15, x - look * 3, feet - 7), fill=red)
            else:
                veil = x - look * 4
                dressed(d, x, feet, look, orange, (), 0)
                d.polygon([(x - 2, feet - 9), (x + 2, feet - 9), (x + 7, feet), (x - 7, feet)], fill=orange)
                for a, c in ((-1, -3), (1, 3)):
                    d.line((x + a, feet - 7, x + c, feet - 2), fill=(226, 88, 14))
                d.line((x - 2, feet - 9, x + 2, feet - 9), fill=GOLD)
                d.line((x - 6, feet - 2, x + 6, feet - 2), fill=red)
                for a in range(-6, 7, 2):
                    d.point((x + a, feet - 1), fill=WHITE if (a // 2 + i // 3) % 7 == 0 else GOLD)
                d.point([(x, feet - 5), (x - 3, feet - 4), (x + 3, feet - 4)], fill=GOLD)
                d.line((x + look * 2, feet - 15, x - look * 2, feet - 11), fill=red, width=2)  # the dupatta
                d.line((veil, feet - 20, veil, feet - 5), fill=red, width=2)
                d.line((veil + look, feet - 14, veil + look, feet - 5), fill=(255, 150, 40))
                d.line((x + look, feet - 16, x + look * 2, feet - 16), fill=GOLD)  # necklace
            garland(d, x, feet, look)
        order = sorted(couple)
        for c in order:
            if c[0] < 0:
                one(*c)
        d.rectangle((27, 47, 37, 50), fill=(232, 220, 204))  # the carved white altar
        d.line((26, 46, 38, 46), fill=GOLD)
        d.line((28, 48, 36, 48), fill=GOLD)
        for k, (c, r) in enumerate((((255, 90, 40), 4), ((255, 160, 40), 3), ((255, 236, 130), 1))):
            tip = 36 + k * 3 + round(1.4 * math.sin(turn * 5 + k * 2))
            d.polygon([(32 - r, 45), (32 + round(math.sin(turn * 4 + k)), tip), (32 + r, 45)], fill=c)
        (ax, ay), (kx, ky) = spots["groom"], spots["bride"]  # tied together
        d.line([(ax, ay - 9), ((ax + kx) / 2, (ay + ky) / 2 - 6), (kx, ky - 9)], fill=red)
        for c in order:
            if c[0] >= 0:
                one(*c)
        for n in range(10):  # petals
            x, y = n * 27 % 64, (n * 17 + i * 54 // FRAMES) % 54
            d.point((x + round(2 * math.sin(turn + n)), y), fill=(MARIGOLD, orange, SUN)[n % 3])
        for n, x in enumerate((-1, 6, 53, 60)):  # friends in the front row, on wooden chairs
            y = 47 + (1 if (i // 5 + n) % 3 == 0 else 0)
            shirt = ((60, 150, 160), (200, 70, 130), (120, 80, 180), (50, 130, 90))[n]
            d.rounded_rectangle((x, y + 3, x + 4, 55), 1, fill=shirt)
            d.rounded_rectangle((x, y - 1, x + 4, y + 3), 1, fill=HAIR if n != 2 else (92, 58, 44))
            d.line((x - 1, 52, x + 5, 52), fill=(140, 92, 54))
            d.line((x, 53, x + 4, 54), fill=(140, 92, 54))
        caption(d, i, since(our_day("wedding")["date"]), "OUR WEDDING DAY")
    return animate(back, paint)


def scene_family_birthday(w=None):
    """Cake for somebody in the family."""
    day = our_day("birthday")
    who = plain(day["name"]) or "TO YOU"
    def paint(im, d, i, turn):
        rays(d, i, 32, 34, (255, 176, 200))
        confetti(d, i, 19, 26)
        pop_centre(d, "HAPPY BIRTHDAY", 3, WHITE)
        # the letters of the name ride on a wave
        for c, ch in enumerate(who):
            pop(d, ch, 33 - 4 * len(who) + c * 8, 11 + round(2.5 * math.sin(turn - c * .7)), SUN, 2)
        # the plate, and a cake that hops from side to side
        d.ellipse((8, 50, 55, 55), fill=(230, 236, 250))

        def cake(d):
            d.rectangle((13, 41, 50, 51), fill=CREAM)
            d.rectangle((19, 32, 44, 41), fill=BUBBLE)
            # icing on both layers, and sprinkles
            for x0, x1, y, c in ((13, 50, 41, CORAL), (19, 44, 32, WHITE)):
                for k, x in enumerate(range(x0, x1, 4)):
                    d.rectangle((x, y, min(x1, x + 3), y + 1 + k % 2 * 2), fill=c)
            for k, x in enumerate(range(16, 50, 6)):
                d.rectangle((x, 47, x + 1, 48), fill=POP[k % 5])
            # candles with flames that flicker
            for k, x in enumerate((23, 29, 35, 41)):
                d.line((x, 27, x, 31), fill=POP[(k + 1) % 5])
                lean = round(2 * math.sin(turn * 3 + k * 2))
                d.rectangle((x, 25, x, 26), fill=MARIGOLD)
                d.point((x + lean, 24), fill=SUN)
        moved(im, 3 * math.sin(turn), -6 * abs(math.sin(turn)), cake)
        for x in (5, 58):  # a flower on each side
            d.line((x, 44, x, 54), fill=(40, 150, 90))
            for k in range(5):
                a = TURN * k / 5 + .3 * math.sin(turn)
                px, py = x + 3 * math.cos(a), 42 + 3 * math.sin(a)
                d.ellipse((px - 1, py - 1, px + 1, py + 1), fill=WHITE)
            d.rectangle((x - 1, 41, x + 1, 43), fill=SUN)
        caption(d, i, f"{MONTHS[day['date'].month - 1]} {day['date'].day}", plain(f"LOVE,{'+'.join(OURS['names'])}")[:15])
    return animate(blank((250, 96, 150))[0], paint)


def scene_proposal(w=None):
    """A beach at sunset. White shirt, grey chinos, one knee."""
    back = gradient((110, 186, 240), (255, 214, 170), (255, 190, 150))
    b = ImageDraw.Draw(back)
    b.polygon([(0, 24), (0, 18), (10, 19), (20, 24)], fill=(110, 110, 140))  # the headland
    b.rectangle((0, 24, 63, 35), fill=(34, 150, 176))
    b.rectangle((0, 36, 63, 54), fill=(250, 238, 212))
    grey, black = (146, 150, 160), (26, 20, 34)

    def paint(im, d, i, turn):
        for n in range(6):
            x = (n * 13 + i * 13 // FRAMES) % 78 - 6
            d.line((x, 26 + n % 3 * 3, x + 5, 26 + n % 3 * 3), fill=(130, 214, 220))
        sail = 60 - i / FRAMES * 76
        d.polygon([(sail, 27), (sail + 12, 27), (sail + 9, 31), (sail + 3, 31)], fill=WHITE)
        d.polygon([(sail + 6, 19), (sail + 6, 26), (sail + 12, 26)], fill=CORAL)
        d.polygon([(sail + 4, 20), (sail + 4, 26), (sail, 26)], fill=CREAM)
        tide = round(3 * math.sin(turn))
        d.rectangle((0, 32, 63, 35 + tide), fill=(120, 212, 214))
        d.line((0, 36 + tide, 63, 36 + tide), fill=WHITE)
        sprite(d, ("#...#", ".#.#.", "..#..") if i // 4 % 2 else (".....", "##.##", "..#.."), 24 + round(5 * math.cos(turn)), 6, {"#": WHITE})
        d.line([(61, 41), (58, 28), (54, 17)], fill=(84, 58, 58), width=2)  # a leaning cypress
        d.line((58, 27, 63, 18), fill=(84, 58, 58))
        for box in ((42, 11, 60, 16), (48, 6, 68, 12), (55, 12, 70, 18)):
            d.ellipse(box, fill=(38, 96, 76))
            d.arc(box, 190, 330, fill=(70, 136, 96))
        for a, b2, c, e in ((9, 53, 28, 54), (36, 53, 48, 54)):
            d.ellipse((a, b2 - 1, c, e), fill=(224, 206, 180))
        # one of us, on one knee
        x, feet = 19, 53
        d.line((x - 1, feet - 8, x - 3, feet - 1), fill=mix(grey, (0, 0, 0), .15), width=3)
        d.line((x - 3, feet, x - 8, feet), fill=mix(grey, (0, 0, 0), .15), width=2)
        d.line((x + 1, feet - 7, x + 6, feet - 7), fill=grey, width=3)
        d.line((x + 6, feet - 6, x + 6, feet - 1), fill=grey, width=2)
        d.line((x + 6, feet, x + 8, feet), fill=(120, 80, 60))
        d.rounded_rectangle((x - 3, feet - 17, x + 3, feet - 8), 1, fill=WHITE)
        d.line((x - 3, feet - 15, x - 3, feet - 9), fill=(206, 212, 226))
        d.line((x + 2, feet - 14, x + 8, feet - 16), fill=(226, 230, 240), width=2)
        d.point((x + 9, feet - 16), fill=SKIN)
        head(d, x, feet - 18, 1, blink=i in (8, 9))
        d.rectangle((x + 10, feet - 17, x + 12, feet - 16), fill=(170, 30, 60))  # the ring
        d.point((x + 11, feet - 18), fill=GOLD)
        if i // 3 % 2:
            d.point([(x + 11, feet - 21), (x + 9, feet - 19), (x + 13, feet - 19), (x + 11, feet - 20)], fill=WHITE)
        # and the other, in a black dress with pink flowers
        breeze = round(math.sin(turn))
        dressed(d, 41, 53, -1, black, (BUBBLE, (255, 90, 150)), 0, 9 if i > 12 else 1, False, breeze)
        if i > 12:
            hearts_up(d, i, 21, 27, 3, 24)
            up = round(3 * abs(math.sin(turn * 2)))
            d.rounded_rectangle((29, 14 - up, 45, 23 - up), 3, fill=WHITE)
            d.polygon([(38, 23 - up), (42, 23 - up), (41, 27)], fill=WHITE)
            write(d, "YES!", 30, 16 - up, CORAL)
            big_heart(d, 12, 11, 6 + 2.5 * math.sin(turn * 2), CORAL)
        caption(d, i, since(our_day("proposal")["date"]), our_day("proposal")["text"] or "SHE SAID YES")
    return animate(back, paint)


# Month, day and the scene that comes up all day long.
OUR_SCENES = {"met": (scene_met, "The day we met"), "court": (scene_city_hall, "Court wedding day"), "wedding": (scene_wedding, "Wedding day"),
              "proposal": (scene_proposal, "Proposal day"), "birthday": (scene_family_birthday, None)}
DATES = [(day["date"].month, day["date"].day, OUR_SCENES[k][0]) for k, day in OURS["days"].items() if k in OUR_SCENES]


def dates_today():
    """The scenes of today's special days."""
    t = time.localtime()
    return [scene for month, day, scene in DATES if (month, day) == (t.tm_mon, t.tm_mday)] + festivals_today()


# ---------- countdowns ----------
# Days to go until something nice.
SOON = 30  # birthdays and our own dates join in by themselves this many days ahead
YEARLY = [(1, 1, "New Year")] + [(day["date"].month, day["date"].day, OUR_SCENES[k][1] or f"{day['name'] or 'Family'}'s birthday")
                                 for k, day in OURS["days"].items() if k in OUR_SCENES]


def today():
    """Today's date, by the clock on the wall."""
    t = time.localtime()
    return datetime.date(t.tm_year, t.tm_mon, t.tm_mday)


def days_until(month, day, year=None):
    """Days from today, or None if there is no such date. Without a year it is the next time that date comes round."""
    now = today()
    for y in (year,) if year else range(now.year, now.year + 9):  # far enough for February 29
        try:
            left = (datetime.date(y, month, day) - now).days
        except ValueError:
            continue
        if year or left >= 0:
            return left
    return None


def read_countdown(line):
    """'Goa trip 3/14/2027' as (name, days left), or None if it cannot be read."""
    m = re.fullmatch(r"(.+?)[\s,:-]+(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?", line.strip())
    if not m or not plain(m[1]):
        return None
    year = int(m[4]) + (2000 if len(m[4]) == 2 else 0) if m[4] else None
    left = days_until(int(m[2]), int(m[3]), year)
    return None if left is None else (m[1].strip(), left)


def theme_of(name):
    """What kind of picture suits a countdown, judged by its name."""
    words = set(plain(name).replace("'S", "").split())
    if words & {"BIRTHDAY", "BDAY", "TURNS"}:
        return "birthday"
    if words & {"WEDDING", "ANNIVERSARY", "PROPOSAL", "MET", "DATE", "VALENTINES", "ENGAGEMENT", "HONEYMOON"}:
        return "love"
    if words & {"TRIP", "FLIGHT", "FLY", "VACATION", "HOLIDAY", "TRAVEL", "VISIT", "CRUISE", "BEACH", "HAWAII", "GOA", "INDIA", "MUMBAI",
                "LONDON", "BARCELONA", "PARIS", "ITALY", "JAPAN", "MEXICO", "TAHOE", "VEGAS"}:
        return "trip"
    return "party"


def new_year():
    """Minutes to midnight in the last quarter of an hour of the year, 0 for the first half hour of the new one, or None."""
    t = time.localtime()
    if (t.tm_mon, t.tm_mday, t.tm_hour) == (12, 31, 23) and t.tm_min >= 45:
        return 60 - t.tm_min
    return 0 if (t.tm_mon, t.tm_mday, t.tm_hour) == (1, 1, 0) and t.tm_min < 30 else None


def scene_new_year(left):
    """The last minutes of the year, and then the fireworks."""
    year = str(today().year + bool(left))
    out = []
    for i in range(FRAMES):
        im = gradient((12, 10, 50), (92, 30, 110))
        d = ImageDraw.Draw(im)
        turn = TURN * i / FRAMES
        if left:
            stars(d, i, 40)
            confetti(d, i, 13, 52)
            centre(d, f"{year} IN", 5, WHITE)
            centre(d, str(left), 17 + round(2 * math.sin(turn)), YELLOW, 5)
            centre(d, "MINUTE" if left == 1 else "MINUTES", 46, BUBBLE)
        else:
            for x, y, size, colour, late in ((13, 16, 20, BUBBLE, 0), (50, 20, 20, AQUA, 10), (32, 14, 19, SUN, 20), (10, 46, 15, CORAL, 15), (54, 46, 15, (120, 230, 120), 5)):
                firework(d, i, x, y, size, colour, late)
                firework(d, i, 63 - x, y + 8, size - 3, colour, late + 14)
            for x, c in ((1, PLUM), (0, YELLOW)):
                centre(d, "HAPPY", 14 + x, c, 2)
                for n, ch in enumerate(year):
                    write(d, ch, 9 + n * 12 + x, 29 + x + round(3 * math.sin(turn - n * .8)), c, 3)
        caption(d, i, "GET READY!" if left else "HAPPY NEW YEAR")
        out.append(im)
    return out


def scene_countdown(name, left):
    """How many days to go, in a big number, over a picture that suits the occasion."""
    # The name decides the picture: a trip, a birthday, love, or simply a party.
    kind, lines = theme_of(name), wrap(name, 15, 2)
    digits, big = ("NOW!" if left == 0 else str(min(left, 9999))), left > 0
    under = "IT IS TODAY!" if left == 0 else "TOMORROW!" if left == 1 else "DAYS TO GO"
    top = (4 if kind == "party" else 3) if len(lines) == 2 else 6
    back = {"trip": gradient((60, 170, 240), (150, 224, 250), (255, 232, 190)), "birthday": blank((255, 124, 168))[0],
            "love": gradient((120, 50, 130), (226, 70, 120)), "party": gradient((70, 44, 150), (150, 60, 170))}[kind]
    plane = ("w...ww...", "ww...ww..", "wwwwwwwkw", ".wwwwwwww", "....ww...", "...ww....")

    def paint(im, d, i, turn):
        if kind == "trip":
            for x in (-64, 0, 64):
                cloud(d, x + i * 64 // FRAMES + 4, 20, .8, WHITE)
            d.rectangle((0, 57, 63, 63), fill=(40, 160, 190))
            for k in range(5):
                x = (k * 14 + i * 14 // FRAMES) % 70 - 4
                d.line((x, 60 + k % 2 * 2, x + 3, 60 + k % 2 * 2), fill=(150, 224, 230))
            d.ellipse((46, 54, 70, 66), fill=(250, 220, 150))  # an island with a palm
            d.line([(58, 57), (59, 54), (58, 52)], fill=(130, 84, 56), width=2)
            sway = round(math.sin(turn))
            for a, b in ((-5, 2), (-4, -1), (3, -1), (5, 2)):
                d.line((58, 51, 58 + a + sway, 51 + b), fill=(40, 160, 90), width=2)
            # a little plane with a trail
            x = i * 76 // FRAMES - 12
            for k in range(1, 5):
                d.point((x - k * 3, 54 + round(1.5 * math.sin(turn * 2 - k * .4))), fill=WHITE)
            sprite(d, plane, x, 51 + round(1.5 * math.sin(turn * 2)), {"w": CORAL, "k": WHITE})
        elif kind == "birthday":
            # balloons
            for n, x in enumerate((3, 9, 53, 59)):
                y = 26 + n % 2 * 9 + round(2 * math.sin(turn + n * 1.6))
                d.line((x + 1, y + 6, x + 1 + round(math.sin(turn + n)), y + 16), fill=WHITE)
                d.ellipse((x - 2, y, x + 4, y + 7), fill=POP[(n + 1) % 5])
                d.point((x, y + 2), fill=WHITE)
            # a cake
            d.rectangle((22, 56, 41, 63), fill=CREAM)
            for k, x in enumerate(range(22, 42, 4)):
                d.rectangle((x, 55, x + 3, 57 + k % 2), fill=CORAL)
            for k, x in enumerate((26, 31, 36)):
                d.line((x, 52, x, 54), fill=AQUA)
                d.point((x, 50 + (i // 3 + k) % 2), fill=SUN)
        elif kind == "love":
            big_heart(d, 32, 27, 25 + 1.5 * math.sin(turn * 2), (255, 92, 120))
            for x in (6, 57):
                hearts_up(d, i, x, 62, 3, 56, (BUBBLE, WHITE, SUN))
        else:
            for n in range(8):  # bunting
                x = n * 8
                d.polygon([(x + 1, 0), (x + 7, 0), (x + 4, 3 + (n + i // 8) % 2)], fill=POP[n % 5])
            for n, x in enumerate((8, 32, 55)):  # fireworks low down
                t = ((i / FRAMES) + n / 3) % 1
                for k in range(8):
                    a = TURN * k / 8
                    d.point((x + 9 * t * math.cos(a), 56 + 7 * t * math.sin(a)), fill=mix(POP[n], (150, 60, 170), t))
        # confetti for the last three days
        if left <= 3:
            confetti(d, i, 5, 14)
        for n, line in enumerate(lines):
            pop_centre(d, line, top + n * 7, WHITE)
        # the number, which hops in the last week
        k = 4 if big else 3
        hop = round(1.6 * abs(math.sin(turn * 2))) if left <= 7 else round(.7 * math.sin(turn))
        pop_centre(d, digits, 19 - hop + (0 if big else 3), SUN, k)
        pop_centre(d, under, 43, WHITE)
    return animate(back, paint)


# ---------- trash day and packages ----------
# Which bins go out and when, and what is still to be delivered.
BINS = {"trash": ((70, 74, 92), "TRASH"), "recycling": ((50, 120, 230), "RECYCLING"), "compost": ((60, 170, 90), "COMPOST")}
EVENING, TRUCK = 17, 10  # reminders run from 5 PM the evening before until 10 AM


def week_of(day):
    """0 or 1, for bins that go out every other week."""
    return day.toordinal() // 7 % 2


class Trash:
    """Works out which bins go out, and when to nag about it."""
    def __init__(self, cfg):
        self.cfg = cfg

    def bins(self, day):
        """The bins for a collection that is normally on this day."""
        return [b for b in BINS if self.cfg["bins"].get(b) in ("weekly", week_of(day))]

    def next(self):
        """(date it really happens, date it normally would, bins) for the next collection, or None."""
        if self.cfg["trash_day"] is None:
            return None
        now, t = today(), time.localtime()
        for n in range(-1, 21):
            usual = now + datetime.timedelta(n)
            if usual.weekday() != self.cfg["trash_day"] or not self.bins(usual):
                continue
            real = usual + datetime.timedelta(self.cfg["trash_late"] == usual.isoformat())
            if real > now or real == now and t.tm_hour < TRUCK:
                return real, usual, self.bins(usual)
        return None

    def due(self):
        """'tonight' or 'morning' with the bins, while they still have to go out."""
        coming = self.next()
        if not coming or self.cfg["trash_done"] == coming[1].isoformat():
            return None
        left = (coming[0] - today()).days
        when = "morning" if left == 0 else "tonight" if left == 1 and time.localtime().tm_hour >= EVENING else ""
        return (when, coming[2]) if when else None

    def change(self, new):
        """Day and bins from the host page. 'now' and 'next' mean every other week, starting with that one."""
        c = self.cfg
        if "trash_day" in new:
            day = new["trash_day"]
            c["trash_day"] = day if type(day) is int and 0 <= day <= 6 else None
        if isinstance(new.get("bins"), dict) and c["trash_day"] is not None:
            now = today()
            first = now + datetime.timedelta((c["trash_day"] - now.weekday()) % 7)
            if first == now and time.localtime().tm_hour >= TRUCK:
                first += datetime.timedelta(7)
            c["bins"] = {b: "weekly" if new["bins"].get(b) == "weekly" else week_of(first) if new["bins"].get(b) == "now" else 1 - week_of(first)
                         for b in BINS if new["bins"].get(b) in ("weekly", "now", "next")}
        coming = self.next()
        if coming and isinstance(new.get("trash_out"), bool):
            c["trash_done"] = coming[1].isoformat() if new["trash_out"] else ""
        if coming and isinstance(new.get("trash_later"), bool):
            c["trash_late"] = coming[1].isoformat() if new["trash_later"] else ""

    def status(self):
        """What the host page shows about the bins."""
        coming, out = self.next(), {"day": self.cfg["trash_day"], "bins": {}, "next": "", "due": bool(self.due()), "out": False, "later": False}
        if self.cfg["trash_day"] is not None:
            now = today()
            first = now + datetime.timedelta((self.cfg["trash_day"] - now.weekday()) % 7)
            if first == now and time.localtime().tm_hour >= TRUCK:
                first += datetime.timedelta(7)
            out["bins"] = {b: v if v == "weekly" else "now" if v == week_of(first) else "next" for b, v in self.cfg["bins"].items()}
        if coming:
            real, usual, bins = coming
            out.update(next=f"{calendar.day_name[real.weekday()]}, {calendar.month_name[real.month]} {real.day}: {', '.join(bins)}",
                       out=self.cfg["trash_done"] == usual.isoformat(), later=real != usual)
        return out


def wheelie(d, x, feet, colour, i, n=0, tilt=0):
    """A bin with a face, eleven pixels wide."""
    lid, dark = mix(colour, WHITE, .3), mix(colour, (0, 0, 0), .35)
    hop = 1 if (i // 3 + n) % 4 == 0 else 0
    feet -= hop
    d.polygon([(x, feet - 13), (x + 10, feet - 13), (x + 9, feet - 1), (x + 1, feet - 1)], fill=colour)
    d.rectangle((x - 1, feet - 15 - hop, x + 11, feet - 14 - hop), fill=lid)
    d.rectangle((x + 4, feet - 16 - hop, x + 6, feet - 16 - hop), fill=lid)
    for w in (x + 1, x + 7):
        d.rectangle((w, feet - 1, w + 2, feet), fill=dark)
    if i in (12, 13):
        d.line((x + 2, feet - 9, x + 3, feet - 9), fill=WHITE)
        d.line((x + 7, feet - 9, x + 8, feet - 9), fill=WHITE)
    else:
        for e in (x + 2, x + 7):
            d.rectangle((e, feet - 10, e + 1, feet - 8), fill=WHITE)
            d.point((e + (i // 8 % 2), feet - 9), fill=PLUM)
    d.line((x + 4, feet - 6, x + 6, feet - 6), fill=WHITE)
    d.point([(x + 3, feet - 7), (x + 7, feet - 7)], fill=WHITE)


def scene_trash(when, bins):
    """The bins roll themselves down to the curb at dusk. In the morning the truck comes by."""
    tonight = when == "tonight"
    back = gradient((30, 28, 84), (120, 70, 150), (240, 130, 120)) if tonight else gradient((250, 190, 150), (170, 220, 246))
    b = ImageDraw.Draw(back)
    # In the evening every colour is darker.
    dim = .45 if tonight else 0
    lit = lambda c: mix(c, (30, 20, 70), dim)
    # grass, the street and the house
    b.rectangle((0, 40, 63, 54), fill=lit((110, 200, 120)))
    b.rectangle((0, 49, 63, 54), fill=lit((190, 190, 200)))
    b.rectangle((38, 24, 60, 44), fill=lit((255, 236, 210)))
    b.polygon([(35, 24), (49, 14), (63, 24)], fill=lit(CORAL))
    b.rectangle((46, 33, 52, 44), fill=lit((90, 60, 120)))
    for x in (40, 55):
        b.rectangle((x, 29, x + 3, 33), fill=(255, 222, 120) if tonight else (150, 210, 240))
    # "ALL THREE BINS", or their names if those fit on the strip.
    names = [BINS[k][1] for k in bins]
    lines = ["BINS OUT TONIGHT" if tonight else "TRUCK IS COMING!"] + (["ALL THREE BINS"] if len(names) == 3 else ["+".join(names)] if len("+".join(names)) <= 16 else names)

    def paint(im, d, i, turn):
        if tonight:
            stars(d, i, 14)
            d.ellipse((5, 4, 14, 13), fill=(255, 244, 200))
            d.ellipse((8, 3, 16, 11), fill=back.getpixel((8, 7)))
            for n, k in enumerate(bins):  # they stroll in, wait, and stroll off
                x = 3 + n * 14
                x -= max(0, 6 + n - i) * 8 - max(0, i - 26) * -14
                wheelie(d, x, 53, BINS[k][0], i, n)
        else:
            d.ellipse((4, 4, 14, 14), fill=SUN)
            for n, k in enumerate(bins):
                # the truck tips the bins one after the other
                lift = round(9 * math.sin((i - 10 - n * 4) / 6 * math.pi)) if 0 < i - 10 - n * 4 < 6 else 0
                wheelie(d, 3 + n * 14, 53 - lift, BINS[k][0], i, n)
            x = i * 118 // FRAMES - 44  # the truck goes past in front
            d.rectangle((x, 32, x + 26, 48), fill=(60, 160, 100))
            for k in range(3):
                d.line((x + 4 + k * 8, 34, x + 4 + k * 8, 46), fill=(40, 130, 80))
            d.rectangle((x + 27, 37, x + 38, 48), fill=WHITE)
            d.rectangle((x + 31, 39, x + 37, 43), fill=(120, 200, 240))
            d.rectangle((x, 49, x + 38, 50), fill=(40, 40, 60))
            for w in (x + 4, x + 14, x + 30):
                d.ellipse((w, 47, w + 6, 53), fill=(30, 28, 40))
                d.rectangle((w + 2, 49, w + 4, 51), fill=(190, 190, 200))
        caption(d, i, *lines)
    return animate(back, paint)


def scene_package(name, left):
    """A parcel on the doorstep with the dog on guard, or the van on its way."""
    here, title = left is None, wrap(name, 15, 1)[0] or "A PACKAGE"
    under = "PACKAGE IS HERE!" if here else "ARRIVES TOMORROW" if left == 1 else "ARRIVING TODAY" if left == 0 else "ANY TIME NOW"
    back = blank((255, 196, 120))[0] if here else gradient((90, 200, 240), (200, 240, 250))
    b = ImageDraw.Draw(back)
    # What stands still is drawn once: the front door, or a street with houses.
    if here:
        for y in range(0, 46, 6):  # shingles
            b.line((0, y, 63, y), fill=(244, 176, 100))
        b.rectangle((18, 10, 45, 46), fill=CREAM)
        b.rectangle((21, 13, 42, 46), fill=(38, 150, 160))
        for x, y in ((24, 16), (33, 16), (24, 29), (33, 29)):
            b.rectangle((x, y, x + 6, y + 9), outline=(28, 116, 130))
        b.rectangle((39, 28, 40, 30), fill=GOLD)
        b.rectangle((0, 46, 63, 54), fill=(150, 100, 84))
        b.rectangle((14, 47, 49, 51), fill=(200, 80, 80))
        for x in (5, 57):
            b.rectangle((x - 3, 40, x + 3, 46), fill=CORAL)
            for a, c in ((-4, 34), (0, 31), (4, 34)):
                b.line((x, 40, x + a, c), fill=(60, 160, 90), width=2)
    else:
        for x, h, c in ((2, 20, CORAL), (22, 25, BUBBLE), (43, 18, SUN)):
            b.rectangle((x, 44 - h, x + 17, 44), fill=mix(c, WHITE, .35))
            b.polygon([(x - 1, 44 - h), (x + 8, 37 - h), (x + 18, 44 - h)], fill=c)
            for wx in (x + 3, x + 11):
                b.rectangle((wx, 49 - h, wx + 3, 53 - h), fill=WHITE)
            b.rectangle((x + 7, 37, x + 10, 44), fill=PLUM)
        b.rectangle((0, 44, 63, 54), fill=(110, 110, 130))

    # a parcel with tape around it
    def box(d, x, y, w, h):
        d.rectangle((x, y, x + w, y + h), fill=(206, 150, 90))
        d.rectangle((x, y, x + w, y + 1), fill=(228, 178, 116))
        d.rectangle((x + w // 2 - 1, y, x + w // 2 + 1, y + h), fill=(240, 214, 160))

    def paint(im, d, i, turn):
        if here:
            # the parcel hops, and the dog and the cat keep watch
            hop = round(4 * abs(math.sin(turn * 2))) if i < 15 else 0
            box(d, 24, 36 - hop, 15, 13)
            d.point([(28, 42 - hop), (35, 42 - hop)], fill=PLUM)
            d.line((30, 45 - hop, 33, 45 - hop), fill=PLUM)
            d.point([(29, 44 - hop), (34, 44 - hop)], fill=PLUM)
            small_dog(d, 50, 53, i, True)
            small_cat(d, 6, 53, i)
            for k in range(4):
                a = TURN * k / 4 + turn
                d.point((round(32 + 15 * math.cos(a)), round(36 + 11 * math.sin(a))), fill=SUN if (i // 3 + k) % 2 else WHITE)
        else:
            # the van stays in the middle, and the street moves
            for x in (0, 64):
                cloud(d, x - i * 64 // FRAMES + 40, 14, .7, WHITE)
            for k in range(5):
                x = (k * 16 - i * 48 // FRAMES) % 80 - 8
                d.line((x, 50, x + 7, 50), fill=(220, 220, 230))
            bob = i // 2 % 2
            d.rectangle((13, 26 + bob, 39, 46 + bob), fill=(120, 80, 200))
            d.rectangle((13, 41 + bob, 39, 42 + bob), fill=SUN)
            box(d, 20, 29 + bob, 10, 8)
            d.polygon([(40, 31 + bob), (46, 31 + bob), (51, 38 + bob), (51, 46 + bob), (40, 46 + bob)], fill=(140, 100, 216))
            d.polygon([(42, 33 + bob), (45, 33 + bob), (49, 38 + bob), (42, 38 + bob)], fill=(180, 230, 250))
            d.rectangle((50, 42 + bob, 51, 43 + bob), fill=SUN)
            for x in (17, 41):
                d.ellipse((x, 43, x + 7, 50), fill=(30, 28, 40))
                d.rectangle((x + 3, 46, x + 4, 47), fill=WHITE)
            # wind behind it
            for k in range(3):
                x = 10 - (i * 2 + k * 5) % 14
                d.point((x, 45 - k * 2), fill=WHITE)
        pop_centre(d, title, 2, WHITE)
        caption(d, i, under)
    return animate(back, paint)


# ---------- leaving on time, focus and memories ----------
# Three helpers for a busy day: when to leave, a timer to work by, and photos from this week in other years.
HEADS_UP, TAKE_OVER, TOO_LATE = 30, 10, -10  # minutes before it is time to go


def local_now():
    """The local date and time."""
    return datetime.datetime(*time.localtime()[:6])


def next_leave(trips, now=None):
    """The next thing to leave for, as (trip, minutes left, day), if it is close enough to mention."""
    now, best = now or local_now(), None
    for trip in trips:
        first = datetime.date.fromisoformat(trip["day"])
        for ahead in (0, 1):  # something just after midnight means leaving the evening before
            day = now.date() + datetime.timedelta(ahead)
            on = {"once": day == first, "weekdays": day >= first and day.weekday() < 5, "weekly": day >= first and day.weekday() == first.weekday()}[trip["repeat"]]
            if not on or trip["gone"] == day.isoformat():
                continue
            at = datetime.datetime.combine(day, datetime.time(*divmod(minutes(trip["time"], 0), 60)))
            left = math.ceil(((at - now).total_seconds() / 60) - trip["travel"])
            if TOO_LATE < left <= HEADS_UP and (best is None or left < best[1]):
                best = trip, left, day
    return best


def scene_leave(name, left, w):
    """Somebody in a hurry, with the dog alongside. It turns red when it is time."""
    hurry = left <= 0
    tip = ("TAKE UMBRELLA!" if w["sky"] in ("rain", "storm") else "WRAP UP WARM" if w["c"] is not None and w["c"] < 7 else "GOT YOUR KEYS?") if w["known"] else "GOT YOUR KEYS?"
    title = wrap(name, 15, 1)[0] or "TIME TO GO"
    back = gradient((255, 110, 90), (255, 170, 110)) if hurry else gradient(*weather_sky(w))
    b = ImageDraw.Draw(back)
    b.rectangle((0, 50, 63, 54), fill=(150, 150, 170))

    def paint(im, d, i, turn):
        for n in range(4):  # the street rushes by
            x = (n * 24 - i * 96 // FRAMES) % 96 - 20
            d.line((x + 6, 40, x + 6, 50), fill=(120, 80, 60), width=2)
            d.ellipse((x, 29, x + 12, 42), fill=mix((90, 200, 120), (255, 170, 110), .3 if hurry else 0))
        for n in range(5):
            x = (n * 16 - i * 64 // FRAMES) % 80 - 8
            d.line((x, 53, x + 6, 53), fill=WHITE)
        bounce, step = i // 2 % 2, (3, 1, -3, 1)[i // 2 % 4]
        suited(d, 26, 52 - bounce, 1, AQUA, PLUM, step, 3 if i // 2 % 4 < 2 else -1)
        d.rounded_rectangle((18, 37 - bounce, 22, 44 - bounce), 1, fill=CORAL if not hurry else PLUM)  # backpack
        small_dog(d, 48, 53, i)
        for n in range(3):
            x = 14 - (i * 3 + n * 6) % 16
            d.line((x, 38 + n * 4, x + 3, 38 + n * 4), fill=WHITE)
        if hurry:
            if i // 5 % 2 or left < 0:
                pop_centre(d, "LEAVE", 2, WHITE, 2)
                pop_centre(d, "NOW!", 14, SUN, 2)
        else:
            pop_centre(d, "LEAVE IN", 2, WHITE)
            wide = len(str(left)) * 12
            x = (64 - wide - 11) // 2
            pop(d, str(left), x, 10, SUN, 3)
            pop(d, "MIN", x + wide, 20, WHITE)
        said = title, "RUNNING LATE!" if left < 0 else tip
        caption(d, i, *(said[::-1] if left % 2 else said))  # there is a new picture every minute
    return animate(back, paint)


def focus_phase(f, now):
    """('focus' or 'break', minutes left, round, how far along) for a timer, or None once it is over."""
    gone = max(0, (f["paused"] or now) - f["start"])
    if gone >= (f["rounds"] * f["work"] + (f["rounds"] - 1) * f["rest"]) * 60:
        return None
    turn, gone = divmod(gone, (f["work"] + f["rest"]) * 60)
    kind, long = ("focus", f["work"] * 60) if gone < f["work"] * 60 else ("break", f["rest"] * 60)
    gone -= f["work"] * 60 if kind == "break" else 0
    return kind, math.ceil((long - gone) / 60), int(turn) + 1, gone / long


def flower(d, x, foot, grown, turn):
    """A plant that is a seed at 0 and in full bloom at 1."""
    d.polygon([(x - 7, foot - 8), (x + 7, foot - 8), (x + 5, foot), (x - 5, foot)], fill=CORAL)
    d.rectangle((x - 8, foot - 10, x + 8, foot - 8), fill=(255, 130, 110))
    tall = round(16 * min(1, grown * 1.1))
    lean = lambda k: x + round(math.sin(turn) * k / 14)
    for k in range(tall + 1):
        d.point((lean(k), foot - 11 - k), fill=(60, 170, 90))
    for n, k in enumerate((3, 6, 9, 12)):
        if tall > k + 1:
            side = 1 if n % 2 else -1
            a, c = sorted((lean(k) + side, lean(k) + side * 5))
            d.ellipse((a, foot - 13 - k, c, foot - 11 - k), fill=(100, 210, 120))
    if grown > .8:
        r, top = 2 + (grown - .8) * 10, foot - 12 - tall
        for k in range(6):
            a = TURN * k / 6 + .2 * math.sin(turn)
            px, py = lean(tall) + r * math.cos(a), top + r * math.sin(a)
            d.ellipse((px - r / 2, py - r / 2, px + r / 2, py + r / 2), fill=BUBBLE)
        d.ellipse((lean(tall) - 1, top - 1, lean(tall) + 1, top + 1), fill=SUN)


def scene_focus(name, phase, rounds, paused):
    """A plant grows while you work. In the break there is coffee, and the dog wants a word."""
    # What is on, the minutes left, which round it is, and how far along (0 to 1).
    kind, left, turn_no, along = phase
    work = kind == "focus"
    title = wrap(name, 15, 1)[0]
    lines = ["PAUSED"] if paused else ([title] if title and work else []) + [f"ROUND {turn_no} OF {rounds}" if rounds > 1 else "FOCUS TIME"] if work else ["BREAK TIME!", "STRETCH A BIT"]

    def paint(im, d, i, turn):
        if work:
            for n in range(6):  # drifting motes, nothing distracting
                x, y = (n * 23 + 7) % 64, (n * 17 - i * 34 // FRAMES) % 34 + 20
                d.point((x, y), fill=(120, 200, 196))
            flower(d, 32, 54, along, turn)
        else:
            # a cup of coffee with steam
            d.rectangle((14, 38, 30, 53), fill=WHITE)
            d.arc((28, 41, 37, 50), 270, 90, fill=WHITE, width=2)
            d.rectangle((16, 40, 28, 42), fill=(130, 80, 50))
            for n in range(3):
                for k in range(4):
                    d.point((18 + n * 4 + round(1.5 * math.sin(turn + k + n)), 36 - k * 2), fill=CREAM)
            small_dog(d, 50, 53, i, True)
        # the minutes left, with MIN next to them
        text = str(left)
        x = (64 - len(text) * 12 - 11) // 2
        pop(d, text, x, 2, WHITE if work else SUN, 3)
        pop(d, "MIN", x + len(text) * 12, 12, WHITE)
        caption(d, i, *lines)
    return animate(gradient((16, 96, 110), (30, 140, 144)) if work else gradient((255, 150, 110), (255, 190, 120)), paint)


def scene_focus_done(rounds):
    """All rounds done."""
    def paint(im, d, i, turn):
        confetti(d, i, 25, 26)
        flower(d, 32, 54, 1, turn)
        pop_centre(d, "WELL DONE!", 4 + round(math.sin(turn * 2)), SUN)
        caption(d, i, f"{rounds} ROUNDS DONE" if rounds > 1 else "FOCUS COMPLETE")
    return animate(gradient((90, 80, 200), (220, 110, 190)), paint)


def scene_memory(frames, taken):
    """A photo from this day, or this week, in another year."""
    years = round((today() - taken).days / 365.25)
    exact = (taken.month, taken.day) == (today().month, today().day)
    lines = [f"{years} YEAR{'S' * (years > 1)} AGO", f"{calendar.month_abbr[taken.month].upper()} {taken.day} {taken.year}"]
    if not exact:
        lines[0] = f"THIS WEEK {taken.year}"
    out = scene_picture(frames)
    for i, im in enumerate(out):
        d = ImageDraw.Draw(im)
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, lines[i * 2 // len(out)], 57, SUN)
    return out


# ---------- festivals ----------
# Indian festivals, each with its own scene and dates.
def rays(d, i, x, y, colour, count=12):
    """Wide beams of light that turn slowly around a point."""
    for k in range(count):
        a = TURN * (k + i / FRAMES) / count
        d.polygon([(x, y)] + [(x + 70 * math.cos(a + e), y + 70 * math.sin(a + e)) for e in (0, math.pi / count)], fill=colour)


def moved(im, dx, dy, draw):
    """Draw something on its own sheet, and put that on the picture a little to the side."""
    sheet = Image.new("RGBA", im.size)
    draw(ImageDraw.Draw(sheet))
    im.paste(sheet, (round(dx), round(dy)), sheet)


def firework(d, i, x, y, r, colour, delay=0):
    """One firework: up, open, and gone. `delay` keeps several apart."""
    t = ((i + delay) % FRAMES) / FRAMES
    if t < .25:
        d.line((x, y + round(40 * (.25 - t) / .25), x, y + round(40 * (.25 - t) / .25) + 3), fill=SUN)
    elif t < .8:
        k = (t - .25) / .55
        for ray in range(10):
            a = TURN * ray / 10
            for back in (0, .18):
                q = r * max(0, k - back) ** .6
                px, py = x + round(q * math.cos(a)), y + round(q * math.sin(a) + 3 * k * k)
                d.rectangle((px, py, px + (not back), py + (not back)), fill=mix(WHITE if not back else colour, colour, k))


def diya(d, x, foot, i, n=0):
    """A clay lamp with its flame."""
    d.polygon([(x - 6, foot - 4), (x + 6, foot - 4), (x + 3, foot), (x - 3, foot)], fill=(200, 92, 50))
    d.line((x - 6, foot - 4, x + 6, foot - 4), fill=SUN)
    lean = round(2.4 * math.sin(TURN * i / FRAMES * 2 + n * 2))
    tall = round(6 + 2 * math.sin(TURN * i / FRAMES * 3 + n))
    d.polygon([(x - 2, foot - 6), (x + 2, foot - 6), (x + lean, foot - 6 - tall)], fill=(255, 140, 40))
    d.line((x, foot - 6, x, foot - 7), fill=(255, 250, 200))


def scene_diwali():
    """Oil lamps and fireworks."""
    def paint(im, d, i, turn):
        firework(d, i, 12, 24, 19, BUBBLE)
        firework(d, i, 51, 24, 19, AQUA, 12)
        firework(d, i, 32, 22, 17, SUN, 21)
        d.rectangle((0, 45, 63, 54), fill=(70, 30, 90))
        for k in range(8):  # a rangoli in front of the door
            a = TURN * k / 8
            d.ellipse((30 + 9 * math.cos(a), 49 + 3 * math.sin(a), 33 + 9 * math.cos(a), 51 + 3 * math.sin(a)), fill=(BUBBLE, SUN)[k % 2])
        for n, x in enumerate((8, 32, 56)):
            glow = 8 + 3 * math.sin(turn * 2 + n * 2)
            d.ellipse((x - glow, 38 - glow, x + glow, 38 + glow), fill=(96, 44, 100))
            diya(d, x, 50, i, n)
        pop_centre(d, "HAPPY", 2, WHITE)
        pop_centre(d, "DIWALI", 9, SUN)
        caption(d, i, "HAPPY DIWALI", "LIGHT AND LOVE")
    return animate(gradient((22, 12, 60), (74, 30, 104)), paint)


def scene_holi():
    """Clouds of colour."""
    # Where each cloud starts, and its colour.
    puffs = [(12, 24, CORAL), (50, 22, AQUA), (32, 20, SUN), (6, 40, (120, 220, 90)), (58, 40, BUBBLE), (24, 32, (170, 90, 240)), (42, 32, (255, 140, 50))]

    def paint(im, d, i, turn):
        for n, (x, y, c) in enumerate(puffs):
            # a cloud grows fast, and then thins out while it sinks
            t = ((i + n * 4) % FRAMES) / FRAMES
            r = 11 * min(1, t * 3)
            # the same grains in every picture
            rnd = random.Random(n)
            for k in range(26):
                a, q = rnd.random() * TURN, rnd.random() ** .5 * r * (1 + t * .4)
                if rnd.random() > t * .8 - .1:
                    d.rectangle((x + q * math.cos(a), y + q * math.sin(a) + t * 5, x + q * math.cos(a) + 1, y + q * math.sin(a) + t * 5 + 1), fill=c)
        d.rectangle((0, 50, 63, 54), fill=(120, 210, 120))
        # two dancers in white, who throw colour
        up = 9 if i % 15 < 8 else 3
        suited(d, 20, 52 - (i // 4 % 2), 1, WHITE, (236, 236, 246), 1, up)
        dressed(d, 44, 52 - (i // 4 + 1) % 2, -1, WHITE, (BUBBLE, AQUA, SUN), 0, up)
        # some of it lands on their clothes
        for x, y, c in ((18, 40, BUBBLE), (21, 43, AQUA), (19, 37, SUN), (43, 39, CORAL)):
            d.rectangle((x, y, x + 1, y + 1), fill=c)
        pop_centre(d, "HAPPY HOLI", 3, WHITE)
        caption(d, i, "HAPPY HOLI", "COLOR EVERYWHERE")
    return animate(gradient((120, 200, 250), (250, 240, 210)), paint)


def scene_ganesh():
    """Ganpati on red, with marigolds, modaks and a lamp."""
    gold, skin, shade = (255, 205, 60), (246, 172, 130), (222, 140, 104)

    def paint(im, d, i, turn):
        rays(d, i, 32, 28, (222, 52, 48))
        for x in range(1, 64, 5):  # marigolds
            y = 3 + 3 * math.sin(x / 63 * math.pi * 3) ** 2
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=((255, 120, 20), (255, 210, 40))[x // 5 % 2])

        def ganesh(d):
            flap_ = round(2 * math.sin(turn * 2))
            for side in (-1, 1):  # ears
                x = 32 + side * (13 + flap_ * .5)
                d.ellipse((x - 8, 21, x + 8, 39), fill=shade)
                d.ellipse((x - 5, 24, x + 5, 36), fill=(255, 200, 170))
            d.polygon([(23, 20), (41, 20), (37, 12), (32, 7), (27, 12)], fill=gold)  # crown
            d.rectangle((22, 19, 42, 21), fill=(255, 130, 30))
            for x in (26, 32, 38):
                d.point((x, 20), fill=WHITE)
            d.ellipse((30, 12, 34, 16), fill=(230, 60, 90))
            d.ellipse((21, 19, 43, 41), fill=skin)
            d.rectangle((23, 20, 41, 21), fill=(255, 130, 30))
            d.line((28, 24, 36, 24), fill=WHITE)  # tilak
            d.line((32, 23, 32, 27), fill=(220, 40, 60))
            for x in (26, 38):
                if i in (14, 15):
                    d.line((x - 1, 30, x + 1, 30), fill=PLUM)
                else:
                    d.rectangle((x - 1, 28, x, 31), fill=PLUM)
            trunk = [(32, 32), (32, 40), (32, 44), (30, 48), (26, 49 + flap_), (24, 47 + flap_)]
            d.line(trunk, fill=shade, width=8, joint="curve")
            d.line(trunk, fill=skin, width=6, joint="curve")
            for y in (37, 41, 45):
                d.line((30, y, 34, y), fill=shade)
            d.line((38, 38, 41, 42), fill=WHITE, width=2)  # one whole tusk, one short
            d.line((26, 38, 25, 40), fill=WHITE, width=2)
        moved(im, 4 * math.sin(turn), -1 - 2 * math.cos(turn * 2), ganesh)
        for n in range(12):  # petals
            x, y = (n * 23 + 5) % 64 + 3 * math.sin(turn + n), (n * 19 + i * 54 // FRAMES) % 54
            d.rectangle((x, y, x + 1, y + 1), fill=((255, 150, 40), (255, 236, 130))[n % 2])
        d.rectangle((3, 50, 15, 52), fill=gold)  # modaks on a plate
        for x in (5, 9, 13):
            d.polygon([(x - 2, 49), (x + 2, 49), (x, 44)], fill=CREAM)
        diya(d, 54, 53, i)
        caption(d, i, "GANPATI BAPPA", "MORYA!")
    return animate(gradient((150, 16, 34), (190, 30, 40)), paint)


def scene_raksha():
    """A rakhi that opens and closes on its thread."""
    def paint(im, d, i, turn):
        rays(d, i, 32, 29, (140, 40, 140))
        for y, c in ((27, CORAL), (29, SUN), (31, CORAL)):  # the thread
            d.line([(x, y + round(4 * math.sin(x / 7 + turn))) for x in range(64)], fill=c)
        for x in (4, 9, 54, 59):
            y = 29 + round(4 * math.sin(x / 7 + turn))
            d.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 205, 60))
        for ring, (r, size, c, n) in enumerate(((13, 5, BUBBLE, 10), (9, 4, SUN, 8), (5, 3, AQUA, 6))):
            r += 1.5 * math.sin(turn * 2 + ring)  # it breathes
            for k in range(n):
                a = TURN * k / n + (turn / n if ring % 2 else -turn / n)
                x, y = 32 + r * math.cos(a), 29 + r * math.sin(a)
                d.ellipse((x - size, y - size, x + size, y + size), fill=c)
                d.point((x, y), fill=WHITE)
        d.ellipse((28, 25, 36, 33), fill=(230, 50, 80))
        d.ellipse((30, 27, 33, 30), fill=WHITE)
        for n, (x, y) in enumerate(((9, 18), (54, 16), (12, 46), (52, 45))):
            if (i * 4 // FRAMES + n) % 2:
                sprite(d, ("..#..", "..#..", "#####", "..#..", "..#.."), x - 1, y - 1, {"#": WHITE})
        pop_centre(d, "HAPPY RAKHI", 3, WHITE)
        caption(d, i, "RAKSHA BANDHAN", "SIBLING LOVE")
    return animate(gradient((180, 60, 150), (250, 120, 130)), paint)


def scene_navratri(night=1):
    """Dancing in a circle, and which of the nine nights it is."""
    looks = ((CORAL, SUN), ((60, 180, 110), BUBBLE), ((90, 90, 230), SUN), (BUBBLE, AQUA))

    def paint(im, d, i, turn):
        for n in range(9):  # strings of lights
            x = n * 8
            d.line((x, 14 + (n % 2) * 3, x + 8, 14 + (1 - n % 2) * 3), fill=(120, 80, 150))
            d.rectangle((x - 1, 15 + (n % 2) * 3, x + 1, 17 + (n % 2) * 3), fill=(SUN, BUBBLE, AQUA)[(n + i // 5) % 3])
        d.ellipse((2, 43, 61, 58), fill=(110, 50, 130))
        order = []
        for n, look in enumerate(looks):  # dancing round in a circle
            a = turn + TURN * n / 4
            order.append((math.sin(a), n, 32 + 21 * math.cos(a), look))
        for depth, n, x, (skirt, dot) in sorted(order):
            feet = round(49 + 3 * depth)
            x = round(x)
            wide = 6 + (i // 3 + n) % 2
            d.line((x - 1, feet - 2, x - 1, feet), fill=SKIN)
            d.line((x + 1, feet - 2, x + 1, feet), fill=SKIN)
            d.polygon([(x - 1, feet - 11), (x + 1, feet - 11), (x + wide, feet - 2), (x - wide, feet - 2)], fill=skirt)
            for q in range(-wide + 1, wide, 3):
                d.point((x + q, feet - 3), fill=dot)
            d.rectangle((x - 2, feet - 15, x + 2, feet - 11), fill=dot)
            d.ellipse((x - 2, feet - 21, x + 2, feet - 16), fill=SKIN)
            d.rectangle((x - 2, feet - 22, x + 2, feet - 20), fill=HAIR)
            lift = 3 if (i // 4 + n) % 2 else 0
            for side in (-1, 1):  # arms and dandiya sticks
                d.line((x + side * 2, feet - 14, x + side * 5, feet - 15 - lift), fill=SKIN)
                d.line((x + side * 5, feet - 13 - lift, x + side * 5 + side, feet - 20 - lift), fill=SUN)
        pop_centre(d, "NAVRATRI", 4, SUN)
        caption(d, i, "HAPPY NAVRATRI", f"NIGHT {night} OF 9")
    return animate(gradient((40, 16, 80), (90, 36, 110)), paint)


def scene_dussehra():
    """The arrow flies, and good wins."""
    def paint(im, d, i, turn):
        firework(d, i, 10, 22, 10, SUN, 8)
        firework(d, i, 54, 20, 10, BUBBLE, 20)
        d.rectangle((0, 50, 63, 54), fill=(60, 40, 60))
        d.polygon([(38, 52), (54, 52), (51, 33), (41, 33)], fill=(190, 40, 50))  # Ravana, made of paper
        d.rectangle((40, 40, 52, 42), fill=SUN)
        for n in (-4, -3, -2, 2, 3, 4):
            x = 46 + n * 4
            y = 26 + abs(n) // 2
            d.rectangle((x - 1, y, x + 1, y + 4), fill=(240, 170, 90) if n % 2 else (224, 140, 70))
            d.line((x - 1, y - 1, x + 1, y - 1), fill=SUN)
        d.rectangle((43, 24, 49, 32), fill=(250, 180, 100))
        d.polygon([(42, 24), (50, 24), (48, 21), (46, 23), (44, 21)], fill=SUN)
        d.line((44, 27, 45, 27), fill=PLUM)
        d.line((47, 27, 48, 27), fill=PLUM)
        d.line((43, 30, 49, 30), fill=PLUM)
        if i < 12:  # the arrow
            x = 14 + i * 2
            d.line((x, 38, x + 9, 38 - i // 6), fill=CREAM)
            d.rectangle((x + 9, 37 - i // 6, x + 10, 38 - i // 6), fill=WHITE)
        else:
            for n in range(12):
                x, tall = 37 + n * 1.6, 5 + (n * 7 + i * 3) % 9 + (i - 12) // 2
                d.polygon([(x - 2, 52), (x + 2, 52), (x + (i + n) % 3 - 1, 52 - tall)], fill=((255, 90, 40), (255, 160, 40), SUN)[(n + i // 2) % 3])
        suited(d, 10, 52, 1, SUN, (255, 140, 50), 1, 6)
        d.arc((9, 30, 19, 46), 280, 80, fill=(150, 90, 50))
        pop_centre(d, "GOOD WINS!", 4, WHITE)
        caption(d, i, "HAPPY DUSSEHRA", "VIJAYADASHAMI")
    return animate(gradient((50, 24, 90), (220, 100, 80)), paint)


# These follow the moon, so each year is written out: Holi, Raksha Bandhan, Ganesh Chaturthi, Navratri's first night, Dussehra, Diwali.
FESTIVALS = {2027: ((3, 22), (8, 17), (9, 4), (9, 30), (10, 9), (10, 29)),
             2028: ((3, 11), (8, 5), (8, 23), (9, 19), (9, 27), (10, 17)),
             2029: ((3, 1), (8, 23), (9, 11), (10, 8), (10, 16), (11, 5)),
             2030: ((3, 20), (8, 13), (9, 1), (9, 28), (10, 6), (10, 26)),
             2031: ((3, 9), (8, 2), (9, 20), (10, 17), (10, 25), (11, 14)),
             2032: ((3, 27), (8, 20), (9, 8), (10, 5), (10, 14), (11, 2))}
FESTIVE = (("Holi", scene_holi), ("Raksha Bandhan", scene_raksha), ("Ganesh Chaturthi", scene_ganesh), ("Navratri", scene_navratri),
           ("Dussehra", scene_dussehra), ("Diwali", scene_diwali))


def festivals_today():
    """The scenes of today's festivals."""
    now = today()
    days = [datetime.date(now.year, *md) for md in FESTIVALS.get(now.year, ())]
    out = [scene for (name, scene), day in zip(FESTIVE, days) if day == now and name != "Navratri"]
    if days and days[3] <= now < days[4]:
        out.append(lambda: scene_navratri(min(9, (now - days[3]).days + 1)))
    return out


# ---------- cricket ----------
# Scores come as text such as "187/4 (18.2/20 ov, target 201)", so innings() takes them apart first.
def innings(text):
    """'247 & 200/2 (49 ov, target 300)' as (score, overs, target, runs) for the latest innings."""
    text = str(text or "")
    last = re.match(r"\s*((\d+)(?:/\d+)?d?)", text.split("(")[0].split("&")[-1])
    overs, target = re.search(r"([\d.]+)(?:/\d+)? ov", text), re.search(r"target (\d+)", text)
    return (last[1].upper() if last else "", overs[1] if overs else "", int(target[1]) if target else 0, int(last[2]) if last else 0)


class Cricket:
    """The next, current or latest match of the teams they follow."""
    URL = "https://site.api.espn.com/apis/personalized/v2/scoreboard/header?sport=cricket&dates="

    def __init__(self, cfg):
        self.cfg, self.match, self.looked_at, self.error, self.seen = cfg, None, 0, "", {}

    def read(self, event):
        """One match from the feed, or None if it is not one of our teams."""
        teams = [plain(t) for t in self.cfg["cricket"]]
        sides = [{"id": str(c["id"]), "full": plain(c["displayName"]), "name": plain(c.get("abbreviation") or c["displayName"]).removesuffix("-W")[:4],
                  "colour": str(c.get("color") or "").strip("#"), "score": c.get("score"), "won": c.get("winner") is True} for c in event["competitors"]]
        ours = next((n for t in teams for n, c in enumerate(sides) if c["full"] == t), None)
        if ours is None or len(sides) != 2:
            return None
        full = event.get("fullStatus") or {}
        said = plain(str(event.get("summary") or ""))
        return {"id": str(event["id"]), "rank": teams.index(sides[ours]["full"]), "state": event["status"], "sides": sides, "ours": ours, "kind": plain(str(event.get("eventType") or ""))[:8],
                "at": calendar.timegm(time.strptime(event["date"][:16], "%Y-%m-%dT%H:%M")), "batting": str(full.get("battingTeamId") or ""), "said": said,
                "result": plain(str(full.get("summary") or "")), "resting": said in ("STUMPS", "BAD LIGHT", "MATCH DELAYED", "RAIN", "NO PLAY")}

    def matches(self, when):
        """Our matches around a certain moment."""
        code, body, _ = fetch(self.URL + time.strftime("%Y%m%d", time.gmtime(when)))
        if code != 200:
            raise RuntimeError(f"Cricket scores answered {code}")
        out = []
        for sport in json.loads(body).get("sports") or []:
            for league in sport.get("leagues") or []:
                for event in league.get("events") or []:
                    try:
                        m = self.read(event)
                    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
                        continue
                    if m:
                        out.append(m)
        return out

    def poll(self):
        """Returns the seconds until the next look."""
        now = time.time()
        if not self.cfg["cricket"]:
            self.match = None
            return 60
        # Today's matches, and tomorrow's too if nothing is on.
        found = {m["id"]: m for m in self.matches(now)}
        if not any(m["state"] == "in" for m in found.values()):
            found.update({m["id"]: m for m in self.matches(now + 86400)})
        self.error, self.looked_at = "", now
        # When did each match end? Its result stays up for half a day. Zero for old ones, which are never shown.
        for m in found.values():
            if m["state"] == "post" and m["id"] not in self.seen:
                was = self.match and self.match["id"] == m["id"]
                self.seen[m["id"]] = now if was or m["kind"] != "TEST" and now - m["at"] < 72000 else 0
        worth = [m for m in found.values() if m["state"] == "in" or m["state"] == "pre" and now - 7200 < m["at"] < now + 86400
                 or m["state"] == "post" and now - self.seen[m["id"]] < 43200]
        # What is on, then results, then what is coming.
        worth.sort(key=lambda m: (("in", "post", "pre").index(m["state"]), m["rank"], m["at"]))
        self.match = worth[0] if worth else None
        # every minute and a half during play, every ten minutes during a break
        if self.match and self.match["state"] == "in":
            return 600 if self.match["resting"] else 90
        coming = [m["at"] - now for m in worth if m["state"] == "pre"]
        return max(120, min([10800] + coming))

    def phase(self):
        """'live', 'resting' (stumps or rain), 'today', 'over' or ''."""
        m, now = self.match, time.time()
        if not m:
            return ""
        if m["state"] == "in":
            return "resting" if m["resting"] else "live"
        if m["state"] == "post":
            return "over" if now - self.seen.get(m["id"], 0) < 43200 else ""
        return "today" if -7200 < m["at"] - now < 86400 else ""


def scene_cricket(m, phase):
    """The cricket match: before, during and after."""
    ours, theirs = m["sides"][m["ours"]], m["sides"][1 - m["ours"]]
    kind = f"WOMEN'S {m['kind'][:7]}".strip() if ours["full"].endswith(" WOMEN") else m["kind"]
    told = [innings(c["score"]) for c in m["sides"]]
    # Who is batting, if anybody.
    bat = next((n for n, c in enumerate(m["sides"]) if c["id"] == m["batting"]), None)
    # The strip below: what they need, which kind of match, and the overs.
    if phase in ("live", "resting"):
        notes = [m["said"][:15] if phase == "resting" else f"LIVE {kind}".strip() if len(kind) <= 10 else kind]
        if bat is not None:
            _, overs, target, runs = told[bat]
            notes = ([f"NEED {target - runs} TO WIN"[:15]] if target > runs else []) + notes
            notes += [f"{overs} OVERS"] if overs else []
    elif phase == "over":
        won = ours["won"]
        notes = [f"{ours['full'] if len(ours['full']) < 10 else ours['name']} WIN!" if won else f"{theirs['full'] if len(theirs['full']) < 11 else theirs['name']} WIN" if theirs["won"] else (m["result"] or "FULL TIME")[:15], "WHAT A MATCH!" if won else "GOOD GAME"]
    else:
        left = max(0, m["at"] - time.time())
        notes = [f"IN {int(left // 3600)}H{int(left % 3600 // 60):02d}M" if left >= 60 else "STARTING!", time.strftime("%a %I:%M%p", time.localtime(m["at"])).upper().replace(" 0", " "), kind or "CRICKET"]

    # a team's colour, lighter if it is very dark
    def tint(c):
        try:
            rgb = tuple(int(c["colour"][k:k + 2], 16) for k in (0, 2, 4))
        except ValueError:
            rgb = AQUA
        return mix(rgb, WHITE, .3) if sum(rgb) < 300 else rgb

    def paint(im, d, i, turn):
        # the ground, the pitch and the floodlights
        d.ellipse((-14, 34, 77, 74), fill=(70, 180, 96))
        d.ellipse((4, 41, 59, 66), fill=(92, 200, 112))
        d.polygon([(18, 45), (52, 45), (56, 51), (12, 51)], fill=(224, 196, 140))
        for x in (3, 60):
            d.rectangle((x - 2, 29, x + 2, 32), fill=(255, 250, 210))
        # The scores. Before the match only the names, with a V between them.
        for n, c in enumerate(m["sides"]):
            y = 2 + n * 13
            if phase == "today":
                if n:
                    break
                pop(d, "V", 31, 11, WHITE)
                for c, x in zip(m["sides"], (15, 50)):
                    k = 2 if len(c["name"]) <= 3 else 1
                    pop(d, c["name"], x - len(c["name"]) * 2 * k, 8 if k == 2 else 11, tint(c), k)
                break
            d.rectangle((1, y, 2, y + 10), fill=tint(c))
            pop(d, c["name"], 5, y + 3, WHITE)
            score = told[n][0] or ("BATS NEXT" if phase == "live" else "")
            k = 2 if len(score) <= 5 else 1
            pop(d, score, 63 - (len(score) * 4 - 1) * k, y + (0 if k == 2 else 3), SUN if n == bat else WHITE, k)
        # the batter and the ball
        blue = tint(ours)
        for x in (15, 17, 19):
            d.line((x, 41, x, 48), fill=CREAM)
        # the bat swings when the ball arrives
        swing = 11 <= i <= 17
        d.line((24, 44, 23, 49), fill=WHITE, width=1)
        d.line((26, 44, 27, 49), fill=WHITE, width=1)
        d.rectangle((23, 37, 27, 44), fill=blue)
        d.rectangle((24, 33, 27, 36), fill=SKIN)
        d.rectangle((23, 32, 28, 33), fill=mix(blue, PLUM, .4))
        if swing:
            d.line((27, 39, 34, 35), fill=(230, 180, 100), width=2)
        else:
            d.line((28, 39, 29, 47), fill=(230, 180, 100), width=2)
        # the ball bounces once, and then flies off in a high arc
        if i < 13:
            bx, by = 62 - i * 2.2, 38 + 8 * abs(math.sin(i / 12 * math.pi * 1.2))
        else:
            q = (i - 13) / 16
            bx, by = 34 + q * 34, 40 - 44 * q + 20 * q * q
        d.rectangle((bx - 1, by - 1, bx, by), fill=(230, 50, 50))
        if phase == "over" and ours["won"]:
            confetti(d, i, 31, 20)
        # a red light while they play
        if phase == "live" and i % 15 < 9:
            d.rectangle((60, 57 - 5, 61, 57 - 4), fill=CORAL)
        caption(d, i, *notes)
    out = animate(gradient((14, 24, 74), (40, 70, 140)), paint)
    out.ms = 170 if len(notes) > 2 else 130
    return out


def recap_day():
    """True on the last day of the year and the first."""
    now = today()
    return (now.month, now.day) in ((12, 31), (1, 1))


# ---------- party games ----------
# Guests play on their phones, and the wall shows the question, the drawing or the storm of emoji.
PAINT = 32
PAINTS = ((30, 16, 52), WHITE, CORAL, (255, 150, 50), SUN, (110, 210, 100), AQUA, (70, 110, 240), (160, 90, 230), BUBBLE, (150, 95, 60), (214, 150, 110))
MOJI = {  # nine pixels wide
    "heart": ((".rr...rr.", "rrrr.rrrr", "rwrrrrrrr", "rrrrrrrrr", ".rrrrrrr.", "..rrrrr..", "...rrr...", "....r...."), {"r": CORAL, "w": WHITE}),
    "laugh": (("..yyyyy..", ".yyyyyyy.", "ykkyyykky", "bkyyyyykb", "byyyyyyyb", "ywwwwwwwy", ".ykkkkky.", "..yyyyy.."), {"y": SUN, "k": PLUM, "w": WHITE, "b": (90, 190, 255)}),
    "fire": (("....o....", "...oo....", "..ooo..o.", ".ooroo.oo", ".oorroooo", "oorryroo.", "oryyyroo.", ".oryyro.."), {"o": (255, 120, 40), "r": (255, 170, 50), "y": (255, 235, 120)}),
    "party": ((".b...p..g", "...y...b.", "..g.oo.p.", ".y.oyyo..", "..oyppo.b", ".oyppo..y", "oyyoo..g.", "ooo...p.."), {"b": AQUA, "p": BUBBLE, "g": (120, 230, 120), "y": SUN, "o": (255, 150, 50)}),
    "star": (("....y....", "....y....", "...yyy...", "yyyyyyyyy", ".yywyyyy.", "..yyyyy..", "..yy.yy..", ".y.....y."), {"y": SUN, "w": WHITE}),
    "pizza": (("ccccccccc", "cyyyyyyyc", ".yrryyyy.", ".yrryyry.", "..yyyyr..", "..yryy...", "...yy....", "...y....."), {"c": (200, 130, 70), "y": SUN, "r": CORAL}),
    "dog": (("bb.www.bb", "bbwwwwwbb", "bwkwwwkwb", "bwwwwwwwb", ".wwkkkww.", ".wwwkwww.", "..wwpww..", "...wpw..."), {"w": WOOL, "b": SPOT, "k": PLUM, "p": BUBBLE}),
    "wow": (("..yyyyy..", ".yyyyyyy.", "yywkykwyy", "yywkykwyy", "yyyyyyyyy", "yyykkkyyy", ".yykkkyy.", "..ykkky.."), {"y": SUN, "k": PLUM, "w": WHITE})}


def scene_storm(names):
    """Emoji from the guests, all over the wall."""
    names = (list(names) or list(MOJI))[-16:]
    while len(names) < 12:
        names = names + names

    def paint(im, d, i, turn):
        for n, name in enumerate(names):
            speed = 1 + n % 2
            y = (n * 31 + i * 80 * speed // FRAMES) % 80 - 12
            x = (n * 19 + 3) % 58 + round(2 * math.sin(turn + n)) - 1
            sprite(d, *(MOJI[name][0], x, y, MOJI[name][1]))
    return animate(gradient((120, 70, 220), (240, 110, 170)), paint)


def scene_poll(question, options, counts, done):
    """A question with a bar for every answer."""
    total, best = sum(counts), max(counts)
    winners = [o for o, c in zip(options, counts) if c == best]
    asked = wrap(question, 15, 3)
    asked = [line for line in asked if line]
    # The more answers, the thinner the bars.
    top = 3 + len(asked) * 7
    high = min(12, (54 - top) // len(options))

    def paint(im, d, i, turn):
        # when it is over: the winner, or a tie
        if done:
            confetti(d, i, 41, 24)
            if not total:
                pop_centre(d, "NO VOTES?!", 24, WHITE)
            else:
                pop_centre(d, "IT'S A TIE!" if len(winners) > 1 else "THE WINNER IS", 8, WHITE)
                for n, o in enumerate(winners[:3]):
                    o = plain(o)[:15]
                    k = 2 if len(o) <= 7 and len(winners) < 3 else 1
                    pop_centre(d, o, (34 if len(winners) > 1 else 40) - 14 + n * 14 + round(math.sin(turn * 2 + n)), SUN, k)
            return caption(d, i, f"{best} OF {total} VOTES" if total else "TRY AGAIN")
        # while it runs: the question, and a bar for every answer. The one with most votes is full
        for n, line in enumerate(asked):
            centre(d, line, 2 + n * 7, WHITE)
        for n, (o, c) in enumerate(zip(options, counts)):
            y, colour = top + n * high, (CORAL, AQUA, (255, 170, 50), BUBBLE)[n % 4]
            d.rectangle((2, y, 61, y + high - 2), fill=(66, 40, 110))
            if c:
                d.rectangle((2, y, 2 + 59 * c // max(best, 1), y + high - 2), fill=mix(colour, PLUM, .25))
            text_y = y + (high - 1 - 5) // 2
            write(d, plain(o)[:11], 4, text_y, WHITE)
            write(d, str(c), 60 - len(str(c)) * 4 + 1, text_y, SUN)
        caption(d, i, "VOTE BY PHONE!", f"{total} VOTE{'S' * (total != 1)} SO FAR")
    return animate(gradient((58, 28, 110), (110, 50, 150)), paint)


TURN_PAGE = 20  # seconds for each line, if they are too long to be up together


def scene_truths(name, lines, counts, lie, done):
    """Three statements, the votes, and at the end which one was the lie."""
    rows = [wrap(line, 13, 4) for line in lines]
    if not done and sum(map(len, rows)) <= 6:  # they fit together
        def all_three(im, d, i, turn):
            pop_centre(d, f"{plain(name)[:10] or 'A GUEST'} SAYS", 2, WHITE)
            y = 9 + (6 - sum(map(len, rows))) // 2
            for n, row in enumerate(rows):
                tall = len(row) * 6 + 2
                d.rounded_rectangle((1, y, 62, y + tall), 2, fill=(CORAL, (20, 160, 156), (240, 130, 40))[n])
                pop(d, str(n + 1), 4, y + tall // 2 - 2 + round(math.sin(turn + n * 2)), SUN)
                for k, line in enumerate(row):
                    write(d, line, 11, y + 2 + k * 6, WHITE)
                y += tall + 1 + (sum(map(len, rows)) < 5)
            caption(d, i, "SPOT THE LIE!", "VOTE BY PHONE", f"{sum(counts)} VOTE{'S' * (sum(counts) != 1)}")
        return animate(gradient((58, 28, 110), (110, 50, 150)), all_three)

    page = int(time.time() // TURN_PAGE)

    def paint(im, d, i, turn):
        n = lie if done else (page + i * 3 // FRAMES) % 3
        colour = (CORAL, (20, 160, 156), (240, 130, 40))[n]
        d.rounded_rectangle((2, 12, 61, 52), 4, fill=colour)
        pop_centre(d, "THE LIE WAS" if done else f"{plain(name)[:10] or 'A GUEST'} SAYS", 3, WHITE)
        pop(d, str(n + 1), 28, 15, SUN, 2)
        for k, line in enumerate(wrap(lines[n], 14, 3)):
            centre(d, line, 29 + k * 7, WHITE)
        if done:
            confetti(d, i, 9, 16)
            caption(d, i, f"{counts[lie]} GOT IT RIGHT")
        else:
            caption(d, i, "SPOT THE LIE!", "VOTE BY PHONE", f"{sum(counts)} VOTE{'S' * (sum(counts) != 1)}")
    out = animate(gradient((58, 28, 110), (110, 50, 150)), paint)
    out.ms = 130 if done else 330  # slow enough to read
    return out


def drawing(grid):
    """What the guests painted together, as a small picture."""
    im = Image.new("RGB", (PAINT, PAINT))
    im.putdata([PAINTS[c] for c in grid])
    return im


def scene_drawing(grid):
    """The painting on the wall."""
    if any(grid):
        return Loop([drawing(grid).resize((64, 64), Image.NEAREST)])

    def paint(im, d, i, turn):
        for n, x in enumerate(range(4, 60, 5)):
            y = 22 + round(5 * math.sin(turn + n / 2))
            d.rectangle((x, y, x + 4, y + 2), fill=PAINTS[2 + n % 8])
        pop_centre(d, "DRAW ON ME!", 6, WHITE)
        d.polygon([(28, 46), (31, 38), (40, 29), (44, 33), (35, 42)], fill=SUN)
        d.polygon([(28, 46), (31, 38), (35, 42)], fill=CREAM)
        caption(d, i, "USE YOUR PHONE", "ALL TOGETHER")
    return animate(blank(PAINTS[0])[0], paint)


# ---------- the wheel ----------
# A wheel that decides. The winner is chosen first, and the wheel is drawn so that it stops there.
def read_wheel(line):
    """'Dinner: Tacos, Dosa' as (name, choices), or None."""
    name, _, rest = str(line).partition(":")
    choices = [c.strip()[:20] for c in rest.split(",") if plain(c)][:8]
    return (name.strip()[:20], choices) if plain(name) and len(choices) > 1 else None


def wheel(d, cx, cy, r, n, angle):
    """The wheel of choices, turned by `angle`."""
    for k in range(n):
        d.pieslice((cx - r, cy - r, cx + r, cy + r), math.degrees(angle) + 360 * k / n, math.degrees(angle) + 360 * (k + 1) / n,
                   fill=(CORAL, SUN, AQUA, BUBBLE, (120, 210, 100), (255, 150, 50), (110, 120, 250), CREAM)[k])
    for k in range(12):
        a = angle + TURN * k / 12
        d.point((cx + (r - 1) * math.cos(a), cy + (r - 1) * math.sin(a)), fill=WHITE)
    d.ellipse((cx - 3, cy - 3, cx + 3, cy + 3), fill=PLUM)
    d.polygon([(cx - 3, cy - r - 4), (cx + 3, cy - r - 4), (cx, cy - r + 3)], fill=WHITE)


def scene_spin(name, choices):
    """The wheel spins, slower and slower, up to the winner."""
    def paint(im, d, i, turn):
        wheel(d, 32, 33, 19, len(choices), turn * 2)
        pop_centre(d, plain(name)[:15], 2, WHITE)
        caption(d, i, "ROUND AND ROUND", plain(choices[i * 2 % len(choices)])[:15])
    out = animate(gradient((70, 40, 170), (190, 80, 180)), paint)
    out.ms = 70
    return out


def scene_picked(name, choices, pick):
    """What the wheel picked."""
    said = wrap(choices[pick], 7, 2) if all(len(w) <= 7 for w in plain(choices[pick]).split()) else wrap(choices[pick], 15, 2)
    k = 2 if all(len(line) <= 7 for line in said) else 1

    def paint(im, d, i, turn):
        # stopped with the winning slice under the pointer
        wheel(d, 32, 66, 22, len(choices), -TURN / 4 - TURN * (pick + .5) / len(choices) + .06 * math.sin(turn * 2))
        d.rectangle((0, 0, 63, 39), fill=(70, 40, 170))
        confetti(d, i, 17, 20)
        pop_centre(d, plain(name)[:15], 3, WHITE)
        for n, line in enumerate(line for line in said if line):
            pop_centre(d, line, (13 if len([x for x in said if x]) > 1 else 19) + n * 13 + round(math.sin(turn * 2)), SUN, k)
        d.polygon([(28, 39), (36, 39), (32, 46)], fill=WHITE)
        caption(d, i, "THE WHEEL SAYS!", "NO TAKEBACKS")
    return animate(gradient((70, 40, 170), (190, 80, 180)), paint)


# ---------- love notes ----------
# A letter that opens, for now or for a time that somebody picked.
def scene_note(text, who):
    """A love note."""
    lines = [line for line in wrap(text, 13, 5) if line]

    def paint(im, d, i, turn):
        hearts_up(d, i, 8, 54, 3, 50)
        hearts_up(d, (i + 12) % FRAMES, 56, 54, 3, 50)
        up = min(1, i / 7)
        letter = 40 - round(34 * up)
        d.rectangle((4, 34, 59, 54), fill=(236, 120, 150))  # inside of the envelope
        d.polygon([(4, 34), (59, 34), (32, 20 if i < 3 else 22)], fill=(250, 140, 170))
        d.rounded_rectangle((5, letter, 58, letter + 42), 2, fill=CREAM)
        for n, line in enumerate(lines):
            write(d, line, (64 - len(line) * 4 + 1) // 2, letter + 4 + (max(0, 4 - len(lines)) * 3) + n * 7, PLUM)
        d.polygon([(4, 34), (4, 54), (59, 54), (59, 34), (32, 48)] if len(lines) < 4 and i < 9 else [(4, 46), (4, 54), (59, 54), (59, 46), (32, 53)], fill=BUBBLE)
        if i < 4:
            heart(d, 31, 46, CORAL)
        caption(d, i, "A NOTE FOR YOU" if not plain(who) else f"LOVE, {plain(who)[:9]}")
    out = animate(gradient((255, 150, 170), (255, 200, 180)), paint)
    out.ms = 200
    return out


# ---------- the year ----------
# At the end of the year: what the wall saw, one number at a time.
def scene_recap(year, card):
    """One line of the year: (heading, big, small)."""
    title, big, small = card
    lines = wrap(big, 7, 2) if all(len(w) <= 7 for w in plain(big).split()) else wrap(big, 15, 2)
    lines = [line for line in lines if line]
    k = 2 if all(len(line) <= 7 for line in lines) else 1

    def paint(im, d, i, turn):
        for ray in range(10):
            a = TURN * (ray + i / FRAMES) / 10
            d.polygon([(32, 28), (32 + 60 * math.cos(a), 28 + 60 * math.sin(a)), (32 + 60 * math.cos(a + .3), 28 + 60 * math.sin(a + .3))], fill=(104, 62, 190))
        confetti(d, i, year, 18)
        pop_centre(d, title, 6, WHITE)
        for n, line in enumerate(lines):
            pop_centre(d, line, (18 if len(lines) > 1 else 24) + n * 14 + round(math.sin(turn * 2 + n)), SUN, k)
        caption(d, i, *([small] if small else []), f"OUR {year}")
    return animate(gradient((60, 30, 130), (130, 60, 180)), paint)


MORNING = ("sunrise", "forecast", fun_brush_teeth, fun_coffee, "forecast", fun_stretch, fun_make_bed, fun_breakfast_pets, fun_toaster)


def minutes(text, fallback):
    """Minutes since midnight from a time like 07:30, or the fallback."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(text).strip())
    return int(m[1]) * 60 + int(m[2]) if m and int(m[1]) < 24 and int(m[2]) < 60 else fallback


# ---------- the world outside ----------
# The weather, which animation suits it (FUN), and QR codes.
class Weather:
    """The weather at home and in the other cities."""
    URL = "https://api.open-meteo.com/v1/forecast?latitude={}&longitude={}&current=temperature_2m,weather_code,is_day,wind_speed_10m&daily=sunset,temperature_2m_max,temperature_2m_min,precipitation_probability_max&forecast_days=1&timezone=auto"

    def __init__(self, cfg):
        self.cfg, self.data, self.at, self.error = cfg, None, 0, ""
        self.away = {}  # city name: (when, what it is like)

    def poll(self):
        """Look outside. What was known stays if this fails."""
        if self.cfg["lat"] is not None:
            self.data = self.look(self.cfg["lat"], self.cfg["lon"])
            self.at, self.error = time.time(), ""

    def poll_cities(self):
        """Look at the other cities."""
        for name, _, lat, lon in CITIES:
            self.away[name] = (time.time(), self.look(lat, lon))

    def cities(self):
        """The time in each city, with the weather if it is known."""
        out = []
        for name, zone, *_ in CITIES:
            t = datetime.datetime.fromtimestamp(time.time(), zoneinfo.ZoneInfo(zone))
            hour = t.hour + t.minute / 60
            at, w = self.away.get(name, (0, None))
            w = w if w and time.time() - at < 7200 else {"sky": "clear", "c": None, "night": hour < 6.5 or hour > 19}
            out.append({**w, "name": name, "hour": hour, "weekday": t.strftime("%a").upper(), "half": t.strftime("%p").upper(),
                        "time24": t.strftime("%H:%M"), "time12": t.strftime("%I:%M").lstrip("0"), "temp": self.show(w["c"]), "unit": "C" if self.cfg["celsius"] else "F"})
        return out

    def show(self, c):
        """A temperature the way the host likes it."""
        return None if c is None else round(c if self.cfg["celsius"] else c * 9 / 5 + 32)

    def look(self, lat, lon):
        """The weather in one place. Raises when the answer makes no sense."""
        code, body, _ = fetch(self.URL.format(lat, lon))
        if code != 200:
            raise RuntimeError(f"Weather answered {code}")
        d = json.loads(body)
        now, n = d["current"], figure(d["current"]["weather_code"])
        c, wind = figure(now["temperature_2m"]), figure(now["wind_speed_10m"], 0)
        if n is None or c is None:
            raise ValueError("The weather came in a form I do not know")
        first = lambda name: figure((d["daily"].get(name) or [None])[0])
        sky = ("storm" if n >= 95 else "snow" if n in (71, 73, 75, 77, 85, 86) else "rain" if n >= 51 else
               "fog" if n in (45, 48) else "wind" if wind >= 32 else "cloud" if n == 3 else "clear")
        sunset = d["daily"]["sunset"][0][11:16].split(":")
        return {"sky": sky, "c": c, "night": not now["is_day"], "sunset": int(sunset[0]) + int(sunset[1]) / 60,
                     "max": first("temperature_2m_max"), "min": first("temperature_2m_min"), "wet": first("precipitation_probability_max") or 0}

    def now(self):
        """What it is like outside, or a guess from the clock when there is no forecast."""
        t = time.localtime()
        hour = t.tm_hour + t.tm_min / 60
        w = {"sky": "clear", "night": hour < 6.5 or hour > 19, "temp": None, "c": None, "sunset": 18.5, "hour": hour,
             "day": (t.tm_mon, t.tm_mday), "unit": "C" if self.cfg["celsius"] else "F", "known": False}
        if self.data and time.time() - self.at < 7200:
            w.update(self.data, known=True, temp=self.show(self.data["c"]), high=self.show(self.data["max"]), low=self.show(self.data["min"]))
        return w


# ---------- the scene maker ----------
# Invents scenes: a hero, something to do and a place, plus a hat, a friend and the weather. invent() picks the parts,
# scene_made() draws them. To add a hero, an act or a place, add one entry to HEROES, ACTS or PLACES, and it mixes with all the rest.
ROAD = 51  # where feet touch the ground. The caption starts just below.
INKY = (36, 24, 60)


# The heroes: all the same size, seen from the front, so that every hat and every act fits every one of them.
# name: (fur, face, ears, colour inside the ears, something of its own)
HEROES = {
    "CAT": ((255, 160, 70), (255, 226, 190), "cat", (255, 150, 160), "stripes"), "BLACK CAT": ((70, 62, 96), (110, 100, 140), "cat", (255, 150, 170), ""),
    "FOX": ((240, 110, 50), (255, 246, 232), "cat", (70, 40, 50), ""), "BEAR": ((160, 104, 66), (224, 180, 130), "round", (224, 180, 130), ""),
    "PANDA": ((250, 250, 250), (250, 250, 250), "round", (50, 46, 66), "panda"), "BUNNY": ((246, 236, 246), (255, 255, 255), "long", (255, 170, 190), ""),
    "PENGUIN": ((52, 60, 104), (255, 255, 255), "", None, "beak"), "FROG": ((110, 206, 90), (196, 240, 150), "frog", None, ""),
    "RACCOON": ((150, 150, 172), (236, 236, 244), "cat", (70, 66, 90), "mask"), "KOALA": ((156, 166, 186), (206, 212, 226), "big", (255, 200, 210), "nose"),
    "DOG": ((255, 252, 244), (255, 252, 244), "flop", (168, 104, 60), "patch"), "CORGI": ((236, 156, 80), (255, 250, 240), "cat", (255, 190, 180), "blaze"),
    "PIG": ((255, 170, 190), (255, 196, 210), "cat", (236, 120, 150), "snout"), "TIGER": ((255, 150, 40), (255, 240, 220), "round", (60, 40, 50), "stripes"),
    "MONKEY": ((140, 90, 60), (250, 208, 160), "big", (250, 208, 160), ""), "LION": ((246, 190, 90), (255, 230, 170), "mane", (190, 100, 40), ""),
    "UNICORN": ((252, 246, 255), (255, 232, 246), "cat", (255, 170, 210), "horn"), "ROBOT": ((150, 190, 214), (40, 50, 90), "robot", (255, 92, 77), "screen"),
    "ALIEN": ((140, 230, 120), (140, 230, 120), "alien", (255, 130, 190), "alien"), "GHOST": ((244, 246, 255), (244, 246, 255), "", None, "ghost"),
    "DINO": ((80, 190, 130), (200, 244, 190), "spikes", (255, 200, 70), ""), "AXOLOTL": ((255, 176, 200), (255, 206, 220), "gills", (236, 84, 130), ""),
    "DUCK": ((255, 222, 80), (255, 236, 140), "tuft", (255, 222, 80), "beak"), "COW": ((252, 250, 250), (255, 200, 210), "cat", (60, 50, 70), "cow"),
    "AVOCADO": ((94, 150, 60), (224, 236, 140), "food", None, "stone"), "DONUT": ((222, 160, 96), (255, 130, 190), "food", None, "sprinkles"), "CACTUS": ((70, 176, 110), (70, 176, 110), "food", None, "spines"),
}
HATS = ("", "", "party", "beanie", "crown", "top hat", "cap", "shades", "headphones", "flower", "bow", "wizard", "cowboy", "chef", "propeller", "scarf")


def put_hat(d, hat, x, y, colour, i=0):
    """Something to wear. (x, y) is the top of the head."""
    dark = mix(colour, PLUM, .35)
    if hat == "party":
        d.polygon([(x - 4, y + 2), (x + 4, y + 2), (x, y - 8)], fill=colour)
        d.line((x - 2, y - 2, x + 3, y), fill=WHITE)
        d.ellipse((x - 1, y - 10, x + 1, y - 8), fill=SUN)
    elif hat == "beanie":
        d.pieslice((x - 8, y - 4, x + 8, y + 10), 180, 360, fill=colour)
        d.rectangle((x - 8, y + 2, x + 8, y + 4), fill=dark)
        d.ellipse((x - 2, y - 7, x + 2, y - 3), fill=WHITE)
    elif hat == "crown":
        d.polygon([(x - 6, y + 2), (x - 6, y - 5), (x - 3, y - 1), (x, y - 6), (x + 3, y - 1), (x + 6, y - 5), (x + 6, y + 2)], fill=SUN)
        for k in (-4, 0, 4):
            d.point((x + k, y + 1), fill=CORAL)
    elif hat == "top hat":
        d.rectangle((x - 5, y - 9, x + 5, y + 1), fill=INKY)
        d.rectangle((x - 5, y - 2, x + 5, y - 1), fill=colour)
        d.rectangle((x - 9, y + 1, x + 9, y + 2), fill=INKY)
    elif hat == "cap":
        d.pieslice((x - 8, y - 4, x + 8, y + 10), 180, 360, fill=colour)
        d.rectangle((x + 2, y + 3, x + 13, y + 4), fill=dark)
    elif hat == "shades":
        d.rectangle((x - 8, y + 6, x + 8, y + 7), fill=INKY)
        for s in (-7, 1):
            d.rounded_rectangle((x + s, y + 6, x + s + 6, y + 10), 1, fill=INKY)
            d.line((x + s + 1, y + 8, x + s + 2, y + 7), fill=WHITE)
    elif hat == "headphones":
        d.arc((x - 11, y - 3, x + 11, y + 19), 180, 360, fill=colour, width=2)
        for s in (-12, 9):
            d.rounded_rectangle((x + s, y + 5, x + s + 3, y + 12), 1, fill=dark)
    elif hat == "flower":
        for a in range(5):
            px, py = x + 6 + 2.6 * math.cos(TURN * a / 5), y + 2 + 2.6 * math.sin(TURN * a / 5)
            d.ellipse((px - 1.5, py - 1.5, px + 1.5, py + 1.5), fill=colour)
        d.rectangle((x + 5, y + 1, x + 7, y + 3), fill=SUN)
    elif hat == "bow":
        d.polygon([(x, y + 1), (x - 7, y - 4), (x - 7, y + 5)], fill=colour)
        d.polygon([(x, y + 1), (x + 7, y - 4), (x + 7, y + 5)], fill=colour)
        d.rectangle((x - 1, y - 1, x + 1, y + 2), fill=dark)
    elif hat == "wizard":
        d.polygon([(x - 7, y + 2), (x + 7, y + 2), (x + 3, y - 12)], fill=(104, 70, 190))
        d.rectangle((x - 10, y + 2, x + 10, y + 3), fill=(80, 50, 150))
        for px, py in ((-2, 0), (2, -4), (4, 0)):
            d.point((x + px, y + py), fill=SUN)
    elif hat == "cowboy":
        d.rounded_rectangle((x - 5, y - 6, x + 5, y + 2), 2, fill=(170, 104, 60))
        d.line((x - 5, y, x + 5, y), fill=colour)
        d.rounded_rectangle((x - 12, y + 1, x + 12, y + 3), 1, fill=(140, 84, 50))
    elif hat == "chef":
        for k in (-4, 0, 4):
            d.ellipse((x + k - 4, y - 9, x + k + 4, y - 1), fill=WHITE)
        d.rectangle((x - 5, y - 4, x + 5, y + 2), fill=(232, 232, 244))
    elif hat == "propeller":
        d.pieslice((x - 7, y - 3, x + 7, y + 9), 180, 270, fill=CORAL)
        d.pieslice((x - 7, y - 3, x + 7, y + 9), 270, 360, fill=AQUA)
        d.line((x, y - 7, x, y - 3), fill=PLUM)
        wide = (6, 2)[i // 2 % 2]
        d.line((x - wide, y - 7, x + wide, y - 7), fill=SUN, width=2)
    elif hat == "scarf":
        d.rounded_rectangle((x - 7, y + 14, x + 7, y + 17), 1, fill=colour)
        d.rectangle((x + 3, y + 16, x + 6, y + 23 + i // 3 % 2), fill=dark)


def critter(d, name, x, y, i=0, arms="down", hat="", colour=CORAL, asleep=False, stride=0):
    """A hero, 31 pixels high with ears. (x, y) is the ground between the feet. `arms` is down, up, out, left or right."""
    fur, face, ears, inner, own = HEROES[name]
    shade, top = mix(fur, PLUM, .22), y - 26
    # the legs, which step if stride is set, and the arms
    step = round(stride * 2 * math.sin(TURN * i / 7.5))
    if own == "ghost":
        for k in range(-5, 6):
            d.line((x + k, y - 8, x + k, y - 3 + (k + i // 4) % 3), fill=shade if abs(k) > 3 else fur)
    else:
        for s in (-1, 1):
            lift = max(0, s * step)
            d.rectangle((x + s * 3 - 1, y - 4, x + s * 3 + 1, y - lift), fill=shade)
            d.point((x + s * 3 + 2, y - lift), fill=shade)
    wave = round(1.5 * math.sin(TURN * i / 10))
    for s in (-1, 1):
        high = arms == "up" or arms == ("left" if s < 0 else "right")
        hand = (x + s * 11, y - 14 + s * wave) if high else (x + s * 11, y - 9 + s * wave) if arms == "out" else (x + s * 8, y - 5)
        d.line((x + s * 4, y - 9, *hand), fill=shade if own != "ghost" else fur, width=3)
    if ears == "food":  # one big shape with a face on it
        if name == "AVOCADO":
            d.ellipse((x - 10, y - 18, x + 10, y - 2), fill=fur)
            d.ellipse((x - 7, top - 2, x + 7, y - 9), fill=fur)
            d.ellipse((x - 8, y - 17, x + 8, y - 4), fill=face)
            d.ellipse((x - 5, top, x + 5, y - 9), fill=face)
            d.ellipse((x - 4, y - 11, x + 4, y - 4), fill=(150, 90, 50))
            d.point((x - 2, y - 9), fill=(220, 170, 120))
        elif name == "DONUT":
            d.ellipse((x - 12, top, x + 12, y - 3), fill=fur)
            d.ellipse((x - 11, top, x + 11, y - 5), fill=face)
            for k in range(12):
                a = TURN * k / 12 + .2
                d.line((x + 9 * math.cos(a), y - 15 + 7.5 * math.sin(a), x + 9 * math.cos(a) + k % 2, y - 15 + 7.5 * math.sin(a) + 1), fill=(SUN, AQUA, WHITE, MINT)[k % 4])
        else:
            d.rounded_rectangle((x - 7, top, x + 7, y - 2), 6, fill=fur)
            for k in (-4, 0, 4):
                d.line((x + k, top + 3, x + k, y - 4), fill=mix(fur, PLUM, .15))
            for px, py in ((-6, -8), (5, -6), (-2, -6), (6, -20), (-6, -22)):
                d.point((x + px, y + py), fill=CREAM)
            d.ellipse((x - 2, top - 3, x + 3, top + 1), fill=BUBBLE)
    else:
        # the ears go behind the head
        if ears == "cat":
            for s in (-1, 1):
                d.polygon([(x + s * 9, top + 7), (x + s * 8, top - 4), (x + s * 2, top + 1)], fill=fur)
                d.polygon([(x + s * 7, top + 4), (x + s * 7, top - 1), (x + s * 4, top + 1)], fill=inner)
        elif ears in ("round", "big"):
            r = 4 if ears == "round" else 6
            for s in (-1, 1):
                ex, ey = x + s * (7 if r == 4 else 10), top + (1 if r == 4 else 5)
                d.ellipse((ex - r, ey - r, ex + r, ey + r), fill=inner if own == "panda" else fur)
                d.ellipse((ex - r + 2, ey - r + 2, ex + r - 2, ey + r - 2), fill=inner)
        elif ears == "long":
            for s in (-1, 1):
                d.rounded_rectangle((x + s * 4 - 2, top - 9 + (s > 0) * (i // 8 % 2), x + s * 4 + 2, top + 5), 2, fill=fur)
                d.line((x + s * 4, top - 6, x + s * 4, top + 2), fill=inner)
        elif ears == "mane":
            for k in range(12):
                a = TURN * k / 12
                d.ellipse((x + 10 * math.cos(a) - 4, top + 8 + 9 * math.sin(a) - 4, x + 10 * math.cos(a) + 4, top + 8 + 9 * math.sin(a) + 4), fill=inner)
        elif ears == "spikes":
            for k in (-6, 0, 6):
                d.polygon([(x + k - 3, top + 3), (x + k + 3, top + 3), (x + k, top - 4 + abs(k) // 3)], fill=inner)
        elif ears == "gills":
            for s in (-1, 1):
                for k in (-3, 1, 5):
                    d.line((x + s * 7, top + 7 + k // 2, x + s * 13, top + 5 + k + wave), fill=inner, width=2)
        elif ears in ("alien", "robot"):
            for s in (-1, 1) if ears == "alien" else (0,):
                d.line((x + s * 3, top + 1, x + s * 6, top - 4), fill=shade)
                d.ellipse((x + s * 6 - 1, top - 6, x + s * 6 + 1, top - 4), fill=inner if i // 4 % 2 else SUN)
        # the body, with a lighter tummy
        if own == "ghost":
            d.rectangle((x - 6, y - 13, x + 6, y - 6), fill=fur)
        else:
            d.rounded_rectangle((x - 5, y - 13, x + 5, y - 3), 3, fill=fur)
            d.ellipse((x - 3, y - 11, x + 3, y - 4), fill=face if own != "screen" else shade)
        # the head
        if ears == "robot":
            d.rounded_rectangle((x - 9, top, x + 9, top + 14), 3, fill=fur)
            d.rounded_rectangle((x - 7, top + 3, x + 7, top + 12), 2, fill=face)
        else:
            d.ellipse((x - 9, top, x + 9, top + 15), fill=fur)
        if ears == "frog":
            for s in (-1, 1):
                d.ellipse((x + s * 5 - 4, top - 4, x + s * 5 + 4, top + 4), fill=fur)
        elif ears == "flop":
            for s in (-1, 1):
                d.ellipse((x + s * 9 - 3, top + 2, x + s * 9 + 3, top + 13 + wave), fill=inner)
        elif ears == "tuft":
            d.line((x, top, x + 2, top - 4), fill=fur, width=2)
        if name in ("CAT", "FOX", "TIGER", "RACCOON", "PENGUIN", "CORGI", "MONKEY", "LION", "DINO", "BEAR", "AXOLOTL"):
            d.ellipse((x - 6, top + 7, x + 6, top + 14), fill=face)
        if name in ("PENGUIN", "MONKEY", "RACCOON"):
            for s in (-1, 1):
                d.ellipse((x + s * 4 - 3, top + 4, x + s * 4 + 3, top + 11), fill=face)
    # what makes each of them special
    eye = top + 8
    if own == "stripes":
        for k in (-3, 0, 3):
            d.line((x + k, top + 1, x + k, top + 3), fill=mix(fur, PLUM, .55))
    elif own in ("panda", "mask"):
        for s in (-1, 1):
            d.ellipse((x + s * 4 - 3, eye - 2, x + s * 4 + 3, eye + 4), fill=(60, 54, 78))
    elif own == "patch":
        d.ellipse((x + 1, top + 3, x + 8, top + 11), fill=inner)
    elif own == "blaze":
        d.polygon([(x - 1, top + 1), (x + 1, top + 1), (x + 3, eye + 3), (x - 3, eye + 3)], fill=face)
    elif own == "cow":
        d.ellipse((x - 8, top + 2, x - 2, top + 8), fill=inner)
        d.ellipse((x - 5, top + 9, x + 5, top + 15), fill=face)
    elif own == "horn":
        d.polygon([(x - 2, top + 2), (x + 2, top + 2), (x, top - 8)], fill=SUN)
        for k, c in enumerate((BUBBLE, AQUA, SUN)):
            d.ellipse((x + 6 + k, top + k * 4, x + 11 + k, top + 5 + k * 4), fill=c)
    # the face: eyes that blink, cheeks and a mouth
    if own == "stone":
        eye = top + 5
    big = own == "alien"
    for s in (-1, 1):
        ex = x + s * (4 if ears != "frog" else 5) - 1
        ey = eye if ears != "frog" else top - 1
        if asleep or i in (12, 13):
            d.line((ex, ey + 1, ex + 1, ey + 1), fill=WHITE if own in ("panda", "mask", "screen") else PLUM)
        elif own == "screen":
            d.rectangle((ex, ey - 1, ex + 1, ey + 1), fill=AQUA)
        else:
            if ears == "frog":
                d.rectangle((ex - 1, ey - 1, ex + 2, ey + 2), fill=WHITE)
            d.rectangle((ex - big, ey - big, ex + 1 + big, ey + 2 + big), fill=SUN if name == "BLACK CAT" else INKY)
            d.point((ex if s < 0 else ex + 1, ey), fill=WHITE)  # a twinkle on the outside looks kind, on the inside cross
    if own != "screen":
        for s in (-1, 1):
            d.point((x + s * 7 - (own == "stone") * s * 3, eye + 4), fill=(255, 130, 140))
    if own == "beak":
        d.polygon([(x - 3, eye + 2), (x + 3, eye + 2), (x, eye + 5)], fill=(255, 150, 40))
    elif own == "snout":
        d.ellipse((x - 3, eye + 2, x + 3, eye + 6), fill=inner)
        d.point((x - 1, eye + 4), fill=PLUM)
        d.point((x + 1, eye + 4), fill=PLUM)
    elif own == "nose":
        d.ellipse((x - 2, eye, x + 2, eye + 5), fill=(70, 66, 90))
    elif own == "screen":
        d.line((x - 2, eye + 3, x + 2, eye + 3), fill=AQUA)
    elif own in ("ghost", "alien", "stone", "sprinkles", "spines") or ears == "frog":
        d.arc((x - 2, eye, x + 2, eye + 4), 10, 170, fill=PLUM)
    else:
        d.rectangle((x - 1, eye + 2, x, eye + 3), fill=PLUM)
        d.point([(x - 2, eye + 4), (x - 1, eye + 5), (x, eye + 5), (x + 1, eye + 4)], fill=mix(PLUM, face, .3))
    put_hat(d, hat, x, top + (0 if hat != "shades" or own != "stone" else -3), colour, i)


# The acts. Each gets a brush `d` and `p`: x, y, i, turn, c (a colour), and draws what is behind the hero (front is False)
# and then what is in front (front is True).
def board_of(d, p, colour, wheels=True):
    d.rounded_rectangle((p.x - 13, p.y + 1, p.x + 13, p.y + 3), 1, fill=colour)
    if wheels:
        for k in (-8, 7):
            d.rectangle((p.x + k, p.y + 4, p.x + k + 1, p.y + 5), fill=INKY)


def act_skate(d, p, front):
    if front:
        board_of(d, p, p.c)


def act_scooter(d, p, front):
    if front:
        d.line((p.x + 11, p.y + 1, p.x + 9, p.y - 14), fill=p.c, width=2)
        d.line((p.x + 5, p.y - 14, p.x + 12, p.y - 14), fill=INKY)
        d.rectangle((p.x - 9, p.y + 1, p.x + 11, p.y + 2), fill=p.c)
        for k in (-10, 11):
            d.ellipse((p.x + k - 2, p.y + 1, p.x + k + 2, p.y + 5), fill=INKY)


def act_bike(d, p, front):
    if front:
        d.line([(p.x - 11, p.y + 1), (p.x - 4, p.y - 6), (p.x + 8, p.y - 6), (p.x + 12, p.y + 1)], fill=p.c, width=2)
        d.line([(p.x - 4, p.y - 6), (p.x, p.y + 1), (p.x + 8, p.y - 6), (p.x + 7, p.y - 10), (p.x + 11, p.y - 10)], fill=p.c)
        for k in (-11, 12):
            d.ellipse((p.x + k - 5, p.y - 4, p.x + k + 5, p.y + 6), outline=INKY, width=2)
            a = p.turn * 2
            d.line((p.x + k - 3 * math.cos(a), p.y + 1 - 3 * math.sin(a), p.x + k + 3 * math.cos(a), p.y + 1 + 3 * math.sin(a)), fill=(220, 220, 236))


def act_unicycle(d, p, front):
    if not front:
        d.ellipse((p.x - 6, p.y - 1, p.x + 6, p.y + 11), outline=INKY, width=2)
        a = p.turn * 2
        d.line((p.x - 4 * math.cos(a), p.y + 5 - 4 * math.sin(a), p.x + 4 * math.cos(a), p.y + 5 + 4 * math.sin(a)), fill=WHITE)
        d.line((p.x, p.y - 2, p.x, p.y + 5), fill=p.c, width=2)


def act_rocket(d, p, front):
    if front:
        flame = 5 + p.i % 3 * 2
        d.polygon([(p.x - 15, p.y - 5), (p.x - 15, p.y + 3), (p.x - 17 - flame, p.y - 1)], fill=SUN)
        d.polygon([(p.x - 15, p.y - 3), (p.x - 15, p.y + 1), (p.x - 15 - flame // 2, p.y - 1)], fill=CORAL)
        d.polygon([(p.x - 15, p.y - 1), (p.x - 20, p.y + 6), (p.x - 8, p.y + 3)], fill=mix(p.c, PLUM, .35))
        d.rounded_rectangle((p.x - 15, p.y - 6, p.x + 13, p.y + 4), 4, fill=WHITE)
        d.pieslice((p.x + 4, p.y - 6, p.x + 21, p.y + 4), 270, 90, fill=p.c)
        d.rectangle((p.x - 11, p.y - 6, p.x - 9, p.y + 4), fill=p.c)
        d.ellipse((p.x + 5, p.y - 3, p.x + 9, p.y + 1), fill=AQUA)


def act_balloons(d, p, front):
    if not front:
        for k, (bx, by) in enumerate(((-15, -27), (15, -28), (-20, -17), (20, -18))):
            sway = round(math.sin(p.turn + k))
            d.line((p.x + (11 if bx > 0 else -11), p.y - 14, p.x + bx + sway, p.y + by), fill=(230, 226, 240))
            d.ellipse((p.x + bx + sway - 5, p.y + by - 12, p.x + bx + sway + 5, p.y + by), fill=POP[(k + p.n) % 5])
            d.point((p.x + bx + sway - 2, p.y + by - 9), fill=WHITE)


def act_umbrella(d, p, front):
    if not front:
        x, y = p.x + 11, p.y - 14
        d.line((x, y + 2, x, y - 18), fill=INKY)
        d.pieslice((x - 15, y - 28, x + 15, y - 6), 180, 360, fill=p.c)
        d.pieslice((x - 5, y - 28, x + 5, y - 6), 180, 360, fill=mix(p.c, WHITE, .45))


def act_carpet(d, p, front):
    if front:
        xs = range(p.x - 18, p.x + 19)
        for k, c in ((0, SUN), (1, p.c), (2, p.c), (3, mix(p.c, PLUM, .35)), (4, SUN)):
            d.point([(x, p.y + k + round(1.6 * math.sin(x * .35 + p.turn * 2))) for x in xs], fill=c)
        for e in (-19, 19):
            d.line((p.x + e, p.y, p.x + e + (2 if e > 0 else -2), p.y + 4), fill=SUN)


def act_cloud(d, p, front):
    if front:
        for k, r in ((-12, 5), (-5, 6), (4, 7), (12, 5)):
            d.ellipse((p.x + k - r, p.y + 1 - r // 2, p.x + k + r, p.y + 1 + r), fill=WHITE)
        d.line((p.x - 12, p.y + 7, p.x + 12, p.y + 7), fill=(206, 214, 240))


def act_jetpack(d, p, front):
    if not front:
        for s in (-1, 1):
            d.rounded_rectangle((p.x + s * 8 - 2, p.y - 15, p.x + s * 8 + 2, p.y - 4), 2, fill=(170, 176, 204))
            fire = 4 + (p.i + s) % 3 * 2
            d.polygon([(p.x + s * 8 - 2, p.y - 3), (p.x + s * 8 + 2, p.y - 3), (p.x + s * 8, p.y + fire)], fill=(SUN, CORAL)[p.i // 2 % 2])


def act_saucer(d, p, front):
    if front:
        d.ellipse((p.x - 20, p.y - 9, p.x + 20, p.y + 3), fill=(160, 170, 206))
        d.ellipse((p.x - 14, p.y - 9, p.x + 14, p.y - 2), fill=(200, 210, 236))
        for k in range(5):
            d.rectangle((p.x - 14 + k * 7, p.y - 2, p.x - 13 + k * 7, p.y - 1), fill=SUN if (k + p.i // 3) % 3 else p.c)


def waves(d, p, top, colour=(40, 150, 220)):
    for k, c in ((0, mix(colour, WHITE, .25)), (4, colour)):
        line = [(x, top + k + round(1.6 * math.sin(x / 64 * TURN * 3 + p.turn * 2 + k))) for x in range(64)]
        d.polygon(line + [(63, 54), (0, 54)], fill=c)
        d.point(line, fill=WHITE)


def act_surf(d, p, front):
    if front:
        board_of(d, p, p.c, False)
        waves(d, p, 48)
        for k in range(5):
            q = (p.i / 10 + k / 5) % 1
            d.point((p.x - 14 - q * 10, p.y + 2 - 8 * math.sin(q * math.pi)), fill=WHITE)


def act_boat(d, p, front):
    if front:
        d.polygon([(p.x - 19, p.y - 7), (p.x + 19, p.y - 7), (p.x + 12, p.y + 3), (p.x - 12, p.y + 3)], fill=WHITE)
        d.polygon([(p.x - 19, p.y - 7), (p.x, p.y - 7), (p.x - 4, p.y + 3), (p.x - 12, p.y + 3)], fill=(220, 226, 244))
        d.line((p.x - 18, p.y - 6, p.x + 18, p.y - 6), fill=p.c)
        waves(d, p, 47)


def act_floatie(d, p, front):
    if front:
        d.ellipse((p.x - 15, p.y - 10, p.x + 15, p.y + 2), fill=SUN)
        d.ellipse((p.x + 9, p.y - 20, p.x + 18, p.y - 11), fill=SUN)
        d.polygon([(p.x + 17, p.y - 16), (p.x + 21, p.y - 15), (p.x + 17, p.y - 13)], fill=(255, 140, 40))
        d.point((p.x + 15, p.y - 17), fill=INKY)
        waves(d, p, 47)


def act_sled(d, p, front):
    if front:
        d.rectangle((p.x - 13, p.y - 2, p.x + 11, p.y), fill=(190, 120, 70))
        for k in (-8, 6):
            d.line((p.x + k, p.y, p.x + k, p.y + 3), fill=(140, 84, 50))
        d.line([(p.x - 14, p.y + 4), (p.x + 12, p.y + 4), (p.x + 16, p.y), (p.x + 14, p.y - 3)], fill=p.c, width=2)


def act_snail(d, p, front):
    if front:
        d.rounded_rectangle((p.x - 20, p.y + 1, p.x + 20, p.y + 6), 3, fill=(240, 200, 150))
        d.ellipse((p.x - 13, p.y - 8, p.x + 9, p.y + 5), fill=p.c)
        for r in (5, 2):
            d.arc((p.x - 2 - r * 1.5, p.y - 2 - r, p.x - 2 + r * 1.5, p.y - 2 + r), 20, 330, fill=mix(p.c, PLUM, .4))
        d.rounded_rectangle((p.x + 14, p.y - 6, p.x + 20, p.y + 5), 3, fill=(240, 200, 150))
        for k in (15, 19):
            d.line((p.x + k, p.y - 6, p.x + k + 1, p.y - 11), fill=(240, 200, 150))
            d.point((p.x + k + 1, p.y - 11), fill=INKY)


def act_big_duck(d, p, front):
    if front:
        d.ellipse((p.x - 17, p.y - 7, p.x + 12, p.y + 6), fill=WHITE)
        d.polygon([(p.x - 15, p.y - 2), (p.x - 21, p.y - 8), (p.x - 9, p.y - 5)], fill=WHITE)
        d.ellipse((p.x + 7, p.y - 17, p.x + 18, p.y - 6), fill=WHITE)
        d.rectangle((p.x + 9, p.y - 8, p.x + 13, p.y), fill=WHITE)
        d.polygon([(p.x + 17, p.y - 13), (p.x + 23, p.y - 11), (p.x + 17, p.y - 9)], fill=(255, 150, 40))
        d.rectangle((p.x + 13, p.y - 14, p.x + 14, p.y - 12), fill=INKY)
        d.arc((p.x - 11, p.y - 5, p.x + 3, p.y + 3), 20, 160, fill=(200, 206, 226))


def act_trampoline(d, p, front):
    if not front:
        d.ellipse((p.x - 18, ROAD - 7, p.x + 18, ROAD - 1), fill=p.c)
        d.ellipse((p.x - 14, ROAD - 6, p.x + 14, ROAD - 2), fill=INKY)
        for k in (-15, 15):
            d.line((p.x + k, ROAD - 3, p.x + k, ROAD + 2), fill=(200, 200, 220), width=2)


def act_hoop(d, p, front):
    box = (p.x - 15, p.y - 10 + p.i // 3 % 2, p.x + 15, p.y - 4 + p.i // 3 % 2)
    d.arc(box, 0 if front else 180, 180 if front else 360, fill=p.c, width=2)


def act_juggle(d, p, front):
    if front:
        for k in range(4):
            a = p.turn + TURN * k / 4
            bx, by = p.x + 16 * math.cos(a), p.y - 24 + 13 * math.sin(a)
            d.ellipse((bx - 2, by - 2, bx + 2, by + 2), fill=POP[(k + p.n) % 5])


def notes(d, p, x, y):
    for k in range(3):
        q = (p.i / FRAMES + k / 3) % 1
        nx, ny = x + 6 * math.sin(q * 6 + k), y - q * 24
        d.ellipse((nx - 1, ny, nx + 1, ny + 2), fill=POP[(k + p.n) % 5])
        d.line((nx + 1, ny - 4, nx + 1, ny + 1), fill=POP[(k + p.n) % 5])


def act_guitar(d, p, front):
    if front:
        d.line((p.x + 2, p.y - 7, p.x + 16, p.y - 13), fill=(120, 70, 50), width=2)
        d.rectangle((p.x + 15, p.y - 15, p.x + 18, p.y - 12), fill=INKY)
        d.ellipse((p.x - 9, p.y - 11, p.x + 1, p.y - 2), fill=p.c)
        d.ellipse((p.x - 2, p.y - 10, p.x + 5, p.y - 4), fill=p.c)
        d.ellipse((p.x - 3, p.y - 8, p.x, p.y - 5), fill=INKY)
        notes(d, p, p.x + 20, p.y - 16)


def act_dj(d, p, front):
    if front:
        d.rectangle((p.x - 19, p.y - 9, p.x + 19, p.y + 1), fill=INKY)
        d.line((p.x - 19, p.y - 9, p.x + 19, p.y - 9), fill=p.c)
        for s in (-1, 1):
            d.ellipse((p.x + s * 11 - 5, p.y - 12, p.x + s * 11 + 5, p.y - 6), fill=(70, 60, 110))
            a = p.turn * 2
            d.line((p.x + s * 11, p.y - 9, p.x + s * 11 + 4 * math.cos(a), p.y - 9 + 2 * math.sin(a)), fill=WHITE)
        for k in range(9):
            high = 1 + (k * 5 + p.i // 2 * 3) % 5
            d.line((p.x - 16 + k * 4, p.y, p.x - 16 + k * 4, p.y - high), fill=POP[k % 5], width=2)
        notes(d, p, p.x - 22, p.y - 14)


def act_drums(d, p, front):
    if front:
        for k, r, c in ((-13, 6, p.c), (13, 6, p.c), (0, 8, WHITE)):
            d.rounded_rectangle((p.x + k - r, p.y - 7 - (r == 6) * 2, p.x + k + r, p.y + 1), 2, fill=mix(c, PLUM, .15))
            d.ellipse((p.x + k - r, p.y - 9 - (r == 6) * 2, p.x + k + r, p.y - 5 - (r == 6) * 2), fill=CREAM)
        for s in (-1, 1):
            hit = 5 if (p.i // 4 + (s > 0)) % 2 else 0
            d.line((p.x + s * 10, p.y - 14, p.x + s * 15, p.y - 18 + hit), fill=(190, 120, 70))
            if hit:
                d.point([(p.x + s * 13 + a, p.y - 15 - abs(a)) for a in (-4, 4)], fill=SUN)


def act_paint(d, p, front):
    if front:
        x = p.x + 15
        d.line((x - 5, p.y + 1, x, p.y - 20), fill=(150, 96, 60))
        d.line((x + 9, p.y + 1, x + 4, p.y - 20), fill=(150, 96, 60))
        d.rectangle((x - 5, p.y - 21, x + 10, p.y - 6), fill=WHITE)
        for k in range(min(5, p.i // 5 + 1)):
            d.line((x - 3, p.y - 19 + k * 3, x + 8, p.y - 18 + k * 3), fill=POP[(k + p.n) % 5], width=2)


def act_fish(d, p, front):
    if front:
        tug = round(2 * math.sin(p.turn * 2))
        d.line((p.x + 10, p.y - 13, p.x + 22, p.y - 27 + tug), fill=(190, 120, 70))
        d.line((p.x + 22, p.y - 27 + tug, p.x + 22, p.y - 11 + tug), fill=(240, 240, 250))
        y = p.y - 8 + tug
        d.ellipse((p.x + 19, y - 4, p.x + 25, y + 5), fill=p.c)
        d.polygon([(p.x + 22, y + 4), (p.x + 18, y + 9), (p.x + 26, y + 9)], fill=p.c)
        d.point((p.x + 21, y - 2), fill=INKY)


def act_bubbles(d, p, front):
    if front:
        d.line((p.x + 10, p.y - 13, p.x + 13, p.y - 17), fill=p.c)
        for k in range(6):
            q = (p.i / FRAMES + k / 6) % 1
            r, x, y = 1 + k % 3 * 1.5, p.x + 14 + 8 * math.sin(k * 2 + q * 4), p.y - 18 - q * 28
            d.ellipse((x - r, y - r, x + r, y + r), outline=(190, 240, 255))
            d.point((x - r / 2, y - r / 2), fill=WHITE)


def act_pizza(d, p, front):
    if front:
        q = abs(math.sin(p.turn))
        y, r = p.y - 31 - q * 9, 4 + 2 * abs(math.cos(p.turn * 2))
        d.ellipse((p.x - 13, y - r, p.x + 13, y + r), fill=(236, 180, 100))
        d.ellipse((p.x - 11, y - r + 1, p.x + 11, y + r - 1), fill=(255, 210, 90))
        for k in (-6, 0, 6):
            d.rectangle((p.x + k - 1, y - 1, p.x + k, y), fill=CORAL)


def act_boba(d, p, front):
    if front:
        x = p.x + 16
        d.line((x + 1, p.y - 23, x - 1, p.y - 8), fill=p.c, width=2)
        d.polygon([(x - 6, p.y - 17), (x + 6, p.y - 17), (x + 4, p.y + 1), (x - 4, p.y + 1)], fill=(226, 180, 140))
        d.rectangle((x - 7, p.y - 18, x + 7, p.y - 17), fill=WHITE)
        for k in range(7):
            d.rectangle((x - 3 + k % 3 * 3, p.y - 1 - k // 3 * 3 - (p.i // 5 + k) % 2, x - 2 + k % 3 * 3, p.y - k // 3 * 3 - (p.i // 5 + k) % 2), fill=INKY)


def act_read(d, p, front):
    if front:
        flap = (0, 2, 4, 2)[p.i // 4 % 4]
        d.polygon([(p.x, p.y - 4), (p.x - 11, p.y - 7), (p.x - 11, p.y + 1), (p.x, p.y + 3)], fill=CREAM)
        d.polygon([(p.x, p.y - 4), (p.x + 11, p.y - 7), (p.x + 11, p.y + 1), (p.x, p.y + 3)], fill=WHITE)
        d.polygon([(p.x, p.y - 4), (p.x + 8 - flap * 2, p.y - 8 - flap // 2), (p.x + 8 - flap * 2, p.y), (p.x, p.y + 3)], fill=(230, 220, 210))
        d.line([(p.x - 11, p.y + 2), (p.x, p.y + 4), (p.x + 11, p.y + 2)], fill=p.c)


def act_yoga(d, p, front):
    if front:
        d.ellipse((p.x - 10, p.y - 4, p.x + 10, p.y + 1), fill=mix(HEROES[p.hero][0], PLUM, .22))
    else:
        r = 20 + 2 * math.sin(p.turn)
        for k in range(12):
            a = TURN * k / 12 + p.turn / 12
            d.ellipse((p.x + r * math.cos(a) - 1, p.y - 15 + r * math.sin(a) - 1, p.x + r * math.cos(a) + 1, p.y - 14 + r * math.sin(a)), fill=(SUN, WHITE)[k % 2])
        d.ellipse((p.x - 12, ROAD - 1, p.x + 12, ROAD + 1), fill=INKY)


def act_nap(d, p, front):
    if front:
        d.rounded_rectangle((p.x - 15, p.y - 9, p.x + 15, p.y + 2), 3, fill=p.c)
        for k in range(-12, 15, 8):
            d.rectangle((p.x + k, p.y - 6, p.x + k + 2, p.y - 4), fill=mix(p.c, WHITE, .5))
        d.rounded_rectangle((p.x - 16, p.y - 10, p.x + 16, p.y - 8), 1, fill=WHITE)
        for k in range(3):
            q = (p.i / FRAMES + k / 3) % 1
            write(d, "Z", round(p.x + 11 + q * 9), round(p.y - 22 - q * 18), WHITE)
    else:
        d.rounded_rectangle((p.x - 14, p.y - 23, p.x + 14, p.y - 8), 4, fill=CREAM)


def act_garden(d, p, front):
    if front:
        d.rounded_rectangle((p.x + 9, p.y - 15, p.x + 16, p.y - 9), 1, fill=p.c)
        d.line((p.x + 16, p.y - 11, p.x + 20, p.y - 15), fill=p.c, width=2)
        for k in range(3):
            d.point((p.x + 21 + k % 2, p.y - 13 + (p.i + k * 4) % 9), fill=(170, 230, 255))
        high = 3 + p.i // 3
        d.line((p.x + 23, p.y, p.x + 23, p.y - high), fill=(70, 190, 90), width=2)
        if high > 7:
            for a in range(5):
                fx, fy = p.x + 23 + 3 * math.cos(TURN * a / 5), p.y - high - 2 + 3 * math.sin(TURN * a / 5)
                d.ellipse((fx - 1, fy - 1, fx + 1, fy + 1), fill=BUBBLE)
            d.rectangle((p.x + 22, p.y - high - 3, p.x + 24, p.y - high - 1), fill=SUN)


def act_basket(d, p, front):
    if front:
        q = p.i / FRAMES
        x, y = p.x + 10 + 12 * q, p.y - 14 - 50 * q * (1 - q) * 1.6 - 8 * q
        d.rectangle((p.x + 24, p.y - 34, p.x + 26, p.y - 20), fill=WHITE)
        d.line((p.x + 17, p.y - 23, p.x + 24, p.y - 23), fill=CORAL, width=2)
        for k in (18, 21):
            d.line((p.x + k, p.y - 21, p.x + k + 1, p.y - 16), fill=(230, 230, 240))
        d.ellipse((x - 3, y - 3, x + 3, y + 3), fill=(255, 140, 50))
        d.line((x - 3, y, x + 3, y), fill=INKY)


def act_football(d, p, front):
    if front:
        y = p.y - 31 - 11 * abs(math.sin(p.turn))
        d.ellipse((p.x - 4, y - 4, p.x + 4, y + 4), fill=WHITE)
        for a in range(3):
            d.rectangle((p.x + 2.6 * math.cos(p.turn + a * 2.1) - .5, y + 2.6 * math.sin(p.turn + a * 2.1) - .5, p.x + 2.6 * math.cos(p.turn + a * 2.1) + .5, y + 2.6 * math.sin(p.turn + a * 2.1) + .5), fill=INKY)


def act_magic(d, p, front):
    if front:
        d.line((p.x + 10, p.y - 13, p.x + 17, p.y - 20), fill=INKY, width=2)
        d.point((p.x + 18, p.y - 21), fill=WHITE)
        for k in range(10):
            q = (p.i / 15 + k / 10) % 1
            a = k * 2.4
            x, y = p.x + 18 + q * 15 * math.cos(a), p.y - 21 + q * 15 * math.sin(a)
            d.rectangle((x, y, x + (q < .5), y + (q < .5)), fill=POP[(k + p.n) % 5])


def act_kite(d, p, front):
    if front:
        x, y = p.x + 19 + 3 * math.sin(p.turn), p.y - 37 + 3 * math.cos(p.turn)
        d.line((p.x + 10, p.y - 13, x, y + 6), fill=WHITE)
        d.polygon([(x, y - 7), (x + 5, y), (x, y + 7), (x - 5, y)], fill=p.c)
        d.polygon([(x, y - 7), (x + 5, y), (x, y)], fill=mix(p.c, WHITE, .5))
        for k in range(3):
            d.point((x - 2 - k * 2 + math.sin(p.turn * 2 + k), y + 9 + k * 2), fill=SUN)


def act_pancakes(d, p, front):
    if front:
        q = p.i / FRAMES
        d.rectangle((p.x + 10, p.y - 13, p.x + 14, p.y - 12), fill=INKY)
        d.rounded_rectangle((p.x + 13, p.y - 14, p.x + 25, p.y - 11), 1, fill=(70, 66, 90))
        r, y = 1 + 2 * abs(math.cos(TURN * q)), p.y - 16 - 90 * q * (1 - q)
        d.ellipse((p.x + 14, y - r, p.x + 24, y + r), fill=(240, 180, 90))
        d.line((p.x + 16, y, p.x + 22, y), fill=(255, 226, 150))


def act_sing(d, p, front):
    if front:
        d.line((p.x + 12, p.y + 1, p.x + 8, p.y - 11), fill=INKY)
        d.ellipse((p.x + 5, p.y - 15, p.x + 9, p.y - 11), fill=(200, 200, 220))
        notes(d, p, p.x + 20, p.y - 12)
        notes(d, p, p.x - 20, p.y - 18)
    else:
        d.polygon([(p.x - 4, 0), (p.x + 4, 0), (p.x + 20, ROAD), (p.x - 20, ROAD)], fill=p.glow)


def act_lift(d, p, front):
    if front:
        y = p.y - 15 - round(8 * max(0, math.sin(p.turn)))
        d.line((p.x - 22, y, p.x + 22, y), fill=(210, 214, 230), width=2)
        for s in (-1, 1):
            d.ellipse((p.x + s * 21 - 4, y - 7, p.x + s * 21 + 4, y + 7), fill=(222, 160, 96))
            d.ellipse((p.x + s * 21 - 3, y - 6, p.x + s * 21 + 3, y + 5), fill=p.c)
            d.ellipse((p.x + s * 21 - 1, y - 2, p.x + s * 21 + 1, y + 1), fill=INKY)


def act_treasure(d, p, front):
    if front:
        x = p.x + 17
        for k in range(7):
            q = (p.i / 12 + k / 7) % 1
            d.point((x - 6 + k * 2, p.y - 11 - q * 16), fill=mix(SUN, WHITE, q))
        d.pieslice((x - 8, p.y - 19, x + 8, p.y - 7), 180, 360, fill=(150, 90, 50))
        d.ellipse((x - 7, p.y - 11, x + 7, p.y - 5), fill=SUN)
        d.rectangle((x - 8, p.y - 7, x + 8, p.y + 1), fill=(176, 110, 60))
        d.rectangle((x - 1, p.y - 7, x + 1, p.y - 4), fill=SUN)


def act_walk_snail(d, p, front):
    if front:
        x = p.x + 21
        d.line((p.x + 9, p.y - 6, x + 4, p.y - 2), fill=CREAM)
        d.rectangle((x - 5, p.y - 1, x + 5, p.y), fill=(240, 200, 150))
        d.ellipse((x - 5, p.y - 8, x + 2, p.y - 1), fill=p.c)
        d.point((x - 2, p.y - 5), fill=WHITE)
        d.line((x + 5, p.y - 1, x + 5, p.y - 5), fill=(240, 200, 150))


def act_dance(d, p, front):
    if not front:
        for k in range(4):
            a = p.turn + k * TURN / 4
            d.line((p.x, 0, p.x + 44 * math.cos(a / 2 + k), ROAD), fill=mix(POP[(k + p.n) % 5], p.glow, .45), width=3)
        d.line((p.x, 0, p.x, 3), fill=WHITE)
        d.ellipse((p.x - 5, 2, p.x + 5, 12), fill=(200, 206, 230))
        for k in range(6):
            d.point((p.x - 3 + k % 3 * 3, 5 + k // 3 * 4), fill=WHITE if (k + p.i // 3) % 2 else (130, 130, 170))


# name: (what the caption says, how to draw it, how the hero moves, arms, is the ground rolling by, how high the feet are)
ACTS = {
    "skate": ("SKATES", act_skate, "hop", "out", 1, 5), "scooter": ("SCOOTS", act_scooter, "bump", "down", 1, 5), "bike": ("CYCLES", act_bike, "bump", "down", 1, 6),
    "unicycle": ("UNICYCLES", act_unicycle, "sway", "out", 1, 10), "rocket": ("BLASTS OFF", act_rocket, "fly", "up", 1, 12), "balloons": ("FLOATS", act_balloons, "fly", "up", 0, 4),
    "umbrella": ("DRIFTS", act_umbrella, "fly", "right", 1, 7), "carpet": ("FLIES A CARPET", act_carpet, "fly", "out", 1, 10), "cloud": ("CLOUD SURFS", act_cloud, "fly", "out", 1, 12),
    "jetpack": ("ZOOMS", act_jetpack, "fly", "out", 1, 11), "saucer": ("VISITS", act_saucer, "fly", "up", 1, 9), "surf": ("SURFS", act_surf, "sway", "out", 1, 6),
    "boat": ("SETS SAIL", act_boat, "sway", "up", 1, 3), "floatie": ("SPLASHES", act_floatie, "sway", "up", 0, 3), "sled": ("SLEDS", act_sled, "bump", "up", 1, 4),
    "snail": ("RIDES A SNAIL", act_snail, "sway", "up", 1, 7), "big duck": ("RIDES A DUCK", act_big_duck, "bump", "up", 1, 6), "trampoline": ("BOUNCES", act_trampoline, "bounce", "up", 0, 4),
    "hoop": ("HULA HOOPS", act_hoop, "sway", "up", 0, 0), "juggle": ("JUGGLES", act_juggle, "", "up", 0, 0), "guitar": ("ROCKS OUT", act_guitar, "dance", "down", 0, 0),
    "dj": ("DROPS BEATS", act_dj, "dance", "up", 0, 1), "drums": ("DRUMS", act_drums, "dance", "up", 0, 1), "paint": ("PAINTS", act_paint, "", "right", 0, 0),
    "fish": ("FISHES", act_fish, "", "right", 0, 0), "bubbles": ("BLOWS BUBBLES", act_bubbles, "", "right", 0, 0), "pizza": ("MAKES PIZZA", act_pizza, "", "up", 0, 0),
    "boba": ("SIPS BOBA", act_boba, "", "right", 0, 0), "read": ("READS", act_read, "", "down", 0, 0), "yoga": ("FINDS PEACE", act_yoga, "fly", "down", 0, 5),
    "nap": ("NAPS", act_nap, "", "down", 0, -1), "garden": ("GARDENS", act_garden, "", "right", 0, 0), "basket": ("SHOOTS HOOPS", act_basket, "", "right", 0, 0),
    "football": ("SHOWS OFF", act_football, "dance", "out", 0, 0), "magic": ("DOES MAGIC", act_magic, "", "right", 0, 0), "kite": ("FLIES A KITE", act_kite, "", "right", 0, 0),
    "pancakes": ("FLIPS PANCAKES", act_pancakes, "", "right", 0, 0), "sing": ("SINGS", act_sing, "dance", "down", 0, 0), "lift": ("LIFTS DONUTS", act_lift, "", "up", 0, 0),
    "treasure": ("GETS RICH", act_treasure, "bounce", "up", 0, 0), "walk snail": ("WALKS A SNAIL", act_walk_snail, "walk", "down", 0, 0), "dance": ("DANCES", act_dance, "dance", "up", 0, 0),
}


# The places. `far` is the brush for what stands still, `near` for what rolls by; r is the dice. Nothing in `near` may cross the left or right edge.
def tree(d, x, y, size, leaf, trunk=(130, 84, 60)):
    d.rectangle((x - 1, y - size, x + 1, y), fill=trunk)
    d.ellipse((x - size * .55, y - size * 1.7, x + size * .55, y - size * .6), fill=leaf)
    d.ellipse((x - size * .4, y - size * 1.6, x, y - size * 1.1), fill=mix(leaf, WHITE, .25))


def hills(d, r, y, colour, count=3):
    for k in range(count):
        x, size = k * 64 // count + r.randrange(-4, 14), r.randrange(12, 20)
        d.ellipse((x - size, y - size * .6, x + size, y + size), fill=mix(colour, WHITE, k % 2 * .12))


def floor(near, colour, line=None, y=46):
    near.rectangle((0, y, 63, 54), fill=colour)
    near.line((0, y, 63, y), fill=line or mix(colour, WHITE, .3))


def place_park(far, near, r, c):
    hills(far, r, 46, (130, 220, 130))
    floor(near, (90, 200, 110))
    for x in (r.randrange(7, 16), r.randrange(46, 56)):
        tree(near, x, 47, r.randrange(11, 17), r.choice(((60, 180, 110), (90, 190, 90), (40, 160, 120))))
    for _ in range(7):
        near.point((r.randrange(64), r.randrange(48, 54)), fill=r.choice((WHITE, SUN, BUBBLE)))


def place_beach(far, near, r, c):
    far.rectangle((0, 32, 63, 46), fill=(40, 170, 214))
    for _ in range(7):
        x, y = r.randrange(58), r.randrange(34, 44)
        far.line((x, y, x + 5, y), fill=(150, 226, 240))
    x = r.randrange(8, 50)
    far.polygon([(x, 24), (x, 33), (x + 8, 33)], fill=WHITE)
    far.rectangle((x - 2, 34, x + 9, 35), fill=CORAL)
    floor(near, (250, 216, 146), y=44)
    x = r.choice((9, 54))
    near.line((x, 46, x + 2, 20), fill=(160, 106, 70), width=2)
    for px, py in ((-8, 23), (-5, 15), (7, 15), (8, 23)):
        near.line((x + 2, 20, x + px, py), fill=(50, 170, 100), width=2)
    near.ellipse((30, 47, 36, 53), fill=c)


def place_moon(far, near, r, c):
    x = r.randrange(8, 44)
    far.ellipse((x, 5, x + 14, 19), fill=(70, 150, 240))
    far.ellipse((x + 2, 8, x + 8, 13), fill=(100, 210, 130))
    far.ellipse((x + 8, 13, x + 12, 17), fill=(100, 210, 130))
    hills(far, r, 47, (150, 150, 176))
    floor(near, (196, 196, 214))
    for _ in range(5):
        x, y = r.randrange(4, 52), r.randrange(48, 52)
        near.ellipse((x, y, x + r.randrange(4, 9), y + 2), fill=(150, 150, 176))
    near.line((8, 46, 8, 30), fill=WHITE)
    near.rectangle((9, 30, 17, 35), fill=c)


def place_mars(far, near, r, c):
    far.ellipse((46, 6, 52, 12), fill=(255, 220, 190))
    far.ellipse((12, 13, 15, 16), fill=(255, 220, 190))
    for k in range(4):
        x, h = k * 17 + r.randrange(6), r.randrange(8, 22)
        far.polygon([(x - 9, 47), (x - 3, 47 - h), (x + 4, 47 - h), (x + 10, 47)], fill=mix((190, 84, 60), (120, 50, 70), k % 2 * .5))
    floor(near, (220, 110, 70))
    near.ellipse((4, 34, 18, 52), fill=(210, 230, 244))
    near.rectangle((4, 46, 18, 52), fill=(220, 110, 70))
    near.rectangle((9, 41, 13, 46), fill=AQUA)
    near.ellipse((46, 49, 56, 52), fill=(180, 80, 60))


def place_city(far, near, r, c):
    for k in range(7):
        x, h = k * 9, r.randrange(14, 38)
        shade = mix((70, 60, 130), r.choice((CORAL, AQUA, BUBBLE, (90, 90, 200))), .25)
        far.rectangle((x, 46 - h, x + 8, 46), fill=shade)
        for wy in range(49 - h, 45, 4):
            for wx in (x + 2, x + 5):
                if r.random() < .6:
                    far.rectangle((wx, wy, wx + 1, wy + 1), fill=r.choice((SUN, CREAM, AQUA)))
    floor(near, (84, 78, 120), (150, 146, 190))
    for x in range(4, 64, 16):
        near.line((x, 51, x + 7, 51), fill=CREAM)
    near.line((6, 46, 6, 30), fill=(200, 200, 220))
    near.ellipse((4, 27, 8, 31), fill=SUN)


def place_desert(far, near, r, c):
    for x, h in ((r.randrange(10, 24), 22), (r.randrange(38, 54), 15)):
        far.polygon([(x - h, 46), (x, 46 - h), (x + h, 46)], fill=(240, 190, 100))
        far.polygon([(x, 46 - h), (x + h, 46), (x + h * .2, 46)], fill=(206, 150, 80))
    floor(near, (250, 206, 120))
    for x in (r.randrange(5, 14), r.randrange(50, 58)):
        h = r.randrange(9, 17)
        near.rounded_rectangle((x - 2, 48 - h, x + 2, 48), 2, fill=(70, 170, 110))
        near.line([(x + 2, 44), (x + 5, 44), (x + 5, 40)], fill=(70, 170, 110), width=2)
        near.point((x, 47 - h), fill=BUBBLE)


def place_snow(far, near, r, c):
    for x, h in ((12, r.randrange(22, 34)), (34, r.randrange(16, 30)), (54, r.randrange(22, 36))):
        far.polygon([(x - h * .8, 46), (x, 46 - h), (x + h * .8, 46)], fill=(120, 140, 200))
        far.polygon([(x - h * .24, 46 - h * .7), (x, 46 - h), (x + h * .24, 46 - h * .7), (x, 46 - h * .62)], fill=WHITE)
    floor(near, (236, 244, 255), WHITE)
    for x in (8, 55):
        for k in range(3):
            near.polygon([(x - 7 + k * 2, 46 - k * 6), (x + 7 - k * 2, 46 - k * 6), (x, 36 - k * 6)], fill=(50, 130, 110))
            near.line((x - 4 + k, 45 - k * 6, x + 1, 45 - k * 6), fill=WHITE)


def place_sea(far, near, r, c):
    for k in range(4):
        x = k * 18 + r.randrange(8)
        far.polygon([(x, 0), (x + 6, 0), (x - 8, 46), (x - 18, 46)], fill=(64, 176, 226))
    for _ in range(3):
        x, y, fish = r.randrange(6, 54), r.randrange(8, 32), r.choice(POP)
        far.ellipse((x, y, x + 7, y + 4), fill=fish)
        far.polygon([(x, y + 2), (x - 3, y), (x - 3, y + 4)], fill=fish)
        far.point((x + 5, y + 1), fill=INKY)
    floor(near, (240, 214, 150))
    for x in (5, 11, 52, 58):
        h = r.randrange(9, 20)
        near.line([(x + k % 2 * 2, 48 - k) for k in range(h)], fill=r.choice(((60, 190, 120), (40, 160, 120))), width=2)
    for px in (-3, 0, 3):
        near.line((46, 49, 46 + px, 39 + abs(px)), fill=CORAL, width=2)


def place_candy(far, near, r, c):
    hills(far, r, 46, (255, 190, 220))
    floor(near, (255, 236, 246), BUBBLE)
    for x in (9, 54):
        h, colour = r.randrange(18, 28), r.choice(POP)
        near.line((x, 47, x, 47 - h), fill=WHITE, width=2)
        near.ellipse((x - 7, 40 - h, x + 7, 54 - h), fill=colour)
        near.arc((x - 4, 43 - h, x + 4, 51 - h), 0, 270, fill=WHITE)
    for k in range(6):
        near.rectangle((k * 11 + 3, 50, k * 11 + 5, 52), fill=POP[k % 5])


def place_jungle(far, near, r, c):
    for _ in range(9):
        x, y = r.randrange(64), r.randrange(4, 40)
        far.ellipse((x - 12, y - 7, x + 12, y + 7), fill=mix((30, 120, 90), (80, 190, 100), r.random()))
    for x in (r.randrange(8, 20), r.randrange(42, 56)):
        far.line([(x + 2 * math.sin(y / 4), y) for y in range(r.randrange(18, 32))], fill=(150, 220, 90))
    floor(near, (60, 150, 90))
    for x in (6, 57):
        for a in (-2.7, -2.1, -1.57, -1, -.4):
            near.line((x, 49, x + 6 * math.cos(a), 49 + 16 * math.sin(a)), fill=(110, 220, 110), width=2)
    near.ellipse((46, 43, 50, 47), fill=CORAL)


def place_volcano(far, near, r, c):
    far.polygon([(4, 46), (24, 14), (40, 14), (60, 46)], fill=(96, 60, 100))
    far.polygon([(24, 14), (40, 14), (36, 20), (34, 34), (31, 22), (28, 27)], fill=CORAL)
    for k in range(3):
        far.ellipse((24 + k * 5, 2 + k % 2 * 3, 33 + k * 5, 11 + k % 2 * 3), fill=(150, 120, 150))
    floor(near, (80, 56, 90))
    for x in (4, 26, 48):
        near.rounded_rectangle((x, 50, x + 11, 52), 1, fill=(255, 150, 50))
        near.line((x + 2, 51, x + 8, 51), fill=SUN)


def place_blossom(far, near, r, c):
    far.polygon([(4, 46), (26, 14), (36, 14), (60, 46)], fill=(110, 130, 200))
    far.polygon([(22, 20), (26, 14), (36, 14), (40, 20), (35, 23), (31, 20), (27, 23)], fill=WHITE)
    floor(near, (150, 214, 130))
    for x, s in ((8, 1), (55, -1)):
        near.line((x, 48, x + s * 2, 28), fill=(110, 70, 70), width=3)
        for _ in range(6):
            px, py = x + r.randrange(-3, 4), r.randrange(17, 32)
            near.ellipse((px - 5, py - 4, px + 5, py + 4), fill=r.choice(((255, 180, 210), (255, 206, 226), (255, 150, 190))))
    for _ in range(8):
        near.point((r.randrange(64), r.randrange(47, 54)), fill=(255, 190, 216))


def place_paris(far, near, r, c):
    x = r.choice((14, 32, 50))
    grey = (110, 90, 120)
    far.polygon([(x - 11, 46), (x - 3, 26), (x - 1, 6), (x + 1, 6), (x + 3, 26), (x + 11, 46), (x + 6, 46), (x, 36), (x - 6, 46)], fill=grey)
    far.line((x - 4, 26, x + 4, 26), fill=CREAM)
    far.line((x - 7, 37, x + 7, 37), fill=CREAM)
    for k in range(0, 64, 11):
        if abs(k + 5 - x) > 11:
            h = r.randrange(8, 14)
            far.rectangle((k, 46 - h, k + 10, 46), fill=CREAM)
            far.rectangle((k, 43 - h, k + 10, 46 - h), fill=(120, 130, 170))
            far.rectangle((k + 2, 49 - h, k + 3, 51 - h), fill=(120, 130, 170))
            far.rectangle((k + 7, 49 - h, k + 8, 51 - h), fill=(120, 130, 170))
    floor(near, (186, 180, 200))
    near.line((7, 47, 7, 32), fill=INKY)
    near.ellipse((5, 28, 9, 32), fill=SUN)


def place_bridge(far, near, r, c):
    hills(far, r, 40, (120, 170, 130), 2)
    far.rectangle((0, 38, 63, 46), fill=(60, 150, 200))
    red = (226, 84, 60)
    for x in (12, 48):
        far.rectangle((x, 8, x + 3, 42), fill=red)
        far.line((x - 1, 18, x + 4, 18), fill=red)
    line = [(x, 10 + 18 * (1 - ((x - 31.5) / 18) ** 2) if 13 <= x <= 50 else 10 + (13 - x if x < 13 else x - 50) * 1.6) for x in range(64)]
    far.line(line, fill=red)
    for x, y in line[::4]:
        far.line((x, y, x, 34), fill=(240, 140, 110))
    far.rectangle((0, 34, 63, 35), fill=red)
    floor(near, (150, 200, 120))
    near.ellipse((3, 42, 13, 50), fill=(90, 170, 100))
    near.ellipse((50, 43, 60, 50), fill=(90, 170, 100))


def place_farm(far, near, r, c):
    hills(far, r, 46, (170, 214, 110))
    x = r.choice((6, 40))
    far.rectangle((x, 28, x + 18, 46), fill=(206, 70, 60))
    far.polygon([(x - 2, 28), (x + 3, 19), (x + 15, 19), (x + 20, 28)], fill=(140, 50, 60))
    far.rectangle((x + 6, 35, x + 12, 46), fill=CREAM)
    far.line((x + 6, 35, x + 12, 46), fill=CORAL)
    floor(near, (150, 200, 90))
    for k in range(0, 64, 8):
        near.rectangle((k + 2, 39, k + 3, 48), fill=WHITE)
    near.line((0, 41, 63, 41), fill=WHITE)
    near.line((0, 45, 63, 45), fill=WHITE)


def place_castle(far, near, r, c):
    wall = r.choice(((190, 180, 214), (230, 200, 220), (176, 196, 224)))
    far.rectangle((16, 28, 48, 46), fill=wall)
    for x, top in ((12, 20), (28, 14), (44, 20)):
        far.rectangle((x, top, x + 8, 46), fill=mix(wall, WHITE, .25))
        far.polygon([(x - 2, top), (x + 10, top), (x + 4, top - 11)], fill=c)
        far.rectangle((x + 3, top + 5, x + 5, top + 8), fill=SUN)
    far.pieslice((27, 34, 37, 54), 180, 360, fill=(110, 74, 70))
    floor(near, (120, 204, 130))
    for x in (6, 57):
        near.ellipse((x - 5, 38, x + 5, 48), fill=(70, 170, 110))


def place_library(far, near, r, c):
    far.rectangle((0, 0, 63, 46), fill=(120, 76, 70))
    for y in (1, 13, 25, 37):
        x = 1
        while x < 62:
            wide, high = r.randrange(2, 5), r.randrange(6, 10)
            far.rectangle((x, y + 10 - high, min(62, x + wide - 1), y + 10), fill=mix(r.choice(POP + ((90, 110, 200),)), PLUM, .3))
            x += wide + (r.random() < .2)
        far.rectangle((0, y + 11, 63, y + 11), fill=(80, 48, 56))
    floor(near, (176, 100, 90), (210, 140, 110))
    near.line((8, 47, 8, 24), fill=INKY)
    near.polygon([(3, 26), (13, 26), (10, 17), (6, 17)], fill=SUN)


def place_arcade(far, near, r, c):
    far.rectangle((0, 0, 63, 46), fill=(50, 30, 96))
    for k in range(4):
        x, colour = 1 + k * 16, POP[(k + r.randrange(5)) % 5]
        far.rounded_rectangle((x, 12, x + 13, 46), 2, fill=mix(colour, PLUM, .3))
        far.rectangle((x + 2, 18, x + 11, 28), fill=INKY)
        for _ in range(6):
            far.point((r.randrange(x + 3, x + 11), r.randrange(19, 28)), fill=r.choice(POP))
        far.rectangle((x + 2, 13, x + 11, 15), fill=SUN)
        far.point((x + 4, 32), fill=CORAL)
    floor(near, (90, 50, 140), BUBBLE)
    for k in range(0, 64, 8):
        near.rectangle((k, 50, k + 3, 53), fill=(120, 76, 180))


def place_stadium(far, near, r, c):
    far.rectangle((0, 12, 63, 40), fill=(70, 70, 130))
    for y in range(14, 40, 4):
        for x in range(y // 4 % 2, 64, 3):
            far.rectangle((x, y, x + 1, y + 1), fill=r.choice(POP + (CREAM,)))
    for x in (7, 56):
        far.line((x, 14, x, 4), fill=(200, 200, 220))
        far.rectangle((x - 5, 1, x + 5, 5), fill=(255, 255, 220))
    far.rectangle((0, 40, 63, 46), fill=INKY)
    far.line((0, 40, 63, 40), fill=c)
    floor(near, (80, 190, 100), WHITE)
    for k in range(0, 64, 16):
        near.rectangle((k, 47, k + 7, 54), fill=(96, 206, 112))


def place_autumn(far, near, r, c):
    hills(far, r, 46, (230, 160, 80))
    floor(near, (200, 130, 70))
    for x in (8, 54):
        tree(near, x, 47, r.randrange(13, 19), r.choice(((240, 130, 50), (226, 84, 60), (250, 190, 60))))
    for _ in range(10):
        near.point((r.randrange(64), r.randrange(47, 54)), fill=r.choice((SUN, CORAL, (255, 150, 50))))


def place_mushrooms(far, near, r, c):
    for _ in range(4):
        x, h = r.randrange(6, 58), r.randrange(14, 26)
        far.rectangle((x - 2, 46 - h, x + 2, 46), fill=(150, 130, 180))
        far.pieslice((x - 9, 38 - h, x + 9, 54 - h), 180, 360, fill=(110, 90, 170))
    floor(near, (70, 170, 130))
    for x in (9, 54):
        h, colour = r.randrange(10, 20), r.choice((CORAL, BUBBLE, (255, 160, 60)))
        near.rectangle((x - 3, 48 - h, x + 3, 48), fill=CREAM)
        near.pieslice((x - 9, 39 - h, x + 9, 57 - h), 180, 360, fill=colour)
        for px, py in ((-5, -3), (0, -6), (4, -2)):
            near.rectangle((x + px, 48 - h + py, x + px + 1, 49 - h + py), fill=WHITE)


def place_clouds(far, near, r, c):
    for k, colour in enumerate((CORAL, (255, 160, 60), SUN, MINT, AQUA, (150, 130, 240))):
        far.arc((2 + k * 2, 10 + k * 2, 61 - k * 2, 69 - k * 2), 180, 360, fill=colour, width=2)
    near.rectangle((0, 49, 63, 54), fill=WHITE)
    for k in range(6):
        near.ellipse((k * 11 - 1, 43 + k % 2 * 2, k * 11 + 10, 53), fill=WHITE)
        near.arc((k * 11 + 1, 48, k * 11 + 8, 54), 20, 160, fill=(206, 216, 244))


def place_game(far, near, r, c):
    for x, y in ((r.randrange(4, 14), 20), (r.randrange(42, 52), 16)):
        for k in range(2):
            far.rectangle((x + k * 7, y, x + k * 7 + 5, y + 5), fill=(240, 170, 60), outline=(170, 100, 40))
        far.ellipse((x + 4, y - 7, x + 8, y - 2), fill=SUN)
    near.rectangle((0, 46, 63, 54), fill=(206, 120, 70))
    near.rectangle((0, 46, 63, 48), fill=(90, 210, 90))
    for k in range(0, 64, 8):
        near.line((k, 49, k, 54), fill=(160, 84, 50))
    near.rectangle((50, 36, 60, 46), fill=(60, 180, 90))
    near.rectangle((48, 33, 62, 37), fill=(90, 214, 110))


def place_supermarket(far, near, r, c):
    far.rectangle((0, 0, 63, 46), fill=(214, 236, 240))
    far.rectangle((0, 3, 63, 5), fill=c)
    for y in (8, 21, 34):
        for x in range(1, 62, 5):
            colour = r.choice(POP)
            far.rectangle((x, y + r.randrange(3), x + 3, y + 9), fill=colour)
            far.line((x, y + 6, x + 3, y + 6), fill=WHITE)
        far.rectangle((0, y + 10, 63, y + 11), fill=(150, 160, 190))
    floor(near, (236, 236, 246), WHITE)
    for k in range(0, 64, 16):
        near.rectangle((k, 48, k + 7, 54), fill=(206, 214, 232))


# name: (the caption, how to draw it, the sky by day, the sky by night, is there weather)
DAY, DUSK = ((84, 190, 250), (200, 240, 255)), ((18, 16, 58), (84, 60, 140))
SPACE = ((10, 8, 36), (44, 26, 84))
PLACES = {
    "park": ("IN THE PARK", place_park, DAY, DUSK, True), "beach": ("AT THE BEACH", place_beach, DAY, ((40, 24, 90), (240, 120, 130)), True),
    "moon": ("ON THE MOON", place_moon, SPACE, SPACE, False), "mars": ("ON MARS", place_mars, ((150, 70, 90), (255, 170, 120)), ((50, 24, 60), (170, 80, 90)), False),
    "city": ("IN THE CITY", place_city, ((255, 150, 130), (255, 220, 160)), ((20, 14, 60), (130, 50, 130)), True), "desert": ("IN THE DESERT", place_desert, ((90, 190, 240), (255, 236, 190)), DUSK, False),
    "snow": ("IN THE ALPS", place_snow, ((110, 180, 240), (226, 240, 255)), DUSK, True), "sea": ("UNDER THE SEA", place_sea, ((50, 160, 220), (30, 110, 190)), ((20, 70, 140), (14, 40, 100)), False),
    "candy": ("IN CANDYLAND", place_candy, ((170, 210, 255), (255, 220, 240)), ((70, 40, 120), (200, 100, 170)), False), "jungle": ("IN THE JUNGLE", place_jungle, ((60, 160, 120), (150, 226, 140)), ((10, 40, 60), (30, 90, 90)), True),
    "volcano": ("BY A VOLCANO", place_volcano, ((90, 50, 110), (255, 140, 90)), ((30, 16, 50), (150, 50, 70)), False), "blossom": ("IN JAPAN", place_blossom, ((130, 200, 250), (255, 226, 236)), DUSK, True),
    "paris": ("IN PARIS", place_paris, ((140, 190, 250), (255, 220, 210)), DUSK, True), "bridge": ("BY THE BRIDGE", place_bridge, DAY, ((40, 30, 90), (255, 130, 110)), True),
    "farm": ("ON THE FARM", place_farm, DAY, DUSK, True), "castle": ("AT THE CASTLE", place_castle, ((120, 180, 250), (250, 220, 240)), DUSK, True),
    "library": ("IN THE LIBRARY", place_library, DAY, DUSK, False), "arcade": ("AT THE ARCADE", place_arcade, SPACE, SPACE, False),
    "stadium": ("ON MATCH DAY", place_stadium, DAY, DUSK, True), "autumn": ("IN AUTUMN", place_autumn, ((120, 190, 240), (255, 230, 190)), DUSK, True),
    "mushrooms": ("IN WONDERLAND", place_mushrooms, ((130, 110, 220), (255, 190, 220)), ((30, 20, 80), (110, 70, 160)), False), "clouds": ("ON CLOUD NINE", place_clouds, ((110, 190, 255), (220, 240, 255)), DUSK, False),
    "game": ("IN A GAME", place_game, ((90, 150, 255), (170, 210, 255)), ((30, 24, 90), (90, 70, 170)), False), "shop": ("AT THE STORE", place_supermarket, DAY, DAY, False),
}
DARK_ROOMS = ("library", "arcade", "shop")  # no stars and no birds in here
FRIENDS = ("", "", "cat", "dog", "duckling", "snail")
PASSING = ("", "birds", "butterfly", "plane", "star", "saucer", "balloon")


def read_seen():
    """What was on the wall before, so that a restart does not bring the same scenes back."""
    try:
        with open(os.path.join(os.path.dirname(CONFIG), "seen.json")) as f:
            told = json.load(f)
        return {str(k): [str(n) for n in names][-1000:] for k, names in told.items()}
    except (OSError, ValueError, TypeError, AttributeError):
        return {}


def write_seen(seen):
    path = os.path.join(os.path.dirname(CONFIG), "seen.json")
    try:
        with open(path + ".tmp", "w") as f:
            json.dump(seen, f)
        os.replace(path + ".tmp", path)
    except OSError as e:  # no great loss: the wall only forgets what it showed
        LOG.say("scene", f"could not remember what was on: {e}")


def rarest(dice, options, used):
    """One of the options that we have not seen for the longest time. `used` lists them, newest last."""
    options = sorted(set(options))
    dice.shuffle(options)
    options.sort(key=lambda k: used.index(k) if k in used else -1)
    return dice.choice(options[:max(1, len(options) // 3)])


def invent(dice, used):
    """The parts of a new scene. `used` remembers what was on before, and learns what is on now."""
    for _ in range(20):  # the same three together have to wait for a thousand scenes
        made = {part: rarest(dice, options, used.setdefault(part, [])) for part, options in (("hero", HEROES), ("act", ACTS), ("place", PLACES))}
        if "+".join(made.values()) not in used.setdefault("scene", []):
            break
    for part, name in (*made.items(), ("scene", "+".join(made.values()))):
        used[part] = ([k for k in used[part] if k != name] + [name])[-1000:]
    return {**made, "hat": dice.choice(HATS), "friend": dice.choice(FRIENDS), "passing": dice.choice(PASSING), "seed": dice.randrange(1 << 30)}


def made_title(made):
    """What is going on, in two short lines."""
    hero = made["hero"]
    first, second = f"{hero} {ACTS[made['act']][0]}", PLACES[made["place"]][0]
    return (first, second) if len(first) <= 15 else (hero, ACTS[made["act"]][0])


def passes_by(d, kind, i, sea):
    """Something small in the distance."""
    x = i * 84 // FRAMES - 10
    if kind == "birds" and not sea:
        for k in range(3):
            up = (i // 3 + k) % 2
            d.line([(x - k * 7 - 2, 8 + k * 2 - up), (x - k * 7, 9 + k * 2), (x - k * 7 + 2, 8 + k * 2 - up)], fill=INKY)
    elif kind == "butterfly":
        y, wide = 20 + round(5 * math.sin(TURN * i / 15)), 1 + i // 3 % 2
        d.rectangle((x - wide, y - 1, x + wide, y + 1), fill=BUBBLE)
        d.line((x, y - 1, x, y + 1), fill=INKY)
    elif kind == "plane" and not sea:
        d.line((x - 9, 7, x - 4, 7), fill=WHITE)
        d.line((x - 3, 6, x + 3, 6), fill=CORAL, width=2)
        d.point((x - 3, 5), fill=CORAL)
    elif kind == "star" and i < 14:
        d.line((60 - i * 4, 2 + i, 67 - i * 4, i), fill=CREAM)
    elif kind == "saucer":
        y = 9 + round(2 * math.sin(TURN * i / 10))
        d.ellipse((x - 3, y - 3, x + 3, y + 1), fill=AQUA)
        d.ellipse((x - 6, y - 1, x + 6, y + 2), fill=(190, 196, 224))
    elif kind == "balloon":
        y = 50 - i * 70 // FRAMES
        d.line((6, y + 4, 6, y + 9), fill=WHITE)
        d.ellipse((3, y - 3, 9, y + 4), fill=CORAL)


def scene_made(made, w):
    """Draw an invented scene."""
    r = random.Random(made["seed"])
    _, draw_act, moves, arms, rolling, high = ACTS[made["act"]]
    _, draw_place, day, night, weather = PLACES[made["place"]]
    dark, room, sea = w["night"], made["place"] in DARK_ROOMS, made["place"] == "sea"
    sky = night if dark else day
    tint = r.choice(POP)
    back = gradient(*(mix(c, tint, .12) for c in sky))
    colour = r.choice(POP + ((120, 110, 240), (255, 150, 60)))
    near = Image.new("RGBA", (64, 64))
    draw_place(ImageDraw.Draw(back), ImageDraw.Draw(near), r, colour)
    if dark and not room and sky is not SPACE:  # the lights are low, but the hero stays bright
        back = Image.blend(back, Image.new("RGB", (64, 64), (24, 18, 70)), .3)
        near = Image.merge("RGBA", (*Image.blend(near.convert("RGB"), Image.new("RGB", (64, 64), (24, 18, 70)), .3).split(), near.getchannel("A")))
    starry = (dark or sky is SPACE) and not room and not sea
    lines = made_title(made)
    left = draw_act in (act_paint, act_fish, act_bubbles, act_boba, act_garden, act_basket, act_magic, act_kite, act_pancakes, act_treasure, act_walk_snail)  # these need room on the right
    p = types.SimpleNamespace(hero=made["hero"], n=r.randrange(5), c=colour if colour != HEROES[made["hero"]][0] else AQUA, glow=mix(sky[1], WHITE, .25))

    def paint(im, d, i, turn):
        if starry:
            sky_only = back.getpixel((0, 0))
            for x, y in STARS[i // 8 % 2::2] + STARS[:14]:
                if y < 24 and sum(abs(a - b) for a, b in zip(im.getpixel((x, y)), sky_only)) < 90:
                    d.point((x, y), fill=(255, 250, 225))
        elif weather is False and sea:
            for k in range(6):
                d.ellipse((k * 11 + 3, (50 - i * 54 // FRAMES + k * 23) % 54, k * 11 + 5, (50 - i * 54 // FRAMES + k * 23) % 54 + 2), outline=(190, 236, 255))
        if not room:
            passes_by(d, made["passing"], i, sea)
        ground = ImageChops.offset(near, -i * 64 // FRAMES, 0) if rolling else near
        im.paste(ground, (0, 0), ground)
        # where the hero is
        x, y, stride = 24 if left else 32, ROAD - high, 0
        if moves == "hop":
            y -= round(11 * math.sin(math.pi * (i - 8) / 14)) if 8 < i < 22 else 0
        elif moves == "bump":
            y -= i // 3 % 2
        elif moves == "sway":
            x, y = x + round(2 * math.sin(turn)), y - round(1.4 * math.sin(turn * 2))
        elif moves == "fly":
            x, y = x + round(2 * math.sin(turn)), y - 2 - round(3 * math.cos(turn))
        elif moves == "bounce":
            y -= round(11 * abs(math.sin(turn)))
        elif moves == "dance":
            x, y, stride = x + round(3 * math.sin(turn * 2)), y - round(2 * abs(math.sin(turn * 2))), 1
        elif moves == "walk":
            stride = 1
        p.x, p.y, p.i, p.turn = x, y, i, turn
        if high < 4 and moves != "bounce":
            d.ellipse((x - 9, ROAD - 1, x + 9, ROAD + 1), fill=mix(im.getpixel((x, 53)), INKY, .35))
        friend = made["friend"]
        if friend and not rolling:
            fx = 54 if not left else 7
            if friend == "cat":
                small_cat(d, fx, ROAD + 1, i, flip=not left)
            elif friend == "dog":
                small_dog(d, fx, ROAD + 1, i, flip=not left)
            elif friend == "duckling":
                hop = i // 4 % 2
                d.ellipse((fx - 4, ROAD - 5 - hop, fx + 3, ROAD - hop), fill=SUN)
                d.ellipse((fx - 5, ROAD - 9 - hop, fx - 1, ROAD - 4 - hop), fill=SUN)
                d.point((fx - 6, ROAD - 6 - hop), fill=(255, 130, 40))
                d.point((fx - 4, ROAD - 7 - hop), fill=INKY)
            else:
                d.rectangle((fx - 5, ROAD - 1, fx + 5, ROAD), fill=(240, 200, 150))
                d.ellipse((fx - 3, ROAD - 8, fx + 4, ROAD - 1), fill=MINT)
                d.line((fx - 5, ROAD - 1, fx - 5 - i // 8 % 2, ROAD - 5), fill=(240, 200, 150))
        draw_act(d, p, False)
        critter(d, made["hero"], x, y, i, arms, made["hat"], colour, made["act"] in ("nap", "yoga"), stride)
        draw_act(d, p, True)
        if weather:
            fall(d, i, w, (0, 0, 63, 53))
        d.rectangle((0, 55, 63, 63), fill=PLUM)
        centre(d, lines[i >= FRAMES // 2], 57, SUN)
    return animate(back, paint)


# How well each scene suits the moment: 0 never, 1 any time, more when it fits.
# ---------- the scenes drawn by hand ----------
# How well each one suits the moment, where w is the weather: 0 is never, 1 is normal, and 5 or more is made for right now.
FUN = {
    fun_window_cat: lambda w: 5 if w["known"] and w["sky"] != "clear" else 1.5,
    fun_rainy_duck: lambda w: 5 if w["sky"] == "rain" else 0,
    fun_cozy_storm: lambda w: 6 if w["sky"] == "storm" else 0,
    fun_snowman: lambda w: 6 if w["sky"] == "snow" else 1 if w["c"] is not None and w["c"] < 2 else 0,
    fun_beach_dog: lambda w: 0 if w["night"] or w["sky"] not in ("clear", "cloud", "wind") else 5 if (w["c"] or 0) >= 22 else .6,
    fun_kite: lambda w: 0 if w["night"] else 5 if w["sky"] == "wind" else .8 if w["sky"] == "clear" else 0,
    fun_coffee: lambda w: 6 if 5.5 <= w["hour"] < 10.5 else 0,
    fun_sunset: lambda w: 7 if abs(w["hour"] - w["sunset"]) < 1.2 and w["sky"] in ("clear", "cloud", "wind") else .5,
    fun_neon_drive: lambda w: 2 if w["night"] else .7,
    fun_night_ops: lambda w: 1.5 if w["night"] else .4,
    fun_ufo: lambda w: 2.5 if w["night"] and w["sky"] == "clear" else .4,
    fun_runner: lambda w: .4 if w["night"] else 1.5,
    fun_cactus: lambda w: 3 if (w["c"] or 0) >= 28 else 1,
    fun_campfire: lambda w: 2 if w["night"] and w["sky"] in ("clear", "cloud") else 0,
    fun_frog: lambda w: 1.5 if w["night"] else .3,
    fun_astronaut: lambda w: 1.5 if w["night"] else .7,
    fun_lava_lamp: lambda w: 1.5 if w["night"] else .4,
    fun_ramen: lambda w: 2.5 if 11 <= w["hour"] < 14 or w["hour"] >= 17 or w["sky"] in ("rain", "storm") else .3,
    fun_sushi: lambda w: 2 if 11 <= w["hour"] < 14 or w["hour"] >= 17 else .3,
    fun_brush_teeth: lambda w: 4 if 6 <= w["hour"] < 10 else 0,
    fun_stretch: lambda w: 4 if 6 <= w["hour"] < 11 else .4,
    fun_make_bed: lambda w: 4 if 6 <= w["hour"] < 10 else 0,
    fun_breakfast_pets: lambda w: 4 if 6 <= w["hour"] < 11 else .4,
    fun_toaster: lambda w: 5 if 6 <= w["hour"] < 11 else .3,
    fun_balloons: lambda w: 0 if w["night"] else 2 if w["sky"] == "clear" else .5,
    fun_penguins: lambda w: 4 if w["sky"] == "snow" else 1,
    fun_train: lambda w: .3 if w["night"] else 1,
    fun_dragon: lambda w: 1,
    fun_aquarium: lambda w: 1.5,
    fun_camera: lambda w: 1.2,
    fun_office: lambda w: 1.2,
    fun_dino_skate: lambda w: 1,
    fun_karts: lambda w: .4 if w["night"] else 1,
    fun_blocks: lambda w: 1,
    fun_invaders: lambda w: 1.2 if w["night"] else .8,
    fun_car_chase: lambda w: 1,
    fun_airdrop: lambda w: 1,
    fun_barca_goal: lambda w: 1.5,
    fun_f1_start: lambda w: 1.2,
    fun_f1_race: lambda w: 1.2,
    fun_f1_pit: lambda w: 1.2,
    fun_dog: lambda w: 1.8,
    fun_dog_fetch: lambda w: .5 if w["night"] else 1.8,
    fun_tennis: lambda w: .5 if w["night"] else 1.4,
    fun_badminton: lambda w: 1.4,
    fun_barca_tifo: lambda w: 1.5,
    fun_barcelona_city: lambda w: 3 if abs(w["hour"] - w["sunset"]) < 1.5 else 1,
    fun_fireworks: lambda w: 9 if w["day"] in ((12, 31), (1, 1), (7, 4)) else 0,
    fun_tree: lambda w: 7 if w["day"][0] == 12 and 10 <= w["day"][1] <= 26 else 0,
    fun_pumpkin: lambda w: 7 if w["day"][0] == 10 and w["day"][1] >= 20 else 0,
}


def choose_fun(w, dice, lately=(), every=False):
    """Pick a scene that suits the moment, or with `every`, run through the whole collection."""
    options = [(f, 1 if every else fit(w)) for f, fit in FUN.items() if every or fit(w) > 0]
    # Something may come back when everything else has had its turn. What is made for right now, like fireworks tonight, may come back sooner.
    recent = lately[-8:]
    fresh = [(f, n) for f, n in options if f not in (recent if n >= 5 and not every else lately)]
    if not fresh:  # all seen: start again with those that were on longest ago
        options.sort(key=lambda pair: lately.index(pair[0]))
        fresh = options[:max(1, len(options) // 3)]
    return dice.choices([f for f, _ in fresh], [n for _, n in fresh])[0]


def qr_code(text):
    """A QR code as rows of True (dark) and False. Byte mode, error correction L, up to 106 letters."""
    data = text.encode()
    # The smallest of five sizes that the text fits in.
    version = next((v for v, room in enumerate((17, 32, 53, 78, 106), 1) if len(data) <= room), 0)
    if not version:
        raise ValueError("Too long for a QR code")
    # How many bytes hold the text, and how many are for checking.
    total, spare = (19, 34, 55, 80, 108)[version - 1], (7, 10, 15, 20, 26)[version - 1]
    # The text as bits: 0100 for "plain bytes", the length, the bytes, and two numbers in turn to fill what is left.
    bits = "0100" + f"{len(data):08b}" + "".join(f"{b:08b}" for b in data) + "0000"
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(total - len(words))]

    # Reed-Solomon check bytes, so a smudged code still scans.
    power, log, x = [], {}, 1
    # Tables that turn multiplying into adding, in the arithmetic with 256 numbers that QR codes use.
    for i in range(255):
        power.append(x)
        log[x] = i
        x = x << 1 ^ (0x11D if x & 128 else 0)

    def times(a, b):
        return power[(log[a] + log[b]) % 255] if a and b else 0
    # Dividing by this leaves a remainder, and the remainder is the check bytes.
    divisor = [1]
    for i in range(spare):
        divisor = [a ^ times(b, power[i]) for a, b in zip(divisor + [0], [0] + divisor)]
    rest = words + [0] * spare
    for i in range(total):
        lead = rest[i]
        for j, c in enumerate(divisor):
            rest[i + j] ^= times(c, lead)
    stream = "".join(f"{b:08b}" for b in words + rest[total:])

    # The square itself. `fixed` marks the points that every code of this size has.
    n = version * 4 + 17
    grid, fixed = [[False] * n for _ in range(n)], [[False] * n for _ in range(n)]

    def put(x, y, on):
        if 0 <= x < n and 0 <= y < n:
            grid[y][x], fixed[y][x] = bool(on), True
    # two dotted lines, by which a phone counts the rows
    for i in range(n):
        put(i, 6, i % 2 == 0)
        put(6, i, i % 2 == 0)
    # a small square in the corner that has no big one
    if version > 1:
        for dx in range(-2, 3):
            for dy in range(-2, 3):
                put(n - 7 + dx, n - 7 + dy, max(abs(dx), abs(dy)) != 1)
    # the three big squares in the corners, with a light edge
    for cx, cy in ((3, 3), (n - 4, 3), (3, n - 4)):
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                put(cx + dx, cy + dy, max(abs(dx), abs(dy)) not in (2, 4))

    # writes down, twice, which mask was used
    def stamp(mask):
        code = rest = 8 | mask  # 01 means level L
        for _ in range(10):
            rest = rest << 1 ^ (rest >> 9) * 0x537
        code = (code << 10 | rest) ^ 0x5412
        for i in range(15):
            on = code >> i & 1
            put(8, i if i < 6 else i + 1 if i < 8 else n - 15 + i, on)
            put(n - 1 - i if i < 8 else 7 if i == 8 else 14 - i, 8, on)
        put(8, n - 8, True)
    stamp(0)
    # The bits go up and down in a zigzag of two columns, around everything that is fixed.
    i, up = 0, True
    for right in range(n - 1, 0, -2):
        right -= right <= 6
        for y in (range(n - 1, -1, -1) if up else range(n)):
            for x in (right, right - 1):
                if not fixed[y][x]:
                    grid[y][x] = i < len(stream) and stream[i] == "1"
                    i += 1
        up = not up
    plain_grid = grid
    # Eight masks that flip points in a pattern. Try them all, and keep the one that is easiest to scan.
    masks = (lambda x, y: (x + y) % 2, lambda x, y: y % 2, lambda x, y: x % 3, lambda x, y: (x + y) % 3,
             lambda x, y: (x // 3 + y // 2) % 2, lambda x, y: x * y % 2 + x * y % 3,
             lambda x, y: (x * y % 2 + x * y % 3) % 2, lambda x, y: ((x + y) % 2 + x * y % 3) % 2)
    best = None
    for k, mask in enumerate(masks):
        grid = [[on != (not fixed[y][x] and mask(x, y) == 0) for x, on in enumerate(row)] for y, row in enumerate(plain_grid)]
        stamp(k)
        # The clearest pattern has few long runs, few solid blocks and nothing that looks like a corner.
        ugly = sum(3 * (grid[y][x] == grid[y][x + 1] == grid[y + 1][x] == grid[y + 1][x + 1]) for y in range(n - 1) for x in range(n - 1))
        for line in ["".join("01"[on] for on in row) for row in grid + [list(c) for c in zip(*grid)]]:
            ugly += sum(len(m[0]) - 2 for m in re.finditer(r"0{5,}|1{5,}", line))
            ugly += 40 * len(re.findall(r"(?=10111010000|00001011101)", line))
        # about half of the points should be dark
        ugly += abs(sum(map(sum, grid)) * 20 // (n * n) - 10) * 10
        if best is None or ugly < best[0]:
            best = ugly, grid
    return best[1]


def qr_picture(text, size=16):
    """A QR code big enough to print, with the white edge that cameras need."""
    grid = qr_code(text)
    im = Image.new("1", (len(grid) + 8,) * 2, 1)
    for y, row in enumerate(grid):
        for x, on in enumerate(row):
            if on:
                im.putpixel((x + 4, y + 4), 0)
    out = io.BytesIO()
    im.resize((im.width * size,) * 2, Image.NEAREST).save(out, "PNG")
    return out.getvalue()


def scene_scan(address, host=False):
    """A code to scan: yellow with SCAN ME for guests, blue with HOST for the people who live here."""
    grid = qr_code(address)
    n = len(grid)
    if n * 2 > 50:
        return None
    left = (64 - n * 2) // 2

    def paint(im, d, i, turn):
        d.rectangle((left - 4, 0, left + n * 2 + 3, n * 2 + 5), fill=WHITE)
        for y, row in enumerate(grid):
            for x, on in enumerate(row):
                if on:
                    d.rectangle((left + x * 2, 3 + y * 2, left + x * 2 + 1, 4 + y * 2), fill=(0, 0, 0))
        if host:
            return write(d, "HOST", 24, 58 + round(math.sin(turn) / 2), PLUM)
        write(d, "SCAN", 14, 58, PLUM)
        write(d, "ME!", 36 + round(math.sin(turn * 2)), 58, PLUM)
    return animate(blank(BLUE if host else SUN)[0], paint)


def wifi_text(cfg):
    """What a phone needs to join the Wi-Fi, in the form cameras understand."""
    safe = lambda v: re.sub(r'([\\;,:"])', r"\\\1", v)
    if not cfg["wifi_name"]:
        return ""
    return f"WIFI:T:WPA;S:{safe(cfg['wifi_name'])};P:{safe(cfg['wifi_password'])};;" if cfg["wifi_password"] else f"WIFI:T:nopass;S:{safe(cfg['wifi_name'])};;"


def scene_wifi(text):
    """The whole wall is the code, as large as it goes."""
    grid = qr_code(text)
    n = len(grid)
    k = 2 if n * 2 <= 58 else 1
    left, top = (64 - n * k) // 2, (64 - n * k) // 2 if k == 2 else 5
    im, d = blank(WHITE)
    for y, row in enumerate(grid):
        for x, on in enumerate(row):
            if on:
                d.rectangle((left + x * k, top + y * k, left + x * k + k - 1, top + y * k + k - 1), fill=(0, 0, 0))
    if k == 1:
        centre(d, "SCAN TO JOIN", 50, PLUM)
        centre(d, "OUR WI-FI", 57, CORAL)
    return Loop([im])


# ---------- trains ----------
# Caltrain, with a free key from 511.org.
class Trains:
    """The next Caltrains from their station, from 511, the Bay Area's transit service."""
    URL = "https://api.511.org/transit/StopMonitoring?"

    def __init__(self, cfg):
        self.cfg, self.found, self.at, self.error, self.stations = cfg, [], 0, "", []

    def poll(self):
        """Get all departures, and keep the ones from our station."""
        code, body, _ = fetch(self.URL + urllib.parse.urlencode({"api_key": self.cfg["transit_key"], "agency": "CT", "format": "json"}), limit=20_000_000)
        if code in (401, 403):
            raise RuntimeError("511 did not accept the train key. Run setup again to change it.")
        if code == 429:
            raise RuntimeError("511 says that is enough for now. It will try again later.")
        if code != 200:
            raise RuntimeError(f"Train times answered {code}")
        try:
            told = json.loads(body.decode("utf-8-sig"))
            told = told.get("Siri", told)["ServiceDelivery"]["StopMonitoringDelivery"]
            visits = [v for part in (told if isinstance(told, list) else [told]) for v in part.get("MonitoredStopVisit") or []]
        except (ValueError, KeyError, TypeError, AttributeError):
            raise RuntimeError("511 sent train times in a form I do not know")
        when = lambda text: calendar.timegm(datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).utctimetuple()) if text else 0
        first = lambda v: v[0] if isinstance(v, list) and v else v  # some feeds wrap names in a list
        found, names, station = {}, set(), plain(self.cfg["station"])
        for v in visits:
            try:
                trip = v["MonitoredVehicleJourney"]
                call = trip["MonitoredCall"]
                name = plain(str(first(call.get("StopPointName")) or ""))
                names.add(name)
                if not name.startswith(station):
                    continue
                aimed = when(call.get("AimedDepartureTime") or call.get("AimedArrivalTime"))
                at = when(call.get("ExpectedDepartureTime") or call.get("ExpectedArrivalTime")) or aimed
                way = "".join(str(trip.get("DirectionRef") or name).upper().split())
                north = way.startswith("N") or "NORTHBOUND" in name
                line = plain(str(first(trip.get("LineRef")) or ""))
                kind = next((k for k in ("EXPRESS", "LIMITED", "LOCAL") if k in line or k == "LOCAL"))
                if at:
                    found[at, north] = {"at": at, "north": north, "late": max(0, (at - aimed) // 60) if aimed else 0, "kind": kind}
            except (KeyError, ValueError, TypeError, AttributeError):
                continue  # one odd entry should not hide the rest
        self.stations = sorted(names)
        self.found, self.at, self.error = [found[k] for k in sorted(found)], time.time(), ""

    def next(self):
        """The next few trains the right way that have not left, as they were last heard of."""
        now = time.time()
        if now - self.at > 1200:
            return []
        ways = {"north": (True,), "south": (False,)}.get(self.cfg["trains"], (True, False))
        return [t for t in self.found if t["north"] in ways and 0 < t["at"] - now < 5400][:3]


def scene_trains(station, trains):
    """The next three trains."""
    now = time.time()
    # When each one leaves, and in how many minutes.
    rows = [(t, time.strftime("%I:%M", time.localtime(t["at"])).lstrip("0"), f"{int((t['at'] - now) // 60)}M") for t in trains]
    late = next((t for t in trains if t["late"] >= 3), None)
    notes = [*([f"{late['late']} MIN LATE"] if late else []), f"NEXT: {trains[0]['kind']}", plain(station)[:15]]

    def paint(im, d, i, turn):
        # the timetable: which way, when, and how long
        for n, (t, clock, left) in enumerate(rows):
            y = 2 + n * 9
            d.rounded_rectangle((1, y, 11, y + 8), 1, fill=CORAL if t["north"] else (20, 140, 170))
            write(d, "SF" if t["north"] else "SJ", 3, y + 2, WHITE)
            write(d, clock, 15, y + 2, (255, 170, 150) if t["late"] >= 3 else WHITE)
            write(d, left, 63 - len(left) * 4, y + 2, SUN)
        # the track
        d.rectangle((0, 50, 63, 54), fill=(90, 90, 110))
        for x in range(-8, 72, 8):
            d.line((x, 51, x + 3, 51), fill=(150, 130, 110))
        d.line((0, 53, 63, 53), fill=(210, 210, 220))
        # it rolls in, waits, and rolls out again
        x = round(-66 + 72 * (1 - (1 - i / 9) ** 2)) if i < 9 else 6 if i < 20 else round(6 + 70 * ((i - 20) / 9) ** 2)
        # the wire above, and the train with its red nose, stripe and windows
        d.line((0, 30, 63, 30), fill=(90, 100, 150))
        d.line((x + 20, 34, x + 24, 30), fill=(200, 200, 210))
        d.rounded_rectangle((x - 60, 35, x + 52, 50), 3, fill=WHITE)
        d.polygon([(x + 42, 35), (x + 49, 35), (x + 55, 46), (x + 55, 50), (x + 42, 50)], fill=(210, 40, 50))
        d.rectangle((x - 60, 46, x + 42, 48), fill=(210, 40, 50))
        d.polygon([(x + 47, 37), (x + 50, 37), (x + 53, 43), (x + 47, 43)], fill=(40, 40, 70))
        for q in range(-56, 38, 10):
            d.rectangle((x + q, 38, x + q + 6, 43), fill=(120, 190, 230))
        # while it stands still the door is open
        if 10 <= i < 20:
            d.rectangle((x + 24, 38, x + 30, 49), fill=(50, 40, 60))
            person(d, x + 27, 49, plain(OURS["names"][0]), i=i)
        d.point((x + 54, 47), fill=SUN)
        caption(d, i, *notes)
    out = animate(gradient((28, 30, 88), (110, 90, 160)), paint)
    out.ms = 150
    return out


# ---------- backup ----------
# A backup never holds passwords, keys or the PIN. One that comes back is checked before anything changes.
def make_backup(cfg):
    """Settings and pictures as one zip in a temporary file. Passwords and keys stay behind."""
    f = tempfile.TemporaryFile(dir=os.path.dirname(CONFIG))
    try:
        with PICTURES, zipfile.ZipFile(f, "w") as z:  # pictures are already as small as they get
            z.writestr("board.json", json.dumps({"backup": 1, "settings": {k: v for k, v in cfg.items() if k in SETTINGS and k not in PRIVATE}}))
            for name in photos():
                z.write(os.path.join(MEDIA, name), "photos/" + name)
    except BaseException:
        f.close()
        raise
    f.seek(0)
    return f


def read_backup(f):
    """The settings from a backup, and the pictures that are not here yet. Raises ValueError if it is not one of ours."""
    try:
        z = zipfile.ZipFile(f)
        if z.getinfo("board.json").file_size > 3_000_000:
            raise ValueError
        told = json.loads(z.read("board.json"))
        settings = told["settings"]
        if told["backup"] != 1 or not isinstance(settings, dict):
            raise ValueError
    except (zipfile.BadZipFile, KeyError, ValueError, TypeError, RuntimeError, NotImplementedError):
        raise ValueError("That is not a backup from this board.")
    good = {}
    for k, v in settings.items():
        if k in SETTINGS and k not in PRIVATE and (type(v) is type(SETTINGS[k]) or SETTINGS[k] is None and type(v) in (int, float, type(None))):
            good[k] = v
    return z, good


def restore_photos(z):
    """Put back pictures that are missing. Returns (how many, how many did not fit or could not be read)."""
    os.makedirs(MEDIA, exist_ok=True)
    here, added, skipped = set(photos()), 0, 0
    for info in z.infolist():
        name = info.filename.removeprefix("photos/")
        # Only names that the wall gives its own pictures. Nothing else gets out of the zip.
        if not info.filename.startswith("photos/") or not re.fullmatch(r"\d+-[0-9a-f]{8}\.png", name) or name in here:
            continue
        if len(here) >= ROLL or info.file_size > 12_000_000:
            skipped += 1
            continue
        try:
            raw = z.read(info)
            # It has to be a real picture of a sensible size before it is kept.
            with Image.open(io.BytesIO(raw), formats=("PNG",)) as im:
                if max(im.size) > PHOTO or getattr(im, "n_frames", 1) > FRAMES + 1:
                    raise ValueError
                im.load()
        except Exception:
            skipped += 1
            continue
        # Written next to its place first, so a power cut never leaves half a picture.
        tmp = os.path.join(MEDIA, name + ".tmp")
        with open(tmp, "wb") as out:
            out.write(raw)
        os.replace(tmp, os.path.join(MEDIA, name))
        here.add(name)
        added += 1
    return added, skipped


# ---------- photos and GIFs ----------
# Uploads are never kept as they came: each is opened, cut square, made small and written anew.
Image.MAX_IMAGE_PIXELS = 30_000_000
PHOTO = 96  # kept a little larger than the board, to leave room for the zoom


def square(im, size):
    """The middle of a picture, cut square."""
    im = im.convert("RGB")
    k = min(im.size)
    x, y = (im.width - k) // 2, (im.height - k) // 2
    return im.resize((size, size), Image.LANCZOS, (x, y, x + k, y + k))


def add_photo(raw, folder=None):
    """Store an uploaded picture or GIF as a small one that is quick to load."""
    im = Image.open(io.BytesIO(raw), formats=("PNG", "JPEG", "GIF", "WEBP"))
    folder = folder or MEDIA
    os.makedirs(folder, exist_ok=True)
    if len(photos(folder)) >= ROLL:
        raise ValueError(f"The camera roll is full ({ROLL}). Remove some first.")
    count, frames, ms = getattr(im, "n_frames", 1), [], 0
    if count > 600:
        raise ValueError("That GIF is too long.")
    if count == 1:
        frames, ms = [square(im, PHOTO)], 1000
    else:
        # At most thirty pictures, spread over the whole GIF, and each up for longer so that it takes as long as before.
        keep = {round(n * count / FRAMES) for n in range(FRAMES)} if count > FRAMES else set(range(count))
        for n in range(count):
            im.seek(n)
            ms += im.info.get("duration") or 100
            if n in keep:
                frames.append(square(im, 64))
        ms = max(40, round(ms / len(frames)))
    # The name starts with the time, so sorting by name is sorting by age.
    name = f"{int(time.time())}-{secrets.token_hex(4)}.png"
    frames[0].save(os.path.join(folder, name), "PNG", save_all=len(frames) > 1, **(
        {"append_images": frames[1:], "duration": ms, "loop": 0} if len(frames) > 1 else {}))
    return name


def photos(folder=None):
    """The names of all stored pictures, oldest first."""
    try:
        return sorted(n for n in os.listdir(folder or MEDIA) if re.fullmatch(r"\d+-[0-9a-f]{8}\.png", n))
    except FileNotFoundError:
        return []


def chosen(cfg):
    """The kinds of scenes that the host picked by hand: one, a few that take turns, or none in the usual mix."""
    return MIXES.get(cfg["mode"], (cfg["mode"],))


def voice_id(label):
    """The part of a photo's name in Google Home that never shows. A photo with a new name is a new switch there."""
    return "photo-" + hashlib.sha256(label.lower().encode()).hexdigest()[:10]


def load_photo(name):
    """A stored picture or GIF as a loop."""
    with Image.open(os.path.join(MEDIA, name)) as im:
        out = Loop([], round(im.info.get("duration") or STEP_MS))
        for n in range(getattr(im, "n_frames", 1)):
            im.seek(n)
            out.append(im.convert("RGB"))
    return out



# ---------- Pixoo 64 ----------
def without_flashes(grey, change):
    """The pictures that are fit to stand on their own. A wipe is fine in a smooth loop, but as one picture in four it is a flash."""
    detail = [ImageStat.Stat(g.resize((16, 16), Image.BOX)).stddev[0] for g in grey]
    enough = sorted(detail)[len(detail) // 2] * .45
    full = [n for n, much in enumerate(detail) if much >= enough]
    if len(full) == len(grey):
        return full
    middle = full[len(full) // 2]  # and none that is quite unlike the others
    unlike = {n: change(*sorted((n, middle))) for n in full}
    most = max(.4, 2 * sorted(unlike.values())[len(full) // 2])
    return [n for n in full if unlike[n] <= most]


def liveliest(frames, count):
    """The few pictures of a loop that show the most movement, and how much of the picture changes between them (0 to 1).
    Evenly spaced ones can all catch a waving arm in the same place, and then nothing seems to move."""
    total = len(frames)
    if count < 2:
        return list(frames[:count]), 0
    grey = [f.convert("L") for f in frames]

    @functools.cache
    def change(a, b):
        """How much of the picture is different, from 0 to 1."""
        return sum(ImageChops.difference(grey[a], grey[b]).histogram()[25:]) / (grey[a].width * grey[a].height)

    def steps(picks):
        return [change(*sorted((p, picks[(n + 1) % count]))) for n, p in enumerate(picks)]

    def score(picks):
        told = steps(picks)
        return sum(told) + 2 * min(told)  # no step may stand still

    good = without_flashes(grey, change)
    good = good if len(good) >= count else list(range(total))
    picks = [good[n * len(good) // count] for n in range(count)]
    if sum(steps(picks)) / count < .12:  # otherwise there is plenty of movement already, so keep it smooth
        # Try every choice from about fifteen pictures: few enough to be quick, and close enough together to miss nothing.
        some = good[::max(1, len(good) // 15)]
        halves = [p for p in some if p < total / 2], [p for p in some if p >= total / 2]
        if count % 2 == 0 and min(map(len, halves)) >= count // 2:
            # As many from each half, so that captions that take turns are up equally long.
            choices = (a + b for a, b in itertools.product(*(itertools.combinations(h, count // 2) for h in halves)))
        else:
            choices = itertools.combinations(some if len(some) >= count else good, count)
        picks = max(choices, key=score)
    return [frames[n] for n in picks], sum(steps(picks)) / count


def fingerprint(frames):
    """Tells whether pictures changed since they were sent, without keeping them."""
    digest = hashlib.sha256()
    for f in frames:
        digest.update(f.tobytes())
    return digest.digest()


class Refused(RuntimeError):
    """The Pixoo answered, but said no."""


class Pixoo:
    """The display: finds it, talks to it, and never rushes it."""
    FIND = "https://app.divoom-gz.com/Device/ReturnSameLANDevice"
    # The first Pixoo 64 and the newer one (Pixoo 64 II) take the same commands at different addresses.
    DOORS = ("/post", ":9000/divoom_api")
    # The newer one needs about 1.5 seconds for each picture, and shows an hourglass until all of them have arrived.
    # One single picture on top of a loop makes it restart: 5 times out of 5 in our tests, while a loop on top of a loop went
    # well every time. So it never gets a single picture. A scene goes up as one short loop, and a still is a loop of the same picture.
    LOOP, STILL = 4, 3
    # A record looks the same after half a turn, so three pictures are enough. It turns to the next one every TURN milliseconds.
    RECORD, TURN = 3, 500
    # The tests had 12 seconds of rest after each scene. If it restarts all the same, the wall gives it more time for two hours.
    REST, EVERY, CAREFUL = (12, 15, 20, 30), (30, 30, 45, 60), 7200
    # How long the same scene stays before small news in it, like another minute on a clock, is worth a new hourglass.
    HOLD, PAUSE = 300, 60
    HOURGLASS = 8  # seconds that a scene takes to arrive
    LIGHT = 0.45  # the brightest it was tested with
    MOVING = ("house", "trippy", "fun", "dates", "countdown", "photos", "picture", "art", "sky", "flight", "game", "newyear")
    BREATH, LISTEN = 2, 10  # seconds between two commands in a row, and between two hellos
    # Two signs of a restart that nothing else shows. A command gets through, but only after much longer than the usual second
    # or two. Or the number in its answers, which goes up by one or two each time, suddenly jumps.
    AWAY, JUMP = 7, 40
    MOMENTS = (1 / 2, 5 / 6, 1 / 6)  # the best moment of a scene is usually halfway

    def __init__(self, cfg):
        self.cfg, self.sent, self.sent_at, self.scene, self.error = cfg, None, 0, None, ""
        self.lit, self.level, self.looked_at, self.door = None, None, 0, None
        self.slow, self.turn, self.checked_at = False, 0, 0
        self.falls, self.since, self.sent_count, self.was, self.now, self.noted = [], None, 0, "", {}, time.time()
        self.busy = threading.Lock()  # held while a picture is on its way
        self.loops, self.heard_at, self.lively = 0, 0, False
        self.number, self.jumped = None, False  # the number in its last answer, and whether that jumped

    @property
    def care(self):
        """How careful to be, from 0 to 3: the number of restarts in the last two hours."""
        return min(3, sum(time.time() - at < self.CAREFUL for at, _ in self.falls))

    def fell(self, e):
        """Note that the Pixoo went away, and what it was doing, so that a pattern shows."""
        now, why = time.time(), "restarted" if isinstance(getattr(e, "reason", e), ConnectionError) else "dropped off the Wi-Fi"
        self.falls = [f for f in self.falls if now - f[0] < 86400][-99:] + [(now, why)]
        up = f"{(now - self.since) / 60:.0f} min" if self.since else "no time"
        LOG.say("pixoo", f"{why} after {up} and {self.sent_count} pictures, {now - self.sent_at:.0f}s after {self.was or 'nothing'}. Careful level {self.care}", **self.facts())
        self.since, self.sent_count = None, 0

    def facts(self):
        """The columns of the log that are about the Pixoo."""
        return {**self.now, "minutes_up": round((time.time() - self.since) / 60, 1) if self.since else "", "pictures_sent": self.sent_count,
                "careful_level": self.care, "moving_scenes": "on" if self.cfg.get("moves") else "off"}

    def health(self):
        """What the host page shows about the Pixoo."""
        return {"up": self.since and time.time() - self.since, "falls": len([1 for at, _ in self.falls if time.time() - at < 86400]),
                "last": self.falls[-1] if self.falls else None, "care": self.care}

    def dim(self, frames, kind):
        """Take the edge off very bright pictures: they draw a lot of power."""
        load = max(sum(ImageStat.Stat(f).mean) / 765 for f in frames) * (self.level or 100) / 100
        most = self.LIGHT
        self.now = {"showing": kind, "pictures": len(frames), "light_percent": round(min(load, most) * 100)}
        self.was = f"{kind} ({len(frames)} pictures, {min(load, most):.0%} light)"
        return frames if load <= most else [f.point(lambda v: round(v * most / load)) for f in frames]

    def moving(self, kind):
        """Does this kind of scene move?"""
        return self.cfg["moves"] and self.cfg["animate"] and kind in self.MOVING

    def settled(self, scene):
        """Is this scene up, and staying as it is for now? In a moving scene, small news can wait, like another song in the house.
        On the album cover, another song is the news."""
        if not self.slow or not self.scene or self.scene[0] != scene[0]:
            return False
        moving = self.moving(scene[0])
        same = self.scene[:2] == scene[:2] if moving and scene[0] != "art" else self.scene == scene
        return same and 0 <= time.time() - self.checked_at < (self.HOLD if moving else self.PAUSE)

    def motion(self, scene):
        """In words for the host page: is this scene up yet, and does it move?"""
        if not self.slow or not self.cfg["moves"] or scene[0] == "off":
            return ""
        if not self.settled(scene) and scene != self.scene:
            return "On its way to the Pixoo"
        return "Moving" if self.lively else "This one is a still picture"

    def due(self):
        """Seconds until it can take the next scene."""
        rest = self.REST[self.care] if self.slow else 0
        return max(0, min(rest, rest - (time.time() - self.sent_at)))

    def delay(self):
        """Seconds until a scene that starts now can be seen."""
        return self.due() + self.HOURGLASS if self.slow else 0

    def stay(self):
        """The least time a scene needs on the newer model, in seconds."""
        return self.EVERY[self.care] if self.slow else 0

    def command(self, **body):
        """The newer model now and then refuses a command or hangs up for no reason, so ask it again calmly.
        Raises if it restarted meanwhile: then it needs a rest, and the whole scene again."""
        began = time.monotonic()
        for wait in (1, 2, None):
            try:
                reply = self.ask(**body)
                break
            except (Refused, ConnectionResetError, BrokenPipeError) as e:
                if not self.slow or wait is None:
                    raise
                # It may go well the second time, but a stumble is the first sign of a restart, so write it down.
                part = f" {body['PicOffset'] + 1} of {body['PicNum']}" if "PicNum" in body else ""
                LOG.say("pixoo", f"stumbled at {body['Command']}{part}, {self.was or 'no picture yet'}: {type(e).__name__}", **self.facts())
                time.sleep(wait)
        took = time.monotonic() - began
        if self.slow and took > self.AWAY:
            raise ConnectionResetError(f"it was away for {took:.0f} seconds during {body['Command']}")
        self.check()
        return reply

    def check(self):
        """Raises if the number in its answers jumped, because then it restarted since the answer before."""
        if self.jumped:
            self.number, self.jumped = None, False
            raise ConnectionResetError("it started counting again")

    def ask(self, **body):
        """Command has to come first in the message. Tries both doors until one answers, then stays with it."""
        refused = None
        for door in (self.door,) if self.door else self.DOORS:
            try:
                code, raw = post_whole(f"http://{self.cfg['pixoo']}{door}", json.dumps(body).encode())
                reply = json.loads(raw) if code == 200 else {}
            # Nobody listens at this door, so try the other one. Any other trouble means that the Pixoo is away.
            except urllib.error.URLError as e:
                self.door = None
                if not isinstance(e.reason, ConnectionRefusedError):
                    raise
                refused = e
                continue
            except ValueError:
                code, reply = "no sense in its answer", {}
            # The two models have different names for the result. 0 means that it went well.
            result = reply.get("error_code", reply.get("ReturnCode")) if isinstance(reply, dict) else None
            if result != 0:
                if not self.door and door != self.DOORS[-1]:
                    continue  # something else may live behind this door
                why = str(reply.get("ReturnMessage") or "")[:60] if isinstance(reply, dict) else ""
                raise Refused(f"The Pixoo refused {body['Command']} ({code}, {result}{', ' + why if why else ''})")
            if not self.door:
                self.since = time.time()
                LOG.say("pixoo", "connected" + (" (the newer model)" if door == self.DOORS[1] else ""), **self.facts())
            self.door, self.slow, self.heard_at = door, door == self.DOORS[1], time.time()
            # The newer model numbers its answers. A jump means that it restarted since the last one.
            before, self.number = self.number, figure(reply.get("PacketFlag"))
            if self.slow and before and self.number and not 0 <= self.number - before <= self.JUMP:
                self.jumped = True
            return reply
        raise refused or RuntimeError("Nothing there answers like a Pixoo")

    def listen(self):
        """A quick restart between two pictures would go unseen, so say hello every few seconds. Raises if nobody is there."""
        if not self.slow or not self.door or time.time() - max(self.heard_at, self.sent_at) < self.LISTEN:
            return
        try:
            self.ask(Command="Channel/GetIndex")
        except Refused:
            self.heard_at = time.time()
        self.check()

    def light(self, on, level):
        """Screen on or off, and how bright. Only sent when it changes."""
        if self.slow and time.time() - self.sent_at < 2 * self.BREATH:
            return  # right after a picture, one more command can be too much for it; there is another chance in a second
        if on != self.lit:
            self.command(Command="Channel/OnOffScreen", OnOff=int(on))
            self.lit, self.scene = on, None
            self.breathe()
        if on and level != self.level:
            self.command(Command="Channel/SetBrightness", Brightness=level)
            self.level = level
            self.breathe()

    def breathe(self):
        """A little rest between two commands."""
        if self.slow:
            time.sleep(self.BREATH)

    def upload(self, frames, ms=None):
        """Send pictures, and wait for each to arrive."""
        ms = ms or getattr(frames, "ms", STEP_MS)
        # Without a reset, the Pixoo stops responding after about 300 images.
        with self.busy:
            self.command(Command="Draw/ResetHttpGifId")
            self.breathe()
            for n, im in enumerate(frames):  # never stop halfway: that leaves the Pixoo loading for ever
                self.command(Command="Draw/SendHttpGif", PicNum=len(frames), PicWidth=64, PicOffset=n, PicID=1,
                             PicSpeed=ms, PicData=base64.b64encode(im.tobytes()).decode())
                self.sent_count += 1

    def show_gently(self, frames, scene):
        """For the newer model: a scene goes up as one short loop, and stays. True if something was sent."""
        if self.due() or self.settled(scene):
            return False
        fresh = scene != self.scene
        self.turn = 0 if fresh else self.turn + 1
        some, ms = self.choose(frames, scene[0])
        raw = fingerprint(some)
        if raw == self.sent and time.time() - self.sent_at < 900:  # it is up already
            self.scene, self.checked_at = scene, time.time()
            return False
        self.lively = any(f is not some[0] for f in some)
        self.upload(self.dim(some, scene[0]), ms)
        self.loops += self.lively
        return self.arrived(raw, scene)

    def choose(self, frames, kind):
        """The few pictures that stand for the whole loop, and how many milliseconds each is up."""
        if getattr(frames, "pages", False):
            return list(frames), frames.ms
        if self.moving(kind) and len(frames) >= self.LOOP:
            if kind == "art":
                return [frames[n * len(frames) // self.RECORD] for n in range(self.RECORD)], self.TURN
            return liveliest(frames, self.LOOP)[0], round(getattr(frames, "ms", STEP_MS) * len(frames) / self.LOOP)
        # The best moment first, and other moments of the same scene later. A wheel has to end on the winner.
        at = 1 if kind == "spin" else self.MOMENTS[self.turn % len(self.MOMENTS)]
        return [frames[min(len(frames) - 1, int(len(frames) * at))]] * self.STILL, self.TURN

    def arrived(self, raw, scene):
        """Remember what is up now."""
        self.sent, self.scene, self.error = raw, scene, ""
        self.sent_at = self.checked_at = time.time()
        return True

    def show(self, frames, scene, first=None, gap=30):
        """Send the loop if it is worth sending. A new scene goes at once, led by the still
        image `first`; small changes within a scene wait `gap` seconds to spare the Pixoo."""
        if self.slow:
            return self.show_gently(frames, scene)
        raw, age, fresh = fingerprint(frames), time.time() - self.sent_at, scene != self.scene
        if not (fresh or (raw != self.sent and age >= gap) or age >= 300):
            return False
        if fresh and first:
            self.upload([first])
        self.upload(frames if self.cfg["animate"] else frames[:1])
        return self.arrived(raw, scene)

    @classmethod
    def find(cls):
        """Ask Divoom which Pixoos are on this network, as (name, address)."""
        code, raw, _ = fetch(cls.FIND, b"{}", {"Content-Type": "application/json"})
        found = json.loads(raw).get("DeviceList") or [] if code == 200 else []
        return [(d.get("DeviceName", "Pixoo"), d["DevicePrivateIP"]) for d in found if d.get("DevicePrivateIP")]

    def moved(self):
        """The router may have given the Pixoo a new address. True if there is a new one to try; asks at most every ten minutes."""
        if time.time() - self.looked_at < 600:
            return False
        self.looked_at = time.time()
        found = {ip for ip in (home_ip(ip) for _, ip in self.find()) if ip}
        if len(found) != 1 or found == {self.cfg["pixoo"]}:
            return False
        self.cfg["pixoo"], self.lit, self.level, self.scene, self.door = found.pop(), None, None, None, None
        return True


def home_ip(s):
    """The address if it is one on a home network, else None."""
    try:
        ip = ipaddress.IPv4Address(s.strip())
    except ValueError:
        return None
    return str(ip) if ip.is_private and not ip.is_loopback else None


class Phones:
    """Who is home, going by whose phone is on the Wi-Fi. Only for phones their owners added, and nothing is written down."""
    AWAY, SWEEP, WAIT = 1200, 900, 12  # phones nap, so somebody is only out after 20 quiet minutes

    def __init__(self, cfg):
        self.cfg, self.seen, self.last, self.swept, self.began = cfg, {}, time.time(), 0, time.time()

    @staticmethod
    def table():
        """The phones and other things the Pi has just heard from: address to hardware address."""
        with open("/proc/net/arp") as f:
            rows = [line.split() for line in f.readlines()[1:]]
        return {r[0]: r[3].lower() for r in rows if len(r) >= 6 and int(r[2], 16) & 2 and r[3] != "00:00:00:00:00:00"}

    @staticmethod
    def router():
        """The address of the router."""
        with open("/proc/net/route") as f:
            for r in (line.split() for line in f.readlines()[1:]):
                if r[1] == "00000000" and int(r[2], 16):
                    return ".".join(str(b) for b in int(r[2], 16).to_bytes(4, "little"))
        return ""

    def knock(self, ips):
        """An empty message makes the Pi ask who has each address. Returns who answered."""
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            for ip in ips:
                try:
                    s.sendto(b"", (ip, 9))
                except OSError:
                    pass
                time.sleep(.05)
        time.sleep(self.WAIT)  # an old answer is only thrown away after a few unanswered questions
        return {ip: mac for ip, mac in self.table().items() if ip in ips}

    def add(self, name, ip):
        """Remember the phone that is asking, by its hardware address."""
        mac = self.table().get(ip)
        if not mac:
            raise ValueError("The Pi cannot see this phone. Is it on the home Wi-Fi?")
        phones = {n: p for n, p in self.cfg["phones"].items() if p["mac"] != mac and n != name}
        self.cfg["phones"] = {**phones, name: {"mac": mac, "ip": ip}}
        self.seen[name] = time.time()

    def out(self):
        """Who is not at home."""
        now = time.time()
        return [n for n in self.cfg["phones"] if now - self.seen.get(n, self.began) > self.AWAY]

    def poll(self):
        """Returns the names of those who just came home, and whether a phone has a new address."""
        phones, now, router = dict(self.cfg["phones"]), time.time(), self.router()
        gone, self.last, was = now - self.last, now, self.out()
        if not phones:
            return [], False
        heard = self.knock({p["ip"] for p in phones.values()} | ({router} if router else set()))
        if router not in heard:  # the Pi itself is cut off, so this says nothing about the phones
            for n in phones:
                self.seen[n] = min(time.time(), self.seen.get(n, self.began) + gone)
            return [], False
        lost = [n for n, p in phones.items() if heard.get(p["ip"]) != p["mac"]]
        if any(n in was for n in lost) and now - self.swept > self.SWEEP:  # perhaps the router gave it another address
            self.swept = now
            near = router.rsplit(".", 1)[0]
            heard.update(self.knock({f"{near}.{n}" for n in range(1, 255)} - {self.cfg["pixoo"]}))
        where, back, moved = {mac: ip for ip, mac in heard.items()}, [], False
        for n, p in phones.items():
            if p["mac"] in where:
                self.seen[n] = time.time()
                back += [n] if n in was else []
                if where[p["mac"]] != p["ip"] and self.cfg["phones"].get(n) == p:
                    self.cfg["phones"] = {**self.cfg["phones"], n: {**p, "ip": where[p["mac"]]}}
                    moved = True
        return [n for n in back if n in self.cfg["phones"]], moved


class Finds:
    """A few new GIFs from GIPHY each night. Nothing goes up until the host picks it."""
    API = "https://api.giphy.com/v1/gifs/search?"
    A_DAY, WAITING = 6, 18

    def __init__(self, cfg):
        self.cfg, self.error, self.busy = cfg, "", threading.Lock()
        self.path = os.path.join(FINDS, "list.json")
        try:
            with open(self.path) as f:
                self.book = json.load(f)
        except (FileNotFoundError, ValueError):
            self.book = {"day": "", "seen": [], "titles": {}}

    def write(self):
        """Save the list, in one go."""
        os.makedirs(FINDS, exist_ok=True)
        with open(self.path + ".tmp", "w") as f:
            json.dump(self.book, f)
        os.replace(self.path + ".tmp", self.path)

    def due(self):
        """True once a day, from four in the morning."""
        t = time.localtime()
        return bool(self.cfg["giphy_key"] and self.cfg["topics"]) and t.tm_hour >= 4 and self.book["day"] != time.strftime("%Y-%m-%d", t)

    def search(self, topic, offset):
        """Ask GIPHY for a few GIFs about a topic."""
        code, body, _ = fetch(self.API + urllib.parse.urlencode({
            "api_key": self.cfg["giphy_key"], "q": topic[:50], "limit": 12, "offset": offset, "rating": "g"}))
        if code in (401, 403):
            raise RuntimeError("GIPHY did not accept the key. Run setup again to change it.")
        if code == 429:
            raise RuntimeError("GIPHY says that is enough for now. It will try again later.")
        if code != 200:
            raise RuntimeError(f"GIPHY answered {code}")
        return json.loads(body).get("data") or []

    def look(self):
        """Fetch today's finds. Returns how many were added."""
        if not self.busy.acquire(blocking=False):
            return 0
        try:
            dice, added = random.Random(), 0
            topics = list(self.cfg["topics"])
            # The topics take turns until there are enough, or until it has tried twice for each.
            dice.shuffle(topics)
            for turn in range(self.A_DAY * 2):
                if added >= self.A_DAY or not topics:
                    break
                topic = topics[turn % len(topics)]
                choices = [g for g in self.search(topic, dice.randrange(0, 60)) if g.get("id") and g["id"] not in self.book["seen"]]
                dice.shuffle(choices)
                # the first one that can be used; what was tried never comes back
                for g in choices[:3]:
                    self.book["seen"] = (self.book["seen"] + [g["id"]])[-1500:]
                    if self.take(g, topic):
                        added += 1
                        break
            self.book["day"] = time.strftime("%Y-%m-%d", time.localtime())
            for old in photos(FINDS)[:-self.WAITING]:  # the ones nobody picked
                self.drop(old)
            self.error = ""
            self.write()
            return added
        finally:
            self.busy.release()

    def take(self, g, topic):
        """Store one GIF for the host to look at. False if it cannot be used."""
        try:
            sizes = g["images"]
            wide = int(sizes["original"]["width"]) >= int(sizes["original"]["height"])
            url = sizes["fixed_height_small" if wide else "fixed_width_small"]["url"]
            where = urllib.parse.urlparse(url)
            if where.scheme != "https" or not (where.hostname or "").endswith(".giphy.com"):
                return False
            code, raw, _ = fetch(url)
            if code != 200:
                return False
            with PICTURES:
                name = add_photo(raw, FINDS)
            self.book["titles"][name] = plain(topic)[:30]
            return True
        except Exception as e:  # skip a bad one and carry on
            LOG.say("find", type(e).__name__)
            return False

    def drop(self, name):
        """Throw a find away."""
        self.book["titles"].pop(name, None)
        try:
            os.remove(os.path.join(FINDS, name))
        except FileNotFoundError:
            pass

    def decide(self, name, keep):
        """The host keeps a find for the camera roll, or not."""
        if name not in photos(FINDS):
            return
        if keep:
            os.makedirs(MEDIA, exist_ok=True)
            if len(photos()) >= ROLL:
                raise ValueError(f"The camera roll is full ({ROLL}). Remove some first.")
            os.replace(os.path.join(FINDS, name), os.path.join(MEDIA, name))
        self.drop(name)
        self.write()


# ---------- the board ----------
# The heart of the program. direct() decides what is up, draw() makes the pictures, and the rest answers the pages.
class Board:
    """What is on the wall, and why. One lock guards everything, because the web server and all services come in at once."""
    def __init__(self, cfg):
        self.cfg, self.lock = cfg, threading.RLock()
        self.misses = 0  # how many times in a row the Pixoo did not answer
        self.spotify, self.flights, self.pixoo = Spotify(cfg, self.lock), Flights(cfg), Pixoo(cfg)
        self.weather, self.lately, self.fun = Weather(cfg), [], None
        self.seen, self.seen_at, self.made, self.look = read_seen(), time.time(), None, 0  # what was on before, and the invented scene that is on now
        self.football, self.racing = Football(), Racing()
        self.tennis, self.finds, self.trash = Tennis(cfg), Finds(cfg), Trash(cfg)
        self.focus, self.skipped = None, False
        self.cricket, self.trains, self.phones = Cricket(cfg), Trains(cfg), Phones(cfg)
        self.game, self.line, self.grid = None, [], bytearray(PAINT * PAINT)  # the party game that is on, and those waiting
        self.storm, self.stormed, self.moved = [], 0, 0
        self.fresh, self.shown, self.shown_at = 0, 0, 0  # a busy game reaches the wall every few seconds, not on every tap
        self.recap, self.dirty, self.saved_at = -1, False, time.time()
        self.before, self.turn = "", 0  # the last scene that was not album art
        self.framed, self.framed_until = None, 0  # the photo somebody asked for by name, and until when
        self.inside, self.caper = [], "roof"  # guests in the house, newest last
        self.cache, self.cached_at, self.cache_key = None, 0, None
        self.kind, self.seed, self.until, self.extra = "clock", 0, 0, None
        self.started_at = time.time()
        self.bag, self.queue, self.pending, self.guests = [], [], [], []
        self.song, self.overhead_at, self.address = None, 0, ""
        self.dice = random.Random()
        self.up_until, self.woke, self.slept, self.step = 0, 0, 0, 0
        self.clock = time.time(), time.monotonic()

    # What could be shown at the moment.
    def ready(self):
        """The kinds of scenes that have something to show at the moment."""
        near = self.flights.near and time.time() - self.flights.near_at < 120
        flying = self.cfg["flight"] and self.flights.plane and time.time() - self.flights.seen < 900
        have = {"art": self.spotify.playing(), "match": bool(self.football.phase()), "f1": bool(self.racing.show), "tennis": bool(self.tennis.shows), "sky": near, "flight": flying, "message": bool(self.cfg["message"]),
                "photos": bool(photos()), "guests": bool(self.guests),
                "morning": self.cfg["mode"] == "morning",
                "scan": bool(self.address) and self.cfg["guests"], "dates": bool(dates_today()), "countdown": bool(self.counting()),
                "trash": bool(self.trash.due()), "package": bool(self.parcels()), "memory": bool(self.memories()), "cricket": bool(self.cricket.phase()), "note": bool(self.lately_noted()), "recap": recap_day(), "trains": self.train_time() and bool(self.trains.next())}
        asked = chosen(self.cfg)  # by hand: also when it is not in the usual mix
        return [k for k in SCENES if (k not in self.cfg["off"] or k in asked) and have.get(k, True)]

    def fill_bag(self):
        """One of everything, with a little more of what suits the moment."""
        ready = [k for k in self.ready() if k != "art"]
        evening = time.localtime().tm_hour >= 18 or time.localtime().tm_hour < 3
        extra = ("fun", "fun", "trippy", "game") if evening else ("fun", "fun", "facts")
        extra += ("match", "match") if self.football.phase() else ()
        extra += ("cricket",) if self.cricket.phase() in ("live", "over") else ()
        extra += ("f1", "f1") if self.racing.show else ()
        extra += ("tennis", "tennis") if self.tennis.shows else ()
        extra += ("countdown",) if any(left <= 7 for _, left in self.counting()) else ()
        extra += ("memory",) if any(exact for *_, exact in self.memories()) else ()
        extra += ("guests", "photos", "house")  # people like seeing themselves
        self.bag = ready + [k for k in extra if k in ready]
        self.dice.shuffle(self.bag)
        for n in range(1, len(self.bag)):  # never the same thing twice in a row
            if self.bag[n] == self.bag[n - 1]:
                for m in range(len(self.bag)):
                    if m not in (n, n - 1) and self.bag[m] != self.bag[n]:
                        self.bag[n], self.bag[m] = self.bag[m], self.bag[n]
                        break

    def start(self, kind, seconds=None, extra=None):
        """Put a kind of scene up, for a number of seconds. `extra` is what a guest sent or who scored."""
        self.kind, self.extra = kind, extra
        if kind != "art":
            self.before = kind
        self.seed += 1
        if kind == "recap":
            self.recap += 1
        if kind == "fun":
            self.start_fun()
        if kind == "house":
            dark = self.weather.now()["night"]
            self.caper = self.dice.choices(CAPERS, (4, 0 if dark else 3, 2 if dark else .4, 1, 2, 3))[0]
        self.started_at = time.time()
        # The rest that the Pixoo needs and the hourglass must not eat into the time a goal or a guest is up.
        self.until = time.time() + self.pixoo.delay() + (seconds or max(self.cfg["every"], self.pixoo.stay()))

    INVENTED = .6  # how many of the random scenes are made up on the spot

    def start_fun(self):
        """A random scene: an invented one, or one that was drawn by hand, in a new look where it has some."""
        self.look, self.made = self.dice.randrange(1 << 30), None
        if self.dice.random() < self.INVENTED:
            self.made = invent(self.dice, self.seen)
        else:
            self.lately = [f for name in self.seen.get("fun", []) for f in FUN if f.__name__ == name]
            self.fun = choose_fun(self.weather.now(), self.dice, self.lately, self.cfg["mode"] == "fun")
            self.seen["fun"] = [f.__name__ for f in self.lately if f != self.fun] + [self.fun.__name__]
        if time.time() - self.seen_at > 600:  # not every time, to spare the memory card
            self.seen_at = time.time()
            write_seen(self.seen)

    # The daily routine
    def wake_today(self, t):
        """The time to get up, in minutes: later at the weekend."""
        return minutes(self.cfg["wake_weekend" if t.tm_wday >= 5 else "wake"], 420)

    def morning(self):
        """True for half an hour from waking, by the clock or by the 'I'm up' button."""
        now, t = time.time(), time.localtime()
        if now - self.woke < 12 * 3600:  # already got up by hand today
            return now - self.woke < 1800
        return self.cfg["routine"] and 0 <= t.tm_hour * 60 + t.tm_min - self.wake_today(t) < 30

    def night(self):
        """True when the board should be dark. Music, guests and matches keep it up."""
        t, now = time.localtime(), time.time()
        at, up, bed = t.tm_hour * 60 + t.tm_min, self.wake_today(t), minutes(self.cfg["sleep"], 1410)
        if self.slept > self.woke:  # sent to bed by hand: dark until the next time to wake
            s = time.localtime(self.slept)
            ahead = (self.wake_today(s) - s.tm_hour * 60 - s.tm_min) * 60
            if ahead <= 0:
                ahead += 86400 + (self.wake_today(time.localtime(self.slept + 86400)) - self.wake_today(s)) * 60
            if now < self.slept + ahead:
                return now > self.up_until
        by_clock = at >= bed or at < up if bed > up else bed <= at < up
        if not self.cfg["routine"] or not by_clock:
            return False
        if (t.tm_mon, t.tm_mday) == (12, 31) and at >= 720 or (t.tm_mon, t.tm_mday) == (1, 1) and at < 30:
            return False  # nobody goes to bed before midnight on New Year's Eve
        return not (now < self.up_until or now - self.woke < 4 * 3600 or self.spotify.playing() or self.football.phase() == "live" or self.racing.live_race())

    def brightness(self):
        """Full by day, softer for the last hour and a half before bed."""
        t = time.localtime()
        left = (minutes(self.cfg["sleep"], 1410) - t.tm_hour * 60 - t.tm_min) % 1440
        return max(10, self.cfg["bright"] // 3) if self.kind == "goodnight" or (self.cfg["routine"] and left <= 90) else self.cfg["bright"]

    def mind_the_clock(self):
        """The Pi has no clock of its own: after a power cut it guesses, until the internet tells it the time.
        If it is put back, everything that was noted a moment ago would lie in the future, and be waited for."""
        now, steady = time.time(), time.monotonic()
        was, self.clock = self.clock, (now, steady)
        shift = now - was[0] - (steady - was[1])
        if shift > -60:
            return
        LOG.say("clock", f"put back by {-shift / 60:.0f} minutes")
        self.until = 0
        noted = lambda v: isinstance(v, float) and v > now  # what is not in the future can stay
        for part in (self, self.pixoo, self.spotify, self.weather, self.flights, self.football, self.tennis, self.cricket, self.racing, self.trains, self.trash, self.phones, self.finds):
            for k, v in list(vars(part).items()):
                if k in ("cfg", "clock"):
                    continue
                if noted(v):
                    setattr(part, k, v + shift)
                elif isinstance(v, dict):
                    v.update({a: b + shift for a, b in v.items() if noted(b)})
        self.pixoo.falls = [(at + shift if at > now else at, why) for at, why in self.pixoo.falls]
        self.weather.away = {}

    # ----- what goes up next
    # Every second the rules below are asked in order of importance. The first one that has something to say wins,
    # and if none has, the shuffled mix goes on.

    def direct(self):
        """Called every second: decide whether it is time for something else."""
        with self.lock:
            self.mind_the_clock()
            now, alert = time.time(), self.alert()
            timer = self.focus_now(now)
            if self.asleep(now, alert) or self.leaving_soon(now, alert) or self.working(now, timer) or self.with_guests(now) or self.asked_for(now) or self.as_chosen() or self.big_moment(now):
                return
            if not self.just_happened(now):
                self.next_in_mix(now, alert)

    def up(self, kind, seconds):
        """Keep a scene on the wall. True if it had to be started, because something else was up or its time had run out."""
        if self.kind == kind and time.time() <= self.until:
            return False
        self.start(kind, seconds)
        return True

    def allowed(self, kind):
        """True unless the host switched this kind of scene off."""
        return kind not in self.cfg["off"]

    def having_a_moment(self, now):
        """Is something from a guest, or a goal, still having its time?"""
        return self.extra is not None and now < self.until

    def focus_now(self, now):
        """Where the focus timer stands, or None. It ends by itself when it is done, or after two hours on pause."""
        if not self.focus:
            return None
        timer = focus_phase(self.focus, now)
        if not timer:
            self.queue.insert(0, ("focusdone", 20, self.focus["rounds"]))
        if not timer or self.focus["paused"] and now - self.focus["paused"] > 7200:
            self.focus = timer = None
        return timer

    def asleep(self, now, alert):
        """Dark, because somebody switched it off or because it is night."""
        if self.cfg["dark"]:  # switched off by hand: dark until somebody switches it on
            self.up("off", 86400)
            return True
        if self.dirty and now - self.saved_at > 900:  # little writes wear out the card, so save them up
            self.dirty, self.saved_at = False, now
            save(self.cfg)
        needed = alert and alert[1] <= TAKE_OVER or self.focus or self.kind == "focusdone" or any(q[0] == "focusdone" for q in self.queue)
        if not needed and self.night():
            if self.kind == "goodnight":
                if now > self.until:
                    self.start("off", 86400)
            elif self.kind != "off":
                if self.seed:
                    self.start("goodnight", 60)
                else:  # the wall was only just switched on, in the middle of the night
                    self.start("off", 86400)
            return True
        if self.kind in ("goodnight", "off"):
            self.until, self.step = 0, 0
        return False

    def leaving_soon(self, now, alert):
        """Nothing else until everybody is out of the door."""
        if alert and alert[1] <= TAKE_OVER:
            self.up("leave", 600)
            return True
        if self.kind == "leave":
            self.until = min(self.until, now + self.cfg["every"]) if alert else 0
        return False

    def working(self, now, timer):
        """The focus timer. Guests wait for the break."""
        if timer and (timer[0] == "focus" or not (self.queue or self.having_a_moment(now))):
            self.up("focus", 600)
            return True
        if self.kind == "focus" and not self.focus:
            self.until = 0
        return False

    def with_guests(self, now):
        """Party games, and whatever is waiting in line: guest messages, notes, goals."""
        self.deliver(now)
        self.play_on(now)
        if self.game and not self.queue and not self.having_a_moment(now):
            self.up("party", 600)
            return True
        if self.kind == "party" and not self.game:
            self.until = 0
        if self.queue and (now > self.until or self.extra is None):
            self.start(*self.queue.pop(0))
            return True
        return self.having_a_moment(now)

    def asked_for(self, now):
        """A photo that somebody asked for by name. Goals and guests may come in between, and then it is back."""
        if self.framed and now < self.framed_until and os.path.exists(os.path.join(MEDIA, self.framed)):
            self.up("picture", self.framed_until - now)
            return True
        self.framed = None
        if self.kind == "picture":
            self.until = 0
        return False

    def as_chosen(self):
        """The host picked one kind of scene."""
        mode = self.cfg["mode"]
        if mode == "auto":
            return False
        if mode in MIXES:
            return self.take_turns(mode)
        if self.up(mode, None if mode in VARIED else 300):
            self.step += 1
        return True

    def take_turns(self, mix):
        """The scenes of one category, one after the other. If none has anything to show, say so and go back to the usual mix."""
        ready = self.ready()
        kinds = [k for k in MIXES[mix] if (wifi_text(self.cfg) if k == "wifi" else k in ready)]
        if time.time() <= self.until and self.kind in (*MIXES[mix], "empty"):
            return True
        if kinds:
            self.step += 1
            others = [k for k in kinds if k != self.kind] or kinds
            # A code needs time to be scanned. A scene that is alone and always the same has no reason to start again.
            self.start(others[self.step % len(others)], 60 if mix == "mix-guests" else 300 if len(kinds) == 1 and kinds[0] not in VARIED else None)
        elif self.kind != "empty":
            self.start("empty", 15)
        else:
            self.cfg["mode"], self.until = "auto", 0
            save(self.cfg)
            return False
        return True

    def big_moment(self, now):
        """New Year, a live match or race, and the morning have the wall to themselves."""
        eve = new_year()
        if eve is not None:
            self.up("midnight" if eve else "newyear", 600)
            return True
        if self.kind in ("midnight", "newyear"):
            self.until = 0
        if self.football.phase() == "live" and self.allowed("match"):  # the score stays up for the whole game
            self.up("match", 600)
            return True
        if self.racing.live_race() and self.allowed("f1"):
            self.up("f1", 600)
            return True
        if self.morning() and self.allowed("morning"):
            if self.up("morning", 40):
                self.step += 1
            return True
        return False

    def just_happened(self, now):
        """A new song, or a plane right overhead."""
        song = self.playing_now()
        if song and song != self.song and self.allowed("art"):
            self.song = song
            self.tally("artists", plain(self.spotify.track["artist"]))
            self.start("art", max(30, self.cfg["every"], self.pixoo.stay()))
            return True
        self.song = song
        near = self.flights.near[0] if self.flights.near and now - self.flights.near_at < 60 else None
        if near and near["d"] < 6 and now - self.overhead_at > 900 and self.allowed("sky"):
            self.overhead_at = now
            self.tally("planes")
            self.start("sky")
            return True
        return False

    def playing_now(self):
        """What tells one song from the next, or None when it is quiet."""
        return (self.spotify.track["title"], self.spotify.cover_url) if self.spotify.playing() else None

    def next_in_mix(self, now, alert):
        """The album cover, what matters today and the shuffled bag take turns."""
        if now <= self.until and (self.kind != "art" or self.song):
            return
        skipped, self.skipped = self.skipped, False  # Skip always brings something new, not the cover again
        if self.song and self.kind != "art" and self.allowed("art") and not skipped:
            return self.start("art")
        urgent = self.urgent(alert)
        if urgent and self.before not in urgent:  # every other time
            self.turn += 1
            return self.start(urgent[self.turn % len(urgent)])
        ready = self.ready()
        self.bag = [k for k in self.bag if k in ready]
        if not self.bag:
            self.fill_bag()
        fresh = next((n for n, k in enumerate(self.bag) if k not in (self.kind, self.before)), 0)
        self.start(self.bag.pop(fresh) if self.bag else "clock")

    def urgent(self, alert):
        """What matters today: a special day, bins, a package at the door, a big match."""
        matters = {"leave": alert, "trains": alert and self.trains.next(), "dates": dates_today(), "trash": self.trash.due(),
                  "package": any(left is None for _, left in self.parcels()), "tennis": self.tennis.big(),
                  "cricket": self.cricket.phase() == "live", "recap": recap_day() and self.seed % 3 == 0}
        return [k for k, on in matters.items() if on and self.allowed(k)]

    def view(self):
        """The kind of scene that is up."""
        return self.kind

    # What each kind of scene depends on, apart from being started anew. Kinds that are not here never change by themselves.
    WATCH = {
        "art": lambda b: (b.spotify.cover_url, (b.spotify.track or {}).get("title", ""), b.spotify.playing()),
        "flight": lambda b: (b.cfg["flight"], bool(b.flights.plane), bool(b.flights.route)),
        "clock": lambda b: (time.strftime("%H:%M"),),
        "midnight": lambda b: (time.strftime("%H:%M"),),
        "leave": lambda b: ((b.alert() or (0, 0))[1],),
        "focus": lambda b: (str((focus_phase(b.focus, time.time()) or ())[:3]), b.focus["paused"]) if b.focus else (),
        "party": lambda b: (b.settled(), int(time.time() // TURN_PAGE) if (b.game or {}).get("kind") == "truths" else 0),
        "storm": lambda b: (b.settled(), int(time.time() // TURN_PAGE) if (b.game or {}).get("kind") == "truths" else 0),
        "cricket": lambda b: (str(b.cricket.match and [c["score"] for c in b.cricket.match["sides"]]), b.cricket.phase()),
        "trains": lambda b: (str([(t["at"], int((t["at"] - time.time()) // 60)) for t in b.trains.next()]),),
        "countdown": lambda b: (str(b.counting()),),
        "trash": lambda b: (str(b.trash.due()),),
        "package": lambda b: (str(b.parcels()),),
        "cities": lambda b: tuple((c["time24"], c["temp"], c["sky"]) for c in b.weather.cities()),
        "message": lambda b: (b.cfg["message"],),
        "picture": lambda b: (b.framed,),
        "house": lambda b: (b.spotify.cover_url, b.spotify.playing(), len(b.home()), str(b.phones.out()), b.birthday()),
        "match": lambda b: b.score_line(),
        "f1": lambda b: (b.racing.show and b.racing.show["state"],),
    }

    def scene(self):
        """What the current loop depends on: a change here means a new picture at once."""
        watch = self.WATCH.get(self.kind)
        return (self.kind, self.seed, *(watch(self) if watch else ()))

    # ----- drawing: one line or one small function for each kind of scene. Nothing to draw means the clock.

    def draw(self):
        """The loop for the current scene."""
        make = self.DRAW.get(self.kind)
        return make and make(self) or scene_clock(self.cfg["clock24"])

    def pick(self, items):
        """One of many. It goes through them in big steps, and starts somewhere else after every forty scenes."""
        stride = next(n for n in (7, 11, 13, 17) if len(items) % n)  # with steps of 7 through 14 things, only two would ever be up
        return items[(self.seed * stride + self.dice_offset(self.kind)) % len(items)]

    def in_turn(self, items):
        """One of many, the next each time."""
        return items[self.seed % len(items)]

    def draw_dates(self):
        """Today's, or all of them in turn when the host asks on another day."""
        return self.in_turn(dates_today() or [scene for *_, scene in DATES] + [scene for _, scene in FESTIVE])()

    def draw_countdown(self):
        """The countdowns take turns."""
        waiting = self.counting()
        return scene_countdown(*self.in_turn(waiting)) if waiting else scene_message("Add a countdown")

    def draw_leave(self):
        """How long until somebody has to go."""
        alert = self.alert()
        return alert and scene_leave(alert[0]["name"], alert[1], self.weather.now())

    def draw_focus(self):
        """The focus timer, while it runs."""
        phase = focus_phase(self.focus, time.time()) if self.focus else None
        return phase and scene_focus(self.focus["name"], phase, self.focus["rounds"], self.focus["paused"])

    def draw_party(self):
        """The game that is on: a drawing, two truths and a lie, or a poll."""
        g = self.game
        if not g:
            return None
        if g["kind"] == "draw":
            return scene_drawing(self.grid)
        if g["kind"] == "truths":
            return scene_truths(g["name"], g["options"], self.counts(), g["lie"], g["done"])
        return scene_poll(g["question"], g["options"], self.counts(), g["done"])

    def draw_note(self):
        """The note that just arrived, or an earlier one, newest first."""
        lately = self.lately_noted()[::-1]
        n = self.extra or (self.in_turn(lately) if lately else None)
        return scene_note(n["text"], n["name"]) if n else scene_message("Leave a love note on the host page")

    def draw_hostcode(self):
        """The QR code of the host page. The page still asks for the PIN."""
        return self.address and scene_scan(self.address[:-1], True)

    def draw_wifi(self):
        """The QR code that joins the Wi-Fi."""
        text = wifi_text(self.cfg)
        return text and scene_wifi(text)

    def draw_trains(self):
        """The next trains, or why there are none."""
        coming = self.trains.next()
        return scene_trains(self.cfg["station"], coming) if coming else scene_message("No trains right now" if self.cfg["transit_key"] else "Add a 511 key for trains")

    def draw_cricket(self):
        """The cricket match that matters most."""
        phase = self.cricket.phase()
        return scene_cricket(self.cricket.match, phase) if phase else scene_message("No cricket today")

    def draw_memory(self):
        """A photo from this week in another year."""
        found = self.memories()
        if not found:
            return scene_message("No photos from this week yet")
        name, taken, _ = self.in_turn(found)
        return scene_memory(load_photo(name), taken)

    def draw_trash(self):
        """The bins that are due. If none are, the next ones as they will look."""
        return scene_trash(*(self.trash.due() or ("tonight", (self.trash.next() or (0, 0, list(BINS)))[2])))

    def draw_package(self):
        """The packages take turns."""
        parcels = self.parcels()
        return scene_package(*self.in_turn(parcels)) if parcels else scene_message("No packages today")

    def draw_morning(self):
        """What to know before going out takes turns with the sunrise, the forecast and the morning animations."""
        step, alert, due = self.step, self.alert(), self.trash.due()
        # Being on time comes up every other turn, the bins every fourth.
        if alert and step % 2 == 0:
            return scene_leave(alert[0]["name"], alert[1], self.weather.now())
        if due and step % 4 == 2 and self.allowed("trash"):
            return scene_trash(*due)
        coming = self.trains.next() if self.train_time() and self.allowed("trains") else ()
        if coming and step % 4 == 3:
            return scene_trains(self.cfg["station"], coming)
        waiting = self.counting()
        if step == 4 and waiting and waiting[0][1] <= SOON and self.allowed("countdown"):
            return scene_countdown(*waiting[0])
        special = dates_today()
        if special and step % 3 == 2 and self.allowed("dates"):
            return special[0]()
        # Everything else goes through MORNING in order.
        part, w = MORNING[(step - 1) % len(MORNING)], self.weather.now()
        if part == "sunrise":
            return scene_sunrise(self.birthday())
        if part == "forecast":
            return scene_forecast(w) if w["known"] else fun_window_cat(w)
        return part(w)

    def draw_match(self):
        """The football match, whichever part of it this is."""
        m = self.football.match
        return m and scene_match(m, self.football.phase() or "today")

    def draw_tennis(self):
        """The big match, or a few that take turns."""
        shows = self.tennis.shows
        return shows and scene_tennis_score(shows[0] if self.tennis.big() else self.in_turn(shows))

    def draw_house(self):
        """Who is home, who is visiting, and what is playing."""
        music = self.spotify.playing()
        # the lights in the house take the colour of the cover
        cover = self.spotify.cover or Image.new("RGB", (8, 8), CORAL)
        names = [g["name"] for g in self.home() if g["name"] != self.extra]
        out = self.phones.out()
        # `out` are the phones that are not on the Wi-Fi
        family = [n for n in self.cfg["family"] if n not in out] if self.cfg["family"] else None
        return scene_house(self.weather.now(), family, names, accent_of(cover) if music else None,
                           self.spotify.track["title"] if music else "", self.extra, self.birthday(), self.caper)

    def draw_sky(self):
        """The nearest plane first, then the next ones."""
        return scene_sky(self.flights, self.weather.now(), int((time.time() - self.started_at) // (self.pixoo.stay() or 15)))

    def draw_facts(self):
        """Facts, questions, worst case scenarios, and the family's own facts twice as often."""
        one = self.pick([(art,) for art in WORST] + [(f, False, False) for f in FACTS] + [(q, True, False) for q in QUESTIONS]
                                     + [(f, False, True) for f in self.cfg["house_facts"]] * 2)
        return scene_worst(*one) if len(one) == 1 else scene_fact(*one, self.seed)

    def draw_photos(self):
        """A picture from the camera roll."""
        names = photos()
        return names and scene_picture(load_photo(self.pick(names)))

    def draw_guest(self):
        """What a guest sent: the one that just came in, or an earlier one."""
        g = self.extra if self.kind == "guest" else self.guests and self.pick(self.guests)
        if not g:
            return None
        return scene_message(g["text"], g["name"], self.seed) if g["text"] else scene_picture([Image.frombytes("RGB", (PHOTO, PHOTO), g["image"])], g["name"])

    DRAW = {
        "off": lambda b: [blank()[0]],
        "art": lambda b: scene_art(b.spotify),
        "midnight": lambda b: scene_new_year(new_year() or 0),
        "newyear": lambda b: scene_new_year(new_year() or 0),
        "goodnight": lambda b: scene_goodnight(),
        "storm": lambda b: scene_storm([name for _, name in b.storm]),
        "spin": lambda b: scene_spin(*b.extra[:2]),
        "picked": lambda b: scene_picked(*b.extra),
        "recap": lambda b: b.recap_scene(),
        "focusdone": lambda b: scene_focus_done(b.extra),
        "flight": lambda b: scene_flight(b.flights),
        "f1": lambda b: b.racing.show and scene_f1_live(b.racing.show),
        "moment": lambda b: scene_moment(*b.extra),
        "goal": lambda b: scene_goal(b.extra),
        "message": lambda b: scene_message(b.cfg["message"] or "Hello!", seed=b.seed),
        "fun": lambda b: scene_made(b.made, b.weather.now()) if b.made else (b.fun or fun_window_cat)({**b.weather.now(), "look": b.look}),
        "cities": lambda b: scene_cities(b.weather.cities(), b.cfg["clock24"]),
        "trippy": lambda b: scene_trippy(b.pick(range(20))),
        "game": lambda b: scene_game(b.cfg["scores"]),
        "best": lambda b: scene_best(*b.extra),
        "scan": lambda b: b.address and scene_scan(b.address),
        "dates": draw_dates, "countdown": draw_countdown, "leave": draw_leave, "focus": draw_focus, "party": draw_party,
        "note": draw_note, "hostcode": draw_hostcode, "wifi": draw_wifi, "trains": draw_trains, "cricket": draw_cricket,
        "memory": draw_memory, "trash": draw_trash, "package": draw_package, "morning": draw_morning, "match": draw_match,
        "tennis": draw_tennis, "house": draw_house, "sky": draw_sky, "facts": draw_facts, "photos": draw_photos,
        "guest": draw_guest, "guests": draw_guest,
        "empty": lambda b: scene_message(EMPTY.get(b.cfg["mode"], "Nothing to show")),
        "picture": lambda b: b.framed and scene_picture(load_photo(b.framed)),
    }

    def score_line(self):
        """Everything about a match that deserves a new picture when it changes."""
        m = self.football.match
        return (m["home"]["score"], m["away"]["score"], m["state"], m["clock"] == "HT", m.get("period"), len(m.get("every", ())), str(m.get("reds")), str(m.get("pens")), len(m.get("kicks", ()))) if m else ()

    def home(self):
        """Guests who have arrived. They slip out after ten hours."""
        return [g for g in self.inside if time.time() - g["at"] < 36000]

    def mine(self, new, ip):
        """The person holding this phone adds it, or takes it off again."""
        name = new.get("name")
        with self.lock:
            if name not in self.cfg["family"]:
                raise ValueError("Save the names of who lives here first.")
            if new.get("on") is True:
                self.phones.add(name, ip)
            else:
                self.cfg["phones"] = {n: p for n, p in self.cfg["phones"].items() if n != name}
            save(self.cfg)

    def phone_loop(self):
        """Notice who comes home and who leaves."""
        while True:
            try:
                back, moved = self.phones.poll()
                with self.lock:
                    if moved:
                        save(self.cfg)
                    if "house" not in self.cfg["off"] and self.kind not in ("off", "goodnight"):
                        self.queue += [("house", 20, n) for n in back]
            except Exception as e:
                LOG.say("who is home", type(e).__name__)
            time.sleep(60)

    def birthday(self):
        """The name of whoever has a birthday today. Entries look like 'Ana 3/14'."""
        now = time.localtime()
        for entry in self.cfg["birthdays"]:
            m = re.fullmatch(r"(.+?)\s+(\d{1,2})/(\d{1,2})", entry.strip())
            if m and (int(m[2]), int(m[3])) == (now.tm_mon, now.tm_mday):
                return m[1]
        return ""

    # Party games
    def new_game(self, game):
        """Start a party game."""
        self.game = {"id": secrets.token_hex(4), "name": "", "votes": {}, "done": 0, "at": time.time(), **game}
        self.moved = time.time()
        self.fresh += 1
        self.tally("games")

    def counts(self):
        """The votes for each answer."""
        votes = list(self.game["votes"].values())
        return [votes.count(n) for n in range(len(self.game["options"]))]

    def settled(self):
        """Changes at most every five seconds while guests are tapping away."""
        now = time.time()
        if self.fresh != self.shown and now - self.shown_at >= 5:
            self.shown, self.shown_at = self.fresh, now
        return self.shown

    def play_on(self, now):
        """Close games that have run their course and start the next one in line."""
        g = self.game
        if g and g["kind"] != "draw" and not g["done"] and now - g["at"] > 180:
            self.finish()
        elif g and (g["done"] and now - g["done"] > 25 or g["kind"] == "draw" and now - self.moved > 1800):
            self.game = None
        if not self.game and self.line:
            self.new_game(self.line.pop(0))

    def finish(self):
        """End the game and show the result."""
        self.game["done"] = time.time()
        self.fresh += 1
        self.shown_at = 0

    def host_game(self, new):
        """The host starts, ends or tidies up a party game."""
        with self.lock:
            do, g = new.get("do"), self.game
            if do == "poll":
                question = str(new.get("question") or "")[:45].strip()
                options = [str(o)[:20].strip() for o in new["options"] if plain(str(o))][:4] if isinstance(new.get("options"), list) else []
                if not plain(question) or len(options) < 2:
                    raise ValueError("Write a question and at least two answers.")
                self.new_game({"kind": "poll", "question": question, "options": options})
            elif do == "draw":
                self.new_game({"kind": "draw", "question": "", "options": []})
            elif do == "end" and g:
                # a poll shows its result first, and goes away the second time
                if g["kind"] == "draw" or g["done"]:
                    self.game = None
                else:
                    self.finish()
            elif do == "clear":
                self.grid = bytearray(PAINT * PAINT)
                self.fresh += 1
            elif do == "keep":
                if not any(self.grid):
                    raise ValueError("The drawing is still empty.")
                out = io.BytesIO()
                drawing(self.grid).resize((192, 192), Image.NEAREST).save(out, "PNG")
                add_photo(out.getvalue())
                return "Saved to the camera roll."
            # a new game stops the focus timer, and has the wall for up to an hour
            if do in ("poll", "draw"):
                self.focus, self.up_until = None, time.time() + 3600
                self.until, self.extra = 0, None
        self.direct()
        return ""

    def play(self, new, who):
        """A guest votes, draws or throws an emoji. Returns a line to show them."""
        with self.lock:
            now, g, do = time.time(), self.game, new.get("do")
            if not self.cfg["guests"]:
                raise ValueError("Guest requests are switched off right now.")
            if do == "vote":
                # The number of the game makes sure that a late vote does not count for the next question.
                if not g or g["id"] != new.get("id") or g["done"] or g["kind"] == "draw":
                    raise ValueError("That one just finished.")
                if type(new.get("pick")) is not int or not 0 <= new["pick"] < len(g["options"]):
                    raise ValueError("Pick one of the answers.")
                # One vote for each phone, and room for 200 of them.
                if len(g["votes"]) < 200 or who in g["votes"]:
                    g["votes"][who] = new["pick"]
                self.up_until = now + 3600
                self.fresh += 1
                return "Got it! Watch the wall."
            if do == "paint":
                cells = new.get("cells")
                if not g or g["kind"] != "draw":
                    raise ValueError("The drawing board is closed.")
                if not isinstance(cells, list) or len(cells) > 400:
                    raise ValueError("Slow down a little.")
                # points that make no sense are skipped
                for cell in cells:
                    if isinstance(cell, list) and len(cell) == 3 and all(type(v) is int for v in cell) and 0 <= cell[0] < PAINT and 0 <= cell[1] < PAINT and 0 <= cell[2] < len(PAINTS):
                        self.grid[cell[1] * PAINT + cell[0]] = cell[2]
                self.moved, self.up_until = now, now + 3600
                self.fresh += 1
                return ""
            if do == "emoji":
                if new.get("emoji") not in MOJI:
                    raise ValueError("Pick an emoji.")
                if g or self.focus or self.night():
                    raise ValueError("The wall is busy right now. Try again in a bit.")
                # everybody's emoji from the last minute rain down together
                self.storm = [q for q in self.storm if now - q[0] < 60][-15:] + [(now, new["emoji"])]
                self.fresh += 1
                # one storm at a time, with a pause in between
                if self.kind != "storm" and not any(q[0] == "storm" for q in self.queue) and now - self.stormed > 25:
                    self.stormed = now
                    self.queue.append(("storm", 15, True))
                return "Incoming!"
            raise ValueError("Bad request")

    def playing(self, who=None):
        """What a guest's phone may know. The lie stays secret until the end."""
        with self.lock:
            g = self.game
            if not g:
                return None
            out = {"id": g["id"], "kind": g["kind"], "name": g["name"], "question": g["question"], "options": g["options"], "done": bool(g["done"])}
            if g["kind"] == "draw":
                out["grid"] = "".join("%x" % c for c in self.grid)
            else:
                out["mine"] = g["votes"].get(who)
                out["total"] = len(g["votes"])
                if who is None or g["done"]:
                    out["counts"] = self.counts()
                if g["done"] and g["kind"] == "truths":
                    out["lie"] = g["lie"]
            return out

    def spin(self, new):
        """Spin one of the wheels."""
        found = next((w for w in map(read_wheel, self.cfg["wheels"]) if w and w[0] == new.get("name")), None)
        if not found:
            raise ValueError("That wheel needs a name and at least two choices.")
        with self.lock:
            if self.kind == "spin" or any(q[0] == "spin" for q in self.queue):
                raise ValueError("It is already spinning!")
            pick = random.SystemRandom().randrange(len(found[1]))
            self.queue[:0] = [("spin", 8, found), ("picked", 25, (*found, pick))]
            self.up_until = max(self.up_until, time.time() + 600)
        self.direct()
        return "It will spin when you take a break." if self.focus else "Look at the wall!"

    def train_time(self):
        """Trains matter on weekday mornings, when it is nearly time to leave, or when the host asks."""
        t = time.localtime()
        return bool(self.cfg["transit_key"]) and ("trains" in chosen(self.cfg) or t.tm_wday < 5 and 6 <= t.tm_hour < 10 or bool(self.alert()))

    def show_wifi(self):
        """Show the code for the guest Wi-Fi."""
        if not wifi_text(self.cfg):
            raise ValueError("Add your Wi-Fi by running setup on the Pi.")
        self.change({"wifi": True})
        return "It will show in your next break." if self.focus and self.kind != "wifi" else "It is on the wall for a minute."

    def restore(self, f):
        """Settings from a backup replace the ones here; pictures are added to the ones here."""
        z, settings = read_backup(f)
        with self.lock:
            # Try the new settings on everything that reads them. If anything fails, the old ones come back.
            before = copy.deepcopy(self.cfg)
            try:
                self.cfg.update(settings)
                if self.cfg["mode"] not in ("auto", *SCENES, *MIXES):
                    self.cfg["mode"] = "auto"
                self.bag, self.game = [], None
                self.status(), self.ready(), self.recap_scene(), self.night(), self.birthday()
                for note in self.cfg["notes"]:
                    scene_note(note["text"], note["name"]) and note["at"] + note["shown"]
            except Exception:
                self.cfg.clear()
                self.cfg.update(before)
                raise ValueError("That backup is damaged, so nothing was changed.")
            save(self.cfg)
            self.until, self.dirty = 0, False
        with PICTURES:
            added, skipped = restore_photos(z)
        return f"Welcome back! Your settings are in, and {added} picture{'s' * (added != 1)} came back." + (f" {skipped} could not be added." if skipped else "")

    # Love notes
    def lately_noted(self):
        """Notes from the last twelve hours."""
        return [n for n in self.cfg["notes"] if n["shown"] and time.time() - n["shown"] < 43200]

    def deliver(self, now):
        """Put the notes in line whose time has come."""
        due = [n for n in self.cfg["notes"] if not n["shown"] and n["at"] <= now]
        for n in due:
            n["shown"] = now
            self.queue.append(("note", 45, n))
        if due:
            save(self.cfg)

    def note(self, new):
        """Add a love note, for now or for later, or take one back."""
        with self.lock:
            now, notes = time.time(), self.cfg["notes"]
            # Take one back, also if it is waiting in line or up right now.
            if "id" in new:
                self.cfg["notes"] = [n for n in notes if n["id"] != new["id"]]
                self.queue = [q for q in self.queue if not (q[0] == "note" and q[2]["id"] == new["id"])]
                if self.kind == "note":
                    self.until, self.extra = 0, None
            else:
                text, at = str(new.get("text") or "")[:60].strip(), now
                if not plain(text):
                    raise ValueError("Write something first.")
                # with a day and a time it waits, and without them it goes up now
                if new.get("day") or new.get("time"):
                    try:
                        at = time.mktime(time.strptime(f"{new.get('day')} {new.get('time')}", "%Y-%m-%d %H:%M"))
                    except (ValueError, OverflowError):
                        raise ValueError("Pick both a day and a time, or neither.")
                    if at < now - 60:
                        raise ValueError("That time has already passed.")
                # a note that was shown stays for twelve hours
                keep = [n for n in notes if not n["shown"] or now - n["shown"] < 43200]
                if len(keep) >= 30:
                    raise ValueError("That is a lot of love. Remove one first.")
                self.cfg["notes"] = keep + [{"id": secrets.token_hex(4), "text": text, "name": str(new.get("name") or "")[:10].strip(), "at": at, "shown": 0}]
            save(self.cfg)
        self.direct()

    # The year so far
    def tally(self, what, value=None):
        """Keep count of things for the end of the year."""
        now = today().year
        years = self.cfg["years"]
        year = years.setdefault(str(now), {"guests": {}, "artists": {}, "planes": 0, "games": 0, "best": 0})
        for old in [y for y in years if int(y) < now - 1]:
            del years[old]
        if what == "best":
            year["best"] = max(year["best"], value)
        elif what in ("guests", "artists"):
            if value and (value in year[what] or len(year[what]) < 400):
                year[what][value] = year[what].get(value, 0) + 1
        else:
            year[what] += 1
        self.dirty = True

    def recap_scene(self):
        """One card, or one photo, from the past year."""
        now = today()
        y = now.year - 1 if (now.month, now.day) == (1, 1) else now.year
        got = self.cfg["years"].get(str(y)) or {}
        top = lambda k: max(got[k].items(), key=lambda kv: kv[1]) if got.get(k) else None
        pics = [n for n in photos() if (self.cfg["taken"].get(n) or time.strftime("%Y", time.localtime(int(n.split("-")[0]))))[:4] == str(y)]
        plural = lambda n, word: f"{n} {word}{'S' * (n != 1)}"
        cards = [("OUR YEAR", str(y), "WHAT A YEAR!")]
        if top("guests"):
            cards.append(("TOP GUEST", top("guests")[0], plural(top("guests")[1], "THING") + " SENT"))
        if top("artists"):
            cards.append(("TOP ARTIST", top("artists")[0], plural(top("artists")[1], "SONG")))
        if got.get("best"):
            cards.append(("HIGH SCORE", str(got["best"]), "MINI GAME"))
        if got.get("planes"):
            cards.append(("PLANES OVERHEAD", str(got["planes"]), "AND COUNTING"))
        if got.get("games"):
            cards.append(("PARTY GAMES", str(got["games"]), "GOOD TIMES"))
        if pics:
            cards.append(("NEW PHOTOS", str(len(pics)), "CHEESE!"))
        n = max(0, self.recap)
        if pics and n % 2:  # a number, a photo, a number, a photo
            return scene_picture(load_photo(pics[(n // 2 * 7 + y) % len(pics)]), f"OUR {y}")
        return scene_recap(y, cards[(n // 2 if pics else n) % len(cards)])

    def alert(self):
        """What to leave the house for, as (trip, minutes left, day), or None."""
        return next_leave(self.cfg["leaving"])

    def leave(self, new):
        """Add something to be on time for, say everyone is on their way, or remove it."""
        with self.lock:
            c = self.cfg
            # Something on the list: everybody has left, or it can go.
            if "id" in new:
                found = next((p for p in c["leaving"] if p["id"] == new["id"]), None)
                if not found:
                    raise ValueError("That one is not on the list any more.")
                if new.get("gone") is True:
                    alert = next_leave([found])
                    if alert:
                        found["gone"] = alert[2].isoformat()
                else:
                    c["leaving"].remove(found)
            else:
                # Something new. All of it is checked, because a page can send anything.
                try:
                    day = datetime.date.fromisoformat(str(new.get("day")))
                except ValueError:
                    raise ValueError("Pick a day.")
                at, travel, repeat = minutes(new.get("time"), None), new.get("travel"), new.get("repeat")
                if at is None:
                    raise ValueError("Pick the time you need to be there.")
                if type(travel) is not int or not 0 <= travel <= 600:
                    raise ValueError("Travel time should be 0 to 600 minutes.")
                if repeat not in ("once", "weekdays", "weekly"):
                    raise ValueError("Pick how often.")
                if repeat == "once" and datetime.datetime.combine(day, datetime.time(at // 60, at % 60)) < local_now():
                    raise ValueError("That time has already passed.")
                # old ones make room
                old = (today() - datetime.timedelta(1)).isoformat()
                keep = [p for p in c["leaving"] if p["repeat"] != "once" or p["day"] >= old]
                if len(keep) >= 20:
                    raise ValueError("The list is full. Remove one first.")
                c["leaving"] = keep + [{"id": secrets.token_hex(4), "name": str(new.get("name") or "")[:30].strip() or "Time to go", "day": day.isoformat(),
                                        "time": f"{at // 60:02d}:{at % 60:02d}", "travel": travel, "repeat": repeat, "gone": ""}]
            save(c)

    def timer(self, new):
        """Start, pause, resume or stop the focus timer."""
        with self.lock:
            now = time.time()
            if new.get("do") == "start":
                sizes = [new.get(k) for k in ("work", "rest", "rounds")]
                if any(type(n) is not int for n in sizes) or not (1 <= sizes[0] <= 180 and 1 <= sizes[1] <= 60 and 1 <= sizes[2] <= 8):
                    raise ValueError("Pick the minutes and rounds.")
                self.focus = {"name": str(new.get("name") or "")[:30], "work": sizes[0], "rest": sizes[1], "rounds": sizes[2], "start": now, "paused": 0}
            elif self.focus and new.get("do") == "pause" and not self.focus["paused"]:
                self.focus["paused"] = now
            elif self.focus and new.get("do") == "resume" and self.focus["paused"]:
                self.focus["start"] += now - self.focus["paused"]
                self.focus["paused"] = 0
            elif new.get("do") == "stop":
                self.focus = None
            if self.focus:
                self.game = None
        self.direct()

    def timing(self):
        """What the host page shows about the focus timer."""
        phase = focus_phase(self.focus, time.time()) if self.focus else None
        return phase and {"phase": phase[0], "left": phase[1], "round": phase[2], "rounds": self.focus["rounds"], "paused": bool(self.focus["paused"])}

    def date_photo(self, name, day):
        """Remember when a picture was taken. An empty day forgets it."""
        with self.lock:
            try:
                taken = datetime.date.fromisoformat(str(day)) if day else None
            except ValueError:
                raise ValueError("That is not a date.")
            if name in photos():
                here = set(photos())
                self.cfg["taken"] = {n: t for n, t in self.cfg["taken"].items() if n in here and n != name}
                if taken and 1900 < taken.year and taken <= today():
                    self.cfg["taken"][name] = taken.isoformat()
                save(self.cfg)

    def name_photo(self, name, label):
        """Give a picture a name to ask for it by. An empty name takes it away."""
        label = " ".join("".join(c for c in str(label or "") if c.isprintable()).split())
        with self.lock:
            here = set(photos())
            if name not in here:
                return
            called = {n: t for n, t in self.cfg["called"].items() if n in here and n != name}
            if label:
                if len(label.encode()) > 32:  # Google Home takes no more
                    raise ValueError("That name is too long. Use 32 letters at most.")
                if label.lower() == "party wall" or label.lower().startswith("wall "):
                    raise ValueError("The wall's own switches start like that. Pick another name.")
                if label.lower() in (t.lower() for t in called.values()):
                    raise ValueError("Another photo has that name already.")
                if len(called) >= NAMED:
                    raise ValueError(f"{NAMED} photos can have a name. Clear one first.")
                called[name] = label
            self.cfg["called"] = called
            save(self.cfg)

    def memories(self):
        """Photos taken on this day in other years, or failing that within three days of it: (name, date, exact)."""
        now, near = today(), []
        here = set(photos()) if self.cfg["taken"] else ()
        for name, iso in self.cfg["taken"].items():
            taken = datetime.date.fromisoformat(iso)
            if name not in here or (now - taken).days < 300:
                continue
            away = min(abs((now - datetime.date(y, taken.month, min(taken.day, calendar.monthrange(y, taken.month)[1]))).days) for y in (now.year - 1, now.year, now.year + 1))
            if away <= 3:
                near.append((name, taken, (taken.month, taken.day) == (now.month, now.day)))
        return [m for m in near if m[2]] or near

    def parcels(self):
        """Packages worth showing, as (name, days left). None means it is at the door."""
        out = []
        for p in self.cfg["packages"]:
            left = (datetime.date.fromisoformat(p["day"]) - today()).days
            if p["here"] or -3 <= left <= 1:
                out.append((p["name"], None if p["here"] else left))
        return sorted(out, key=lambda c: (c[1] is not None, c[1] or 0))

    def package(self, new):
        """Add a package, say it has come, or take it off the list."""
        with self.lock:
            c = self.cfg
            # A package on the list: it has come, or it can go.
            if "id" in new:
                found = next((p for p in c["packages"] if p["id"] == new["id"]), None)
                if not found:
                    raise ValueError("That package is not on the list any more.")
                if new.get("here") is True:
                    found["here"] = True
                    self.queue = [q for q in self.queue if q[0] != "package"] + [("package", 20)]
                else:
                    c["packages"].remove(found)
            else:
                try:
                    day = datetime.date.fromisoformat(str(new.get("day")))
                except ValueError:
                    raise ValueError("Pick the day it should arrive.")
                if not -3 <= (day - today()).days <= 366:
                    raise ValueError("Pick a day from today on.")
                # one that nobody ticked off disappears after two weeks
                keep = [p for p in c["packages"] if p["here"] or (today() - datetime.date.fromisoformat(p["day"])).days < 14]
                if len(keep) >= 12:
                    raise ValueError("That is a lot of packages. Remove one first.")
                name = str(new.get("name") or "")[:30].strip()
                c["packages"] = keep + [{"id": secrets.token_hex(4), "name": name if plain(name) else "A package", "day": day.isoformat(), "here": False}]
            save(c)

    def counting(self):
        """What there is to look forward to, soonest first, as (name, days left)."""
        mine = [c for c in map(read_countdown, self.cfg["countdowns"]) if c and c[1] >= 0]
        soon = [(f"{c[0]}'s birthday", c[1]) for c in map(read_countdown, self.cfg["birthdays"]) if c]
        taken = {left for _, left in mine + soon}
        soon += [(name, left) for month, day, name in YEARLY for left in [days_until(month, day)] if left not in taken]
        now = today()
        for y in (now.year, now.year + 1):
            soon += [(FESTIVE[n][0], (datetime.date(y, *FESTIVALS[y][n]) - now).days) for n in (0, 5) if y in FESTIVALS]
        return sorted(mine + [c for c in soon if 0 < c[1] <= SOON], key=lambda c: c[1])

    def dice_offset(self, kind):
        """Where to start in a list. It stays the same for forty scenes, so that nothing repeats too soon."""
        return random.Random(f"{kind}{self.seed // 40}{START}").randrange(1000)

    def frames(self):
        """The current loop. It is drawn once and kept until something in it changes."""
        with self.lock:
            key = self.scene()
            stale = {"art": 15, "sky": 15, "flight": 20, "house": 60, "match": 30, "cricket": 60, "f1": 45, "tennis": 30}.get(self.kind, 1e9)
            if self.pixoo.settled(key):  # a new drawing would not be sent anyway, and a small Pi has better things to do
                stale = 1e9
            if self.cache is None or key != self.cache_key or time.time() - self.cached_at > stale:
                try:
                    self.cache = self.draw()
                except Exception as e:  # one bad picture must not stop the show
                    LOG.say("scene", f"{self.kind} {e!r}")
                    self.cache = scene_clock(self.cfg["clock24"])
                self.cached_at, self.cache_key = time.time(), key
            return self.cache

    def frame(self):
        """The one picture that belongs up at this very moment."""
        frames = self.frames()
        return frames[int(time.time() * 1000 / getattr(frames, "ms", STEP_MS)) % len(frames)]

    def power(self):
        """The few things a light switch needs to know."""
        with self.lock:
            return {"on": self.kind != "off", "bright": self.cfg["bright"], "mode": self.cfg["mode"], "bed": self.slept > self.woke and self.night(),
                    **{k: self.kind == code and time.time() < self.until or any(q[0] == code for q in self.queue) for k, code in CODES.items()}}

    def switches(self):
        """Every switch for Google Home next to Party wall itself: its id, its name, and whether it is on.
        The add-on makes one for each, so a new one here needs no change there."""
        with self.lock:
            here, now = set(photos()), self.power()
            on = {"next": False, **{k: now[k] for k in ("bed", *CODES)}}  # next is more like a button: it never stays on
            lit = lambda mode: now["on"] and not self.framed and now["mode"] == mode
            return [*([k, VOICE[k], on[k] if k in on else lit(k)] for k in self.cfg["voice"] if k in VOICE),
                    *([voice_id(t), t, now["on"] and self.framed == n] for n, t in self.cfg["called"].items() if n in here)]

    def flick(self, switch):
        """What flicking one of those switches asks of the wall, in the words that change() knows."""
        name, on = str(switch.get("id")), switch.get("on") is True
        if name == "next":
            return {"skip": True} if on else {}
        if name == "bed" or name in CODES:
            return {name: on}
        if name in VOICE:
            # Switching off a scene that is not up must not disturb the one that is, nor light up a dark wall.
            return {"mode": name} if on else {"mode": "auto", "quiet": True} if self.cfg["mode"] == name else {}
        for n, t in self.cfg["called"].items():
            if voice_id(t) == name:
                return {"picture": n} if on else {"picture": ""} if self.framed == n else {}
        return {}

    # ----- the host page
    # Lists the host can edit: how many entries at most, and how long each may be.
    LISTS = {"house_facts": (40, 90), "wheels": (12, 200), "birthdays": (60, 40), "countdowns": (30, 50), "topics": (15, 40), "tennis": (12, 30), "cricket": (12, 40)}

    def change(self, new):
        """Whatever the host page or a light switch sends. Only what is in `new`, and makes sense, is changed."""
        with self.lock:
            if isinstance(new.get("switch"), dict):
                new = self.flick(new["switch"])
            self.change_power(new)
            self.change_lists(new)
            self.change_settings(new)
            self.change_day(new)
            self.show_codes(new)
            self.change_photo(new)
            save(self.cfg)
            if "message" in new and self.cfg["message"]:
                self.start("message")
        self.direct()

    def change_power(self, new):
        """On and off. Asking for a scene also switches the wall on, unless it is done quietly."""
        if new.get("power") is False:
            self.cfg["dark"] = True
        elif new.get("power") is True or not new.get("quiet") and any(new.get(k) for k in ("mode", "skip", "message", "up", "picture", *CODES)):
            self.cfg["dark"] = False

    def change_lists(self, new):
        """Names, birthdays, countdowns, wheels, teams."""
        c = self.cfg
        for k, (most, length) in self.LISTS.items():
            if isinstance(new.get(k), list):
                readable = plain if k in ("tennis", "cricket") else str.strip  # names have to be in letters the wall can show
                c[k] = [str(x)[:length].strip() for x in new[k][:most] if readable(str(x))]
        if isinstance(new.get("cricket"), list):  # look the new teams up at once
            self.cricket.match, self.cricket.looked_at = None, 0
        if isinstance(new.get("off"), list):
            c["off"] = [k for k in SCENES if k in new["off"]]
        if isinstance(new.get("voice"), list):
            c["voice"] = [k for k in VOICE if k in new["voice"]]
        if isinstance(new.get("off"), list) or isinstance(new.get("countdowns"), list):
            self.bag = []  # shuffle again
        if isinstance(new.get("family"), list):
            c["family"] = [plain(str(f))[:10] for f in new["family"][:4] if plain(str(f))]
            c["phones"] = {n: p for n, p in c["phones"].items() if n in c["family"]}

    def change_settings(self, new):
        """Everything with one value."""
        # Each value is only taken if it makes sense, and the rest stays as it is.
        c = self.cfg
        if new.get("mode") in ("auto", *SCENES, *MIXES):
            c["mode"], self.until = new["mode"], 0
        if "flight" in new:
            c["flight"] = clean_flight(new["flight"])
        if "message" in new:
            c["message"] = str(new["message"])[:80].strip()
        if new.get("trains") in ("both", "north", "south"):
            c["trains"] = new["trains"]
        if "station" in new and plain(str(new["station"])):
            c["station"] = str(new["station"])[:30].strip()
            self.trains.at = 0
        if any(k in new for k in ("trash_day", "bins", "trash_out", "trash_later")):
            self.trash.change(new)
            if self.kind == "trash" and c["mode"] == "auto" and not self.trash.due():
                self.until = 0
        if isinstance(new.get("every"), int):
            c["every"] = max(15, min(600, new["every"]))
            self.until = min(self.until, time.time() + c["every"])
        if isinstance(new.get("bright"), int):
            c["bright"] = max(10, min(100, new["bright"]))
        if isinstance(new.get("moves"), bool) and new["moves"] != c["moves"]:
            c["moves"] = new["moves"]
            LOG.say("pixoo", "moving scenes switched " + ("on" if c["moves"] else "off"), **self.pixoo.facts())
        for k in ("guests", "approve", "routine"):
            if isinstance(new.get(k), bool):
                c[k] = new[k]
        for k in ("wake", "wake_weekend", "sleep"):
            if k in new and minutes(new[k], None) is not None:
                c[k] = str(new[k]).strip()
        # the guests have left
        if new.get("goodbye"):
            self.inside = []
        if new.get("reset_scores"):
            c["scores"] = []

    def change_day(self, new):
        """Next, good night and good morning."""
        now = time.time()
        if new.get("skip"):
            self.until, self.skipped = 0, True
        if new.get("bed"):
            self.slept, self.up_until = now, 0
        elif new.get("bed") is False or new.get("power") is True:  # up again, without the whole morning
            self.slept, self.up_until = 0, now + 3600
        elif new.get("up"):
            self.woke, self.step, self.until = now, 0, 0
            self.cfg["mode"] = "auto"
        elif any(k in new for k in ("mode", "skip", "message")) and not new.get("quiet"):
            self.up_until = now + 3600  # somebody is awake after all

    def show_codes(self, new):
        """A QR code goes up for a minute, then away again."""
        for k, code in CODES.items():
            if k not in new:
                continue
            self.queue = [q for q in self.queue if q[0] != code]
            if new[k] and (k != "wifi" or wifi_text(self.cfg)):
                self.queue.insert(0, (code, 60, True))
                self.up_until = max(self.up_until, time.time() + 600)
            elif self.kind == code:
                self.until, self.extra = 0, None

    def change_photo(self, new):
        """Put one photo up for a while. Asking for anything else takes it down."""
        now = time.time()
        if new.get("picture") in photos():
            self.framed, self.framed_until = new["picture"], now + FRAMED
            self.up_until = max(self.up_until, self.framed_until)
        elif "picture" in new or new.get("power") is False or any(new.get(k) for k in ("mode", "skip", "message", "up", "bed")):
            self.framed = None
        else:
            return
        if self.kind == "picture":
            self.until = 0

    # Guests
    def ask(self, new, who):
        """A guest wants something on the wall. Returns a line to show them."""
        with self.lock:
            if not self.cfg["guests"]:
                raise ValueError("Guest requests are switched off right now.")
            # three waiting for each phone, and thirty in all
            if sum(g["who"] == who for g in self.pending) >= 3 or len(self.pending) >= 30:
                raise ValueError("You have a few waiting already. Give the host a nudge!")
            text, image, truths = str(new.get("text") or "")[:60].strip(), None, None
            # One of three things: two truths and a lie, a message, or a picture.
            if "truths" in new:
                said = [str(t)[:40].strip() for t in new["truths"]][:3] if isinstance(new["truths"], list) else []
                if len(said) != 3 or not all(plain(t) for t in said):
                    raise ValueError("Write all three first.")
                if type(new.get("lie")) is not int or not 0 <= new["lie"] < 3:
                    raise ValueError("Which one is the lie?")
                truths = {"kind": "truths", "name": str(new.get("name") or "")[:10], "question": "Which one is the lie?", "options": said, "lie": new["lie"]}
            elif text:
                if not plain(text):
                    raise ValueError("The board can only show letters and numbers. Try some words.")
            else:
                try:
                    image = base64.b64decode(str(new.get("image")), validate=True)
                except ValueError:
                    image = b""
                # Three bytes for every point, and nothing else. There is no file to open, so nothing can hide in one.
                if len(image) != PHOTO * PHOTO * 3:
                    raise ValueError("That picture did not arrive properly. Try again.")
            g = {"id": secrets.token_hex(6), "who": who, "name": plain(str(new.get("name") or ""))[:10] or "A GUEST",
                 "text": text, "image": image}
            if truths:
                g["truths"], g["text"] = truths, "Two truths and a lie: " + " / ".join(truths["options"])
            # it waits for the host, or goes up at once if the host does not want to be asked
            if self.cfg["approve"]:
                self.pending.append(g)
                return "Sent! It goes up as soon as the host says yes."
            self.put_up(g)
            return "Sent! Look at the wall."

    def put_up(self, g):
        """A guest's request is on: in line for the wall, and the guest gets a little person in the house."""
        self.up_until = time.time() + 3600
        self.tally("guests", g["name"])
        if g.get("truths"):
            self.line = (self.line + [g["truths"]])[-10:]
        else:
            self.queue.append(("guest", 45, g))
            self.guests = (self.guests + [g])[-15:]
        new = all(who["who"] != g["who"] for who in self.home())  # one phone, one little person
        self.inside = [who for who in self.home() if who["who"] != g["who"]][-29:]
        self.inside.append({"who": g["who"], "name": g["name"], "at": time.time()})
        if new and "house" not in self.cfg["off"]:
            self.queue.append(("house", 25, g["name"]))

    def review(self, new):
        """The host says yes or no to a guest's request."""
        with self.lock:
            for g in self.pending:
                if g["id"] == new.get("id"):
                    self.pending.remove(g)
                    if new.get("ok") is True:
                        self.put_up(g)
                    break
        self.direct()

    def score(self, new):
        """Add a score from the mini game. True if it is the best ever."""
        n = new.get("score")
        if type(n) is not int or not 0 < n < 1000:
            raise ValueError("No score")
        with self.lock:
            table = self.cfg["scores"]
            best = not table or n > table[0]["score"]
            self.tally("best", n)
            name = plain(str(new.get("name") or ""))[:10] or "GUEST"
            self.cfg["scores"] = sorted(table + [{"name": name, "score": n}], key=lambda s: -s["score"])[:5]
            save(self.cfg)
            if best and "game" not in self.cfg["off"]:
                self.queue.append(("best", 20, (name, n)))
        return best

    # Settings that the host page shows just as they are
    PLAINLY = ("every", "moves", "dark", "mode", "flight", "message", "off", "house_facts", "family", "birthdays", "countdowns", "tennis", "cricket", "wheels", "station",
               "trains", "packages", "leaving", "taken", "called", "voice", "backed_up", "wake", "wake_weekend", "sleep", "routine", "bright", "topics", "guests", "approve", "scores")

    def status(self):
        """Everything the host page needs to know, asked every few seconds while it is open."""
        with self.lock:
            c, track, alert, out = self.cfg, self.spotify.track, self.alert(), self.phones.out()
            services = self.spotify, self.flights, self.weather, self.football, self.cricket, self.trains, self.racing, self.tennis, self.finds, self.pixoo
            return {
                **{k: c[k] for k in self.PLAINLY},
                # now
                "view": self.kind, "title": " ".join(made_title(self.made)).capitalize() if self.kind == "fun" and self.made else "", "shot": hashlib.sha256(f"{self.scene()} {self.cached_at}".encode()).hexdigest()[:12], "scenes": SCENES, "ready": self.ready(), "today": today().isoformat(), "address": self.address,
                "song": f"{track['title']} by {track['artist']}" if track and track["artist"] else track["title"] if track else "",
                "slow": self.pixoo.slow, "motion": self.pixoo.motion(self.scene()), "health": self.pixoo.health(), "errors": [s.error for s in services if s.error],
                # plans
                "counting": self.counting(), "trash": self.trash.status(), "alert": alert and {"id": alert[0]["id"], "left": alert[1]}, "focus": self.timing(),
                "passed": [found[0] for found in map(read_countdown, c["countdowns"]) if found and found[1] < 0],
                "unread": [b for b in c["countdowns"] if not read_countdown(b)],
                "notes": [{**n, "at": int(n["at"])} for n in c["notes"] if not n["shown"] or time.time() - n["shown"] < 43200],
                "can_train": bool(c["transit_key"]), "coming": [{k: t[k] for k in ("at", "north", "late")} for t in self.trains.next()],
                # guests and games
                "pending": [{"id": g["id"], "name": g["name"], "text": g["text"], "image": base64.b64encode(g["image"]).decode() if g["image"] else ""} for g in self.pending],
                "inside": [g["name"] for g in self.home()], "phones": {n: n not in out for n in c["phones"]},
                "party": self.playing(), "waiting": len(self.line), "wifi": c["wifi_name"],
                "spins": [w[0] for w in map(read_wheel, c["wheels"]) if w], "badwheels": [w for w in c["wheels"] if not read_wheel(w)],
                # pictures
                "photos": photos(), "picture": self.framed or "", "voices": VOICE, "finds": [{"name": n, "about": self.finds.book["titles"].get(n, "")} for n in photos(FINDS)],
                "finding": self.finds.busy.locked(), "can_find": bool(c["giphy_key"]),
            }

    # ----- background loops: each service has its own thread, so a slow one never holds up the others

    def wanted(self, kind):
        """Is it any use to ask for news about this?"""
        return self.allowed(kind) or kind in chosen(self.cfg)

    def keep_asking(self, name, service, look, retry, say=str, again=None):
        """Ask one service for news, for ever. `look` returns the seconds until the next time, and after trouble it is `retry`.
        No answer is often over in a moment, so then it asks again after 30 seconds, 60, and so on up to `retry`.
        `say` puts trouble into words for the log. With `again`, it may ask sooner, when the host changes something."""
        soon = 30
        while True:
            fine = True
            try:
                wait, soon = look(), 30
            except Exception as e:
                service.error, fine, wait = in_words(name, e), False, retry
                LOG.say(name, say(e))
                if isinstance(e, NO_ANSWER):
                    wait, soon = min(soon, retry), soon * 2
            if not (again and fine):
                time.sleep(wait)
                continue
            for _ in range(int(wait // 5)):
                time.sleep(5)
                if again():
                    break

    def music_loop(self):
        """Follow Spotify every few seconds, and more slowly when that fails."""
        wait = 5
        while True:
            try:
                wait = self.spotify.poll()
            except Exception as e:
                self.spotify.error, wait = in_words("music", e), min(max(wait, 5) * 2, 120)
                LOG.say("spotify", e)
            time.sleep(wait)

    def director_loop(self):
        """The heartbeat: once a second."""
        while True:
            try:
                self.direct()
            except Exception as e:
                LOG.say("director", repr(e))
            time.sleep(1)

    def pixoo_loop(self):
        """Keep the Pixoo showing what it should, and be patient with it."""
        self.direct()  # know what belongs up before saying the first word
        self.misses, wait = 0, 1
        while True:
            try:
                with self.lock:
                    scene, frames = self.scene(), self.frames()
            except Exception as e:  # a slip of our own, so the Pixoo is not to blame
                LOG.say("scene", f"{self.kind} {e!r}")
                time.sleep(2)
                continue
            try:
                wait = self.send(scene, frames)
            except Exception as e:
                wait = self.lost_pixoo(e, wait)
            time.sleep(wait)

    def send(self, scene, frames):
        """One round with the Pixoo: light, a hello, and a picture if it is time for one. Returns the seconds until the next round."""
        p = self.pixoo
        with self.lock:
            # A new song opens with its cover filling the screen, then the record starts.
            cover = self.spotify.cover if scene[0] == "art" and self.spotify.playing() else None
        p.light(scene[0] != "off", self.brightness())
        if self.misses and p.slow:
            time.sleep(10)  # it has probably just restarted, and is still waking up
        self.misses = 0
        p.listen()
        if time.time() - p.noted > 3600:  # quiet hours count too
            p.noted = time.time()
            LOG.say("pixoo", f"fine at {time.strftime('%H:%M')}, {p.loops} moving scenes since the last hour", **p.facts())
            p.loops = 0
        if scene[0] == "off":
            p.error = ""
            return 2
        p.show(frames, scene, cover, 15 if scene[0] == "sky" else 30)
        return 1

    def lost_pixoo(self, e, wait):
        """The Pixoo did not answer. Note it, forget what we thought it knew, and return the seconds until the next try."""
        p = self.pixoo
        p.error = "The Pixoo is not answering. " + ("It will be back in a moment" if self.misses < 6 else "Check that it has power and Wi-Fi")
        LOG.say("pixoo", f"no luck at {self.cfg['pixoo']}: {e}", **p.facts())
        self.misses += 1
        if p.since and isinstance(e, OSError):
            p.fell(e)
            p.door = None
        p.lit = p.level = p.scene = p.sent = None  # it may have forgotten everything
        try:
            if self.misses >= 3 and p.moved():
                LOG.say("pixoo", f"found it at {self.cfg['pixoo']}")
                with self.lock:
                    save(self.cfg)
                return 1
        except Exception as trouble:
            LOG.say("pixoo search", trouble)
        return 15 if p.slow else min(wait * 2 + 3, 60)

    def football_loop(self):
        """Follow the match. Goals and cards go to the front of the line."""
        def look():
            if not self.wanted("match"):
                return 120
            wait, goal = self.football.poll()
            with self.lock:
                news, self.football.news = self.football.news, []
                show = ([("goal", 20, goal)] if goal else []) + [("moment", 12, (self.football.match, e)) for e in news]
                if show and not self.cfg["dark"] and self.kind not in ("off", "goodnight"):
                    self.queue[:0] = show
            if show:
                self.direct()
            return wait
        self.keep_asking("football", self.football, look, 120)

    def find_now(self):
        """Look for today's GIFs. False if that failed."""
        try:
            self.finds.look()
        except Exception as e:
            self.finds.error = str(e) if isinstance(e, RuntimeError) else f"GIPHY could not be reached ({type(e).__name__})"
            LOG.say("finds", self.finds.error)
            return False
        return True

    def finds_loop(self):
        """New GIFs once a day."""
        while True:
            time.sleep(120 if not self.finds.due() or self.find_now() else 3600)

    def tennis_loop(self):
        """Follow the tennis."""
        time.sleep(20)  # the biggest download, so let the others go first
        self.keep_asking("tennis", self.tennis, lambda: self.tennis.poll() if self.wanted("tennis") else 600, 600)

    def racing_loop(self):
        """Follow Formula 1."""
        self.keep_asking("f1", self.racing, lambda: self.racing.poll() if self.wanted("f1") else 300, 300)

    def train_loop(self):
        """Follow the trains, but only when somebody has to leave."""
        def look():
            if not (self.train_time() and self.wanted("trains")):
                return 20
            self.trains.poll()
            return 150  # 511 allows 60 looks an hour
        # The address holds the key, so only our own words may reach the log.
        self.keep_asking("trains", self.trains, look, 600, lambda e: str(e) if isinstance(e, RuntimeError) else "Train times could not be reached", lambda: not self.trains.at)

    def cricket_loop(self):
        """Follow the cricket."""
        self.keep_asking("cricket", self.cricket, lambda: self.cricket.poll() if self.wanted("cricket") else 300, 300,
                         lambda e: f"Cricket scores could not be reached ({type(e).__name__})", lambda: not self.cricket.looked_at)  # new teams are looked up at once

    def find_address(self):
        """The guest link, kept right if the router gives the Pi a new number."""
        ip = own_ip()
        if ip:
            self.address = f"http://{ip}:{PORT}/g"
        return self.address

    def weather_loop(self):
        """Look at the weather every quarter of an hour, and check our own address on the way."""
        def look():
            self.find_address()
            self.weather.poll()
            self.weather.poll_cities()
            return 900
        self.keep_asking("weather", self.weather, look, 300)

    def flight_loop(self):
        """Follow the planes, while a scene needs them. The service is free, and turns us away when we ask too often."""
        wait = 45
        while True:
            try:
                mode, off = asked = self.cfg["mode"], self.cfg["off"]
                code = self.cfg["flight"]
                if code and (mode == "flight" or mode == "auto" and "flight" not in off):
                    self.flights.poll_one()
                if mode == "sky" or mode == "auto" and "sky" not in off:
                    self.flights.poll_near()
                wait = 45
            except Exception as e:
                self.flights.error, wait = in_words("flights", e), min(wait * 2, 300)
                LOG.say("flights", e)
            for _ in range(int(wait // 5)):
                time.sleep(5)
                if wait == 45 and (code, *asked) != (self.cfg["flight"], self.cfg["mode"], self.cfg["off"]):
                    break  # the host wants something else


SCENES = ("art", "dates", "recap", "countdown", "trash", "package", "note", "memory", "match", "cricket", "f1", "tennis", "trains", "house", "sky", "flight", "fun", "cities", "game", "message", "trippy", "facts", "photos", "guests", "clock", "scan", "morning")
PLAIN = ("scan", "clock", "cities", "game")  # useful, but no fun to look at: out of the auto mix until the host adds them
VARIED = ("dates", "countdown", "package", "note", "memory", "recap", "tennis", "house", "fun", "trippy", "facts", "photos", "guests", "morning")  # these bring something new each time
START = secrets.token_hex(4)

STYLE = """* {
  box-sizing: border-box;
}
body {
  margin: 0;
  background: #ffd640;
  color: #3a1c5c;
  font:
    500 17px/1.45 ui-rounded,
    'Arial Rounded MT Bold',
    system-ui,
    sans-serif;
  overflow-x: hidden;
}
main {
  max-width: 560px;
  margin: auto;
  padding: 22px 16px 48px;
}
h1 {
  font-size: 36px;
  font-weight: 800;
  letter-spacing: -0.02em;
  text-wrap: balance;
  line-height: 1.05;
  margin: 0 0 6px;
}
h2 {
  font-size: 24px;
  font-weight: 800;
  letter-spacing: -0.01em;
  margin: 0 0 10px;
}
p {
  margin: 0 0 12px;
}
section {
  background: #fff4e0;
  border-radius: 22px;
  padding: 18px;
  margin: 18px 0;
  box-shadow: 0 6px 0 #3a1c5c33;
}
section.c {
  background: #ff7a66;
}
section.a {
  background: #26c8c4;
}
button,
.file {
  font: inherit;
  font-weight: 700;
  min-height: 48px;
  padding: 10px 18px;
  border: 0;
  border-radius: 24px;
  background: #3a1c5c;
  color: #fff;
  cursor: pointer;
  display: inline-flex;
  align-items: center;
  box-shadow: 0 4px 0 #1f0d36;
  touch-action: manipulation;
}
/* like the keys of a toy: they go down when you press them */
button:active,
.file:active {
  transform: translateY(4px);
  box-shadow: 0 0 0 #1f0d36;
}
button[aria-pressed='true'] {
  background: #ff7a66;
  color: #3a1c5c;
}
button.q {
  background: #e4d7e6;
  color: #3a1c5c;
  box-shadow: 0 4px 0 #3a1c5c55;
}
button.q[aria-pressed='true'] {
  background: #ffd640;
}
:focus-visible,
.file:focus-within {
  outline: 3px solid #3a1c5c;
  outline-offset: 3px;
}
input[type='text'],
input[type='password'],
input[type='time'],
input[type='date'],
input[type='number'],
select,
textarea {
  font: inherit;
  width: 100%;
  min-height: 48px;
  padding: 10px 14px;
  border: 2px solid #3a1c5c;
  border-radius: 14px;
  background: #fff;
  color: #3a1c5c;
  margin-bottom: 12px;
  display: block;
}
.row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}
.file input {
  position: absolute;
  opacity: 0;
  width: 1px;
}
canvas,
img {
  image-rendering: pixelated;
  border-radius: 14px;
  display: block;
}
label {
  display: block;
}
[hidden] {
  display: none !important;
}
.t {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(124px, 1fr));
  gap: 10px;
}
.t img {
  width: 100%;
}
.t button {
  width: 100%;
  padding: 4px;
  justify-content: center;
  margin-top: 4px;
}
label.s {
  display: flex;
  gap: 10px;
  align-items: center;
  min-height: 44px;
}
label.s input {
  width: 22px;
  height: 22px;
  accent-color: #ff5c4d;
}
.mj {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: 8px;
}
.mj button {
  font-size: 28px;
  justify-content: center;
  min-height: 60px;
  padding: 4px;
}
button.o {
  display: flex;
  width: 100%;
  margin-bottom: 8px;
  text-align: left;
}
section.c button.o[aria-pressed='true'] {
  background: #ffd640;
  color: #3a1c5c;
}
button:disabled {
  cursor: default;
  opacity: 0.5;
}
.pal {
  display: grid;
  grid-template-columns: repeat(6, 1fr);
  gap: 8px;
}
.pal button {
  min-height: 44px;
  padding: 0;
  border: 2px solid #fff8;
  border-radius: 12px;
}
.pal button[aria-pressed='true'] {
  outline: 4px solid #3a1c5c;
  outline-offset: 1px;
}
input.d {
  font-size: 13px;
  padding: 4px;
  min-height: 44px;
  margin: 4px 0;
}
.codes {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 14px;
}
.codes a {
  color: inherit;
  font-weight: 700;
  text-align: center;
}
.codes img {
  width: 100%;
  margin-bottom: 6px;
}
a.file {
  text-decoration: none;
}"""

# The little pictures on the host page: the wall's own scenes, eight in a row. Made by docs/make_art.py.
ART_NAMES = """art dates countdown trash package memory match cricket f1 tennis trains house sky flight fun cities game message trippy facts photos guests clock scan
morning note recap vote wheel door leave focus finds times people follow about google backup health""".split()
ART = base64.b64decode("""iVBORw0KGgoAAAANSUhEUgAAAgAAAAFACAMAAAD9FjQ5AAADAFBMVEUAAAD/////PDwrbP945nj/zQC6XMEQYG77wYZ8IziC0PomyMRXLquWgm7c/0Y8qlrOvtIuEktgf6j/gr7/l0cURrRaWm4UjKpZn+Ox8bH/
8LSASNmggvC+Mjy6Poi+0mgYTDLeY2CWpL7CnU6SWUK05vr/1kBHIniIOWzCh4v6YJZINS7/jHj/rtVaa9Vhvol4yMQLCy0cMG0kdNKXQ7HIvv//+Ij/eCiPjpnd6uw8WoxyQ5LmtGRayPD/3NlgTEbW6cRycIZ4
5qD/pq3/3mc6o8udvdvgKCwaf4ZHyrDN0YsnbjoSN5EeqpbgqY80vnjaZrMWLEP/XE1ulv8wGycojFqSU4+gvf9ChfRKd2Lw1qD//9y+oPC+0bWdxbg2MlKqSlSIzonh03C0FEbCanAyPIKW4OZsLGKOdNl1tuw/
rPDOTFFpQyn+el7/lh7Ohjy4z+VaZJaxr697ZVPOkmhfLIt5Oa5GSlz/wlpQRpZayG5McLx0S15GGF2ErNP/qjKwjW6hVMs7htmjS29Az8vseJbrw0MgTpbe1tb8qXmoaDyMjLQrnaqMdY/H5N7/wLKWIjR4UDwe
ZL4ojMhIcIXioHSo0HXU01r+18Br2+94hJwcHlioT6NToMsbSGefnqOyvM5nzJxMR37/rpYUExjFU4b/6p2aPEouMDzqQzXOqm6M7KrgxIz6jKqe4v//s0cxJ21kV9nubasRFkSKEj7qhXtJhbUhAEr3j1yC1tKs
3qfC09Hw8Pqj0PQhsKzr59ROgNFu1oIyeObYd2P/lYt4WtIeEDR2xIzp1U1PuPfwWlu2UZT/63iqHjJKvmYooL7/9Mj/zZb/xG7/3e3/ekr/ljIooFoVcHpwoO6E4u4sPmj6036LSr+n7e1s0P90zOeC4IxujKrG
hlyZwu2+W2a34uc2THqmz+L7vAXEwbtGKKpZOH80IlxAOHhMlN9GZJbWjFre8Pz/sVoeHCjIzuCqPEb28dv2tnH/1Fp+fo6O2/m21/Q8tG7ksnSMZNirSrJLzjChAABJGUlEQVR42u2dDYBeVXnncxTZNm9XnA5B
zLgGCL3QoVFD+Wi6ostYhmIRwmVYV1g70mnrZE1trHUxo6OINs1Cq6GupO2kpTEBXGtJ0mBXtiIJOjZ8rlFpq0lpFqjddi+2xmwcQtbueZ7z9Zyv+5778U6GMM+de+8555535p33/zvPec659713weqGtozaoLJA
Wagat//U0KYa2kUN7amGVjS0nQ1tQasAcGn7XblnE4BnfYGffZ4BkMGaZQUuWSYLZTrrCQCfT7IbpLUAwGDvPMCzDT0AY7Cyi2BRBZiW5Vih5wAUqHWm9c4KXegD8P73x7TNMrEFM3t1RK7JACzYKsxlAIRlfMEf
tmyQscFBNshQaYZlTJQxhvWgzqCog1i0CMD27dsTFL+/FICCy80/Vr4vMH+RSCMGUM7zswiAdgBZEVS/GwCFBqDQe3VErukAjIxcAYYMUAA4AfgRgbgFl1WsBQJQAAH4EQ7KPaZx4anBwaGhBxuaEvKr24U19ADw
/kRrF0LLtCq/iF10TDxAFtM/DoCSG7sOSBVyXxcA6QEEAhSAwWX4EeG6jK+DBde3kB6g4MKDB4D9MvNRMqwD3qMlAL6qAXi2MQC8kWsAsOWrpQgQ0DoApL9XMUCs/9cAMC4qf8si4QOwkwrfFACBgHEC4MfJRwQN
HQoGiQcYlB5gmamHhVhHyMjfPV/NXpU9yJTQIo3H1B5NyK71r2whDyBElyGA6A5gD+V83xCAN4GtaW8UgACAruBiKQGF3QXQToF7A1XuA/D9fRfsu+CCffu+H+wCDAJBAFBvAwB6BNklKAB4y5cALDMAPCg6CLNX
ZZoAhmm5fVDXeVDq3xIAXF6+FLgV+UKU4Q+UFw09wJvwc/8FTUDTKJ4CsBM+2FgMQEtIuQPAl74P2oPx/ee/5HsAyYAhAEP5Yplali0rsEBE/dwj8LXgWUjAD08VcBg2NgDQqgu9V2X8P9IAYCfzYKE6ksYAHIbN
Ew2tlv6EgBnf4mIz36be//6pKVZM4QY+FtO7cXnFtlCpqaKQW24iJuAAfInY96X8wj5PjpAuADYjigBnkJfrUZ496HOGgENDqoQAIDwANPwHXQCwzYtORqdsADQB91ON7+9KwewC8LYscwiYWbRobGxsEdmWAXA1
2IvRMHm1BICDAOsUmwoBQFJqq2vYANj6WwSQLgC3IzYAgwaAkORkDiDLcF0WAqDAGKAwZQ9qb/Cglr0LABVNKwnNqdcAGP01AQoAVgUA5gAArRnXKSoumNqnAeDqTwlYQAYB0P4VAXpGR/whX3M3w/8orKrEdL6k
/zVlOqOOq35aHdiuCfhqIwCUS+0lAGsyar8QB4BhSG87/1IAAqaErwCAr/++fX4XoAiQnQCXNM8NAIXn9U0a2n4UgLq2nRDw1doAkE7Vkrd/tgBgi1wACgeAwgDAXpwAwJQYJZj91BTdqjoUAF/+fRd83+4CUPwR
6gLMpK6YuNJCKwCEyxepomcA1OoFblcAWGEV1b+//5gAAJM21AcoIEIANLR0ALaS7p+4ADKtr2RFoTMDgBCcQ1AIGCDdOgDJdlfAA7AgAf3C2gPgbVEAmB8EUh9gA8Be3BsAQj2A6QMWkB5AE6AAUJ2AaP8odKZc
gAGgGCRpqX9/mszMOwlTF4C77rIJWIgGn7BKLZTWr2xhmfUIAN7+i0IO+8AjxAF4yUvCyuIYUe5xgMBUCaR1DQPA00EALvjS0xIAnA2w2j8CQE7uKQAK6ey7AYAdQ1KkVRKe/Z9KdpcwUhJVtp9YSwBYfcCbyDCQ
LfIBKPS4v7BjAPbiZAAKDUCh9+KYOgIxwNNoJQDg8QWff/3rNQEkCiCDe5DXBwBiA5gRCnqAwcFk/SMM1NGfEmCkzKP6lxHwVE0C3rSmBADR/kUsIM75VwdgCuMIFLsQAIi9AoAfg9+94JxznpYWA+BpCsDnHRdw
Dgn1UXYfAOMZpPg4WujIV1WQP0hAHfkpAkb/PI/JX4ZARQDe5uiPALAxD4DCmwNUALCrfQDMRBBzvEDhrbQcYoB0AKQRF2AAWKYBGDQADHYBYDAOAFRR+qs2E0agpv6aACN/bhDo7y8jIKMArKlob5P6KwsAYPfX
Vj8eAWCKt25YmTXGwzYeAECVixjAABAaBezb93QaAFJoA8AyGwAeFkJoKE8OwHBR9hvhdoWMyKhMAVCIt+zUrKu/IsDSXxOwzDPrvTUAYM3bwEx2asaZCp4h/bYNQCEIoABwKCQA6lyA0/6nggCQ2IAA8HRwGEgA
WFAKAPT2hZwPWFa4ACwjw0TrsrCuACxsBYC7QqYByIl1AUC+mfoAODY1NWMBMGNN4riTOkiAAQDkdgAo7PYf6gZ0eeEA4PUBF5geoLsHsIJBmbMBwPbvXhZYAQAcrS2sBcBdd8UIcPUXBEQB0EFcbwGImgfAuS95
ybnnnsuKc/lnw/c8IU0lGR6zV1LOATg76gJuNA5AB4FlAChhpdAKAOkPBoNXhYbFpwAsNNfKZH7tBvIjAq78AoEYAHQc3xYAQIAGYKbbxA0jAIADEACcy0XlHxFsDABMMoGunuwLchwAmPzI0x9BjT9iE3DBjf/9
Rnmk6yjARWAZDPEzBQDPgWMIXRScAkDAK1QC4K4yO5IH7AhezcLYMrM/AmZN5GRY1AIAHAEJgC//D/+wj4AEQHT3EgDffOGjALzjI8ooARdcMdk3qY98ZMHnyUyQmQc4x28rqOu7MAXbwWXvwrJ3heSfFQC4/VTY
+JEjR77s2ZEwAJlnbQEwJS8FmUoBYIrRQUIUgHOF3wzt6XEAYPJsQoCOAy74QN9k3zscANyZwHPOcb7zoTT2AFj2Ll9/O7quB8C/TbIIAPxIOgBZFiKgHQDq27kNDQEwMn/k6SvgajCwK/rADADyXMCIdS5AAOAx
MDjYwZIMAejHbmDIkV9WPeKb7O8LUoQfNgDrVW4VgOm48T/1iGcteQA5Ve9O48SmeOHCH1hZawAQAnjqxu9zu+Ij70AA3mEDMDJinw3UALgQdDArAcD00LJgzSNBCwFQBGseFwBINaWmXQCwK7cDgO4EkIWzuUn9
+/rUkQVXXHEFyk+vBzjHAoAq28GMCAP7cTuk6/QvOwYAgF5EepFVAICbP+YeIBUAxwNcB1ZHevFCCcA7UOezJ7U3OLuvzyKgT18RNLKVOoBzBj0TAGC/LwJ/FHxwSB+b8wD8P27XXnst7OoCsGLFbHmAdgAQsr9j
UnuDSQ0AuATuDyQAIyPkmsBzggCgzh0UXQMAFwIP+gOGoRQA4v3/7AMAFR8x+zYBqBQDqJM/7QEAsgv9RbKvjxLAs6ILGCGBAOofAoBFzdE/4wDcHTQEIJD2rRcA/DM3DgDsNAA/EJYIwOc+/vHPzdIoIAzAWrQq
ALzjbKU/J+Bson/f5NmAg/legPIBLQCwbLYBkJcB1QfgB20DcFpDi6hrA3Dppd2CQMf6fNNdgK1/YCJoGZw8hU/I3wdomS0AhGkASkcBYQB+jFsiAJ/LP/7x/HPHEIDHHvt1bo8pu/RSvmkKgOkCsA+Q+vcAADrR
Esrb9u+TLAIAP1INACCgXQCuvvq00xgsDLannSY2CQYv5KunvDQDwOses8wFYOScJP1pFwDyK/1jAIStMgBFIH9MAeAE2KOAPwjYj+cAQP7jf5BgCAAX/zTxcxpLJOBquQa0twB43escABwKFoyMJOmvAUAnoOWv
BUBOAfgbzyzBA3nbpMLPPvss0fuv//qvSe4v/uIvEgCAcUYSAD/gFQ0AnwjYLwoAfvETCVYbAP7Cq7UH8BR+Pxjq/1jMqgIgugCUn+gvALCiu8E4AGI2WALAWgLgWWqgvTHQ3lgrAPxYdwB++3QBwOm/nQrAaXU8
gFhC6msASuRXDAQA6Cv1ADdY8o+M4B2CdHyPmpYCIGvBjYNYGIC/ofc/COV7DkDINABIQCkA3AEgAPnpFQDAGEB6gkoeICwt6P+6bvoDAhyAkQVJJu8SZqQXtkzc/Yme6esKgLx1VMQDVLO3vvWtNxjjuQeM8dxJ
xgJdAK9w992pABjTAPAYJOwAJAAJLqDpKOCxEgAeS7AFI9rOSbURauABuG8WcuZJJjoN+aK/a2hzDwDQXwCQ4gJaBuAwLrILmCCWAEAaAiOOcS0HxTXb1QGAF80pALK49QqAt7zlNM/9s4Ru4C2w8BeHAOB6ewDE
KLAAGKks/8gI9OXaAxzmBv94+V50AXAzAd51UDEZgw38MJmBHRaYCiwAAGM3iA0CwNgDYoMAMHaS2EQBYA4A3+MWAgDK+Q6+BF0CwI9SAH40CQA3AEwJBN8iFxeACVhiAAQYWODoWU19AEDGc0OVADCRowVAwVB8
vAPI3xWFLMRSTP6dSdsAbL9BbAQA2x8QGwHA9pPEJgzAxdTQ2X8Pze8CRDkAQF8SdgASgAQXoAFgBIAUD/CWAAATE10BcBlY4EtaQX0EQIzoNADdTQWCuP0YMXUPwY+xj8GqCrFcHtdpZeke4K1BU0IyBcD3vhck
4AeqnPuAMgD+zAbgz+p5gBTzAABxufyfPfxZbowvUXMBYAw2Ys8F4KsQncmNKWeyjnqRBOAaeRI4DQB5WcA1YQAKVBxyIQCKAABAwA24oqRc/AdwxRwX/yRc31oOwMUEAMbCAGB5FwBknCMByPN0D0BigFQAaAwg
WncaAJ+dcACwlhG5Be3NMflj1bMBWIYACD/f6cA2y2Db3w/boaHD6qi8MCQAAG/5CgBIKwA+ptPSO3gA8ObPbtAA8ObPHtAA8OYPDMxRANoaBUj3DvIfRv0/W0aA6Qe0B6CtWzZuITgjAKhV0UAAQDWTAYD6PgAf
K7i2xcdwg2lRKFdTIQCAHgSQYYACQFgKAGDK1SeWOx1A7gKQ/9msADBRDQBDwAIttG79I7p90xbvegBFgABAduupXQDOFgUASLa/1CmY/tMA4GSgBgBzGoBnw3ZxhIDU8mtt8wH4oWtLTZwLUF0Aq3A2UJwQtPXX
AncDQBPgA8CMg1dp4wFIV2F5gOoAqBfVBAAMOWgKwAppSlCeBJ1pXh1H/d36lpo/9Cs+AL/yQ90BqHMu4GpBQVj/7qZGAwtGGhrx5t/9bhoA3/0u6TfiIuew5qUI/GUvPEA1swHIfQDy3gCgzgdTAD772UoEGAC2
bNkyggvfi7woG3HKR6AIF1kJAJDx3HcrmoocSwCIEwDS34r6IwCf/vSnufp8i5L+5m/+JlefbzH3cz/3c1x9vp0FAIwDoACUu4AmAFwtY4CJmpbnygNQYUdEWv7otCpX9bboqeBGAAzayjLyIz8/lkdCgFsRBAmA
3iIAeosA6G3PAchDAORJAFSNAdTZwPYAgNa+xQVAtn4KwBblAWwAllVhgEwe3B839QEGDsFHd+utfPOXzza0VruA/6Ltd3/XpEu7gDZGAXUBMDFA1ANs8T0AAIBXBoht0wce3F9qUfUVANdub2jFMbamADT9+zYA
KgbQLd8GgO+57HzZAuvW3gMQ0v9aS/95AFoBIMm2Bi32i9VTb6wnnwXsf1a0ax0Asmz79oxvYC82sIefDMsxi5XEYZHO9HH1LrPMeV6f87yejPxH6iFe6rFOwdfJvDomH/8ny8wn0wYA5vdm1idO359SwLyvSgBs
jVocgKyw//VWAPD60Gx7ZgTfrvSXOVNglWWyDv7Qd0qe1pUV9gepRXYW68Mmz3aivyeLlLYGQOBvZQQACwbyf8YBeP3rX58ifhcAMvsjagMAP4gSLX+7JXh3ADLiFTKvVVuP6XMByMyHa57sSVpZRp/+VVitnYJS
tOkBnPdlvaeINyAABB4RxgG4IcliAITaSBSAX+YWU9w5dm2pB1CKJwHQxQMUTusJLpnvAQqrW3BaZeH//l55APpejgEA9GMzz77slQfIdJ9OBM9sAOyWHwaAPq/Pil6ywgHE/hAtL+H1tfan4PbV7XkA5+9TN2Yl
7ffUpQvY2tWaRqHd2rxzzANgfhTQs1HA1iRrHYCKPmAegIYAXNrQfqehNf1+/E2Jdp80t/yBhnZTQ2v62LqtDe14B2Bdnlv6ewQ4emaZ2Iq9mzflcwaAFVszumRcU75mmIB0ZufBGGNbceH7MABMbhiTeaYKuwLA
GP+RK19EGRbLch8AfdKkfQDWreMArFtH5PcI8AAopNBFIG/K55AH4O9pEhexRxC2ZpOTqP/WyUmaFwBMqoUXRgFgclElLAkApjYguASA6cWUEQDIN0bqAzBWCsB998UJcNt/AW1cDKqJ4IXI670NAGNiK/Zu3pTP
AgBccdhzwaUHEMd1XnqASbFuLfEAvIYRPdkDUACMA2DSA8QAYIz/MAEAeeyFuh1S5LGIU7AIAMbGFkX0RwBcAu6LA1A4q2nxtk9wABiVQo/e5OdNeX0A4k+07OuT8qsF83wjv9Tr5rlB2+8THqCvr4sHICXNANBF
AQBYLtbcPM9K3Aqv5L5pKH8mAViEj94MAYCOxQBw5plnugQ4AAjJsa8vuNCFkR3zek8A4O17FNo4l1nupeCjIq/39QGgz0rJyNNUDADaC/QpbyDkl3kbAN76JQYxAJjTATBRlh4DUAB+R2VpXGB7AHQC2gNo1f2H
4NgeAAEYu2lRDADdtxAAzkwFoAi2+0AMAHLbq2nxtk+oCwB5ZJL+qpoBoG8SlslJuTd5vMOXzPfRb/3DwRWiuO/YjwLEVT/KA5DG79AQ9AEAwFgEAOsLqUJyAOCm8i6gkO6/UHG/0+79GEBoI4Tnrf0m8AdKdszr
fT0A6G3WyJcVDQCNbC4AAK3fdAH6FohTrNQDTFEAbvIA8L6TrAEoMS63td5kbU0dyygAo8F23ygGcO605xKAHp2b5eGZ2mMKNqyPzV0Amo0CAACIA1hQfgwuNQLpAGTZTYXY85S1h3IHgNFR6f5HVdzvtPsmMQCL
EWADAE7dADDZZ8qht5f9fgiApi5kZ0Pbvl0LVGsqV48AWKj1Mz4EMATkVQAQLV+k6L5wX+TGADdZ25saxwAyAIy4ABB6clJJrrp4bPSqnGcm5zIAL1dWDwA1B8ACzh/0dwmIiQ9PccTWLVbRzsV8ub2PAyDavNDp
JmsfjwEWVrDMjgKwDIXuUwBMai8wacphuCdj/jAA8nklo5VNADDawDgAL395IwKMDoG+3wOAI1CiPzJQ2dzon8YE7qhA2J1gdQCwTQOgnH6fDP2hyVsA9HUFoJAAiO4M94kENNKfEwAAMAYbAcAW/rNFaLuFJ7ao
DLGMXtNhA+AEfgEA5LkBx76A9qIX1SIAI39cR9X4f1TlabmlvyKgVQBI+6eeYVKOFfv63iPW97znPSopACgkAIws3ODjSgBARD/ydbCPIYQHbuHL6OjP/IwBgGHzFwAIvbeoH75uCTR7c02nBYB/OyLm6x9CQLb+
F73ogQfqEFDN7ryTEtAGAE4M0NenYoA+t+d/j1BfGGZtD0Bl5DqlAoCOY1SDQxCy9cetAIAjQDzAyy0PsF17gAgA+kJgC4DgDanoKCCOgAQAxvVVfcCpVe1OY5BdWJuAhakxQBUAbA+Q2AWoFi/QMR7BdwDoAW65
xegvAODiM9oFKBBQ/i0h/bUX2B4d93exQAR4U53ze7MCwFGwOAB2DICjf4wBsHxFCgAF9AH1AUj2AMoH2B5AhQAvd/p99ADBGCBzAchrmC/mHAXgqDKLgIULIzGANw9gAeBYC6OAUdNp0FhgNOYBRr0YoPEoIK9p
sauDghHiF75wjAA4unv3bp+AhRqAPvcOvyoXuPNvGIBm8wBNRwGN5wHIfGwli3mAaj6g5wCA/oSAhfbDyxdWU8u7+RsCcEjYsZkHeOYZ3SCfqWMagP8YNnZv2MoAqILAqfUJODUFAKE/JcA2epvviwPP/rDLZLvf
t2+fTE0KAIpCAKAHdBXmARraM8Ql1wFA3he8BgDihbMPwKlU/1O79v82AEdLALj4Yp8Ap0zrrwiYVB6gEACQMI5ah1sPAVBXBIGgTOjK87iGLMtgzZ6BJQqAcPOpAHyhkjUE4FSifzoA/L8pBUDer8CV3y4LAFBg
67c8gAvALVEA+IsbdwHkiiAUXkDAcImZEB8giAOApQhAfu+6/nvzThgAIUM1AE5t0boOAEB9Hbf4BBhXrxZuECa4ZRIAUF4CAKsEoJAxQMwDxIy/eKpZEDj1DLkiiHoAWFhUf+EBEgFYvXp1/1AZAFTcn/7pbits
24Og+whwNwlcowCgyhfLvQTALisHoCjsGKASAGzURA5lUYScA8RDPyPHgQiAuiJIASA9wDPPlBDwTLcuoASAiYm5A8CRUsNun1kEODWkq5+cND8Xq6u/aVk5ADVHAYUBwEwExX2IAICRaSABgL4iSPb9JgZ4piQG
eKY2AHB7nEZdQJsdQXcAWFcALnZWefm3Vx4DoJGFAGARAHASmEkPQLqAXowCTBB4Jg9g4EqQM4n+ExNtAbAqbG9+86o0awpApTtaRQD4Z2E99wCj0gNQHzDVdB7AAMCCQ0F272oOwOp777UcgAsAMPBHjv2+tj8K
mHpZFIA39wKA9R4Af0js4j/0zS7zAPhDAQBCoPrnyKmckhiAMXIesSyKCHmAhtYdgHs5APd2B+DUtgF4c0sArL/55ptJENgTADgCCIBuuzH9IbxsdxTw7lJ72bu7mQWA8iWlAIRiAN9+n9ipgVsdJgDw5uYAAAE3
3ywJgIdpuPoDAP+Vm9G4Yk4CID2AiucjANwSAqARAVPlHuBlVTwACSZsAD7AF2r5xEReDYBTjexifxAAOIgAPPXUU6vguyarnuO2ih970YsiJx+6AcCrBAC4+WZFQAyARlbRAwS6gIbWUP9aAHDrAoAR/xRup6Lu
5igHAC3sASQA/+Qu/xRE4AAYPgUZX2U9FxkOEQDQioIePXBgsqH5McAsA/CpuL3sUwlmACi06EXrALhDvzIAVq2Kn4GMAAAMyBp32/oeOBAGQB098MGG1ngU4H7R4ycd63a8of4pALgWAuDt3Dz5Tz31lFOkB3Cs
HIBVq6xA0kSOq+IAHLAB0MUSgDMVAC996UvpUQ5ABjryTSZXlUbDQthlRnP+Wz6IC99/sPE8QFMAqp7F119gdQGobOKFeUMAnioz8WtKq4QBcPW/mej/0pcesAGYBI35MilXmRZcTGIJL5g0AMA3R+QNIhAAGU/X
8wBslu1ShwANwL6wsTeGTQOQuwAI1Y4epYLjlKxLAOzzrvqfckoaAOvFQF/oj2ncJgIw6S8f1J6Bp7NJ6gHQC0zCXgLA+PLuUXJ5Z3oMcEw8wKe5MdYSAIhAAACi+Gte8xqHAAEAf21YVhgRoP5PnRIAAI+6ACAB
6+92/18KAKejKgDCG9gAfHCSwQoewAMg+aJQeBZ4CgDeTYFcAEzclJbSAFxaDwDZc1kA5KtWAQDyTxx9jdT76FFZ8hpVYrpuAGBVHgMAFH4u6vyfk+YAcGD9+vVGdQXAmSIE6HSkd3D0PyD7d+7rxY0hPjip0jIE
mPQA4C1/EjoCNmk8ACMAJJwNvCUZgOJQrwD4dE0A1hVDnY4DQJ4bAFB/i4CjpsACAF/4XFxg0875IDJ21FLzAGn1hIBOp8PhWI/DxQOODQ8P866cb+CHL5PDOj2Mx2RaZId1oaqiYoCqHiC1CzhU9AyAS9vzAIIA
obYFwFFTctQmYJV83XNl+guN5SRS+GhMf0NAp4NDADFYPBAAoKa9AbcOAGy0ZQBKPUDWCIBP1wOgv8jXrfMB4AhIAEgXEAdAv+q550oBeE7rLxlwj3YHQFoUADhIhVV58TJM8HWYufq/4Q0UgNqjAK5pXtMDZIez
RgBcWguAoaLT3x8CIFcAHDX6H9VIHLUAMC+KdAEqZemvCTBHQwDQLsBwcCBsQuhJB4BJDQBP8d5+2KljA9BwHiA/nNfyAPBc2awJAJ+OAwAhSn9VABCBo7a5JY78eekwkPj/71r9QGgYSABgRH9NQBSAYbwhxLBs
6iYvvzSKxXiDiBUrbP2RgOYeAJ4GnNfxAAKA2vMAYGvXrk0H4MwzzyyJARQBCQDYd58qN/80olMhCIA1CJRXAsQBQOkn9Vbl1co9wCR4AQ7AihgAehRAvx2cGAOUA4AegA9dZhkAbh1hBIAnn4zMA1gI+A3ezjv1
KwPw3RIA1gcIkPrfWgIANPFJE97LPAFgWAGgGXjDGyQBah7g3XIUMOqHgEPcagOAHiAMgIgBmt2iau1afZEvcxjwAHjSAUC8EJ5lK5zC4cOrAnpbJSoENC853PRu3faT/CwCSGZ99Nl/w1bLd/2BSE0Or1gxuUIC
IAj4jDDjAd5tjwIYGfJ3ASAhBogAgKOAJvJnpQCgRBqA6WlOw7QwCgAvPVzA9dUaAF/vVW7+sHpJp9MuAJKA9WgT67VNlAIwbMcAMm8AGF5hGwBw3XWT1133GX8eYLTCIFANA/Mm8wC98wAWANPTT3KpnzQElAAg
Bafn7JyCtgHYzQwBluISA3ERG5Gd2QCUxwAeACs8AIwHqHxNYNOZwEYxAAfgPh7t8a40CMC6Yp0EYHr6la/kUr9SGBDA2H14K+EgAKtuvdU5a2sXOAA8sRVu2w1Lkm2Ddds22GgP8D+0tIzhGsqFPQCO9kkMoPJ6
GCgJICAIACapB2gyD9BoJrAZAKecUgrAumoA7NZ26627bbMLfAD01jF8KEMAANhskx7gJFTy3ynFhWG5yZ1ENLfSa9agzGuMqbwEYI1jXH++5QBw+8yaNQuaPnOnqQf419zgnHvd/X33XXNfGIBORwGwjhPwyldi
lyAAwC4AXnnNfQiAjOiqACBeYjzA1q3i8S3cF/zt3/4tdC4///M//0d/7vlSAgCuRNAsAYDMqc8BWANXdlGJVV5c87UmaLMGgPAARRyAUxpaGQCddcLAB7yS2BsdAJRVAEAaAPBEXQ+AG9qgD0+cpCU/CczkYg5g
Qkva4U27sybV5CigBQC6eOziUJcKhxraxMQ1wnUGJ4K1/oHrAeCV10yEAehiFgCgexSAYAzA+36xbrUBkJqfpPR3cqUArDhjzZoz1qyYfQCaxgBNPcBEqa2Ta9xaAKDNYaCgwLP4+1f6r0EACAGfKf/5zBv40gYA
xQvcmgLQ9O9L/3/GGWvE0rGbeNwUAN/jBhc8193PAzAXAOAN/www4wLIUGlWAcjoc7adJ9pmJc+Q1k/ttZ+9rcsy9WRf/ZBsbXy0X4ifdTDwk4XrdF6t0brW28jsB+7Kv2e9lwAAMzNiMxNY1fGZrapMpBUAGX1m
ufooyP9KP0v6YHiR1QCsOQPCAAPAYr185jP/y/vpFQCZ9cGZR1g7zxIPPWvafth04T6z2wBkPSNbiqrF1mWqXKTVgVDd0EOv6eO3s9DT0D0PICSdsRYsIMdnTK0ZAoDzu82jqcn/6j7+WddXIeAZXH++PfYegBJc
kJaf6QeqR582bj1n2/weCgAVRANgtXZDgMqvW0cACNXtAoD+n8oAgFY9Y8svvIJ/XKU9D0D+d+9/pQBY9WUMgG1/hUxVAqCJ+LD3P8HMoTjFAxReKwh7AOv3ux6goK3atPKgByjSPUDgnUQ8wEySB5jZ6nQBEQ/g
fpZlHkCof8YKMwqwuoCotQ6A1Wplizet2PRj4RAgDkBhxRLdY4B1JL9OZJJiALulmb9JPVksBvD6fwKAHQPM+AB43i+zYh87NqH19TwA2SZ5gN4AMD8KmO1RQGx+xDphUmLzABynAJxyylayLQHgIm35G8VFTv/m
opDFjo5bNq3MKwlVAttm3QN/wLb9+/dv3LhxDzVZZ4eyIw1tYUP7SkP7yYbGP7T6X7TkL24MwHRlACz9x7MwAPuVbVSmERiwCJgHoCEAv6dNS/x7IYsdnfYJ6FDBowDgBVrjNgBS3f3ENhIj+msC5hYA9udbXnrc
ADBdCsB4zCXIQkt+1He/ZUuWLLEQMP3DPAAEgAWWQV79OZNz67QGwHSoE+DJflIQ7AHGLQCEg9+/3wMATSEw4BAwdwAINbGych8ABguDVV0thVdM2Wl1cJYB+AljPgAhAmIAOPqPO/pv3KiU3yRsiTHQf/9+hwAQ
MecL/uQm/bwFQO7tEnos4gHML3clp+V2ujUApsMuIACAq/+4pb+Q2KjP7bbbbqMIwEGLAAUAXTQA+L/ODgBVu98gALL1awBIWniHOQvAdNAFlAIwbgGg9d+4hMqPAKAJAoRzoAQgADmRPz9CACiefwDU9wDU/Svh
aXfg1mkVAEMA/GJP8qj+457+S6j8mx6+7TaKwH6PgKAHQNu2bVsPPIDzzKbGAFhPIYaFwaoehIRPw7LTzsOOZguAqHmK4pWAPC/+KGgu9iLv8WLrj81cSi/sejSJAC92CbBiAKsL6AkAzkPb2gWgjpUAEAIhHQA4
HpfdHPXaNNzLEISWF4VKAAoJQOH2GL7+t92m1L+D2/XKboNyn4Byebvqf6SW/oSAevIbBI45ACwMgHqXcf3lUS+qA5HlCsbz07gfL7DEjRhc/aGlK/HBNl9vENgUIKApAE9VMTJpoYrmKABKerskCAALAEDeZon8
eHTaJQAdfYEAaCAMGt6oUQJA9b/+ei0/BwANAXj44QABswmANWt5/ADAPACs91mmPz867RJAYwCM+wqxNwCM2wD4+l+P0p+OtlkZL31YIkAJmAcgMgw0zt+4/9Aw0GgcAYCVAsC1zWwCaAxQjIsgsKAA2OcOBgYk
AET/6zdL9bldBoYEcCYsAkD+PdnxAQAzgX/4qbZOuck2BuD3Ah6AxHihPsA6ygGwZ3dEwCdjADHyEz5gWgDgzBqCisoBaP03g/QPoV0mDQFwCdhTGQA2ZwG4iih7VQSAq/xsyVSwvzY5FxAzb34P3QKJAURZoQBw
Z4zw7J+r/+bLQH58N3ibDyCAIyEQ0ATg2cFqALB5AHoCAEVAun49DyCBEF2BP2MoT//KDkDIv5nr/ZC8B4+800vnoYcEAdIH6CtFUgBgaj4g0CEc61HAd77zHanmd9CuAuNZkdMJWg5bzMJLSk4Hm2lgOiFc93Rw
FwAIAmLQp+cB/FjAqq5O/29aQtr/ZZd1+Bv5Btgl3ACA3BAgzhHJCwRcQeGZ6DYA1r/sAfD3lUzrr0vaBkDpfpWdoOVWYWMAvqmMTPZ+s4JFrwaaFtesjSsgEA1/SlgDsInoD4p/4xsaAG6cB0qAPDnoAbD3yF5u
fEfPBrUIwN+7+s8VAGjIZ0/92ieHTEfQPgDuiUCZkFl5/dc4rtMUAH3672Gq/yVc/JO57dq1CwD4xjcIAeLEgHABLgDF3r1FDwH4e0f/NgD4Dvr2q4jK3xHuXXh+r1z/hjkHgH0mkAAgms14J8sKni6mIwA8fIfR
/5JLQP6Tt+0CAxokATg5LM4MBQBAB7B3rx0FlOlfGQDX2gDAbtROqw+6BeM0SBfgiu+fIHYvF2kdAJB5Wrf16WmRVwAUcQCk/nfcAeN+of+uXdvAXs1tFydBEYCzgtoF+AAAPfMA1AGgpnkACHlB6nEEAPt98TUX
FN8FgDoAmP/R+r96G1wyDhd9vHqbJuCyzZIA1Qe4ggIAR56/AFj+n4wCaDlU1r2GMwy0B3tlJ4rbAsA5twtfZgL5p/keAIC88AUKhOmioOEiAQCnf/nwX+q/Y0e2R1wDlm0TBOQwI+C4gG4AHCnXvyUA6p8OFk+g
ATXtREm5SMuSOQEAub6rUOs0SWsApkn7l8w4PcDpD8HwD/UfGNiIp4Y37d+DBHwDxoMeAIFbvnTsEkbvvOXZcQRAeCLYHhTaCLQIwLS+yH8cXb1w/hgDQIsXGAwpAEivMWD3AA8hACej/ps24aTwHbctQQIuUQDQ
PsAD4JfwJ4RA+B47cwAAXeakwbivV6L7deYaANO6z6cAQCwwLkK/Id0VxAHA+Z+Tt23bMbDpYYgHeL+/+XpOwKthONghLqACANvkWnKTpdrWJgBXOeLariBcRweBIRfvXxRSMgxUBqLVB0CcAJLfqFYxwfi4iv3H
SwAwPQAf/W3LNm46Ped9wcknX9LZfNv+gR2v3nWJ1QfMA9AbAPAXZvUB0GMAGgdgODitogTL9ocByPYsuf4y7gkG9uzYdclDd2wCAHaFgoCJBJvjAJx6lTInTS1WJxAEupNA9LJQOx8AANo/K3wCorMEMQBoEDhN
XH+RCMDG2zZ3Ltm25PTNm3acnJ++aX8TAMosJiyrCEA1BMyrTm1obQMgPECetwpASHgXADoIwB6AA7Br4PRdJ2/egwAMEAA2twjAn0eM/XmazREAyi4MdS8PKx8GgguAc4KpANhyFqSdm3U6y6Zjpi8F0OcBcBJg
YD8PAU7es/nkXacP7OJBwEYYB+BUkDkliOz0CICc5S9IAPr7+wUB36wHgGPTzpdF4JRwHIDrCQA7EIAdmzafvmTbJQKAkykAm15oADz33HPdAbBPAPtfC3VrRQEIBHv6aoFvJgIwrb8cMj1uvhGgrwzuBsDApjse
umTXjj0DvOFfBuPAWQUg5wDkFQFIR4C+Jl3/MAEtAxC3JADMVUAg9bj+Moi4UHQ8BMAeRQAB4BIAYD9EgSefvOuSb/AQYKOYC/QBGHhhAKAfNZoSBJZfClZ3KrgCAPqLIePmyyFiJd8NiAMgXACMAzc/BJeEXXb6
w3wUiCGAAuBhAwD/Hx599FGceKq1/0TIcgQg/0SCld0gorv8X/nKqgSjD5t1jzUG4JcTTQPglDsAoODT5MpgDATUdYHj8vLQKADKBcA4YM+S2+6A7wVcv2nTAEwDnGwuCbAAaKT/8wEA+3HDzwUBCF8O5k8O2ZeH
twsAcfAGAPx6qIwBxhUA9OqhPaEgQMwF7tmPXw9fsnFATAM5gwAJQDP9s4j+CEBeGYDuCLj1qwPw3FwEgFwRrC4DNxeETusvizjzAREAcCoICICLRTZu3JPtELNAl3SkAyAx4MCjDe15AMAqqXoZAL6Lt919aKK4
NQC8S8IJAIW6IHzc/VaAZMB8KUT2AfJ0ECfg1Tt27IA+fts2qT/EA3YP0BMAcg1AXh2AcgT82ikAfFuagGDV3ALAiujUt4FIEKgvCFffGHQI2OO4AHlCGAjYBZeD4XVhWv/LLnN6gBcaAKuiQaD/1TD7BBAdHtKT
QW0DQL8iroaFFgBFGIAl8luh6pIAvCqE2za8NlR+OQDngS0HMAcBiCMQquuIHAZguIcA/E2iaQCccil9nk+Tu4LAvQCmC3JTCDkljN8NsDsC+sVAcTpAEnAJXhgG14PC+M/oD98T7ykAOQEgnxsApHkA/8Ivd1rY
vYWcBQCZ7K0BgPleoLoriDwFVIibQsTuJDtuvhqsTwghAbn8Roj8fgjV/3q4UEx9QXguAtDt1nBRAIaTALCycwgAS/Bp9c1g/aWQCAH65gDkukC8MlRcHCwAgO8IXkb0v20JBSCTWsLQLpN5nhZDPVksNo/C8qgs
F6+L6K8AyGcVAKXxt7/tZ4crARALAv0LQtoCwP12CP1uyLg5jsf6yQvk3QHUZWGaAPWlUKnDQ/IuAfpSgCXyDgGPClFRz+XLhcSZSC9fvhzLl4PocAzKMtyL+lnPAPARiNVLBoB4gGHCw1wBIKg/BYAS0E9egwDo
e0OKewPJ+0IYAB7i43/S/uWlAAqALNNCZ0Li5VZD54o/muGPTKtyKInorwHIZw+AYar4cAkAiR4gfMNY94KQ7hInAOB/OywKAKRzerNofX/oTcYH3IHfEEYTt4kQN4ux9Rd3jkbhFQB6wfYtGrrYKwCWZ7rPEPWu
dcwD4NpyK7sVfDfxwb4lrYsHGJ7LAIyX6D9ddrNIvJJ8z8CAT8BmeZcAvC+EsDuo/vKrwXsoAI9m2PJxzXBVQpMYAPCAOjEAcg+AfE4AgGaqDocA8C8MiZW2CkD826Fu8Bd8YgR9PoQmQNwmAk2qL28ZSPTfKJ4f
wpVcLgR9FPv25VggktIFYJEowLrLVfVHewyAQKC8xreGuaR8tX3+sDUo8AH49twBIKB/Tvv7AADjPgCUgE3y9qCb1a2hpD0c0j9rOgyM6E8AyHsLgK2qLfG3xc0o1USQQOVb1sEut4iJTwb1BAA5KRSMBiMEDAQI
uM3cHFIDADePdPWPAZCpQaAc+GVqgDjrAHS3JAAcDzBMsnMKAGdIGEu7dwjxCJA3i0FT4sP8r7xnONU/DAA4fDLwwzhQBgrlABhj16ZZCwAMa82Hv21lXB6+Fcg2fmRMiwBo/YfCAHRCBAz4BCwRt4a+Xt4eVKqv
nx5h6R/xAI/KuD8Tgz0xAJirAJR4AJLlPMh4gRwcPvYANH3u3Q6XAHXDMGkPW3ePl4+OMfrHPIACQHkAGQs+jwFwPMBwWx5gqKE1BsAjYMkSigCVnx9z9Y8AoAd+BoCkGOAYADBsje2szHBaF9DIFnytoflPAc68
J+3qpwZnIQAcAuRN4xUFVH75FDmqf1hWd+D36PPeAwwHRgGYaRGAokA5MYF7KIOl+BpJw/FSAOhjn7NMQxF+9DICsMN6Vqh+bsAS8vSITeYxgnss/VseBs5BAIZDHmA45gHUs6fVI6hFoXqKd1EOAC5SXyK6yijx
C4uA4HPAsyIMQBYGgBKgHg+nAHAfI+fof3wAYCaCSCZ5FED116sSQFAh00WCB5B6F1+zRLcAKIpUD0C6gDIPQAmQjw7SFNjyi3uLE/2Pfw9AB/7DXWMA9bz5wgOgyFI9gGzmX6M+QKe6e4CA4PYT70MA7DD677EQ
2GjLjzWsf6BXAFw7NwAYDnmA4ZIgsAh5AJJOiAEK4gG+9jU3Hii6AFB9FEAJ0E+I9gHQPiI73gAITgQNdxkGRroA1d36AHSPAdoZBdQFYIcU13pWvADAeaa89f63HeceoPfDwC1g+7Rt2UIK3OQWtxq3P2loyxva
9ob2jw1toLblOWwebGj/qqEt2BIkgGQ8Fiz9980D0OE69g8MnFBZf05APlcAcAkoB4Dof8wBOIsbkwv+MHYWGiNlInWWPgSLzMSlZbAwBokuHiAbEBhUA0Ccb3QFZbAyhgkGC6RlmUyWA8Ar6oSwJADCBNgp/rs8
/ecUAEpwUWaXq7ypf1Y3ABgr/hG+1FhKwAC0/ccfBx9Q3QOEAChg5X8VxC9gKQp5AHJJABQ2AEUSAFtKAZD6IwH2K5oC0DSIEo2d6VUrK71BEACsmwiA2JcAkA08nmWP14kBogAwbPEov271/ADkeweA4+E9APTv
s6u/saFVEfujH/XTWlDHA7jt3wNA1vqRqMHH/SP4wzdR40o+nvX3P169Dxgo8wCy9aMHqAAAVZzhNzWrAGARoFNiT08iWpWFjIdrWIsAhLoA2fdrT0BaPY0BygHgtboCIPTHQKA6AQMeAEz0+yg2e7CwYoDKABCH
EANgXykBau+cRyYdRm39JQFG0q9/3Wwj1vFTZzW0uLQ/UsBS4LYEAPD/j1cfBAgCBjwAHoQ+H1e+4I90AbqsbQBCBLgAbHGvJNh3bACIxAA9AiDJeAD4uBgH1rOWh4HE5yfGAHZYTwiAnZwt2iciAOIJegFA/SAw
ZCogpK6/JwAkWmy2oPV5gDoAOCM7WWDNGJqgcIul/9wF4KyzSEzA6gEgP8EWAOC9fcY3nSQPID7yWQXAHdzt2+JNGvvzwS0CYDt+pxugsV8FD2C8wFl1PUBrAPBwD2YL8v4KABTNAUgZBXinAYTA4j08Ikx3BK78
PN8mAP18aQ0AywPU7QK66p8KAMtyiBbzWQZAb2FhsJYAQBGg8msEXP2xbmtdQL+z53bnnXLbiY8LymIADQA75gDkOY4W/T4gqKq6jioBgL9yDRQnCbIVc4lO9QX79gUQcORXCFj6y6qtxgAzM2KV2ztnuAEAuLeO
z8oooNPp8E+Ob0vqfDjNpP4fztwDcWnTnICnvjCaNgD8FcwklAIgdKX6FwX8SAICpwN7CUCGwmdfOSYAgPoKANbJGwKAswX5h0/wDjwRNQDgia4WAaBw0kUUAD+sc9t/QXyAK78BoChgLeTepA8fFmmT0Un+QvZG
1ef3U4FnZooivJ8tANQNSgACeZuKZgBw+fMP9384FQD+WT/BP7Y2AQC/EAHAYcD3/5oAV34CACor9mKRZUr0wyqpjiIAzAr6jMh3foUKDh1BFIB3NrAYAJ0AAHkTAKAXCJY2av4eAH+lr7Ry07AUuA0DQCDISgDI
tji2LwoAafSShgAAb2R91GbQ7H1RmD34AdgT6wUAHc/kudtEAPJcbbpbywBUtgWOniUOAAmgdQteuUj1AIoAB4A3aiX7IwAoMBQifX29BoDF9A8RENQ/zy+ETQMAnsBRwOwDIEPAbgBIX1HwxYsBtAfQQlvxgILE
A0DIC23c3qvyEgAYg5Xp9Z0sQfssQwD+s2edqAPIWe7VDgGg7i3QBADlBBgsDNbuALzWk/e1JdK/NgJAXH8dBWgrms8EUjH7hej2asseBuCdSnT2TpFLIeCdWRCATgkA3FIAyNsEgAdxT4gR/Cx5gCoA7GsLgK9/
XcvL168bAD760b5OdwCY1h5X9AIp+icCkFcDQBFwYV0AxEygGAVIAJ6A+L0nAIQmgeQEQFHouQCZrAiA6gqqAsAj/swAgOVZX9+dd8Y9gBSe+IC6HqCLA/AICIl6odC/IQBCbxR+dgDoMgisA0Chw8CkLqBPRPp9
d8p9n+r5cY8AOGMAAwCNAZIACMcAna4A5F0BuPDCDyXrnwQAxgC9B6Ao4KcbAHsd6wpAkQqA8ALSFyRb01FAVQeQAsCHHnkk/1AiAAtDJobvMg1LgdtQ1VY9QJHgASoBcLiKB5gLACQ4AIeAD0cI+FCa/mEAKljr
XcBeAID/l672WFQHgKQYoL61CwCrAcCFH25icwgAJWnpPMC+KgBUHQZSy0pyNgDNrHIP4AJw4YVVJv6SARgBmzUALEn1MMA7IaRiwN4DgAGfXzKjjALwWwGrCUBKD8BsAi4EAC48EY6cWMdARHyEaUD/kRGvfKFb
vzEAez3LfAKKR9wTwscYgGK2AOA9WF7qAi7k0V5+4YVNAJAPsY0AMBHWX5W3DYAVBsrRv5oPcAeB7QLgNm3l+Gl5AID3vrcJAO99bzkAGI13AYAT0AgA/RhjG4BfBwv4Bqd+uwB4pwMLMh0ExXu9mLFlAApbaKe8
D98PBaCDADD2W7CoPWMsQfysOwDydGoZAB/60CMfaqD/iQvJg6xtAAq+BHyDU79NAOhcUBY8GWzVanMqOAZA4QCgjtoegAEDAgEJQor+7QDwyCMSgHr6n2g9yjzsASwC3PqtAWC59sg1gX5VAcCf1APgT+wYQLVu
19WT8ggAqLnYQOtPAyDBA2QpHgAAqK+/DcARbQDA/9UAmPIjbv2WAHC79uBVwSb0cwD4jXoA/EYgCNSt3nH1sbSMAWj7bwUAc4O1LjGAkLG2/jEAjlgeoASAn21oC7wmLRQOfS+ARv+9ASAjAMRF97sA2fKZ9ARJ
MUAGfYALACPi61vsJQDQxdBBhL1EDADEcGI2ANjny7/XfC3Q2F5n/NcDAMDPF4UPgC6nALziFa2MAs6j1gnfScsFgL4kTX8ufiRODADAKx6RjigZgNeWaPzashKcCNqtbB/Rdq8tv1ac/H3IfpxbXQDgtZPEQFmS
cLLcOph+BYehM/mKV2BRqwCcl3UngFn6pwGgLhEKAwBX7hKhsSbK/8VOMw/AFf3Zk7p5gN2u7TVNfZ/5WqDkYsK12QWApk+YnD0AsqgDSPYAMQCOhByAAuCLX3T1P+LWL9d/9+7qAHA/oPR39hMhaw0Aruwkb9oe
AKT8ox81AEBaANDM0gDIGgFwYlz/E4miR1wAAIFfd/R367fvASQCHgATEz0HwGnmjh/gonO37wDwive+91cTLcUDpBBwXnUATozqf+Ldd98tP8m7pVEAJia+qMu1WfW7BXn1ANi9b68LwMQcAID3+yfQLO8GZg2A
rBEAJ0ZnCrSikIBowAHA15/U7x0AEApYAEzMBgDCbAAyWu5wIrqAVgHoTsB5tQCIzhQIGW+91chLAaDl1Ex5zwDYTYZ9cfl7AUBhpTNaDqbiBAIAbzd886uQMPtuAMip4PMqEnBeTQBOTAYACLj7btS/rz4AP+Fa
ZQB2GwAm5hIAjqEHQN2Z0F7uEzxAFgaAlRLgVl/pW4ev/StXnrAyxQIACCuKu/uOLQC7DxgrB6C/HgD99jBQf5fRBoCWlwHADABhAsJTwedVcAHM1/+8oKqZxCAdAOz9Hf3vBgKOGQAHXCsDAKyi+GDuPEAQBmM8
BPQqnhDyAGECAvoHASjrBM5LAuCElY8/Dj6giQeIA8BuZikxgDN7WS0GOBC2UgDSIdDV4wAETc79xbsAFQOwFA8gzwWcV4WA85IAyFbC7SBWNgQAtxQA5SHAV6QEgUn6BwE4ELcuAID9RqlZVfNqAMS7gBZHASUI
BGuGRMXbwST2AREACglA390eATczVvQUgAMHqhDgAVACgVutLgCv59YWAP8SNujxddcvduGKUf0xEOhut6PdeuvtthUF7vr6SBljN3PxeQ9A67cPwIEDlQgIAhCAIFTl43UA4NojAJKBHgGACFCLVQvpn/EQIHEQ
sPL2oEn9fQLwni+0ZtsAHOhuiQAQCGKHawBwghIe9yc0PxfwLyXWVf0wACB/agxYEQBP/xIAfjZFfxeAAweqElAKQBerDIAMA/l/pEt6CUCKraxneq4gqGw0z25nJsvaB+DAgcoEzDYAvOGD+rlwAXMBgDxfKTeV
TM4V3N7QGgNQzFsjWwmfr9hUMjVXcKzf/zwAjQFQl/tUbP9yrmDuACCf8F3Ip39bD33Wq3gseRF4Crh5cnDhPDtcP1FY/YXAq5y/o545rP6m8wxi+h7t19Mnlju/x/ob9J3ohysXmX4H6k3TfLjeSu1mq3kANVcQ
+DTIJ63/oywLPnu9xDLzqWdF1h2A4FO/s8wu04+lLfmrzu+g5UXktVlgMeVFME9/k/3+nLLg7y8oAKV/vey3QPnKlQ30544g9mkYZPV/VVH/rMun7gGQxQHICgeALAWAzCnPogDoB9+bdmZafGHYdz1RCACnvbqe
RL+zzHZ9WSn+8XorJQFV9VdzBRHpMhuAIqsMQKafGF36ynIAipgHyFI9QFbNAxTOqzLTeVC3lugB7L+eBX1Tcw+ABFQcApi5gjQPYP1rvfEApTGAeRq5LMtKuDO/xfxh05cVVQGgfVjmt0uHLysGcAGwopMsGEEQ
z+V6snC9PwXL/7S2lcQAVmRTqwvIsvQYYN7qWYLGea42SQDMDwOPMwAgQhCbP71wDgIw09CWz5JdLM0t37nzOmE7q5h5TR6yL385T7WLGlp/Qzvc0NoF4GJfuGcrqRwtGh2NEABizsy0C8CX8WcegBoe4Nmm7Txc
PCoMARjtgQfIatk8ALW6gPtDhWOlLxkdjRPQBgBZVpeAL395HoA2bGxsUezQ24n+AgG+tQDQBm9H7FWe7lWOpgQAWW378rwHmGnW6QtbxAFYxEK9wNvBRkfh5DfIzzMXIwemxj33gIyXXy4BGONpsb2c58eWLsXy
Mb2V5ffcs2jRzp1w1AXAzKGYPJk58DqBFzwAUS+7eHGSM+bef5EG4CBfXPkFAgIClbYBWLp00SKQdecYt3tmZi4f42mOwY18vxTL+X4pAMArKwAgwQFY6gFAZprsvMzMA5AEwOJE/XeC+zcAHDwYkB9l10XLvS4A
m7ls4ffcA3u53kjSCgBdE51GAIDCAUDNwoUAmO8CIgAsTtL/sAFguQ3AQUd+FF4BoI1JAIysvPVfTkSnMGC5EF0AcOONYQAqeYDjPgjkf6EqAPcL/RerTIoHgDgA5TwozMgv/b5EwAZAdQHYC6hWfjkR/x7S+qF8
bOxyWZO/hAPAf8IAFD4A+pz8C6kLkH8jEYBPfepTpv0vTh2Q6RGACAJRf9Ps4ZJ85nuC5W4QaAAItX5dLvuLMQBgbAydQLNh4DwAlgf4lNE/HQA1B8C08z9o6e8S4AAgPDkX1AHg8ggAor5+1fxEUHUA8A6OIQCo
/hUAoD260/enAcB/oCMYw2HgUoj5L+fOHscC0MxhDICjA3y7vLLYclcAfYc3CZw6DSzPF4REZRGrCoAirQoA6u2llpcCcOWV/C9ceaULQKwLqKz/7R4ATuAXAoAQcLsIAlVzlgBg+6fBnoj/xds1MwJi7LC07mkA
VfF4BuBKZSUOwI0BFld0ABYAXuQfigEcJ2CkXIrzACD92BiWcD8g/Lzo7sfQdHkYgNQTgdpVHMcAXHllkIAYABdTB7D48M77efv+hyoAvD1kdBQQRMA486UwyuM/Ii2nelgXW5rs619wAFx5ZYSAkmHgLbfcUtcD
vL2ieUGgntsRaTk66AbAzmRfn9gFdPuDvQTAfY/dylsDwJyJW9wVgOsCALDK8hsEhCf3AZAenrFDvISvOw/xo3x/OaZ5nUN4dGeyr08MAl+QAPj6xwBYH/QAb69pEgDh8LkrENP7Ii37BcYWLQIAli5FAJYCADfe
iAAshaNLk3194gUhxxEA8MTqQmySu4DFdYPAl1U3JwiUU7tL7WE+9wA8jQBAy18KaQ6ATFsAdPH1L0QAtJW4AGtmv34M8LKXRa6gf9mrwkYAoHM7ohcwfQEHIGwMjjB2T7KvTwCAJVo3AGIzT1UBiFlvAJBDgPXr
19eZCKoNANdaTASJrRgI6OHAPVxmXuEQTx/izuEQlGMChbgxCYD0awKPMwDSggAXAI5AKwCIjyoJACfy5yVj6sTfPRgESpe/FINAEQXy310AADvrXQp6HALgDO/rA7C+Wh8gn5DoA4DDAwQgf1XW/6q84wIgXihE
p/6fDgwBgLExOgrgwcDQkPEAO+tdDH48AmBk16k/dgAIkeB1Aalh4Pp0ADpZ/1DOK0UAEKcDxChAZ2Wn0C0GWJo3NBeA/8ZNCf0fuKn0/+YG+5O4pQSBKeKXAQB/qwoARQiAArUvDlcCYH0XF/Br1T0AADAysnr1
ain+0aMGgMAJPlqiRgHS88MYYWgIJwHALcwDcHjB+4QVhdiDxjr1x4WmwDlozI8BuB3ETWtdAAKwWgNwlBsFoMwwBthJV5pJmQl8gQCgzAbgShwBlAIwRcwAcBA3UwkWBUAHgWLSZzV/46u1/kePKgDC33jD5w7i
LAY7xLd0LYaG9u7dKzI8EpwHoBQAbTUBkJd4JQGAekeHgQDAq0oAMMGslfdigKEhBGCvDARm2gagjSCw7kSQ+3cUCK6VAfA+qrYDQEj/IAAHA3bsABCNfeYQz6H8SADm4Og8AN0BOJwKwFQJAAdTAAjcb0nPA2gA
7BigGgCFAICXzANQAoCyqh6gFICD3QAgn2oIgA/wRaJw9Gj+Kj8GWLQoEAzYMUBhAMCSeQCSAbBigXoAaAIWNwUAnIEC4KRyIzEAV/wQEnAIVxEDHJJPA4VPKsfPjGGS7xgpY7KaPJ7L8h6fDKpzUWi3QNC7IKQx
AP/gE3DwYFGINQDAYkv/KfmlTw7AqBZ9NAkA8cLuAPCtXHmrP2lI5/gqAUBB8w0bcrZhA6Y34LoByngR7rEelsljG0TZcQeAGveFAXhfuQeY6uYB8HA9AIzVBaDAfQgAFBQTIs0VxxLV+Jn+QDfgKuocnx6goL7g
j3UQmAhAOQGLff0NAJWtugfwARgbCwKwQezRN2BDl13ABrpsOC4BKAIAhJUvAyBEwGJFAKn9a9QDRE4Hy3901PnH0wEoMRMDbBAdP2oupGfSE2AckG+gAOSyvO3LwkXUylhMbDgGdbp9MSRlAqhtAK6bmrq4lABR
5jmAWQDA8wAmy9hJ4qMBfaFJbxBpkd0giuReVBNLLsuPQwDscDABAG/gtZia5fuRAKxznameCAB8LPjByPoagMfKjQPAt3SlWcYea3MYOA+AT8BihwevdhoATH8uo9noUKcTBuAcsK4AzMyEAEBXj8M7mSZDP2t4
SIaFLxQADlcDoOgtACUeIAxAaQxgzgXAEHCDHOht2KCHeWrIp4aHYqio+oR2vxzaFgDdLgTtsQeIExDQvzIArH80zzIfgE/CCibTlbsAiO104GcauSzTx2SgmM8DUAJA0ToA/epjgbvFdCAkTAagPEKwATAeIFfD
PDoslB4gpwTMA1CkIiBmB2sCsHr1atg9+fYnn+QA8GjS6wI+qQH45GMVLADABisGUHk9BNygh4XzAMQB8BCIVUsHAAh4khuvfZDv3GHgJ/kPGKZKbdEikjEf0QYzzBNDvw1m6LdhgzMEjHoA+J/UPpbuBkCZpQJQ
9oXQBAB+ImRxAP6hCwOQ+ali7dq1FQDoCHMA4CVPCg68eYBPLhrDpZv+trU9DHxhApBia4VFAXCvB7EAWM1T2AcgAE8ODQ3NA/A8A2CtsUQAsBwBYAgAJjQAgZlACcBJ8wBUAQAqgJDQ2mAPFyBEAAjUe9/7tqfZ
Wmr0QAoA/QoA9AD9dQAYG5slAJoGgSnW6k2iwgC8L/jP1gdg7doYAaNicqcLAP0KgFE8KSAAwPt0zTUPcLwA8L5WAVjrWVUAPsAXA8Av9f+SAoCM6CQAjz1Waxj4QgYAzteAsLAHYWEf+mdD9WoCsNZ0AdckBIFB
APgrrxmdB6AhACFR4ReH1A/Vq9YF0FQtAISFAZAnmHV+ZuZ5BsAxuVHk7ACw3er4aeYaYV2vB+j3rgcQLywB4HnnAeYUAAcT3H8FAKJ2TUObB+AYA7CzoY02tKbPzXvBA2CJzg2+NxEKAmP15gGYB0DZ+efvPB93
58tVFYu8OC7TFgBZBhux539G5EWRU57JtHpRCICZAu92UcyIjPm6sPne2DwAlQE42B2A8731fOuALjvf9QCZtYzK7ahOYz6z81nUA4jbXQjtJQYyPe8BegqAFvl8s9oAKE+wM+ABaOumHgDLFQBqVTSkAyDugTMP
QDgIDInvIBCFZKdFgOsFPAAiHmCUtP40D6AICHcBvgeY0el5ABIBiIwOogCIVn++WalnIDFAFwAy4+BV2ngA0lXEPYCKAaQnmPcAswTA/ChgHoB5AJ53APx/XchSzzjMIaEAAAAASUVORK5CYII=""")
ART_MARK = hashlib.sha256(ART).hexdigest()[:8]  # new pictures get a new address, so phones can keep the old ones for good

# A one-button game, drawn in the same pixels as the board.
GAME = """function flap(cv, over) {
  const g = cv.getContext('2d'),
    C = { y: '#ffd640', w: '#fff', k: '#3a1c5c', o: '#ff5c4d', p: '#ff82be' },
    B = ['...yyyy...', '..yyywwy..', '.yyyywkwy.', 'ppyyywwoo.', 'pppyyyoooo', '.ppyyyyoo.', '..yyyyy...'];
  let y,
    v,
    ps,
    n,
    on = 0,
    dead = 0,
    last = 0,
    left = 0;
  const reset = () => {
      y = 26;
      v = 0;
      ps = [{ x: 70, t: 22, d: 0 }];
      n = 0;
      dead = 0;
    },
    R = (x, a, w, h, c) => {
      g.fillStyle = c;
      g.fillRect(Math.round(x), Math.round(a), w, h);
    };
  const step = () => {
    v += 0.085;
    y += v;
    const s = 0.55 + Math.min(n, 30) * 0.012;
    for (const p of ps) {
      p.x -= s;
      if (!p.d && p.x + 9 < 14) {
        p.d = 1;
        n++;
      }
    }
    if (ps[0].x < -12) ps.shift();
    const e = ps[ps.length - 1];
    if (e.x < 36) ps.push({ x: 68, t: 14 + Math.random() * 26, d: 0 });
    if (y > 50 || y < -6 || ps.some((p) => p.x < 22 && p.x + 9 > 14 && (y < p.t - 9 || y + 6 > p.t + 10))) {
      on = 0;
      dead = 1;
      setTimeout(() => {
        dead = 2;
      }, 500);
      over(n);
    }
  };
  const draw = () => {
    const s = g.createLinearGradient(0, 0, 0, 64);
    s.addColorStop(0, '#5cd6f0');
    s.addColorStop(1, '#bef4ec');
    g.fillStyle = s;
    g.fillRect(0, 0, 64, 64);
    for (const p of ps) {
      R(p.x, 0, 9, p.t - 10, '#ff5c4d');
      R(p.x + 1, 0, 1, p.t - 10, '#ffaea6');
      R(p.x, p.t + 11, 9, 64, '#ff5c4d');
      R(p.x + 1, p.t + 11, 1, 64, '#ffaea6');
      R(p.x - 1, p.t - 13, 11, 4, '#ff826e');
      R(p.x - 1, p.t + 11, 11, 4, '#ff826e');
    }
    R(0, 56, 64, 8, '#ffc46e');
    R(0, 56, 64, 1, '#78e6a0');
    B.forEach((r, j) =>
      [...r].forEach((c, i) => {
        if (C[c]) R(13 + i, y + j, 1, 1, C[c]);
      }),
    );
    g.fillStyle = '#3a1c5c';
    g.font = 'bold 9px ui-monospace,monospace';
    g.textAlign = 'center';
    g.fillText(n, 32, 64);
    if (!on) g.fillText(dead ? 'AGAIN?' : 'TAP!', 34, 14);
  };
  const tap = (e) => {
    e.preventDefault();
    if (dead === 1) return;
    if (!on) {
      reset();
      on = 1;
    }
    v = -1.25;
  };
  cv.addEventListener('pointerdown', tap);
  cv.addEventListener('keydown', (e) => {
    if (e.key === ' ' || e.key === 'Enter') tap(e);
  });
  reset();
  const loop = (t) => {
    left += Math.min(60, t - last);
    last = t;
    while (left > 16) {
      left -= 16;
      if (on) step();
    }
    draw();
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
}"""

GUEST = """<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Put it on the wall</title><style>""" + STYLE + """</style>
<main>
<h1>Hi! Put something on our wall</h1>
<p>Send a picture, play along, or beat the high score.</p>
<section class=c id=pg hidden>
<h2 id=pq></h2>
<div id=po></div>
<div id=pd hidden><canvas id=dc width=32 height=32 role=img aria-label="Shared drawing. Drag to draw." style="width:100%;touch-action:none;margin-bottom:12px"></canvas>
<div class=pal id=pal></div></div>
<p id=pm role=status style="margin:12px 0 0;font-weight:700"></p>
</section>
<label>Your name<input type=text id=who maxlength=10 autocomplete=given-name></label>
<section>
<h2>Send a picture</h2><canvas id=pv width=96 height=96 style="width:100%;margin-bottom:12px" hidden></canvas>
<div class=row>
<label class=file>Choose picture<input type=file id=pic accept="image/*"></label><button id=sp hidden>Send it</button></div>
</section>
<section class=a>
<h2>Say something</h2><input type=text id=msg maxlength=60 aria-label=Message placeholder="Best house ever!"><button id=sm>Send message</button>
</section>
<section id=es>
<h2>Make it rain</h2>
<div class=mj id=mj></div>
</section>
<p id=out role=status style="font-weight:700"></p>
<section class=a>
<h2>Two truths and a lie</h2>
<p>Write three things about you. Everyone guesses which one you made up.</p>
<label>One<input type=text id=t0 maxlength=40></label>
<label>Two<input type=text id=t1 maxlength=40></label>
<label>Three<input type=text id=t2 maxlength=40></label>
<label>Which is the lie?<select id=tl><option value="">Choose</option><option value=0>One</option><option value=1>Two</option><option value=2>Three</option></select></label><button id=ts>Send it</button>
</section>
<section class=c>
<h2>Beat the high score</h2><canvas id=gm width=64 height=64 tabindex=0 role=button aria-label="Flying game. Tap to flap." style="width:100%;touch-action:none"></canvas>
<p id=top style="margin:12px 0 0"></p>
</section>
</main><script>
""" + GAME + """
const $ = (i) => document.getElementById(i),
  say = (t) => {
    $('out').textContent = t;
    $('out').scrollIntoView({ block: 'center', behavior: 'smooth' });
  };
try {
  $('who').value = localStorage.who || '';
} catch {}
$('who').oninput = () => {
  try {
    localStorage.who = $('who').value;
  } catch {}
};
const post = async (u, o) => {
  try {
    const r = await fetch(u, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: $('who').value, ...o }),
    });
    return await r.json();
  } catch {
    return { say: 'That did not send. Are you on the house Wi-Fi?' };
  }
};
$('pic').onchange = (e) => {
  const f = e.target.files[0];
  if (!f) return;
  const m = new Image(),
    u = URL.createObjectURL(f);
  m.onload = () => {
    const k = Math.min(m.width, m.height),
      g = $('pv').getContext('2d');
    g.imageSmoothingQuality = 'high';
    g.fillStyle = '#fff';
    g.fillRect(0, 0, 96, 96);
    g.drawImage(m, (m.width - k) / 2, (m.height - k) / 2, k, k, 0, 0, 96, 96);
    $('pv').hidden = $('sp').hidden = false;
    URL.revokeObjectURL(u);
  };
  m.onerror = () => say('That picture could not be opened. Try another one.');
  m.src = u;
  e.target.value = '';
};
$('sp').onclick = async () => {
  const d = $('pv').getContext('2d').getImageData(0, 0, 96, 96).data;
  let s = '';
  for (let i = 0; i < d.length; i += 4) s += String.fromCharCode(d[i], d[i + 1], d[i + 2]);
  $('sp').disabled = true;
  const r = await post('/guest', { image: btoa(s) });
  $('sp').disabled = false;
  if (r.ok) $('pv').hidden = $('sp').hidden = true;
  say(r.say);
};
$('sm').onclick = async () => {
  if (!$('msg').value.trim()) return say('Type a message first.');
  const r = await post('/guest', { text: $('msg').value });
  if (r.ok) $('msg').value = '';
  say(r.say);
};
const PC = ['#1e1034', '#fff', '#ff5c4d', '#ff9632', '#ffd640', '#6ed264', '#26c8c4', '#466ef0', '#a05ae6', '#ff82be', '#965f3c', '#d6966e'],
  PN = ['Eraser', 'White', 'Red', 'Orange', 'Yellow', 'Green', 'Teal', 'Blue', 'Purple', 'Pink', 'Brown', 'Tan'],
  MJ = {
    heart: '\\u2764\\ufe0f',
    laugh: '\\ud83d\\ude02',
    fire: '\\ud83d\\udd25',
    party: '\\ud83c\\udf89',
    star: '\\u2b50',
    pizza: '\\ud83c\\udf55',
    dog: '\\ud83d\\udc36',
    wow: '\\ud83d\\ude2e',
  };
$('mj').replaceChildren(
  ...Object.entries(MJ).map(([k, e]) => {
    const b = document.createElement('button');
    b.className = 'q';
    b.textContent = e;
    b.setAttribute('aria-label', k);
    b.onclick = async () => {
      const r = await post('/play', { do: 'emoji', emoji: k });
      if (!r.ok) say(r.say);
      else $('out').textContent = r.say;
    };
    return b;
  }),
);
$('ts').onclick = async () => {
  const r = await post('/guest', { truths: [0, 1, 2].map((n) => $('t' + n).value.trim()), lie: $('tl').value === '' ? null : +$('tl').value });
  if (r.ok) {
    for (const n of [0, 1, 2]) $('t' + n).value = '';
    $('tl').value = '';
  }
  say(r.say);
};
let G = null,
  ink = 2,
  cells = [],
  last = null,
  sig = '';
const dg = $('dc').getContext('2d'),
  dot = (x, y, c) => {
    dg.fillStyle = PC[c];
    dg.fillRect(x, y, 1, 1);
  };
$('pal').replaceChildren(
  ...PC.map((c, n) => {
    const b = document.createElement('button');
    b.style.background = c;
    b.setAttribute('aria-label', PN[n]);
    b.setAttribute('aria-pressed', n === ink);
    b.onclick = () => {
      ink = n;
      [...$('pal').children].forEach((q, k) => q.setAttribute('aria-pressed', k === n));
    };
    return b;
  }),
);
const at = (e) => {
    const r = $('dc').getBoundingClientRect(),
      f = (v, s) => Math.max(0, Math.min(31, Math.floor((v / s) * 32)));
    return [f(e.clientX - r.left, r.width), f(e.clientY - r.top, r.height)];
  },
  draw = (e) => {
    const p = at(e),
      q = last || p,
      n = Math.max(1, Math.abs(p[0] - q[0]), Math.abs(p[1] - q[1]));
    for (let k = 0; k <= n; k++) {
      const x = Math.round(q[0] + ((p[0] - q[0]) * k) / n),
        y = Math.round(q[1] + ((p[1] - q[1]) * k) / n);
      dot(x, y, ink);
      cells.push([x, y, ink]);
    }
    last = p;
  };
$('dc').onpointerdown = (e) => {
  e.preventDefault();
  try {
    $('dc').setPointerCapture(e.pointerId);
  } catch {}
  last = null;
  draw(e);
};
$('dc').onpointermove = (e) => {
  if (last) draw(e);
};
$('dc').onpointerup = $('dc').onpointercancel = () => {
  last = null;
};
setInterval(async () => {
  if (!cells.length) return;
  const c = cells.splice(0, 400),
    r = await post('/play', { do: 'paint', cells: c });
  $('pm').textContent = r.ok ? '' : r.say;
}, 700);
const party = (r) => {
  G = r.game;
  $('es').hidden = !!G || !r.on;
  $('pg').hidden = !G || !r.on;
  if (!G) return (sig = '');
  $('pd').hidden = G.kind !== 'draw';
  $('po').hidden = G.kind === 'draw';
  if (G.kind === 'draw') {
    $('pq').textContent = 'Draw with everyone';
    if (!last && !cells.length) [...G.grid].forEach((c, n) => dot(n % 32, n >> 5, parseInt(c, 16)));
    return;
  }
  const s = JSON.stringify(G);
  if (s === sig) return;
  sig = s;
  $('pq').textContent = G.kind === 'truths' ? (G.name || 'A guest') + ' says... which is the lie?' : G.question;
  $('po').replaceChildren(
    ...G.options.map((o, n) => {
      const b = document.createElement('button');
      b.className = 'o';
      b.textContent = (G.done && G.lie === n ? 'The lie: ' : '') + o + (G.counts ? ' (' + G.counts[n] + ')' : '');
      b.disabled = G.done;
      b.setAttribute('aria-pressed', G.mine === n);
      b.onclick = async () => {
        const r = await post('/play', { do: 'vote', id: G.id, pick: n });
        $('pm').textContent = r.say;
        look();
      };
      return b;
    }),
  );
  $('pm').textContent = G.done
    ? G.kind === 'truths' && G.mine != null
      ? G.mine === G.lie
        ? 'You got it!'
        : 'Fooled you!'
      : "That's a wrap!"
    : G.mine != null
      ? 'Your vote is in. You can still change it.'
      : 'Tap to vote.';
};
const look = () =>
  fetch('/party')
    .then((r) => r.json())
    .then(party)
    .catch(() => {});
look();
let beat = 0;
setInterval(() => {
  if (!document.hidden && (G || beat++ % 2 === 0)) look();
}, 2500);
const top5 = (l) =>
  ($('top').textContent = l.length ? 'Top scores: ' + l.map((s) => s.name + ' ' + s.score).join(', ') : 'No scores yet. Be the first!');
fetch('/scores')
  .then((r) => r.json())
  .then(top5)
  .catch(() => {});
flap($('gm'), async (n) => {
  if (n > 0) {
    const r = await post('/score', { score: n });
    if (r.scores) top5(r.scores);
  }
});
</script>"""

HOST = """<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1,viewport-fit=cover"><meta name=theme-color content="#3a1c5c"><title>Party wall</title><style>""" + STYLE + """
/* every tab has its own colour, so you always know where you are */
body { background: var(--bg, #ffd640); transition: background .25s; }
body[data-tab='party'] { --bg: #ff9d8e; }
body[data-tab='plans'] { --bg: #6fe0da; }
body[data-tab='photos'] { --bg: #ffb0d6; }
body[data-tab='setup'] { --bg: #c9bcff; }
main { max-width: 620px; padding: 16px 16px 130px; }
#lock { max-width: 420px; margin: 12vh auto 0; background: #fff4e0; border-radius: 28px; padding: 26px; box-shadow: 0 8px 0 #3a1c5c33; }
h3 { font-size: 20px; font-weight: 800; margin: 0; }
.n { font-size: 15px; margin: 10px 0; }
.head { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin: 26px 0 12px; }
.head h2 { margin: 0; }

/* the player: what is up, and the buttons you need most */
#deck { display: grid; justify-items: center; gap: 14px; background: #3a1c5c; color: #fff; border-radius: 32px; padding: 20px; box-shadow: 0 8px 0 #1f0d36; }
#screen { position: relative; width: min(100%, 264px); aspect-ratio: 1; border-radius: 18px; overflow: hidden; background: #150925; box-shadow: 0 0 0 6px #150925; }
#im { width: 100%; height: 100%; border-radius: 0; }
#screen:after { content: ''; position: absolute; inset: 0; background: linear-gradient(#15092566 1px, #0000 1px) 0 0 / 100% calc(100% / 64), linear-gradient(90deg, #15092566 1px, #0000 1px) 0 0 / calc(100% / 64) 100%; }
#say { width: 100%; text-align: center; min-width: 0; }
#say h1 { font-size: 30px; margin: 0 0 4px; }
#now { font-size: 15px; margin: 0; color: #e3d6f5; }
#top { justify-content: center; flex-wrap: nowrap; }
#deck button { background: #ffd640; color: #3a1c5c; box-shadow: 0 4px 0 #b98f00; }
#deck button:active { box-shadow: 0 0 0 #b98f00; }
#deck button.q { background: #fff; box-shadow: 0 4px 0 #a99bc0; }
#stay { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 10px; margin: 0; }
#sun { display: flex; align-items: center; gap: 12px; width: 100%; max-width: 300px; font-size: 15px; font-weight: 700; }
#sun input { flex: 1; min-width: 0; height: 44px; margin: 0; accent-color: #ffd640; }
body:not([data-tab='scenes']) #deck { position: sticky; top: 8px; z-index: 4; grid-template-columns: 56px 1fr auto; justify-items: start; align-items: center; gap: 14px; padding: 10px 12px; border-radius: 24px; box-shadow: 0 5px 0 #1f0d36; }
body:not([data-tab='scenes']) #screen { width: 56px; border-radius: 10px; box-shadow: none; }
body:not([data-tab='scenes']) #screen:after { display: none; }
body:not([data-tab='scenes']) #say { text-align: left; }
body:not([data-tab='scenes']) #say h1 { font-size: 18px; margin: 0; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
body:not([data-tab='scenes']) :is(#now, #stay, #sun, #pow1) { display: none; }

/* pictures from the wall */
.pic { display: block; aspect-ratio: 1; border-radius: 12px; background-image: url(/art.png?v=""" + ART_MARK + """); background-size: 800% auto; image-rendering: pixelated; }

/* tiles: the same shape for tools, scenes and photos */
.tiles, .scenes, #ph { display: grid; grid-template-columns: repeat(auto-fill, minmax(102px, 1fr)); gap: 16px 12px; }
.tiles { margin: 20px 0; }
.tile, .scn, #ph button { position: relative; display: flex; flex-direction: column; align-items: stretch; justify-content: flex-start; padding: 6px 6px 10px; min-height: 0; margin: 0; border-radius: 18px; background: #fff4e0; color: #3a1c5c; text-align: center; line-height: 1.15; box-shadow: 0 5px 0 #3a1c5c40; }
:is(.tile, .scn, #ph button):active { box-shadow: 0 0 0 #3a1c5c40; transform: translateY(5px); }
:is(.tile, .scn) b { font-size: 15px; font-weight: 800; margin-top: 7px; overflow-wrap: anywhere; }
:is(.tile, .scn) small { font-size: 13px; font-weight: 500; margin-top: 3px; overflow: hidden; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.tile.hot:before { content: ''; position: absolute; top: -6px; right: -6px; width: 24px; height: 24px; border-radius: 50%; background: #ff5c4d; border: 4px solid var(--bg, #ffd640); }
#pins { grid-template-columns: repeat(auto-fill, minmax(74px, 1fr)); gap: 14px 10px; margin: 0; }
#pins small { display: none; }
#pins b { font-size: 14px; }

/* scenes */
#auto { display: flex; align-items: center; gap: 14px; width: 100%; text-align: left; background: #26c8c4; color: #3a1c5c; border-radius: 24px; padding: 14px 16px; box-shadow: 0 6px 0 #12827f; }
#auto:active { box-shadow: 0 0 0 #12827f; transform: translateY(6px); }
#auto span { flex: 1; }
#auto b { display: block; font-size: 22px; font-weight: 800; line-height: 1.2; }
#auto small { font-size: 15px; font-weight: 500; }
#auto i { display: grid; grid-template-columns: 30px 30px; gap: 4px; }
#auto i .pic { border-radius: 6px; }
#auto[aria-pressed='true'] { outline: 4px solid #3a1c5c; outline-offset: -4px; }
#auto[aria-pressed='true'] b:after { content: 'On'; font-size: 14px; background: #3a1c5c; color: #fff; border-radius: 10px; padding: 2px 9px; margin-left: 8px; vertical-align: 3px; }
.seg { display: flex; background: #3a1c5c; border-radius: 26px; padding: 5px; gap: 5px; }
.seg button { flex: 1; justify-content: center; background: none; box-shadow: none; min-height: 44px; transform: none; }
.seg button[aria-pressed='true'] { background: #fff4e0; color: #3a1c5c; }
.chips { display: flex; gap: 8px; overflow-x: auto; margin: 0 -16px; padding: 4px 16px 8px; scrollbar-width: none; }
.chips button { flex: none; min-height: 44px; padding: 6px 16px; background: #fff4e0; color: #3a1c5c; box-shadow: 0 3px 0 #3a1c5c40; }
.chips button[aria-pressed='true'] { background: #3a1c5c; color: #fff; }
.grp { background: none; padding: 0; margin: 0; border-radius: 0; box-shadow: none; }
.grp .head { margin: 22px 0 10px; }
.grp .head button { min-height: 44px; padding: 6px 16px; }
.scn.idle .pic { opacity: .45; }
.scn[aria-pressed='true'] { background: #ff7a66; }
.scn i { position: absolute; top: 0; right: 0; min-width: 30px; height: 30px; padding: 0 8px; border-radius: 15px; display: grid; place-items: center; font: 800 14px/1 inherit; font-style: normal; background: #3a1c5c; color: #fff; }
.mixing .scn[aria-pressed='true'] { background: #6fe0da; }
.mixing .scn .pic { opacity: 1; }
.mixing .scn[aria-pressed='false'] { background: #fff4e080; box-shadow: none; }
.mixing .scn[aria-pressed='false'] .pic { opacity: .35; }

/* what opens: from the bottom on a phone, in the middle on a big screen */
dialog { color: #3a1c5c; background: #fff4e0; border: 0; padding: 0 18px calc(22px + env(safe-area-inset-bottom)); width: 100%; max-width: 560px; margin: auto auto 0; max-height: 88dvh; overflow-y: auto; border-radius: 28px 28px 0 0; }
dialog::backdrop { background: #1f0d36b3; }
dialog[open] { animation: up .22s cubic-bezier(.2, .9, .3, 1.15); }
@keyframes up { from { translate: 0 60px; opacity: 0; } }
.bar { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; gap: 12px; background: #fff4e0; padding: 16px 0 12px; }
.bar .pic { width: 48px; flex: none; }
.bar h2 { flex: 1; min-width: 0; margin: 0; line-height: 1.1; overflow-wrap: anywhere; }
.bar button { flex: none; }
@media (max-width: 350px) { .bar .pic { display: none; } }
.bar .x { width: 48px; padding: 0; justify-content: center; font-size: 22px; }
dialog .row { gap: 12px 8px; }
.bar h2 { outline: none; }
dialog h3 { margin: 24px 0 10px; }
.sc { display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 12px; min-height: 64px; border-top: 2px solid #3a1c5c1f; }
.sc b { display: block; line-height: 1.2; }
.sc small { font-size: 14px; }

/* photos */
#ph { margin-top: 18px; }
#ph button { font-size: 14px; gap: 6px; overflow-wrap: anywhere; }
#ph button[aria-pressed='true'] { background: #ff7a66; }
#ph img { aspect-ratio: 1; }
#phb { width: min(100%, 280px); margin: 0 auto 16px; }
.add { width: 100%; justify-content: center; min-height: 64px; font-size: 20px; border-radius: 24px; margin-top: 22px; }
.none { background: #fff4e0; border-radius: 24px; padding: 22px; text-align: center; }

#toast { position: fixed; left: 50%; bottom: calc(100px + env(safe-area-inset-bottom)); translate: -50% 0; z-index: 9; width: max-content; max-width: calc(100vw - 32px); background: #150925; color: #fff; font-weight: 700; padding: 12px 20px; border-radius: 22px; transition: opacity .2s; }
#toast:empty, #toast.off { opacity: 0; pointer-events: none; }

#tabs { position: fixed; z-index: 5; left: 50%; translate: -50% 0; bottom: calc(10px + env(safe-area-inset-bottom)); width: min(calc(100vw - 20px), 480px); display: flex; gap: 2px; background: #3a1c5c; border-radius: 28px; padding: 6px; box-shadow: 0 5px 0 #1f0d36; }
#tabs button { flex: 1; min-width: 0; flex-direction: column; justify-content: center; gap: 3px; min-height: 58px; padding: 6px 2px; font-size: 14px; line-height: 1; background: none; box-shadow: none; border-radius: 22px; color: #fff; transform: none; }
#tabs button[aria-pressed='true'] { background: var(--bg, #ffd640); color: #3a1c5c; }
#tabs svg { width: 22px; height: 22px; }
#tabs :focus-visible, .seg :focus-visible, #deck :focus-visible { outline-color: #fff; outline-offset: -4px; }

@media (min-width: 940px) {
  main { max-width: 1120px; }
  #app { display: grid; grid-template-columns: 320px 1fr; gap: 0 32px; align-items: start; }
  #app > * { grid-column: 2; }
  #deck, body:not([data-tab='scenes']) #deck { grid-column: 1; grid-row: 1 / span 9; position: sticky; top: 24px; grid-template-columns: 1fr; justify-items: center; padding: 20px; border-radius: 32px; }
  body:not([data-tab='scenes']) #screen { width: min(100%, 264px); border-radius: 18px; }
  body:not([data-tab='scenes']) #say { text-align: center; }
  body:not([data-tab='scenes']) #say h1 { font-size: 30px; white-space: normal; }
  body:not([data-tab='scenes']) :is(#now, #stay:not([hidden]), #sun) { display: flex; justify-content: center; }
  body:not([data-tab='scenes']) #pow1 { display: inline-flex; }
  .pane > :first-child, .pane > .head:first-child, .pane > .tiles:first-child, .add { margin-top: 0; }
  .chips { flex-wrap: wrap; margin: 0; padding: 4px 0 8px; }
  .tiles, .scenes, #ph { grid-template-columns: repeat(auto-fill, minmax(116px, 1fr)); }
  #pins { grid-template-columns: repeat(auto-fill, 92px); }
  dialog { margin: auto; border-radius: 28px; }
}
@media (prefers-reduced-motion: reduce) { *, dialog[open] { transition: none !important; animation: none !important; } }</style>
<main><form id=lock hidden>
<h1>Hello, host</h1>
<p>Enter the PIN that the Pi shows when it starts. Guests: <a href="/g">go here</a>.</p><input type=password id=pin inputmode=numeric autocomplete=off aria-label=PIN><button>Open</button>
<p id=bad role=alert></p></form>
<div id=app hidden>
<header id=deck>
<div id=screen><img id=im alt="Live view of the wall"></div>
<div id=say><h1 id=nowt></h1><p id=now role=status></p></div>
<div class=row id=top><button id=skip>Next scene</button><button class=q id=pow1>Turn off</button></div>
<p id=stay hidden><span id=stayt></span> <button class=q id=back>Back to the mix</button></p>
<label id=sun>Brightness<input type=range id=bright min=10 max=100 step=5></label>
</header>
<section class=c id=ask hidden>
<h2>Guests are asking</h2>
<div id=pend></div>
</section>
<div class=pane id=p-scenes>
<div class=head><h2>Shortcuts</h2></div>
<div class=tiles id=pins></div>
<p class=none id=nopins hidden>Open any tool in the other tabs and tap <b>Pin</b> to keep it here.</p>
<div class=head><h2>Scenes</h2><button class=q id=mixb>Mix settings</button></div>
<button id=auto><i id=four></i><span><b>Auto mix</b><small id=autot></small></span></button>
<div class=seg style="margin:18px 0 0"><button id=segs aria-pressed=true>Show one now</button><button id=segm aria-pressed=false>Edit the mix</button></div>
<p class=n id=segt></p>
<div class=chips id=chips></div>
<div id=groups></div></div>
<div class=pane id=p-party hidden><div class=tiles id=t-party></div></div>
<div class=pane id=p-plans hidden><div class=tiles id=t-plans></div></div>
<div class=pane id=p-photos hidden>
<label class="file add">Add photos or GIFs<input type=file id=up accept="image/*" multiple></label>
<p id=upm role=status class=n></p>
<p class=none id=noph hidden>No photos yet. Add some, and they join the mix. Old ones come back on the day they were taken.</p>
<div id=ph></div><button class=q id=phm style="margin-top:16px" hidden>Show all</button>
<div class=tiles id=t-photos></div></div>
<div class=pane id=p-setup hidden><div class=tiles id=t-setup></div></div>
<nav id=tabs aria-label="Parts of this page"><button data-t=scenes>Wall</button><button data-t=party>Party</button><button data-t=plans>Plans</button><button data-t=photos>Photos</button><button data-t=setup>Setup</button></nav>
<dialog id=d-qr data-title="QR codes">
<p>Tap one to make it bigger or print it.</p>
<div class=codes><a href="/qr#guest"><img src="/qr/guest.png" alt="Guest page QR code">Guest</a><a href="/qr#host"><img src="/qr/host.png" alt="Host page QR code">Host</a></div>
<div class=row style="margin-top:14px"><button id=scanb>Show guest code on the wall</button><button id=wfb>Show Wi-Fi code on the wall</button><a class=file id=wfc href="/qr#both">Guest + Wi-Fi card</a></div>
<p id=wfm role=status style="margin:12px 0 0"></p>
</dialog>
<dialog id=d-vote data-title="Vote or draw">
<p id=gs role=status></p>
<div class=row id=gb style="margin-bottom:12px"><button id=ge></button><button class=q id=gc>Clear drawing</button><button class=q id=gk>Keep drawing</button></div>
<div id=gn>
<label>Ice breaker<select id=gq></select></label>
<label>Question<input type=text id=gt maxlength=45></label>
<label>Answers, up to 4, with commas between<input type=text id=ga maxlength=90></label>
<div class=row><button id=gp>Start the vote</button><button id=gd>Draw together</button></div>
<p style="margin:12px 0 0">Guests join from the guest page. They can also send two truths and a lie, or throw emojis.</p></div>
</dialog>
<dialog id=d-wheel data-title="Spin the wheel">
<div class=row id=wb></div>
<p id=wm role=status style="margin-top:12px"></p>
<label>Wheels, one per line<textarea id=wheels rows=4 placeholder="Dinner: Tacos, Dosa, Pizza"></textarea></label><button class=q id=sendw>Save wheels</button>
</dialog>
<dialog id=d-msg data-title="Message">
<input type=text id=message maxlength=80 aria-label="Your message"><button id=sendm>Show message</button>
</dialog>
<dialog id=d-notes data-title="Love notes">
<p>An envelope opens on the wall. Anyone in the room can read it.</p>
<div id=nl></div>
<p id=nm role=status></p>
<label>Your note<input type=text id=nt maxlength=60 placeholder="Dinner is on me tonight"></label>
<label>From<input type=text id=nf maxlength=10></label>
<label>Day (leave empty for right now)<input type=date id=nd></label>
<label>Time<input type=time id=nh></label><button id=na>Send note</button>
</dialog>
<dialog id=d-door data-title="Guests">
<label class=s><input type=checkbox id=guests>Guests can send things</label>
<label class=s><input type=checkbox id=approve>Ask me before showing them</label>
<p>Guest page: <b id=addr></b></p>
<p>Guests inside: <b id=inside></b></p>
<div class=row><button class=q id=bye>Everyone has gone home</button><button class=q id=clear>Clear high scores</button></div>
</dialog>
<dialog id=d-leave data-title="Leave on time">
<div id=lvl></div>
<p id=lvm role=status></p>
<label>Where to? Guests can see this.<input type=text id=lvn maxlength=30 placeholder="Work"></label>
<label>How often<select id=lvr><option value=once>Just once</option><option value=weekdays>Every weekday</option><option value=weekly>Every week</option></select></label>
<label>Day, or first day<input type=date id=lvd></label>
<label>Be there at<input type=time id=lvt></label>
<label>Minutes to get there, door to door<input type=number id=lvg min=0 max=600 inputmode=numeric value=20></label><button id=lva>Add</button>
</dialog>
<dialog id=d-focus data-title="Focus timer">
<p id=fcs role=status></p>
<div id=fcset>
<label>Working on (optional)<input type=text id=fcn maxlength=30></label>
<label>Focus for<select id=fcw><option value=15>15 minutes</option><option value=25 selected>25 minutes</option><option value=45>45 minutes</option><option value=50>50 minutes</option><option value=90>90 minutes</option></select></label>
<label>Break for<select id=fcb><option value=5>5 minutes</option><option value=10>10 minutes</option><option value=15>15 minutes</option></select></label>
<label>Rounds<select id=fcr><option>1</option><option>2</option><option>3</option><option>4</option></select></label></div>
<div class=row><button id=fcgo>Start</button><button id=fcp>Pause</button><button class=q id=fcx>Stop</button></div>
</dialog>
<dialog id=d-count data-title="Countdowns">
<p>One per line, month first. Add the year for something that happens once.</p><textarea id=countdowns rows=4 aria-label="Countdowns, one per line" placeholder="Goa trip 3/14/2027"></textarea><button id=sendc>Save countdowns</button>
<div id=cdl role=status style="margin-top:12px"></div>
<p style="margin:8px 0 0">Birthdays and your special days join in by themselves 30 days before.</p>
</dialog>
<dialog id=d-trash data-title="Trash day">
<p id=tnext role=status></p>
<div class=row style="margin-bottom:14px"><button id=tout>Bins are out</button><button class=q id=tlate></button></div>
<label>Collection day<select id=tday><option value="">Not set</option><option value=0>Monday</option><option value=1>Tuesday</option><option value=2>Wednesday</option><option value=3>Thursday</option><option value=4>Friday</option><option value=5>Saturday</option><option value=6>Sunday</option></select></label>
<div id=tbins></div><button id=sendb>Save trash day</button>
<p style="margin:12px 0 0">Reminders run from 5 PM the evening before until 10 AM.</p>
</dialog>
<dialog id=d-pack data-title="Packages">
<div id=pkl></div>
<p id=pkm role=status></p>
<label>What is coming? Guests can see this.<input type=text id=pkn maxlength=30 placeholder="Dog food"></label>
<label>Arrives<input type=date id=pkd></label><button id=pka>Add package</button>
</dialog>
<dialog id=d-train data-title="Caltrain">
<p id=trs role=status></p>
<label>Your station<input type=text id=station maxlength=30></label>
<label>Which way<select id=trains><option value=both>Both ways</option><option value=north>To San Francisco</option><option value=south>To San Jose</option></select></label><button id=sendtr>Save trains</button>
<p style="margin:12px 0 0">Shows on weekday mornings from 6 to 10, and when it is nearly time to leave.</p>
</dialog>
<dialog id=d-fly data-title="My flight">
<label>Flight number<input type=text id=flight maxlength=8 placeholder="AB123"></label><button id=sendf>Track flight</button>
</dialog>
<dialog id=d-finds data-title="GIF finds">
<p id=fm role=status></p>
<div class=t id=fl></div>
<div class=row style="margin:12px 0"><button id=look>Find some now</button></div>
<label>Look for (one per line)<textarea id=topics rows=5></textarea></label><button id=sendq>Save topics</button>
<p style="margin:12px 0 0">Powered by GIPHY</p>
</dialog>
<dialog id=d-times data-title="Day and night">
<p>The morning show plays for half an hour after you wake up. At bedtime the board says good night and goes dark, unless music, guests or a match keep it up.</p>
<label>Wake up, weekdays<input type=time id=wake></label>
<label>Wake up, weekends<input type=time id=wake_weekend></label>
<label>Bedtime<input type=time id=sleep></label>
<label class=s><input type=checkbox id=routine>Follow these times</label><button id=sendr>Save times</button>
<div class=row style="margin-top:12px"><button class=q id=up1>I'm up</button><button class=q id=bed1>Good night</button></div>
<p>Good night brings the wall back in the morning. The Turn off button keeps it dark until you turn it on.</p>
</dialog>
<dialog id=d-people data-title="People">
<h3>Names and birthdays</h3><label>Who lives here (up to 4, one per line)<textarea id=family rows=3></textarea></label>
<label>Birthdays, month first (one per line)<textarea id=birthdays rows=3 placeholder="Ana 3/14"></textarea></label><button id=sendh>Save</button><h3>Who's home</h3><p>Open this page on your own phone, at home on Wi-Fi, and tap <b>This is my phone</b> next to your name. The living house then shows who is in. Only add your own phone.</p>
<div id=who></div>
<p id=whom role=status></p>
<p class=n>Someone shows as out after about 20 minutes. Nothing is written down, and you can remove your phone here.</p>
</dialog>
<dialog id=d-google data-title="Google Home">
<p>Tick the switches you want there. The first few are categories: each takes turns with its own scenes. Photos you name are added by themselves.</p>
<div id=voices></div>
</dialog>
<dialog id=d-about data-title="Facts about you">
<p>They join the fun facts, one per line.</p><textarea id=facts rows=5 aria-label="Fun facts, one per line" placeholder="One per line"></textarea><button id=sendx>Save facts</button>
</dialog>
<dialog id=d-follow data-title="Teams to follow">
<h3>Tennis players</h3><p>Their matches always show. So do the big rounds.</p><textarea id=tennis rows=3 aria-label="Tennis players, one per line" placeholder="One surname per line"></textarea><button id=sendt>Save players</button><h3>Cricket teams</h3><p>Full names, like India, India Women or Mumbai Indians.</p><textarea id=cricket rows=3 aria-label="Cricket teams, one per line"></textarea><button id=sendk>Save teams</button>
</dialog>
<dialog id=d-backup data-title="Backup">
<p id=bks></p>
<div class=row><button id=bkd>Save a backup</button>
<label class=file>Bring one back<input type=file id=bku accept=".zip,application/zip"></label></div>
<p id=bkm role=status style="margin:12px 0 0"></p>
<p style="margin:12px 0 0">It holds your photos, names, dates and settings, so keep it private. Your PIN, passwords and keys are left out.</p>
</dialog>
<dialog id=d-health data-title="Pixoo health">
<p id=px role=status></p><button id=csv>Download the log (CSV)</button>
</dialog>
<dialog id=d-mix data-title="Auto mix settings">
<label>Change scenes every<select id=every><option value=15>15 seconds</option><option value=30>30 seconds</option><option value=60>1 minute</option><option value=120>2 minutes</option><option value=300>5 minutes</option></select></label>
<div id=lp hidden>
<label class=s><input type=checkbox id=moves>Moving scenes</label>
<p class=n>Each scene starts with an hourglass of about 8 seconds, and stays up for at least 30 seconds, even if you picked a shorter time above. With this off, every scene is a still picture.</p></div>
</dialog>
<dialog id=d-photo data-title="Your photo">
<img id=phb alt="Your photo">
<label>Name<input type=text id=phl maxlength=32 placeholder="Mia and Leo"></label>
<p class=n>With a name, it becomes a switch in Google Home. Say "Hey Google, turn on Mia and Leo".</p>
<label>Taken on<input type=date id=phd></label>
<p id=phn role=status></p>
<div class=row><button id=phs>Show on the wall</button><button class=q id=phx>Remove</button></div>
</dialog>
</div>
<div id=toast role=status class=off></div>
</main><script>
// the pictures in /art.png, eight in a row
const ART = """ + json.dumps(ART_NAMES) + """,
  ART_ROWS = Math.ceil(ART.length / 8);
// short names, and what each scene is called
const $ = (i) => document.getElementById(i),
  N = {
    auto: 'Auto mix',
    midnight: 'Counting down to midnight',
    newyear: 'Happy New Year',
    dates: 'Special days',
    countdown: 'Countdowns',
    trash: 'Trash day',
    package: 'Packages',
    memory: 'On this day',
    recap: 'Year in review',
    note: 'Love notes',
    cricket: 'Cricket',
    trains: 'Caltrain',
    wifi: 'Wi-Fi code',
    party: 'Party game',
    storm: 'Emoji storm',
    spin: 'Spinning wheel',
    picked: 'Spinning wheel',
    leave: 'Time to leave',
    focus: 'Focus timer',
    focusdone: 'Focus timer',
    art: 'Album art',
    match: 'Barca match',
    f1: 'F1 weekend',
    tennis: 'Tennis scores',
    house: 'Living house',
    sky: 'Planes overhead',
    flight: 'My flight',
    fun: 'Random scenes',
    cities: 'Mumbai and London',
    game: 'Mini game',
    message: 'My message',
    trippy: 'Trippy art',
    facts: 'Fun facts',
    photos: 'Camera roll',
    picture: 'Your photo',
    guests: 'Guest wall',
    clock: 'Clock',
    scan: 'Guest QR code',
    empty: 'Nothing to show',
    morning: 'Morning show',
    goodnight: 'Good night',
    off: 'Asleep',
    goal: 'Goal!',
    moment: 'Match moment',
  };
// the scenes in groups, and the category that plays the whole group
const G = [
    ['Fun', ['fun', 'house', 'trippy', 'facts', 'game'], 'mix-fun'],
    ['Music and photos', ['art', 'photos', 'memory', 'guests'], 'mix-photos'],
    ['Today at home', ['morning', 'clock', 'dates', 'countdown', 'trash', 'package', 'recap']],
    ['Sports', ['match', 'cricket', 'f1', 'tennis'], 'mix-sports'],
    ['Travel', ['sky', 'trains', 'flight', 'cities'], 'mix-travel'],
    ['Messages', ['message', 'note', 'scan']],
  ],
  WHY = {
    art: 'Plays when Spotify does',
    photos: 'Add photos first',
    memory: 'No photos from this day',
    guests: 'No guest pictures yet',
    dates: 'Not today',
    countdown: 'Nothing to count down to',
    trash: 'Not tonight',
    package: 'Nothing on the way',
    recap: "Comes on New Year's Eve",
    match: 'No match today',
    cricket: 'No match today',
    f1: 'No race this weekend',
    tennis: 'No matches today',
    sky: 'No planes nearby',
    flight: 'Not in the air',
    trains: 'Weekday mornings',
    message: 'Write one under Party',
    note: 'No notes today',
    morning: 'After you wake up',
  };
const pics = {};
let gsay = '',
  shad = '-';
let all = 0;
let why = '',
  pin = '',
  S,
  had = '',
  shots = '',
  fhad = '-',
  first = 1;
try {
  pin = localStorage.pin || '';
} catch {}
// every request to the Pi goes through here, with the PIN
const call = async (u, b, raw, more) => {
  const r = await fetch(u, {
    method: b ? 'POST' : 'GET',
    headers: { 'X-Pin': pin, ...more, ...(b && !raw ? { 'Content-Type': 'application/json' } : {}) },
    body: raw ? b : b ? JSON.stringify(b) : undefined,
  });
  if (r.status === 403) {
    try {
      why = (await r.json()).say;
    } catch {}
    throw 'pin';
  }
  return r.json();
};
// make an element: el('button', { textContent: 'Hi' }, ...children)
const el = (t, o, ...k) => {
    const e = Object.assign(document.createElement(t), o);
    e.append(...k);
    return e;
  },
  // a short word at the bottom. It has to live inside whatever is open, or that would cover it.
  toast = (t) => {
    (document.querySelector('dialog[open]') || document.querySelector('main')).append($('toast'));
    $('toast').textContent = t;
    $('toast').classList.remove('off');
    clearTimeout(toast.t);
    toast.t = setTimeout(() => $('toast').classList.add('off'), 2600);
  },
  // change something on the wall, and say so
  set = async (o, said) => {
    try {
      const r = await call('/settings', o);
      await tick();
      if (r.say || said) toast(r.say || said);
    } catch (e) {
      if (e === 'pin') tick();
      else toast('The Pi is not answering. Try again.');
    }
  },
  // a picture from the wall, by its name in ART
  pic = (k) => {
    const n = Math.max(0, ART.indexOf(k)),
      e = el('span', { className: 'pic' }),
      y = ART_ROWS > 1 ? (((n / 8) | 0) / (ART_ROWS - 1)) * 100 + '%' : 0;
    e.style.backgroundPosition = ((n % 8) / 7) * 100 + '% ' + y;
    return e;
  };
// The tools: one tile each, and one panel that opens. [tab, picture, name, what the tile says, when it wants attention]
const plural = (n, w) => n + ' ' + w + (n === 1 ? '' : 's'),
  clock = (t) => ((+t.slice(0, 2) + 11) % 12) + 1 + ':' + t.slice(3) + (+t.slice(0, 2) < 12 ? ' AM' : ' PM'),
  TOOLS = {
    qr: ['party', 'scan', () => (S.wifi ? 'Guest, host and Wi-Fi' : 'Guest and host')],
    vote: ['party', 'vote', () => (S.party ? 'On now' : 'Ask the room'), () => S.party],
    wheel: ['party', 'wheel', () => S.spins.map((n) => n).join(', ') || 'Make a wheel'],
    msg: ['party', 'message', () => S.message || 'Write something'],
    notes: ['party', 'note', () => (S.notes.length ? plural(S.notes.length, 'note') + ' waiting or up' : 'Leave one')],
    door: ['party', 'door', () => (!S.guests ? 'Closed' : S.inside.length ? S.inside.join(', ') : 'Open, nobody yet')],
    leave: ['plans', 'leave', () => (S.alert ? (S.alert.left > 0 ? S.alert.left + ' min to go' : 'Time to go!') : S.leaving.length ? S.leaving.map((p) => p.name).join(', ') : 'Nothing planned'), () => S.alert],
    focus: ['plans', 'focus', () => (S.focus ? (S.focus.paused ? 'Paused' : S.focus.left + ' min left') : 'Grow a plant'), () => S.focus],
    count: ['plans', 'countdown', () => { const c = S.counting[0]; return c ? c[0] + ': ' + (c[1] > 1 ? c[1] + ' days' : c[1] ? 'tomorrow' : 'today') : 'Add one'; }],
    trash: ['plans', 'trash', () => (S.trash.next ? (S.trash.out ? 'Bins are out' : S.trash.next.split(':')[0]) : 'Pick your day'), () => S.trash.due && !S.trash.out],
    pack: ['plans', 'package', () => { const h = S.packages.filter((p) => p.here).length; return h ? h + ' at the door' : S.packages.length ? S.packages.length + ' on the way' : 'Nothing coming'; }, () => S.packages.some((p) => p.here)],
    train: ['plans', 'trains', () => (!S.can_train ? 'Needs a free key' : S.coming.length ? 'Next at ' + new Date(S.coming[0].at * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) : S.station)],
    fly: ['plans', 'flight', () => S.flight || 'Follow a flight'],
    finds: ['photos', 'finds', () => (S.finding ? 'Looking for new ones' : S.finds.length ? S.finds.length + ' to choose from' : S.can_find ? 'New ones each night' : 'Needs a free key'), () => S.finds.length],
    times: ['setup', 'times', () => (S.routine ? 'Bedtime ' + clock(S.sleep) : 'Always awake')],
    people: ['setup', 'people', () => S.family.join(', ') || 'Who lives here?'],
    google: ['setup', 'google', () => plural(1 + S.voice.length + Object.keys(S.called).length, 'switch').replace('switchs', 'switches')],
    about: ['setup', 'about', () => (S.house_facts.length ? plural(S.house_facts.length, 'fact') : 'Add some')],
    follow: ['setup', 'follow', () => [...S.tennis, ...S.cricket].join(', ') || 'Tennis and cricket'],
    backup: ['setup', 'backup', () => (S.backed_up ? 'Saved ' + new Date(S.backed_up + 'T12:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' }) : 'Not saved yet'), () => !S.backed_up],
    health: ['setup', 'health', () => (!S.health.up ? 'Not answering' : S.health.falls ? plural(S.health.falls, 'restart') + ' today' : 'All good'), () => !S.health.up],
  };
let pins = ['qr', 'msg', 'wheel', 'leave'],
  mixing = false,
  group = '',
  shot = '',
  photo = '',
  moved = 0; // when you last touched the brightness, so a refresh does not pull it away from you
try {
  pins = JSON.parse(localStorage.pins).filter((k) => TOOLS[k]);
} catch {}
const open = (k) => {
    document.querySelector('dialog[open]')?.close();
    $('d-' + k).showModal();
    $('d-' + k).scrollTop = 0;
  },
  tile = (k) => {
    const b = el('button', { className: 'tile', onclick: () => open(k) }, pic(TOOLS[k][1]), el('b', { textContent: $('d-' + k).dataset.title }), el('small'));
    b.dataset.tool = k;
    return b;
  },
  pinned = () => {
    $('pins').replaceChildren(...pins.map(tile));
    $('nopins').hidden = pins.length > 0;
    for (const b of document.querySelectorAll('.pin')) {
      const on = pins.includes(b.dataset.k);
      b.textContent = on ? 'Pinned' : 'Pin';
      b.setAttribute('aria-pressed', on);
    }
  };
// put the state S of the wall on the page
const show = () => {
  $('nowt').textContent = S.dark ? 'Switched off' : (S.picture && S.view === 'picture' && S.called[S.picture]) || S.title || N[S.view] || 'Guest request';
  $('now').textContent = [S.motion, S.song && 'Playing ' + S.song, ...S.errors].filter(Boolean).join('. ');
  // Fetch the picture only when there is a new one, or a long loop would start again and again. Once a minute, to be sure.
  const fresh = S.shot + '/' + ((Date.now() / 60000) | 0);
  if (fresh !== shot) $('im').src = '/frame.gif?' + (shot = fresh);
  if (Date.now() - moved > 5000) $('bright').value = S.bright;
  $('auto').setAttribute('aria-pressed', S.mode === 'auto' && !S.picture);
  $('autot').textContent = plural(S.scenes.length - S.off.length, 'kind') + ' of scenes, a new one every ' + (S.every < 60 ? S.every + ' seconds' : S.every === 60 ? 'minute' : S.every / 60 + ' minutes');
  for (const b of document.querySelectorAll('[data-tool]')) {
    const t = TOOLS[b.dataset.tool];
    b.querySelector('small').textContent = t[2]();
    b.classList.toggle('hot', !!(t[3] && t[3]()));
  }
  $('stay').hidden = S.mode === 'auto' && !S.picture;
  $('stayt').textContent = 'Staying on ' + (S.picture ? S.called[S.picture] || 'your photo' : N[S.mode] || S.voices[S.mode]);
  if (![...$('every').options].some((o) => +o.value === S.every))
    $('every').append(el('option', { value: S.every, textContent: S.every + ' seconds' }));
  if (document.activeElement !== $('every')) $('every').value = S.every;
  $('groups').className = mixing ? 'mixing' : '';
  $('segs').setAttribute('aria-pressed', !mixing);
  $('segm').setAttribute('aria-pressed', mixing);
  $('segt').textContent = mixing ? 'Tap a scene to put it in the auto mix, or to take it out.' : 'Tap a scene to put it up. It stays until you go back to the mix.';
  for (const b of $('chips').children) b.setAttribute('aria-pressed', b.dataset.g === group);
  for (const d of $('groups').children) {
    d.hidden = group && d.dataset.g !== group;
    const all = d.querySelector('.head button');
    if (all) {
      all.hidden = mixing;
      all.textContent = S.mode === all.dataset.m ? 'Playing' : 'Play all';
      all.setAttribute('aria-pressed', S.mode === all.dataset.m);
    }
    for (const w of d.querySelectorAll('.scn')) {
      const k = w.dataset.k,
        inside = !S.off.includes(k),
        here = S.mode === k && !S.picture,
        idle = !(S.ready.includes(k) || S.off.includes(k)),
        on = mixing ? inside : here;
      w.setAttribute('aria-pressed', on);
      w.classList.toggle('idle', idle);
      w.querySelector('small').textContent = mixing ? (inside ? 'In the mix' : 'Left out') : !idle ? '' : k === 'trains' && !S.can_train ? 'Needs a free 511 key' : WHY[k] || 'Nothing to show right now';
      const tag = w.querySelector('i');
      tag.hidden = mixing ? !inside : !here;
      tag.textContent = mixing ? '\\u2713' : 'On';
    }
  }
  const H = S.health,
    dur = (t) => (t < 90 ? 'a minute' : t < 5400 ? Math.round(t / 60) + ' minutes' : Math.round(t / 3600) + ' hours');
  const fam = JSON.stringify([S.family, S.phones]);
  if ($('who').dataset.v !== fam) {
    $('who').dataset.v = fam;
    $('who').replaceChildren(
      ...(S.family.length
        ? S.family.map((n) => {
            const has = n in S.phones,
              b = el('button', {
                textContent: has ? 'Remove' : 'This is my phone',
                ariaLabel: (has ? 'Remove the phone of ' : 'This is the phone of ') + n,
              });
            b.dataset.n = n;
            b.dataset.on = has ? 0 : 1;
            if (has) b.className = 'q';
            return el(
              'div',
              { className: 'sc' },
              el('div', {}, el('b', { textContent: n }), el('small', { textContent: has ? (S.phones[n] ? 'Home' : 'Out') : 'No phone added' })),
              b,
            );
          })
        : [el('p', { textContent: 'First save your names above.' })]),
    );
  }
  $('px').textContent =
    !H.up && !H.falls
      ? 'Not connected yet.'
      : (H.up ? 'Connected for ' + dur(H.up) + '. ' : 'Not answering right now. ') +
        (H.falls
          ? 'It went away ' +
            H.falls +
            (H.falls > 1 ? ' times' : ' time') +
            ' in the last day. The last time, at ' +
            new Date(H.last[0] * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) +
            ', it ' +
            H.last[1] +
            '.'
          : 'No restarts in the last day.') +
        (H.care ? ' The wall is taking it slower for a while.' : '');
  $('addr').textContent = S.address;
  $('inside').textContent = S.inside.join(', ') || 'nobody yet';
  const ids = S.pending.map((p) => p.id).join();
  if (ids !== had) {
    had = ids;
    $('ask').hidden = !ids;
    $('pend').replaceChildren(
      ...S.pending.map((p) => {
        const box = el('div', { style: 'margin-bottom:16px' }, el('p', { textContent: p.text ? p.name + ': ' + p.text : 'From ' + p.name }));
        if (p.image) {
          const c = el('canvas', { width: 96, height: 96, style: 'width:192px;margin-bottom:10px' }),
            g = c.getContext('2d'),
            d = g.createImageData(96, 96),
            b = atob(p.image);
          for (let i = 0, j = 0; i < b.length; i += 3) {
            d.data[j++] = b.charCodeAt(i);
            d.data[j++] = b.charCodeAt(i + 1);
            d.data[j++] = b.charCodeAt(i + 2);
            d.data[j++] = 255;
          }
          g.putImageData(d, 0, 0);
          box.append(c);
        }
        const ok = (v) => () => call('/review', { id: p.id, ok: v }).then(tick);
        box.append(
          el(
            'div',
            { className: 'row' },
            el('button', { textContent: 'Put it up', onclick: ok(true) }),
            el('button', { textContent: 'No thanks', className: 'q', onclick: ok(false) }),
          ),
        );
        return box;
      }),
    );
  }
  $('pow1').textContent = S.dark ? 'Turn on' : 'Turn off';
  const sk = S.photos.join() + JSON.stringify([S.called, S.picture]) + all;
  if (sk !== shots) {
    shots = sk;
    const L = [...S.photos].reverse();
    $('noph').hidden = L.length > 0;
    $('phm').hidden = all || L.length <= 12;
    $('phm').textContent = 'Show all ' + L.length;
    $('ph').replaceChildren(
      ...L.slice(0, all ? 999 : 12).map((n) => {
        const im = el('img', { alt: S.called[n] ? '' : 'Photo ' + (S.photos.indexOf(n) + 1) });
        pics[n] ??= fetch('/media/' + n, { headers: { 'X-Pin': pin } })
          .then((r) => r.blob())
          .then((b) => URL.createObjectURL(b));
        pics[n].then((u) => (im.src = u));
        const b = el('button', { onclick: () => look(n) }, im, S.called[n] || '');
        b.setAttribute('aria-pressed', S.picture === n);
        return b;
      }),
    );
  }
  if (photo) $('phs').textContent = S.picture === photo ? 'Take it down' : 'Show on the wall';
  voices();
  for (const k of ['guests', 'approve', 'routine', 'moves']) $(k).checked = S[k];
  $('lp').hidden = !S.slow;
  $('lvl').replaceChildren(
    ...S.leaving.map((p) => {
      const on = S.alert && S.alert.id === p.id,
        d = new Date(p.day + 'T12:00'),
        when =
          p.repeat === 'weekdays'
            ? 'weekdays'
            : p.repeat === 'weekly'
              ? 'every ' + d.toLocaleDateString('en-US', { weekday: 'long' })
              : d.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' }),
        m = ((t) => (t + 1440) % 1440)(+p.time.slice(0, 2) * 60 + +p.time.slice(3) - p.travel),
        clk = (t) => ((((t / 60) | 0) + 11) % 12) + 1 + ':' + String(t % 60).padStart(2, '0') + (t < 720 ? ' AM' : ' PM');
      return el(
        'div',
        { style: 'margin-bottom:14px' },
        el('p', {
          textContent:
            p.name + ', ' + when + ': leave at ' + clk(m) + (on ? (S.alert.left > 0 ? '. ' + S.alert.left + ' min to go!' : '. Time to go!') : ''),
          style: 'margin:0 0 6px;font-weight:700',
        }),
        el(
          'div',
          { className: 'row' },
          ...(on ? [el('button', { textContent: "We're on our way", onclick: () => lv({ id: p.id, gone: true }) })] : []),
          el('button', { textContent: 'Remove', className: 'q', onclick: () => lv({ id: p.id }) }),
        ),
      );
    }),
  );
  const g = S.party;
  $('gn').hidden = !!g;
  $('gb').hidden = !g;
  $('gc').hidden = $('gk').hidden = !g || g.kind !== 'draw';
  if (g) $('ge').textContent = g.kind === 'draw' ? 'Close the drawing board' : g.done ? 'Next' : 'Show the answer';
  if (!gsay)
    $('gs').textContent = !g
      ? 'Pick a question or open the drawing board.'
      : g.kind === 'draw'
        ? 'The drawing board is open.'
        : (g.kind === 'truths' ? (g.name || 'A guest') + ', two truths and a lie: ' : g.question + ' ') +
          g.options.map((o, n) => o + ' ' + g.counts[n]).join(', ') +
          (S.waiting ? '. ' + S.waiting + ' more waiting.' : '');
  if (S.spins.join() !== shad) {
    shad = S.spins.join();
    $('wb').replaceChildren(
      ...S.spins.map((n) =>
        el('button', {
          textContent: 'Spin: ' + n,
          onclick: () =>
            call('/spin', { name: n }).then(async (r) => {
              await tick();
              $('wm').textContent = r.say || '';
            }),
        }),
      ),
    );
  }
  if (S.badwheels.length) $('wm').textContent = 'I could not read "' + S.badwheels[0] + '". Try: Dinner: Tacos, Dosa';
  $('nl').replaceChildren(
    ...S.notes.map((n) =>
      el(
        'div',
        { style: 'margin-bottom:14px' },
        el('p', {
          textContent:
            (n.shown
              ? 'On the wall today: '
              : new Date(n.at * 1000).toLocaleString('en-US', {
                  weekday: 'short',
                  month: 'short',
                  day: 'numeric',
                  hour: 'numeric',
                  minute: '2-digit',
                }) + ': ') + n.text,
          style: 'margin:0 0 6px;font-weight:700',
        }),
        el('button', { textContent: 'Remove', className: 'q', onclick: () => nt({ id: n.id }) }),
      ),
    ),
  );
  $('wfc').hidden = !S.wifi;
  $('wfb').hidden = !S.wifi;
  if (!S.wifi) $('wfm').textContent = 'To add a Wi-Fi code, run setup on the Pi.';
  $('trs').textContent = !S.can_train
    ? 'Add a free 511.org key by running setup on the Pi.'
    : S.coming.length
      ? 'Next: ' +
        S.coming
          .map(
            (t) =>
              new Date(t.at * 1000).toLocaleTimeString('en-US', { hour: 'numeric', minute: '2-digit' }) +
              (t.north ? ' to SF' : ' to San Jose') +
              (t.late > 2 ? ' (' + t.late + ' min late)' : ''),
          )
          .join(', ')
      : 'No trains to show right now.';
  $('bks').textContent = S.backed_up
    ? 'Last saved ' +
      new Date(S.backed_up + 'T12:00').toLocaleDateString('en-US', { weekday: 'long', month: 'long', day: 'numeric', year: 'numeric' }) +
      '.'
    : 'Nothing saved yet. The Pi has the only copy of your photos.';
  const F = S.focus;
  $('fcs').textContent = !F
    ? 'A plant grows on the wall while you work. Guests wait for the break.'
    : (F.paused ? 'Paused. ' : F.phase === 'focus' ? 'Focusing. ' : 'On a break. ') +
      F.left +
      ' min left, round ' +
      F.round +
      ' of ' +
      F.rounds +
      '.';
  $('fcset').hidden = $('fcgo').hidden = !!F;
  $('fcp').hidden = $('fcx').hidden = !F;
  $('fcp').textContent = F && F.paused ? 'Resume' : 'Pause';
  const T = S.trash;
  $('tnext').textContent = T.next
    ? 'Next: ' + T.next + (T.out ? '. Bins are out, nice.' : '')
    : T.day === null
      ? 'Pick your collection day below.'
      : 'No bins picked yet.';
  $('tout').hidden = $('tlate').hidden = !T.next;
  $('tout').textContent = T.out ? 'Bins are not out yet' : 'Bins are out';
  $('tlate').textContent = T.later ? 'Back to the usual day' : 'Holiday week: a day later';
  $('pkl').replaceChildren(
    ...S.packages.map((p) =>
      el(
        'div',
        { style: 'margin-bottom:14px' },
        el('p', {
          textContent:
            p.name +
            (p.here
              ? ' is at the door'
              : ', ' + new Date(p.day + 'T12:00').toLocaleDateString('en-US', { weekday: 'long', month: 'short', day: 'numeric' })),
          style: 'margin:0 0 6px;font-weight:700',
        }),
        el(
          'div',
          { className: 'row' },
          ...(p.here ? [] : [el('button', { textContent: "It's here", onclick: () => pk({ id: p.id, here: true }) })]),
          el('button', { textContent: p.here ? 'Brought it in' : 'Remove', className: p.here ? '' : 'q', onclick: () => pk({ id: p.id }) }),
        ),
      ),
    ),
  );
  $('cdl').replaceChildren(
    ...S.counting.map(([n, d]) => el('div', { textContent: n + ': ' + (d > 1 ? d + ' days' : d ? 'tomorrow' : 'today') })),
    ...S.passed.map((n) => el('div', { textContent: n + ': already passed' })),
    ...S.unread.map((n) => el('b', { textContent: 'I could not read "' + n + '". Try: Goa trip 3/14/2027', style: 'display:block' })),
  );
  $('look').disabled = S.finding || !S.can_find;
  $('fm').textContent = !S.can_find
    ? 'Add a GIPHY key by running setup on the Pi.'
    : S.finding
      ? 'Looking for new ones. This can take a few minutes.'
      : S.finds.length
        ? 'Pick the ones you like. The rest disappear by themselves.'
        : 'Nothing waiting. New ones arrive each night.';
  const fk = S.finds.map((f) => f.name).join();
  if (fk !== fhad) {
    fhad = fk;
    $('fl').replaceChildren(
      ...S.finds.map((f) => {
        const im = el('img', { alt: f.about });
        fetch('/finds/' + f.name, { headers: { 'X-Pin': pin } })
          .then((r) => r.blob())
          .then((b) => (im.src = URL.createObjectURL(b)));
        const go = (ok) => () =>
          call('/find', { name: f.name, ok }).then((r) => {
            tick().then(() => {
              if (r.say) $('fm').textContent = r.say;
            });
          });
        return el(
          'div',
          {},
          im,
          el('button', { textContent: 'Add it', onclick: go(true) }),
          el('button', { textContent: 'No', className: 'q', onclick: go(false) }),
        );
      }),
    );
  }
  if (first) {
    $('pkd').value = $('lvd').value = S.today;
    $('tday').value = T.day ?? '';
    for (const k in BN) $('b-' + k).value = T.day === null ? 'weekly' : T.bins[k] || '';
    for (const k of ['station', 'trains', 'message', 'flight', 'wake', 'wake_weekend', 'sleep']) $(k).value = S[k];
    $('facts').value = S.house_facts.join('\\n');
    for (const k of ['family', 'birthdays', 'countdowns', 'tennis', 'cricket', 'wheels', 'topics']) $(k).value = S[k].join('\\n');
    const known = G.flatMap((g) => g[1]),
      rest = S.scenes.filter((k) => !known.includes(k));
    const groups = G.concat(rest.length ? [['More', rest]] : []);
    $('chips').replaceChildren(
      ...['', ...groups.map((g) => g[0])].map((g) => {
        const b = el('button', { textContent: g || 'All', onclick: () => ((group = g), show()) });
        b.dataset.g = g;
        return b;
      }),
    );
    $('groups').replaceChildren(
      ...groups.map(([t, ks, mix]) => {
        const all = mix && el('button', { className: 'q', ariaLabel: 'Play all: ' + t, onclick: () => (S.mode === mix ? set({ mode: 'auto' }, 'Back to the mix') : set({ mode: mix }, t + ', coming up')) }),
          d = el(
            'section',
            { className: 'grp' },
            el('div', { className: 'head' }, el('h3', { textContent: t }), ...(all ? [all] : [])),
            el(
              'div',
              { className: 'scenes' },
              ...ks
                .filter((k) => S.scenes.includes(k))
                .map((k) => {
                  const w = el('button', { className: 'scn', id: 'x-' + k, onclick: () => pick(k) }, pic(k), el('b', { textContent: N[k] }), el('small'), el('i', { hidden: true }));
                  w.dataset.k = k;
                  return w;
                }),
            ),
          );
        if (all) all.dataset.m = mix;
        d.dataset.g = t;
        return d;
      }),
    );
    first = 0;
    return show();
  }
};
// a tap on a scene: put it up, or in and out of the mix
const pick = (k) => {
  if (mixing) {
    S.off = S.off.includes(k) ? S.off.filter((q) => q !== k) : [...S.off, k];
    show();
    return set({ off: S.off });
  }
  return S.mode === k && !S.picture ? set({ mode: 'auto' }, 'Back to the mix') : set({ mode: k }, N[k] + ', coming up');
};
// one photo, big, with everything you can do with it
const look = (n) => {
  photo = n;
  pics[n].then((u) => ($('phb').src = u));
  $('phl').value = S.called[n] || '';
  $('phd').value = S.taken[n] || '';
  $('phn').textContent = '';
  $('phs').textContent = S.picture === n ? 'Take it down' : 'Show on the wall';
  open('photo');
};
// ask the wall how it is, and show it
const tick = async () => {
  try {
    S = await call('/status');
    $('lock').hidden = true;
    $('app').hidden = false;
    show();
  } catch (e) {
    if (e === 'pin') {
      $('lock').hidden = false;
      $('app').hidden = true;
      return false;
    }
    $('nowt').textContent = 'No answer';
    $('now').textContent = 'The Pi is not answering.';
  }
  return true;
};
$('lock').onsubmit = async (e) => {
  e.preventDefault();
  pin = $('pin').value;
  if (await tick()) {
    try {
      localStorage.pin = pin;
    } catch {}
  } else $('bad').textContent = why.startsWith('Too') ? why : 'That PIN is not right.';
};
// leaving on time
const lv = (o) =>
  call('/leave', o).then(async (r) => {
    await tick();
    $('lvm').textContent = r.say || '';
    return r.ok;
  });
$('lva').onclick = () =>
  lv({
    name: $('lvn').value,
    day: $('lvd').value,
    time: $('lvt').value,
    travel: $('lvg').value === '' ? null : +$('lvg').value,
    repeat: $('lvr').value,
  }).then((ok) => {
    if (ok) $('lvn').value = '';
  });
// the focus timer
const fc = (o) => call('/focus', o).then(tick);
$('fcgo').onclick = () => fc({ do: 'start', name: $('fcn').value, work: +$('fcw').value, rest: +$('fcb').value, rounds: +$('fcr').value });
$('fcp').onclick = () => fc({ do: S.focus.paused ? 'resume' : 'pause' });
$('fcx').onclick = () => fc({ do: 'stop' });
$('phl').onchange = async () => {
  const label = $('phl').value,
    r = await call('/called', { name: photo, label });
  $('phn').textContent = r.ok ? (label.trim() ? 'Saved. It takes a minute to reach Google Home.' : 'Name removed.') : r.say;
  tick();
};
$('phd').onchange = () => call('/taken', { name: photo, day: $('phd').value }).then(tick).then(() => toast('Date saved'));
$('phs').onclick = () => (S.picture === photo ? set({ picture: '' }, 'Back to the mix') : set({ picture: photo }, 'Coming up'));
$('phx').onclick = () => {
  if (!confirm('Remove this photo from the wall? You cannot undo this.')) return;
  $('d-photo').close();
  call('/unphoto', { name: photo }).then(tick).then(() => toast('Photo removed'));
};
$('phm').onclick = () => {
  all = 1;
  show();
};
// love notes
const nt = (o) =>
  call('/note', o).then(async (r) => {
    await tick();
    $('nm').textContent = r.say || '';
    return r.ok;
  });
$('na').onclick = () =>
  nt({ text: $('nt').value, name: $('nf').value, day: $('nd').value, time: $('nh').value }).then((ok) => {
    if (ok) $('nt').value = $('nd').value = $('nh').value = '';
  });
// ideas for party questions
const IB = [
    ['Biryani or tacos?', 'Biryani, Tacos'],
    ['Best movie snack?', 'Popcorn, Nachos, Samosa, Candy'],
    ['Beach or mountains?', 'Beach, Mountains'],
    ['Best superpower?', 'Flying, Invisible, Time travel, Mind reading'],
    ['Who is the best dancer here?', 'You, Me, The dog'],
    ['Morning or night person?', 'Morning, Night'],
    ['Next song?', 'Bollywood, Hip hop, Pop, Rock'],
    ['Does pineapple go on pizza?', 'Yes, Never'],
    ['Chai or coffee?', 'Chai, Coffee'],
    ['One more drink?', 'Yes!, Water please'],
  ],
  gm = (o) =>
    call('/party', o).then(async (r) => {
      gsay = r.say || '';
      await tick();
      if (gsay) $('gs').textContent = gsay;
      setTimeout(() => (gsay = ''), 5000);
    });
$('gq').replaceChildren(
  ...IB.map(([q], n) => el('option', { value: n, textContent: q })),
  el('option', { value: '', textContent: 'My own question' }),
);
$('gq').onchange = () => {
  const q = IB[$('gq').value] || ['', ''];
  $('gt').value = q[0];
  $('ga').value = q[1];
};
$('gq').onchange();
$('gp').onclick = () => gm({ do: 'poll', question: $('gt').value, options: $('ga').value.split(',') });
$('gd').onclick = () => gm({ do: 'draw' });
$('ge').onclick = () => gm({ do: 'end' });
$('gc').onclick = () => gm({ do: 'clear' });
$('gk').onclick = () => gm({ do: 'keep' });
// what the host types and saves
$('sendw').onclick = () => {
  $('wm').textContent = '';
  set({ wheels: $('wheels').value.split('\\n') }, 'Wheels saved');
};
$('sendk').onclick = () => set({ cricket: $('cricket').value.split('\\n') }, 'Teams saved');
$('wfb').onclick = () =>
  call('/wifi', { show: true }).then(async (r) => {
    await tick();
    $('wfm').textContent = r.say || '';
  });
$('sendtr').onclick = () => set({ station: $('station').value, trains: $('trains').value }, 'Trains saved');
// downloads: the log and the backup
$('csv').onclick = async () => {
  try {
    const r = await fetch('/log.csv', { headers: { 'X-Pin': pin } });
    if (!r.ok) throw 0;
    const l = el('a', { href: URL.createObjectURL(await r.blob()), download: 'wall-log.csv' });
    l.click();
    setTimeout(() => URL.revokeObjectURL(l.href), 60000);
  } catch {
    $('px').textContent = 'The log could not be fetched. Try again.';
  }
};
$('bkd').onclick = async () => {
  $('bkd').disabled = true;
  $('bkm').textContent = 'Packing. This can take a minute.';
  try {
    const r = await fetch('/backup', { headers: { 'X-Pin': pin } });
    if (!r.ok) throw 0;
    const u = URL.createObjectURL(await r.blob());
    el('a', { href: u, download: 'party-wall-' + S.today + '.zip' }).click();
    setTimeout(() => URL.revokeObjectURL(u), 60000);
    $('bkm').textContent = 'Done. Look in your downloads.';
  } catch {
    $('bkm').textContent = 'That did not work. Try again.';
  }
  $('bkd').disabled = false;
  tick();
};
$('bku').onchange = async (e) => {
  const f = e.target.files[0];
  e.target.value = '';
  if (!f || !confirm('Replace the settings here with the ones in this backup? Photos here are kept.')) return;
  $('bkm').textContent = 'Bringing it back. This can take a few minutes.';
  try {
    const r = await call('/restore', f, true);
    if (r.ok) first = 1;
    await tick();
    $('bkm').textContent = r.say;
  } catch {
    $('bkm').textContent = 'That did not work. Try again.';
  }
};
// bins and packages
const BN = { trash: 'Trash', recycling: 'Recycling', compost: 'Compost' };
$('tbins').replaceChildren(
  ...Object.entries(BN).map(([k, n]) =>
    el(
      'label',
      { textContent: n },
      el(
        'select',
        { id: 'b-' + k },
        ...[
          ['weekly', 'Every week'],
          ['now', 'Every 2 weeks, from this one'],
          ['next', 'Every 2 weeks, from the next'],
          ['', 'Never'],
        ].map(([v, t]) => el('option', { value: v, textContent: t })),
      ),
    ),
  ),
);
$('sendb').onclick = () =>
  set({ trash_day: $('tday').value === '' ? null : +$('tday').value, bins: Object.fromEntries(Object.keys(BN).map((k) => [k, $('b-' + k).value])) }, 'Trash day saved');
$('tout').onclick = () => set({ trash_out: !S.trash.out });
$('tlate').onclick = () => set({ trash_later: !S.trash.later });
const pk = (o) =>
  call('/package', o).then(async (r) => {
    await tick();
    $('pkm').textContent = r.say || '';
    return r.ok;
  });
$('pka').onclick = () =>
  pk({ name: $('pkn').value, day: $('pkd').value }).then((ok) => {
    if (ok) $('pkn').value = '';
  });
$('sendc').onclick = () => set({ countdowns: $('countdowns').value.split('\\n') }, 'Countdowns saved');
$('who').onclick = (e) => {
  const b = e.target.closest('button');
  if (b)
    call('/mine', { name: b.dataset.n, on: b.dataset.on === '1' })
      .then((a) => {
        $('whom').textContent = a.say || 'Done!';
        setTimeout(tick, 300);
      })
      .catch(() => ($('whom').textContent = 'That did not work. Try again.'));
};
$('sendh').onclick = () => set({ family: $('family').value.split('\\n'), birthdays: $('birthdays').value.split('\\n') }, 'Names saved');
$('sendr').onclick = () => set({ wake: $('wake').value, wake_weekend: $('wake_weekend').value, sleep: $('sleep').value }, 'Times saved');
// good morning, good night, on and off
$('up1').onclick = () => set({ up: true }, 'Good morning!');
$('bed1').onclick = () => set({ bed: true }, 'Good night!');
$('pow1').onclick = () => set({ power: !!S.dark });
$('look').onclick = () => call('/find', { look: true }).then(() => setTimeout(tick, 600));
$('sendq').onclick = () => set({ topics: $('topics').value.split('\\n') }, 'Topics saved');
$('sendt').onclick = () => set({ tennis: $('tennis').value.split('\\n') }, 'Players saved');
$('bye').onclick = () => set({ goodbye: true }, 'Hope it was fun!');
$('every').onchange = () => set({ every: +$('every').value }, 'Saved');
$('bright').oninput = () => (moved = Date.now());
$('bright').onchange = () => set({ bright: +$('bright').value });
$('auto').onclick = $('back').onclick = () => set({ mode: 'auto' }, 'Back to the mix');
// the tabs, with little pixel icons
const ICONS = {
    scenes: ['#########', '#.......#', '#.#...#.#', '#.......#', '#.#...#.#', '#..###..#', '#.......#', '#########', '...###...'],
    party: ['....#....', '#...#...#', '.#.....#.', '...###...', '##.###.##', '...###...', '.#.....#.', '#...#...#', '....#....'],
    plans: ['.##...##.', '#########', '#########', '#.......#', '#.##.##.#', '#.......#', '#.##.##.#', '#.......#', '#########'],
    photos: ['#########', '#.......#', '#.##....#', '#.##....#', '#.....#.#', '#..#.####', '#.#######', '#########', '.........'],
    setup: ['..##.....', '#########', '..##.....', '.....##..', '#########', '.....##..', '.##......', '#########', '.##......'],
  },
  tab = (t) => {
    document.body.dataset.tab = t;
    for (const p of document.querySelectorAll('.pane')) p.hidden = p.id !== 'p-' + t;
    for (const b of $('tabs').children) b.setAttribute('aria-pressed', b.dataset.t === t);
    try {
      localStorage.tab = t;
    } catch {}
  };
for (const b of $('tabs').children) {
  const s = document.createElementNS('http://www.w3.org/2000/svg', 'svg'),
    p = document.createElementNS('http://www.w3.org/2000/svg', 'path');
  s.setAttribute('viewBox', '0 0 9 9');
  s.setAttribute('aria-hidden', 'true');
  p.setAttribute('fill', 'currentColor');
  p.setAttribute('shape-rendering', 'crispEdges');
  p.setAttribute('d', ICONS[b.dataset.t].flatMap((r, y) => [...r].map((c, x) => (c === '#' ? `M${x} ${y}h1v1h-1z` : ''))).join(''));
  s.append(p);
  b.prepend(s);
  b.onclick = () => {
    tab(b.dataset.t);
    scrollTo(0, 0);
  };
}
// a tile for every tool, and a bar with its name, a pin and a cross on top of every panel
for (const [k, t] of Object.entries(TOOLS)) $('t-' + t[0]).append(tile(k));
for (const d of document.querySelectorAll('dialog')) {
  const k = d.id.slice(2),
    title = el('h2', { textContent: d.dataset.title, id: 'h-' + k, tabIndex: -1, autofocus: true }),
    bar = el('div', { className: 'bar' }, ...(TOOLS[k] ? [pic(TOOLS[k][1])] : []), title);
  if (TOOLS[k]) {
    const b = el('button', {
      className: 'pin q',
      onclick: () => {
        pins = pins.includes(k) ? pins.filter((q) => q !== k) : [...pins, k];
        try {
          localStorage.pins = JSON.stringify(pins);
        } catch {}
        pinned();
        show();
        toast(pins.includes(k) ? 'Now in your shortcuts' : 'Gone from your shortcuts');
      },
    });
    b.dataset.k = k;
    bar.append(b);
  }
  bar.append(el('button', { className: 'x', textContent: '\\u2715', ariaLabel: 'Close', onclick: () => d.close() }));
  d.prepend(bar);
  d.setAttribute('aria-labelledby', title.id);
  // a tap next to the panel closes it too
  d.addEventListener('click', (e) => {
    const r = d.getBoundingClientRect();
    if (e.target === d && (e.clientY < r.top || e.clientY > r.bottom || e.clientX < r.left || e.clientX > r.right)) d.close();
  });
}
pinned();
$('four').append(...['house', 'sky', 'art', 'trippy'].map(pic));
$('mixb').onclick = () => open('mix');
$('segs').onclick = () => ((mixing = false), show());
$('segm').onclick = () => ((mixing = true), show());
let t0;
try {
  t0 = localStorage.tab;
} catch {}
tab($('p-' + t0) ? t0 : 'scenes');
$('scanb').onclick = () => set({ mode: 'scan' }, 'Guest code, coming up');
$('skip').onclick = () => set({ skip: true }, 'Something new, coming up');
$('sendm').onclick = () => set({ message: $('message').value }, 'Your message is on its way');
$('sendf').onclick = () => set({ flight: $('flight').value, mode: 'flight' }, 'Looking for your flight');
$('sendx').onclick = () => set({ house_facts: $('facts').value.split('\\n') }, 'Facts saved');
$('clear').onclick = () => set({ reset_scores: true }, 'High scores cleared');
// the switches to have in Google Home
const voices = () => {
  $('voices').children.length ||
    $('voices').replaceChildren(
      ...Object.entries(S.voices).map(([k, name]) =>
        el('label', { className: 's' }, el('input', { type: 'checkbox', value: k, onchange: () => set({ voice: [...$('voices').querySelectorAll(':checked')].map((x) => x.value) }) }), name),
      ),
    );
  for (const x of $('voices').querySelectorAll('input')) x.checked = S.voice.includes(x.value);
};
for (const k of ['guests', 'approve', 'routine', 'moves']) $(k).onchange = (e) => set({ [k]: e.target.checked });
// photos: made small on the phone, then sent
const shrink = (f) =>
  new Promise((ok, no) => {
    const m = new Image(),
      u = URL.createObjectURL(f);
    m.onload = () => {
      const k = Math.min(m.width, m.height),
        c = el('canvas', { width: 192, height: 192 }),
        g = c.getContext('2d');
      g.imageSmoothingQuality = 'high';
      g.drawImage(m, (m.width - k) / 2, (m.height - k) / 2, k, k, 0, 0, 192, 192);
      URL.revokeObjectURL(u);
      c.toBlob(ok, 'image/jpeg', 0.92);
    };
    m.onerror = no;
    m.src = u;
  });
// The date is written inside the photo, as 2024:08:16 10:30:00.
const takenOn = async (f) => {
  const s = new TextDecoder('latin1').decode(await f.arrayBuffer()),
    d = [...s.matchAll(/((?:19|20)\\d\\d):([01]\\d):([0-3]\\d) [0-2]\\d:[0-5]\\d:/g)].map((m) => m[1] + '-' + m[2] + '-' + m[3]).sort();
  return d[0] || '';
};
$('up').onchange = async (e) => {
  const fs = [...e.target.files];
  let n = 0,
    bad = '';
  for (const f of fs) {
    $('upm').textContent = `Adding ${n + 1} of ${fs.length}`;
    try {
      const r = await call('/photo', f.type === 'image/gif' ? f : await shrink(f), true, { 'X-Taken': await takenOn(f).catch(() => '') });
      if (r.ok) n++;
      else bad = r.say;
    } catch {
      bad = 'Some files could not be opened.';
    }
  }
  $('upm').textContent = `Added ${n}. ${bad}`;
  e.target.value = '';
  tick();
};
tick().then((ok) =>
  setInterval(() => {
    if (!$('app').hidden && !document.hidden) tick();
  }, 4000),
);
</script>"""


# A card to print or hold up. It holds only addresses, never the PIN.
CARD = """<!DOCTYPE html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Scan me</title><style>""" + STYLE + """
#card{text-align:center;padding:28px 20px}#card img{width:100%;max-width:340px;margin:18px auto;background:#fff}#card p{margin:0}.two{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:14px;font-weight:700}#card .two img{margin:8px auto}
@media print{body{background:#fff}nav{display:none!important}main{padding:0;max-width:none}#card{width:100mm;margin:0 auto;border:1.2mm solid #3a1c5c;break-inside:avoid;background:#fff}#card img{width:70mm}#card .two img{width:100%}}</style>
<main>
<nav class=row><button id=guest>Guest</button><button id=host>Host</button><button id=both hidden>Guest + Wi-Fi</button></nav>
<section id=card>
<h1 id=t></h1>
<p id=s></p><img id=q alt="">
<div id=two class=two hidden>
<div>1. Join the Wi-Fi<img id=q1 alt="Wi-Fi QR code"></div>
<div>2. Open the wall<img src="/qr/guest.png" alt="Guest page QR code"></div></div>
<p id=w></p>
</section>
<nav class=row><button id=pr>Print this card</button><a class=file href="/">Back to controls</a></nav>
</main><script>
const $ = (i) => document.getElementById(i),
  T = {
    guest: ['Put it on our wall!', 'Scan to send a picture, say hi or play the game.', 'Join our Wi-Fi first.'],
    host: ['Host controls', 'Scan to run the wall.', 'You need the host PIN the first time. Works on the house Wi-Fi.'],
    both: ['Put it on our wall!', 'Send a picture, say hi or play along.', 'Point your camera at each code, in order.'],
  };
const show = () => {
  const h = location.hash.slice(1),
    k = T[h] && (h !== 'both' || !$('both').hidden) ? h : 'guest';
  $('two').hidden = k !== 'both';
  $('q').hidden = k === 'both';
  [$('t').textContent, $('s').textContent, $('w').textContent] = T[k];
  if (k !== 'both') $('q').src = '/qr/' + k + '.png';
  $('q').alt = 'QR code for the ' + k + ' page';
  for (const b of ['guest', 'host', 'both']) $(b).setAttribute('aria-pressed', b === k);
};
for (const b of ['guest', 'host', 'both'])
  $(b).onclick = () => {
    location.replace('#' + b);
  };
onhashchange = show;
show();
$('pr').onclick = () => print();
let pin = '';
try {
  pin = localStorage.pin || '';
} catch {}
if (pin)
  fetch('/qr/wifi.png', { headers: { 'X-Pin': pin } })
    .then((r) => (r.ok ? r.blob() : null))
    .then((b) => {
      if (b) {
        $('q1').src = URL.createObjectURL(b);
        $('both').hidden = false;
        show();
      }
    })
    .catch(() => {});
</script>"""


class Door:
    """Checks the PIN. A phone that guesses gets shut out for longer and longer, before its next guess is even looked at."""
    TRIES, STRANGERS, SPELL = 5, 20, 600  # wrong ones per phone; and from all unknown phones together, per ten minutes

    def __init__(self):
        self.lock, self.wrong, self.known, self.lately = threading.Lock(), {}, set(), []

    def check(self, who, said, pin):
        """None if the PIN is right, otherwise what to tell them."""
        with self.lock:
            now = time.time()
            self.wrong = {k: w for k, w in self.wrong.items() if now - w["at"] < 86400}
            self.lately = [t for t in self.lately if now - t < self.SPELL]
            mine = self.wrong.get(who, {"n": 0, "last": "", "until": 0, "at": now})
            left = max(mine["until"], self.lately[-self.STRANGERS] + self.SPELL if who not in self.known and len(self.lately) >= self.STRANGERS else 0) - now
            if left > 0:
                return f"Too many wrong PINs. Try again in {math.ceil(left / 60)} min."
            if hmac.compare_digest(said.encode(), pin.encode()):
                self.wrong.pop(who, None)
                self.known.add(who)
                return None
            if said and said != mine["last"]:  # an open page repeating an old PIN is not guessing
                n = mine["n"] + 1
                self.wrong[who] = {"n": n, "last": said, "at": now, "until": now + min(3600, 60 * 2 ** (n - self.TRIES)) if n >= self.TRIES else 0}
                self.lately.append(now)
            return "PIN needed"


class Server(ThreadingHTTPServer):
    """One small Pi can only talk to so many at once; the rest are turned away instead of piling up."""
    daemon_threads = True
    room = threading.BoundedSemaphore(64)

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)  # a phone that left halfway is not worth a word

    def process_request(self, request, client_address):
        """Let a visitor in if there is room."""
        if not self.room.acquire(blocking=False):
            return self.shutdown_request(request)
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.room.release()
            raise

    def process_request_thread(self, request, client_address):
        """Serve a visitor, and make room again."""
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()


def our_name(host):
    """True if a browser asked for this Pi by its address or home name, not by some website's name pointed at it."""
    name = host.rsplit(":", 1)[0].lower()
    return bool(re.fullmatch(r"[\d.]*|[a-z0-9-]+(\.(local|lan|home))?", name))


def handler(board):
    """The web server's rules for one board."""
    # `door` counts wrong PINs. `made` keeps the last preview, so that many phones cost no more than one.
    door, moving, made = Door(), threading.Lock(), {"of": None, "gif": b""}

    class H(BaseHTTPRequestHandler):
        timeout = 20

        def reply(self, kind, body, code=200, keep="no-store"):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", keep)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def json(self, value, code=200):
            self.reply("application/json", json.dumps(value).encode(), code)

        def host(self):
            """True if the PIN is right."""
            no = door.check(self.client_address[0], self.headers.get("X-Pin", ""), board.cfg["pin"])
            if no is None:
                return True
            self.close_connection = True
            self.json({"say": no}, 403)
            return False

        # Only answer to the Pi's own name. That stops other websites from using a visitor's browser to get in.
        def parse_request(self):
            if not super().parse_request():
                return False
            if our_name(self.headers.get("Host", "")):
                return True
            self.close_connection = True
            self.reply("text/plain", b"Not found", 404)
            return False

        def do_GET(self):
            # The pages themselves are open to everybody on the Wi-Fi. Whatever is private asks for the PIN with self.host().
            path = self.path.split("?")[0]
            if path in ("/", "/g"):
                self.reply("text/html; charset=utf-8", (HOST if path == "/" else GUEST).encode())
            elif path == "/art.png":
                self.reply("image/png", ART, keep="public, max-age=31536000, immutable")
            elif path == "/qr":
                self.reply("text/html; charset=utf-8", CARD.encode())
            elif path in ("/qr/guest.png", "/qr/host.png"):
                link = board.find_address()
                if not link:
                    return self.reply("text/plain", b"The Pi is not on the Wi-Fi yet", 503)
                self.reply("image/png", qr_picture(link if "guest" in path else link[:-1]))
            elif path == "/qr/wifi.png":
                if self.host():
                    text = wifi_text(board.cfg)
                    self.reply("image/png", qr_picture(text)) if text else self.reply("text/plain", b"No Wi-Fi saved", 404)
            elif path == "/backup":
                if self.host():
                    with make_backup(board.cfg) as f:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/zip")
                        self.send_header("Content-Length", str(os.fstat(f.fileno()).st_size))
                        self.send_header("Cache-Control", "no-store")
                        self.end_headers()
                        shutil.copyfileobj(f, self.wfile)
                    with board.lock:
                        board.cfg["backed_up"] = today().isoformat()
                        save(board.cfg)
            elif path == "/log.csv":
                if self.host():
                    out = b""
                    for name in (f"{LOG.path}.old", LOG.path):
                        if LOG.path and os.path.exists(name):
                            with open(name, "rb") as f:
                                part = f.read()
                            out += part.split(b"\n", 1)[-1] if out else part
                    self.reply("text/csv; charset=utf-8", out or (",".join(Log.COLUMNS) + "\r\n").encode())
            elif path == "/frame.rgb":
                self.reply("application/octet-stream", board.frame().tobytes())
            elif path in ("/frame.png", "/frame.gif"):
                if path == "/frame.png":
                    out = io.BytesIO()
                    board.frame().copy().save(out, "PNG")
                    return self.reply("image/png", out.getvalue())
                frames = board.frames()
                with moving:  # Pillow leaves notes on the pictures while saving, so never two phones at once; and one GIF serves them all
                    if made["of"] is not frames:
                        out, first = io.BytesIO(), frames[0].copy()
                        first.save(out, "GIF", save_all=True, append_images=[f.copy() for f in frames[1:]], duration=getattr(frames, "ms", STEP_MS), loop=0)
                        made.update(of=frames, gif=out.getvalue())
                    gif = made["gif"]
                self.reply("image/gif", gif)
            elif path == "/scores":
                self.json(board.cfg["scores"])
            elif path == "/party":
                self.json({"on": board.cfg["guests"], "game": board.playing(self.client_address[0])})
            elif path == "/status":
                if self.host():
                    self.json(board.status())
            elif path == "/power":
                if self.host():
                    self.json({**board.power(), "switches": board.switches()})
            elif path[:7] in ("/media/", "/finds/") and path[7:] in photos(MEDIA if path[1] == "m" else FINDS):
                if self.host():
                    with open(os.path.join(MEDIA if path[1] == "m" else FINDS, path[7:]), "rb") as f:
                        self.reply("image/png", f.read())
            else:
                self.reply("text/plain", b"Not found", 404)

        def do_POST(self):
            # JSON or the PIN header is always required, which other websites cannot send here.
            limit = {"/settings": 8000, "/review": 500, "/unphoto": 500, "/photo": 12_000_000, "/find": 500,
                     "/guest": 40_000, "/score": 500, "/package": 500, "/leave": 500, "/focus": 500, "/taken": 500, "/called": 500, "/party": 1000, "/play": 12_000, "/spin": 500, "/note": 1000, "/mine": 500, "/wifi": 500, "/restore": 600_000_000}.get(self.path)
            try:
                size = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                size = 0
            if limit is None or (self.path not in ("/photo", "/restore") and self.headers.get("Content-Type") != "application/json"):
                self.close_connection = True
                return self.reply("text/plain", b"Not found", 404)
            # These three are for guests. Everything else needs the PIN.
            if self.path not in ("/guest", "/score", "/play") and not self.host():
                return
            # The size is checked before anything is read.
            if not 0 < size <= limit:
                self.close_connection = True
                return self.json({"say": "That is too big. Try a smaller one."}, 413)
            if self.path == "/restore":
                return self.take_back(size)
            raw = self.rfile.read(size)
            try:
                if self.path == "/photo":
                    try:
                        with PICTURES:
                            name = add_photo(raw)
                        if re.fullmatch(r"\d{4}-\d\d-\d\d", self.headers.get("X-Taken", "")):
                            board.date_photo(name, self.headers["X-Taken"])
                    except ValueError as e:
                        raise e if str(e) else ValueError("That picture could not be read.")
                    except Exception:
                        raise ValueError("That picture could not be read. Try a JPEG, PNG or GIF.")
                    return self.json({"ok": True})
                new = json.loads(raw)
                if not isinstance(new, dict):
                    raise ValueError("Bad request")
                if self.path == "/settings":
                    board.change(new)
                elif self.path == "/review":
                    board.review(new)
                elif self.path == "/find":
                    if new.get("look") and board.cfg["giphy_key"]:
                        threading.Thread(target=board.find_now, daemon=True).start()
                    elif "name" in new:
                        board.finds.decide(new["name"], new.get("ok") is True)
                elif self.path == "/party":
                    with PICTURES:
                        return self.json({"ok": True, "say": board.host_game(new)})
                elif self.path == "/play":
                    return self.json({"ok": True, "say": board.play(new, self.client_address[0])})
                elif self.path == "/spin":
                    return self.json({"ok": True, "say": board.spin(new)})
                elif self.path == "/wifi":
                    return self.json({"ok": True, "say": board.show_wifi()})
                elif self.path == "/mine":
                    board.mine(new, self.client_address[0])
                elif self.path == "/note":
                    board.note(new)
                elif self.path == "/leave":
                    board.leave(new)
                elif self.path == "/focus":
                    board.timer(new)
                elif self.path == "/taken":
                    board.date_photo(new.get("name"), new.get("day"))
                elif self.path == "/called":
                    board.name_photo(new.get("name"), new.get("label"))
                elif self.path == "/package":
                    board.package(new)
                elif self.path == "/unphoto":
                    if new.get("name") in photos():
                        board.date_photo(new["name"], "")
                        board.name_photo(new["name"], "")
                        os.remove(os.path.join(MEDIA, new["name"]))
                elif self.path == "/score":
                    best = board.score(new)
                    return self.json({"ok": True, "best": best, "scores": board.cfg["scores"]})
                else:
                    return self.json({"ok": True, "say": board.ask(new, self.client_address[0])})
            # A ValueError holds a sentence for whoever pressed the button.
            except ValueError as e:
                return self.json({"say": str(e)}, 400)
            self.json({"ok": True})

        def take_back(self, size):
            try:
                if shutil.disk_usage(os.path.dirname(CONFIG)).free < size * 2 + 50_000_000:
                    raise ValueError("There is not enough room on the Pi for that.")
                with tempfile.TemporaryFile(dir=os.path.dirname(CONFIG)) as f:
                    while size:  # in pieces, to spare the Pi's memory
                        piece = self.rfile.read(min(size, 65536))
                        if not piece:
                            raise ValueError("The backup did not arrive in one piece. Try again.")
                        f.write(piece)
                        size -= len(piece)
                    f.seek(0)
                    self.json({"ok": True, "say": board.restore(f)})
            except ValueError as e:
                self.close_connection = True
                self.json({"say": str(e)}, 400)

        def log_message(self, *_):
            pass
    return H


# ---------- commands ----------
def connect_spotify(cfg):
    """Sign in to Spotify, once."""
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    print("\n1. Open this address on your Mac and click Agree:\n")
    print("https://accounts.spotify.com/authorize?" + urllib.parse.urlencode({
        "client_id": cfg["client_id"], "response_type": "code", "redirect_uri": REDIRECT, "state": state,
        "scope": "user-read-currently-playing", "code_challenge_method": "S256", "code_challenge": challenge}))
    print("\n2. The next page will fail to load. That is expected.")
    back = input("   Copy its whole address from the address bar and paste it here:\n> ").strip()
    q = urllib.parse.parse_qs(urllib.parse.urlparse(back).query)
    if q.get("state") != [state] or "code" not in q:
        sys.exit("That address doesn't match this sign-in. Run setup again and paste the full address.")
    code, body, _ = fetch(Spotify.TOKEN, {"grant_type": "authorization_code", "code": q["code"][0],
        "redirect_uri": REDIRECT, "client_id": cfg["client_id"], "code_verifier": verifier})
    if code != 200:
        sys.exit(f"Spotify refused the sign-in ({code}): {body.decode(errors='replace')[:200]}")
    cfg["refresh_token"] = json.loads(body)["refresh_token"]
    print("Spotify is connected.")


def setup():
    """Ask for everything the wall needs. Enter keeps what is there."""
    cfg = load()
    # The Pixoo: look for it, or type its address.
    if input("Look for your Pixoo? This asks Divoom's website, so set it up in their app first (y/n): ").strip().lower().startswith("y"):
        try:
            found = Pixoo.find()
        except Exception as e:
            found = []
            print("The search failed:", e)
        for name, ip in found:
            print(f"  Found {name} at {ip}")
        if not found:
            print("  None found. Its address is in the Divoom app's device settings.")
        elif len(found) == 1 and home_ip(found[0][1]):
            cfg["pixoo"] = home_ip(found[0][1])
    new = input(f"Pixoo IP address (Enter to keep '{cfg['pixoo']}'): ").strip()
    if new:
        if home_ip(new):
            cfg["pixoo"] = home_ip(new)
        else:
            print("Skipped: that isn't a home network address like 10.0.0.25.")
    # Keys. Each is optional, and what it is for stays off without it.
    new = input("Spotify Client ID (Enter to keep or skip): ").strip()
    if new:
        cfg["client_id"] = new
        connect_spotify(cfg)
    new = input("GIPHY API key for daily finds (Enter to keep or skip): ").strip()
    if new:
        cfg["giphy_key"] = new
    new = input("511.org key for Caltrain times (Enter to keep or skip): ").strip()
    if new:
        cfg["transit_key"] = new
        # Try the key at once, so that a typing mistake shows now.
        trains = Trains(cfg)
        try:
            trains.poll()
            if trains.found:
                print(f"  It works. Trains found from {cfg['station']}: {len(trains.found)}")
            else:
                print(f"  The key works, but nothing is leaving {cfg['station']} right now. Stations with trains: {', '.join(trains.stations) or 'none'}")
        except Exception as e:
            print("  Saved, but the test failed:", e if isinstance(e, RuntimeError) else type(e).__name__)
    # For the guests' QR code. The password stays hidden while it is typed.
    new = input("Wi-Fi name for the guest QR code (Enter to keep or skip): ").strip()
    if new:
        old = cfg["wifi_name"], cfg["wifi_password"]
        cfg["wifi_name"], cfg["wifi_password"] = new, getpass.getpass("Wi-Fi password (it stays hidden as you type): ")
        try:
            qr_code(wifi_text(cfg))
        except ValueError:
            cfg["wifi_name"], cfg["wifi_password"] = old
            print("Skipped: that name and password are too long for a QR code.")
    # A flight to follow, and where home is.
    new = input(f"Flight number to track, e.g. DL417 (Enter to keep '{cfg['flight']}'): ").strip()
    if new:
        cfg["flight"] = clean_flight(new)
    new = input("Your latitude, longitude for overhead planes and weather, e.g. 40.7, -74.0 (Enter to keep or skip): ").strip()
    if new:
        try:
            lat, lon = (float(v) for v in new.split(","))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
            # Two decimals are about a kilometre: plenty for the weather, and not somebody's front door.
            cfg["lat"], cfg["lon"] = round(lat, 2), round(lon, 2)
        except ValueError:
            print("Skipped: that needs two numbers with a comma between them.")
    # The PIN is made once, and kept.
    cfg["pin"] = cfg["pin"] or f"{secrets.randbelow(10 ** 6):06d}"
    print(f"Your host PIN is {cfg['pin']}. Keep it from the guests!")
    save(cfg)
    print("Saved. Start the board with: python3 board.py")


def service():
    """Print what the Pi needs to start the wall by itself."""
    print(f"""[Unit]
Description=Matrix board
Wants=network-online.target
After=network-online.target

[Service]
User={getpass.getuser()}
ExecStart=/usr/bin/python3 "{os.path.abspath(__file__)}"
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target""")


def own_ip():
    """This Pi's address on the home network. Nothing is actually sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
        except OSError:
            return ""


def run():
    """Start the wall: the web server and one thread for each service."""
    cfg = load()
    if liven(cfg):
        save(cfg)
    if not cfg["pin"]:
        cfg["pin"] = f"{secrets.randbelow(10 ** 6):06d}"
        save(cfg)
    if cfg["mode"] not in ("auto", *SCENES, *MIXES):  # chosen before an update moved it
        cfg["mode"] = "auto"
    LOG.path, LOG.cfg = os.path.join(HERE, "wall-log.csv"), cfg
    LOG.say("wall", "started")
    board = Board(cfg)
    server = Server(("", PORT), handler(board))
    loops = [board.music_loop, board.flight_loop, board.weather_loop, board.football_loop, board.racing_loop, board.cricket_loop, board.train_loop, board.tennis_loop, board.finds_loop, board.phone_loop, board.director_loop]
    if board.cfg["pixoo"]:
        loops.append(board.pixoo_loop)
    else:
        print("No Pixoo set yet, so this only shows the live view.", flush=True)
    for loop in loops:
        threading.Thread(target=loop, daemon=True).start()
    def leave(*_):  # an update or a shutdown: let the picture that is on its way arrive first
        board.pixoo.busy.acquire(timeout=20)
        os._exit(0)
    signal.signal(signal.SIGTERM, leave)
    ip = own_ip()
    board.find_address()
    print(f"Running.\n  You:    http://{ip or '<this Pi>'}:{PORT}   PIN {cfg['pin'] if sys.stdout.isatty() else '(the one from setup)'}\n  Guests: http://{ip or '<this Pi>'}:{PORT}/g", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    {"setup": setup, "service": service, "run": run}.get(command, lambda: sys.exit(__doc__))()
