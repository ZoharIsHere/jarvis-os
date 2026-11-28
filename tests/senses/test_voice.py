import asyncio

import numpy as np
import pytest

from core.app.bus import Bus
from core.senses.voice import (FRAME, EnergyVAD, VoiceConfig, VoicePipeline, mostly_hebrew, piper_urls, speakable,
                               strip_wake_word)


WAKE, SPEECH, SIL = 7000, 3000, 0


def fr(kind):
    return np.full(FRAME, kind, dtype=np.int16)


class FakeWake:
    def __init__(self): self.resets = 0
    def process(self, f): return int(f[0]) == WAKE
    def reset(self): self.resets += 1


class FakeVAD:
    def is_speech(self, f): return int(f[0]) == SPEECH


class FakeSTT:
    def __init__(self, text="what time is it"): self.text, self.calls = text, 0
    def transcribe(self, audio): self.calls += 1; return self.text


class FakeTTS:
    def __init__(self): self.spoken, self.stopped, self.gate = [], 0, asyncio.Event()
    async def speak(self, text):
        self.spoken.append(text)
        await self.gate.wait()
    def stop(self): self.stopped += 1


class Rec:
    def __init__(self, bus):
        self.ev = []
        async def h(d): self.ev.append((d["type"], d["data"]))
        bus.subscribe("*", h)
    def types(self): return [t for t, _ in self.ev]
    def states(self): return [d["value"] for t, d in self.ev if t == "state"]


async def settle():
    for _ in range(5):
        await asyncio.sleep(0)


def make(text="what time is it", **cfg):
    bus = Bus()
    rec = Rec(bus)
    tts, stt = FakeTTS(), FakeSTT(text)
    p = VoicePipeline(FakeWake(), FakeVAD(), stt, tts, bus, VoiceConfig(**cfg))
    return p, rec, tts, stt, bus


async def feed(p, kinds):
    for k in kinds:
        await p.on_frame(fr(k))
    await settle()


@pytest.mark.asyncio
async def test_wake_listen_transcribe_user_say():
    p, rec, tts, stt, _ = make()
    await feed(p, [SIL, WAKE])
    assert p.state == "listening"
    await feed(p, [SPEECH] * 8 + [SIL] * 12)
    assert p.state == "idle"
    assert ("wake", {"source": "voice"}) in rec.ev
    assert ("transcript", {"text": "what time is it", "final": True}) in rec.ev
    assert ("user.say", {"text": "what time is it", "source": "voice"}) in rec.ev
    order = rec.types()
    assert order.index("wake") < order.index("transcript") < order.index("user.say")
    assert rec.states()[0] == "listening"
    assert p.last_source == "voice"


@pytest.mark.asyncio
async def test_wake_word_prefix_stripped():
    p, rec, *_ = make(text="Jarvis, open spotify")
    await feed(p, [WAKE] + [SPEECH] * 6 + [SIL] * 12)
    assert ("user.say", {"text": "open spotify", "source": "voice"}) in rec.ev
    assert strip_wake_word("hey jarvis what's up") == "what's up"


@pytest.mark.asyncio
async def test_no_speech_timeout_returns_idle_without_user_say():
    p, rec, _, stt, _ = make(no_speech_timeout_ms=800)
    await feed(p, [WAKE] + [SIL] * 12)
    assert p.state == "idle" and stt.calls == 0
    assert "user.say" not in rec.types() and rec.states()[-1] == "idle"


@pytest.mark.asyncio
async def test_short_noise_burst_is_ignored():
    p, rec, _, stt, _ = make()
    await feed(p, [WAKE, SPEECH] + [SIL] * 14)
    assert p.state == "idle" and stt.calls == 0 and "user.say" not in rec.types()


@pytest.mark.asyncio
async def test_empty_transcript_publishes_nothing():
    p, rec, *_ = make(text="  ")
    await feed(p, [WAKE] + [SPEECH] * 6 + [SIL] * 12)
    assert "user.say" not in rec.types() and p.state == "idle"


@pytest.mark.asyncio
async def test_max_utterance_cuts_off():
    p, rec, *_ = make(max_utterance_ms=800)
    await feed(p, [WAKE] + [SPEECH] * 20)
    assert "user.say" in rec.types()


