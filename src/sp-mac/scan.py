"""Sweep the gimbal and build the 3D room map."""

import argparse
import time
from pathlib import Path

import numpy as np
from scipy import ndimage

from depth import Depth
from rig import RECORDINGS, decode, pi, pi_frames, recorded

PANS = range(-90, 91, 30)
TILTS = (-30, 0, 25)
SETTLE = 1.5
MAX_RANGE = 10.0
EDGE = 0.08
STRIDE = 2
BIN = 0.4
DRIFT = 1.25
ROOM_HEIGHT = 2.5
RNG = np.random.default_rng(0)


def live(folder):
    folder.mkdir(parents=True)
    for tilt in TILTS:
        for pan in PANS:
            pi("/move", x=pan, y=tilt, speed=60)
            time.sleep(SETTLE)
            for jpeg, (gx, gy, _) in pi_frames():
                if abs(gx - pan) < 1 and abs(gy - tilt) < 1:
                    (folder / f"{gx:.2f}_{gy:.2f}.jpg").write_bytes(jpeg)
                    yield decode(jpeg), gx, gy
                    break
    pi("/move", x=0, y=0, speed=60)


def saved(folder):
    for path in sorted(Path(folder).glob("*.jpg")):
        pan, tilt = map(float, path.stem.split("_"))
        yield decode(path.read_bytes()), pan, tilt


def cloud(depth, views):
    """Fuse all views into one range and one colour for each direction."""
    bins, ranges, owners, colours = [], [], [], []
    for owner, (image, pan, tilt, *_) in enumerate(views):
        tiles, depths = depth(image)
        for n, (view, d) in enumerate(zip(tiles, depths, strict=True)):
            gy, gx = np.gradient(d)
            keep = ((view.sum(-1) > 0) & (d < MAX_RANGE) & (np.hypot(gx, gy) < EDGE * d))[::STRIDE, ::STRIDE].ravel()
            rays = depth.tiles[n][0].reshape(*d.shape, 3)[::STRIDE, ::STRIDE].reshape(-1, 3)[keep]
            dirs = depth.lens.to_world(rays / np.linalg.norm(rays, axis=1, keepdims=True), pan, tilt)
            az = np.degrees(np.arctan2(dirs[:, 0], dirs[:, 2])) + 180
            el = np.degrees(np.arcsin(np.clip(-dirs[:, 1], -1, 1))) + 90
            bins.append((el / BIN).astype(int) * int(360 / BIN) + (az / BIN).astype(int))
            ranges.append(np.log(d[::STRIDE, ::STRIDE].ravel()[keep] * np.linalg.norm(rays, axis=1)))
            owners.append(np.full(keep.sum(), owner * len(depth.tiles) + n))
            colours.append(view[::STRIDE, ::STRIDE].reshape(-1, 3)[keep][:, ::-1])
        print(f"pan {pan:6.1f} tilt {tilt:5.1f}", flush=True)
    bins, ranges, owners, colours = map(np.concatenate, (bins, ranges, owners, colours))
    cells, slot = np.unique(bins, return_inverse=True)
    for _ in range(3):
        median = ndimage.median(ranges, slot, np.arange(len(cells)))[slot]
        for owner in np.unique(owners):
            mine = owners == owner
            x, y = ranges[mine], median[mine]
            b, a = np.polyfit(x, y, 1)
            b = float(np.clip(b, 1 / DRIFT, DRIFT))
            a = float(np.median(y - b * x))
            ranges[mine] = a + b * x
    median = np.exp(ndimage.median(ranges, slot, np.arange(len(cells))))
    colour = np.column_stack([ndimage.mean(colours[:, c].astype(float), slot, np.arange(len(cells))) for c in range(3)])
    az = np.radians((cells % int(360 / BIN) + 0.5) * BIN - 180)
    el = np.radians((cells // int(360 / BIN) + 0.5) * BIN - 90)
    dirs = np.column_stack([np.cos(el) * np.sin(az), -np.sin(el), np.cos(el) * np.cos(az)])
    return (dirs * median[:, None]).astype(np.float32), colour.astype(np.uint8)


def plane(points, side):
    """Return the distance from the rig to the floor (side 1) or to the ceiling (side -1)."""
    up = -side * points[:, 1]
    low = points[up < np.percentile(up, 20)]
    most, distance = 0, None
    for _ in range(300):
        a, b, c = low[RNG.choice(len(low), 3, replace=False)]
        n = np.cross(b - a, c - a)
        if np.linalg.norm(n) < 1e-9 or abs(n[1]) / np.linalg.norm(n) < 0.9:
            continue
        n /= np.linalg.norm(n)
        count = (abs((low - a) @ n) < 0.03).sum()
        if count > most:
            most, distance = count, abs(a @ n)
    if distance is None:
        raise ValueError("No level plane found in the point cloud")
    return distance


def save(points, colours, height, path):
    np.savez_compressed(path.with_suffix(".npz"), points=points, colours=colours, floor=height)
    fields = [f"property float {axis}" for axis in "xyz"] + [f"property uchar {c}" for c in ("red", "green", "blue")]
    lines = ["ply", "format binary_little_endian 1.0", f"element vertex {len(points)}", *fields, "end_header", ""]
    rows = np.empty(len(points), dtype=[("p", "<f4", 3), ("c", "u1", 3)])
    rows["p"], rows["c"] = points * [1, -1, -1], colours
    path.with_suffix(".ply").write_bytes("\n".join(lines).encode() + rows.tobytes())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", nargs="?", help="recording or saved sweep folder (default: do a live sweep)")
    args = parser.parse_args()
    depth = Depth()
    path = RECORDINGS / time.strftime("room-%Y%m%d-%H%M%S")
    source = Path(args.source) if args.source else None
    views = live(path) if source is None else saved(source) if source.is_dir() else recorded(source, every=15.0)
    points, colours = cloud(depth, views)
    height, ceiling = plane(points, 1), plane(points, -1)
    k = ROOM_HEIGHT / (height + ceiling)
    points, height = points * k, height * k
    save(points, colours, height, path)
    print(f"fitted room height {height / k + ceiling:.2f} m, scaled by {k:.2f} to {ROOM_HEIGHT} m")
    print(f"rig {height:.2f} m above the floor")
    print(f"{len(points)} points saved to {path}.npz and .ply")


if __name__ == "__main__":
    main()
