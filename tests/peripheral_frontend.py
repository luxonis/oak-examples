"""Build isolated frontends and verify the static files served by an example."""

import logging
import os
import shutil
import signal
import socket
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote
from urllib.request import ProxyHandler, build_opener

logger = logging.getLogger(__name__)
FRONTEND_URL = "http://127.0.0.1:8082"


@contextmanager
def temporary_directory(prefix):
    """Remove test files, allowing Windows time to release file locks."""
    directory = TemporaryDirectory(prefix=prefix)
    try:
        yield directory.name
    finally:
        deadline = time.monotonic() + 30
        while True:
            try:
                directory.cleanup()
                break
            except PermissionError:
                if os.name != "nt" or time.monotonic() >= deadline:
                    raise
                logger.debug("Waiting for Windows to release %s", directory.name)
                time.sleep(0.25)


def stop_process_tree(process):
    """Stop the subprocess and its descendants, including build workers."""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=30)


def run_build(command, cwd, timeout):
    logger.info("Frontend build: %s", " ".join(command))
    process = subprocess.Popen(
        command,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=os.name != "nt",
    )
    try:
        output, _ = process.communicate(timeout=timeout)
        logger.info("%s", output)
        if process.returncode:
            raise RuntimeError(
                f"Frontend build failed ({process.returncode}): {command}"
            )
    except subprocess.TimeoutExpired:
        stop_process_tree(process)
        output, _ = process.communicate(timeout=30)
        logger.error("%s", output)
        raise RuntimeError(f"Frontend build timed out after {timeout}s: {command}")
    finally:
        if process.poll() is None:
            stop_process_tree(process)


@contextmanager
def build_frontend(source: Path, timeout: float):
    """Build a fresh npm frontend without modifying the working tree."""
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        raise RuntimeError("Frontend tests require Node.js 22+ and npm on PATH.")
    version = subprocess.check_output([node, "--version"], text=True).strip()
    if int(version.lstrip("v").split(".")[0]) < 22:
        raise RuntimeError(f"Frontend tests require Node.js 22+; found {version}.")
    logger.info("Building %s with Node.js %s", source, version)
    with temporary_directory(prefix="oak-frontend-") as directory:
        frontend = Path(directory) / "frontend"
        shutil.copytree(
            source,
            frontend,
            ignore=shutil.ignore_patterns(
                "node_modules",
                "dist",
                ".git",
                ".vite",
            ),
        )
        run_build([npm, "ci", "--no-audit", "--no-fund"], frontend, timeout)
        run_build([npm, "run", "build"], frontend, timeout)
        dist = frontend / "dist"
        if not (dist / "index.html").is_file():
            raise RuntimeError("Frontend build did not produce dist/index.html.")
        yield dist


def check_frontend(dist: Path, timeout: float = 10):
    """Require the page and every built asset to match the fresh build."""
    deadline = time.monotonic() + timeout
    opener = build_opener(ProxyHandler({}))
    if not (dist / "index.html").is_file():
        raise RuntimeError("Frontend build is missing index.html.")
    files = [p for p in dist.rglob("*") if p.is_file()]
    for path in files:
        relative = path.relative_to(dist).as_posix()
        url = FRONTEND_URL + (
            "/" if relative == "index.html" else "/" + quote(relative)
        )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Frontend HTTP verification timed out.")
        with opener.open(url, timeout=remaining) as response:
            if response.status != 200 or response.read() != path.read_bytes():
                raise RuntimeError(f"Frontend content mismatch: {relative}")
    logger.info(
        "Frontend HTTP verified: index.html and %d assets at %s",
        len(files) - 1,
        FRONTEND_URL,
    )


def check_frontend_ports():
    """Fail before launch if another app could satisfy the readiness checks."""
    for port in (8082, 8765):
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as error:
                raise RuntimeError(
                    f"Port {port} is occupied; stop the other app before testing."
                ) from error


def port_is_free(port):
    with socket.socket() as sock:
        try:
            sock.bind(("", port))
        except OSError:
            return False
    return True


def wait_for_free_ports(ports=(8082, 8765), timeout: float = 70):
    start = time.monotonic()
    while busy := [port for port in ports if not port_is_free(port)]:
        if time.monotonic() - start >= timeout:
            logger.warning("Ports %s are still in use after %ss.", busy, timeout)
            return
        time.sleep(1)
    if (waited := time.monotonic() - start) >= 1:
        logger.info("Waited %.0fs for ports %s to be released.", waited, list(ports))
