from __future__ import annotations

import subprocess
import sys
import tomllib
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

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
    cameras: tuple[dict, ...] = (),
) -> DeviceSnapshot:
    return DeviceSnapshot(
        id=identifier,
        name="test device",
        platform=platform,
        capabilities=frozenset(capabilities),
        unknown_capabilities=frozenset(unknown or set()),
        camera_sockets=frozenset(sockets or set()),
        cameras=cameras,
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

    def test_new_constraints_reject_contradictions_and_nonlocal_socket_capabilities(
        self,
    ):
        base = {"schema_version": "1.0.0", "summary": "test"}
        invalid_groups = [
            {"requires_any": ["stereo", "stereo"]},
            {"requires": ["imu"], "requires_none": ["imu"]},
            {"requires_any": ["stereo"], "requires_none": ["stereo"]},
            {"optional": ["imu"], "requires": ["imu"]},
            {"socket_requirements": [{"socket": "CAM_A", "requires": []}]},
            {"socket_requirements": [{"socket": "CAM_A", "requires": ["imu"]}]},
            {
                "socket_requirements": [
                    {"socket": "CAM_A", "requires": ["autofocus"]},
                    {"socket": "CAM_A", "requires": ["color_camera"]},
                ]
            },
            {
                "socket_requirements": [{"socket": "CAM_A", "requires": ["tof"]}],
                "requires_none": ["tof"],
            },
        ]
        for group in invalid_groups:
            with self.subTest(group=group), self.assertRaises(ValidationError):
                Compatibility.model_validate(
                    base
                    | {
                        "profiles": [
                            {
                                "mode": "peripheral",
                                "devices": [{"platforms": ["rvc2"], **group}],
                            }
                        ]
                    }
                )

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

            declaration.write_text(
                'schema_version = "1.0.0"\n'
                'summary = "New constraints"\n'
                "[[profiles]]\n"
                'mode = "peripheral"\n'
                "[[profiles.devices]]\n"
                'platforms = ["rvc2"]\n'
                'requires_any = ["stereo", "tof"]\n'
                'requires_none = ["thermal"]\n'
                'optional = ["imu"]\n'
                'socket_requirements = [{ socket = "CAM_A", requires = ["autofocus"] }]\n'
            )
            new_valid = subprocess.run(
                [sys.executable, str(script), "--validate-all"],
                cwd=directory,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(new_valid.returncode, 0, new_valid.stderr)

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

    def test_any_none_and_optional_are_evaluated_independently(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "test",
                "profiles": [
                    {
                        "mode": "peripheral",
                        "devices": [
                            {
                                "platforms": ["rvc2", "rvc4"],
                                "requires": ["color_camera"],
                                "requires_any": ["stereo", "tof"],
                                "requires_none": ["thermal"],
                                "optional": ["imu", "ir"],
                            }
                        ],
                    }
                ],
            }
        )
        tof = snapshot(
            "tof-device",
            "rvc4",
            {"color_camera", "tof", "ir"},
            unknown={"imu"},
        )
        report = check_compatibility(spec, [tof], "peripheral")
        self.assertEqual(report["status"], "compatible")
        self.assertEqual(
            report["profiles"][0]["optional_capabilities"][0]["capabilities"],
            {"imu": "unknown", "ir": "present"},
        )
        stereo = snapshot("stereo-device", "rvc2", {"color_camera", "stereo"})
        stereo_report = check_compatibility(spec, [stereo], "peripheral")
        self.assertEqual(stereo_report["status"], "compatible")
        self.assertEqual(
            stereo_report["profiles"][0]["optional_capabilities"][0]["capabilities"],
            {"imu": "absent", "ir": "absent"},
        )
        self.assertEqual(
            check_compatibility(
                spec, [snapshot("no-depth", "rvc4", {"color_camera"})], "peripheral"
            )["status"],
            "incompatible",
        )
        self.assertEqual(
            check_compatibility(
                spec,
                [
                    snapshot("color-only", "rvc4", {"color_camera"}),
                    snapshot("tof-only", "rvc4", {"tof"}),
                ],
                "peripheral",
            )["status"],
            "incompatible",
        )
        self.assertEqual(
            check_compatibility(
                spec,
                [snapshot("maybe-depth", "rvc4", {"color_camera"}, unknown={"tof"})],
                "peripheral",
            )["status"],
            "unknown",
        )
        self.assertEqual(
            check_compatibility(
                spec,
                [snapshot("thermal", "rvc4", {"color_camera", "stereo", "thermal"})],
                "peripheral",
            )["status"],
            "incompatible",
        )
        self.assertEqual(
            check_compatibility(
                spec,
                [
                    snapshot(
                        "maybe-thermal",
                        "rvc4",
                        {"color_camera", "stereo"},
                        unknown={"thermal"},
                    )
                ],
                "peripheral",
            )["status"],
            "unknown",
        )

    def test_forbidden_unknown_cannot_satisfy_requires_any(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "Thermal or USB host, with USB host forbidden",
                "profiles": [
                    {
                        "mode": "peripheral",
                        "devices": [
                            {
                                "platforms": ["rvc4"],
                                "requires_any": ["thermal", "usb_host"],
                                "requires_none": ["usb_host"],
                            }
                        ],
                    }
                ],
            }
        )
        for capabilities, unknown, expected in (
            (set(), {"usb_host"}, "incompatible"),
            ({"thermal"}, {"usb_host"}, "unknown"),
            (set(), {"thermal", "usb_host"}, "unknown"),
        ):
            with self.subTest(capabilities=capabilities, unknown=unknown):
                device = snapshot("device", "rvc4", capabilities, unknown=unknown)
                self.assertEqual(
                    check_compatibility(spec, [device], "peripheral")["status"],
                    expected,
                )

    def test_socket_requirement_must_match_the_named_sensor(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "focus camera",
                "profiles": [
                    {
                        "mode": "peripheral",
                        "devices": [
                            {
                                "platforms": ["rvc2"],
                                "requires": ["autofocus"],
                                "socket_requirements": [
                                    {
                                        "socket": "CAM_A",
                                        "requires": ["color_camera", "autofocus"],
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }
        )
        fixed_a = snapshot(
            "wrong-socket",
            "rvc2",
            {"camera", "color_camera", "autofocus"},
            sockets={"CAM_A", "CAM_B"},
            cameras=(
                {"socket": "CAM_A", "type": "color", "focus": "fixed_focus"},
                {"socket": "CAM_B", "type": "color", "focus": "autofocus"},
            ),
        )
        self.assertEqual(
            check_compatibility(spec, [fixed_a], "peripheral")["status"],
            "incompatible",
        )
        autofocus_a = snapshot(
            "correct-socket",
            "rvc2",
            {"camera", "color_camera", "autofocus"},
            sockets={"CAM_A"},
            cameras=({"socket": "CAM_A", "type": "color", "focus": "autofocus"},),
        )
        self.assertEqual(
            check_compatibility(spec, [autofocus_a], "peripheral")["status"],
            "compatible",
        )
        unclassified = snapshot(
            "unknown-focus",
            "rvc2",
            {"autofocus"},
            sockets={"CAM_A"},
            cameras=({"socket": "CAM_A", "type": "unknown", "focus": None},),
        )
        self.assertEqual(
            check_compatibility(spec, [unclassified], "peripheral")["status"],
            "unknown",
        )

    def test_tof_on_another_socket_does_not_satisfy_cam_a_requirement(self):
        spec = Compatibility.model_validate(
            {
                "schema_version": "1.0.0",
                "summary": "ToF on CAM_A",
                "profiles": [
                    {
                        "mode": "peripheral",
                        "devices": [
                            {
                                "platforms": ["rvc4"],
                                "requires": ["tof"],
                                "socket_requirements": [
                                    {"socket": "CAM_A", "requires": ["tof"]}
                                ],
                            }
                        ],
                    }
                ],
            }
        )
        wrong_socket = snapshot(
            "wrong-socket",
            "rvc4",
            {"tof", "color_camera"},
            sockets={"CAM_A", "CAM_B"},
            cameras=(
                {"socket": "CAM_A", "type": "color", "focus": "fixed_focus"},
                {"socket": "CAM_B", "type": "tof"},
            ),
        )
        self.assertEqual(
            check_compatibility(spec, [wrong_socket], "peripheral")["status"],
            "incompatible",
        )
        on_cam_a = snapshot(
            "tof-cam-a",
            "rvc4",
            {"tof"},
            sockets={"CAM_A"},
            cameras=({"socket": "CAM_A", "type": "tof"},),
        )
        self.assertEqual(
            check_compatibility(spec, [on_cam_a], "peripheral")["status"],
            "compatible",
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
        self.assertIs(detected.cameras[0]["calibrated"], False)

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
