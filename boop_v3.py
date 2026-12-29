#!/usr/bin/env python3
"""Boop v3: sings with the jaw, both eyelids, the eyes, the neck and the eye lights."""

# ======================================================================
# THE BIG PICTURE
# Music comes in -> is someone singing? -> pick a position for every part
# of the head -> move them all together. Repeats 25 times a second.
#
# WHAT IS THE SAME AS V2
# How Boop hears singing, and how the jaw and blinks react to it.
# boop_v2.py is still there, unchanged, if you ever want to go back.
#
# WHAT IS NEW IN V3
# 1. One jaw servo (channel 0). Channel 1 gets no signal at all.
# 2. Two eyelid servos, so Boop can also wink and squint.
# 3. The neck turns, nods and tilts. Drums move the neck, never the mouth.
# 4. The eyes look around, and Boop has small moods when nobody is singing.
# 5. The eye lights are on while the program runs.
# 6. --find-limits moves one servo in small steps, to find its safe limits.
# 7. Your head's limits can live in a file: add @boop_head.txt to the command.
# ======================================================================
import argparse
import csv
import math
import os
import random
import select
import signal
import struct
import sys
import time
from collections import deque

# ======================================================================
# PART 1: FIXED SETTINGS
# ======================================================================
SAMPLE_RATE = 48000
FRAME_MS = 40
FRAME_SAMPLES = SAMPLE_RATE * FRAME_MS // 1000
FRAME_BYTES = FRAME_SAMPLES * 2
FRAME_S = FRAME_MS / 1000.0

# Which plug on the servo board each servo uses.
CHANNELS = {"jaw": 0, "lid_r": 2, "lid_l": 3, "turn": 4, "tilt_r": 5, "tilt_l": 6, "gaze": 7}
FIRST_LIGHT, LIGHT_COUNT = 8, 6  # Eye lights are on channels 8 to 13.

# PCA9685 servo board registers and mode switches.
REG_MODE1 = 0x00
REG_MODE2 = 0x01
REG_LED0_ON_L = 0x06
REG_PRESCALE = 0xFE
MODE1_ALLCALL = 0x01
MODE1_SLEEP = 0x10
MODE1_AI = 0x20
MODE1_RESTART = 0x80
MODE2_OUTDRV = 0x04
ALWAYS_LOW = [0x00, 0x00, 0x00, 0x10]   # A servo gets no signal. An eye light is ON.
ALWAYS_HIGH = [0x00, 0x10, 0x00, 0x00]  # An eye light is OFF. Never send this to a servo.

PWM_FREQ_HZ = 50.0
PERIOD_US = 1_000_000.0 / PWM_FREQ_HZ

# Never send a servo a pulse outside this range.
SAFE_MIN_US = 900
SAFE_MAX_US = 2100
CENTER_US = 1500

# The neck's shape, from the 3D design. Each tilt rod pushes the head from the end of a 14 mm arm.
TILT_ARM_MM = 14.0
ROD_FORWARD_MM = 34.0
ROD_SIDE_MM = 30.0
TILT_ARM_MAX_DEG = 27.0  # The arms must stay within 30 degrees of level.

# Voice level below this is treated as "no music playing".
SILENCE = 0.001

LOG_COLUMNS = [
    "time_s", "voice", "beat", "v_low", "v_hi", "band_500", "band_3500", "band_7000",
    "flux", "background", "singing", "big_note", *[f"{name}_us" for name in CHANNELS], "tapped",
]


def clamp(value, low, high):
    return max(low, min(high, value))


