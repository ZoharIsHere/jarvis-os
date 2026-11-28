import numpy as np
import pytest

from core.senses.gesture_engine import (FIST as P_FIST, OPEN_PALM, PINCH as P_PINCH, POINT as P_POINT, TWO_FINGER,
                                        GestureEngine, classify_pose)
from tests.senses.synth import FIST, PALM, PINCH, POINT, SNAP, TWO, hold, make_hand, run


def names(ev):
    return [e.name for _, e in ev]


@pytest.mark.parametrize("kind,expected", [(PALM, OPEN_PALM), (FIST, P_FIST), (POINT, P_POINT), (TWO, TWO_FINGER),
                                           (PINCH, P_PINCH)])
@pytest.mark.parametrize("rot", [0.0, 0.5, -0.6, 1.2])
def test_pose_classification_rotation_invariant(kind, expected, rot):
    pose, _ = classify_pose(make_hand(**kind, rot=rot))
    assert pose == expected


@pytest.mark.parametrize("scale", [0.12, 0.25, 0.4])
def test_pose_scale_invariant(scale):
    assert classify_pose(make_hand(**PALM, scale=scale))[0] == OPEN_PALM
    assert classify_pose(make_hand(**FIST, scale=scale))[0] == P_FIST


def test_repulsor_wake():
    ev = run(GestureEngine(), hold(PALM, 0.9) + hold(FIST, 0.5))
    assert names(ev) == ["repulsor"]
    assert ev[0][1].confidence >= 0.7


def test_repulsor_too_short_palm_does_not_wake():
    ev = run(GestureEngine(), hold(PALM, 0.3) + hold(FIST, 0.5))
    assert "repulsor" not in names(ev)


def test_repulsor_late_close_does_not_wake():
    ev = run(GestureEngine(), hold(PALM, 0.9) + [None] * 30 + hold(FIST, 0.5))
    assert "repulsor" not in names(ev)


def test_repulsor_followed_by_fist_does_not_also_pause():
    ev = run(GestureEngine(), hold(PALM, 0.9) + hold(FIST, 2.5))
    assert names(ev) == ["repulsor"]


def test_repulsor_cooldown():
    seq = hold(PALM, 0.9) + hold(FIST, 0.4) + hold(PALM, 0.9) + hold(FIST, 0.4)
    assert names(run(GestureEngine(), seq)).count("repulsor") == 1


def test_repulsor_fires_again_after_cooldown():
    seq = hold(PALM, 0.9) + hold(FIST, 0.4) + [None] * 60 + hold(PALM, 0.9) + hold(FIST, 0.4)
    assert names(run(GestureEngine(), seq)).count("repulsor") == 2


def test_fist_hold_once_then_cooldown():
    ev = run(GestureEngine(), hold(POINT, 0.4) + hold(FIST, 3.0))
    assert names(ev) == ["fist_hold"]


def test_short_fist_negative():
    assert "fist_hold" not in names(run(GestureEngine(), hold(POINT, 0.4) + hold(FIST, 0.6) + hold(PALM, 0.4)))


def test_point_hold():
    ev = run(GestureEngine(), hold(PALM, 0.3) + hold(POINT, 1.6))
    assert names(ev) == ["point_hold"]


def test_point_moving_does_not_fire():
    frames = [make_hand(**POINT, cx=0.2 + 0.04 * i) for i in range(30)]
    assert names(run(GestureEngine(), frames)) == []


def test_open_palm_alone_is_negative():
    assert names(run(GestureEngine(), hold(PALM, 3.0))) == []


def test_jittery_dropouts_tolerated():
    frames = hold(PALM, 0.9)
    frames[3] = None
    frames[6] = make_hand(**FIST)
    ev = run(GestureEngine(), frames + hold(FIST, 0.5))
    assert names(ev) == ["repulsor"]


@pytest.mark.parametrize("dx,expected", [(0.3, "swipe_right"), (-0.3, "swipe_left")])
def test_swipe_horizontal(dx, expected):
    frames = hold(TWO, 0.3, cx=0.5 - dx / 2)
    frames += [make_hand(**TWO, cx=0.5 - dx / 2 + dx * i / 6) for i in range(1, 7)]
    frames += hold(TWO, 0.2, cx=0.5 + dx / 2)
    # mirror=True: camera-left motion means user's right. Synth x is image x, so invert expectation.
    flip = {"swipe_right": "swipe_left", "swipe_left": "swipe_right"}[expected]
    assert names(run(GestureEngine(), frames)) == [flip]


