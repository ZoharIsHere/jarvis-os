"""Hybrid router: local Ollama, cloud Gemini (Groq fallback), with a hard privacy gate."""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from typing import Any, AsyncIterator, Callable
from urllib.parse import urlparse

import httpx

from core.app.bus import Bus
from core.brain.types import BrainUnavailable, DeltaFn, LLMResponse, Message, ToolCall
from core.memory.db import Database
from core.security import secrets as secret_store
from core.security.redact import redact
from core.tools.registry import ToolSpec

log = logging.getLogger("jarvis.router")

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"
GEMINI_FALLBACK_MODEL = "gemini-2.5-flash"  # used once when the configured model answers 404 (renamed / retired)
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}
CLOUD_COOLDOWN_S = 60.0
_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL)


# ---------------------------------------------------------------- tool schema helpers
_GEMINI_SCHEMA_KEYS = {"type", "description", "properties", "required", "items", "enum", "format",
                       "nullable", "minimum", "maximum", "minItems", "maxItems"}


def gemini_schema(schema: Any) -> Any:
    """Reduce JSON Schema to the OpenAPI subset Gemini accepts."""
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for k, v in schema.items():
        if k not in _GEMINI_SCHEMA_KEYS:
            continue
        if k == "properties" and isinstance(v, dict):
            out[k] = {pk: gemini_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out[k] = gemini_schema(v)
        elif k == "type" and isinstance(v, list):
            non_null = [t for t in v if t != "null"]
            out[k] = non_null[0] if non_null else "string"
            if "null" in v:
                out["nullable"] = True
        else:
            out[k] = v
    if out.get("type") == "object" and not out.get("properties"):
        out["properties"] = {}
    return out


def tool_decls_openai(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    return [{"type": "function",
             "function": {"name": t.name, "description": t.description, "parameters": t.schema}}
            for t in tools]


def tool_decls_gemini(tools: list[ToolSpec]) -> list[dict[str, Any]]:
    decls = []
    for t in tools:
        d: dict[str, Any] = {"name": t.name, "description": t.description[:1000]}
        params = gemini_schema(t.schema)
        if params and params.get("properties"):
            d["parameters"] = params
        decls.append(d)
    return [{"functionDeclarations": decls}] if decls else []


# ---------------------------------------------------------------- message converters
def _args_obj(v: Any) -> dict[str, Any]:
    if isinstance(v, dict):
        return v
    if isinstance(v, str):
        try:
            o = json.loads(v)
            return o if isinstance(o, dict) else {}
        except ValueError:
            return {}
    return {}


def to_ollama(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        if role == "assistant" and m.get("tool_calls"):
            out.append({"role": "assistant", "content": m.get("content", ""),
                        "tool_calls": [{"function": {"name": c.name, "arguments": c.args}}
                                       for c in m["tool_calls"]]})
        elif role == "tool":
            out.append({"role": "tool", "content": m["content"], "tool_name": m.get("name", "")})
        else:
            out.append({"role": role, "content": m.get("content", "")})
    return out


def to_openai(messages: list[Message]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for m in messages:
        role = m["role"]
        if role == "assistant" and m.get("tool_calls"):
            out.append({"role": "assistant", "content": m.get("content") or None,
                        "tool_calls": [{"id": c.id, "type": "function",
                                        "function": {"name": c.name, "arguments": json.dumps(c.args)}}
                                       for c in m["tool_calls"]]})
        elif role == "tool":
            out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""), "content": m["content"]})
        else:
            out.append({"role": role, "content": m.get("content", "")})
    return out


def to_gemini(messages: list[Message]) -> tuple[str, list[dict[str, Any]]]:
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    contents: list[dict[str, Any]] = []

    def push(role: str, parts: list[dict[str, Any]]) -> None:
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)
        else:
            contents.append({"role": role, "parts": parts})

    for m in messages:
        r = m["role"]
        if r == "system":
            continue
        if r == "user":
            push("user", [{"text": m["content"]}])
        elif r == "assistant":
            parts: list[dict[str, Any]] = []
            if m.get("content"):
                parts.append({"text": m["content"]})
            for c in m.get("tool_calls") or []:
                parts.append({"functionCall": {"name": c.name, "args": c.args}})
            if parts:
                push("model", parts)
        elif r == "tool":
            push("user", [{"functionResponse": {"name": m.get("name", ""),
                                                "response": {"result": m["content"]}}}])
    return system, contents


