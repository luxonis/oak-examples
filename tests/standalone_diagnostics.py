"""Record requirements metadata and device state without reading file contents into CI logs."""

import hashlib
import logging
import os
from pathlib import PurePosixPath
import shlex
import subprocess
import tomllib

logger = logging.getLogger(__name__)


def enabled():
    return os.environ.get("OAK_STANDALONE_DIAGNOSTICS") == "1"


def requirements_copies(example_dir):
    config_path = example_dir / "oakapp.toml"
    if not config_path.is_file():
        return {}
    with config_path.open("rb") as stream:
        config = tomllib.load(stream)

    copies = {}
    for phase in ("prepare_container", "prepare_build_container"):
        for step in config.get(phase, []):
            if isinstance(step, dict) and step.get("type") == "COPY":
                source = PurePosixPath(step["source"])
                if source.name.startswith("requirements") and source.suffix == ".txt":
                    copies[source] = PurePosixPath("/app") / step["target"]
    return copies


def check_host_requirements(example_dir, paths, phase):
    for path in sorted(paths):
        file = example_dir / path
        assert file.is_file(), f"Requirements missing on the HiL host ({phase}): {file}"
        content = file.read_bytes()
        logger.info(
            "HiL host requirements (%s): %s bytes=%d sha256=%s",
            phase,
            file,
            len(content),
            hashlib.sha256(content).hexdigest(),
        )


def adb_device(serial):
    result = subprocess.run(
        ["adb", "devices"], capture_output=True, text=True, check=True, timeout=10
    )
    devices = [
        line.split()[0]
        for line in result.stdout.splitlines()
        if line.split()[1:2] == ["device"]
    ]
    match = next(
        (device for device in devices if device.casefold() == serial.casefold()), None
    )
    if match is None and len(devices) == 1:
        return devices[0]
    return match


def dump_device_state(serial, sources, targets, started):
    """Snapshot the staging area and requirements paths before the next app sync."""
    source_args = " ".join(shlex.quote(str(path)) for path in sorted(sources))
    target_args = " ".join(
        shlex.quote(str(path).lstrip("/")) for path in sorted(targets)
    )
    script = f"""
inspect() {{
    if [ -f "$1" ]; then
        ls -l "$1"
        sha256sum "$1"
    else
        printf 'missing %s\\n' "$1"
    fi
}}
for root in /overlay/oak-agent /data/oak-agent; do
    [ -d "$root" ] || continue
    for source in {source_args}; do
        inspect "$root/rsync/develop/$source"
    done
    for layer in "$root"/containers/containers/*/upper "$root"/containers/containers/*/merged; do
        [ -d "$layer/app" ] || continue
        for target in {target_args}; do
            inspect "$layer/$target"
        done
    done
done
printf '\\nRecent oak-agent COPY and file-sync messages\\n'
journalctl -u oak-agent --since '@{started}' --no-pager -o short-precise |
    grep -Ei '((Executing|Processing) COPY: .*requirements[^ /]*\\.txt|file.sync receiver|finished downloading files)' |
    tail -n 100
"""
    try:
        device = adb_device(serial)
        if device is None:
            logger.warning(
                "Cannot collect standalone diagnostics: no matching ADB device"
            )
            return
        result = subprocess.run(
            ["adb", "-s", device, "shell", script],
            capture_output=True,
            text=True,
            timeout=30,
        )
        logger.warning(
            "Device requirements snapshot (adb exit %d):\\n%s%s",
            result.returncode,
            result.stdout,
            result.stderr,
        )
    except (OSError, subprocess.SubprocessError) as error:
        logger.warning("Cannot collect standalone diagnostics: %s", error)
