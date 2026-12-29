"""Tests for the lens model and the tracker."""

import numpy as np
import pytest

from lens import SIZE, Lens
from rig import decode
from tracker import CONFIRM, LOST_AFTER, Tracker

BOX = (0, 0, 10, 10)


def test_unproject_reverses_project():
    lens = Lens.load()
    pixels = np.array([[SIZE[0] / 2, SIZE[1] / 2], [100, 100], [1200, 900]], float)
    assert np.allclose(lens.project(lens.unproject(pixels)), pixels, atol=1e-3)


def test_pixel_reverses_bearing():
    lens = Lens.load()
    azimuth, elevation = lens.bearing(300, 400, 20, -10)
    assert lens.pixel(azimuth, elevation, 20, -10) == pytest.approx((300, 400), abs=1e-3)


def test_tracker_confirms_a_target_and_follows_it():
    tracker = Tracker()
    for i in range(30):
        tracker.update([((i * 0.5, 0.0), BOX)], i / 10)
        assert (tracker.target(i / 10) is not None) == (i + 1 >= CONFIRM)
    assert len(tracker.tracks) == 1
    assert tracker.predict(2.9)[0] == pytest.approx(14.5, abs=0.5)
    assert tracker.predict(2.9)[2] == pytest.approx(5, abs=1)


def test_tracker_keeps_two_people_apart():
    tracker = Tracker()
    for i in range(5):
        tracker.update([((0.0, 0.0), BOX), ((40.0, 0.0), BOX)], i / 10)
    assert len(tracker.tracks) == 2
    assert {k.hits for k in tracker.tracks} == {5}


def test_tracker_drops_a_lost_target():
    tracker = Tracker()
    for i in range(5):
        tracker.update([((0.0, 0.0), BOX)], i / 10)
    tracker.update([], 0.4 + LOST_AFTER)
    assert tracker.target(0.4 + LOST_AFTER) is None


def test_decode_rejects_a_corrupt_frame():
    with pytest.raises(ValueError, match="corrupt"):
        decode(b"no image")
