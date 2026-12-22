import os
import subprocess
import shutil
import pytest
import time
from pathlib import Path
from collections import deque
import logging
import threading
import re
import json
import hashlib
from typing import Optional, Dict

from utils import (
    adjust_requirements,
    is_valid,
    change_and_restore_dir,
    local_base_image,
)
from constants import KNOWN_FAILING
from example_layout import resolve_example

logger = logging.getLogger()
logging.basicConfig(level=logging.INFO)


OAKCTL_LOGS = Path(__file__).resolve().parents[1] / "oakctl-logs"
APP_ID = "00000000-0000-0000-0000-000000000000"


@pytest.fixture(autouse=True, scope="module")
def skip_if_not_rvc4(test_args):
    if test_args["platform"] != "rvc4":
        pytest.skip("Skipping test_standalone.py: requires RVC4 platform")


@pytest.fixture(scope="module")
def device(test_args) -> str:
    """The device every oakctl call targets: --device, or else the only one found.

    Without an explicit device, oakctl asks which one to use whenever it
    discovers more than one, which fails in a non-interactive session.
    """
    if test_args["device"]:
        return test_args["device"]
    devices = list_devices()
    if len(devices) != 1 or not devices[0].get("serial_number"):
        pytest.fail(
            "Expected exactly one device; pass --device to pick one. "
            f"Found: {json.dumps(devices)}"
        )
    serial = devices[0]["serial_number"]
    logger.info(f"Using device {serial}")
    return serial


def list_devices() -> list:
    result = subprocess.run(
        ["oakctl", "device", "list", "--format", "json"],
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=60,
    )
    return json.loads(result.stdout).get("items", [])


def log_device_list():
    """Log the devices oakctl currently sees, to diagnose a failed oakctl call."""
    try:
        logger.warning(f"Devices found by oakctl: {json.dumps(list_devices())}")
    except Exception as e:
        logger.warning(f"Failed to list devices: {e}")


def test_example_runs_in_standalone(example_dir, example_test_args, device):
    """Tests if the example runs in standalone mode for at least N seconds without errors."""
    example_dir = example_dir.resolve()

    success, reason = is_valid(
        example_dir=example_dir,
        known_failing_examples=KNOWN_FAILING,
        desired_mode="standalone",
        desired_platform=example_test_args["platform"],
        desired_py=example_test_args["python_version"],
        desired_dai=example_test_args["depthai_version"],
    )
    if not success:
        pytest.skip(f"Skipping {example_dir}: {reason}")

    # Time that device is waiting before timing out, set for RVC4 tests
    os.environ["DEPTHAI_SEARCH_TIMEOUT"] = "30000"

    layout = resolve_example(example_dir)
    oakapp_toml = example_dir / "oakapp.toml"
    if layout is None or not oakapp_toml.is_file():
        pytest.skip(
            f"Skipping {example_dir}, no compatible standalone app layout found."
        )

    setup_env(
        base_dir=example_dir,
        requirements_path=layout.requirements,
        depthai_version=example_test_args["depthai_version"],
        depthai_nodes_version=example_test_args["depthai_nodes_version"],
        oakapp_toml_path=oakapp_toml,
        local_static_registry=example_test_args["local_static_registry"],
    )

    with change_and_restore_dir(example_dir):
        time.sleep(10)  # to stabilize device
        success = run_example(
            example_dir=example_dir, args=example_test_args, device=device
        )
        teardown(device)

    assert success, f"Test failed for {example_dir}"


def setup_env(
    base_dir: Path,
    requirements_path: Path,
    depthai_version: Optional[str],
    depthai_nodes_version: Optional[str],
    oakapp_toml_path=str,
    local_static_registry=str,
):
    """Sets up the envrionment with the new requirements"""
    new_requirements = adjust_requirements(
        current_req_path=requirements_path,
        depthai_version=depthai_version,
        depthai_nodes_version=depthai_nodes_version,
    )
    logger.info(
        "If depthai and depthai-nodes versions are not compatible then dependency resolver might fail."
    )
    # Create a copy of the old requirements
    shutil.copyfile(requirements_path, base_dir / "requirements_old.txt")
    # Save new requirements
    new_req_path = base_dir / "requirements.txt"
    with open(new_req_path, "w") as f:
        f.writelines(new_requirements)
    local_base_image(oakapp_toml_path, local_static_registry)