# ======================================================================
# PART 2: SERVO CONTROL (the nerves to the muscles)
# ======================================================================
class ServoBoard:
    """Talks to the PCA9685 board."""

    def __init__(self, bus_num, address):
        import smbus2

        self.address = address
        self.bus = smbus2.SMBus(bus_num)
        self._setup()

    def _setup(self):
        # Wake the board and set it to servo speed (50 Hz). Speed can only change while asleep.
        write = self.bus.write_byte_data
        write(self.address, REG_MODE2, MODE2_OUTDRV)
        write(self.address, REG_MODE1, MODE1_ALLCALL)
        time.sleep(0.005)
        write(self.address, REG_MODE1, MODE1_ALLCALL | MODE1_SLEEP)
        time.sleep(0.005)
        write(self.address, REG_PRESCALE, round(25_000_000.0 / (4096.0 * PWM_FREQ_HZ)) - 1)
        awake = MODE1_ALLCALL | MODE1_AI
        write(self.address, REG_MODE1, awake)
        time.sleep(0.005)
        write(self.address, REG_MODE1, awake | MODE1_RESTART)
        time.sleep(0.005)

    def move(self, pulses):
        # KEY FUNCTION: sends channels 0 to 7 in ONE message, so every servo moves together.
        # A channel that isn't in "pulses" gets no signal, so its servo goes limp.
        data = []
        for channel in range(8):
            if channel in pulses:
                ticks = round(clamp(pulses[channel], SAFE_MIN_US, SAFE_MAX_US) / PERIOD_US * 4096.0)
                data += [0x00, 0x00, ticks & 0xFF, ticks >> 8]
            else:
                data += ALWAYS_LOW
        self.bus.write_i2c_block_data(self.address, REG_LED0_ON_L, data)

    def lights(self, on):
        # The lights are wired so that LOW turns them on.
        data = (ALWAYS_LOW if on else ALWAYS_HIGH) * LIGHT_COUNT
        self.bus.write_i2c_block_data(self.address, REG_LED0_ON_L + 4 * FIRST_LIGHT, data)

    def close(self):
        self.bus.close()


class NoServos:
    """Stand-in used with --no-servo: accepts the same commands but moves nothing."""

    def move(self, pulses):
        pass

    def lights(self, on):
        pass

    def close(self):
        pass


# ======================================================================
# PART 3: SOUND FILTERS (the inner ear)
# Each filter keeps one range of pitch and measures how loud it is.
# You do not need to follow the maths in here.
# ======================================================================
class Biquad:
    def __init__(self, b0, b1, b2, a0, a1, a2):
        self.b0, self.b1, self.b2 = b0 / a0, b1 / a0, b2 / a0
        self.a1, self.a2 = a1 / a0, a2 / a0
        self.z1 = self.z2 = 0.0

    @classmethod
    def lowpass(cls, fc, q):
        w = 2.0 * math.pi * fc / SAMPLE_RATE
        alpha, c = math.sin(w) / (2.0 * q), math.cos(w)
        return cls((1 - c) / 2, 1 - c, (1 - c) / 2, 1 + alpha, -2 * c, 1 - alpha)

    @classmethod
    def bandpass(cls, fc, q):
        w = 2.0 * math.pi * fc / SAMPLE_RATE
        alpha, c = math.sin(w) / (2.0 * q), math.cos(w)
        return cls(alpha, 0.0, -alpha, 1 + alpha, -2 * c, 1 - alpha)

    def loudness(self, samples):
        # Near 0 = quiet, bigger = louder.
        b0, b1, b2, a1, a2 = self.b0, self.b1, self.b2, self.a1, self.a2
        z1, z2, total = self.z1, self.z2, 0.0
        for x in samples:
            y = b0 * x + z1
            z1 = b1 * x - a1 * y + z2
            z2 = b2 * x - a2 * y
            total += y * y
        self.z1, self.z2 = z1, z2
        return math.sqrt(total / len(samples))


# ======================================================================
# PART 4: AUDIO INPUT (the ears)
# ======================================================================
def audio_slices(fd):
    """Yield 40 ms slices of music. With no audio for half a second, yield None 25 times a second."""
    buf = bytearray()
    wait = 0.5
    while True:
        if os.name == "posix" and not select.select([fd], [], [], wait)[0]:
            wait = FRAME_S  # No music, but keep ticking so Boop can still blink and look around.
            yield None
            continue
        wait = 0.5
        chunk = os.read(fd, FRAME_BYTES)
        if not chunk:
            return  # The music feed has closed.
        buf.extend(chunk)
        while len(buf) >= FRAME_BYTES:
            yield bytes(buf[:FRAME_BYTES])
            del buf[:FRAME_BYTES]


