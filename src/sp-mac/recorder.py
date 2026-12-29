"""Recorder for the annotated video and the metrics CSV."""

import csv
import subprocess
import threading
import time

from rig import RECORDINGS

COLUMNS = ["t", "fps", "detect_ms", "faces", "tracks", "target", "err_x", "err_y", "pose_x", "pose_y", "aim_x", "aim_y"]
COLUMNS += ["cpu", "temp", "throttled", "volts"]
ENCODE = [
    "ffmpeg",
    "-loglevel",
    "error",
    "-y",
    "-f",
    "image2pipe",
    "-use_wallclock_as_timestamps",
    "1",
    "-i",
    "-",
    "-fps_mode",
    "vfr",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    "-movflags",
    "+faststart",
]


class Recorder:
    def __init__(self):
        self.proc = None
        self.started = 0.0
        self.last = None
        self.log = None
        self.lock = threading.Lock()

    def start(self):
        with self.lock:
            if self.proc:
                return
            RECORDINGS.mkdir(exist_ok=True)
            self.last = RECORDINGS / time.strftime("sp-%Y%m%d-%H%M%S.mp4")
            self.proc = subprocess.Popen([*ENCODE, str(self.last)], stdin=subprocess.PIPE)
            self.log = self.last.with_suffix(".csv").open("w", newline="")
            self.rows = csv.DictWriter(self.log, COLUMNS)
            self.rows.writeheader()
            self.started = time.time()

    def stop(self):
        with self.lock:
            if self.proc:
                self.proc.communicate()
                self.proc = None
            if self.log:
                self.log.close()
                self.log = None

    def write(self, frame):
        with self.lock:
            if self.proc and self.proc.stdin:
                self.proc.stdin.write(frame)

    def note(self, **row):
        with self.lock:
            if self.proc:
                self.rows.writerow({"t": round(time.time() - self.started, 3), **row})

    def state(self):
        return {
            "recording": round(time.time() - self.started) if self.proc else None,
            "last_recording": self.last.name if self.last and not self.proc else None,
        }
