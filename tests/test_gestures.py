"""Tests for the head gesture detectors."""

from gestures import NOD_RATE, Hold, Swings


def nod(detector, start):
    return [detector.feed(start, 2.0, 0.0), detector.feed(start + 0.2, -2.0, 0.0)]


def test_double_nod_fires_once():
    detector = Swings(NOD_RATE)
    assert nod(detector, 1.0) + nod(detector, 1.6) == [False, False, False, True]


def test_single_or_slow_nods_do_not_fire():
    detector = Swings(NOD_RATE)
    assert not any(nod(detector, 1.0) + nod(detector, 4.0))


def test_motion_on_other_axes_does_not_fire():
    detector = Swings(NOD_RATE)
    assert not any(detector.feed(1 + i * 0.3, 2.0 * (-1) ** i, 2.0) for i in range(8))


def test_hold_fires_once_for_each_hold():
    detector = Hold(1.0)
    assert [detector.feed(t, True) for t in (1.0, 1.5, 2.1, 3.0)] == [False, False, True, False]
    detector.feed(3.1, False)
    assert [detector.feed(t, True) for t in (4.0, 5.1)] == [False, True]
