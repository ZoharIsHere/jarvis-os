import base64
import pytest
from core.link import crypto


def mk(clock=lambda: 1000.0):
    k = crypto.generate_key()
    return k, crypto.Codec(k, clock), crypto.Codec(k, clock)


def test_roundtrip():
    k, a, b = mk()
    m = b.open(a.seal("say", {"text": "שלום"}))
    assert m.type == "say" and m.data == {"text": "שלום"}


def test_channel_and_key_b64():
    k = crypto.generate_key()
    assert len(crypto.channel_name(k)) == 32
    assert crypto.key_from_b64url(crypto.key_to_b64url(k)) == k


def test_tamper_rejected():
    k, a, b = mk()
    env = a.seal("say", {"text": "x"})
    raw = bytearray(base64.b64decode(env["c"]))
    raw[-1] ^= 1
    env["c"] = base64.b64encode(bytes(raw)).decode()
    with pytest.raises(crypto.EnvelopeError):
        b.open(env)


def test_wrong_key_rejected():
    _, a, _ = mk()
    other = crypto.Codec(crypto.generate_key(), lambda: 1000.0)
    with pytest.raises(crypto.EnvelopeError):
        other.open(a.seal("say", {}))


def test_replay_rejected():
    _, a, b = mk()
    env = a.seal("say", {})
    b.open(env)
    with pytest.raises(crypto.EnvelopeError, match="replay"):
        b.open(env)


def test_own_message_not_accepted_back():
    _, a, _ = mk()
    with pytest.raises(crypto.EnvelopeError):
        a.open(a.seal("say", {}))


def test_stale_and_future_rejected():
    t = {"now": 1000.0}
    k = crypto.generate_key()
    a, b = crypto.Codec(k, lambda: t["now"]), crypto.Codec(k, lambda: t["now"])
    env = a.seal("say", {})
    t["now"] += 121
    with pytest.raises(crypto.EnvelopeError, match="stale"):
        b.open(env)
    t["now"] = 1000.0
    with pytest.raises(crypto.EnvelopeError, match="stale"):
        b.open(a.seal("say", {}, ts=1500))


def test_garbage():
    _, _, b = mk()
    for env in ({}, {"n": "!!", "c": "x"}, {"n": "AAAA", "c": "AAAA"}):
        with pytest.raises(crypto.EnvelopeError):
            b.open(env)
