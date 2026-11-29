from __future__ import annotations

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import tomllib
import unittest

from pydantic import ValidationError

from scripts.compatibility.checker import (
    DeviceSnapshot,
    check_compatibility,
    inspect_device,
)
from scripts.compatibility.schema import Compatibility


REFERENCE = Path(__file__).resolve().parents[1] / "reference.toml"


def snapshot(
    identifier: str,
    platform: str,
    capabilities: set[str],
    *,
    unknown: set[str] | None = None,
    sockets: set[str] | None = None,
) -> DeviceSnapshot:
    return DeviceSnapshot(
        id=identifier,
        name="test device",
        platform=platform,
        capabilities=frozenset(capabilities),
        unknown_capabilities=frozenset(unknown or set()),
        camera_sockets=frozenset(sockets or set()),
    )


class SchemaTests(unittest.TestCase):
    def test_reference_file_is_valid(self):
        with REFERENCE.open("rb") as handle:
            spec = Compatibility.model_validate(tomllib.load(handle))
        self.assertEqual(spec.schema_version, "1.0.0")
        self.assertEqual(len(spec.profiles), 2)

    def test_version_and_unknown_keys_are_rejected(self):
        valid = {
            "schema_version": "1.0.0",
            "summary": "test",
            "profiles": [{"mode": "peripheral", "devices": [{"platforms": ["rvc2"]}]}],
        }
        for change in ({"schema_version": "2.0.0"}, {"unexpected": True}):
            with self.subTest(change=change), self.assertRaises(ValidationError):
                Compatibility.model_validate(valid | change)

    def test_invalid_device_counts_and_roles_are_rejected(self):
        base = {"schema_version": "1.0.0", "summary": "test"}
        invalid_profiles = [
            {"mode": "peripheral", "devices": [{"platforms": ["rvc2"], "count": 0}]},
            {
                "mode": "peripheral",
                "devices": [{"platforms": ["rvc2"], "count": {"min": 3, "max": 2}}],
            },
            {
                "mode": "peripheral",
                "devices": [{"platforms": ["rvc2"], "role": "other"}],
            },
            {"mode": "standalone", "devices": [{"platforms": ["rvc2"]}]},
        ]
        for profile in invalid_profiles:
            with self.subTest(profile=profile), self.assertRaises(ValidationError):
                Compatibility.model_validate(base | {"profiles": [profile]})

    def test_validate_all_checks_new_declarations(self):
        script = REFERENCE.parents[2] / "scripts/check_compatibility.py"
        with TemporaryDirectory() as directory:
            declaration = Path(directory) / "compatibility.toml"
            declaration.write_text(REFERENCE.read_text())
            valid = subprocess.run(
                [sys.executable, str(script), "--validate-all"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(valid.returncode, 0, valid.stderr)
            self.assertIn('"files_validated": 1', valid.stdout)

            declaration.write_text('schema_version = "2.0.0"\n')
            invalid = subprocess.run(
                [sys.executable, str(script), "--validate-all"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(invalid.returncode, 2)


class MatchingTests(unittest.TestCase):
    def test_extra_capabilities_and_unused_devices_are_allowed(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "test",
                "profiles": [
                    {
                        "mode": "peripheral",
                        "devices": [
                            {
                                "platforms": ["rvc2"],
                                "requires": ["stereo"],
                                "camera_sockets": ["CAM_B", "CAM_C"],
                            }
                        ],
                    }
                ],
            }
        )
        devices = [
            snapshot(
                "a",
                "rvc2",
                {"stereo", "camera", "imu"},
                sockets={"CAM_A", "CAM_B", "CAM_C"},
            ),
            snapshot("b", "rvc4", {"thermal"}),
        ]
        report = check_compatibility(spec, devices, "peripheral")
        self.assertEqual(report["status"], "compatible")
        self.assertEqual(report["profiles"][0]["devices_by_group"], [["a"]])

    def test_unknown_is_not_treated_as_confirmed(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "UVC",
                "profiles": [
                    {
                        "mode": "standalone",
                        "devices": [
                            {
                                "platforms": ["rvc4"],
                                "requires": ["usb_gadget"],
                            }
                        ],
                    }
                ],
            }
        )
        device = snapshot("a", "rvc4", {"camera"}, unknown={"usb_gadget"})
        self.assertEqual(
            check_compatibility(spec, [device], "standalone")["status"], "unknown"
        )
        self.assertEqual(
            check_compatibility(spec, [device], "peripheral")["status"], "incompatible"
        )

    def test_multi_device_groups_need_distinct_devices_and_obey_platform_mixing(self):
        profile = {
            "mode": "peripheral",
            "platform_mixing": True,
            "devices": [
                {
                    "role": "main",
                    "platforms": ["rvc2", "rvc4"],
                    "requires": ["stereo", "imu"],
                },
                {
                    "role": "other",
                    "platforms": ["rvc2", "rvc4"],
                    "requires": ["camera"],
                },
            ],
        }
        spec = Compatibility.model_validate(
            {"schema_version": "1.0.0", "summary": "test", "profiles": [profile]}
        )
        main = snapshot("main", "rvc2", {"stereo", "imu", "camera"})
        other = snapshot("other", "rvc4", {"camera"})
        self.assertEqual(
            check_compatibility(spec, [main], "peripheral")["status"], "incompatible"
        )
        self.assertEqual(
            check_compatibility(spec, [main, other], "peripheral")["status"],
            "compatible",
        )
        same_platform_spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "test",
                "profiles": [profile | {"platform_mixing": False}],
            }
        )
        self.assertEqual(
            check_compatibility(same_platform_spec, [main, other], "peripheral")[
                "status"
            ],
            "incompatible",
        )

    def test_an_inspection_error_prevents_a_false_incompatible_result(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "test",
                "profiles": [
                    {"mode": "peripheral", "devices": [{"platforms": ["rvc2"]}]}
                ],
            }
        )
        self.assertEqual(
            check_compatibility(spec, [], "peripheral", ["device could not be opened"])[
                "status"
            ],
            "unknown",
        )

        self.assertEqual(
            check_compatibility(spec, [], "standalone", ["device could not be opened"])[
                "status"
            ],
            "incompatible",
        )