# ======================================================================
# PART 5: IS SOMEONE SINGING? (the brain)
# ======================================================================
class SingingDetector:
    """Spots singing by checking if the voice range stands out from its own recent background."""

    def __init__(self, args):
        self.args = args
        self.history = deque(maxlen=round(args.background_s / FRAME_S))
        self.background = 0.0
        self.singing = False
        self.hold = 0
        self.prev_voice = self.prev_beat = 0.0
        self.flux = 0.0

    def update(self, voice, beat):
        a = self.args
        # Remember the last few seconds. The quieter moments show what the instruments alone sound like.
        if voice > SILENCE:
            self.history.append(voice)
        if len(self.history) >= 25:
            ordered = sorted(self.history)
            self.background = ordered[int(0.20 * (len(ordered) - 1))]

        # A drum hit makes the voice range AND the beat jump at the same instant.
        self.flux = voice / max(self.prev_voice, 1e-5)
        beat_jump = beat / max(self.prev_beat, 1e-5)
        drum_hit = not self.singing and self.flux > a.max_flux and beat_jump > 2.0
        self.prev_voice, self.prev_beat = voice, beat

        # KEY LINES: it takes a clear rise to START singing, but a smaller level KEEPS it going.
        # That stops the mouth flickering when the voice is near the limit.
        start_level = max(a.vocal_floor, self.background * a.rise)
        keep_level = max(a.vocal_floor * 0.75, self.background * a.fall)
        needed = keep_level if self.singing else start_level

        if voice >= needed and not drum_hit:
            self.singing = True
            self.hold = a.hold_frames
        elif self.hold > 0:
            self.hold -= 1  # Tiny gap between syllables: keep going for a moment.
        else:
            self.singing = False
        return self.singing


class BeatDetector:
    """Spots drum and bass hits. Only the neck uses this, never the mouth."""

    def __init__(self):
        self.average = 0.0
        self.previous = 0.0
        self.last_hit = -1.0

    def update(self, beat, now):
        jumped = beat > 1.35 * self.average and beat > 1.2 * self.previous and beat > 0.01
        hit = jumped and now - self.last_hit >= 0.3
        if hit:
            self.last_hit = now
        self.average += (beat - self.average) * 0.03  # Remembers the last second or two.
        self.previous = beat
        return hit


# ======================================================================
# PART 6: JAW AND EYELIDS (the face)
# All positions here run from 0.0 to 1.0.
# ======================================================================
class Face:
    def __init__(self, args, now):
        self.args = args
        self.jaw = 0.0        # 0 = closed, 1 = fully open
        self.lid_r = 0.0      # 0 = open, 1 = shut
        self.lid_l = 0.0
        self.big_note = 0.0   # 0 = normal singing, 1 = biggest notes
        self.was_singing = False
        self.winking = False
        self.last_blink = now
        self.blink_until = 0.0
        self.next_blink_gap = self._new_gap()

    def _new_gap(self):
        return random.uniform(self.args.blink_interval_min, self.args.blink_interval_max)

    def _glide_lid(self, lid, target, blinking):
        speed = 0.75 if blinking else 0.30 if target > lid else 0.18
        lid += (target - lid) * speed
        return 0.0 if lid < 0.005 and target == 0.0 else lid

    def update(self, voice, background, singing, now, mood):
        a = self.args

        # --- JAW: louder = wider, but always a visible amount when singing ---
        target = 0.0
        if singing:
            quiet = max(a.vocal_floor * 0.75, background)
            level = clamp((voice - quiet) / max(a.vocal_peak - quiet, 0.01), 0.0, 1.0)
            # The 0.6 power lifts soft notes without changing the loudest ones.
            target = a.min_open + (1.0 - a.min_open) * level ** 0.6
        # Move only part of the way each slice, so the jaw glides.
        self.jaw += (target - self.jaw) * (a.attack if target > self.jaw else a.release)
        if self.jaw < 0.005 and target == 0.0:
            self.jaw = 0.0

        # --- BIG NOTES: grows as the voice gets loud, then fades over about a second ---
        loud = clamp((voice - a.big_note_start) / max(a.big_note_full - a.big_note_start, 0.001), 0.0, 1.0)
        self.big_note = max(loud if singing else 0.0, self.big_note - FRAME_S / a.big_note_fade_s)

        # --- BLINKS: preferably as a line ends, never during a big note ---
        since_blink = now - self.last_blink
        line_ended = self.was_singing and not singing
        due = since_blink >= self.next_blink_gap
        if self.big_note < 0.3 and (due or (line_ended and since_blink >= a.blink_interval_min)):
            # Now and then, the end of a line gets a wink instead.
            self.winking = line_ended and random.random() < a.wink_chance
            self.blink_until = now + a.blink_duration_s * (2.0 if self.winking else 1.0)
            self.last_blink = now
            self.next_blink_gap = self._new_gap()
        self.was_singing = singing

        # --- EYELIDS: slightly lowered while singing, shut on big notes and blinks ---
        blinking = now < self.blink_until
        for side in ("lid_r", "lid_l"):
            resting = a.lid_singing if singing else mood[side]
            shut = blinking and (side == "lid_l" or not self.winking)
            lid_target = 1.0 if shut else resting + (1.0 - resting) * self.big_note
            setattr(self, side, self._glide_lid(getattr(self, side), lid_target, shut))


