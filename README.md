# smart-pointer

A Raspberry Pi 3B pan-tilt camera that follows people and shows them on a 3D map of the room. A Mac does the calculations, and AirPods head gestures can control the camera. The [results](docs/results.md) are on a separate page.

![Camera view with the tracked face, the room map and the AirPods trace](docs/images/hero.jpg)

[![The room map during a gimbal sweep](docs/images/room-build.gif)](docs/images/room-build.mp4)

## Install

You need [uv](https://docs.astral.sh/uv/) and `ffmpeg` on the Mac. On the Pi, enable SSH and the serial port, then install `python3-picamera2` and `python3-serial` with `apt`.

```bash
uv sync
PI=user@address sh src/sp-pi/deploy.sh
```

Room maps also need the depth model:

```bash
uv run hf download depth-anything/Depth-Anything-V2-Metric-Indoor-Base-hf --local-dir models/da2-metric-indoor-base
```

## Run

```bash
SP_PI=http://address:8000 uv run python src/sp-mac/app.py
```

Open <http://localhost:8080> for the camera or <http://localhost:8080/map> for the room map. Stop this application before you calibrate the lens with `calibrate.py` or make a new map with `scan.py`. Both programs are in `src/sp-mac` and use the same `SP_PI` variable.

> [!CAUTION]
> The video and the access token have no encryption, so use a network that you trust. If you set `SP_HOST=0.0.0.0`, all devices on the network can control the camera.

## Head gestures

```bash
sh src/sp-airpods/build.sh
uv run python src/sp-airpods/gestures.py
```

| Gesture | Result |
|---|---|
| Nod two times | Starts or stops tracking |
| Shake your head | Stops all movement and centres the gimbal |
| Tilt your head for 3 seconds | Sets the light to on or off |
| Look up for 1 second | Starts or stops a recording |

## Develop

```bash
uv run ruff format && uv run ruff check && uv run ty check && uv run pytest
```
