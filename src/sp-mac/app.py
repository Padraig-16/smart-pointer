"""Mac application for face tracking, with the web page that controls it."""

import contextlib
import json
import logging
import os
import struct
import threading
import time
import urllib.request
from http import server
from pathlib import Path
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs, urlparse

import cv2
import numpy as np

from lens import SIZE, Lens
from overlay import GREEN, RED, WHITE, MiniMap, draw_pods
from recorder import Recorder
from rig import HERE, PI, RECORDINGS, decode, pi, pi_frames
from tracker import COAST, CONFIRM, Tracker

HOST = os.environ.get("SP_HOST", "127.0.0.1")
PORT = int(os.environ.get("SP_PORT", "8080"))
PODS = os.environ.get("SP_PODS", "http://localhost:8092/")
PAGE = (HERE.parent / "sp-pi" / "index.html").read_bytes()
MAP = HERE / "map.html"
DETECT_SIZE = (1296, 972)
DETECTOR = cv2.FaceDetectorYN.create(str(HERE / "face_detection_yunet_2023mar.onnx"), "", DETECT_SIZE, 0.7)
LENS = Lens.load()
AXIS = LENS.bearing(SIZE[0] / 2, SIZE[1] / 2, 0, 0)
SWEEP = 90
STEP = 1.5
SWEEP_SPEED = 20
TRACK_SPEED = 60
TRANSIT = 0.015
ALIVE_EVERY = 0.5
ALIVE_STALE = 1.5
DEAD_ZONE = 3.0
TICK = 0.1

log = logging.getLogger("sp-mac")


def detect(image, gx, gy):
    h, w = image.shape[:2]
    found = DETECTOR.detect(cv2.resize(image, DETECT_SIZE))[1]
    sx, sy = w / DETECT_SIZE[0], h / DETECT_SIZE[1]
    points = []
    for x, y, bw, bh in [] if found is None else found[:, :4].tolist():
        u, v = (x + bw / 2) * sx / w, (y + bh / 2) * sy / h
        points.append((LENS.bearing(u * SIZE[0], v * SIZE[1], gx, gy), (x * sx, y * sy, bw * sx, bh * sy)))
    return points


def room():
    rooms = sorted(RECORDINGS.glob("room-*.npz"))
    if not rooms:
        return struct.pack("<If", 0, 1.0)
    d = np.load(rooms[-1])
    points = (d["points"] * [1, -1, -1]).astype("<f4")
    header = struct.pack("<If", len(points), float(d["floor"]))
    return header + points.tobytes() + d["colours"].astype(np.uint8).tobytes()


def people(tracker, t):
    with tracker.lock:
        target = tracker.target(t)
        found = []
        for k in tracker.tracks:
            if k.hits < CONFIRM or t - k.t > COAST:
                continue
            az, el = np.radians(k.at(t)[:2])
            r = LENS.face_range(k.box)
            spot = (r * np.cos(el) * np.sin(az), r * np.sin(el), -r * np.cos(el) * np.cos(az))
            found.append(
                {
                    "id": k.id,
                    "p": [round(float(v), 3) for v in spot],
                    "range": round(float(r), 2),
                    "target": k is target,
                }
            )
        return found


def live_map(brain):
    return {
        "pose": [round(float(v), 1) for v in LENS.bearing(SIZE[0] / 2, SIZE[1] / 2, *brain.pose)],
        "people": people(brain.tracker, time.time()),
    }


class Frames:
    def __init__(self):
        self.frame = b""
        self.ready = threading.Condition()

    def publish(self, frame):
        with self.ready:
            self.frame = frame
            self.ready.notify_all()
        recorder.write(frame)


