import base64
import importlib.util
from pathlib import Path

import pytest

pytest.importorskip("nacl")
from nacl import encoding, public  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "put_secret.py"


def _load():
    spec = importlib.util.spec_from_file_location("put_secret", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sealed_box_roundtrip():
    mod = _load()
    priv = public.PrivateKey.generate()
    pub_b64 = priv.public_key.encode(encoding.Base64Encoder()).decode()
    value = "line1\nsecret-é-value=="
    ct = mod.encrypt(pub_b64, value)
    assert value not in ct
    plain = public.SealedBox(priv).decrypt(base64.b64decode(ct))
    assert plain.decode("utf-8") == value


def test_encryption_is_randomised():
    mod = _load()
    pub_b64 = public.PrivateKey.generate().public_key.encode(encoding.Base64Encoder()).decode()
    assert mod.encrypt(pub_b64, "x") != mod.encrypt(pub_b64, "x")


def test_main_rejects_bad_usage(monkeypatch):
    mod = _load()
    assert mod.main(["put_secret.py"]) == 2
