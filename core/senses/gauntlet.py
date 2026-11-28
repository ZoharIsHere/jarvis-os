"""Gauntlet: finger-gesture control from the webcam.

The camera is opened ONLY while setting `gauntlet_armed` is true AND the user is present
(Windows idle < 10 min). Otherwise the capture device is fully released (LED off).
Heavy libs (cv2, mediapipe) are imported inside the worker thread only.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from typing import Any

from . import _util
from .gesture_config import ConfigWatcher
from .gesture_engine import GestureEngine, GestureEvent

log = logging.getLogger("jarvis.gauntlet")

PRESENCE_IDLE_LIMIT_S = 600.0
CAM_W, CAM_H, CAM_FPS = 640, 360, 15
IDLE_FPS = 7                      # when no hand has been seen for a while
HAND_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/"
                  "hand_landmarker.task")
OBJ_MODEL_URL = ("https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/1/"
                 "efficientdet_lite0.tflite")


def should_run(armed: bool, idle_s: float, limit: float = PRESENCE_IDLE_LIMIT_S) -> bool:
    return bool(armed) and idle_s < limit


# ---- phone-in-hand focus detection (pure, testable) ------------------------------------------------
def hand_bbox(landmarks: Any, expand: float = 0.35) -> tuple[float, float, float, float]:
    xs = [p[0] for p in landmarks]
    ys = [p[1] for p in landmarks]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = x1 - x0, y1 - y0
    return (x0 - w * expand, y0 - h * expand, x1 + w * expand, y1 + h * expand)


def phone_in_hand(phones: list[tuple[tuple[float, float, float, float], float]],
                  hands: list[Any], big_area: float = 0.05, big_score: float = 0.5) -> bool:
    """phones: [(bbox_norm(x0,y0,x1,y1), score)]. True if a phone overlaps a hand, or a confidently
    detected, large phone is held up to the camera (the hand is often occluded by the phone)."""
    for (px0, py0, px1, py1), score in phones:
        parea = max(1e-9, (px1 - px0) * (py1 - py0))
        for lm in hands:
            hx0, hy0, hx1, hy1 = hand_bbox(lm)
            iw = min(px1, hx1) - max(px0, hx0)
            ih = min(py1, hy1) - max(py0, hy0)
            if iw > 0 and ih > 0 and (iw * ih) / parea > 0.2:
                return True
        if score >= big_score and parea >= big_area:
            return True
    return False


class PhoneTracker:
    """Fire once when a phone has been in hand continuously for > hold_s (checked every ~2 s)."""

    def __init__(self, hold_s: float = 20.0, grace_s: float = 5.0, repeat_s: float = 120.0) -> None:
        self.hold_s, self.grace_s, self.repeat_s = hold_s, grace_s, repeat_s
        self.reset()

    def reset(self) -> None:
        self.start: float | None = None
        self.last_seen = -1e9
        self.last_fire = -1e9

    def update(self, t: float, seen: bool) -> bool:
        if seen:
            if self.start is None or t - self.last_seen > self.grace_s:
                self.start = t
            self.last_seen = t
            if t - self.start > self.hold_s and t - self.last_fire >= self.repeat_s:
                self.last_fire = t
                return True
        elif self.start is not None and t - self.last_seen > self.grace_s:
            self.start = None
        return False


# ---- action execution ------------------------------------------------------------------------------
async def run_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    from core.tools import executor as _ex
    if getattr(_ex, "_active", None) is not None:  # live core: tiers, kill switch and audit apply
        return await _ex.run_tool(name, args, source="gesture")
    import core.hands  # noqa: F401  (registers tools)
    from core.tools.registry import REGISTRY, Tier
    spec = REGISTRY.get(name)
    if spec is None:
        return {"ok": False, "error": f"unknown tool {name}"}
    if spec.tier != Tier.SAFE:      # direct path bypasses confirmation, so SAFE tools only
        return {"ok": False, "error": "gesture may only run SAFE tools without the executor"}
    return await spec.fn(**args)


async def execute_action(action: dict[str, Any], event: GestureEvent, bus: Any = None, tool_runner=None) -> None:
    runner = tool_runner or run_tool
    typ = action.get("type")
    if typ == "wake":
        await _util.publish("wake", {"source": "gesture"}, bus)
    elif typ == "tool":
        args = dict(action.get("args") or {})
        afs = action.get("args_from_steps")
        if isinstance(afs, dict) and "steps" in event.data:
            args[afs.get("key", "delta")] = int(event.data["steps"]) * int(afs.get("per_step", 1))
        await runner(str(action["name"]), args)
    elif typ == "say":
        text = str(action.get("text", ""))
        untrusted_sources: list[str] = []
        if "{window}" in text:
            untrusted_sources.append("window_title")
            res = await runner("get_active_window", {})
            title = str(res.get("title", "")) if isinstance(res, dict) else ""
            from core.brain.fencing import fence
            text = text.replace("{window}", fence("window_title", title[:200]))
        ev: dict[str, Any] = {"text": text, "source": "gesture"}
        if untrusted_sources:  # the agent seeds turn.untrusted from this so confirmations show provenance
            ev["untrusted_sources"] = untrusted_sources
        await _util.publish("user.say", ev, bus)
    elif typ == "publish":
        await _util.publish(str(action["event"]), dict(action.get("data") or {}), bus)


class Gauntlet:
    def __init__(self, bus: Any = None) -> None:
        self.bus = bus
        self.watcher: ConfigWatcher | None = None
        self.engine = GestureEngine()
        self._task: asyncio.Task | None = None
        self._thread: threading.Thread | None = None
        self._stop_evt = threading.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._flags = {"focus": False}
        self._phone = PhoneTracker()
        self._backoff_until = 0.0
        self.camera_open = False

    # -- lifecycle --
    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._loop = asyncio.get_running_loop()
        self.watcher = ConfigWatcher()
        self._apply_config(initial=True)
        self._task = asyncio.create_task(self._supervise(), name="gauntlet")

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):
                pass
            self._task = None
        await asyncio.to_thread(self._stop_worker)

    def _apply_config(self, initial: bool = False) -> None:
        assert self.watcher
        if self.watcher.poll() or initial:
            self.engine.configure(self.watcher.engine_params(), self.watcher.enabled())

    async def _supervise(self) -> None:
        while True:
            try:
                self._apply_config()
                armed = bool(await _util.setting("gauntlet_armed", False))
                self._flags["focus"] = bool(await _util.setting("focus_mode", False))
                idle = await asyncio.to_thread(_util.idle_seconds)
                want = should_run(armed, idle) and time.monotonic() >= self._backoff_until
                running = self._thread is not None and self._thread.is_alive()
                if want and not running:
                    self._start_worker()
                elif not want and running:
                    await asyncio.to_thread(self._stop_worker)
                elif self._thread is not None and not running:
                    self._thread = None
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("gauntlet supervisor error")
            await asyncio.sleep(2.0)

    def _start_worker(self) -> None:
        self._stop_evt.clear()
        self.engine.reset()
        self._phone.reset()
        self._thread = threading.Thread(target=self._worker, name="gauntlet-cam", daemon=True)
        self._thread.start()

    def _stop_worker(self) -> None:
        self._stop_evt.set()
        t = self._thread
        if t and t.is_alive():
            t.join(timeout=5)
        self._thread = None

    # -- thread side --
    def _emit(self, coro) -> None:
        if self._loop:
            asyncio.run_coroutine_threadsafe(coro, self._loop)

    def _worker(self) -> None:
        cap = landmarker = detector = None
        try:
            import cv2  # type: ignore
            import mediapipe as mp  # type: ignore
            from mediapipe.tasks import python as mp_python  # type: ignore
            from mediapipe.tasks.python import vision  # type: ignore

            models = _util.data_dir() / "models"
            hand_model = models / "hand_landmarker.task"
            if not hand_model.exists():
                _util.download(HAND_MODEL_URL, hand_model)
            landmarker = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(hand_model)),
                running_mode=vision.RunningMode.VIDEO, num_hands=1,
                min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.5, min_tracking_confidence=0.5))
            backend = cv2.CAP_DSHOW if _util.IS_WINDOWS else cv2.CAP_ANY
            cap = cv2.VideoCapture(0, backend)
            if not cap.isOpened():
                raise RuntimeError("camera could not be opened")
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, CAM_W)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, CAM_H)
            cap.set(cv2.CAP_PROP_FPS, CAM_FPS)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            self.camera_open = True
            self.engine.params["aspect"] = CAM_W / CAM_H
            last_det, last_hand, t_prev = 0.0, time.monotonic(), 0.0
            t0 = time.monotonic()
            while not self._stop_evt.is_set():
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.05)
                    continue
                now = time.monotonic()
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                res = landmarker.detect_for_video(img, int((now - t0) * 1000))
                hands = [[(p.x, p.y, p.z) for p in h] for h in (res.hand_landmarks or [])]
                lm = hands[0] if hands else None
                if lm:
                    last_hand = now
                self.engine.params["aspect"] = frame.shape[1] / frame.shape[0]
                for ev in self.engine.update(now, lm):
                    self._emit(self._on_event(ev))
                if self._flags["focus"] and now - last_det >= 2.0:
                    last_det = now
                    if detector is None:
                        detector = self._make_detector(vision, mp_python, models)
                    if detector is not None:
                        phones = self._detect_phones(detector, mp, rgb)
                        if self._phone.update(now, phone_in_hand(phones, hands)):
                            self._emit(self._on_focus_violation())
                elif not self._flags["focus"]:
                    self._phone.reset()
                # pacing: ~15 fps with a hand, ~7 fps when idle
                period = 1.0 / (CAM_FPS if now - last_hand < 3.0 else IDLE_FPS)
                spare = period - (time.monotonic() - now)
                if spare > 0:
                    self._stop_evt.wait(spare)
        except Exception as e:
            log.warning("gauntlet worker stopped: %s", e)
            self._backoff_until = time.monotonic() + 300
            self._emit(_util.publish("toast", {"level": "warn", "text": f"Gauntlet unavailable: {e}"}, self.bus))
        finally:
            for closer in (cap and cap.release, landmarker and landmarker.close, detector and detector.close):
                try:
                    if closer:
                        closer()
                except Exception:
                    pass
            self.camera_open = False

    def _make_detector(self, vision, mp_python, models):
        try:
            path = models / "efficientdet_lite0.tflite"
            if not path.exists():
                _util.download(OBJ_MODEL_URL, path)
            return vision.ObjectDetector.create_from_options(vision.ObjectDetectorOptions(
                base_options=mp_python.BaseOptions(model_asset_path=str(path)),
                running_mode=vision.RunningMode.IMAGE, score_threshold=0.35, max_results=5,
                category_allowlist=["cell phone"]))
        except Exception as e:
            self._flags["focus"] = False
            self._emit(_util.publish("toast", {"level": "warn", "text": f"Focus detector unavailable: {e}"}, self.bus))
            return None

    @staticmethod
    def _detect_phones(detector, mp, rgb):
        h, w = rgb.shape[:2]
        res = detector.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
        out = []
        for d in res.detections:
            if not d.categories or d.categories[0].category_name != "cell phone":
                continue
            b = d.bounding_box
            out.append(((b.origin_x / w, b.origin_y / h, (b.origin_x + b.width) / w, (b.origin_y + b.height) / h),
                        float(d.categories[0].score)))
        return out

    # -- async side --
    async def _on_event(self, ev: GestureEvent) -> None:
        await _util.publish("gesture", {"name": ev.name, "confidence": ev.confidence}, self.bus)
        cfg = (self.watcher.config["gestures"].get(ev.name) if self.watcher else None) or {}
        if cfg.get("enabled", True) and cfg.get("action"):
            try:
                await execute_action(cfg["action"], ev, self.bus)
            except Exception:
                log.exception("gesture action failed")

    async def _on_focus_violation(self) -> None:
        await _util.publish("focus.violation", {}, self.bus)
        await _util.publish("toast", {"level": "warn", "text": "Focus mode: phone in hand for over 20 seconds."}, self.bus)


_instance: Gauntlet | None = None


async def start() -> None:
    global _instance
    if _instance is None:
        _instance = Gauntlet()
    _util.listen_for_settings()
    await _instance.start()


async def stop() -> None:
    if _instance is not None:
        await _instance.stop()
