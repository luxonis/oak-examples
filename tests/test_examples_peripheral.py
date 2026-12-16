import os
import subprocess
import shutil
import sys
import pytest
import time
from collections import deque
from contextlib import ExitStack
import threading
from pathlib import Path
from venv import EnvBuilder
import logging
from typing import Optional, Dict, List

from utils import is_valid
from example_layout import resolve_example
from peripheral_frontend import (
    build_frontend,
    check_frontend,
    check_frontend_ports,
    stop_process_tree,
    temporary_directory,
    wait_for_free_ports,
)
from constants import KNOWN_FAILING, IGNORED_WARNINGS


logger = logging.getLogger()
logging.basicConfig(level=logging.INFO)


def test_example_runs_in_peripheral(example_dir, example_test_args):
    """Tests pipeline runnability and custom frontend build/HTTP serving."""
    test_args = example_test_args
    example_dir = example_dir.resolve()

    success, reason = is_valid(
        example_dir=example_dir,
        known_failing_examples=KNOWN_FAILING,
        desired_mode="peripheral",
        desired_platform=test_args["platform"],
        desired_py=test_args["python_version"],
        desired_dai=test_args["depthai_version"],
    )
    if not success:
        pytest.skip(f"Skipping {example_dir}: {reason}")

    # Time that device is waiting before timing out, set for RVC4 tests
    os.environ["DEPTHAI_SEARCH_TIMEOUT"] = "30000"

    if test_args["virtual_display"]:
        setup_virtual_display()

    layout = resolve_example(example_dir)
    assert layout is not None, f"No compatible example layout: {example_dir}"

    with ExitStack() as stack:
        dist = None
        if layout.frontend:
            check_frontend_ports()
            dist = stack.enter_context(
                build_frontend(
                    layout.frontend,
                    test_args["frontend_build_timeout"],
                )
            )
        venv_dir = Path(
            stack.enter_context(temporary_directory(prefix="oak-test-venv-"))
        )
        env_exe = venv_dir / (
            "Scripts/python.exe" if os.name == "nt" else "bin/python3"
        )
        setup_virtual_env(
            venv_dir=venv_dir,
            requirements_path=layout.requirements,
            depthai_version=test_args["depthai_version"],
            depthai_nodes_version=test_args["depthai_nodes_version"],
        )
        time.sleep(10)  # to stabilize device
        success = run_example(
            env_exe=env_exe,
            example_dir=example_dir,
            args=test_args,
            main_script=layout.main,
            frontend_dist=dist,
        )
        assert success, f"Test failed for {example_dir}"