# ======================================================================
# PART 7: NECK AND GAZE (the body language)
# All positions here are in degrees. 0 = straight ahead and level.
#   turn, gaze: + is to your right as you face Boop
#   nod:        + is looking down, - is looking up
#   roll:       + lifts the side on your right
# ======================================================================
# Small moods for when nobody is singing. Lids: 0 = open, 1 = shut.
MOODS = {
    "calm":       {"turn": 0, "nod": 0, "roll": 0, "gaze": 0, "lid_r": 0.00, "lid_l": 0.00},
    "looking":    {"turn": 12, "nod": -1, "roll": 0, "gaze": 13, "lid_r": 0.00, "lid_l": 0.00},
    "curious":    {"turn": 5, "nod": -2, "roll": 6, "gaze": 8, "lid_r": 0.00, "lid_l": 0.10},
    "suspicious": {"turn": -4, "nod": 2, "roll": 5, "gaze": 15, "lid_r": 0.50, "lid_l": 0.25},
    "sleepy":     {"turn": 0, "nod": 7, "roll": 2, "gaze": 0, "lid_r": 0.70, "lid_l": 0.70},
}


class Glide:
    """Moves smoothly to a target: speeds up gently, slows down gently, and never goes too fast."""

    def __init__(self, seconds, max_speed):
        self.seconds, self.max_speed = seconds, max_speed
        self.position = self.speed = 0.0

    def update(self, target):
        pull = 2.0 / self.seconds
        self.speed += (pull * pull * (target - self.position) - 2.0 * pull * self.speed) * FRAME_S
        self.speed = clamp(self.speed, -self.max_speed, self.max_speed)
        self.position += self.speed * FRAME_S
        return self.position


class Body:
    def __init__(self, args):
        self.args = args
        # How long each movement takes in seconds, and its top speed in degrees a second.
        self.joints = {
            "turn": Glide(0.45, 50), "nod": Glide(0.16, 60),
            "roll": Glide(0.22, 50), "gaze": Glide(0.12, 150),
        }
        self.mood = "calm"
        self.mirror = 1          # Which side a mood leans to: 1 or -1.
        self.next_mood = 3.0
        self.glance = 0.0
        self.next_glance = 0.0
        self.bop = 0.0           # Jumps to 1 on a beat, then fades.
        self.lean = 1            # Swaps sides on every beat.
        self.quiet_since = 0.0

    def mood_lids(self):
        lids = MOODS[self.mood]
        # When a mood leans the other way, its eyelids swap sides too.
        if self.mirror < 0:
            return {"lid_r": lids["lid_l"], "lid_l": lids["lid_r"]}
        return lids

    def update(self, singing, music, big_note, beat_hit, now):
        if music:
            self.quiet_since = now
        sleepy = now - self.quiet_since > self.args.sleepy_after_s

        # --- MOODS: change every few seconds, but only when nobody is singing ---
        if singing:
            self.mood, self.next_mood = "calm", now + 1.5
        elif sleepy:
            self.mood, self.next_mood = "sleepy", now
        elif now >= self.next_mood:
            self.mood = random.choice([m for m in MOODS if m not in ("sleepy", self.mood)])
            self.mirror = random.choice((-1, 1))
            self.next_mood = now + random.uniform(2.5, 6.0)

        # --- BEATS: each one gives a small nod, and leans to the other side ---
        if beat_hit:
            self.bop, self.lean = 1.0, -self.lean
        self.bop *= 0.80

        # --- PUT IT TOGETHER: the mood, plus the groove, plus the singing ---
        mood = MOODS[self.mood]
        goal = {name: mood[name] * (1 if name == "nod" else self.mirror) for name in self.joints}
        if music:
            goal["nod"] += 4.0 * self.bop
            goal["roll"] += 2.5 * self.lean
        if singing or big_note > 0.05:
            # Strut: a slow sway from side to side, and the chin lifts for big notes.
            goal["turn"] += 10.0 * math.sin(2.0 * math.pi * now / 7.0)
            goal["nod"] += -2.0 - 6.0 * big_note
            if now >= self.next_glance:
                self.glance = random.uniform(-9.0, 9.0)
                self.next_glance = now + random.uniform(1.0, 3.0)
            goal["gaze"] += self.glance

        dance = self.args.dance
        limits = {"turn": self.args.turn_max, "nod": 8.0, "roll": 8.0, "gaze": self.args.gaze_max}
        for name, joint in self.joints.items():
            size = 1.0 if name == "gaze" else dance  # --dance changes the neck, not the eyes.
            joint.update(clamp(goal[name] * size, -limits[name], limits[name]))

    def relax(self):
        for joint in self.joints.values():
            joint.update(0.0)


