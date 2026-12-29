# smart-pointer

A Raspberry Pi 3B pan-tilt camera that follows people and shows them on a 3D map of the room. A Mac does the calculations, and AirPods head gestures can control the camera.

![Camera view with the tracked face, the room map and the AirPods trace](docs/images/hero.jpg)

## Start

[Install the software](docs/install.md), then start the Mac application:

```bash
SP_PI=http://address:8000 uv run python src/sp-mac/app.py
```

## Documentation

The [docs](docs/index.md) folder is an MkDocs site. To read it in a browser, use this command:

```bash
uv run mkdocs serve
```

## Develop

```bash
uv run ruff format && uv run ruff check && uv run ty check && uv run pytest
```