def setup_virtual_display():
    logger.debug("Ensuring virtual display is set up...")
    result = subprocess.run(
        ["pgrep", "-f", "Xvfb :99"], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    if result.returncode != 0:
        logger.debug("Starting virtual display...")
        result = subprocess.run(
            ["which", "Xvfb"], stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        if result.returncode != 0:
            logger.error(
                "Xvfb is not installed on this machine. Please install it and try again."
            )
            sys.exit(1)
        subprocess.Popen(
            ["Xvfb", ":99", "-screen", "0", "1920x1080x24"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )


def setup_virtual_env(
    venv_dir: Path,
    requirements_path: Path,
    depthai_version: Optional[str],
    depthai_nodes_version: Optional[str],
):
    """Creates and sets up a virtual environment with the required dependencies."""
    logger.info(
        "Installing Python requirements from %s into a fresh environment.",
        requirements_path,
    )
    EnvBuilder(clear=True, with_pip=True).create(venv_dir)

    if os.name == "nt":
        # Windows
        env_exe = venv_dir / "Scripts" / "python.exe"
    else:
        # POSIX (Linux/macOS)
        env_exe = venv_dir / "bin" / "python3"

    # Read original requirements
    with open(requirements_path, "r") as f:
        requirements_text = f.read()

    # Check if depthai or depthai-nodes are in the original requirements
    install_depthai_nodes = "depthai-nodes" in requirements_text
    install_depthai = "depthai" in requirements_text

    try:
        # Step 1: Install all base requirements (ignoring version constraints)
        subprocess.run(
            [
                env_exe,
                "-m",
                "pip",
                "install",
                "-r",
                str(requirements_path),
                "--timeout=300",
            ],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

        # Step 2: Conditionally override with specific depthai-nodes version
        if install_depthai_nodes and depthai_nodes_version:
            logger.debug(
                f"Trying to install specific depthai-nodes version: {depthai_nodes_version}"
            )
            subprocess.run(
                [
                    env_exe,
                    "-m",
                    "pip",
                    "install",
                    f"depthai-nodes=={depthai_nodes_version}",
                    "--timeout=300",
                ],
                check=True,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        # Step 3: Conditionally override with specific depthai version
        if install_depthai and depthai_version:
            logger.debug(
                f"Trying to install specific depthai version: {depthai_version}"
            )
            subprocess.run(
                [
                    env_exe,
                    "-m",
                    "pip",
                    "install",
                    "-U",
                    "--prefer-binary",
                    "--extra-index-url",
                    "https://artifacts.luxonis.com/artifactory/luxonis-python-release-local",
                    "--extra-index-url",
                    "https://artifacts.luxonis.com/artifactory/luxonis-python-snapshot-local",
                    f"depthai=={depthai_version}",
                    "--timeout=300",
                ],
                check=True,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )

        logger.debug(f"Installed packages:\n{get_installed_packages(env_exe)}")

    except subprocess.CalledProcessError as e:
        shutil.rmtree(venv_dir)
        pytest.fail(
            f"Failed to install dependencies for {venv_dir.parent} "
            f"(command: {' '.join(str(c) for c in e.cmd[-2:])}): {e.stderr or e.stdout}"
        )


def run_example(
    env_exe: Path,
    example_dir: Path,
    args: Dict,
    max_retries: int = 3,
    main_script: Optional[Path] = None,
    frontend_dist: Optional[Path] = None,
):
    """Run an example, waiting for pipeline and HTTP readiness for custom frontends."""
    env = os.environ.copy()
    if args["environment_variables"]:
        env.update(
            dict(item.split("=", 1) for item in args["environment_variables"].split())
        )
    env["PATH"] = str(env_exe.parent) + os.pathsep + env.get("PATH", "")
    env["DEPTHAI_TELEMETRY"] = "0"
    # Default Zoo health checks to 10 seconds (milliseconds), preserving overrides.
    env.setdefault("DEPTHAI_ZOO_INTERNET_CHECK_TIMEOUT", "10000")
    if args["virtual_display"]:
        env["DISPLAY"] = ":99"
    if args["device"] and not frontend_dist:
        env["DEPTHAI_DEVICE_NAME_LIST"] = args["device"]
    command = [str(env_exe), "-u", str(main_script or example_dir / "main.py")]
    if frontend_dist:
        command.extend(["--frontend-dir", str(frontend_dist)])
        if args["device"]:
            command.extend(["--device", args["device"]])
            env.pop("DEPTHAI_DEVICE_NAME_LIST", None)
        # The peripheral process owns static serving; do not inherit container routing.
        env.pop("OAKAPP_STATIC_FRONTEND_PORT", None)
        env.pop("OAKAPP_STATIC_FRONTEND_PATH", None)

    for attempt in range(1, max_retries + 1):
        wait_for_free_ports()
        if frontend_dist:
            check_frontend_ports()
        process = subprocess.Popen(
            command,
            cwd=example_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            env=env,
            start_new_session=os.name != "nt",
        )
        output = deque(maxlen=200)
        warnings = []
        started = threading.Event()

        def read_output():
            for line in process.stdout:
                output.append(line)
                logger.info("%s: %s", example_dir.name, line.rstrip())
                warnings.extend(filter_warnings([line], IGNORED_WARNINGS))
                if "Pipeline started." in line:
                    started.set()

        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        try:
            success = monitor_example(process, started, args, frontend_dist)
        finally:
            stop_process_tree(process)
            reader.join(timeout=5)
            if not reader.is_alive():
                process.stdout.close()
        if success:
            if args["strict_mode"] and warnings:
                logger.error("Unexpected DepthAI warnings: %s", warnings)
                return False
            return True
        if attempt < max_retries and any(
            "No internet connection available." in line
            or "There was an error while sending a request to the Hub" in line
            for line in output
        ):
            logger.warning("Retrying after a Hub network error (attempt %d).", attempt)
            time.sleep(5)
            continue
        return False
    return False


def monitor_example(process, started, args, frontend_dist):
    """Require readiness before measuring the requested run duration."""
    startup_deadline = time.monotonic() + args.get("startup_timeout", 300)
    run_deadline = None if frontend_dist else time.monotonic() + args["timeout"]
    last_http_error = "Pipeline started. has not been logged."
    while True:
        if process.poll() is not None:
            logger.error("Example exited early (exit code %s).", process.returncode)
            return False
        now = time.monotonic()
        if run_deadline is None:
            if now >= startup_deadline:
                logger.error("Startup timed out: %s", last_http_error)
                return False
            if started.is_set():
                try:
                    check_frontend(
                        frontend_dist, timeout=min(10, startup_deadline - now)
                    )
                except (OSError, RuntimeError) as error:
                    logger.info("Waiting for frontend HTTP readiness: %s", error)
                    last_http_error = str(error)
                else:
                    logger.info(
                        "Pipeline and frontend ready; monitoring for %ss.",
                        args["timeout"],
                    )
                    run_deadline = time.monotonic() + args["timeout"]
        elif now >= run_deadline:
            if frontend_dist:
                try:
                    check_frontend(frontend_dist)
                except (OSError, RuntimeError) as error:
                    logger.error("Frontend failed during the run: %s", error)
                    return False
            if process.poll() is not None:
                logger.error("Example exited during final readiness check.")
                return False
            logger.info("Example ran successfully for %ss.", args["timeout"])
            return True
        time.sleep(0.2)


def filter_warnings(output: List[str], ignored_warnings: List[str]):
    """Filter out warnings that are from DAI and shouldn't be ignored"""
    dai_warnings = [
        line for line in output if "[warning]" in line or "DeprecationWarning" in line
    ]
    unexpected = []
    for line in dai_warnings:
        if not any(ignored in line for ignored in ignored_warnings):
            unexpected.append(line)

    return unexpected


def get_installed_packages(env_exe: Path):
    """Returns the list of installed packages in the virtual environment."""
    return subprocess.check_output([env_exe, "-m", "pip", "freeze"], text=True)


if __name__ == "__main__":
    pytest.main([__file__])
