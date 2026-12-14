import pytest
from pathlib import Path
import os
import logging

from constants import STARTUP_TIMEOUT_SECONDS
from example_layout import resolve_example
from standalone_diagnostics import enabled as diagnostics_enabled, requirements_copies

logger = logging.getLogger()
logger.setLevel(logging.INFO)


def pytest_addoption(parser):
    parser.addoption(
        "--root-dir",
        type=Path,
        nargs="+",
        required=True,
        help="One or more paths to directories containing examples (space-separated).",
    )
    parser.addoption(
        "--timeout",
        type=int,
        default=30,
        help="Timeout for script execution (default: 30s).",
    )
    parser.addoption(
        "--startup-timeout",
        type=float,
        default=300,
        help="Frontend app pipeline/HTTP startup deadline in seconds (default: 300).",
    )
    parser.addoption(
        "--frontend-build-timeout",
        type=float,
        default=600,
        help="Deadline for each npm install/build step in seconds (default: 600).",
    )
    parser.addoption(
        "--depthai-version",
        type=str,
        default="",
        help="Specify a depthai version to override requirements.txt.",
    )
    parser.addoption(
        "--depthai-nodes-version",
        type=str,
        default="",
        help="Specify a depthai-nodes version to override requirements.txt. Can be either released version or branch from GH.",
    )
    parser.addoption(
        "--environment-variables",
        type=str,
        help="List of additional environment variables (format: VAR1=VAL1 VAR2=VAL2).",
    )
    parser.addoption(
        "--virtual-display",
        action="store_true",
        help="Enable virtual display (sets DISPLAY=':99'). Only used for peripheral tests.",
    )
    parser.addoption(
        "--platform",
        default="rvc2",
        type=str,
        choices=["rvc2", "rvc4"],
        help="Specify a platform this is tested on (rvc2 or rvc4). Only used for filtering test examples.",
    )
    parser.addoption(
        "--python-version",
        default="3.12",
        type=str,
        choices=["3.10", "3.12", "3.14"],
        help="Specify a python version this is tested with (3.10, 3.12 or 3.14; default: 3.12). Only used for filtering test examples.",
    )
    parser.addoption(
        "--strict-mode",
        default="no",
        type=str,
        choices=["yes", "no"],
        help="If set to 'yes', tests will fail on DepthAI warnings.",
    )
    parser.addoption(
        "--device",
        default="",
        type=str,
        help="Device name, or ID/IP for custom frontend and standalone apps.",
    )
    parser.addoption(
        "--device-password",
        type=str,
        default="",
        help="Specify device password. If testing just peripheral then not required.",
    )

    parser.addoption(
        "--local-static-registry",
        type=str,
        default="",
        help="Local registry that will mirror used images for easier testing",
    )


@pytest.fixture(scope="session")
def test_args(request):
    args = {
        "root_dir": request.config.getoption("--root-dir"),
        "timeout": request.config.getoption("--timeout"),
        "startup_timeout": request.config.getoption("--startup-timeout"),
        "frontend_build_timeout": request.config.getoption("--frontend-build-timeout"),
        "depthai_version": request.config.getoption("--depthai-version"),
        "depthai_nodes_version": request.config.getoption("--depthai-nodes-version"),
        "environment_variables": request.config.getoption("--environment-variables"),
        "virtual_display": request.config.getoption("--virtual-display"),
        "platform": request.config.getoption("--platform"),
        "python_version": request.config.getoption("--python-version"),
        "device_password": request.config.getoption("--device-password"),
        "local_static_registry": request.config.getoption("--local-static-registry"),
        "strict_mode": True
        if request.config.getoption("--strict-mode") == "yes"
        else False,
        "device": request.config.getoption("--device"),
    }

    logger.info(f"Test arguments: {args}")
    return args


@pytest.fixture
def example_test_args(test_args, example_dir):
    args = dict(test_args)

    for example_path, timeout in STARTUP_TIMEOUT_SECONDS.items():
        if example_path in example_dir.as_posix():
            args["startup_timeout"] = timeout
            logger.info(f"startup_timeout argument changed to: {timeout}")
            break

    return args


def pytest_generate_tests(metafunc):
    if "example_dir" in metafunc.fixturenames:
        root_dirs = metafunc.config.getoption("--root-dir")
        exp_dirs = set()  # Use a set to avoid duplicates
        for root_dir in root_dirs:
            for dirpath, dirnames, filenames in os.walk(root_dir):
                dirnames[:] = [
                    name
                    for name in dirnames
                    if name not in ("node_modules", "dist", "__pycache__")
                    and not name.startswith(".")
                ]
                example_dir = Path(dirpath)
                layout = resolve_example(example_dir)
                if (
                    not layout
                    and metafunc.module.__name__ == "test_examples_standalone"
                    and diagnostics_enabled()
                    and any(
                        not (example_dir / path).is_file()
                        for path in requirements_copies(example_dir)
                    )
                ):
                    # An app missing a COPY source must not silently disappear from collection.
                    exp_dirs.add(example_dir)
                if layout:
                    exp_dirs.add(example_dir)
                    if layout.main != example_dir / "main.py" and "backend" in dirnames:
                        dirnames.remove("backend")

        exp_dirs = sorted(exp_dirs)  # Sort for consistency
        metafunc.parametrize("example_dir", exp_dirs, ids=[str(p) for p in exp_dirs])
