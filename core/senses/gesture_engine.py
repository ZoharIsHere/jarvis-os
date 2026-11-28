"""Landmark-based gesture recognition. Pure numpy; no mediapipe/opencv; fully unit-testable.

Input per frame: 21 hand landmarks (x, y normalised 0..1 like MediaPipe) or None, plus a timestamp.
Pipeline: per-frame pose classification (rotation invariant) -> majority-vote smoothing with
hysteresis -> temporal detectors (holds, swipes, pinch drag, snap) -> events with cooldowns.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any, Deque

import numpy as np

WRIST, THUMB_MCP, THUMB_IP, THUMB_TIP = 0, 2, 3, 4
IDX_MCP, IDX_PIP, IDX_TIP = 5, 6, 8
MID_MCP, MID_PIP, MID_TIP = 9, 10, 12
RING_MCP, RING_PIP, RING_TIP = 13, 14, 16
PINKY_MCP, PINKY_PIP, PINKY_TIP = 17, 18, 20

OPEN_PALM, FIST, POINT, TWO_FINGER, PINCH = "open_palm", "fist", "point", "two_finger", "pinch"

DEFAULT_PARAMS: dict[str, Any] = {
    "mirror": True,              # selfie view: user's right == +x
    "aspect": 16 / 9,            # frame width/height, makes distances isotropic
    "extend_ratio": 1.18,        # tip-wrist / pip-wrist above this => finger extended
    "pinch_ratio": 0.32,         # thumb-index tip distance / hand size
    "snap_ratio": 0.30,          # thumb-middle tip distance / hand size (contact)
    "snap_release_ratio": 0.55,
    "snap_min_mid_ratio": 0.75,  # middle tip must not be buried in a fist (tip-wrist / pip-wrist)
    "vote_window": 5,
    "vote_min": 3,
    "wake_hold_s": 0.6,
    "wake_close_window_s": 1.2,
    "fist_hold_s": 1.0,
    "point_hold_s": 1.0,
    "point_still": 0.10,         # max fingertip drift (frame fraction) during point-hold
    "pinch_min_s": 0.2,
    "pinch_deadzone": 0.03,
    "pinch_step": 0.03,          # frame fraction per emitted step
    "swipe_window_s": 0.5,
    "swipe_dist": 0.22,
    "swipe_dominance": 1.5,
    "snap_max_s": 0.6,
    "cooldowns": {"repulsor": 3.0, "fist_hold": 2.0, "point_hold": 3.0, "swipe_left": 0.9, "swipe_right": 0.9,
                  "swipe_up": 0.9, "snap": 1.5},
}


@dataclass
class GestureEvent:
    name: str
    confidence: float
    data: dict[str, Any] = field(default_factory=dict)


def _pts(landmarks: Any, aspect: float) -> np.ndarray:
    a = np.asarray(landmarks, dtype=float)[:, :2].copy()
    a[:, 0] *= aspect
    return a


def hand_size(p: np.ndarray) -> float:
    return float(np.linalg.norm(p[MID_MCP] - p[WRIST])) + 1e-9


def finger_extended(p: np.ndarray, tip: int, pip: int, ratio: float) -> bool:
    w = p[WRIST]
    return float(np.linalg.norm(p[tip] - w)) > ratio * float(np.linalg.norm(p[pip] - w))


def thumb_extended(p: np.ndarray) -> bool:
    ref = p[PINKY_MCP]
    return float(np.linalg.norm(p[THUMB_TIP] - ref)) > 1.05 * float(np.linalg.norm(p[THUMB_IP] - ref))


def classify_pose(landmarks: Any, params: dict[str, Any] | None = None) -> tuple[str | None, dict[str, Any]]:
    """Return (pose or None, features)."""
    prm = {**DEFAULT_PARAMS, **(params or {})}
    p = _pts(landmarks, prm["aspect"])
    hs = hand_size(p)
    r = prm["extend_ratio"]
    idx = finger_extended(p, IDX_TIP, IDX_PIP, r)
    mid = finger_extended(p, MID_TIP, MID_PIP, r)
    ring = finger_extended(p, RING_TIP, RING_PIP, r)
    pnk = finger_extended(p, PINKY_TIP, PINKY_PIP, r)
    d_pinch = float(np.linalg.norm(p[THUMB_TIP] - p[IDX_TIP])) / hs
    d_snap = float(np.linalg.norm(p[THUMB_TIP] - p[MID_TIP])) / hs
    feats = {"hs": hs, "idx": idx, "mid": mid, "ring": ring, "pinky": pnk, "thumb": thumb_extended(p),
             "d_pinch": d_pinch, "d_snap": d_snap,
             "mid_ratio": float(np.linalg.norm(p[MID_TIP] - p[WRIST])) / (float(np.linalg.norm(p[MID_PIP] - p[WRIST])) + 1e-9),
             "pinch_pt": ((p[THUMB_TIP] + p[IDX_TIP]) / 2 / np.array([prm["aspect"], 1.0])),
             "two_pt": ((p[IDX_TIP] + p[MID_TIP]) / 2 / np.array([prm["aspect"], 1.0])),
             "idx_pt": p[IDX_TIP] / np.array([prm["aspect"], 1.0])}
    n = sum((idx, mid, ring, pnk))
    if d_pinch < prm["pinch_ratio"] and (mid or ring or pnk):
        pose = PINCH
    elif n == 4:
        pose = OPEN_PALM
    elif idx and mid and not ring and not pnk:
        pose = TWO_FINGER
    elif idx and not mid and not ring and not pnk:
        pose = POINT
    elif n == 0:
        pose = FIST
    else:
        pose = None
    return pose, feats


class GestureEngine:
    def __init__(self, params: dict[str, Any] | None = None) -> None:
        self.params: dict[str, Any] = {**DEFAULT_PARAMS, **(params or {})}
        self.params["cooldowns"] = {**DEFAULT_PARAMS["cooldowns"], **(self.params.get("cooldowns") or {})}
        self.enabled: set[str] | None = None   # None = all
        self.reset()

    def configure(self, params: dict[str, Any], enabled: set[str] | None = None) -> None:
        cd = {**self.params["cooldowns"], **(params.get("cooldowns") or {})}
        self.params = {**DEFAULT_PARAMS, **params}
        self.params["cooldowns"] = cd
        self.enabled = enabled

    def reset(self) -> None:
        self._votes: Deque[str | None] = deque(maxlen=int(self.params["vote_window"]))
        self.pose: str | None = None
        self.pose_since = 0.0
        self._last_fire: dict[str, float] = {}
        self._palm_armed = False
        self._last_palm_t = -1e9
        self._fist_suppressed = False
        self._fist_fired = False
        self._point_fired = False
        self._point_anchor: np.ndarray | None = None
        self._point_hold_start = 0.0
        self._pinch_anchor: np.ndarray | None = None
        self._pinch_axis: str | None = None
        self._pinch_active = False
        self._traj: Deque[tuple[float, float, float]] = deque()
        self._snap_start: float | None = None
        self._snap_frames = 0

    # --- helpers -------------------------------------------------------------
    def _ok(self, name: str, t: float) -> bool:
        if self.enabled is not None and name not in self.enabled:
            return False
        cd = self.params["cooldowns"].get(name, 0.0)
        return t - self._last_fire.get(name, -1e9) >= cd

    def _fire(self, name: str, t: float, conf: float, out: list[GestureEvent], **data: Any) -> None:
        self._last_fire[name] = t
        out.append(GestureEvent(name, round(float(conf), 2), data))

    def _fx(self, x: float) -> float:
        return 1.0 - x if self.params["mirror"] else x

    # --- main ----------------------------------------------------------------
    def update(self, t: float, landmarks: Any | None) -> list[GestureEvent]:
        out: list[GestureEvent] = []
        prm = self.params
        feats: dict[str, Any] | None = None
        raw: str | None = None
        if landmarks is not None:
            raw, feats = classify_pose(landmarks, prm)
        self._votes.append(raw)
        old = self.pose
        # majority vote + hysteresis: keep current pose unless another wins `vote_min` votes
        counts: dict[str | None, int] = {}
        for v in self._votes:
            counts[v] = counts.get(v, 0) + 1
        best = max(counts, key=lambda k: counts[k])
        conf = counts[best] / len(self._votes)
        if best != self.pose and counts[best] >= prm["vote_min"]:
            self.pose, self.pose_since = best, t
        if self.pose != old:
            self._on_pose_change(old, self.pose, t)
        pose = self.pose
        stable_conf = counts.get(pose, 0) / len(self._votes)

        if feats is None:
            self._snap_start, self._snap_frames = None, 0
            self._prune(t)
            return out

        held = t - self.pose_since

        # repulsor: open palm held, then close to fist
        if pose == OPEN_PALM:
            if held >= prm["wake_hold_s"]:
                self._palm_armed = True
            if self._palm_armed:
                self._last_palm_t = t
        if self._palm_armed and t - self._last_palm_t > prm["wake_close_window_s"]:
            self._palm_armed = False
        if pose == FIST and self._palm_armed and old != FIST:
            self._palm_armed = False
            self._fist_suppressed = True
            if self._ok("repulsor", t):
                self._fire("repulsor", t, 0.7 + 0.3 * stable_conf, out)

        # fist hold -> pause/play
        if pose == FIST and not self._fist_suppressed and not self._fist_fired and held >= prm["fist_hold_s"]:
            self._fist_fired = True
            if self._ok("fist_hold", t):
                self._fire("fist_hold", t, 0.7 + 0.3 * stable_conf, out)

        # point hold -> "what is this"
        if pose == POINT:
            cur = np.asarray(feats["idx_pt"])
            if self._point_anchor is None or float(np.linalg.norm(cur - self._point_anchor)) > prm["point_still"]:
                self._point_anchor, self._point_hold_start = cur, t
            if not self._point_fired and t - self._point_hold_start >= prm["point_hold_s"]:
                self._point_fired = True
                if self._ok("point_hold", t):
                    self._fire("point_hold", t, 0.7 + 0.3 * stable_conf, out)

        # pinch drag -> pinch_volume (vertical) / pinch_seek (horizontal)
        if pose == PINCH:
            pt = np.asarray(feats["pinch_pt"])
            pt = np.array([self._fx(pt[0]), pt[1]])
            if not self._pinch_active and held >= prm["pinch_min_s"]:
                self._pinch_active, self._pinch_anchor, self._pinch_axis = True, pt, None
            if self._pinch_active and self._pinch_anchor is not None:
                d = pt - self._pinch_anchor
                if self._pinch_axis is None and max(abs(d[0]), abs(d[1])) > prm["pinch_deadzone"]:
                    self._pinch_axis = "x" if abs(d[0]) > abs(d[1]) else "y"
                if self._pinch_axis:
                    comp = d[0] if self._pinch_axis == "x" else -d[1]   # up = positive
                    steps = int(comp / prm["pinch_step"])
                    if steps != 0:
                        name = "pinch_seek" if self._pinch_axis == "x" else "pinch_volume"
                        if self.enabled is None or name in self.enabled:
                            out.append(GestureEvent(name, round(0.7 + 0.3 * stable_conf, 2), {"steps": steps}))
                        adv = steps * prm["pinch_step"]
                        if self._pinch_axis == "x":
                            self._pinch_anchor = self._pinch_anchor + np.array([adv, 0.0])
                        else:
                            self._pinch_anchor = self._pinch_anchor + np.array([0.0, -adv])

        # two-finger swipes
        if pose == TWO_FINGER:
            pt = np.asarray(feats["two_pt"])
            self._traj.append((t, self._fx(float(pt[0])), float(pt[1])))
            self._prune(t)
            if len(self._traj) >= 3:
                t0, x0, y0 = self._traj[0]
                _, x1, y1 = self._traj[-1]
                dx, dy = x1 - x0, y1 - y0
                name = None
                if abs(dx) >= prm["swipe_dist"] and abs(dx) >= prm["swipe_dominance"] * abs(dy):
                    name = "swipe_right" if dx > 0 else "swipe_left"
                elif -dy >= prm["swipe_dist"] and -dy >= prm["swipe_dominance"] * abs(dx):
                    name = "swipe_up"
                if name and self._ok(name, t):
                    self._fire(name, t, 0.7 + 0.3 * stable_conf, out)
                    self._traj.clear()
        else:
            self._traj.clear()

        # snap approximation: thumb-middle contact then quick release (not a pinch)
        contact = (feats["d_snap"] < prm["snap_ratio"] and feats["d_pinch"] > prm["pinch_ratio"] * 1.2
                   and feats["mid_ratio"] >= prm["snap_min_mid_ratio"])
        if contact:
            if self._snap_start is None:
                self._snap_start = t
            self._snap_frames += 1
        elif self._snap_start is not None:
            released = feats["d_snap"] > prm["snap_release_ratio"]
            if released and self._snap_frames >= 1 and t - self._snap_start <= prm["snap_max_s"]:
                if self._ok("snap", t):
                    self._fire("snap", t, 0.65, out)
                self._snap_start, self._snap_frames = None, 0
            elif t - self._snap_start > prm["snap_max_s"]:
                self._snap_start, self._snap_frames = None, 0
        return out

    def _prune(self, t: float) -> None:
        w = self.params["swipe_window_s"]
        while self._traj and t - self._traj[0][0] > w:
            self._traj.popleft()

    def _on_pose_change(self, old: str | None, new: str | None, t: float) -> None:
        if old == FIST:
            self._fist_suppressed = False
            self._fist_fired = False
        if new == FIST:
            self._fist_fired = False
        if old == POINT or new == POINT:
            self._point_anchor, self._point_fired = None, False
            self._point_hold_start = t
        if old == PINCH:
            self._pinch_active, self._pinch_anchor, self._pinch_axis = False, None, None
        if new != TWO_FINGER:
            self._traj.clear()
