import asyncio

import pytest
import yaml

from core.app.bus import Bus
from core.senses import gauntlet as g
from core.senses.gesture_config import ConfigWatcher, KNOWN_GESTURES, parse, DEFAULT_FILE
from core.senses.gesture_engine import GestureEvent
from tests.senses.synth import PALM, make_hand



def test_should_run_requires_armed_and_present():
    assert g.should_run(True, 5)
    assert not g.should_run(False, 5)
    assert not g.should_run(True, 601)
    assert not g.should_run(False, 601)


def test_phone_in_hand_geometry():
    hand = [tuple(p) for p in make_hand(**PALM, cx=0.5, cy=0.5)]
    on_hand = ((0.45, 0.3, 0.6, 0.6), 0.4)
    far = ((0.0, 0.0, 0.05, 0.05), 0.4)
    assert g.phone_in_hand([on_hand], [hand])
    assert not g.phone_in_hand([far], [hand])
    assert not g.phone_in_hand([], [hand])
    big_confident = ((0.1, 0.1, 0.5, 0.9), 0.8)          # held up to the camera, hand occluded
    assert g.phone_in_hand([big_confident], [])
    assert not g.phone_in_hand([((0.1, 0.1, 0.15, 0.2), 0.8)], [])


def test_phone_tracker_fires_after_20s_once_with_repeat_cooldown():
    tr = g.PhoneTracker()
    fires = [t for t in range(0, 60, 2) if tr.update(float(t), True)]
    assert fires == [22]                                   # >20 s of continuous presence, then 120 s quiet
    tr = g.PhoneTracker()
    assert not any(tr.update(float(t), True) for t in range(0, 20, 2))


def test_phone_tracker_resets_after_gap():
    tr = g.PhoneTracker()
    seq = [(t, True) for t in range(0, 16, 2)] + [(t, False) for t in range(16, 30, 2)] + [(t, True) for t in range(30, 44, 2)]
    assert not any(tr.update(float(t), s) for t, s in seq)
    tr = g.PhoneTracker()
    seq = [(t, True) for t in range(0, 16, 2)] + [(16, False), (18, True)] + [(t, True) for t in range(20, 26, 2)]
    assert any(tr.update(float(t), s) for t, s in seq)      # one missed check (<grace) is tolerated


def test_default_yaml_valid_and_complete():
    cfg = parse(yaml.safe_load(DEFAULT_FILE.read_text()))
    assert cfg["errors"] == []
    assert set(cfg["gestures"]) == KNOWN_GESTURES


def test_config_validation_falls_back():
    cfg = parse({"gestures": {"snap": {"action": {"type": "rm -rf"}}, "bogus": {}, "swipe_up": {"enabled": False}},
                 "params": {"mirror": "yes"}})
    assert cfg["gestures"]["snap"]["action"]["type"] == "publish"
    assert cfg["gestures"]["swipe_up"]["enabled"] is False
    assert len(cfg["errors"]) == 3


def test_hot_reload(tmp_path):
    f = tmp_path / "gestures.yaml"
    f.write_text("gestures:\n  fist_hold:\n    enabled: false\n")
    w = ConfigWatcher(f)
    assert w.poll() and "fist_hold" not in w.enabled()
    assert not w.poll()
    import os, time
    f.write_text("gestures:\n  fist_hold:\n    enabled: true\n    cooldown_s: 9\n")
    os.utime(f, (time.time() + 5, time.time() + 5))
    assert w.poll() and "fist_hold" in w.enabled() and w.engine_params()["cooldowns"]["fist_hold"] == 9
    f.write_text(": : bad yaml [")
    os.utime(f, (time.time() + 10, time.time() + 10))
    w.poll()
    assert "fist_hold" in w.enabled()          # last good config kept


@pytest.mark.asyncio
async def test_execute_actions():
    bus = Bus(); seen = []
    async def h(d): seen.append((d["type"], d["data"]))
    bus.subscribe("*", h)
    calls = []
    async def runner(name, args):
        calls.append((name, args))
        return {"title": "Lecture 5 - Linear Algebra"}
    await g.execute_action({"type": "wake"}, GestureEvent("repulsor", 0.9), bus, runner)
    await g.execute_action({"type": "tool", "name": "volume_adjust", "args_from_steps": {"key": "delta", "per_step": 2}},
                           GestureEvent("pinch_volume", 0.9, {"steps": -3}), bus, runner)
    await g.execute_action({"type": "say", "text": "What is this? {window}"}, GestureEvent("point_hold", 0.9), bus, runner)
    await g.execute_action({"type": "publish", "event": "hud.dismiss"}, GestureEvent("snap", 0.9), bus, runner)
    await asyncio.sleep(0.01)
    assert ("wake", {"source": "gesture"}) in seen and ("hud.dismiss", {}) in seen
    assert ("volume_adjust", {"delta": -6}) in calls
    say = [d for t, d in seen if t == "user.say"][0]
    assert say["source"] == "gesture" and "Lecture 5" in say["text"] and "<untrusted" in say["text"]


@pytest.mark.asyncio
async def test_direct_runner_only_runs_safe_tools():
    r = await g.run_tool("type_text", {"text": "hi"})
    assert r["ok"] is False and "SAFE" in r["error"]
    assert (await g.run_tool("nonexistent", {}))["ok"] is False