@pytest.mark.asyncio
async def test_tts_only_for_voice_turns():
    p, rec, tts, _, bus = make()
    await bus.publish("user.say", {"text": "hi", "source": "keyboard"}); await settle()
    await bus.publish("assistant.done", {"text": "Good evening, sir."}); await settle()
    assert tts.spoken == []
    await bus.publish("user.say", {"text": "hi", "source": "voice"}); await settle()
    await bus.publish("assistant.done", {"text": "Good evening, **sir**."}); await settle()
    assert tts.spoken == ["Good evening, sir ."] or tts.spoken[0].startswith("Good evening")
    assert p.state == "speaking" and rec.states()[-1] == "speaking"
    tts.gate.set(); await settle()
    assert p.state == "idle" and rec.states()[-1] == "idle"


@pytest.mark.asyncio
async def test_tts_disabled_and_hebrew_skipped():
    p, rec, tts, _, bus = make(tts=False)
    await bus.publish("user.say", {"text": "x", "source": "voice"}); await settle()
    await bus.publish("assistant.done", {"text": "hello"}); await settle()
    assert tts.spoken == []
    p.cfg.tts = True
    await bus.publish("assistant.done", {"text": "שלום, מה שלומך היום"}); await settle()
    assert tts.spoken == []


@pytest.mark.asyncio
async def test_barge_in_stops_tts_and_listens():
    p, rec, tts, _, bus = make()
    await bus.publish("user.say", {"text": "x", "source": "voice"}); await settle()
    await bus.publish("assistant.done", {"text": "A long answer."}); await settle()
    assert p.state == "speaking"
    await feed(p, [SIL, WAKE])
    assert tts.stopped == 1 and p.state == "listening"
    assert rec.states()[-1] == "listening" and ("wake", {"source": "voice"}) in rec.ev


@pytest.mark.asyncio
async def test_barge_in_can_be_disabled():
    p, rec, tts, _, bus = make(barge_in=False)
    await bus.publish("user.say", {"text": "x", "source": "voice"}); await settle()
    await bus.publish("assistant.done", {"text": "Answer."}); await settle()
    await feed(p, [WAKE])
    assert tts.stopped == 0 and p.state == "speaking"
    tts.gate.set()


@pytest.mark.asyncio
async def test_external_wake_starts_listening_but_own_wake_does_not_loop():
    p, rec, _, _, bus = make()
    await bus.publish("wake", {"source": "gesture"}); await settle()
    assert p.state == "listening"
    p2, rec2, *_ = make()
    await p2.bus.publish("wake", {"source": "voice"}); await settle()
    assert p2.state == "idle"


@pytest.mark.asyncio
async def test_wake_debounce():
    p, rec, *_ = make(no_speech_timeout_ms=400)
    await feed(p, [WAKE] + [SIL] * 6)           # times out within debounce window (1.5 s = 18 frames)
    assert p.state == "idle"
    await feed(p, [WAKE])
    assert p.state == "idle"                    # debounced
    await feed(p, [SIL] * 20 + [WAKE])
    assert p.state == "listening"


@pytest.mark.asyncio
async def test_partial_transcripts():
    p, rec, *_ = make(partials=True, partial_every_ms=400)
    await feed(p, [WAKE] + [SPEECH] * 8)
    await asyncio.sleep(0.05); await settle()
    assert any(t == "transcript" and not d["final"] for t, d in rec.ev)


def test_helpers():
    assert piper_urls("en_GB-alan-medium")[0].endswith("en/en_GB/alan/medium/en_GB-alan-medium.onnx")
    with pytest.raises(ValueError):
        piper_urls("../evil")
    assert "code omitted" in speakable("see ```print(1)``` ok") and "http" not in speakable("go https://x.io/a now")
    assert len(speakable("word. " * 500, 100)) <= 100
    assert mostly_hebrew("שלום עולם") and not mostly_hebrew("hello")
    v = EnergyVAD()
    assert not v.is_speech(np.zeros(FRAME, np.int16)) and v.is_speech(np.full(FRAME, 4000, np.int16))
