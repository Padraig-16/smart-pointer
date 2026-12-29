"""Pi application that gives the Mac access to the camera and the gimbal."""

import hmac
import json
import logging
import math
import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque
from http import server
from http.cookies import SimpleCookie
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse

import serial
from libcamera import controls
from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import Output

PAGE = Path(__file__).with_name("index.html").read_bytes()
PAN = (-90, 90)
TILT = (-90, 30)
MAIN = (1296, 972)
FOV = (121, 94)
MOVE_SPEED = 150
MAX_SPEED = 150
ACC = 10
LINK_TIMEOUT = 2.0
SAFE_SPEED = 30
TOKEN = os.environ.get("SP_TOKEN", "")
COOKIE = "sp_token"

log = logging.getLogger("sp-pi")


def forever(name, step, pause=0.0):
    """Run step() repeatedly in a daemon thread. Log each error and try again."""

    def loop():
        while True:
            try:
                step()
                time.sleep(pause)
            except Exception:
                log.exception("%s failed, retrying", name)
                time.sleep(1)

    threading.Thread(target=loop, name=name, daemon=True).start()


class Encoder(MJPEGEncoder):
    def _timestamp(self, request):
        return int(request.request.metadata[controls.SensorTimestamp] / 1000)


class Frames(Output):
    def __init__(self, gimbal):
        super().__init__()
        self.gimbal = gimbal
        self.frame = b""
        self.pose = ""
        self.ready = threading.Condition()

    def outputframe(self, frame, keyframe=True, timestamp=None, packet=None, audio=False):
        now = time.clock_gettime(time.CLOCK_MONOTONIC)
        taken = now if timestamp is None else timestamp / 1e6
        pan, tilt = self.gimbal.pose_at(taken)
        age = now - taken
        with self.ready:
            self.frame = bytes(frame)
            self.pose = f"{pan:.2f} {tilt:.2f} {age * 1000:.0f}"
            self.ready.notify_all()


class Gimbal:
    def __init__(self, path, stats):
        self.stats = stats
        self.port = serial.Serial(path, 115200, timeout=1)
        self.lock = threading.Lock()
        self.x = 0
        self.y = 0
        self.volts = None
        self.level = 0
        self.poses = deque([(0.0, 0.0, 0.0)], maxlen=200)
        self.alive = None
        self.failsafes = 0
        forever("serial-listen", self.listen)
        self.send({"T": 4, "cmd": 2})
        self.send({"T": 142, "cmd": 10})
        self.move(0, 0)
        self.send({"T": 136, "cmd": 10000})
        forever("watchdog", self.watchdog, 0.2)
        self.light(0)
        forever("keep-light", self.keep_light, 0.5)

    def keep_light(self):
        if self.level:
            self.light(self.level)

    def listen(self):
        line = self.port.readline().decode(errors="ignore").strip().lstrip("\x00")
        try:
            d = json.loads(line)
        except ValueError:
            return
        if not isinstance(d, dict):
            return
        if "v" in d:
            self.volts = d["v"]
        if "pan" in d and "tilt" in d:
            self.poses.append((time.clock_gettime(time.CLOCK_MONOTONIC), float(d["pan"]), -float(d["tilt"])))

    def pose_at(self, t):
        poses = list(self.poses)
        for (t0, x0, y0), (t1, x1, y1) in zip(reversed(poses[:-1]), reversed(poses[1:]), strict=True):
            if t0 <= t:
                k = min(1.0, (t - t0) / (t1 - t0)) if t1 > t0 else 0.0
                return x0 + k * (x1 - x0), y0 + k * (y1 - y0)
        return poses[-1][1:]

    def watchdog(self):
        if self.alive and time.monotonic() - self.alive > LINK_TIMEOUT:
            self.alive = None
            self.failsafes += 1
            log.warning("No heartbeat for %.1f s, centring gimbal (failsafe %d)", LINK_TIMEOUT, self.failsafes)
            self.safe()

    def safe(self):
        self.move(0, 0, SAFE_SPEED)
        self.light(0)

    def move(self, x, y, speed=MOVE_SPEED):
        self.x = max(PAN[0], min(PAN[1], x))
        self.y = max(TILT[0], min(TILT[1], y))
        self.send({"T": 133, "X": round(self.x, 1), "Y": round(-self.y, 1), "SPD": int(speed), "ACC": ACC})

    def aim(self, u, v, speed=MOVE_SPEED):
        self.move(self.x + (u - 0.5) * FOV[0], self.y + (0.5 - v) * FOV[1], speed)

    def light(self, level):
        self.level = max(0, min(255, round(level)))
        self.send({"T": 11, "L": self.level, "R": self.level})

    def send(self, cmd):
        with self.lock:
            self.port.write((json.dumps(cmd) + "\n").encode())

    def state(self):
        heard, pan, tilt = self.poses[-1]
        return {
            "x": round(self.x, 1),
            "y": round(self.y, 1),
            "pan": round(pan, 1),
            "tilt": round(tilt, 1),
            "feedback_age": round(time.clock_gettime(time.CLOCK_MONOTONIC) - heard, 1),
            "light": self.level,
            "volts": self.volts,
            "link": "mac" if self.alive else "local",
            "failsafes": self.failsafes,
            **self.stats.values,
        }


