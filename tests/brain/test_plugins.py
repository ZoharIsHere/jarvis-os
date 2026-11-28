import sys
import textwrap

import pytest

from core.app import plugins
from core.connectors.base import CONNECTORS
from core.tools.registry import REGISTRY

pytestmark = pytest.mark.asyncio


@pytest.fixture
def fakepkg(tmp_path, monkeypatch):
    pkg = tmp_path / "plugpkg"
    pkg.mkdir()
    (pkg / "__init__.py").write_text("")
    (pkg / "good.py").write_text(textwrap.dedent('''
        from core.tools.registry import tool, Tier
        @tool(name="good_tool", tier=Tier.SAFE, description="d")
        async def good_tool(**a):
            return {"ok": True}
    '''))
    (pkg / "broken.py").write_text(textwrap.dedent('''
        from core.tools.registry import tool, Tier
        @tool(name="half_registered", tier=Tier.SAFE, description="d")
        async def half(**a):
            return {}
        raise RuntimeError("boom token=abcdef123456")
    '''))
    (pkg / "syntax.py").write_text("def (:\n")
    (pkg / "_private.py").write_text("raise RuntimeError('must not be imported')")
    (pkg / "base.py").write_text("raise RuntimeError('must not be imported')")
    (pkg / "life.py").write_text(textwrap.dedent('''
        STARTED = []
        async def start():
            STARTED.append(1)
        async def stop():
            STARTED.append(2)
    '''))
    (pkg / "badstart.py").write_text("async def start():\n    raise ValueError('cannot start')\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    yield "plugpkg"
    for k in [k for k in sys.modules if k.startswith("plugpkg")]:
        del sys.modules[k]


async def test_one_broken_plugin_does_not_kill_discovery(fakepkg):
    report = plugins.discover((fakepkg,))
    assert f"{fakepkg}.good" in report.loaded and f"{fakepkg}.life" in report.loaded
    failed = {e["module"] for e in report.errors}
    assert failed == {f"{fakepkg}.broken", f"{fakepkg}.syntax"}
    assert "good_tool" in REGISTRY
    assert "half_registered" not in REGISTRY  # rolled back
    assert not any("abcdef123456" in e["error"] for e in report.errors)  # redacted


async def test_underscore_and_base_modules_skipped(fakepkg):
    report = plugins.discover((fakepkg,))
    assert not any(m.endswith((".base", "._private")) for m in report.loaded + [e["module"] for e in report.errors])


async def test_missing_package_is_recorded(fakepkg):
    report = plugins.discover(("does_not_exist_pkg", fakepkg))
    assert report.errors[0]["module"] == "does_not_exist_pkg"
    assert f"{fakepkg}.good" in report.loaded


async def test_start_stop_lifecycle_and_failure_isolation(fakepkg, monkeypatch):
    monkeypatch.setattr(plugins, "LIFECYCLE_PACKAGES", (fakepkg,))
    report = plugins.discover((fakepkg,))
    await plugins.start_plugins(report)
    assert report.started == [f"{fakepkg}.life"]
    assert any(e["module"] == f"{fakepkg}.badstart" and e["phase"] == "start" for e in report.errors)
    life = report.modules[f"{fakepkg}.life"]
    await plugins.stop_plugins(report)
    assert life.STARTED == [1, 2]


async def test_real_packages_discover_without_crash():
    report = plugins.discover()
    assert "core.tools.builtin" in report.loaded
    assert {"show_panels", "remember", "recall", "get_time", "set_setting"} <= set(REGISTRY)


async def test_connector_load_failure_shown_in_setup_status(fakepkg, db, bus, monkeypatch):
    from fastapi.testclient import TestClient
    from core.app.server import create_app
    monkeypatch.setattr(plugins, "PACKAGES", ("core.connectors",))
    pkgdir = __import__("core.connectors", fromlist=["x"]).__path__[0]
    bad = __import__("pathlib").Path(pkgdir) / "zz_broken_test.py"
    bad.write_text("raise RuntimeError('nope')\n")
    try:
        app = create_app("t" * 64, db=db, bus=bus)
        with TestClient(app, base_url="http://127.0.0.1") as c:
            st = c.get("/setup/status", headers={"X-Jarvis-Token": "t" * 64}).json()
        assert any(x["id"] == "zz_broken_test" and x["ok"] is False for x in st["connectors"])
        assert any(e["module"] == "core.connectors.zz_broken_test" for e in st["plugins"]["errors"])
    finally:
        bad.unlink()
        sys.modules.pop("core.connectors.zz_broken_test", None)
