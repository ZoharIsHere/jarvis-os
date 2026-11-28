"""Voice: wake word -> VAD capture -> faster-whisper -> user.say; assistant.done -> Piper TTS.

`VoicePipeline` is a pure state machine over 80 ms int16 frames with injected components, so it is
testable without audio hardware. Real components (openWakeWord, webrtcvad, faster-whisper, Piper,
sounddevice) are imported lazily inside their constructors.
"""
from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Any, Protocol

import numpy as np

from . import _util

log = logging.getLogger("jarvis.voice")

SAMPLE_RATE = 16000
FRAME = 1280                      # 80 ms, openWakeWord's native chunk
FRAME_MS = 80

IDLE, LISTENING, TRANSCRIBING, SPEAKING = "idle", "listening", "transcribing", "speaking"


@dataclass
class VoiceConfig:
    silence_ms: int = 900          # end of utterance after this much silence
    no_speech_timeout_ms: int = 6000
    max_utterance_ms: int = 25000
    min_speech_ms: int = 240
    wake_debounce_ms: int = 1500
    partial_every_ms: int = 2000
    partials: bool = False
    barge_in: bool = True
    tts: bool = True
    max_tts_chars: int = 900


class WakeDetector(Protocol):
    def process(self, frame: np.ndarray) -> bool: ...
    def reset(self) -> None: ...


class VAD(Protocol):
    def is_speech(self, frame: np.ndarray) -> bool: ...


class STT(Protocol):
    def transcribe(self, audio: np.ndarray) -> str: ...


class TTS(Protocol):
    async def speak(self, text: str) -> None: ...
    def stop(self) -> None: ...


_WAKE_PREFIX = re.compile(r"^\s*(hey[\s,]+|ok[\s,]+)?jarvis[\s,.:!-]*", re.I)
_HEB = re.compile(r"[֐-׿]")


def strip_wake_word(text: str) -> str:
    return _WAKE_PREFIX.sub("", text, count=1).strip()


def speakable(text: str, limit: int = 900) -> str:
    """Make assistant text suitable for TTS: no code, markdown, URLs; bounded length."""
    t = re.sub(r"```.*?```", " code omitted. ", text, flags=re.S)
    t = re.sub(r"`([^`]*)`", r"\1", t)
    t = re.sub(r"https?://\S+", " link ", t)
    t = re.sub(r"[*_#>|~]+", " ", t)
    t = re.sub(r"^\s*[-•]\s+", "", t, flags=re.M)
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > limit:
        cut = t[:limit]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        t = cut[: end + 1] if end > limit // 2 else cut
    return t


