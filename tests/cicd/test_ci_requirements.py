"""Tests for scripts/ci_requirements.py (the CI requirement filter)."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("ci_requirements", ROOT / "scripts" / "ci_requirements.py")
ci = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ci)


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_drops_hardware_packages_in_ci_mode(tmp_path):
    f = _write(
        tmp_path,
        "senses.txt",
        "mediapipe==0.10.14\nfaster_whisper>=1.0\nopencv-python-headless\nopencv\nhttpx>=0.27\n",
    )
    kept, dropped = ci.build([f])
    assert kept == ["httpx>=0.27"]
    assert len(dropped) == 4


def test_full_mode_keeps_hardware_packages(tmp_path):
    f = _write(tmp_path, "senses.txt", "mediapipe==0.10.14\nsounddevice\n")
    kept, dropped = ci.build([f], full=True)
    assert kept == ["mediapipe==0.10.14", "sounddevice"]
    assert dropped == []


def test_comments_options_and_includes(tmp_path):
    f = _write(
        tmp_path,
        "base.txt",
        "# header comment\n--extra-index-url https://example.invalid/simple\n-r other.txt\n"
        "pydantic>=2 # trailing comment\n\nuvicorn[standard]>=0.29\n",
    )
    kept, _ = ci.build([f])
    assert kept == [
        "--extra-index-url https://example.invalid/simple",
        "pydantic>=2",
        "uvicorn[standard]>=0.29",
    ]


def test_duplicates_are_removed_across_files(tmp_path):
    a = _write(tmp_path, "a.txt", "httpx>=0.27\n")
    b = _write(tmp_path, "b.txt", "httpx>=0.27\npytest>=8\n")
    kept, _ = ci.build([a, b])
    assert kept == ["httpx>=0.27", "pytest>=8"]


def test_extra_excludes_are_normalised(tmp_path):
    f = _write(tmp_path, "dev.txt", "pywin32>=306\npyserial==3.5\n")
    kept, dropped = ci.build([f], full=True, extra_excludes=frozenset({"PyWin32"}))
    assert kept == ["pyserial==3.5"]
    assert dropped == ["pywin32>=306"]


def test_repo_requirements_directory_is_parseable():
    files = sorted((ROOT / "core" / "requirements").glob("*.txt"))
    assert files, "core/requirements must contain at least one *.txt file"
    kept, _ = ci.build(files)
    assert any(line.startswith("fastapi") for line in kept)