# ======================================================================
# PART 8: FROM POSITIONS TO SERVO PULSES
# ======================================================================
def tilt_arms(nod, roll):
    """Work out how far each tilt arm must rise, in degrees, for the head to nod and roll."""
    front = -nod * ROD_FORWARD_MM / TILT_ARM_MM
    side = roll * ROD_SIDE_MM / TILT_ARM_MM
    right, left = front + side, front - side
    # If an arm would go too far, shrink both together so the head still leans the right way.
    shrink = min(1.0, TILT_ARM_MAX_DEG / max(abs(right), abs(left), 0.001))
    return right * shrink, left * shrink


def pulses_for(args, face, body):
    a = args

    def between(start, end, amount):
        return start + (end - start) * clamp(amount, 0.0, 1.0)

    def turned(name, center, degrees, limit):
        degrees = clamp(degrees, -limit, limit)
        return center + degrees * a.us_per_degree * (-1 if name in a.flip else 1)

    angle = {name: joint.position for name, joint in body.joints.items()}
    arm_r, arm_l = tilt_arms(angle["nod"], angle["roll"])
    pulses = {
        "jaw": between(a.closed_us, a.open_us, face.jaw),
        "lid_r": between(a.lid_open_us, a.lid_closed_us, face.lid_r),
        "lid_l": between(a.lid_l_open_us, a.lid_l_closed_us, face.lid_l),
        "turn": turned("turn", a.turn_us, angle["turn"], a.turn_max),
        # The two tilt arms point at each other, so one has to turn backwards to rise.
        "tilt_r": turned("tilt_r", a.tilt_r_us, -arm_r, TILT_ARM_MAX_DEG),
        "tilt_l": turned("tilt_l", a.tilt_l_us, arm_l, TILT_ARM_MAX_DEG),
        "gaze": turned("gaze", a.gaze_us, angle["gaze"], a.gaze_max),
    }
    return {CHANNELS[name]: round(pulse) for name, pulse in pulses.items() if name in a.parts}


# ======================================================================
# PART 9: TAPPING (you teach Boop when there is singing)
# ======================================================================
class TapKeyboard:
    """Reads the SPACE bar from the Terminal while music arrives separately."""

    def __init__(self):
        import termios
        import tty

        self.termios = termios
        self.fd = os.open("/dev/tty", os.O_RDONLY | os.O_NONBLOCK)
        self.saved = termios.tcgetattr(self.fd)
        tty.setcbreak(self.fd)
        self.on = False

    def update(self):
        """Return True if SPACE switched the marker on or off."""
        before = self.on
        while select.select([self.fd], [], [], 0)[0]:
            keys = os.read(self.fd, 64)
            if not keys:
                break
            if keys.count(b" ") % 2:
                self.on = not self.on
        return self.on != before

    def close(self):
        self.termios.tcsetattr(self.fd, self.termios.TCSADRAIN, self.saved)
        os.close(self.fd)


# ======================================================================
# PART 10: TUNING KNOBS (Boop's personality)
# ======================================================================
class SettingsParser(argparse.ArgumentParser):
    """Lets a settings file have several words on a line, and notes after a #."""

    def convert_arg_line_to_args(self, line):
        return line.split("#")[0].split()


def name_list(text):
    names = [name.strip() for name in text.split(",") if name.strip()]
    for name in names:
        if name not in CHANNELS:
            raise argparse.ArgumentTypeError(f"{name} is not one of: {', '.join(CHANNELS)}")
    return names