def mostly_hebrew(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return bool(letters) and sum(1 for c in letters if _HEB.match(c)) / len(letters) > 0.3


class VoicePipeline:
    def __init__(self, wake: WakeDetector, vad: VAD, stt: STT, tts: TTS, bus: Any = None,
                 cfg: VoiceConfig | None = None) -> None:
        if bus is None:
            from core.app.bus import bus as _bus
            bus = _bus
        self.wake, self.vad, self.stt, self.tts, self.bus = wake, vad, stt, tts, bus
        self.cfg = cfg or VoiceConfig()
        self.state = IDLE
        self.last_source: str | None = None
        self._buf: list[np.ndarray] = []
        self._speech_frames = 0
        self._silence_frames = 0
        self._total_frames = 0
        self._since_partial = 0
        self._partial_task: asyncio.Task | None = None
        self._speak_task: asyncio.Task | None = None
        self._debounce = 0
        self._pending: set[asyncio.Task] = set()
        bus.subscribe("user.say", self.on_user_say)
        bus.subscribe("assistant.done", self.on_assistant_done)
        bus.subscribe("wake", self.on_wake_event)

    # ---- bus handlers ------------------------------------------------------------------------
    async def on_user_say(self, data: dict[str, Any]) -> None:
        self.last_source = data.get("source")

    async def on_wake_event(self, data: dict[str, Any]) -> None:
        """A wake from gesture/hotkey/phone/open starts listening for a spoken request too."""
        if data.get("source") in (None, "voice"):
            return
        if self.state == IDLE:
            await self._begin_listening(publish_wake=False)

    async def on_assistant_done(self, data: dict[str, Any]) -> None:
        if not self.cfg.tts or self.last_source != "voice":
            return
        text = data.get("text") or ""
        if not text.strip() or mostly_hebrew(text):     # the English Piper voice cannot read Hebrew
            return
        spoken = speakable(text, self.cfg.max_tts_chars)
        if not spoken:
            return
        await self._cancel_speech()
        self._speak_task = asyncio.create_task(self._speak(spoken))

    async def _speak(self, text: str) -> None:
        self.state = SPEAKING
        await self.bus.publish("state", {"value": "speaking"})
        try:
            await self.tts.speak(text)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("tts failed")
        finally:
            if self.state == SPEAKING:
                self.state = IDLE
                self.wake.reset()
                await self.bus.publish("state", {"value": "idle"})

    async def _cancel_speech(self) -> None:
        t = self._speak_task
        self._speak_task = None
        if t and not t.done():
            self.tts.stop()
            t.cancel()
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass

    # ---- frame loop --------------------------------------------------------------------------
    async def on_frame(self, frame: np.ndarray) -> None:
        if self._debounce > 0:
            self._debounce -= 1
        if self.state == IDLE:
            if self.wake.process(frame) and self._debounce == 0:
                await self._begin_listening(publish_wake=True)
        elif self.state == SPEAKING:
            if self.cfg.barge_in and self.wake.process(frame) and self._debounce == 0:
                await self._cancel_speech()
                await self._begin_listening(publish_wake=True)
        elif self.state == LISTENING:
            await self._listen(frame)
        # TRANSCRIBING: frames dropped

    async def _begin_listening(self, publish_wake: bool) -> None:
        self.state = LISTENING
        self._buf, self._speech_frames, self._silence_frames = [], 0, 0
        self._total_frames, self._since_partial = 0, 0
        self._debounce = max(1, self.cfg.wake_debounce_ms // FRAME_MS)
        self.wake.reset()
        if publish_wake:
            await self.bus.publish("wake", {"source": "voice"})
        await self.bus.publish("state", {"value": "listening"})

    async def _listen(self, frame: np.ndarray) -> None:
        c = self.cfg
        self._buf.append(frame)
        self._total_frames += 1
        if self.vad.is_speech(frame):
            self._speech_frames += 1
            self._silence_frames = 0
        else:
            self._silence_frames += 1
        speech_ms = self._speech_frames * FRAME_MS
        if speech_ms == 0:
            if self._total_frames * FRAME_MS >= c.no_speech_timeout_ms:
                await self._abort()
            return
        if c.partials:
            self._since_partial += 1
            if self._since_partial * FRAME_MS >= c.partial_every_ms and (not self._partial_task or self._partial_task.done()):
                self._since_partial = 0
                self._partial_task = asyncio.create_task(self._partial(np.concatenate(self._buf)))
        ended = self._silence_frames * FRAME_MS >= c.silence_ms and speech_ms >= c.min_speech_ms
        too_long = self._total_frames * FRAME_MS >= c.max_utterance_ms
        noise_only = self._silence_frames * FRAME_MS >= c.silence_ms and speech_ms < c.min_speech_ms
        if noise_only:
            await self._abort()
        elif ended or too_long:
            await self._finalize()

    async def _partial(self, audio: np.ndarray) -> None:
        try:
            text = await asyncio.to_thread(self.stt.transcribe, audio)
        except Exception:
            return
        if self.state == LISTENING and text.strip():
            await self.bus.publish("transcript", {"text": text.strip(), "final": False})

    async def _abort(self) -> None:
        self.state = IDLE
        self._buf = []
        self.wake.reset()
        await self.bus.publish("state", {"value": "idle"})

    async def _finalize(self) -> None:
        self.state = TRANSCRIBING
        audio = np.concatenate(self._buf) if self._buf else np.zeros(0, dtype=np.int16)
        self._buf = []
        if self._partial_task and not self._partial_task.done():
            self._partial_task.cancel()
        try:
            text = strip_wake_word(await asyncio.to_thread(self.stt.transcribe, audio))
        except Exception:
            log.exception("transcription failed")
            text = ""
        self.state = IDLE
        self.wake.reset()
        if not text:
            await self.bus.publish("state", {"value": "idle"})
            return
        await self.bus.publish("transcript", {"text": text, "final": True})
        self.last_source = "voice"
        await self.bus.publish("user.say", {"text": text, "source": "voice"})


# ============================== real components ==============================================
class EnergyVAD:
    """Fallback VAD when webrtcvad is unavailable: adaptive RMS gate."""

    def __init__(self) -> None:
        self.floor = 150.0

    def is_speech(self, frame: np.ndarray) -> bool:
        rms = float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)) + 1e-6)
        speech = rms > max(450.0, self.floor * 3.0)
        if not speech:
            self.floor = 0.95 * self.floor + 0.05 * rms
        return speech


class WebRtcVAD:
    def __init__(self, aggressiveness: int = 2) -> None:
        import webrtcvad  # type: ignore
        self._v = webrtcvad.Vad(aggressiveness)

    def is_speech(self, frame: np.ndarray) -> bool:
        b = frame.astype(np.int16).tobytes()
        n = 320 * 2   # 20 ms slices
        slices = [b[i:i + n] for i in range(0, len(b) - n + 1, n)]
        voiced = sum(1 for s in slices if self._v.is_speech(s, SAMPLE_RATE))
        return voiced * 2 >= max(1, len(slices))


