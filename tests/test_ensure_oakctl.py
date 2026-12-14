"""Standalone runner checks without a device, network or installed oakctl."""

import io
import os
import subprocess
import unittest
from unittest.mock import patch

import ensure_oakctl as runner

NIGHTLY = "26.12.12-ci-210428-faf65324"


class OakctlSetupTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}, clear=True))
        self.fetch = self.enterContext(patch.object(runner, "urlopen"))
        self.fetch.return_value = io.BytesIO(b"0.32.0\n")
        self.version = self.enterContext(patch.object(subprocess, "check_output"))
        self.update = self.enterContext(patch.object(subprocess, "run"))

    def test_replace_nightly_with_public_version(self):
        os.environ["OAKCTL_RELEASES_URL"] = "https://example.invalid"
        self.version.side_effect = [NIGHTLY, "0.32.0\r\n"]
        runner.ensure_oakctl()
        self.fetch.assert_called_once_with(
            "https://oakctl-releases.luxonis.com/version", timeout=15
        )
        self.update.assert_called_once_with(
            ["oakctl", "self-update", "--version", "0.32.0", "--skip-usbd"],
            check=True,
            env={"OAKCTL_RELEASES_URL": "https://oakctl-releases.luxonis.com"},
        )
        self.assertEqual(self.version.call_count, 2)

    def test_explicit_pin_bypasses_lookup(self):
        os.environ["OAKCTL_VERSION"] = "0.31.1"
        self.version.side_effect = ["0.32.0", "0.31.1"]
        runner.ensure_oakctl()
        self.fetch.assert_not_called()
        self.assertEqual(self.update.call_args.args[0][3], "0.31.1")

    def test_docker_installs_exact_release_and_checks_result(self):
        self.version.return_value = NIGHTLY
        with self.assertRaisesRegex(ValueError, "Expected oakctl 0.32.0"):
            runner.ensure_oakctl("/tmp/installer.sh")
        self.assertEqual(self.update.call_args.kwargs["env"]["VERSION"], "0.32.0")
        self.assertEqual(
            self.update.call_args.args[0],
            [
                "bash",
                "/tmp/installer.sh",
                "--no-modify-path",
                "--skip-usbd",
                "--skip-udev",
            ],
        )

    def test_missing_binary_stops_setup(self):
        self.version.side_effect = FileNotFoundError("oakctl")
        with self.assertRaises(FileNotFoundError):
            runner.ensure_oakctl()
        self.update.assert_not_called()

    def test_matching_version_needs_no_update(self):
        self.version.return_value = "0.32.0"
        runner.ensure_oakctl()
        self.update.assert_not_called()

    def test_failed_or_invalid_lookup_stops_setup(self):
        self.fetch.side_effect = [
            TimeoutError(),
            io.BytesIO(b""),
            io.BytesIO(NIGHTLY.encode()),
        ]
        for error in (TimeoutError, ValueError, ValueError):
            with self.assertRaises(error):
                runner.ensure_oakctl()
        self.update.assert_not_called()

    def test_failed_update_stops_setup(self):
        self.version.return_value = NIGHTLY
        self.update.side_effect = subprocess.CalledProcessError(1, "oakctl")
        with self.assertRaises(subprocess.CalledProcessError):
            runner.ensure_oakctl()

    def test_successful_update_with_wrong_binary_stops_setup(self):
        self.version.return_value = NIGHTLY
        with self.assertRaisesRegex(ValueError, "Expected oakctl 0.32.0"):
            runner.ensure_oakctl()

    def test_external_artifacts_are_only_inspected(self):
        os.environ.update(
            EXTERNALLY_MANAGED_OAK_ARTIFACTS="true", OAKCTL_VERSION="0.31.1"
        )
        self.version.return_value = NIGHTLY
        runner.ensure_oakctl()
        self.version.assert_called_once()
        self.fetch.assert_not_called()
        self.update.assert_not_called()