def pulse_us(text):
    value = int(text)
    if not SAFE_MIN_US <= value <= SAFE_MAX_US:
        raise argparse.ArgumentTypeError(f"{value} is outside the safe range {SAFE_MIN_US} to {SAFE_MAX_US}")
    return value


def limited(low, high):
    def read(text):
        value = float(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f"{text} must be from {low} to {high}")
        return value
    return read


def parse_args(argv=None):
    p = SettingsParser(description=__doc__, fromfile_prefix_chars="@", allow_abbrev=False)
    p.add_argument("--bus", type=int, default=1)
    p.add_argument("--address", type=lambda x: int(x, 0), default=0x40)
    # Your head's limits. Find them with --find-limits and keep them in boop_head.txt.
    p.add_argument("--closed-us", type=pulse_us, default=1500, help="jaw closed")
    p.add_argument("--open-us", type=pulse_us, default=1750, help="jaw fully open")
    p.add_argument("--lid-open-us", type=pulse_us, default=1500, help="right eyelid open")
    p.add_argument("--lid-closed-us", type=pulse_us, default=920, help="right eyelid shut")
    p.add_argument("--lid-l-open-us", type=pulse_us, default=1500, help="left eyelid open")
    p.add_argument("--lid-l-closed-us", type=pulse_us, default=2080, help="left eyelid shut")
    p.add_argument("--turn-us", type=pulse_us, default=CENTER_US, help="neck straight ahead")
    p.add_argument("--tilt-r-us", type=pulse_us, default=CENTER_US, help="right tilt arm level")
    p.add_argument("--tilt-l-us", type=pulse_us, default=CENTER_US, help="left tilt arm level")
    p.add_argument("--gaze-us", type=pulse_us, default=CENTER_US, help="eyes straight ahead")
    p.add_argument("--us-per-degree", type=limited(5, 12), default=11.0, help="pulse change for one degree")
    p.add_argument("--flip", type=name_list, default=[], help="turn, gaze, tilt_r or tilt_l, if it moves backwards")
    p.add_argument("--parts", type=name_list, default=list(CHANNELS), help="only use these, such as jaw,lid_r")
    p.add_argument("--no-lights", action="store_true", help="keep the eye lights off")
    # Neck and gaze.
    p.add_argument("--dance", type=limited(0, 1.5), default=1.0, help="how much the neck moves, 0 = still")
    p.add_argument("--turn-max", type=limited(0, 25), default=18.0, help="most the neck turns, in degrees")
    p.add_argument("--gaze-max", type=limited(0, 20), default=16.0, help="most the eyes turn, in degrees")
    p.add_argument("--sleepy-after-s", type=float, default=25.0, help="seconds of silence before Boop dozes")
    # Singing detection.
    p.add_argument("--vocal-floor", type=float, default=0.012, help="quieter than this is never singing")
    p.add_argument("--rise", type=float, default=1.6, help="times louder than background to START singing")
    p.add_argument("--fall", type=float, default=1.25, help="times louder than background to KEEP singing")
    p.add_argument("--background-s", type=float, default=10.0, help="seconds of music to remember")
    p.add_argument("--max-flux", type=float, default=2.4, help="sudden jump that may be a drum hit")
    p.add_argument("--hold-frames", type=int, default=4, help="slices to bridge between syllables")
    # Jaw movement. Higher attack/release = snappier, lower = smoother.
    p.add_argument("--vocal-peak", type=float, default=0.075, help="voice level that fully opens the mouth")
    p.add_argument("--min-open", type=float, default=0.20, help="smallest mouth opening while singing")
    p.add_argument("--attack", type=float, default=0.45)
    p.add_argument("--release", type=float, default=0.25)
    # Eyelids.
    p.add_argument("--lid-singing", type=float, default=0.15, help="how lowered the eyes are while singing")
    p.add_argument("--big-note-start", type=float, default=0.050, help="voice level where eyes begin closing")
    p.add_argument("--big-note-full", type=float, default=0.070, help="voice level where eyes fully close")
    p.add_argument("--big-note-fade-s", type=float, default=1.0)
    p.add_argument("--blink-interval-min", type=float, default=2.5)
    p.add_argument("--blink-interval-max", type=float, default=6.5)
    p.add_argument("--blink-duration-s", type=float, default=0.16)
    p.add_argument("--wink-chance", type=limited(0, 1), default=0.15, help="how often a line ends with a wink")
    # Testing and learning.
    p.add_argument("--debug", action="store_true", help="print one line a second")
    p.add_argument("--no-servo", action="store_true", help="listen only, move nothing")
    p.add_argument("--log", metavar="FILE", help="save every slice to a .csv file")
    p.add_argument("--tap", action="store_true", help="press SPACE to mark singing on/off (needs --log)")
    p.add_argument("--find-limits", choices=CHANNELS, metavar="SERVO", help="move one servo with the A and D keys")
    args = p.parse_args(argv)
    if args.tap and not args.log:
        p.error("--tap needs --log, for example: --tap --log mysong.csv")
    if ("tilt_r" in args.parts) != ("tilt_l" in args.parts):
        p.error("--parts needs both tilt_r and tilt_l, or neither, since they share the head's weight")
    return args


