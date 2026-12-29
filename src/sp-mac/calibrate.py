"""Calibrate the fisheye lens from known gimbal rotations."""

import itertools
import json
import time

import cv2
import numpy as np
from scipy.optimize import least_squares

from lens import CALIBRATION, DEFAULT, SIZE, Lens
from rig import decode, pi, pi_frames

PANS = range(-40, 41, 10)
TILTS = (-20, 0, 20)
SETTLE = 1.5


def grab():
    jpeg, pose = next(pi_frames())
    return decode(jpeg, cv2.IMREAD_GRAYSCALE), pose[:2]


def capture():
    views = []
    for tilt in TILTS:
        for pan in PANS:
            pi("/move", x=pan, y=tilt, speed=60)
            time.sleep(SETTLE)
            image, pose = grab()
            views.append((image, pose))
            print(f"view {len(views)}: commanded {pan}, {tilt}  measured {pose[0]:.1f}, {pose[1]:.1f}")
    pi("/move", x=0, y=0, speed=60)
    return views


def matches(views):
    sift = cv2.SIFT.create(2000)
    features = [sift.detectAndCompute(image, None) for image, _ in views]
    matcher = cv2.BFMatcher()
    pairs = []
    for i, j in itertools.combinations(range(len(views)), 2):
        (pi_, ti), (pj, tj) = views[i][1], views[j][1]
        if abs(pi_ - pj) > 30 or abs(ti - tj) > 25:
            continue
        (ki, di), (kj, dj) = features[i], features[j]
        good = [m for m, n in matcher.knnMatch(di, dj, k=2) if m.distance < 0.7 * n.distance]
        for m in good:
            pairs.append((i, j, *ki[m.queryIdx].pt, *kj[m.trainIdx].pt))
    return np.array(pairs)


def lens_from(params):
    f, cx, cy, k1, k2, a, b, c = params
    return Lens(f, cx, cy, k1, k2, [a, b, c])


def residuals(params, pairs, poses):
    lens = lens_from(params)
    out = np.empty((len(pairs), 2))
    for i, j in {(int(i), int(j)) for i, j in pairs[:, :2]}:
        rows = (pairs[:, 0] == i) & (pairs[:, 1] == j)
        world = lens.to_world(lens.unproject(pairs[rows, 2:4]), *poses[i])
        out[rows] = lens.project(lens.to_camera(world, *poses[j])) - pairs[rows, 4:6]
    return out.ravel()


def fit(pairs, poses, start):
    result = least_squares(residuals, start, args=(pairs, poses), loss="soft_l1", f_scale=2.0, x_scale="jac")
    error = np.hypot(*residuals(result.x, pairs, poses).reshape(-1, 2).T)
    return result.x, error


def main():
    views = capture()
    poses = [pose for _, pose in views]
    pairs = matches(views)
    print(f"{len(pairs)} matches")
    d = DEFAULT
    start = np.array([d["f"], d["cx"], d["cy"], 0.0, 0.0, 0.0, 0.0, 0.0])
    before = np.hypot(*residuals(start, pairs, poses).reshape(-1, 2).T)
    params, error = fit(pairs, poses, start)
    keep = error < 4
    params, error = fit(pairs[keep], poses, params)
    f, cx, cy, k1, k2, a, b, c = params.tolist()
    print(f"linear model: median reprojection error {np.median(before):.1f} px")
    print(
        f"fitted model: median {np.median(error):.2f} px, p95 {np.percentile(error, 95):.2f} px on {keep.sum()} inliers"
    )
    print(f"f {f:.1f} px/rad, centre {cx:.1f}, {cy:.1f}, k1 {k1:.4f}, k2 {k2:.4f}")
    print(f"mount {np.degrees([a, b, c]).round(2)} deg")
    lens = lens_from(params)
    half = [
        lens.bearing(0, SIZE[1] / 2, 0, 0)[0],
        lens.bearing(SIZE[0], SIZE[1] / 2, 0, 0)[0],
        lens.bearing(SIZE[0] / 2, 0, 0, 0)[1],
        lens.bearing(SIZE[0] / 2, SIZE[1], 0, 0)[1],
    ]
    print(f"field of view {half[1] - half[0]:.1f} x {half[2] - half[3]:.1f} deg")
    CALIBRATION.write_text(json.dumps({"f": f, "cx": cx, "cy": cy, "k1": k1, "k2": k2, "mount": [a, b, c]}, indent=2))
    print(CALIBRATION)


if __name__ == "__main__":
    main()