class Brain:
    def __init__(self):
        self.on = True
        self.detecting = True
        self.faces = 0
        self.direction = 1
        self.pos = {"x": 0, "y": 0}
        self.pose = (0.0, 0.0)
        self.pods = None
        self.tracker = Tracker()
        self.minimap = MiniMap()
        self.fps = 0.0
        self.detect_ms = 0.0
        self.ticked = 0.0
        self.framed = 0.0

    def start(self):
        threading.Thread(target=self.relay, daemon=True).start()
        threading.Thread(target=self.run, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()
        threading.Thread(target=self.heartbeat, daemon=True).start()
        threading.Thread(target=self.listen_pods, daemon=True).start()

    def listen_pods(self):
        while True:
            time.sleep(0.1)
            try:
                with urllib.request.urlopen(PODS, timeout=0.5) as r:
                    self.pods = json.loads(r.read())
            except (OSError, ValueError):
                self.pods = None

    def healthy(self):
        """Return True if the control loop and the video stream are both active."""
        now = time.monotonic()
        return now - self.ticked < ALIVE_STALE and now - self.framed < ALIVE_STALE

    def heartbeat(self):
        while True:
            time.sleep(ALIVE_EVERY)
            if not self.healthy():
                continue
            with contextlib.suppress(OSError):
                pi("/alive")

    def watch(self):
        while True:
            time.sleep(1)
            if recorder.proc:
                try:
                    p = pi("/state")
                    recorder.note(**{k: p.get(k, "") for k in ("cpu", "temp", "throttled", "volts")})
                except OSError:
                    pass

    def relay(self):
        while True:
            try:
                count, since = 0, time.time()
                for jpeg, (pan, tilt, age) in pi_frames():
                    self.pose = (pan, tilt)
                    self.framed = time.monotonic()
                    taken = time.time() - age / 1000 - TRANSIT
                    try:
                        if self.detecting or self.pods:
                            jpeg = self.annotate(jpeg, pan, tilt, taken)
                    except Exception:
                        log.exception("The overlay failed, sending the raw frame")
                    frames.publish(jpeg)
                    count += 1
                    if time.time() - since >= 1:
                        self.fps, count, since = count / (time.time() - since), 0, time.time()
            except OSError as e:
                log.warning("The Pi stream stopped: %s", e)
                time.sleep(1)

    def annotate(self, jpeg, gx, gy, taken):
        image = decode(jpeg)
        pods = self.pods
        if not self.detecting:
            draw_pods(image, pods)
            return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
        h, w = image.shape[:2]
        start = time.perf_counter()
        points = detect(image, gx, gy)
        self.detect_ms = 0.8 * self.detect_ms + 0.2 * (time.perf_counter() - start) * 1000
        centre = LENS.bearing(SIZE[0] / 2, SIZE[1] / 2, gx, gy)
        self.faces = len(points)
        with self.tracker.lock:
            self.tracker.update(points, taken)
            target = self.tracker.target(taken)
            for k in self.tracker.tracks:
                if k.t == taken and k.hits >= CONFIRM:
                    bx, by, bw, bh = map(int, k.box)
                    colour = RED if k is target else WHITE
                    cv2.rectangle(image, (bx, by), (bx + bw, by + bh), colour, 6 if k is target else 3)
                    cv2.putText(image, f"#{k.id}", (bx, by - 12), cv2.FONT_HERSHEY_SIMPLEX, 1.4, colour, 3)
            if target is not None:
                spot = LENS.pixel(*target.at(taken)[:2], gx, gy)
                if spot:
                    px, py = int(spot[0] * w / SIZE[0]), int(spot[1] * h / SIZE[1])
                    cv2.drawMarker(image, (px, py), GREEN, cv2.MARKER_CROSS, 40, 4)
            seen = target is not None and target.t == taken
            recorder.note(
                fps=round(self.fps, 1),
                detect_ms=round((time.perf_counter() - start) * 1000, 1),
                faces=self.faces,
                tracks=self.tracker.active(taken),
                target=target.id if target else "",
                err_x=round(target.z[0] - centre[0], 2) if seen else "",
                err_y=round(target.z[1] - centre[1], 2) if seen else "",
                pose_x=gx,
                pose_y=gy,
                aim_x=round(target.at(taken)[0], 2) if target else "",
                aim_y=round(target.at(taken)[1], 2) if target else "",
            )
        self.minimap.draw(image, centre[0], people(self.tracker, taken))
        if pods:
            draw_pods(image, pods)
        return cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()

    def run(self):
        while True:
            time.sleep(TICK)
            try:
                if self.detecting and self.tracker.target(time.time()) is not None:
                    self.track()
                elif self.on:
                    self.sweep()
                self.ticked = time.monotonic()
            except OSError:
                time.sleep(1)

    def command(self, path, **params):
        self.pos = pi(path, **params)
        return self.pos

    def point(self, az, el):
        x, y = az - AXIS[0], el - AXIS[1]
        return self.command("/move", x=round(max(-SWEEP, min(SWEEP, x)), 1), y=round(y, 1), speed=TRACK_SPEED)

    def aim(self, u, v):
        return self.point(*LENS.bearing(u * SIZE[0], v * SIZE[1], *self.pose))

    def sweep(self):
        x, y = self.pos["x"], self.pos["y"]
        if abs(x + self.direction * STEP) > SWEEP:
            self.direction = -self.direction
        self.command("/move", x=x + self.direction * STEP, y=y - max(-STEP, min(STEP, y)), speed=SWEEP_SPEED)

    def track(self):
        target = self.tracker.predict(time.time())
        if target is None:
            return
        if abs(target[0] - AXIS[0] - self.pos["x"]) > DEAD_ZONE or abs(target[1] - AXIS[1] - self.pos["y"]) > DEAD_ZONE:
            self.point(target[0], target[1])

    def target_state(self):
        with self.tracker.lock:
            target = self.tracker.target(time.time())
            return {
                "tracks": self.tracker.active(time.time() - 0.1),
                "target": None if target is None else target.id,
                "target_speed": None if target is None else round(float(np.hypot(*target.x[2:])), 1),
            }

    def state(self, pi_state):
        self.pos = pi_state
        return {
            **self.target_state(),
            **pi_state,
            "survey": self.on,
            "detect": self.detecting,
            "faces": self.faces,
            "fps": round(self.fps, 1),
            "detect_ms": round(self.detect_ms, 1) if self.detecting else None,
            **recorder.state(),
        }


class Handler(server.BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_POST(self):
        self.do_GET()

    def do_GET(self):
        try:
            self.route()
        except (KeyError, ValueError) as e:
            self.send_error(400, "Bad request", str(e))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError as e:
            self.send_error(502, "The Pi did not reply", str(e))

    def reply(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def route(self):
        url = urlparse(self.path)
        params = {k: v[0] for k, v in parse_qs(url.query).items()}
        if url.path == "/":
            self.reply(PAGE, "text/html")
            return
        if url.path == "/map":
            self.reply(MAP.read_bytes(), "text/html")
            return
        if url.path == "/map/room":
            self.reply(room(), "application/octet-stream")
            return
        if url.path == "/map/live":
            self.reply(json.dumps(live_map(brain)).encode(), "application/json")
            return
        if url.path == "/stream.mjpg":
            self.stream()
            return
        if url.path.startswith("/recordings/"):
            path = RECORDINGS / Path(url.path).name
            if path.is_file():
                self.reply(path.read_bytes(), "video/mp4")
            else:
                self.send_error(404)
            return
        if url.path == "/move":
            brain.on = False
            result = brain.command(url.path, **params)
        elif url.path == "/aim":
            brain.on = False
            result = brain.aim(float(params["u"]), float(params["v"]))
        elif url.path == "/light":
            result = pi(url.path, **params)
        elif url.path == "/survey":
            brain.on = params.get("on", "1") == "1"
            result = pi("/state")
        elif url.path == "/detect":
            brain.detecting = params.get("on", "1") == "1"
            result = pi("/state")
        elif url.path == "/record":
            recorder.start() if params.get("on", "1") == "1" else recorder.stop()
            result = pi("/state")
        elif url.path == "/state":
            result = pi("/state")
        else:
            self.send_error(404)
            return
        self.reply(json.dumps(brain.state(result)).encode(), "application/json")

    def stream(self):
        self.send_response(200)
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=FRAME")
        self.end_headers()
        try:
            while True:
                with frames.ready:
                    frames.ready.wait()
                    frame = frames.frame
                self.wfile.write(b"--FRAME\r\nContent-Type: image/jpeg\r\n")
                self.wfile.write(f"Content-Length: {len(frame)}\r\n\r\n".encode())
                self.wfile.write(frame + b"\r\n")
        except (BrokenPipeError, ConnectionResetError):
            pass


class Server(ThreadingMixIn, server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


recorder = Recorder()
frames = Frames()
brain = Brain()


def main():
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(threadName)s: %(message)s")
    brain.start()
    log.info("Open http://%s:%d (Pi at %s)", HOST, PORT, PI)
    try:
        Server((HOST, PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        recorder.stop()


if __name__ == "__main__":
    main()
