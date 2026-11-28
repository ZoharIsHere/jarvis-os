"""L1 phone numbers (PC side), L2 set_setting allowlist, L3 manifest hash, H1 fingerprint, M2 CI pinning."""
import hashlib
import importlib.util
import re
from pathlib import Path

import pytest
import yaml

from core.link import pairing, service
from core.tools import builtin
from core.tools.executor import Executor
from core.tools.registry import REGISTRY

ROOT = Path(__file__).resolve().parents[2]


# ---- L1 -----------------------------------------------------------------------------------------
@pytest.mark.parametrize("n", ["*#06#", "*21*123#", "+97250 123", "12", "", "+1234567890123456", "tel:123", "05-0123", "0501234567\n"])
async def test_phone_call_rejects_bad_numbers(n):
    assert (await service.phone_call(number=n))["ok"] is False
    assert not service.PHONE_RE.fullmatch(n)


async def test_phone_call_schema_rejects_before_confirmation(bus, db):
    ex = Executor(bus, db, confirm_timeout=0.2)
    ex.attach()
    reqs = []
    bus.subscribe("confirm.request", lambda d: reqs.append(d))
    r = await ex.execute("phone_call", {"number": "*#06#"})
    assert r["ok"] is False and reqs == []


@pytest.mark.parametrize("n", ["+972501234567", "0501234567", "112"])
def test_phone_numbers_accepted(n):
    assert service.PHONE_RE.fullmatch(n)


# ---- L2 -----------------------------------------------------------------------------------------
@pytest.fixture
def bound(bus, db):
    builtin.bind(bus, db)
    yield
    builtin.bind(None, None)


@pytest.mark.parametrize("key", ["armed", "hands_enabled", "gauntlet_armed", "voice_enabled", "url_allowlist",
                                 "ollama_url", "rate_limit_per_min", "wake_model_path", "whatever"])
async def test_set_setting_blocks_unlisted_and_protected(bound, db, key):
    before = db.all_settings()
    assert (await builtin.set_setting(key, True))["ok"] is False
    assert db.all_settings() == before


@pytest.mark.parametrize("key,val,ok", [
    ("cloud_model", "gemini-2.5-flash", True), ("cloud_model", "gemini-2.5-pro", True),
    ("cloud_model", "evil/../model", False), ("cloud_model", "GEMINI", False), ("cloud_model", "unknown-model", False),
    ("cloud_model", 5, False), ("groq_model", "llama-3.3-70b-versatile", True), ("groq_model", "x", False),
    ("local_model", "qwen3:4b", True), ("local_model", "x; rm -rf", False), ("local_model", "", False),
    ("router_mode", "local", True), ("router_mode", "evil", False), ("voice_tts", False, True), ("voice_tts", "no", False),
])
async def test_set_setting_validators(bound, db, key, val, ok):
    assert (await builtin.set_setting(key, val))["ok"] is ok


# ---- L3 -----------------------------------------------------------------------------------------
def test_latest_json_emits_apk_sha256(tmp_path):
    spec = importlib.util.spec_from_file_location("mk", ROOT / "scripts/make_latest_json.py")
    mk = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mk)
    inst, apk = tmp_path / "x-setup.exe", tmp_path / "x.apk"
    inst.write_bytes(b"i"); (tmp_path / "x-setup.exe.sig").write_text("sig"); apk.write_bytes(b"apk-bytes")
    m = mk.build_manifest("1.2.3", inst, apk, 10203, "https://github.com/o/r/releases/download/v1.2.3", "")
    assert m["android"]["sha256"] == hashlib.sha256(b"apk-bytes").hexdigest()


def test_android_updater_verifies_hash_and_cert():
    src = (ROOT / "mobile/app/src/main/java/com/zohar/jarvis/update/Updater.kt").read_text(encoding="utf-8")
    assert "sha256Matches" in src and "GET_SIGNING_CERTIFICATES" in src and "getPackageArchiveInfo" in src
    assert src.index("sha256Matches") < src.index("return out")


# ---- H1 (PC side) -------------------------------------------------------------------------------
def test_pair_fingerprint_matches_phone_vector():
    key = bytes(range(32))
    assert pairing.fingerprint(key) == hashlib.sha256(key).hexdigest()[:8] == "630dcd29"  # same vector in PairLinkTest.kt


async def test_link_pair_returns_fingerprint(monkeypatch):
    key = bytes(range(32))
    monkeypatch.setattr(pairing, "get_pair_key", lambda create=False: key)
    monkeypatch.setattr(pairing, "current_uri", lambda create=True: "jarvis://pair?k=x")
    r = await pairing.link_pair()
    assert r["fingerprint"] == "630dcd29"
    assert "fingerprint" in (ROOT / "desktop/src/views/pair.ts").read_text(encoding="utf-8")


def test_android_deeplink_only_prefills():
    main = (ROOT / "mobile/app/src/main/java/com/zohar/jarvis/MainActivity.kt").read_text(encoding="utf-8")
    assert "prefill = parsePairUri(raw)" in main and "parsePairUri(raw)?.let { pair(it) }" not in main
    assert "deepLinkAllowed" in main
    scr = (ROOT / "mobile/app/src/main/java/com/zohar/jarvis/ui/PairScreen.kt").read_text(encoding="utf-8")
    assert "fingerprint" in scr and 'HudButton("Pair"' in scr


# ---- M2 -----------------------------------------------------------------------------------------
def test_all_actions_pinned_to_full_sha():
    for f in (ROOT / ".github/workflows").glob("*.yml"):
        for m in re.finditer(r"uses:\s+([^\s#]+)@([^\s#]+)(.*)", f.read_text(encoding="utf-8")):
            assert re.fullmatch(r"[0-9a-f]{40}", m.group(2)), f"{f.name}: {m.group(1)}@{m.group(2)} not SHA-pinned"
            assert re.search(r"#\s*\S+", m.group(3)), f"{f.name}: {m.group(1)} missing version comment"


def test_signing_secrets_only_in_release_environment_jobs():
    doc = yaml.safe_load((ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8"))
    for name, job in doc["jobs"].items():
        text = yaml.dump(job)
        if "TAURI_SIGNING_PRIVATE_KEY" in text or "ANDROID_KEYSTORE" in text or "RELEASES_TOKEN" in text:
            assert job.get("environment") == "release", name
    sign = doc["jobs"]["windows-sign"]
    assert all("secrets.TAURI_SIGNING_PRIVATE_KEY" not in yaml.dump(doc["jobs"][j]) for j in doc["jobs"] if j != "windows-sign")
    assert len(sign["steps"]) <= 6