def make_vad() -> VAD:
    try:
        return WebRtcVAD()
    except Exception:
        log.info("webrtcvad unavailable, using energy VAD")
        return EnergyVAD()


class OpenWakeWord:
    """openWakeWord ('hey_jarvis' pretrained, onnx). Plain 'jarvis' usually also scores; set
    `wake_model_path` for a custom model and lower `wake_threshold` if it under-triggers."""

    def __init__(self, threshold: float = 0.45, model_path: str = "") -> None:
        import openwakeword  # type: ignore
        from openwakeword.model import Model  # type: ignore
        try:
            openwakeword.utils.download_models(["hey_jarvis"]) if not model_path else None
        except Exception:
            log.warning("openwakeword model download failed (offline?)")
        self._m = Model(wakeword_models=[model_path or "hey_jarvis"], inference_framework="onnx")
        self.threshold = threshold

    def process(self, frame: np.ndarray) -> bool:
        scores = self._m.predict(frame.astype(np.int16))
        return any(s >= self.threshold for s in scores.values())

    def reset(self) -> None:
        try:
            self._m.reset()
        except Exception:
            pass


def cuda_available() -> bool:
    try:
        import ctranslate2  # type: ignore
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


class FasterWhisperSTT:
    """Lazy-loaded multilingual faster-whisper; unloads after `idle_unload_s` to free VRAM."""

    def __init__(self, model: str = "small", language: str | None = None, idle_unload_s: float = 300.0) -> None:
        self.model_name, self.language, self.idle_unload_s = model, language, idle_unload_s
        self._model: Any = None
        self._last = time.monotonic()
        self._lock = threading.Lock()
        self.device = "cpu"

    def _load(self) -> Any:
        from faster_whisper import WhisperModel  # type: ignore
        if cuda_available():
            try:
                self.device = "cuda"
                return WhisperModel(self.model_name, device="cuda", compute_type="int8_float16")
            except Exception:
                log.warning("CUDA whisper failed, falling back to CPU")
        self.device = "cpu"
        return WhisperModel(self.model_name, device="cpu", compute_type="int8")

    def transcribe(self, audio: np.ndarray) -> str:
        with self._lock:
            if self._model is None:
                self._model = self._load()
            self._last = time.monotonic()
            x = audio.astype(np.float32) / 32768.0
            segs, _info = self._model.transcribe(x, language=self.language, beam_size=1,
                                                 condition_on_previous_text=False, vad_filter=False)
            return " ".join(s.text.strip() for s in segs).strip()

    def maybe_unload(self) -> None:
        with self._lock:
            if self._model is not None and time.monotonic() - self._last > self.idle_unload_s:
                self._model = None


def piper_urls(voice: str) -> tuple[str, str]:
    """en_GB-alan-medium -> HF rhasspy/piper-voices URLs (model, config)."""
    m = re.fullmatch(r"([a-z]{2})_([A-Z]{2})-([\w]+)-(\w+)", voice)
    if not m:
        raise ValueError(f"bad piper voice name: {voice}")
    lang, region, name, quality = m.groups()
    base = f"https://huggingface.co/rhasspy/piper-voices/resolve/main/{lang}/{lang}_{region}/{name}/{quality}/{voice}"
    return base + ".onnx", base + ".onnx.json"


class PiperTTS:
    def __init__(self, voice: str = "en_GB-alan-medium") -> None:
        self.voice_name = voice
        self._voice: Any = None
        self._stop = threading.Event()

    def _ensure(self) -> Any:
        if self._voice is None:
            from piper import PiperVoice  # type: ignore
            d = _util.data_dir() / "piper"
            model = d / f"{self.voice_name}.onnx"
            conf = d / f"{self.voice_name}.onnx.json"
            if not (model.exists() and conf.exists()):
                mu, cu = piper_urls(self.voice_name)
                _util.download(cu, conf)
                _util.download(mu, model)
            self._voice = PiperVoice.load(str(model), config_path=str(conf))
        return self._voice

    @staticmethod
    def _chunks(voice: Any, text: str):
        """Yield (int16 bytes, sample_rate) across piper-tts 1.2 and 1.3 APIs."""
        if hasattr(voice, "synthesize_stream_raw"):
            sr = voice.config.sample_rate
            for b in voice.synthesize_stream_raw(text):
                yield b, sr
        else:
            for ch in voice.synthesize(text):
                yield ch.audio_int16_bytes, ch.sample_rate

    def _blocking(self, text: str) -> None:
        import sounddevice as sd  # type: ignore
        self._stop.clear()
        voice = self._ensure()
        stream = None
        try:
            for data, sr in self._chunks(voice, text):
                if self._stop.is_set():
                    break
                if stream is None:
                    stream = sd.RawOutputStream(samplerate=sr, channels=1, dtype="int16")
                    stream.start()
                for i in range(0, len(data), 4096):   # small writes so stop() is responsive
                    if self._stop.is_set():
                        break
                    stream.write(data[i:i + 4096])
        finally:
            if stream is not None:
                try:
                    stream.abort() if self._stop.is_set() else stream.stop()
                    stream.close()
                except Exception:
                    pass

    async def speak(self, text: str) -> None:
        await asyncio.to_thread(self._blocking, text)

    def stop(self) -> None:
        self._stop.set()