# ---------------------------------------------------------------- streaming helpers
class ThinkStripper:
    """Drops <think>…</think> spans from a token stream."""

    def __init__(self) -> None:
        self._buf = ""
        self._in = False

    def feed(self, chunk: str) -> str:
        self._buf += chunk
        out = ""
        while True:
            if self._in:
                end = self._buf.find("</think>")
                if end < 0:
                    self._buf = self._buf[-8:]
                    return out
                self._buf = self._buf[end + 8:]
                self._in = False
            else:
                start = self._buf.find("<think>")
                if start >= 0:
                    out += self._buf[:start]
                    self._buf = self._buf[start + 7:]
                    self._in = True
                    continue
                keep = 0
                for n in range(min(6, len(self._buf)), 0, -1):  # hold back a partial "<think"
                    if "<think>".startswith(self._buf[-n:]):
                        keep = n
                        break
                out += self._buf[: len(self._buf) - keep]
                self._buf = self._buf[len(self._buf) - keep:]
                return out

    def flush(self) -> str:
        out = "" if self._in else self._buf
        self._buf = ""
        return out


async def _sse_json(resp: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    async for line in resp.aiter_lines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if not payload or payload == "[DONE]":
            continue
        try:
            yield json.loads(payload)
        except ValueError:
            continue


class _ModelGone(Exception):
    """Gemini answered 404 for the model name."""


class CloudError(RuntimeError):
    pass


class Router:
    def __init__(self, bus: Bus, db: Database, *, http: httpx.AsyncClient | None = None,
                 get_secret: Callable[[str], str | None] = secret_store.get_secret,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.bus = bus
        self.db = db
        self._http = http
        self._get_secret = get_secret
        self._clock = clock
        self._cloud_down_until = 0.0
        self._toasted: set[str] = set()
        self.last_backend = ""

    # ---- plumbing -------------------------------------------------------
    @property
    def http(self) -> httpx.AsyncClient:
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=5.0))
        return self._http

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    async def _toast_once(self, key: str, text: str) -> None:
        if key not in self._toasted:
            self._toasted.add(key)
            await self.bus.publish("toast", {"level": "warn", "text": text})

    def _ollama_url(self) -> str:
        url = str(self.db.get_setting("ollama_url", "http://127.0.0.1:11434"))
        host = (urlparse(url).hostname or "").lower()
        if host not in LOOPBACK_HOSTS:  # private data must never leave the machine via this path
            log.warning("ignoring non-loopback ollama_url")
            return "http://127.0.0.1:11434"
        return url.rstrip("/")

    def cloud_available(self) -> bool:
        mode = self.db.get_setting("router_mode", "auto")
        if mode == "local":
            return False
        if self._clock() < self._cloud_down_until:
            return False
        return bool(self._get_secret("GEMINI_API_KEY") or self._get_secret("GROQ_API_KEY"))

    def plan(self, private: bool) -> list[str]:
        """Ordered backends to try. Private turns can only ever use 'local'."""
        if private:
            return ["local"]
        mode = self.db.get_setting("router_mode", "auto")
        cloud = ["cloud"] if self.cloud_available() else []
        if mode == "local":
            return ["local"]
        return cloud + ["local"]

    # ---- public entry ---------------------------------------------------
    async def chat(self, messages: list[Message], tools: list[ToolSpec], *, private: bool,
                   on_delta: DeltaFn | None = None) -> LLMResponse:
        last_err: Exception | None = None
        order = self.plan(private)
        for i, backend in enumerate(order):
            try:
                if backend == "local":
                    resp = await self._ollama(messages, tools, on_delta)
                    self._toasted.discard("local")
                else:
                    resp = await self._cloud(messages, tools, on_delta)
                self.last_backend = resp.backend
                return resp
            except _Partial as exc:  # output already streamed to the user; do not restart elsewhere
                return exc.response
            except (httpx.HTTPError, CloudError, OSError, ValueError) as exc:
                last_err = exc
                log.warning("backend %s failed: %s", backend, redact(exc))
                if backend == "cloud":
                    self._cloud_down_until = self._clock() + CLOUD_COOLDOWN_S
                    if i + 1 < len(order):
                        await self._toast_once("cloud", "Cloud reasoning unavailable; continuing locally.")
                else:
                    await self._toast_once("local", "Local model unavailable (is Ollama running?).")
        if private:
            raise BrainUnavailable("The local model is unavailable, and this request involves private "
                                   "data that is never sent to the cloud. Start Ollama (ollama serve) "
                                   "and try again.") from last_err
        model = self.db.get_setting("local_model", "qwen3:4b")
        raise BrainUnavailable(
            "No brain is configured, sir. Install Ollama and run `ollama pull " + str(model) + "`, "
            "or paste a free Gemini API key in Settings > Connections (aistudio.google.com/apikey)."
        ) from last_err

    # ---- local ----------------------------------------------------------
    async def _ollama(self, messages: list[Message], tools: list[ToolSpec],
                      on_delta: DeltaFn | None) -> LLMResponse:
        payload: dict[str, Any] = {"model": self.db.get_setting("local_model", "qwen3:4b"),
                                   "messages": to_ollama(messages), "stream": True, "think": False}
        if tools:
            payload["tools"] = tool_decls_openai(tools)
        text, calls = "", []
        strip = ThinkStripper()
        started = False
        try:
            async with self.http.stream("POST", self._ollama_url() + "/api/chat", json=payload) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise CloudError(f"ollama HTTP {resp.status_code}")
                async for line in resp.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    msg = obj.get("message") or {}
                    chunk = strip.feed(msg.get("content") or "")
                    if chunk:
                        started = True
                        text += chunk
                        if on_delta:
                            await on_delta(chunk)
                    for tc in msg.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        calls.append(ToolCall(fn.get("name", ""), _args_obj(fn.get("arguments")),
                                              uuid.uuid4().hex[:12]))
                    if obj.get("done"):
                        break
        except (httpx.HTTPError, OSError) as exc:
            if started:
                raise _Partial(LLMResponse(text=text, tool_calls=calls, backend="local")) from exc
            raise
        tail = strip.flush()
        if tail:
            text += tail
            if on_delta:
                await on_delta(tail)
        return LLMResponse(text=_THINK_RE.sub("", text), tool_calls=calls, backend="local")

    # ---- cloud ----------------------------------------------------------
    async def _cloud(self, messages: list[Message], tools: list[ToolSpec],
                     on_delta: DeltaFn | None) -> LLMResponse:
        errors: list[str] = []
        if self._get_secret("GEMINI_API_KEY"):
            try:
                return await self._gemini(messages, tools, on_delta)
            except _Partial:
                raise
            except (httpx.HTTPError, CloudError, ValueError) as exc:
                errors.append(f"gemini: {redact(exc)}")
        if self._get_secret("GROQ_API_KEY"):
            try:
                return await self._groq(messages, tools, on_delta)
            except _Partial:
                raise
            except (httpx.HTTPError, CloudError, ValueError) as exc:
                errors.append(f"groq: {redact(exc)}")
        raise CloudError("; ".join(errors) or "no cloud key configured")

    async def _gemini(self, messages: list[Message], tools: list[ToolSpec],
                      on_delta: DeltaFn | None) -> LLMResponse:
        key = self._get_secret("GEMINI_API_KEY") or ""
        model = self.db.get_setting("cloud_model", "gemini-3.8-flash")
        try:
            return await self._gemini_once(model, messages, tools, on_delta, key)
        except _ModelGone:
            if model == GEMINI_FALLBACK_MODEL:
                raise CloudError("gemini HTTP 404") from None
            log.warning("gemini model %s not found; falling back to %s", model, GEMINI_FALLBACK_MODEL)
            return await self._gemini_once(GEMINI_FALLBACK_MODEL, messages, tools, on_delta, key)

    async def _gemini_once(self, model: str, messages: list[Message], tools: list[ToolSpec],
                           on_delta: DeltaFn | None, key: str) -> LLMResponse:
        system, contents = to_gemini(messages)
        body: dict[str, Any] = {"contents": contents,
                                "generationConfig": {"temperature": 0.4}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        decls = tool_decls_gemini(tools)
        if decls:
            body["tools"] = decls
        url = f"{GEMINI_BASE}/{model}:streamGenerateContent?alt=sse"
        text, calls = "", []
        started = False
        try:
            async with self.http.stream("POST", url, json=body, headers={"x-goog-api-key": key}) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    if resp.status_code == 404:
                        raise _ModelGone()
                    raise CloudError(f"gemini HTTP {resp.status_code}")
                async for obj in _sse_json(resp):
                    for cand in obj.get("candidates") or []:
                        for part in (cand.get("content") or {}).get("parts") or []:
                            if part.get("thought"):
                                continue
                            if "text" in part and part["text"]:
                                started = True
                                text += part["text"]
                                if on_delta:
                                    await on_delta(part["text"])
                            fc = part.get("functionCall")
                            if fc:
                                calls.append(ToolCall(fc.get("name", ""), _args_obj(fc.get("args")),
                                                      uuid.uuid4().hex[:12]))
        except (httpx.HTTPError, OSError) as exc:
            if started:
                raise _Partial(LLMResponse(text=text, tool_calls=calls, backend="cloud")) from exc
            raise
        return LLMResponse(text=text, tool_calls=calls, backend="cloud")

    async def _groq(self, messages: list[Message], tools: list[ToolSpec],
                    on_delta: DeltaFn | None) -> LLMResponse:
        key = self._get_secret("GROQ_API_KEY") or ""
        body: dict[str, Any] = {"model": self.db.get_setting("groq_model", "llama-3.3-70b-versatile"),
                                "messages": to_openai(messages), "stream": True, "temperature": 0.4}
        if tools:
            body["tools"] = tool_decls_openai(tools)
        text = ""
        partial: dict[int, dict[str, str]] = {}
        started = False
        try:
            async with self.http.stream("POST", GROQ_URL, json=body,
                                        headers={"Authorization": f"Bearer {key}"}) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise CloudError(f"groq HTTP {resp.status_code}")
                async for obj in _sse_json(resp):
                    for choice in obj.get("choices") or []:
                        delta = choice.get("delta") or {}
                        if delta.get("content"):
                            started = True
                            text += delta["content"]
                            if on_delta:
                                await on_delta(delta["content"])
                        for tc in delta.get("tool_calls") or []:
                            slot = partial.setdefault(int(tc.get("index", 0)),
                                                      {"id": "", "name": "", "args": ""})
                            if tc.get("id"):
                                slot["id"] = tc["id"]
                            fn = tc.get("function") or {}
                            slot["name"] += fn.get("name") or ""
                            slot["args"] += fn.get("arguments") or ""
        except (httpx.HTTPError, OSError) as exc:
            if started:
                raise _Partial(LLMResponse(text=text, backend="groq")) from exc
            raise
        calls = [ToolCall(s["name"], _args_obj(s["args"]), s["id"] or uuid.uuid4().hex[:12])
                 for _, s in sorted(partial.items()) if s["name"]]
        return LLMResponse(text=text, tool_calls=calls, backend="cloud")


class _Partial(Exception):
    def __init__(self, response: LLMResponse) -> None:
        super().__init__("stream interrupted after output began")
        self.response = response
