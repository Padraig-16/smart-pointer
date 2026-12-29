# Install

You need a Mac with [uv](https://docs.astral.sh/uv/) and `ffmpeg`. The Pi must have Raspberry Pi OS Bookworm or later, with SSH access and an enabled serial port.

1. Install the Python packages on the Mac:

        uv sync

2. Install the camera and serial packages on the Pi:

        sudo apt install python3-picamera2 python3-serial

3. On the Mac, set `PI` to the user name and address of your Pi, then copy the application:

        PI=user@address sh src/sp-pi/deploy.sh

    The script starts the service on the Pi and prints a link to its web page. It also writes an access token to `src/sp-pi/.sp-token`.

4. If you want to make room maps, download the depth model:

        uv run hf download depth-anything/Depth-Anything-V2-Metric-Indoor-Base-hf --local-dir models/da2-metric-indoor-base

!!! warning
    The video and the access token have no encryption. Use a network that you trust.
