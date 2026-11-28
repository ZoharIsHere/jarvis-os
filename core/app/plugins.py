"""Plug-in auto-discovery. One broken plug-in never takes down the core."""
from __future__ import annotations

import asyncio
import importlib
import inspect
import logging
import pkgutil
import sys
from dataclasses import dataclass, field
from types import ModuleType
from typing import Any

from core.connectors.base import CONNECTORS, SecretSpec
from core.security.redact import redact
from core.tools.registry import REGISTRY

log = logging.getLogger("jarvis.plugins")

PACKAGES = ("core.connectors", "core.hands", "core.senses", "core.link", "core.tools")
LIFECYCLE_PACKAGES = ("core.senses", "core.link")
START_TIMEOUT_S = 30.0


@dataclass
class PluginReport:
    loaded: list[str] = field(default_factory=list)
    errors: list[dict[str, str]] = field(default_factory=list)
    modules: dict[str, ModuleType] = field(default_factory=dict)
    started: list[str] = field(default_factory=list)

    def error(self, module: str, phase: str, exc: BaseException) -> None:
        self.errors.append({"module": module, "phase": phase,
                            "error": redact(f"{type(exc).__name__}: {exc}")[:300]})

    def extra_secrets(self) -> list[SecretSpec]:
        out: list[SecretSpec] = []
        for m in self.modules.values():
            for s in getattr(m, "SECRETS", []) or []:
                if isinstance(s, SecretSpec):
                    out.append(s)
        return out


def _skip(name: str) -> bool:
    return name.startswith("_") or name == "base"


def _import_one(fullname: str, report: PluginReport) -> None:
    tools_before = set(REGISTRY)
    conns_before = set(CONNECTORS)
    try:
        mod = importlib.import_module(fullname)
    except (Exception, SystemExit) as exc:
        # roll back anything the half-imported module managed to register
        for n in set(REGISTRY) - tools_before:
            REGISTRY.pop(n, None)
        for n in set(CONNECTORS) - conns_before:
            CONNECTORS.pop(n, None)
        sys.modules.pop(fullname, None)
        report.error(fullname, "import", exc)
        log.warning("plugin %s failed to load: %s", fullname, redact(exc))
        return
    report.loaded.append(fullname)
    report.modules[fullname] = mod


def discover(packages: tuple[str, ...] = PACKAGES) -> PluginReport:
    report = PluginReport()
    for pkg_name in packages:
        try:
            pkg = importlib.import_module(pkg_name)
        except (Exception, SystemExit) as exc:
            report.error(pkg_name, "import", exc)
            continue
        for info in pkgutil.iter_modules(getattr(pkg, "__path__", [])):
            if _skip(info.name):
                continue
            _import_one(f"{pkg_name}.{info.name}", report)
    return report


async def start_plugins(report: PluginReport) -> None:
    for name, mod in report.modules.items():
        if not name.startswith(tuple(p + "." for p in LIFECYCLE_PACKAGES)):
            continue
        fn = getattr(mod, "start", None)
        if fn is None or not inspect.iscoroutinefunction(fn):
            continue
        try:
            await asyncio.wait_for(fn(), START_TIMEOUT_S)
            report.started.append(name)
        except (Exception, asyncio.TimeoutError) as exc:
            report.error(name, "start", exc)
            log.warning("plugin %s failed to start: %s", name, redact(repr(exc)))


async def stop_plugins(report: PluginReport) -> None:
    for name in reversed(report.started):
        fn = getattr(report.modules.get(name), "stop", None)
        if fn is None or not inspect.iscoroutinefunction(fn):
            continue
        try:
            await asyncio.wait_for(fn(), 10.0)
        except (Exception, asyncio.TimeoutError) as exc:
            log.warning("plugin %s failed to stop: %s", name, redact(repr(exc)))
    report.started.clear()
