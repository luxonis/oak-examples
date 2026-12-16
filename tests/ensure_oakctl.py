"""Verify the oakctl binary used by the standalone test runner."""

import argparse
import logging
import os
import re
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile

PUBLIC_RELEASES = "https://oakctl-releases.luxonis.com"
logger = logging.getLogger(__name__)


def requested_version() -> str:
    version = os.environ.get("OAKCTL_VERSION", "").strip()
    if not version or version == "latest":
        with urlopen(f"{PUBLIC_RELEASES}/version", timeout=15) as response:
            version = response.read().decode().strip()
        if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise ValueError(f"Invalid public oakctl release: {version!r}")
    return version


def installed_version() -> str:
    version = subprocess.check_output(["oakctl", "version"], text=True).strip()
    if not version:
        raise ValueError("oakctl version returned no version")
    logger.info("oakctl version: %s", version)
    return version


def install_windows(version: str) -> None:
    # A Windows self-update can succeed while leaving the nightly active.
    directory = Path(os.environ["OAKCTL_DATA_DIR"])
    directory.mkdir(parents=True, exist_ok=True)
    release = f"{PUBLIC_RELEASES}/data/{version}/windows_x86_64"
    logger.info("Installing oakctl in %s", directory)
    with urlopen(f"{release}/oakctl.exe", timeout=60) as response:
        (directory / "oakctl.exe").write_bytes(response.read())
    with urlopen(f"{release}/data.zip", timeout=60) as response:
        with ZipFile(BytesIO(response.read())) as archive:
            archive.extractall(directory)


def ensure_oakctl(installer: str | None = None) -> None:
    if os.environ.get("EXTERNALLY_MANAGED_OAK_ARTIFACTS") == "true":
        logger.info("Using externally managed oakctl")
        installed_version()
        return

    expected = requested_version()
    logger.info("Required oakctl version: %s", expected)
    env = {**os.environ, "OAKCTL_RELEASES_URL": PUBLIC_RELEASES}
    if sys.platform == "win32":
        install_windows(expected)
    elif installer:
        # Docker starts without oakctl. Install into the writable layer.
        env["VERSION"] = expected
        command = ["bash", installer, "--no-modify-path", "--skip-usbd", "--skip-udev"]
        subprocess.run(command, check=True, env=env)
    elif installed_version() != expected:
        # A shared testbed may have a nightly build. Request the exact release.
        command = ["oakctl", "self-update", "--version", expected, "--skip-usbd"]
        subprocess.run(command, check=True, env=env)

    actual = installed_version()
    if actual != expected:
        raise ValueError(f"Expected oakctl {expected} after update, found {actual}")

    if not installer:
        # --skip-usbd does not stop an existing service.
        logger.info("Disabling oakctl USB internet sharing on the test host")
        command = ["oakctl", "usbd", "disable"]
        if sys.platform != "win32":
            command = ["sudo", "-n", *command]
        subprocess.run(command, check=True, timeout=120)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installer", help="Path to the Linux installer in Docker")
    args = parser.parse_args()
    try:
        ensure_oakctl(args.installer)
    except (OSError, BadZipFile, ValueError, subprocess.SubprocessError) as error:
        sys.exit(f"oakctl setup failed: {error}")
