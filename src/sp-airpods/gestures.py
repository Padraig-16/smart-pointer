"""Detect head gestures from AirPods and send the commands to the Mac application."""

import json
import os
import subprocess
import threading
import time
import urllib.request
from collections import deque
from http import server
from socketserver import ThreadingMixIn

import numpy as np
from scipy.spatial.transform import Rotation

from motion import Motion

APP = os.environ.get("SP_APP", "http://localhost:8080")
PORT = 8092
NOD_RATE = 1.0
SHAKE_RATE = 1.5
DOMINANCE = 1.5
SWING = 0.6
PAIR = (0.25, 1.2)
TILT = 20
LIGHT = 40
TILT_HOLD = 3.0
LOOK_UP = 25
LOOK_HOLD = 1.0
UP = 1
NEUTRAL = 20.0
REFRACTORY = 1.5
TICK = 0.04
SCALE = 3.0


def app(path):
    with urllib.request.urlopen(f"{APP}{path}", timeout=3) as r:
        return json.loads(r.read())


def say(text):
    subprocess.Popen(["say", "-r", "230", text])


trace = deque(maxlen=250)
events = deque(maxlen=20)


def note(text):
    events.append((time.monotonic(), text))
    print(text, flush=True)


def toggle_tracking():
    on = not app("/state")["detect"]
    app(f"/detect?on={int(on)}")
    app(f"/survey?on={int(on)}")
    return "tracking on" if on else "tracking off"


def stop():
    app("/detect?on=0")
    app("/survey?on=0")
    app("/move?x=0&y=0&speed=60")
    return "stopped and centred"


def toggle_light():
    on = not app("/state")["light"]
    app(f"/light?level={LIGHT if on else 0}")
    return "light on" if on else "light off"


def toggle_recording():
    on = app("/state")["recording"] is None
    app(f"/record?on={int(on)}")
    return "recording" if on else "recording saved"


def compose(first, second) -> Rotation:
    return first * second


class Swings:
    """Detect two quick direction changes on one axis, such as a double nod or a head shake."""

    def __init__(self, rate):
        self.rate, self.swing, self.marks = rate, None, []

    def feed(self, t, value, others):
        strong = abs(value) > self.rate and abs(value) > DOMINANCE * others
        if self.swing and t - self.swing[1] > SWING:
            self.swing = None
        if strong and self.swing is None:
            self.swing = (value > 0, t)
        elif strong and self.swing and (value > 0) != self.swing[0]:
            self.marks = [m for m in self.marks if t - m <= PAIR[1]]
            if not self.marks or t - self.marks[-1] >= PAIR[0]:
                self.marks.append(t)
            self.swing = None
        if len(self.marks) >= 2:
            self.marks = []
            return True
        return False


class Hold:
    """Detect a pose that the head holds for a set time."""

    def __init__(self, hold):
        self.hold, self.since, self.fired = hold, None, False

    def feed(self, t, on):
        if not on:
            self.since, self.fired = None, False
            return False
        self.since = self.since or t
        if not self.fired and t - self.since >= self.hold:
            self.fired = True
            return True
        return False


GESTURES = {
    "double nod": toggle_tracking,
    "head shake": stop,
    "head tilt": toggle_light,
    "look up": toggle_recording,
}


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        now = time.monotonic()
        body = json.dumps(
            {
                "click": NOD_RATE,
                "top": SCALE,
                "trace": [(round(t - now, 2), round(abs(p), 3), round(side, 3), state) for t, p, side, state in trace],
                "events": [(round(t - now, 1), text) for t, text in events],
            }
        ).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def run(motion):
    nod, shake, tilt, look = Swings(NOD_RATE), Swings(SHAKE_RATE), Hold(TILT_HOLD), Hold(LOOK_HOLD)
    seen, neutral, quiet_until = 0.0, None, 0.0
    while True:
        time.sleep(TICK)
        now = time.monotonic()
        with motion.lock:
            fresh = [s for s in motion.samples if s[0] > seen]
        for t, rx, ry, rz, _, _, _, qw, qx, qy, qz in fresh:
            dt, seen = t - seen if seen else 0.0, t
            head = Rotation.from_quat([qx, qy, qz, qw])
            if neutral is None:
                neutral = head
            turn = compose(neutral.inv(), head).as_rotvec(degrees=True)
            drift = Rotation.from_rotvec(np.radians(turn) * min(1.0, dt / NEUTRAL))
            neutral = compose(neutral, drift)
            quiet = now < quiet_until
            trace.append((now, rx, max(abs(ry), abs(rz)), "quiet" if quiet else "word" if nod.swing else "idle"))
            if quiet:
                continue
            pitch, roll, yaw = abs(turn)
            up = UP * turn[0]
            hits = {
                "double nod": nod.feed(t, rx, max(abs(ry), abs(rz))),
                "head shake": shake.feed(t, rz, max(abs(rx), abs(ry))),
                "head tilt": tilt.feed(t, roll > TILT and roll > 2 * pitch and roll > 1.5 * yaw),
                "look up": look.feed(t, up > LOOK_UP and up > 2 * roll),
            }
            found = [name for name, hit in hits.items() if hit]
            for name in found[:1]:
                try:
                    said = GESTURES[name]()
                    say(said)
                    note(f"{name}: {said}")
                except OSError as e:
                    note(f"{name}: app not reachable, {e}")
                quiet_until = now + REFRACTORY


def main():
    motion = Motion()
    threading.Thread(target=Server(("127.0.0.1", PORT), Handler).serve_forever, daemon=True).start()
    time.sleep(2)
    say("Gestures ready.")
    note("listening")
    run(motion)


if __name__ == "__main__":
    main()
