"""Client for the Pi: commands, the camera stream and saved recordings."""

import csv
import json
import os
import subprocess
import urllib.request
from pathlib import Path
from urllib.parse import urlencode

import cv2
import numpy as np

HERE = Path(__file__).parent
PI = os.environ.get("SP_PI", "http://192.168.2.2:8000")
TOKEN_FILE = HERE.parent / "sp-pi" / ".sp-token"
TOKEN = os.environ.get("SP_TOKEN") or (TOKEN_FILE.read_text().strip() if TOKEN_FILE.exists() else "")
RECORDINGS = HERE.parent.parent / "recordings"


def pi(path, **params):
    query = f"?{urlencode(params)}" if params else ""
    method = "GET" if path == "/state" else "POST"
    request = urllib.request.Request(f"{PI}{path}{query}", headers={"X-Token": TOKEN}, method=method)
    with urllib.request.urlopen(request, timeout=3) as r:
        return json.loads(r.read())


def decode(jpeg, flags=cv2.IMREAD_COLOR):
    """Decode one JPEG. A corrupt frame raises ValueError."""
    image = cv2.imdecode(np.frombuffer(jpeg, np.uint8), flags)
    if image is None:
        raise ValueError("The JPEG frame is corrupt")
    return image


def pi_frames():
    """Yield each JPEG frame with its pose: pan and tilt in degrees, and the frame age in ms."""
    request = urllib.request.Request(f"{PI}/stream.mjpg", headers={"X-Token": TOKEN})
    with urllib.request.urlopen(request, timeout=10) as r:
        pose = (0.0, 0.0, 0.0)
        while line := r.readline():
            if line.lower().startswith(b"x-pose"):
                pose = tuple(float(v) for v in line.split(b":")[1].split())
            if line.lower().startswith(b"content-length"):
                size = int(line.split(b":")[1])
                r.readline()
                yield r.read(size), pose


def recorded(video, every=0.0):
    """Yield the frames of a recording. Skip a frame if the gimbal moved less than `every` degrees."""
    rows = [r for r in csv.DictReader(Path(video).with_suffix(".csv").open()) if r["pose_x"]]
    times = np.array([float(r["t"]) for r in rows])
    stamps = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v",
            "-show_entries",
            "frame=pts_time",
            "-of",
            "csv=p=0",
            str(video),
        ],
        capture_output=True,
        text=True,
    ).stdout.split()
    stamps = np.array([float(s.strip(",")) for s in stamps])
    stamps -= stamps[0]
    capture, last = cv2.VideoCapture(str(video)), None
    for t in stamps:
        ok, image = capture.read()
        if not ok:
            break
        row = rows[int(np.argmin(abs(times - t)))]
        pan, tilt = float(row["pose_x"]), float(row["pose_y"])
        if last is None or np.hypot(pan - last[0], tilt - last[1]) >= every:
            last = (pan, tilt)
            yield image, pan, tilt, t
