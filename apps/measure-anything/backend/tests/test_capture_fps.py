"""Capture configuration checks without opening a device."""

import sys
from pathlib import Path

import pytest  # pyright: ignore[reportMissingImports]

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from main import parse_args


@pytest.mark.parametrize("standalone, default", [(True, 12), (False, 2)])
def test_capture_fps(monkeypatch, standalone, default):
    monkeypatch.delenv("MEASURE_ANYTHING_FPS", raising=False)
    assert parse_args(standalone, []).fps == default
    monkeypatch.setenv("MEASURE_ANYTHING_FPS", "10")
    assert parse_args(standalone, []).fps == 10
    monkeypatch.setenv("MEASURE_ANYTHING_FPS", "20")
    assert parse_args(standalone, []).fps == 20
    monkeypatch.setenv("MEASURE_ANYTHING_FPS", "12.5")
    assert parse_args(standalone, []).fps == 12.5
    assert parse_args(standalone, ["--fps", "30"]).fps == 30


@pytest.mark.parametrize("value", ["", "invalid", "0", "-1", "30.1", "nan", "inf"])
def test_invalid_capture_fps(monkeypatch, value):
    monkeypatch.setenv("MEASURE_ANYTHING_FPS", value)
    with pytest.raises(SystemExit) as exc:
        parse_args(True, [])
    assert exc.value.code == 2


@pytest.mark.parametrize("standalone, workers", [(True, 3), (False, 1)])
def test_worker_and_storage_defaults(monkeypatch, tmp_path, standalone, workers):
    monkeypatch.delenv("MEASURE_ANYTHING_WORKERS", raising=False)
    monkeypatch.delenv("MEASURE_ANYTHING_STORAGE_DIR", raising=False)
    monkeypatch.setenv("OAKAGENT_STORAGE_APP", str(tmp_path))
    args = parse_args(standalone, [])
    assert args.workers == workers
    assert args.storage == tmp_path / "measure-anything.sqlite3"
    monkeypatch.setenv("MEASURE_ANYTHING_WORKERS", "4")
    monkeypatch.setenv("MEASURE_ANYTHING_LOG_LEVEL", "DEBUG")
    monkeypatch.setenv("MEASURE_ANYTHING_STORAGE_DIR", str(tmp_path / "isolated"))
    args = parse_args(standalone, [])
    assert args.workers == 4 and args.log_level == "DEBUG"
    assert args.storage == tmp_path / "isolated" / "measure-anything.sqlite3"
    args = parse_args(
        standalone,
        ["--workers", "2", "--log-level", "WARNING", "--storage", "custom.db"],
    )
    assert args.workers == 2 and args.log_level == "WARNING"
    assert args.storage == Path("custom.db")


@pytest.mark.parametrize(
    "key,value",
    [
        ("WORKERS", "0"),
        ("WORKERS", "5"),
        ("WORKERS", "invalid"),
        ("LOG_LEVEL", "invalid"),
    ],
)
def test_invalid_environment(monkeypatch, key, value):
    monkeypatch.setenv("MEASURE_ANYTHING_" + key, value)
    with pytest.raises(SystemExit) as exc:
        parse_args(True, [])
    assert exc.value.code == 2
