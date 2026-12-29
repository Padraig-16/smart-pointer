"""Overlays that the Mac draws on the video: AirPods trace and room map."""

import cv2
import numpy as np

from rig import RECORDINGS

RED = (0, 0, 255)
GREEN = (0, 220, 0)
BLUE = (255, 161, 78)
GREY = (120, 120, 120)
WHITE = (255, 255, 255)


def draw_pods(image, pods):
    h, w = image.shape[:2]
    bw, bh, m = w // 4, h // 4, w // 60
    x0, y0 = w - bw - m, m
    box = image[y0 : y0 + bh, x0 : x0 + bw]
    box[:] = (box * 0.4).astype(np.uint8)
    scale = w / 1296
    cv2.putText(
        image,
        "AirPods",
        (x0 + 12, y0 + int(30 * scale)),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.8 * scale,
        (238, 238, 238),
        2,
        cv2.LINE_AA,
    )
    px0, py0, pw, ph = x0 + 12, y0 + int(48 * scale), bw - 24, bh - int(118 * scale)
    top = pods.get("top", 0.12)

    def to_xy(t, v):
        return int(px0 + pw + t * pw / 10), int(py0 + ph - min(1, v / top) * ph)

    for t, _, _, state in pods["trace"]:
        if state == "word":
            x = to_xy(t, 0)[0]
            cv2.line(image, (x, py0), (x, py0 + ph), (60, 110, 40), 2)
    for i, colour in ((2, GREY), (1, BLUE)):
        points = np.array([to_xy(r[0], r[i]) for r in pods["trace"]], np.int32)
        if len(points) > 1:
            cv2.polylines(image, [points], False, colour, 2, cv2.LINE_AA)
    ty = to_xy(0, pods["click"])[1]
    for x in range(px0, px0 + pw, 16):
        cv2.line(image, (x, ty), (min(x + 9, px0 + pw), ty), (77, 72, 229), 2)
    for k, (t, text) in enumerate(reversed(pods["events"][-2:])):
        cv2.putText(
            image,
            f"{-t:.1f} s ago  {text}",
            (x0 + 12, y0 + bh - int((14 + 26 * k) * scale)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55 * scale,
            (204, 204, 204),
            1,
            cv2.LINE_AA,
        )


class MiniMap:
    def __init__(self):
        self.xz, self.colours = np.empty((0, 2)), np.empty((0, 3), np.uint8)
        self.cache = {}
        rooms = sorted(RECORDINGS.glob("room-*.npz"))
        if rooms:
            d = np.load(rooms[-1])
            up = float(d["floor"]) - d["points"][:, 1]
            keep = (up > 0.15) & (up < 2.0)
            order = np.argsort(up[keep])
            self.xz = d["points"][keep][order][:, [0, 2]]
            self.colours = d["colours"][keep][order][:, ::-1]

    def layout(self, bw, bh):
        if (bw, bh) not in self.cache:
            lo, hi = np.minimum(self.xz.min(0), 0), np.maximum(self.xz.max(0), 0)
            s = min((bw - 24) / (hi[0] - lo[0]), (bh - 60) / (hi[1] - lo[1]))
            origin = np.array([bw / 2 - (lo[0] + hi[0]) / 2 * s, bh / 2 + 18 + (lo[1] + hi[1]) / 2 * s])
            u = (origin[0] + self.xz[:, 0] * s).astype(int)
            v = (origin[1] - self.xz[:, 1] * s).astype(int)
            room = np.zeros((bh, bw, 3), np.uint8)
            room[v, u] = self.colours
            room = cv2.dilate(room, np.ones((3, 3), np.uint8))
            self.cache[bw, bh] = (room, room.any(-1), s, origin)
        return self.cache[bw, bh]

    def draw(self, image, heading, found):
        if not len(self.xz):
            return
        h, w = image.shape[:2]
        bw, bh, m = w // 4, h // 3, w // 60
        x0, y0 = w - bw - m, h - bh - m
        box = image[y0 : y0 + bh, x0 : x0 + bw]
        room, mask, s, origin = self.layout(bw, bh)
        box[:] = (box * 0.35).astype(np.uint8)
        box[mask] = (0.35 * box[mask] + 0.65 * room[mask]).astype(np.uint8)
        scale = w / 1296

        def at(x, z):
            return int(x0 + origin[0] + x * s), int(y0 + origin[1] - z * s)

        cv2.putText(
            image,
            "Room",
            (x0 + 12, y0 + int(30 * scale)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.8 * scale,
            (238, 238, 238),
            2,
            cv2.LINE_AA,
        )
        rig = at(0, 0)
        for side in (-60, 60):
            a = np.radians(heading + side)
            cv2.line(image, rig, at(1.5 * np.sin(a), 1.5 * np.cos(a)), BLUE, 2, cv2.LINE_AA)
        cv2.circle(image, rig, 6, WHITE, -1, cv2.LINE_AA)
        for person in found:
            x, _, z = person["p"]
            spot = at(x, -z)
            colour = RED if person["target"] else GREEN
            cv2.circle(image, spot, 9, colour, -1, cv2.LINE_AA)
            label = f"#{person['id']} {person['range']:.1f} m"
            width = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.55 * scale, 2)[0][0]
            lx = spot[0] + 12 if spot[0] + 12 + width < x0 + bw - 6 else spot[0] - 12 - width
            cv2.putText(image, label, (lx, spot[1] + 6), cv2.FONT_HERSHEY_SIMPLEX, 0.55 * scale, colour, 2, cv2.LINE_AA)