def connect_servos(args):
    if args.no_servo:
        return NoServos()
    try:
        return ServoBoard(args.bus, args.address)
    except ImportError:
        raise SystemExit("smbus2 is missing. Run: sudo apt install -y python3-smbus2")
    except PermissionError:
        raise SystemExit("Not allowed to use the servo board. Put 'sudo' before python3 and try again.")
    except OSError as error:
        raise SystemExit(f"Cannot reach the servo board ({error}). Check the wiring with: i2cdetect -y 1")


def stop_nicely(signum, frame):
    raise KeyboardInterrupt


# ======================================================================
# PART 11: FINDING A SERVO'S SAFE LIMITS
# ======================================================================
def find_limits(args):
    """Move one servo in small steps with the keyboard. Every other servo stays limp."""
    import termios
    import tty

    servos = connect_servos(args)
    channel, pulse = CHANNELS[args.find_limits], CENTER_US
    keys = sys.stdin.fileno()
    saved = termios.tcgetattr(keys)
    print(f"Moving only {args.find_limits} (channel {channel}). It starts at its center, {CENTER_US}.")
    print("A = 20 lower, D = 20 higher, Q = finish. Stop BEFORE anything touches, hums or strains.\n")
    try:
        tty.setcbreak(keys)
        servos.move({channel: pulse})
        while True:
            print(f"\r{args.find_limits} is at {pulse}   ", end="", flush=True)
            key = os.read(keys, 1).lower()
            if key in (b"q", b""):
                break
            step = {b"a": -20, b"d": 20}.get(key, 0)
            pulse = clamp(pulse + step, SAFE_MIN_US, SAFE_MAX_US)
            servos.move({channel: pulse})
    except KeyboardInterrupt:
        pass
    finally:
        termios.tcsetattr(keys, termios.TCSADRAIN, saved)
        try:
            # Go back to the center slowly, then let the servo go limp.
            while pulse != CENTER_US:
                pulse += clamp(CENTER_US - pulse, -20, 20)
                servos.move({channel: pulse})
                time.sleep(FRAME_S)
            time.sleep(0.3)
            servos.move({})
        finally:
            servos.close()
    print("\nDone. Write the limits you found in boop_head.txt.")


# ======================================================================
# PART 12: MAIN PROGRAM: listen -> decide -> move
# ======================================================================
def wake_up(servos, rest, args):
    """Start the servos one after another, so they don't all pull power at the same instant."""
    awake = {}
    for channel, pulse in rest.items():
        awake[channel] = pulse
        servos.move(awake)
        if not args.no_servo:
            time.sleep(0.15)
    servos.lights(not args.no_lights)


def go_to_rest(servos, args, face, body, rest):
    """Glide back to mouth closed, eyes open and head straight. No sudden jumps."""
    for _ in range(40):
        face.jaw *= 0.7
        face.lid_r *= 0.8
        face.lid_l *= 0.8
        body.relax()
        servos.move(pulses_for(args, face, body))
        if not args.no_servo:
            time.sleep(FRAME_S)
    servos.move(rest)