class Stats:
    def __init__(self):
        self.values = {}
        self.last = None
        forever("stats", self.run, 1)

    def run(self):
        now = self.cpu_times()
        last, self.last = self.last or now, now
        busy, total = now[0] - last[0], now[1] - last[1]
        mem = dict(line.split(":", 1) for line in Path("/proc/meminfo").read_text().splitlines())

        def kb(key):
            return int(mem[key].split()[0])

        throttled = subprocess.run(["vcgencmd", "get_throttled"], capture_output=True, text=True).stdout
        self.values = {
            "cpu": round(100 * busy / total) if total else 0,
            "temp": round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1),
            "mem_used": round((kb("MemTotal") - kb("MemAvailable")) / 1024),
            "mem_total": round(kb("MemTotal") / 1024),
            "throttled": int(throttled.strip().split("=")[-1] or "0", 16) & 0xF,
            "uptime": int(float(Path("/proc/uptime").read_text().split()[0])),
        }

    def cpu_times(self):
        fields = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:]]
        idle = fields[3] + fields[4]
        return sum(fields) - idle, sum(fields)


class BadRequestError(Exception):
    pass


def number(q, key, default=None, lo=-math.inf, hi=math.inf):
    """Return a finite number from the query, limited to the range from lo to hi."""
    if key not in q:
        if default is None:
            raise BadRequestError(f"missing {key}")
        return default
    try:
        value = float(q[key])
    except ValueError:
        raise BadRequestError(f"{key} is not a number") from None
    if not math.isfinite(value):
        raise BadRequestError(f"{key} is not finite")
    return max(lo, min(hi, value))


class Handler(server.BaseHTTPRequestHandler):
    server: "Server"  # ty: ignore[incompatible-mutable-override]  # Only Server makes this handler.

    def log_message(self, format, *args):
        pass

    def reply(self, body, kind, status=200, headers=()):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def authed(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        given = self.headers.get("X-Token") or (cookie[COOKIE].value if COOKIE in cookie else "")
        return hmac.compare_digest(given.encode(), TOKEN.encode())

    def deny(self):
        self.reply(b"Unauthorised. Open /?token=<SP_TOKEN> once to sign in.\n", "text/plain", 401)

    def do_GET(self):
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/" and "token" in q:
            if not hmac.compare_digest(q["token"].encode(), TOKEN.encode()):
                return self.deny()
            cookie = f"{COOKIE}={TOKEN}; Path=/; HttpOnly; SameSite=Strict; Max-Age=31536000"
            return self.reply(b"", "text/plain", 303, [("Set-Cookie", cookie), ("Location", "/")])
        if not self.authed():
            return self.deny()
        if url.path == "/":
            return self.reply(PAGE, "text/html")
        if url.path == "/stream.mjpg":
            return self.stream()
        if url.path == "/state":
            return self.reply(json.dumps(self.server.gimbal.state()).encode(), "application/json")
        if url.path in ("/move", "/aim", "/light", "/alive"):
            return self.send_error(405, "Use POST")
        self.send_error(404)

    def do_POST(self):
        if not self.authed():
            return self.deny()
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        gimbal = self.server.gimbal
        try:
            speed = number(q, "speed", MOVE_SPEED, 1, MAX_SPEED)
            if url.path == "/move":
                gimbal.move(number(q, "x", gimbal.x), number(q, "y", gimbal.y), speed)
            elif url.path == "/aim":
                gimbal.aim(number(q, "u", lo=0, hi=1), number(q, "v", lo=0, hi=1), speed)
            elif url.path == "/light":
                gimbal.light(number(q, "level", 0, 0, 255))
            elif url.path == "/alive":
                gimbal.alive = time.monotonic()
            else:
                return self.send_error(404)
        except BadRequestError as e:
            return self.reply(json.dumps({"error": str(e)}).encode(), "application/json", 400)
        self.reply(json.dumps(self.server.gimbal.state()).encode(), "application/json")

    def stream(self):
        self.send_response(200)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
        self.end_headers()
        frames = self.server.frames
        try:
            while True:
                with frames.ready:
                    frames.ready.wait()
                    frame, pose = frames.frame, frames.pose
                self.wfile.write(f"--FRAME\r\nContent-Type: image/jpeg\r\nX-Pose: {pose}\r\n".encode())
                self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode())
                self.wfile.write(frame + b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, gimbal, frames):
        super().__init__(address, Handler)
        self.gimbal = gimbal
        self.frames = frames


def stop(signum, frame):
    raise SystemExit(0)


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(threadName)s: %(message)s")
    if not TOKEN:
        sys.exit("SP_TOKEN is not set. Run deploy.sh to write it to ~/sp-pi/token.env")
    signal.signal(signal.SIGTERM, stop)
    gimbal = Gimbal("/dev/serial0", Stats())
    camera = Picamera2()
    try:
        frames = Frames(gimbal)
        camera.configure(camera.create_video_configuration(main={"size": MAIN}))
        camera.start_recording(Encoder(), frames)
        Server(("", 8000), gimbal, frames).serve_forever()
    finally:
        log.info("Shutdown: centre the gimbal and set the light to off")
        gimbal.safe()
        gimbal.port.flush()
        camera.stop_recording()


if __name__ == "__main__":
    main()
