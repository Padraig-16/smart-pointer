"""Receive AirPods head motion from the airmotion helper over UDP."""

import json
import socket
import subprocess
import threading
from collections import deque
from pathlib import Path

HERE = Path(__file__).parent
PORT = 9999
RATE = 25


class Motion:
    def __init__(self):
        self.samples = deque(maxlen=RATE * 60)
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", PORT))
        subprocess.run(["pkill", "-x", "airmotion"])
        subprocess.run(["open", "-g", str(HERE / "airmotion.app")])
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        while True:
            d = json.loads(self.sock.recv(4096))
            if "t" in d:
                with self.lock:
                    self.samples.append((d["t"], *d["rr"], *d["ua"], *d["q"]))
