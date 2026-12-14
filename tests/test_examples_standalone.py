import os
import subprocess
import shutil
import pytest
import time
import sys
from pathlib import Path
from collections import deque
import logging
import threading
import queue
import re
import json
from typing import Optional, Dict

from utils import (
    adjust_requirements,
    is_valid,
    change_and_restore_dir,
    local_base_image,
)
from constants import KNOWN_FAILING
from example_layout import resolve_example
from standalone_diagnostics import (
    check_host_requirements,
    dump_device_state,
    enabled as diagnostics_enabled,
    requirements_copies,
)

logger = logging.getLogger()
logging.basicConfig(level=logging.INFO)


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

    copies = requirements_copies(example_dir) if diagnostics_enabled() else {}
    if copies:
        check_host_requirements(example_dir, copies, "after workspace sync")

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

    sources = set(copies)
    if diagnostics_enabled():
        sources.add(layout.requirements.relative_to(example_dir))
        check_host_requirements(example_dir, sources, "before setup")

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
        if diagnostics_enabled():
            sources.add(Path("requirements.txt"))
            check_host_requirements(example_dir, sources, "before oakctl")
        started = int(time.time())
        success = run_example(
            example_dir=example_dir, args=example_test_args, device=device
        )
        if not success and diagnostics_enabled():
            targets = set(copies.values())
            targets.update(Path("/app") / path for path in sources)
            dump_device_state(device, sources, targets, started)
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


def enqueue_output(out, q):
    try:
        for line in iter(out.readline, ""):
            logger.debug(f"read line: {line}")
            q.put(line)
    except ValueError as e:
        # This happens if 'out' is closed while reading.
        logger.error(f"Could not read from output: {e}")
        pass
    finally:
        try:
            out.close()
        except Exception:
            pass  # Ignore if already closed


def run_example(example_dir: Path, args: Dict, device: str) -> bool:
    oakctl_path = shutil.which("oakctl")
    assert oakctl_path is not None, "'oakctl' command is not available in PATH"

    if not connect_to_device(device=device, device_password=args["device_password"]):
        return False

    run_duration = args.get("timeout")
    # If setup takes too long, fail the test. Some apps can override this.
    startup_timeout = args.get("startup_timeout", 60 * 5)
    try:
        logger.debug(f"Installing {example_dir} app")

        popen_kwargs = {
            "stdout": subprocess.PIPE,
            "stderr": subprocess.STDOUT,
            "text": True,
            "bufsize": 1,
        }

        # Windows encoding fixes
        if sys.platform.startswith("win"):
            popen_kwargs["encoding"] = "utf-8"
            popen_kwargs["errors"] = "replace"

        # Set the variable inside the device's app container.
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
                # Forward an explicit timeout or default to 10 seconds (milliseconds).
                "--env",
                f"DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT={os.environ.get('DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT', '10000')}",
            ],
            **popen_kwargs,
        )
        app_started = False
        start_time = None
        signal_start = time.time()
        recent_lines = deque(maxlen=10)
        for line in process.stdout:
            line = line.strip()
            recent_lines.append(line)

            # Detect app start trigger only after Pipeline.start() returns successfully.
            if "Pipeline started." in line:
                app_started = True
                start_time = time.time()
                logger.info("App start detected. Starting run timer.")
                break

            # Timeout waiting for app to start
            if time.time() - signal_start > startup_timeout:
                process.terminate()
                logger.error(f"Timeout waiting for app start after {startup_timeout}s.")
                break

        if not app_started:
            logger.error(
                f"Process exited before app started (code: {process.returncode})"
            )
            logger.error("Last 10 log lines from device:")
            for log_line in recent_lines:
                logger.error(f"  {log_line}")
            return False

        # Setup threading to keep reading app outputs
        q = queue.Queue()
        t = threading.Thread(
            target=enqueue_output, args=(process.stdout, q), daemon=True
        )
        t.start()

        passed = True
        recent_lines = deque(maxlen=10)
        while True and app_started:
            try:
                line = q.get_nowait().strip()
                recent_lines.append(line)
            except queue.Empty:
                pass

            status = get_app_status(APP_ID, args, device)
            # When app has started, check if it exited early
            if status != "running":
                logger.error(
                    f"App status switched to '{status}' after {time.time() - start_time:.2f}s but should run for {run_duration}s."
                )
                passed = False
                break

            if time.time() - start_time >= run_duration:
                logger.info(f"App ran for {run_duration} seconds successfully.")
                break

            time.sleep(1)

        logger.info("Last 10 log lines from device:")
        for log_line in recent_lines:
            logger.info(f"  {log_line}")
        # Clean up process
        process = subprocess.Popen(
            ["oakctl", "app", "stop", "--device", device, APP_ID], **popen_kwargs
        )
        try:
            process.wait(timeout=60)
        except subprocess.TimeoutExpired:
            logger.error(f"Timeout waiting for app stop after {run_duration}s.")
            process.kill()

        if passed:
            return True
        else:
            return False

    except Exception as e:
        logger.error(f"Error running app: {e}")
        return False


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
