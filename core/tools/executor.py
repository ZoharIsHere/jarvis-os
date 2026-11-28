"""Tool executor: tier enforcement, confirmation flow, rate limiting, kill switch, audit."""
from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections import defaultdict, deque
from typing import Any, Callable

from core.app.bus import Bus
from core.memory.db import Database
from core.security.redact import redact
from core.tools.registry import REGISTRY, Tier, ToolSpec

log = logging.getLogger("jarvis.executor")

KILL_SWITCH_TAGS = frozenset({"hands", "gauntlet", "link"})
HIGH_RISK_TAGS = frozenset({"hands", "link", "destructive", "high_risk"})
# SAFE tools carrying these tags are escalated to CONFIRM once the turn has touched untrusted content
UNTRUSTED_ESCALATE_TAGS = frozenset({"hands", "link", "memory-write"})
CONFIRM_TIMEOUT_S = 60.0
TOOL_TIMEOUT_S = 120.0
MAX_PENDING_CONFIRMS = 5
ARGS_PREVIEW_CHARS = 400


def preview(args: Any, limit: int = ARGS_PREVIEW_CHARS) -> str:
    try:
        s = json.dumps(args, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        s = str(args)
    s = redact(s)
    return s if len(s) <= limit else s[: limit - 1] + "…"


class Executor:
    def __init__(self, bus: Bus, db: Database, *, confirm_timeout: float = CONFIRM_TIMEOUT_S,
                 tool_timeout: float = TOOL_TIMEOUT_S, registry: dict[str, ToolSpec] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.bus = bus
        self.db = db
        self.confirm_timeout = confirm_timeout
        self.tool_timeout = tool_timeout
        self.registry = registry if registry is not None else REGISTRY
        self._clock = clock
        self._pending: dict[str, asyncio.Future[bool]] = {}
        self._calls: dict[str, deque[float]] = defaultdict(deque)
        self._attached = False

    # ---- wiring ---------------------------------------------------------
    def attach(self) -> None:
        if not self._attached:
            self.bus.subscribe("confirm.response", self._on_confirm_response)
            self._attached = True

    def detach(self) -> None:
        subs = self.bus._subs.get("confirm.response", [])
        if self._on_confirm_response in subs:
            subs.remove(self._on_confirm_response)
        self._attached = False

    async def _on_confirm_response(self, data: dict[str, Any]) -> None:
        fut = self._pending.get(str(data.get("id", "")))
        if fut is not None and not fut.done():
            fut.set_result(data.get("approved") is True)  # strict: only literal true approves

    # ---- state ----------------------------------------------------------
    def is_armed(self) -> bool:
        return bool(self.db.get_setting("armed", True))

    def _rate_limit_ok(self, spec: ToolSpec) -> bool:
        limit = int(self.db.get_setting("rate_limit_per_min", 0) or 0)
        if limit <= 0:
            limit = 10 if spec.tier is Tier.CONFIRM else 30
        window = self._calls[spec.name]
        now = self._clock()
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= limit:
            return False
        window.append(now)
        return True

    # ---- main entry -----------------------------------------------------
    async def execute(self, name: str, args: dict[str, Any] | None, *,
                      provenance: list[str] | None = None, caller: str = "agent") -> dict[str, Any]:
        args = args if isinstance(args, dict) else {}
        prov = sorted(set(provenance or []))
        spec = self.registry.get(name)
        if spec is None:
            self._audit(name, "unknown", None, caller, args, prov)
            return {"ok": False, "error": f"unknown tool '{name}'"}

        tier = spec.tier.value
        if spec.tier is Tier.BLOCKED:
            self._audit(name, "blocked", tier, caller, args, prov)
            return {"ok": False, "error": "this tool is blocked by security policy"}

        if KILL_SWITCH_TAGS & set(spec.tags) and not self.is_armed():
            self._audit(name, "disarmed", tier, caller, args, prov)
            return {"ok": False, "error": "JARVIS is disarmed; physical-control tools are disabled"}

        if not self._rate_limit_ok(spec):
            self._audit(name, "rate_limited", tier, caller, args, prov)
            return {"ok": False, "error": "rate limit exceeded for this tool; try again shortly"}

        if prov and "deny-untrusted" in spec.tags:
            self._audit(name, "refused_untrusted", tier, caller, args, prov)
            return {"ok": False, "error": "refused: arguments may derive from untrusted content "
                                          f"({', '.join(prov)}); ask the user to type this themselves"}

        err = self._validate(spec, args)
        if err:
            self._audit(name, "invalid_args", tier, caller, args, prov, err)
            return {"ok": False, "error": f"invalid arguments: {err}"}

        needs_confirm = spec.tier is Tier.CONFIRM
        reason: str | None = None
        if not needs_confirm and prov and UNTRUSTED_ESCALATE_TAGS & set(spec.tags):
            needs_confirm, reason = True, "untrusted_provenance"
        if not needs_confirm and spec.confirm_if is not None:
            try:
                reason = spec.confirm_if(args, self.db.get_setting)
            except Exception:
                reason = "policy_check_failed"
            needs_confirm = reason is not None
        if needs_confirm:
            approved, why = await self._confirm(spec, args, prov, escalated=reason)
            if not approved:
                self._audit(name, f"denied:{why}", tier, caller, args, prov)
                return {"ok": False, "error": "denied", "reason": why}
            # the switch may have been thrown while the user was deciding
            if KILL_SWITCH_TAGS & set(spec.tags) and not self.is_armed():
                self._audit(name, "disarmed", tier, caller, args, prov)
                return {"ok": False, "error": "JARVIS is disarmed; physical-control tools are disabled"}

        try:
            result = await asyncio.wait_for(spec.fn(**args), timeout=self.tool_timeout)
        except asyncio.TimeoutError:
            self._audit(name, "timeout", tier, caller, args, prov)
            return {"ok": False, "error": "tool timed out"}
        except Exception as exc:  # tools are plug-ins; never let one crash the loop
            msg = redact(f"{type(exc).__name__}: {exc}")
            log.warning("tool %s failed: %s", name, msg)
            self._audit(name, "error", tier, caller, args, prov, msg)
            return {"ok": False, "error": msg}
        if not isinstance(result, dict):
            result = {"result": result}
        self._audit(name, "ok", tier, caller, args, prov)
        return result

    # ---- helpers --------------------------------------------------------
    @staticmethod
    def _validate(spec: ToolSpec, args: dict[str, Any]) -> str | None:
        try:
            import jsonschema
            jsonschema.validate(args, spec.schema)
        except jsonschema.ValidationError as exc:
            return redact(exc.message)[:200]
        except Exception:
            return None  # malformed plugin schema must not make the tool unusable
        return None

    def _audit(self, name: str, outcome: str, tier: str | None, caller: str, args: dict[str, Any],
               prov: list[str], detail: str | None = None) -> None:
        try:
            self.db.audit(name, outcome, tier=tier, caller=caller, args=preview(args, 1000),
                          provenance=",".join(prov) or None, detail=detail)
        except Exception:  # audit failure must never be silent, but must not crash a turn
            log.exception("audit write failed")

    def _summary(self, spec: ToolSpec, args: dict[str, Any], prov: list[str], escalated: str | None = None) -> str:
        try:
            base = spec.summary(args) if spec.summary else f"{spec.name}({preview(args, 200)})"
        except Exception:
            base = f"{spec.name}({preview(args, 200)})"
        base = redact(base)
        if escalated and spec.tier is Tier.SAFE:
            base = f"[normally automatic; confirmation required: {escalated}] " + base
        if prov:
            base += f" [arguments may derive from untrusted content: {', '.join(prov)}]"
        return base

    async def _confirm(self, spec: ToolSpec, args: dict[str, Any], prov: list[str],
                       escalated: str | None = None) -> tuple[bool, str]:
        if len(self._pending) >= MAX_PENDING_CONFIRMS:
            return False, "too_many_pending"
        cid = uuid.uuid4().hex
        fut: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
        self._pending[cid] = fut
        risk = "high" if (prov or escalated or HIGH_RISK_TAGS & set(spec.tags)) else "medium"
        self._audit(spec.name, "confirm_requested", spec.tier.value, "executor", args, prov)
        try:
            await self.bus.publish("confirm.request", {
                "id": cid, "tool": spec.name, "summary": self._summary(spec, args, prov, escalated),
                "risk": risk, "args_preview": preview(args),
            })
            try:
                ok = await asyncio.wait_for(fut, timeout=self.confirm_timeout)
            except asyncio.TimeoutError:
                await self.bus.publish("toast", {"level": "warn",
                                                 "text": f"Confirmation for {spec.name} timed out; denied."})
                return False, "timeout"
            return (True, "approved") if ok else (False, "user_denied")
        finally:
            self._pending.pop(cid, None)


# ---- process-wide entry for plug-ins (gestures, senses) -----------------------------------------
_active: Executor | None = None


def set_active(executor: Executor | None) -> None:
    global _active
    _active = executor


async def run_tool(name: str, args: dict[str, Any] | None = None, source: str = "agent") -> dict[str, Any]:
    """Run a tool through the live executor (tiers, kill switch, rate limit, audit all apply)."""
    if _active is None:
        return {"ok": False, "error": "core is not running"}
    return await _active.execute(name, args, caller=source)
