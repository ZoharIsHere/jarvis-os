import json

import httpx
import pytest
import respx

from tests.brain.conftest import Recorder, gemini_sse, ollama_reply
from core.brain.router import GEMINI_BASE, GROQ_URL, Router
from core.brain.types import BrainUnavailable
from core.tools.registry import Tier, ToolSpec

pytestmark = pytest.mark.asyncio
OLLAMA = "http://127.0.0.1:11434/api/chat"
GEMINI = f"{GEMINI_BASE}/gemini-3.8-flash:streamGenerateContent"
MSGS = [{"role": "system", "content": "sys"}, {"role": "user", "content": "hello"}]
TOOL = ToolSpec("get_time", Tier.SAFE, "time", {"type": "object", "properties": {}}, False, None)


def make_router(bus, db, **secrets):
    return Router(bus, db, get_secret=lambda n: secrets.get(n))


async def test_no_cloud_key_goes_local(bus, db):
    with respx.mock(assert_all_called=False) as m:
        local = m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("hi there")))
        cloud = m.post(GEMINI).mock(return_value=httpx.Response(200))
        r = await make_router(bus, db).chat(MSGS, [], private=False)
    assert r.text == "hi there" and r.backend == "local" and local.called and not cloud.called


async def test_non_private_prefers_cloud(bus, db):
    deltas = []

    async def on_delta(t):
        deltas.append(t)
    with respx.mock(assert_all_called=False) as m:
        cloud = m.post(GEMINI).mock(return_value=httpx.Response(
            200, content=gemini_sse([{"text": "Good "}], [{"text": "evening."}])))
        local = m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("x")))
        r = await make_router(bus, db, GEMINI_API_KEY="k" * 20).chat(MSGS, [TOOL], private=False, on_delta=on_delta)
    assert r.text == "Good evening." and deltas == ["Good ", "evening."] and r.backend == "cloud"
    assert cloud.called and not local.called
    req = cloud.calls[0].request
    assert req.headers["x-goog-api-key"] == "k" * 20 and "k" * 20 not in str(req.url)  # key never in URL
    assert json.loads(req.content)["tools"][0]["functionDeclarations"][0]["name"] == "get_time"


async def test_private_turn_never_reaches_cloud(bus, db):
    with respx.mock(assert_all_called=False) as m:
        cloud = m.post(GEMINI).mock(return_value=httpx.Response(200, content=gemini_sse([{"text": "LEAK"}])))
        groq = m.post(GROQ_URL).mock(return_value=httpx.Response(200))
        local = m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("local answer")))
        r = await make_router(bus, db, GEMINI_API_KEY="k" * 20, GROQ_API_KEY="g" * 20).chat(
            MSGS, [], private=True)
    assert r.text == "local answer" and local.called and not cloud.called and not groq.called


async def test_private_turn_with_local_down_fails_closed(bus, db):
    with respx.mock(assert_all_called=False) as m:
        cloud = m.post(GEMINI).mock(return_value=httpx.Response(200, content=gemini_sse([{"text": "LEAK"}])))
        m.post(OLLAMA).mock(side_effect=httpx.ConnectError("refused"))
        with pytest.raises(BrainUnavailable):
            await make_router(bus, db, GEMINI_API_KEY="k" * 20).chat(MSGS, [], private=True)
    assert not cloud.called


async def test_cloud_failure_falls_back_local_with_single_toast(bus, db):
    import asyncio
    rec = Recorder(bus, "toast")
    clock = {"t": 0.0}
    router = Router(bus, db, get_secret=lambda n: "k" * 20 if n == "GEMINI_API_KEY" else None,
                    clock=lambda: clock["t"])
    with respx.mock(assert_all_called=False) as m:
        m.post(GEMINI).mock(return_value=httpx.Response(429, json={"error": "quota"}))
        m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("fallback")))
        r1 = await router.chat(MSGS, [], private=False)
        clock["t"] = 120.0  # cooldown over: cloud is tried (and fails) again
        r2 = await router.chat(MSGS, [], private=False)
    await asyncio.sleep(0.05)
    assert r1.text == r2.text == "fallback" and r1.backend == "local"
    assert len(rec.events) == 1  # one toast, not one per failure


