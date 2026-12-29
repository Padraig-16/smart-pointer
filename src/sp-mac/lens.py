"""Fisheye lens model and its conversions between pixels and world bearings."""

import json
from pathlib import Path

import numpy as np

SIZE = (1296, 972)
CALIBRATION = Path(__file__).parent / "lens.json"
FACE = 0.16
DEFAULT = {
    "f": SIZE[0] / np.radians(121),
    "cx": SIZE[0] / 2,
    "cy": SIZE[1] / 2,
    "k1": 0.0,
    "k2": 0.0,
    "mount": [0.0, 0.0, 0.0],
}


def rot_x(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def rot_y(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def rot_z(a):
    c, s = np.cos(a), np.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


class Lens:
    def __init__(self, f, cx, cy, k1, k2, mount):
        self.f, self.cx, self.cy, self.k1, self.k2 = f, cx, cy, k1, k2
        self.mount = rot_y(mount[0]) @ rot_x(mount[1]) @ rot_z(mount[2])

    @classmethod
    def load(cls):
        return cls(**(json.loads(CALIBRATION.read_text()) if CALIBRATION.exists() else DEFAULT))

    def project(self, rays):
        rays = np.atleast_2d(rays)
        side = np.hypot(rays[:, 0], rays[:, 1]) + 1e-12
        theta = np.arctan2(side, rays[:, 2])
        r = self.f * (theta + self.k1 * theta**3 + self.k2 * theta**5)
        return np.column_stack([self.cx + r * rays[:, 0] / side, self.cy + r * rays[:, 1] / side])

    def unproject(self, pixels):
        pixels = np.atleast_2d(pixels)
        dx, dy = pixels[:, 0] - self.cx, pixels[:, 1] - self.cy
        r = np.hypot(dx, dy) / self.f
        theta = r.copy()
        for _ in range(8):
            g = theta + self.k1 * theta**3 + self.k2 * theta**5 - r
            theta -= g / (1 + 3 * self.k1 * theta**2 + 5 * self.k2 * theta**4)
        side = np.hypot(dx, dy) + 1e-12
        return np.column_stack([np.sin(theta) * dx / side, np.sin(theta) * dy / side, np.cos(theta)])

    def to_world(self, rays, pan, tilt):
        return rays @ (rot_y(np.radians(pan)) @ rot_x(np.radians(tilt)) @ self.mount).T

    def to_camera(self, world, pan, tilt):
        return world @ rot_y(np.radians(pan)) @ rot_x(np.radians(tilt)) @ self.mount

    def bearing(self, px, py, pan, tilt):
        x, y, z = self.to_world(self.unproject([px, py]), pan, tilt)[0]
        return np.degrees(np.arctan2(x, z)), np.degrees(np.arctan2(-y, np.hypot(x, z)))

    def pixel(self, az, el, pan, tilt):
        a, e = np.radians(az), np.radians(el)
        world = np.array([np.cos(e) * np.sin(a), -np.sin(e), np.cos(e) * np.cos(a)])
        ray = self.to_camera(world[None], pan, tilt)[0]
        return None if ray[2] <= 0 else tuple(self.project(ray)[0])

    def face_range(self, box):
        x, y, w, h = box
        a, b = self.unproject([[x, y + h / 2], [x + w, y + h / 2]])
        return FACE / np.arccos(np.clip(a @ b, -1, 1))
