"""Inspect OAK devices with DepthAI v3 and match compatibility v1.0.0 profiles."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from dataclasses import asdict, dataclass
from itertools import combinations
from pathlib import Path

from scripts.compatibility.schema import Compatibility, CountRange, Profile


@dataclass(frozen=True)
class DeviceSnapshot:
    id: str
    name: str
    platform: str
    capabilities: frozenset[str]
    unknown_capabilities: frozenset[str]
    camera_sockets: frozenset[str]
    stereo_pairs: tuple[tuple[str, str], ...] = ()
    cameras: tuple[dict, ...] = ()
    notes: tuple[str, ...] = ()

    def as_json(self) -> dict:
        data = asdict(self)
        for key in ("capabilities", "unknown_capabilities", "camera_sockets"):
            data[key] = sorted(getattr(self, key))
        data["cameras"] = list(self.cameras)
        data["stereo_pairs"] = [list(pair) for pair in self.stereo_pairs]
        data["notes"] = list(self.notes)
        return data


def inspect_device(device) -> DeviceSnapshot:
    """Use only read-only DepthAI queries; uncertain properties stay unknown."""
    features = device.getConnectedCameraFeatures()
    capabilities: set[str] = set()
    unknown: set[str] = {"usb_host", "usb_gadget"}
    notes: list[str] = [
        "DepthAI does not expose USB host/gadget availability as a device capability."
    ]
    sockets = {feature.socket.name for feature in features}
    cameras: list[dict] = []
    for feature in features:
        # DepthAI lists the sensor's primary reported type first. Some sensors
        # also advertise other supported output types.
        sensor_type = (
            feature.supportedTypes[0].name.lower()
            if feature.supportedTypes
            else "unknown"
        )
        camera = {
            "socket": feature.socket.name,
            "sensor": feature.sensorName,
            "type": sensor_type,
        }
        cameras.append(camera)
        if sensor_type in {"color", "mono"}:
            camera["focus"] = "autofocus" if feature.hasAutofocusIC else "fixed_focus"
            capabilities.add("camera")
            capabilities.add(f"{sensor_type}_camera")
            if feature.hasAutofocusIC:
                capabilities.add("autofocus")
            else:
                capabilities.add("fixed_focus")
        elif sensor_type in {"tof", "thermal"}:
            capabilities.add(sensor_type)
        else:
            unknown.update(
                {
                    "camera",
                    "color_camera",
                    "mono_camera",
                    "tof",
                    "thermal",
                    "autofocus",
                    "fixed_focus",
                }
            )
            camera["focus"] = None

    imu = device.getConnectedIMU()
    if imu and imu.upper() != "NONE":
        capabilities.add("imu")

    if device.getIrDrivers():
        capabilities.add("ir")
        notes.append("IR driver detected; emitter types are not distinguished.")

    name = device.getDeviceName()
    if "FFC" in name.upper():
        capabilities.add("ffc")
    else:
        unknown.add("ffc")
        notes.append("FFC carrier status cannot be ruled out from this device name.")

    # Unlike getStereoPairs(), this method accounts for both connected cameras
    # and their calibration.
    stereo_pairs = device.getAvailableStereoPairs()
    calibration = None
    calibration_available = device.isCalibrationAvailable()
    if calibration_available:
        try:
            calibration = device.readCalibration()
        except RuntimeError as exc:
            notes.append(f"Could not read calibration: {exc}")

    calibrated_sockets: set[str] = set()
    if calibration is not None:
        for feature in features:
            if calibration.hasCameraCalibration(feature.socket):
                calibrated_sockets.add(feature.socket.name)
        if calibrated_sockets:
            capabilities.add("calibrated_camera")
    elif calibration_available:
        unknown.add("calibrated_camera")

    if stereo_pairs:
        capabilities.add("stereo")

    for camera in cameras:
        if calibration is not None:
            camera["calibrated"] = camera["socket"] in calibrated_sockets
        else:
            camera["calibrated"] = None if calibration_available else False

    return DeviceSnapshot(
        id=device.getDeviceId(),
        name=name,
        platform=device.getPlatform().name.lower(),
        capabilities=frozenset(capabilities),
        unknown_capabilities=frozenset(unknown - capabilities),
        camera_sockets=frozenset(sockets),
        stereo_pairs=tuple((pair.left.name, pair.right.name) for pair in stereo_pairs),
        cameras=tuple(cameras),
        notes=tuple(notes),
    )


def discover_devices(selectors: list[str]) -> tuple[list[DeviceSnapshot], list[str]]:
    import depthai as dai

    infos = (
        [dai.DeviceInfo(selector) for selector in selectors]
        if selectors
        else dai.Device.getAllConnectedDevices()
    )
    snapshots: list[DeviceSnapshot] = []
    errors: list[str] = []
    seen_ids: set[str] = set()
    for info in infos:
        try:
            with dai.Device(info) as device:
                snapshot = inspect_device(device)
                if snapshot.id not in seen_ids:
                    snapshots.append(snapshot)
                    seen_ids.add(snapshot.id)
        except Exception as exc:
            errors.append(f"Could not inspect {info}: {type(exc).__name__}: {exc}")
    return snapshots, errors


def group_count(group) -> int:
    return group.count.min if isinstance(group.count, CountRange) else group.count


def socket_capability(
    device: DeviceSnapshot, socket: str, capability: str
) -> bool | None:
    camera = next((item for item in device.cameras if item["socket"] == socket), None)
    if camera is None:
        return None
    if capability == "calibrated_camera":
        return camera.get("calibrated")
    sensor_type = camera.get("type")
    if sensor_type not in {"color", "mono", "tof", "thermal"}:
        return None
    if capability == "camera":
        return sensor_type in {"color", "mono"}
    if capability in {"color_camera", "mono_camera", "tof", "thermal"}:
        return sensor_type == capability.removesuffix("_camera")
    if sensor_type not in {"color", "mono"}:
        return False
    focus = camera.get("focus")
    return focus == capability if focus is not None else None


def fits_socket_requirements(
    device: DeviceSnapshot, group, allow_unknown: bool
) -> bool:
    for item in group.socket_requirements:
        if item.socket.value not in device.camera_sockets:
            return False
        for capability in item.requires:
            state = socket_capability(device, item.socket.value, capability.value)
            if state is False or (state is None and not allow_unknown):
                return False
    return True


def fits_group(device: DeviceSnapshot, group, allow_unknown: bool) -> bool:
    available = set(device.capabilities)
    if allow_unknown:
        available.update(device.unknown_capabilities)
    return (
        device.platform in {platform.value for platform in group.platforms}
        and {capability.value for capability in group.requires} <= available
        and (
            not group.requires_any
            or any(
                capability.value in available and capability not in group.requires_none
                for capability in group.requires_any
            )
        )
        and all(
            capability.value not in device.capabilities
            and (allow_unknown or capability.value not in device.unknown_capabilities)
            for capability in group.requires_none
        )
        and {socket.value for socket in group.camera_sockets} <= device.camera_sockets
        and fits_socket_requirements(device, group, allow_unknown)
    )


def capability_status(device: DeviceSnapshot, capability: str) -> str:
    if capability in device.capabilities:
        return "present"
    if capability in device.unknown_capabilities:
        return "unknown"
    return "absent"


def optional_report(
    profile: Profile, devices: list[DeviceSnapshot], assignment: list[list[int]]
) -> list[dict]:
    report = []
    for group_index, (group, selected) in enumerate(
        zip(profile.devices, assignment), 1
    ):
        for index in selected:
            device = devices[index]
            if group.optional:
                report.append(
                    {
                        "group": group_index,
                        "device": device.id,
                        "capabilities": {
                            capability.value: capability_status(
                                device, capability.value
                            )
                            for capability in group.optional
                        },
                    }
                )
    return report


def find_assignment(
    profile: Profile, devices: list[DeviceSnapshot], allow_unknown: bool
) -> list[list[int]] | None:
    """Find distinct devices for every group; unrelated extra devices are allowed."""

    def assign(
        group_index: int, used: set[int], chosen: list[list[int]], platform: str | None
    ):
        if group_index == len(profile.devices):
            return chosen
        group = profile.devices[group_index]
        eligible = [
            i
            for i, device in enumerate(devices)
            if i not in used
            and fits_group(device, group, allow_unknown)
            and (
                profile.platform_mixing
                or platform is None
                or device.platform == platform
            )
        ]
        for combination in combinations(eligible, group_count(group)):
            platforms = {devices[i].platform for i in combination}
            if not profile.platform_mixing and len(platforms) != 1:
                continue
            next_platform = platform or devices[combination[0]].platform
            found = assign(
                group_index + 1,
                used | set(combination),
                chosen + [list(combination)],
                next_platform,
            )
            if found is not None:
                return found
        return None

    return assign(0, set(), [], None)


def check_profile(profile: Profile, devices: list[DeviceSnapshot], mode: str) -> dict:
    if profile.mode.value != mode:
        return {
            "status": "incompatible",
            "reason": f"Profile requires {profile.mode.value} mode.",
        }
    confirmed = find_assignment(profile, devices, allow_unknown=False)
    if confirmed is not None:
        return {
            "status": "compatible",
            "devices_by_group": [[devices[i].id for i in group] for group in confirmed],
            "optional_capabilities": optional_report(profile, devices, confirmed),
        }
    possible = find_assignment(profile, devices, allow_unknown=True)
    if possible is not None:
        return {
            "status": "unknown",
            "reason": "A match depends on capabilities DepthAI could not verify.",
            "devices_by_group": [[devices[i].id for i in group] for group in possible],
            "optional_capabilities": optional_report(profile, devices, possible),
        }
    return {
        "status": "incompatible",
        "reason": "No assignment satisfies every required device group.",
    }


def check_compatibility(
    specification: Compatibility,
    devices: list[DeviceSnapshot],
    mode: str,
    inspection_errors: list[str] | None = None,
) -> dict:
    profiles = [
        {
            "index": index + 1,
            "mode": profile.mode.value,
            **check_profile(profile, devices, mode),
        }
        for index, profile in enumerate(specification.profiles)
    ]
    statuses = {profile["status"] for profile in profiles}
    if "compatible" in statuses:
        status = "compatible"
    elif "unknown" in statuses or (
        inspection_errors
        and any(profile.mode.value == mode for profile in specification.profiles)
    ):
        status = "unknown"
    else:
        status = "incompatible"
    return {
        "status": status,
        "profiles": profiles,
        "runtime_checked": False,
        "inspection_errors": inspection_errors or [],
    }


def load_specification(path: Path) -> Compatibility:
    with path.open("rb") as handle:
        return Compatibility.model_validate(tomllib.load(handle))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument(
        "--example",
        type=Path,
        help="compatibility.toml file or example directory to check",
    )
    source.add_argument(
        "--validate",
        type=Path,
        help="validate a TOML file or example directory without opening devices",
    )
    source.add_argument(
        "--validate-all",
        action="store_true",
        help="validate every compatibility.toml under the current directory",
    )
    parser.add_argument(
        "--mode", choices=("peripheral", "standalone"), help="intended execution mode"
    )
    parser.add_argument(
        "--device",
        action="append",
        default=[],
        help="DepthAI device selector; repeat for multiple devices",
    )
    args = parser.parse_args()
    if bool(args.example) != bool(args.mode):
        parser.error("--example and --mode must be supplied together")
    if args.validate and (args.mode or args.device):
        parser.error("--validate does not use --mode or --device")
    if args.validate_all and (args.mode or args.device):
        parser.error("--validate-all does not use --mode or --device")
    if args.validate_all:
        paths = sorted(Path.cwd().rglob("compatibility.toml"))
        for path in paths:
            try:
                load_specification(path)
            except (OSError, ValueError) as exc:
                parser.exit(2, f"Invalid compatibility file {path}: {exc}\n")
        print(json.dumps({"files_validated": len(paths), "valid": True}, indent=2))
        return 0
    specification = None
    source_path = args.example or args.validate
    if source_path:
        source_path = (
            source_path / "compatibility.toml" if source_path.is_dir() else source_path
        )
        try:
            specification = load_specification(source_path)
        except (OSError, ValueError) as exc:
            parser.exit(2, f"Invalid compatibility file {source_path}: {exc}\n")
    if args.validate:
        print(
            json.dumps(
                {
                    "file": str(source_path),
                    "schema_version": specification.schema_version,
                    "profiles": len(specification.profiles),
                    "valid": True,
                },
                indent=2,
            )
        )
        return 0
    try:
        devices, errors = discover_devices(args.device)
    except ImportError as exc:
        parser.exit(2, f"DepthAI v3 is required: {exc}\n")
    report = {
        "devices": [device.as_json() for device in devices],
        "inspection_errors": errors,
    }
    if specification is not None:
        report["compatibility"] = check_compatibility(
            specification, devices, args.mode, errors
        )
    print(json.dumps(report, indent=2))
    if specification is None:
        return 0 if devices else 2
    return {"compatible": 0, "incompatible": 1, "unknown": 2}[
        report["compatibility"]["status"]
    ]


if __name__ == "__main__":
    sys.exit(main())
