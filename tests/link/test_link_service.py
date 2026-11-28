import asyncio
import pytest
from core.app.bus import bus
from core.link import crypto, pairing, service
from core.tools.registry import REGISTRY, Tier


class FakeTransport:
    connected = type("E", (), {"is_set": lambda s: True})()

    def __init__(self):
        self.sent = []

    async def send(self, env):
        self.sent.append(env)
        return True


@pytest.mark.asyncio
async def test_phone_say_to_bus_and_reply():
    svc = service.LinkService()
    key = crypto.generate_key()
    svc.codec, svc.transport = crypto.Codec(key), FakeTransport()
    phone = crypto.Codec(key)
    seen = []

    async def h(d):
        seen.append(d)

    bus.subscribe("user.say", h)
    await svc._on_envelope(phone.seal("user.say", {"text": "hello"}))
    await asyncio.sleep(0.01)
    assert seen[-1] == {"text": "hello", "source": "phone"}
    await svc._on_assistant_done({"text": "Good day, sir."})
    reply = phone.open(svc.transport.sent[-1])
    assert reply.type == "say" and reply.data["text"] == "Good day, sir."
    await svc._on_assistant_done({"text": "keyboard turn"})
    assert len(svc.transport.sent) == 1


def test_tools_registered():
    for n, tier in [("phone_set_alarm", Tier.SAFE), ("phone_cancel_alarm", Tier.SAFE), ("phone_wake_now", Tier.SAFE),
                    ("phone_notify", Tier.SAFE), ("phone_focus_nudge", Tier.SAFE), ("phone_call", Tier.CONFIRM),
                    ("phone_status", Tier.SAFE)]:
        assert REGISTRY[n].tier == tier and "link" in REGISTRY[n].tags
    assert "+972" in REGISTRY["phone_call"].summary({"number": "+972501234567", "name": "Dad", "reason": "x"})


def test_pair_uri():
    k = pairing.get_pair_key(create=True)
    assert pairing.get_pair_key() == k
    uri = pairing.build_uri(k, "https://a.supabase.co", "anon")
    assert uri.startswith("jarvis://pair?k=") and "u=https%3A%2F%2Fa.supabase.co" in uri and "a=anon" in uri
