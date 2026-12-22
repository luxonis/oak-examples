"""Hardware-free regression tests for standalone oakctl log capture."""

from io import StringIO
from pathlib import Path
from unittest.mock import Mock

import pytest

import test_examples_standalone as runner


@pytest.fixture
def run_app(tmp_path, monkeypatch):
    logs = tmp_path / "repo" / "oakctl-logs"
    logs.mkdir(parents=True)
    monkeypatch.setattr(runner, "OAKCTL_LOGS", logs)
    monkeypatch.setattr(runner.shutil, "which", lambda name: name)
    monkeypatch.setattr(runner, "connect_to_device", lambda **kwargs: True)
    monkeypatch.setattr(runner, "get_app_status", lambda *args: "running")
    monkeypatch.setattr(runner, "subprocess", Mock())

    def run(example, output):
        process = runner.subprocess.Popen.return_value
        process.stdout = StringIO(output)
        process.wait.return_value = 0 if "Pipeline started." in output else 1
        args = dict(device_password="device-pass", timeout=0, startup_timeout=2)
        return runner.run_example(example, args, "test-device")

    return run


@pytest.mark.parametrize("operation", ["write", "close", "unlink"])
def test_log_errors_do_not_fail_a_running_app(run_app, monkeypatch, caplog, operation):
    example = runner.OAKCTL_LOGS.parent / "tutorials" / "camera-demo"
    log = Mock(closed=False)
    log.name = str(runner.oakctl_log_path(example))
    monkeypatch.setattr(Path, "open", Mock(return_value=log))
    if operation == "unlink":
        monkeypatch.setattr(Path, "unlink", Mock(side_effect=PermissionError("busy")))
    else:
        getattr(log, operation).side_effect = OSError("disk full")

    caplog.set_level("INFO")
    assert run_app(example, "Building\nPipeline started.\nLast message\n")
    assert "Last message" in caplog.text
    if operation == "write":
        assert log.write.call_count == 1


@pytest.mark.parametrize(
    "line",
    [
        "python main.py --api-key private --workspace demo",
        "python main.py --api_key private",
        'cmd --password "two private words"',
        "cmd --token private",
        "cmd --api-key=private",
        'cmd --password="two private words"',
        '{"Authorization": "Bearer private"}',
        '{"Authorization": "Basic private"}',
        "{'Authorization': 'Token private'}",
        "Authorization: Bearer private",
    ],
)
def test_credentials_are_masked_in_log_and_tail(run_app, caplog, line):
    example = runner.OAKCTL_LOGS.parent / "tutorials" / "camera-demo"
    assert not run_app(example, f"{line}\nInvalid password for device\n")
    saved = (runner.OAKCTL_LOGS / "tutorials__camera-demo.log").read_text()
    for output in (saved, caplog.text):
        assert "private" not in output
        assert "***" in output
        assert "Invalid password for device" in output


def test_passing_external_example_preserves_other_failure(run_app, tmp_path):
    first = tmp_path / "a" / "demo"
    second = tmp_path / "b" / "demo"
    assert not run_app(first, "Build failed\n")
    assert run_app(second, "Pipeline started.\n")
    assert runner.oakctl_log_path(first).read_text() == "Build failed\n"
    assert not runner.oakctl_log_path(second).exists()