async def test_cloud_cooldown_skips_cloud_after_failure(bus, db):
    router = make_router(bus, db, GEMINI_API_KEY="k" * 20)
    with respx.mock(assert_all_called=False) as m:
        cloud = m.post(GEMINI).mock(return_value=httpx.Response(500))
        m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("ok")))
        await router.chat(MSGS, [], private=False)
        await router.chat(MSGS, [], private=False)
    assert cloud.call_count == 1


async def test_groq_fallback_when_gemini_fails(bus, db):
    sse = ("data: " + json.dumps({"choices": [{"delta": {"content": "from groq"}}]}) + "\n\n"
           "data: [DONE]\n\n").encode()
    with respx.mock(assert_all_called=False) as m:
        m.post(GEMINI).mock(return_value=httpx.Response(503))
        groq = m.post(GROQ_URL).mock(return_value=httpx.Response(200, content=sse))
        r = await make_router(bus, db, GEMINI_API_KEY="k" * 20, GROQ_API_KEY="g" * 20).chat(MSGS, [], private=False)
    assert r.text == "from groq" and groq.called
    assert groq.calls[0].request.headers["authorization"] == "Bearer " + "g" * 20


async def test_gemini_function_call_parsed(bus, db):
    with respx.mock(assert_all_called=False) as m:
        m.post(GEMINI).mock(return_value=httpx.Response(200, content=gemini_sse(
            [{"functionCall": {"name": "get_time", "args": {}}}])))
        r = await make_router(bus, db, GEMINI_API_KEY="k" * 20).chat(MSGS, [TOOL], private=False)
    assert [c.name for c in r.tool_calls] == ["get_time"]


async def test_ollama_tool_calls_and_think_stripping(bus, db):
    body = (json.dumps({"message": {"content": "<think>secret reasoning</think>Answer"}, "done": False}) + "\n" +
            json.dumps({"message": {"content": "", "tool_calls": [{"function": {"name": "recall", "arguments": {"query": "x"}}}]},
                        "done": True}) + "\n").encode()
    with respx.mock() as m:
        m.post(OLLAMA).mock(return_value=httpx.Response(200, content=body))
        r = await make_router(bus, db).chat(MSGS, [], private=False)
    assert r.text == "Answer" and r.tool_calls[0].name == "recall" and r.tool_calls[0].args == {"query": "x"}


async def test_non_loopback_ollama_url_is_ignored(bus, db):
    db.set_setting("ollama_url", "http://evil.example.com:11434")
    with respx.mock(assert_all_called=False) as m:
        evil = m.post("http://evil.example.com:11434/api/chat").mock(return_value=httpx.Response(200))
        local = m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("safe")))
        r = await make_router(bus, db).chat(MSGS, [], private=True)
    assert r.text == "safe" and local.called and not evil.called


async def test_router_mode_local_forces_local(bus, db):
    db.set_setting("router_mode", "local")
    with respx.mock(assert_all_called=False) as m:
        cloud = m.post(GEMINI).mock(return_value=httpx.Response(200))
        m.post(OLLAMA).mock(return_value=httpx.Response(200, content=ollama_reply("l")))
        await make_router(bus, db, GEMINI_API_KEY="k" * 20).chat(MSGS, [], private=False)
    assert not cloud.called


async def test_gemini_falls_back_when_model_is_gone(bus, db):
    old = f"{GEMINI_BASE}/gemini-2.5-flash:streamGenerateContent"
    with respx.mock(assert_all_called=False) as m:
        m.post(GEMINI).mock(return_value=httpx.Response(404))
        fb = m.post(old).mock(return_value=httpx.Response(200, content=gemini_sse([{"text": "from 2.5"}])))
        r = await make_router(bus, db, GEMINI_API_KEY="k" * 20).chat(MSGS, [], private=False)
    assert r.text == "from 2.5" and fb.called
