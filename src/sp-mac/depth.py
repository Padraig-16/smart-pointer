"""Metric depth from straightened fisheye views."""

import os
from pathlib import Path

import cv2
import numpy as np
import torch
from transformers import AutoImageProcessor, AutoModelForDepthEstimation

from lens import SIZE, Lens, rot_x

MODEL = os.environ.get("SP_DEPTH", str(Path(__file__).parents[2] / "models" / "da2-metric-indoor-base"))
VIEW = (640, 480)
HFOV = 60
PITCHES = (0,)


class Depth:
    def __init__(self, lens=None, pitches=PITCHES):
        self.lens = lens or Lens.load()
        self.device = "mps" if torch.backends.mps.is_available() else "cpu"
        self.processor = AutoImageProcessor.from_pretrained(MODEL, local_files_only=True)
        model = AutoModelForDepthEstimation.from_pretrained(MODEL, local_files_only=True, use_safetensors=True)
        self.model = model.to(self.device).eval()
        w, h = VIEW
        self.f = w / 2 / np.tan(np.radians(HFOV) / 2)
        u, v = np.meshgrid(np.arange(w) - w / 2 + 0.5, np.arange(h) - h / 2 + 0.5)
        rays = np.stack([u / self.f, v / self.f, np.ones_like(u)], -1).reshape(-1, 3)
        self.tiles = []
        for pitch in pitches:
            turn = rot_x(np.radians(-pitch))
            pixels = self.lens.project(rays @ turn.T).reshape(h, w, 2).astype(np.float32)
            self.tiles.append((rays @ turn.T, pixels[..., 0], pixels[..., 1]))

    @torch.no_grad()
    def __call__(self, image):
        if image.shape[1] != SIZE[0]:
            image = cv2.resize(image, SIZE)
        views = [cv2.remap(image, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT) for _, mx, my in self.tiles]
        rgb = [cv2.cvtColor(view, cv2.COLOR_BGR2RGB) for view in views]
        inputs = self.processor(images=rgb, return_tensors="pt").to(self.device)
        depth = self.model(**inputs).predicted_depth
        depth = torch.nn.functional.interpolate(depth[:, None], size=VIEW[::-1], mode="bilinear", align_corners=False)
        return views, depth[:, 0].float().cpu().numpy()
