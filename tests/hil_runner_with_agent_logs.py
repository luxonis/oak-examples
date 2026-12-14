"""Run hil_runner and collect OAK agent logs on this machine if the test commands fail.

Set OAK_AGENT_LOGS_DIR to the local directory where the logs should be saved.
Without it, this behaves like plain hil_runner.

Logs are collected right after the commands fail, while the testbed is still
reserved and before hil_runner restores camera power and frees the reservation.
"""

import gzip
import logging
import os
import subprocess
import sys
import zlib
from pathlib import Path
from uuid import uuid4

from hil_framework.lib_testbed.tools import hil

logger = logging.getLogger(__name__)


def run_camera(camera, *arguments, timeout=60):
    try:
        subprocess.run(
            [*camera, *arguments],
            check=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except subprocess.TimeoutExpired:
        return f"{arguments[0]} timed out after {timeout}s"
    except subprocess.CalledProcessError as error:
        # The HIL command's output can contain testbed credentials.
        return f"{arguments[0]} exited with status {error.returncode}"
    except OSError as error:
        return str(error)
    return None


def collect_logs(camera, output_dir):
    remote_dir = f"/tmp/oak-examples-agent-logs-{uuid4().hex}"
    error = run_camera(camera, "command", "-c", f"mkdir -m 700 '{remote_dir}'")
    if error is not None:
        return [f"Creating the camera log directory: {error}"]

    logs = (
        (
            "oak-agent.log",
            "journalctl -u oak-agent --no-pager -o short-precise",
            60,
        ),
        (
            "persistent-logs.tar.gz",
            "tar -czf - -C /overlay persistent-logs",
            300,
        ),
    )
    errors = []
    unlock_attempted = False
    try:
        for filename, command, timeout in logs:
            remote_file = f"{remote_dir}/{filename}"
            partial = output_dir / f".{filename}.part"
            error = run_camera(
                camera,
                "command",
                "-c",
                f"{command} > '{remote_file}'",
                timeout=timeout,
            )
            if error is None:
                download = ("scp", "--download", partial.as_posix(), remote_file)
                error = run_camera(camera, *download, timeout=timeout)
                if error is not None and not unlock_attempted:
                    # SCP needs SSH. Try the HIL unlock once if SSH was unavailable.
                    unlock_attempted = True
                    unlock_error = run_camera(camera, "unlock")
                    if unlock_error is not None:
                        errors.append(f"Unlocking camera SSH: {unlock_error}")
                    error = run_camera(camera, *download, timeout=timeout)

            if error is None:
                try:
                    if partial.stat().st_size == 0:
                        raise OSError("SCP downloaded an empty file")
                    if filename.endswith(".tar.gz"):
                        with gzip.open(partial, "rb") as archive:
                            while archive.read(1024 * 1024):
                                pass
                    partial.replace(output_dir / filename)
                except (OSError, EOFError, zlib.error) as download_error:
                    error = str(download_error)

            if error is not None:
                partial.unlink(missing_ok=True)
                errors.append(f"{filename}: {error}")
    finally:
        files = " ".join(f"'{remote_dir}/{filename}'" for filename, _, _ in logs)
        error = run_camera(
            camera, "command", "-c", f"rm -f {files} && rmdir '{remote_dir}'"
        )
        if error is not None:
            errors.append(f"Removing temporary camera files: {error}")

    return errors


def collect_agent_logs(testbed, reservation_name, output_dir):
    """Save the testbed camera's OAK agent logs to output_dir. Never raises."""
    output_dir = Path(output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        # Run the HIL camera CLI from this interpreter, so it doesn't depend on PATH.
        # The CLI accepts "." only for a testbed with exactly one camera.
        camera = [
            sys.executable,
            "-m",
            "hil_framework.lib_testbed.tools.camera",
            "--testbed",
            testbed,
            "--reservation-name",
            reservation_name,
            ".",
        ]
        errors = collect_logs(camera, output_dir)
    except OSError as error:
        errors = [f"Saving device logs: {error}"]

    if errors:
        try:
            (output_dir / "log-collection-errors.log").write_text(
                "\n".join(errors) + "\n", encoding="utf-8"
            )
        except OSError:
            pass
        logger.warning("Some OAK device logs could not be collected.")


def main():
    runner = hil.Hil(parse_and_run=False)
    runner.parse_args()
    output_dir = os.environ.get("OAK_AGENT_LOGS_DIR")
    if not output_dir:
        runner.execute_hil()
        return

    # The list passed to server.ssh() for the user commands. It is the parsed
    # --commands list, unless the Docker manager wraps the commands in a new list.
    test_commands = [runner.args.commands]

    class AgentLogsDockerManager(hil.HilDockerManager):
        def get_docker_command_list(self, *args, **kwargs):
            commands = super().get_docker_command_list(*args, **kwargs)
            test_commands[0] = commands
            return commands

    class AgentLogsWorkspaceSyncManager(hil.WorkspaceSyncManager):
        def check_and_sync_workspace(self, server):
            # The runner calls this after acquiring the reservation and before
            # running the test commands, which go through server.ssh().
            super().check_and_sync_workspace(server)
            run_ssh = server.ssh

            def ssh(*args, **kwargs):
                commands = kwargs.get("commands", args[0] if args else None)
                # HiL can rebuild the SSH command list before passing it to the host.
                command_list = (
                    [commands] if isinstance(commands, str) else commands or []
                )
                matches_diagnostics_run = any(
                    "OAK_STANDALONE_DIAGNOSTICS=1" in command
                    and "tests/run_tests_standalone.sh" in command
                    for command in command_list
                )
                if commands is None or (
                    commands != test_commands[0] and not matches_diagnostics_run
                ):
                    return run_ssh(*args, **kwargs)
                try:
                    result = run_ssh(*args, **kwargs)
                except Exception:
                    collect(server)
                    raise
                if result.returncode != 0:
                    collect(server)
                return result

            server.ssh = ssh

    def collect(server):
        logger.info("Test commands failed, collecting OAK agent logs.")
        collect_agent_logs(
            server.testbed_name, runner.args.reservation_name, Path(output_dir)
        )

    originals = (hil.HilDockerManager, hil.WorkspaceSyncManager)
    try:
        hil.HilDockerManager = AgentLogsDockerManager
        hil.WorkspaceSyncManager = AgentLogsWorkspaceSyncManager
        runner.execute_hil()
    finally:
        hil.HilDockerManager, hil.WorkspaceSyncManager = originals


if __name__ == "__main__":
    main()