def redact_oakctl(line, password):
    if password:
        line = line.replace(password, "***")
    line = re.sub(r"(?i)(https?://)[^/\s]+@", r"\1***@", line)
    # Match both HTTP headers and quoted JSON or Python dictionary entries.
    line = re.sub(
        r"""(?i)(\b(?:bearer|authorization["']?\s*[:=]\s*["']?(?:basic|token))\s+)[^\s"']+""",
        r"\1***",
        line,
    )
    key = r"(?:\w+[_-])?(?:password|passwd|token|api[_-]?key|secret)"
    # Explicit CLI options such as --api-key x or --password "two words".
    line = re.sub(
        rf"""(?i)(--{key}(?:\s*=\s*|\s+))("[^"]*"|'[^']*'|\S+)""",
        r"\1***",
        line,
    )
    # Mask only key/value pairs such as PASSWORD=x, "token": "x" or api-key: x,
    # so plain prose like "Invalid password for device" stays readable.
    return re.sub(
        rf"""(?i)(\b{key}["']?\s*[:=]\s*)("[^"]*"|'[^']*'|[^\s&,]+)""",
        r"\1***",
        line,
    )


def oakctl_log_path(example_dir: Path) -> Path:
    try:
        parts = example_dir.relative_to(OAKCTL_LOGS.parent).parts
    except ValueError:
        # The example is outside the repository, e.g. another --root-dir.
        # A digest of the full path keeps same-named examples apart.
        digest = hashlib.sha256(str(example_dir).encode()).hexdigest()[:8]
        parts = (f"{example_dir.name}-{digest}",)
    return OAKCTL_LOGS / ("__".join(parts) + ".log")


def monitor_app(args, device):
    start_time = time.monotonic()
    run_duration = args["timeout"]
    logger.info("Pipeline started. Monitoring app for %ss.", run_duration)
    while True:
        status = get_app_status(APP_ID, args, device)
        elapsed = time.monotonic() - start_time
        if status != "running":
            logger.error(
                "App status changed to %s after %.2fs of %ss.",
                status,
                elapsed,
                run_duration,
            )
            return False
        if elapsed >= run_duration:
            logger.info("App ran for %ss.", run_duration)
            return True
        time.sleep(1)


