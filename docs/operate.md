# Operate

Start the Mac application:

```bash
SP_PI=http://address:8000 uv run python src/sp-mac/app.py
```

Open <http://localhost:8080> for the camera or <http://localhost:8080/map> for the room map. If the Pi loses contact with the Mac for 2 seconds, it centres the gimbal with the light off.

## Head gestures

Build the motion helper one time:

```bash
sh src/sp-airpods/build.sh
```

Then start the gesture program while the Mac application runs:

```bash
uv run python src/sp-airpods/gestures.py
```

| Gesture | Result |
|---|---|
| Nod two times | Starts or stops tracking |
| Shake your head | Stops all movement and centres the gimbal |
| Tilt your head for 3 seconds | Sets the light to on or off |
| Look up for 1 second | Starts or stops a recording |

## Calibration and room maps

Stop the Mac application before you use these commands, because they also move the gimbal. They use the same `SP_PI` variable.

| Command | Result |
|---|---|
| `uv run python src/sp-mac/calibrate.py` | Calibrates the lens |
| `uv run python src/sp-mac/scan.py` | Makes a new room map |

## Settings

| Variable | Default | Function |
|---|---|---|
| `SP_PI` | `http://192.168.2.2:8000` | Address of the Pi |
| `SP_HOST` | `127.0.0.1` | Address on which the Mac application listens |
| `SP_PORT` | `8080` | Port of the Mac application |
| `SP_TOKEN` | Contents of `src/sp-pi/.sp-token` | Access token for the Pi |
| `SP_DEPTH` | `models/da2-metric-indoor-base` | Folder of the depth model |

!!! warning
    The Mac web page has no password. If you set `SP_HOST` to `0.0.0.0`, all devices on the network can control the camera.
