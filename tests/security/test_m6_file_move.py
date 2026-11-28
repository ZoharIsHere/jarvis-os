"""M6: file_move cannot plant persistence or executables."""
import pytest

from core.hands import files
from core.hands.paths import EXECUTABLE_SUFFIXES, is_persistence_location

NEW = ".msc .chm .appref-ms .application .iso .img .vhd .vhdx .xll .settingcontent-ms .library-ms .search-ms " \
      ".scf .website .docm .xlsm .pptm .hta .js .jse .vbe .wsf .lnk .url".split()


def test_suffix_list_extended():
    assert set(NEW) <= EXECUTABLE_SUFFIXES


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    for d in ("Documents", "Downloads", "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup",
              "AppData/Local/Temp", "Start Menu"):
        (h / d).mkdir(parents=True)
    (h / "Documents" / "a.txt").write_text("x")
    monkeypatch.setenv("USERPROFILE", str(h))
    monkeypatch.setattr(files, "gate", _ok)
    monkeypatch.setattr(files, "win_call", _mv)
    return h


async def _ok():
    return None


async def _mv(fn, *a):
    return {"ok": True, "moved": a}


@pytest.mark.parametrize("dst", [
    "AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup/a.txt", "AppData/Local/Temp/a.txt",
    "Start Menu/a.txt", "Documents/Startup/a.txt", "Documents/a.hta", "Documents/a.LNK", "Documents/a.docm",
    "Documents/a.vhdx", "Documents/a.scf",
])
async def test_denied(home, dst):
    r = await files.file_move(src=str(home / "Documents/a.txt"), dst=str(home / dst))
    assert r["ok"] is False


async def test_allowed(home):
    r = await files.file_move(src=str(home / "Documents/a.txt"), dst=str(home / "Downloads/b.txt"))
    assert r["ok"] is True


def test_persistence_helper(tmp_path):
    assert is_persistence_location(tmp_path / "AppData" / "x", tmp_path)
    assert not is_persistence_location(tmp_path / "Documents" / "x", tmp_path)
