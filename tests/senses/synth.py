"""Synthetic MediaPipe-style hand landmarks (21 x [x,y,z], normalised, aspect 16:9)."""
from __future__ import annotations

import math

import numpy as np

ASPECT = 16 / 9


def make_hand(fingers=(1, 1, 1, 1), thumb=1, cx=0.5, cy=0.6, scale=0.25, rot=0.0,
              pinch=False, snap=False) -> np.ndarray:
    """fingers = (index, middle, ring, pinky) extended flags. scale = hand length in frame-height units.
    rot rotates the hand in the image plane (radians) to test rotation invariance."""
    L: list[tuple[float, float]] = [(0.0, 0.0)] * 21   # in hand units, y up = negative (image coords)
    L[0] = (0.0, 0.0)
    xs = [-0.30, -0.10, 0.10, 0.30]           # mcp x for index..pinky (relative)
    lens = [1.0, 1.1, 1.0, 0.8]
    for i, (x, ln, ext) in enumerate(zip(xs, lens, fingers)):
        base = 5 + 4 * i
        mcp = (x, -0.95)
        L[base] = mcp
        if ext:
            L[base + 1] = (x, -0.95 - 0.30 * ln)
            L[base + 2] = (x, -0.95 - 0.55 * ln)
            L[base + 3] = (x, -0.95 - 0.78 * ln)
        else:                                  # curled: tip folds back over the palm
            L[base + 1] = (x, -0.95 - 0.28 * ln)
            L[base + 2] = (x, -0.95 - 0.10 * ln)
            L[base + 3] = (x, -0.60 - 0.0 * ln)
    L[1] = (-0.25, -0.30)
    L[2] = (-0.40, -0.50)
    if thumb:
        L[3] = (-0.62, -0.62)
        L[4] = (-0.85, -0.72)
    else:
        L[3] = (-0.15, -0.62)
        L[4] = (0.0, -0.58)
    pts = [list(p) for p in L]
    if pinch:                                   # thumb tip meets index tip
        pts[8] = [pts[4][0] + 0.02, pts[4][1] - 0.02]
        pts[4] = list(pts[4])
        pts[8] = [-0.62, -1.10]
        pts[4] = [-0.60, -1.08]
        pts[7] = [-0.40, -1.05]
    if snap:                                    # thumb tip meets middle tip, index not touching
        pts[12] = [-0.12, -1.05]
        pts[4] = [-0.10, -1.03]
        pts[11] = [-0.11, -1.10]
    a = np.array(pts, dtype=float) * scale      # height units
    c, s = math.cos(rot), math.sin(rot)
    a = np.stack([a[:, 0] * c - a[:, 1] * s, a[:, 0] * s + a[:, 1] * c], axis=1)
    out = np.zeros((21, 3))
    out[:, 0] = cx + a[:, 0] / ASPECT
    out[:, 1] = cy + a[:, 1]
    return out


PALM = dict(fingers=(1, 1, 1, 1), thumb=1)
FIST = dict(fingers=(0, 0, 0, 0), thumb=0)
POINT = dict(fingers=(1, 0, 0, 0), thumb=0)
TWO = dict(fingers=(1, 1, 0, 0), thumb=0)
PINCH = dict(fingers=(1, 1, 1, 1), thumb=1, pinch=True)
SNAP = dict(fingers=(0, 0, 0, 0), thumb=1, snap=True)


def run(engine, frames, fps=15.0, t0=0.0):
    """frames: iterable of landmarks|None. Returns list of (t, GestureEvent)."""
    ev = []
    for i, lm in enumerate(frames):
        t = t0 + i / fps
        for e in engine.update(t, lm):
            ev.append((t, e))
    return ev


def hold(kind: dict, seconds: float, fps=15.0, **kw):
    return [make_hand(**kind, **kw) for _ in range(int(seconds * fps))]