def main():
    args = parse_args()
    if args.find_limits:
        find_limits(args)
        return
    log_file = None
    if args.log:
        try:
            log_file = open(args.log, "x", newline="")
        except FileExistsError:
            raise SystemExit(f"{args.log} already exists. Choose a new name so it isn't overwritten.")
    log = csv.writer(log_file) if log_file else None
    if log:
        log.writerow(LOG_COLUMNS)

    servos = connect_servos(args)
    signal.signal(signal.SIGTERM, stop_nicely)

    bass = Biquad.lowpass(130.0, 0.707)
    low_mid = Biquad.bandpass(240.0, 1.4)
    voice_low = Biquad.bandpass(950.0, 1.1)
    voice_high = Biquad.bandpass(2100.0, 1.2)
    # Extra ranges are only measured for the log, to help with training later.
    extra = [Biquad.bandpass(fc, 1.2) for fc in (500.0, 3500.0, 7000.0)]

    detector = SingingDetector(args)
    beats = BeatDetector()
    face = Face(args, 0.0)
    body = Body(args)
    rest = pulses_for(args, face, body)
    last_sent = rest
    keyboard = None
    unpack = struct.Struct(f"<{FRAME_SAMPLES}h").unpack
    count = 0        # Slices of music heard. The log uses this, so it lines up with the song.
    ticks = 0        # Every step, with or without music. The movement uses this.
    last_heard = None

    try:
        wake_up(servos, rest, args)
        if args.tap:
            keyboard = TapKeyboard()
            print("TAP MODE: press SPACE when singing starts, and SPACE again when it stops.")
            print("Press Ctrl+C when the song is over.\n", flush=True)

        for raw in audio_slices(sys.stdin.fileno()):
            now = ticks * FRAME_S
            ticks += 1
            if raw is None:
                # No audio is arriving, so close the mouth and just look around until it comes back.
                voice = beat = 0.0
                singing = detector.singing = False
                detector.hold = 0
            else:
                samples = [s / 32768.0 for s in unpack(raw)]
                v_low = voice_low.loudness(samples)
                v_hi = voice_high.loudness(samples)
                voice = math.hypot(v_low, 0.55 * v_hi)
                beat = math.hypot(bass.loudness(samples), 0.25 * low_mid.loudness(samples))

                # When recording, stop and save by itself once the song has been over for 10 seconds.
                if voice > SILENCE:
                    last_heard = count
                elif log and last_heard is not None and (count - last_heard) * FRAME_S > 10:
                    print("The music has stopped, so the recording is finished.")
                    break
                singing = detector.update(voice, beat)

            beat_hit = beats.update(beat, now)
            face.update(voice, detector.background, singing, now, body.mood_lids())
            body.update(singing, voice > SILENCE, face.big_note, beat_hit, now)
            pulses = pulses_for(args, face, body)

            # Skip changes too small to matter, but always finish at the rest position.
            moved = max((abs(pulses[c] - last_sent[c]) for c in pulses), default=0) >= 4
            if moved or (pulses == rest and last_sent != rest):
                servos.move(pulses)
                last_sent = pulses
            if raw is None:
                continue

            song_time = count * FRAME_S
            if keyboard and keyboard.update():
                print(f"{song_time:6.1f}s  {'SINGING  <<<<<<' if keyboard.on else '... not singing'}", flush=True)
            if log:
                bands = [f.loudness(samples) for f in extra]
                log.writerow(
                    [f"{song_time:.2f}"]
                    + [f"{x:.5f}" for x in (voice, beat, v_low, v_hi, *bands)]
                    + [f"{min(detector.flux, 999):.2f}", f"{detector.background:.5f}", int(singing)]
                    + [f"{face.big_note:.2f}", *[pulses.get(c, "") for c in CHANNELS.values()]]
                    + [int(keyboard.on) if keyboard else ""]
                )
            if count % 25 == 0:
                if log_file:
                    log_file.flush()
                if args.debug and not keyboard:
                    state = "BIG NOTE" if face.big_note > 0.5 else "SINGING" if singing else body.mood
                    where = " ".join(f"{name}={pulses[c]}" for name, c in CHANNELS.items() if c in pulses)
                    print(
                        f"{song_time:6.1f}s | {state:10} | voice={voice:.4f} background={detector.background:.4f} "
                        f"beat={beat:.4f} | {where}",
                        flush=True,
                    )
            count += 1
    except KeyboardInterrupt:
        pass
    finally:
        # Always leave Boop with mouth closed, eyes open, head straight and lights off.
        if keyboard:
            keyboard.close()
        if log_file:
            log_file.close()
            print(f"\nSaved {count} slices ({count * FRAME_S:.0f} seconds) to {args.log}")
        try:
            go_to_rest(servos, args, face, body, rest)
            servos.lights(False)
        finally:
            servos.close()


if __name__ == "__main__":
    main()