def run_example(example_dir: Path, args: Dict, device: str) -> bool:
    assert shutil.which("oakctl"), "'oakctl' command is not available in PATH"

    if not connect_to_device(device=device, device_password=args["device_password"]):
        return False

    log_file = None
    log_lock = threading.Lock()
    passed = False
    recent_lines = deque(maxlen=10)
    if OAKCTL_LOGS.is_dir():
        # Saving the log is best effort and must not decide the test result.
        try:
            log_file = oakctl_log_path(example_dir).open(
                "w", encoding="utf-8", buffering=1
            )
        except OSError as error:
            logger.warning("Could not create oakctl log file: %s", error)
    try:
        process = subprocess.Popen(
            [
                "oakctl",
                "app",
                "run",
                "--device",
                device,
                ".",
                "--env",
                "DEPTHAI_TELEMETRY=0",
                "--env",
                f"DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT={os.environ.get('DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT', '10000')}",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
        )
        stdout = process.stdout
        assert stdout is not None
        startup_done = threading.Event()
        started = False

        def read_output():
            nonlocal started
            log_failed = False
            try:
                for line in stdout:
                    clean = redact_oakctl(line, args["device_password"])
                    recent_lines.append(clean.rstrip())
                    if log_file and not log_failed:
                        with log_lock:
                            if not log_file.closed:
                                try:
                                    log_file.write(clean)
                                except OSError as error:
                                    # E.g. disk full: stop saving, keep draining.
                                    log_failed = True
                                    logger.warning(
                                        "Could not write oakctl log file: %s", error
                                    )
                    if not started and "Pipeline started." in line:
                        started = True
                        startup_done.set()
            except (OSError, ValueError) as error:
                logger.error("Could not capture oakctl output: %s", error)
            finally:
                startup_done.set()

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        timed_out = False
        try:
            timeout = args.get("startup_timeout", 300)
            if not startup_done.wait(timeout):
                timed_out = True
                logger.error(f"Timeout waiting for app start after {timeout}s.")
            elif not started:
                # Output ended, so oakctl is exiting; reap it to get its code.
                try:
                    code = process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    code = None
                logger.error("Process exited before app started (code: %s)", code)
            else:
                passed = monitor_app(args, device)
        finally:
            # After a startup timeout the app may still be building or running
            # on the device, so stop it there too. A failed stop is harmless.
            if started or timed_out:
                try:
                    subprocess.run(
                        ["oakctl", "app", "stop", "--device", device, APP_ID],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.STDOUT,
                        timeout=60,
                        check=False,
                    )
                except (OSError, subprocess.TimeoutExpired) as error:
                    logger.error("Could not stop app: %s", error)
            if not started and process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            reader.join(timeout=5)
            if reader.is_alive():
                logger.warning("Timed out draining oakctl output.")
            else:
                stdout.close()
    except Exception as e:
        logger.error(f"Error running app: {e}")
        passed = False
    finally:
        if log_file:
            with log_lock:
                try:
                    log_file.close()
                except OSError as error:
                    logger.warning("Could not close oakctl log file: %s", error)
            if passed:
                try:
                    Path(log_file.name).unlink(missing_ok=True)
                except OSError as error:
                    logger.warning("Could not remove oakctl log file: %s", error)
        log = logger.info if passed else logger.error
        log("Last 10 lines from oakctl app run:")
        for line in recent_lines.copy():
            log("  %s", line)
    return passed


def connect_to_device(device: str, device_password: str):
    """Try to connect to the device by first trying the password method and if that fails trying the direct IP method"""
    connect_timeout = 60
    failed_logs = []

    # First try to connect to device using password
    try:
        result = subprocess.run(
            [
                "oakctl",
                "--password",
                device_password,
                "device",
                "info",
                "--device",
                device,
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=connect_timeout,
        )
        device_info = re.sub(r"\s+", " ", result.stdout.decode().strip())
        logger.debug(f"Connected to device using password: {device_info}")
        return True
    except subprocess.CalledProcessError as e:
        log = "Failed to connect to device using password"
        failed_logs.append(log)
        logger.debug(f"{log}: {e}")
    except subprocess.TimeoutExpired:
        log = f"Timeout ({connect_timeout}s) while trying to connect to device using password."
        failed_logs.append(log)
        logger.debug(log)

    # If this fails then try to connect to specific device ip
    try:
        result = subprocess.run(
            ["oakctl", "--password", device_password, "connect", device],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=connect_timeout,
        )
        device_info = re.sub(r"\s+", " ", result.stdout.decode().strip())
        logger.debug(f"Connected to device using device IP: {device_info}")
        return True
    except subprocess.CalledProcessError as e:
        log = f"Failed to connect to device using IP `{device}`"
        failed_logs.append(log)
        logger.debug(f"{log}: {e}")
    except subprocess.TimeoutExpired:
        log = f"Timeout ({connect_timeout}s) while trying to connect to device using IP `{device}`."
        failed_logs.append(log)
        logger.debug(log)

    logger.error(f"Connection to device failed, logs: {failed_logs}")
    log_device_list()
    return False


def get_app_status(app_id: str, args: Dict, device: str, retries: int = 2):
    try:
        result = subprocess.run(
            [
                "oakctl",
                "--password",
                args["device_password"],
                "app",
                "list",
                "--device",
                device,
                "--format=json",
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        apps = json.loads(result.stdout)
        for app in apps:
            if app.get("container_id") == app_id or app.get("app_id") == app_id:
                return app["status"]
        return None  # App not found
    except subprocess.CalledProcessError as e:
        logger.warning(
            "Failed to query app status (exit code %s).\nstdout:\n%s\nstderr:\n%s",
            e.returncode,
            e.stdout or "<empty>",
            e.stderr or "<empty>",
        )
        log_device_list()
        if retries > 0:
            return get_app_status(app_id, args, device, retries - 1)
        return None
    except Exception as e:
        logger.warning(f"Failed to query app status: {e}")
        return None


def teardown(device: str):
    """Cleans up everything after the test"""
    # Clean up requirements.txt
    if os.path.exists("requirements.txt"):
        os.remove("requirements.txt")
        logger.debug("Deleted requirements.txt")
    if os.path.exists("requirements_old.txt"):
        os.rename("requirements_old.txt", "requirements.txt")
        logger.debug("Renamed requirements_old.txt → requirements.txt")

    # Delete app on device
    try:
        result = subprocess.run(
            ["oakctl", "app", "delete", "--device", device, APP_ID],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        logger.debug(f"App deleted:\n{result.stdout.strip()}")
    except subprocess.CalledProcessError as e:
        logger.error(f"Failed to delete app:\n{e.stderr.strip()}")


if __name__ == "__main__":
    pytest.main([__file__])
