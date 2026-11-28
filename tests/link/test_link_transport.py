import asyncio
import json
import pytest
from core.link import transport as T


def test_url():
    assert T.ws_url("https://abc.supabase.co/", "KEY") == "wss://abc.supabase.co/realtime/v1/websocket?apikey=KEY&vsn=1.0.0"


def test_framing():
    j = T.build_join("ch", "1")
    assert j["topic"] == "realtime:ch" and j["event"] == "phx_join"
    assert j["payload"]["config"]["broadcast"]["self"] is False
    assert T.build_heartbeat("2") == {"topic": "phoenix", "event": "heartbeat", "payload": {}, "ref": "2"}
    b = T.build_broadcast("ch", "to_phone", {"n": "a", "c": "b"}, "3")
    assert b["event"] == "broadcast" and b["payload"] == {"type": "broadcast", "event": "to_phone", "payload": {"n": "a", "c": "b"}}


def test_parse_incoming():
    frame = json.dumps(T.build_broadcast("ch", "to_pc", {"n": "a", "c": "b"}, "9"))
    assert T.parse_incoming(frame, "ch") == ("to_pc", {"n": "a", "c": "b"})
    assert T.parse_incoming(frame, "other") is None
    assert T.parse_incoming("not json", "ch") is None
    assert T.parse_incoming(json.dumps({"topic": "realtime:ch", "event": "phx_reply", "payload": {}}), "ch") is None


class FakeWS:
    def __init__(self, incoming):
        self.sent, self._in = [], list(incoming)

    async def send(self, s):
        self.sent.append(json.loads(s))

    def __aiter__(self):
        return self

    async def __anext__(self):
        if self._in:
            return self._in.pop(0)
        await asyncio.sleep(3600)


class FakeConn:
    def __init__(self, ws):
        self.ws = ws

    def __call__(self, *a, **k):
        return self

    async def __aenter__(self):
        return self.ws

    async def __aexit__(self, *a):
        return False


@pytest.mark.asyncio
async def test_run_join_receive_send_heartbeat():
    got = []

    async def on_env(e):
        got.append(e)

    ws = FakeWS([json.dumps(T.build_broadcast("ch", "to_pc", {"n": "1", "c": "2"}, "1")),
                 json.dumps(T.build_broadcast("ch", "to_phone", {"n": "x", "c": "y"}, "2"))])
    t = T.Transport("https://x.supabase.co", "k", "ch", on_env, connect=FakeConn(ws), heartbeat_s=0.05)
    await t.start()
    await asyncio.wait_for(t.connected.wait(), 2)
    await asyncio.sleep(0.2)
    assert got == [{"n": "1", "c": "2"}]
    assert ws.sent[0]["event"] == "phx_join"
    assert any(f["event"] == "heartbeat" for f in ws.sent)
    assert await t.send({"n": "q", "c": "r"})
    assert ws.sent[-1]["payload"]["event"] == "to_phone"
    await t.stop()


def test_backoff_grows_and_caps():
    g = T.backoff_delays(1, 8)
    d = [next(g) for _ in range(8)]
    assert d[0] < 2 and max(d) <= 8 * 1.25
