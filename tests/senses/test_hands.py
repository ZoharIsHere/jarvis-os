import os
import sys

import pytest

import core.hands  # noqa: F401  registers tools
from core.hands import apps, input as kbd
from core.hands.paths import PathError, validate_user_path
from core.tools.registry import REGISTRY, Tier



@pytest.fixture
def home(tmp_path):
    h = tmp_path / "home"
    (h / "Documents").mkdir(parents=True)
    (h / "Documents" / "a.txt").write_text("x")
    for d in (".ssh", "AppData/Roaming/Microsoft/Credentials", "AppData/Local/Google/Chrome/User Data/Default",
              "AppData/Roaming/Mozilla/Firefox/Profiles", "AppData/Roaming/jarvis-os"):
        (h / d).mkdir(parents=True)
    (h / ".ssh" / "id_rsa").write_text("k")
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "secret.txt").write_text("s")
    return h


def v(p, home):
    return validate_user_path(str(p), home=home)


def test_valid_paths(home):
    assert v(home / "Documents" / "a.txt", home) == (home / "Documents" / "a.txt").resolve()
    assert v("Documents/new.txt", home) == (home / "Documents" / "new.txt").resolve()   # relative -> under home


@pytest.mark.parametrize("rel", ["../outside/secret.txt", "Documents/../../outside/secret.txt", "..", ""])
def test_escape_rejected(home, rel):
    with pytest.raises(PathError):
        v(home / rel if rel else "", home)


def test_absolute_outside_rejected(home, tmp_path):
    for p in (tmp_path / "outside" / "secret.txt", "/etc/passwd", "/"):
        with pytest.raises(PathError):
            v(p, home)


@pytest.mark.skipif(sys.platform == "win32", reason="symlink privileges")
def test_symlink_escape_rejected(home, tmp_path):
    (home / "Documents" / "link").symlink_to(tmp_path / "outside")
    with pytest.raises(PathError):
        v(home / "Documents" / "link" / "secret.txt", home)
    (home / "Documents" / "flink").symlink_to(tmp_path / "outside" / "secret.txt")
    with pytest.raises(PathError):
        v(home / "Documents" / "flink", home)


@pytest.mark.skipif(sys.platform == "win32", reason="symlink privileges")
def test_symlink_into_protected_dir_rejected(home):
    (home / "Documents" / "sneaky").symlink_to(home / ".ssh")
    with pytest.raises(PathError):
        v(home / "Documents" / "sneaky" / "id_rsa", home)


@pytest.mark.parametrize("rel", [".ssh", ".ssh/id_rsa", ".SSH/config", "AppData/Roaming/Microsoft/Credentials/x",
                                 "AppData/Local/Google/Chrome/User Data/Default/Login Data",
                                 "AppData/Roaming/Mozilla/Firefox/Profiles/a.default/logins.json",
                                 "AppData/Roaming/jarvis-os/apps.yaml", "Documents/vault.kdbx", "Documents/.git-credentials"])
def test_protected_locations_rejected(home, rel):
    with pytest.raises(PathError):
        v(home / rel, home)


@pytest.mark.parametrize("bad", ["\\\\server\\share\\x", "C:\\a:b", "Documents/a.txt:stream", "x\x00y", "   "])
def test_malformed_rejected(home, bad):
    with pytest.raises(PathError):
        validate_user_path(bad, home=home)


def test_profile_root_rejected(home):
    with pytest.raises(PathError):
        v(home, home)


# ---- app allowlist ----
def test_builtin_apps_resolve_from_start_menu():
    sm = {"google chrome": r"C:\SM\Google Chrome.lnk", "visual studio code": r"C:\SM\Visual Studio Code.lnk",
          "windows powershell": r"C:\SM\Windows PowerShell.lnk"}
    assert apps.resolve_app("Chrome", start_menu=sm).endswith("Google Chrome.lnk")
    assert apps.resolve_app("vscode", start_menu=sm).endswith("Visual Studio Code.lnk")
    assert apps.resolve_app("calculator", start_menu={}) == "ms-calculator:"
    assert apps.resolve_app("file explorer", start_menu={}) == "shell:MyComputerFolder"


@pytest.mark.parametrize("name", ["powershell", "cmd", "Windows PowerShell", "regedit", "random app", "", "chrome && calc"])
def test_non_allowlisted_apps_rejected(name):
    sm = {"windows powershell": r"C:\SM\Windows PowerShell.lnk", "cmd": r"C:\Windows\cmd.exe"}
    assert apps.resolve_app(name, start_menu=sm) is None


def test_apps_yaml_extends_but_never_shell(tmp_path):
    f = tmp_path / "apps.yaml"
    f.write_text("myeditor: 'C:/tools/ed.exe'\nsneaky: 'C:/Windows/System32/cmd.exe'\nps:\n  target: powershell.exe\n")
    ua = apps.load_apps_yaml(f)
    assert apps.resolve_app("MyEditor", user_apps=ua) == "C:/tools/ed.exe"
    assert apps.resolve_app("sneaky", user_apps=ua) is None
    assert apps.resolve_app("ps", user_apps=ua) is None


