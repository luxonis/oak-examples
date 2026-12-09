# Example compatibility files

Place `compatibility.toml` in an example directory to declare live-input device
and deployment requirements. The format uses SemVer; the checker accepts
`schema_version = "1.0.0"`.

Read [schema.py](../scripts/compatibility/schema.py) for fields, defaults, enums,
and validation rules. [reference.toml](../scripts/compatibility/reference.toml)
shows multi-device peripheral and single-device standalone profiles. No individual
examples declare compatibility yet.

## Writing a declaration

Profiles are alternatives. Each profile must match every device group, with
distinct devices assigned to each group. Requirements apply to every selected
device in a group:

- `platforms` lists alternatives. Selected devices must share one platform unless
  `platform_mixing = true`.
- `requires` needs all listed capabilities; `requires_any` needs at least one
  when nonempty; `requires_none` forbids all listed capabilities.
- Use `requires_none` only when a capability's presence prevents execution.
  Additional capabilities and unused connected devices are otherwise allowed.
- `optional` reports capability availability without affecting the result. The
  example must handle missing optional hardware.
- `camera_sockets` checks that sockets are populated. `socket_requirements` also
  checks capabilities on those specific sensors. Device-level camera capabilities
  only require a matching camera somewhere on the device.

For example, this declaration needs stereo or ToF depth and an autofocus color
camera on CAM_A. It reports IMU availability:

```toml
schema_version = "1.0.0"
summary = "Live depth with autofocus color capture."

[[profiles]]
mode = "peripheral"

[[profiles.devices]]
platforms = ["rvc2", "rvc4"]
requires_any = ["stereo", "tof"]
optional = ["imu"]
socket_requirements = [
  { socket = "CAM_A", requires = ["color_camera", "autofocus"] }
]
```

A count range such as `count = { min = 1, max = 3 }` describes how many devices
an example can use. The checker selects only the minimum needed. `max` does not
limit how many devices may be connected.

Use separate profiles for peripheral and standalone execution. The caller chooses
`--mode`; the checker does not detect it. Standalone profiles support RVC4 only.
Version 1.0.0 assumes live input and has no profile ID, input selector, or frontend
key.

## Hardware semantics and limits

| Capability                              | Meaning                                                                                                                                                      |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `camera`, `color_camera`, `mono_camera` | At least one color or mono camera, restricted to the named type where specified. ToF and thermal sensors do not satisfy `camera`.                            |
| `stereo`                                | An available calibrated stereo pair. This does not bind the pair to sockets listed in `camera_sockets`.                                                      |
| `calibrated_camera`                     | Calibration for at least one connected camera, or for the named socket in a socket requirement.                                                              |
| `tof`, `thermal`, `imu`                 | A sensor of the named type.                                                                                                                                  |
| `autofocus`, `fixed_focus`              | At least one camera module with that focus hardware, or the named socket in a socket requirement.                                                            |
| `ir`                                    | A DepthAI-detected IR illumination driver. This does not identify dot versus flood emitters or an IR-sensitive image sensor.                                 |
| `ffc`                                   | An FFC carrier board. Confirmed only when the device name contains `FFC`; otherwise unknown.                                                                 |
| `usb_host`, `usb_gadget`                | The OAK can host a USB accessory or present itself as a USB device, respectively. These describe device roles, not the host connection. Both remain unknown. |

Detection uses DepthAI's first reported sensor type, `hasAutofocusIC` for focus,
and `getAvailableStereoPairs()` for calibrated, connected stereo pairs. Do not
substitute the EEPROM-derived `hasAutofocus` value for focus detection. See the
[DepthAI API](https://docs.luxonis.com/software-v3/depthai/api/python/) and
[focus guide](https://docs.luxonis.com/hardware/platform/sensors/focus-type/).

Runtime restrictions can declare `python_version` as a PEP 440 specifier and
`host_os`, but the checker does not evaluate them. The result always includes
`runtime_checked: false`. A compatible result also does not verify models,
credentials, network services, connection bandwidth, power, cables, accessories,
calibration quality, or example execution.

## Commands

Use Python 3.11 or newer. From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r scripts/compatibility/requirements.txt

# Validate without opening devices.
.venv/bin/python scripts/check_compatibility.py --validate scripts/compatibility/reference.toml
.venv/bin/python scripts/check_compatibility.py --validate-all

# Inventory connected devices, or check an example.
.venv/bin/python scripts/check_compatibility.py
.venv/bin/python scripts/check_compatibility.py --example path/to/example --mode peripheral
.venv/bin/python scripts/check_compatibility.py --example path/to/example --mode standalone \
  --device DEVICE_ID

# Run hardware-free tests after changing the schema or checker.
.venv/bin/python -m unittest scripts.compatibility.tests.test_compatibility
```

`--validate` and `--example` accept a TOML file or an example directory.
`--validate-all` searches below the current directory for `compatibility.toml`.
Repeat `--device` for multiple devices; an IP address also works for devices
that discovery misses.

## Interpreting results

JSON output contains device inventory and inspection errors. With `--example`,
`compatibility` includes an overall status and per-profile results, selected
device IDs by group, and optional capability states. Inspect the JSON alongside
the exit code:

| Status         | Exit code | Meaning                                                                                                     |
| -------------- | --------: | ----------------------------------------------------------------------------------------------------------- |
| `compatible`   |         0 | At least one profile has a confirmed device assignment.                                                     |
| `incompatible` |         1 | No profile can be satisfied by the inspected devices.                                                       |
| `unknown`      |         2 | A possible match depends on an unverified capability, or an inspection failure prevents ruling out a match. |

Unknown capabilities cannot confirm required presence or absence. An unknown
capability forbidden by `requires_none` cannot satisfy `requires_any`.
Optional capabilities use `present`, `absent`, or `unknown` without changing the
exit code.

Inventory mode returns 0 if at least one device was inspected, even if others
failed, and 2 otherwise. Validation returns 0 for valid input and 2 for invalid
input.
