"""Tests for the Pi application. Fake modules replace the camera and the serial port."""

import importlib.util
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

SOURCE = Path(__file__).parents[1] / "src" / "sp-pi" / "app.py"


class FakeSerial:
    def __init__(self, *args, **kwargs):
        self.sent = []

    def readline(self):
        time.sleep(0.01)
        return b""

    def write(self, data):
        self.sent.append(json.loads(data))


@pytest.fixture
def pi(monkeypatch):
    fakes = {name: MagicMock() for name in ("libcamera", "picamera2", "picamera2.encoders", "picamera2.outputs")}
    fakes["picamera2.encoders"].MJPEGEncoder = object
    fakes["picamera2.outputs"].Output = object
    for name, fake in {**fakes, "serial": SimpleNamespace(Serial=FakeSerial)}.items():
        monkeypatch.setitem(sys.modules, name, fake)
    monkeypatch.setenv("SP_TOKEN", "test-token")
    spec = importlib.util.spec_from_file_location("sp_pi_app", SOURCE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def gimbal(pi):
    return pi.Gimbal("fake", SimpleNamespace(values={}))


@pytest.fixture
def call(pi, gimbal):
    web = pi.Server(("127.0.0.1", 0), gimbal, None)
    threading.Thread(target=web.serve_forever, daemon=True).start()

    def request(path, method="POST", token="test-token"):
        url = f"http://127.0.0.1:{web.server_address[1]}{path}"
        query = urllib.request.Request(url, headers={"X-Token": token}, method=method)
        try:
            with urllib.request.urlopen(query, timeout=2) as reply:
                return reply.status, json.loads(reply.read())
        except urllib.error.HTTPError as e:
            return e.code, None

    yield request
    web.shutdown()
    web.server_close()


def test_move_stays_in_the_gimbal_range(call):
    status, state = call("/move?x=500&y=-500")
    assert (status, state["x"], state["y"]) == (200, 90, -90)


@pytest.mark.parametrize("query", ["x=nan", "x=inf", "x=left"])
def test_move_rejects_a_bad_number(call, query):
    assert call(f"/move?{query}")[0] == 400


def test_aim_requires_a_position(call):
    assert call("/aim?u=0.5")[0] == 400


def test_requests_need_the_token(call):
    assert call("/move?x=10", token="wrong")[0] == 401
    assert call("/state", "GET", token="")[0] == 401


def test_commands_need_post(call):
    assert call("/move?x=10", "GET")[0] == 405


def test_watchdog_centres_the_gimbal(pi, gimbal):
    gimbal.move(40, 20)
    gimbal.light(100)
    gimbal.alive = time.monotonic() - pi.LINK_TIMEOUT - 1
    gimbal.watchdog()
    assert (gimbal.x, gimbal.y, gimbal.level, gimbal.failsafes) == (0, 0, 0, 1)


def test_pose_is_interpolated_between_samples(gimbal):
    gimbal.poses.extend([(10.0, 0.0, 0.0), (11.0, 10.0, -4.0)])
    assert gimbal.pose_at(10.5) == (5.0, -2.0)
