"""Version 1.0.0 schema for an example's compatibility.toml file."""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from packaging.specifiers import InvalidSpecifier, SpecifierSet
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictInt,
    field_validator,
    model_validator,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Platform(StrEnum):
    RVC2 = "rvc2"
    RVC4 = "rvc4"


class Mode(StrEnum):
    PERIPHERAL = "peripheral"
    STANDALONE = "standalone"


class DeviceRole(StrEnum):
    MAIN = "main"
    OTHER = "other"


class HostOS(StrEnum):
    LINUX = "linux"
    MACOS = "macos"
    WINDOWS = "windows"


class CameraSocket(StrEnum):
    CAM_A = "CAM_A"
    CAM_B = "CAM_B"
    CAM_C = "CAM_C"
    CAM_D = "CAM_D"
    CAM_E = "CAM_E"
    CAM_F = "CAM_F"
    CAM_G = "CAM_G"
    CAM_H = "CAM_H"


class Capability(StrEnum):
    CAMERA = "camera"
    COLOR_CAMERA = "color_camera"
    MONO_CAMERA = "mono_camera"
    STEREO = "stereo"  # usable calibrated pair
    CALIBRATED_CAMERA = "calibrated_camera"
    TOF = "tof"
    THERMAL = "thermal"
    IMU = "imu"
    IR = "ir"  # DepthAI-detected IR illumination driver; not merely an IR-sensitive sensor
    FFC = "ffc"
    USB_HOST = "usb_host"
    USB_GADGET = "usb_gadget"
    AUTOFOCUS = "autofocus"
    FIXED_FOCUS = "fixed_focus"


class CountRange(StrictModel):
    min: StrictInt = Field(default=1, ge=1)
    max: StrictInt | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def ordered(self) -> CountRange:
        if self.max is not None and self.max < self.min:
            raise ValueError("max must be at least min")
        return self


class Runtime(StrictModel):
    python_version: str | None = None  # PEP 440 specifier; Python executing the example
    host_os: list[HostOS] | None = None  # OS launching the example or deployment

    @field_validator("python_version")
    @classmethod
    def valid_python_version(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                if not value.strip():
                    raise InvalidSpecifier(value)
                SpecifierSet(value)
            except InvalidSpecifier as exc:
                raise ValueError("python_version must be a PEP 440 specifier") from exc
        return value

    @field_validator("host_os")
    @classmethod
    def nonempty_os(cls, value: list[HostOS] | None) -> list[HostOS] | None:
        if value is not None and (not value or len(value) != len(set(value))):
            raise ValueError("host_os must be nonempty and contain no duplicates")
        return value


class DeviceGroup(StrictModel):
    role: DeviceRole | None = None
    count: StrictInt | CountRange = Field(default=1)
    platforms: list[Platform] = Field(min_length=1)
    requires: list[Capability] = Field(default_factory=list)
    camera_sockets: list[CameraSocket] = Field(default_factory=list)

    @field_validator("count")
    @classmethod
    def positive_count(cls, value: int | CountRange) -> int | CountRange:
        if isinstance(value, int) and value < 1:
            raise ValueError("count must be at least 1")
        return value

    @model_validator(mode="after")
    def unique_values(self) -> DeviceGroup:
        for key in ("platforms", "requires", "camera_sockets"):
            items = getattr(self, key)
            if len(items) != len(set(items)):
                raise ValueError(f"{key} contains duplicates")
        return self


class Profile(StrictModel):
    mode: Mode
    platform_mixing: StrictBool = False
    runtime: Runtime | None = None
    devices: list[DeviceGroup] = Field(min_length=1)

    @model_validator(mode="after")
    def device_rules(self) -> Profile:
        def maximum(group: DeviceGroup) -> int | None:
            return group.count if isinstance(group.count, int) else group.count.max

        multi_possible = len(self.devices) > 1 or any(
            maximum(group) is None or maximum(group) > 1 for group in self.devices
        )
        if not multi_possible and "platform_mixing" in self.model_fields_set:
            raise ValueError(
                "platform_mixing applies only when multiple devices are possible"
            )
        roles = [group.role for group in self.devices]
        if len(self.devices) == 1 and roles[0] == DeviceRole.OTHER:
            raise ValueError("a single device group cannot have role 'other'")
        if len(self.devices) > 1 and (
            len(self.devices) != 2 or set(roles) != {DeviceRole.MAIN, DeviceRole.OTHER}
        ):
            raise ValueError(
                "multiple device groups require one 'main' and one 'other'"
            )
        if self.mode == Mode.STANDALONE and any(
            Platform.RVC2 in group.platforms for group in self.devices
        ):
            raise ValueError("standalone mode currently requires RVC4")
        if multi_possible and not self.platform_mixing:
            common = set(self.devices[0].platforms)
            for group in self.devices[1:]:
                common &= set(group.platforms)
            if not common:
                raise ValueError("same-platform profile has no common platform")
        return self


class Compatibility(StrictModel):
    schema_version: Literal["1.0.0"]
    summary: str = Field(min_length=1)
    profiles: list[Profile] = Field(min_length=1)

    @field_validator("summary")
    @classmethod
    def nonblank_summary(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("summary must not be blank")
        return value