def test_swipe_mirror_off():
    dx = 0.3
    frames = hold(TWO, 0.3, cx=0.5 - dx / 2) + [make_hand(**TWO, cx=0.5 - dx / 2 + dx * i / 6) for i in range(1, 7)]
    assert names(run(GestureEngine({"mirror": False}), frames)) == ["swipe_right"]


def test_swipe_up():
    frames = hold(TWO, 0.3, cy=0.8) + [make_hand(**TWO, cy=0.8 - 0.4 * i / 6) for i in range(1, 7)]
    assert names(run(GestureEngine(), frames)) == ["swipe_up"]


def test_swipe_down_ignored_and_slow_drift_ignored():
    down = hold(TWO, 0.3, cy=0.3) + [make_hand(**TWO, cy=0.3 + 0.4 * i / 6) for i in range(1, 7)]
    assert names(run(GestureEngine(), down)) == []
    slow = [make_hand(**TWO, cx=0.3 + 0.006 * i) for i in range(60)]
    assert names(run(GestureEngine(), slow)) == []


def test_swipe_cooldown():
    one = [make_hand(**TWO, cx=0.35 + 0.3 * i / 6) for i in range(7)]
    ev = run(GestureEngine({"mirror": False}), hold(TWO, 0.3, cx=0.35) + one + one)
    assert names(ev).count("swipe_right") == 1


def test_diagonal_swipe_rejected():
    frames = hold(TWO, 0.3, cx=0.3, cy=0.7) + [make_hand(**TWO, cx=0.3 + 0.3 * i / 6, cy=0.7 - 0.3 * i / 6)
                                              for i in range(1, 7)]
    assert names(run(GestureEngine(), frames)) == []


def test_pinch_volume_up_down():
    frames = hold(PINCH, 0.5, cy=0.7) + [make_hand(**PINCH, cy=0.7 - 0.25 * i / 10) for i in range(1, 11)]
    ev = run(GestureEngine(), frames)
    vol = [e for _, e in ev if e.name == "pinch_volume"]
    assert vol and sum(e.data["steps"] for e in vol) >= 6
    assert all(e.data["steps"] > 0 for e in vol)
    down = hold(PINCH, 0.5, cy=0.3) + [make_hand(**PINCH, cy=0.3 + 0.25 * i / 10) for i in range(1, 11)]
    vol = [e for _, e in run(GestureEngine(), down) if e.name == "pinch_volume"]
    assert vol and all(e.data["steps"] < 0 for e in vol)


def test_pinch_seek_horizontal_locks_axis():
    frames = hold(PINCH, 0.5, cx=0.3) + [make_hand(**PINCH, cx=0.3 + 0.3 * i / 10, cy=0.6 + 0.004 * i)
                                         for i in range(1, 11)]
    ev = [e for _, e in run(GestureEngine({"mirror": False}), frames)]
    assert names([(0, e) for e in ev]) and all(e.name == "pinch_seek" for e in ev)
    assert all(e.data["steps"] > 0 for e in ev)


def test_pinch_still_is_silent():
    assert names(run(GestureEngine(), hold(PINCH, 2.0))) == []


OPEN_THUMB_FIST = dict(fingers=(0, 0, 0, 0), thumb=1)


def test_snap():
    frames = hold(OPEN_THUMB_FIST, 0.5) + [make_hand(**SNAP)] * 2 + hold(OPEN_THUMB_FIST, 0.4)
    assert names(run(GestureEngine(), frames)) == ["snap"]


def test_snap_cooldown_and_negatives():
    s = [make_hand(**SNAP)] * 2 + hold(OPEN_THUMB_FIST, 0.4)
    assert names(run(GestureEngine(), hold(OPEN_THUMB_FIST, 0.3) + s + s)).count("snap") == 1
    # plain fist open/close must never read as a snap
    assert "snap" not in names(run(GestureEngine(), hold(FIST, 0.5) + hold(PALM, 0.5) + hold(FIST, 0.5)))
    assert "snap" not in names(run(GestureEngine(), hold(PALM, 1.0) + hold(PINCH, 0.5)))


def test_disabled_gesture_suppressed():
    e = GestureEngine()
    e.configure({}, enabled={"snap"})
    assert names(run(e, hold(PALM, 0.9) + hold(FIST, 0.5))) == []


def test_no_hand_no_events():
    assert run(GestureEngine(), [None] * 60) == []