class DetectionTests(unittest.TestCase):
    def test_ir_and_focus_are_reported_from_depthai_properties(self):
        class FakeDevice:
            def getConnectedCameraFeatures(self):
                return [
                    SimpleNamespace(
                        socket=SimpleNamespace(name="CAM_A"),
                        sensorName="TEST",
                        supportedTypes=[SimpleNamespace(name="COLOR")],
                        hasAutofocusIC=False,
                    )
                ]

            def getConnectedIMU(self):
                return "NONE"

            def getIrDrivers(self):
                return [("LM3644", 2, 0x63)]

            def getDeviceName(self):
                return "OAK-FFC"

            def getAvailableStereoPairs(self):
                return []

            def isCalibrationAvailable(self):
                return False

            def getDeviceId(self):
                return "test"

            def getPlatform(self):
                return SimpleNamespace(name="RVC2")

        detected = inspect_device(FakeDevice())
        self.assertTrue(
            {"ir", "fixed_focus", "ffc", "color_camera"} <= detected.capabilities
        )
        self.assertNotIn("autofocus", detected.capabilities)
        self.assertEqual(detected.cameras[0]["focus"], "fixed_focus")

        class UnclassifiedCamera(FakeDevice):
            def getConnectedCameraFeatures(self):
                features = super().getConnectedCameraFeatures()
                features[0].supportedTypes = []
                return features

        unclassified = inspect_device(UnclassifiedCamera())
        self.assertIn("camera", unclassified.unknown_capabilities)
        self.assertIn("autofocus", unclassified.unknown_capabilities)
        self.assertNotIn("camera", unclassified.capabilities)


if __name__ == "__main__":
    unittest.main()
