#!/usr/bin/env python3
"""Boop v2: moves the jaw (channels 0 and 1) and eyelids (channel 2) to live singing."""

# ======================================================================
# THE BIG PICTURE
# Music comes in -> is someone singing? -> pick jaw and eyelid positions
# -> move all three servos together. Repeats 25 times a second.
#
# WHAT IS NEW IN V2
# 1. The voice is compared with its own recent background, not the drums.
# 2. Soft singing still opens the mouth a visible amount.
# 3. Big notes are found by loudness, not brightness.
# 4. Eyes and jaw move together, but the eyes glide more slowly.
# 5. --log saves every slice of music, and --tap lets you mark the singing.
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

PWM_FREQ_HZ = 50.0
PERIOD_US = 1_000_000.0 / PWM_FREQ_HZ

# Never send a servo a pulse outside this range.
SAFE_MIN_US = 500
SAFE_MAX_US = 2500

# Voice level below this is treated as "no music playing".
SILENCE = 0.001

LOG_COLUMNS = [
    "time_s", "voice", "beat", "v_low", "v_hi", "band_500", "band_3500", "band_7000",
    "flux", "background", "singing", "big_note", "ch0_us", "ch1_us", "lid_us", "tapped",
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

    def move(self, ch0_us, ch1_us, lid_us):
        # KEY FUNCTION: sends channels 0, 1 and 2 in ONE message, so they move together.
        data = []
        for pulse in (ch0_us, ch1_us, lid_us):
            ticks = round(clamp(pulse, SAFE_MIN_US, SAFE_MAX_US) / PERIOD_US * 4096.0)
            data += [0x00, 0x00, ticks & 0xFF, ticks >> 8]
        self.bus.write_i2c_block_data(self.address, REG_LED0_ON_L, data)

    def close(self):
        self.bus.close()


class NoServos:
    """Stand-in used with --no-servo: accepts the same commands but moves nothing."""

    def move(self, ch0_us, ch1_us, lid_us):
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
    """Yield 40 ms slices of music, or None if no audio has arrived for half a second."""
    buf = bytearray()
    while True:
        if os.name == "posix" and not select.select([fd], [], [], 0.5)[0]:
            yield None
            continue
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


# ======================================================================
# PART 6: MOVEMENT (the face)
# All positions here run from 0.0 to 1.0.
# ======================================================================
class Face:
    def __init__(self, args, now):
        self.args = args
        self.jaw = 0.0        # 0 = closed, 1 = fully open
        self.lids = 0.0       # 0 = open, 1 = shut
        self.big_note = 0.0   # 0 = normal singing, 1 = biggest notes
        self.was_singing = False
        self.last_blink = now
        self.blink_until = 0.0
        self.next_blink_gap = self._new_gap()

    def _new_gap(self):
        return random.uniform(self.args.blink_interval_min, self.args.blink_interval_max)

    def update(self, voice, background, singing, now):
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

        # --- BIG NOTES: grows as the voice gets loud, then fades over about a second ---
        loud = clamp((voice - a.big_note_start) / max(a.big_note_full - a.big_note_start, 0.001), 0.0, 1.0)
        self.big_note = max(loud if singing else 0.0, self.big_note - FRAME_S / a.big_note_fade_s)

        # --- BLINKS: preferably as a line ends, never during a big note ---
        since_blink = now - self.last_blink
        line_ended = self.was_singing and not singing
        due = since_blink >= self.next_blink_gap
        if self.big_note < 0.3 and (due or (line_ended and since_blink >= a.blink_interval_min)):
            self.blink_until = now + a.blink_duration_s
            self.last_blink = now
            self.next_blink_gap = self._new_gap()
        self.was_singing = singing

        # --- EYELIDS: slightly lowered while singing, shut on big notes and blinks ---
        blinking = now < self.blink_until
        resting = a.lid_singing if singing else 0.0
        lid_target = 1.0 if blinking else resting + (1.0 - resting) * self.big_note
        if blinking:
            speed = 0.75
        else:
            speed = 0.30 if lid_target > self.lids else 0.18
        self.lids += (lid_target - self.lids) * speed

        if self.jaw < 0.005 and target == 0.0:
            self.jaw = 0.0
        if self.lids < 0.005 and lid_target == 0.0:
            self.lids = 0.0

    def pulses(self):
        # Turn 0..1 positions into servo pulse lengths. The second jaw servo is a mirror of the first.
        a = self.args
        travel = self.jaw * (a.open_us - a.closed_us)
        lid = a.lid_open_us + self.lids * (a.lid_closed_us - a.lid_open_us)
        return round(a.closed_us + travel), round(a.closed_us - travel), round(lid)


# ======================================================================
# PART 7: TAPPING (you teach Boop when there is singing)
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
# PART 8: TUNING KNOBS (Boop's personality)
# ======================================================================
def parse_args():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bus", type=int, default=1)
    p.add_argument("--address", type=lambda x: int(x, 0), default=0x40)
    # Servo positions. If something strains, bring its open value closer to its closed value.
    p.add_argument("--closed-us", type=int, default=1500)
    p.add_argument("--open-us", type=int, default=1820)
    p.add_argument("--lid-open-us", type=int, default=1820)
    p.add_argument("--lid-closed-us", type=int, default=1500)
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
    # Testing and learning.
    p.add_argument("--debug", action="store_true", help="print one line a second")
    p.add_argument("--no-servo", action="store_true", help="listen only, move nothing")
    p.add_argument("--log", metavar="FILE", help="save every slice to a .csv file")
    p.add_argument("--tap", action="store_true", help="press SPACE to mark singing on/off (needs --log)")
    args = p.parse_args()
    if args.tap and not args.log:
        p.error("--tap needs --log, for example: --tap --log mysong.csv")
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
# PART 9: MAIN PROGRAM: listen -> decide -> move
# ======================================================================
def main():
    args = parse_args()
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
    face = Face(args, 0.0)
    rest = (args.closed_us, args.closed_us, args.lid_open_us)
    last_sent = rest
    keyboard = None
    unpack = struct.Struct(f"<{FRAME_SAMPLES}h").unpack
    count = 0
    last_heard = None

    try:
        servos.move(*rest)
        if args.tap:
            keyboard = TapKeyboard()
            print("TAP MODE: press SPACE when singing starts, and SPACE again when it stops.")
            print("Press Ctrl+C when the song is over.\n", flush=True)

        for raw in audio_slices(sys.stdin.fileno()):
            if raw is None:
                # No audio is arriving at all, so relax until it comes back.
                if last_sent != rest:
                    servos.move(*rest)
                    last_sent = rest
                continue

            # Time is counted in audio slices, so it always lines up with the music.
            now = count * FRAME_S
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
            face.update(voice, detector.background, singing, now)
            pulses = face.pulses()

            # Skip changes too small to matter, but always finish at the rest position.
            moved = max(abs(new - old) for new, old in zip(pulses, last_sent)) >= 4
            if moved or (pulses == rest and last_sent != rest):
                servos.move(*pulses)
                last_sent = pulses

            if keyboard and keyboard.update():
                print(f"{now:6.1f}s  {'SINGING  <<<<<<' if keyboard.on else '... not singing'}", flush=True)
            if log:
                bands = [f.loudness(samples) for f in extra]
                log.writerow(
                    [f"{now:.2f}"]
                    + [f"{x:.5f}" for x in (voice, beat, v_low, v_hi, *bands)]
                    + [f"{min(detector.flux, 999):.2f}", f"{detector.background:.5f}", int(singing)]
                    + [f"{face.big_note:.2f}", *pulses, int(keyboard.on) if keyboard else ""]
                )
            if count % 25 == 0:
                if log_file:
                    log_file.flush()
                if args.debug and not keyboard:
                    state = "BIG NOTE" if face.big_note > 0.5 else "SINGING" if singing else "IDLE"
                    print(
                        f"{now:6.1f}s | {state:8} | voice={voice:.4f} background={detector.background:.4f} "
                        f"beat={beat:.4f} | ch0={pulses[0]} ch1={pulses[1]} lid={pulses[2]}",
                        flush=True,
                    )
            count += 1
    except KeyboardInterrupt:
        pass
    finally:
        # Always leave Boop with mouth closed and eyes open.
        if keyboard:
            keyboard.close()
        if log_file:
            log_file.close()
            print(f"\nSaved {count} slices ({count * FRAME_S:.0f} seconds) to {args.log}")
        try:
            servos.move(*rest)
        finally:
            servos.close()


if __name__ == "__main__":
    main()
