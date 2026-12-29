"""Multi-target Kalman tracker. It works on world bearings in degrees."""

import itertools
import threading

import numpy as np

COAST = 0.6
ACCEL_NOISE = 15.0
MEASURE_NOISE = 2.0
GATE = 10.0
CONFIRM = 3
LOST_AFTER = 3.0


class Kalman:
    """Constant-velocity filter. The state is azimuth, elevation and their rates."""

    def __init__(self, z, t):
        self.x = np.array([z[0], z[1], 0.0, 0.0])
        self.P = np.diag([MEASURE_NOISE, MEASURE_NOISE, 400.0, 400.0])
        self.t = t

    def propagate(self, t):
        dt = max(0.0, t - self.t)
        F = np.eye(4)
        F[0, 2] = F[1, 3] = dt
        a, b, c = dt**3 / 3, dt**2 / 2, dt
        Q = ACCEL_NOISE * np.array([[a, 0, b, 0], [0, a, 0, b], [b, 0, c, 0], [0, b, 0, c]])
        return F @ self.x, F @ self.P @ F.T + Q

    def update(self, z, t):
        x, P = self.propagate(t)
        H = np.eye(2, 4)
        S = H @ P @ H.T + MEASURE_NOISE * np.eye(2)
        K = P @ H.T @ np.linalg.inv(S)
        self.x, self.P, self.t = x + K @ (np.asarray(z) - H @ x), (np.eye(4) - K @ H) @ P, t

    def at(self, t):
        return self.propagate(min(t, self.t + COAST))[0]


class Track(Kalman):
    ids = itertools.count(1)

    def __init__(self, z, box, t):
        super().__init__(z, t)
        self.id = next(self.ids)
        self.hits = 1
        self.box = box
        self.z = z

    def hit(self, z, box, t):
        self.update(z, t)
        self.hits += 1
        self.box = box
        self.z = z


class Tracker:
    def __init__(self):
        self.tracks = []
        self.locked = None
        self.lock = threading.RLock()

    def update(self, found, t):
        with self.lock:
            self.tracks = [k for k in self.tracks if t - k.t < LOST_AFTER]
            pairs = sorted(
                (float(np.hypot(*(np.subtract(z, k.at(t)[:2])))), i, j)
                for i, (z, _) in enumerate(found)
                for j, k in enumerate(self.tracks)
            )
            taken, matched = set(), set()
            for d, i, j in pairs:
                if d < GATE and i not in taken and j not in matched:
                    self.tracks[j].hit(*found[i], t)
                    taken.add(i)
                    matched.add(j)
            self.tracks += [Track(z, box, t) for i, (z, box) in enumerate(found) if i not in taken]

    def target(self, t):
        with self.lock:
            live = [k for k in self.tracks if k.hits >= CONFIRM and t - k.t < LOST_AFTER]
            fresh = [k for k in live if t - k.t < COAST]
            if self.locked not in (fresh or live):
                self.locked = max(fresh or live, key=lambda k: k.hits, default=None)
            return self.locked

    def active(self, t):
        with self.lock:
            return sum(k.hits >= CONFIRM and t - k.t < 0.5 for k in self.tracks)

    def predict(self, t):
        with self.lock:
            target = self.target(t)
            return None if target is None else target.at(t)