@pytest.mark.parametrize("u,ok", [("https://example.com/a?b=1", True), ("http://x.org", True), ("file:///C:/x", False),
                                  ("javascript:alert(1)", False), ("ms-settings:", False), ("https://u:p@x.com", False),
                                  ("https://x.com/a b", False), ("//x.com", False), ("", False), (None, False)])
def test_open_url_validation(u, ok):
    if ok:
        assert apps.validate_url(u) == u
    else:
        with pytest.raises(ValueError):
            apps.validate_url(u)


@pytest.mark.asyncio
async def test_open_app_and_url_tools_enforce_allowlist_on_any_platform():
    r = await REGISTRY["open_app"].fn(name="powershell")
    assert r["ok"] is False and "allowlist" in r["error"]
    r = await REGISTRY["open_url"].fn(url="file:///etc/passwd")
    assert r["ok"] is False


# ---- hotkey / tiers ----
def test_hotkey_parse():
    assert kbd.parse_hotkey(["Ctrl", "Shift", "T"]) == ["ctrl", "shift", "t"]
    assert kbd.parse_hotkey("ctrl+c") == ["ctrl", "c"]
    for bad in (["win", "r"], ["windows", "x"], ["ctrl", "alt", "delete"], ["nope"], [], list("abcdef"), "win+r"):
        with pytest.raises(ValueError):
            kbd.parse_hotkey(bad)


def test_tiers_and_tags():
    safe = {"media_play_pause", "media_next", "media_prev", "volume_set", "volume_mute", "open_app", "open_url", "window_list",
            "window_focus", "window_minimize_all", "lock_screen", "screenshot", "clipboard_get", "get_active_window",
            "system_status"}
    confirm = {"type_text", "press_hotkey", "clipboard_set", "close_window", "file_move", "file_delete", "shutdown",
               "restart", "sleep", "open_path", "run_allowlisted"}
    for n in safe:
        assert REGISTRY[n].tier == Tier.SAFE, n
    for n in confirm:
        assert REGISTRY[n].tier == Tier.CONFIRM, n
        assert REGISTRY[n].summary is not None
    assert all("hands" in s.tags for n, s in REGISTRY.items() if s.fn.__module__.startswith("core.hands"))
    assert not any(n in REGISTRY for n in ("shell", "run_command", "exec", "powershell", "cmd"))


@pytest.mark.skipif(sys.platform == "win32", reason="non-windows behaviour")
@pytest.mark.asyncio
async def test_unsupported_platform():
    for n, args in (("media_play_pause", {}), ("volume_set", {"level": 20}), ("system_status", {}),
                    ("type_text", {"text": "hi"}), ("press_hotkey", {"keys": ["ctrl", "c"]})):
        assert await REGISTRY[n].fn(**args) == {"ok": False, "error": "unsupported platform"}


@pytest.mark.asyncio
async def test_argument_validation():
    assert (await REGISTRY["volume_set"].fn(level=150))["ok"] is False
    assert (await REGISTRY["volume_set"].fn())["ok"] is False
    assert (await REGISTRY["type_text"].fn(text="x" * 5000))["ok"] is False


@pytest.mark.asyncio
async def test_file_tools_reject_outside_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "h"))
    (tmp_path / "h").mkdir()
    out = tmp_path / "evil.txt"
    out.write_text("x")
    for n, a in (("file_delete", {"path": str(out)}), ("open_path", {"path": "/etc/passwd"}),
                 ("file_move", {"src": str(out), "dst": str(tmp_path / "h" / "x.txt")})):
        r = await REGISTRY[n].fn(**a)
        assert r["ok"] is False and "profile" in r["error"], (n, r)
    assert out.exists()


@pytest.mark.asyncio
async def test_open_path_refuses_executables(tmp_path, monkeypatch):
    h = tmp_path / "h"; h.mkdir()
    monkeypatch.setenv("USERPROFILE", str(h))
    (h / "x.exe").write_text("MZ"); (h / "y.ps1").write_text("x")
    for f in ("x.exe", "y.ps1"):
        r = await REGISTRY["open_path"].fn(path=str(h / f))
        assert r["ok"] is False and "executable" in r["error"]


@pytest.mark.asyncio
async def test_run_allowlisted_unknown_name(monkeypatch, tmp_path):
    monkeypatch.setenv("JARVIS_DATA_DIR", str(tmp_path))
    (tmp_path / "scripts.yaml").write_text("backup:\n  argv: ['python', 'b.py']\nbad: 'rm -rf /'\n")
    from core.hands.scripts import load_scripts
    assert load_scripts() == {"backup": ["python", "b.py"]}      # string form (shell) is discarded
    r = await REGISTRY["run_allowlisted"].fn(name="rm -rf /")
    assert r["ok"] is False and "scripts.yaml" in r["error"]


@pytest.mark.asyncio
async def test_kill_switch(monkeypatch):
    from core.senses import _util
    _util.set_override("hands_enabled", False)
    try:
        r = await REGISTRY["media_next"].fn()
        assert r["ok"] is False and "disarmed" in r["error"]
    finally:
        _util.clear_overrides()