# ============================== runtime ======================================================
class VoiceRuntime:
    def __init__(self) -> None:
        self.pipeline: VoicePipeline | None = None
        self._tasks: list[asyncio.Task] = []
        self._stream: Any = None
        self._q: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=64)
        self._stt: FasterWhisperSTT | None = None
        self._pump_task: asyncio.Task | None = None

    async def start(self) -> None:
        if self._tasks:
            return
        _util.listen_for_settings()
        self._tasks = [asyncio.create_task(self._supervise(), name="voice")]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            try:
                await t
            except (asyncio.CancelledError, Exception):
                pass
        self._tasks = []
        if self._pump_task:
            self._pump_task.cancel()
            self._pump_task = None
        self._close_stream()
        if self.pipeline:
            await self.pipeline._cancel_speech()

    async def _build(self) -> VoicePipeline | None:
        from core.app.bus import bus
        try:
            thr = float(await _util.setting("wake_threshold", 0.45))
            mp = str(await _util.setting("wake_model_path", ""))
            wake = await asyncio.to_thread(OpenWakeWord, thr, mp)
            vad = make_vad()
            lang = await _util.setting("voice_language", None)
            self._stt = FasterWhisperSTT(str(await _util.setting("whisper_model", "small")), lang or None)
            tts = PiperTTS(str(await _util.setting("piper_voice", "en_GB-alan-medium")))
            import sounddevice  # noqa: F401  (fail early if no audio stack)
        except Exception as e:
            log.warning("voice unavailable: %s", e)
            await bus.publish("toast", {"level": "warn", "text": f"Voice unavailable: {e}"})
            return None
        return VoicePipeline(wake, vad, self._stt, tts, bus, VoiceConfig(partials=cuda_available()))

    def _open_stream(self, loop: asyncio.AbstractEventLoop) -> None:
        import sounddevice as sd  # type: ignore

        def cb(indata, frames, t, status):  # audio thread
            frame = indata[:, 0].copy()
            try:
                loop.call_soon_threadsafe(self._q.put_nowait, frame)
            except (asyncio.QueueFull, RuntimeError):
                pass

        self._stream = sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=FRAME, callback=cb)
        self._stream.start()

    def _close_stream(self) -> None:
        s, self._stream = self._stream, None
        if s is not None:
            try:
                s.stop()
                s.close()
            except Exception:
                pass

    async def _supervise(self) -> None:
        loop = asyncio.get_running_loop()
        pump: asyncio.Task | None = None
        failed_until = 0.0
        while True:
            try:
                enabled = bool(await _util.setting("voice_enabled", True))
                if enabled and self._stream is None and time.monotonic() >= failed_until:
                    if self.pipeline is None:
                        self.pipeline = await self._build()
                    if self.pipeline is None:
                        failed_until = time.monotonic() + 300
                    else:
                        try:
                            self._open_stream(loop)
                            if not pump or pump.done():
                                pump = self._pump_task = asyncio.create_task(self._pump())
                        except Exception as e:
                            log.warning("microphone unavailable: %s", e)
                            failed_until = time.monotonic() + 60
                elif not enabled and self._stream is not None:
                    self._close_stream()
                if self.pipeline:
                    self.pipeline.cfg.tts = bool(await _util.setting("voice_tts", True))
                    self.pipeline.cfg.barge_in = bool(await _util.setting("voice_barge_in", True))
                if self._stt:
                    self._stt.maybe_unload()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("voice supervisor")
            await asyncio.sleep(2.0)

    async def _pump(self) -> None:
        while True:
            frame = await self._q.get()
            if self.pipeline is not None and self._stream is not None and len(frame) == FRAME:
                try:
                    await self.pipeline.on_frame(frame)
                except Exception:
                    log.exception("voice frame error")


_rt: VoiceRuntime | None = None


async def start() -> None:
    global _rt
    if _rt is None:
        _rt = VoiceRuntime()
    await _rt.start()


async def stop() -> None:
    if _rt is not None:
        await _rt.stop()
