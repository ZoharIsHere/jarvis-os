"""M3: press_hotkey + type_text must not reach a shell."""
import pytest

import core.hands  # noqa: F401
from core.hands import input as kbd
from core.tools.executor import Executor
from core.tools.registry import REGISTRY


@pytest.mark.parametrize("keys", [["win"], ["windows"], ["cmd"], ["win", "s"], ["win", "r"], ["win", "x"],
                                  ["ctrl", "esc"], ["ctrl", "shift", "esc"], ["escape", "ctrl"], ["win", "win"]])
def test_blocked_hotkeys(keys):
    with pytest.raises(ValueError):
        kbd.parse_hotkey(keys)


@pytest.mark.parametrize("keys", [["ctrl", "c"], ["win", "d"], ["alt", "tab"], ["ctrl", "shift", "t"]])
def test_normal_hotkeys_still_ok(keys):
    assert kbd.parse_hotkey(keys)


@pytest.mark.parametrize("proc,title", [
    ("StartMenuExperienceHost.exe", ""), ("SearchHost.exe", "Search"), ("SearchApp.exe", ""),
    ("cmd.exe", ""), ("Code.exe", "bash - project - Visual Studio Code"),
    ("Code.exe", "Terminal - x"), ("explorer.exe", "הפעלה"), ("explorer.exe", "Run"),
    ("foo.exe", "Windows PowerShell"), ("foo.exe", "C:\\Windows\\system32\\cmd.exe"),
])
def test_shell_targets_refused(monkeypatch, proc, title):
    monkeypatch.setattr(kbd._win, "foreground", lambda: {"process": proc, "title": title}, raising=False)
    monkeypatch.setattr(kbd._win, "type_unicode", lambda t: pytest.fail("typed into a shell"), raising=False)
    assert kbd._target_is_shell()
    assert kbd._type("calc")["ok"] is False


def test_benign_target_allowed(monkeypatch):
    typed = []
    monkeypatch.setattr(kbd._win, "foreground", lambda: {"process": "notepad.exe", "title": "Untitled - Notepad"}, raising=False)
    monkeypatch.setattr(kbd._win, "type_unicode", typed.append, raising=False)
    assert kbd._type("hi") == {"chars": 2} and typed == ["hi"]


async def test_type_text_refused_when_args_derive_from_untrusted(bus, db, monkeypatch):
    ran = []

    async def fn(**a):
        ran.append(a)
        return {"ok": True}
    monkeypatch.setattr(REGISTRY["type_text"], "fn", fn)
    ex = Executor(bus, db, confirm_timeout=0.2)
    ex.attach()
    reqs = []
    bus.subscribe("confirm.request", lambda d: reqs.append(d))
    r = await ex.execute("type_text", {"text": "powershell -enc ..."}, provenance=["tool:web_read"])
    assert r["ok"] is False and "untrusted" in r["error"] and ran == [] and reqs == []
    assert any(a["outcome"] == "refused_untrusted" for a in db.audit_rows())
