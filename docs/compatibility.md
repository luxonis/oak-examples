# Example compatibility files (schema v1.0.0)

An example can declare its device and deployment requirements in a
`compatibility.toml` file inside its directory. Other tools can validate that
file and compare it with connected OAK devices before running the example.
This version describes **live-input device compatibility**. It does not promise
that models, credentials, network services, cables, or the example itself are
ready to run.

The schema and checker are available now; declarations have not yet been added
to individual examples. [reference.toml](../scripts/compatibility/reference.toml) is a
valid, illustrative file covering a multi-device peripheral setup and a
single-device standalone setup. Use
[`scripts.compatibility.schema.Compatibility`](../scripts/compatibility/schema.py) as the
authoritative validator.
The file format is versioned with SemVer. Version `1.0.0` is the only version
accepted by this validator; later schema changes will use a new version.

## How matching works

- Profiles are alternatives (OR). One matching profile is enough.
- Every device group in a profile must be satisfied (AND), using distinct
  devices. Within a group, all `requires` values and all `camera_sockets` must
  be present (AND), at least one `requires_any` value must be present when that
  list is nonempty (inclusive OR), and every `requires_none` value must be absent.
  Values in `platforms` are alternatives (OR).
- A device may have additional capabilities and sockets unless they are listed
  in `requires_none`. Unused connected devices do not make a setup incompatible.
- `optional` capabilities are reported as present, absent, or unknown for each
  selected device. They do not change compatibility or the exit code. The
  example must handle their absence in its own code.
- `socket_requirements` binds sensor-local capabilities to a named socket. An
  entry implies that socket is populated; `camera_sockets` alone checks
  population only. Unknown socket properties produce an `unknown` match when
  the rest of the profile could match.
- `platform_mixing = false` means all devices chosen for a profile must share
  one platform. `true` permits RVC2 and RVC4 together.
- `mode` is the intended deployment mode supplied by the caller, rather than
  a fact detected from a device. RVC2 supports `peripheral` only; a
  `standalone` profile must list only RVC4.
- A device-level capability such as `fixed_focus` means **at least one camera**
  of that type on each device in the group. Use `socket_requirements` when a
  specific socket needs that capability.

## Keys and values

Unknown keys are rejected. Arrays of platforms, capabilities, camera sockets,
and host operating systems must not contain duplicates.

| Location     | Key                    | Required | Allowed value / default                                                                                                                           |
| ------------ | ---------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| Root         | `schema_version`       | Yes      | String `"1.0.0"`                                                                                                                                  |
| Root         | `summary`              | Yes      | Nonblank description                                                                                                                              |
| Root         | `[[profiles]]`         | Yes      | One or more alternative profiles                                                                                                                  |
| Profile      | `mode`                 | Yes      | `"peripheral"` or `"standalone"`                                                                                                                  |
| Profile      | `platform_mixing`      | No       | Boolean, default `false`; valid only when multiple devices are possible                                                                           |
| Profile      | `[profiles.runtime]`   | No       | Python and host OS restrictions; unrestricted if omitted                                                                                          |
| Profile      | `[[profiles.devices]]` | Yes      | One or two required device groups                                                                                                                 |
| Runtime      | `python_version`       | No       | [PEP 440](https://packaging.python.org/en/latest/specifications/version-specifiers/) specifier, such as `">=3.11,<3.14"`; unrestricted if omitted |
| Runtime      | `host_os`              | No       | Nonempty subset of `"linux"`, `"macos"`, `"windows"`; unrestricted if omitted                                                                     |
| Device group | `role`                 | No       | `"main"` or `"other"`; with two groups, one of each is required                                                                                   |
| Device group | `count`                | No       | Positive integer or `{ min = 1, max = 3 }`; default `1`                                                                                           |
| Device group | `platforms`            | Yes      | Nonempty subset of `"rvc2"`, `"rvc4"`                                                                                                             |
| Device group | `requires`             | No       | Array from the capability vocabulary below; default `[]`                                                                                          |
| Device group | `requires_any`         | No       | Nonempty array requires at least one listed capability; default `[]`                                                                              |
| Device group | `requires_none`        | No       | Every listed capability must be absent; default `[]`                                                                                              |
| Device group | `optional`             | No       | Capabilities to report without affecting compatibility; default `[]`                                                                              |
| Device group | `camera_sockets`       | No       | Subset of `"CAM_A"` through `"CAM_H"`; default `[]`                                                                                               |
| Device group | `socket_requirements`  | No       | Array of `{ socket = "CAM_A", requires = ["autofocus"] }`; default `[]`                                                                           |

`socket_requirements` accepts `camera`, `color_camera`, `mono_camera`,
`calibrated_camera`, `tof`, `thermal`, `autofocus`, and `fixed_focus`. Each entry
must have at least one capability, and a socket may appear only once. The
checker uses the sensor's reported type, focus hardware, and calibration for
that socket. Capabilities such as `imu`, `ir`, and `stereo` describe the device
or a camera pair and cannot be bound to one socket.

For example, this device group needs a color camera, either stereo or ToF
depth, and an autofocus camera specifically on CAM_A. IMU availability is
reported but does not affect compatibility:

```toml
[[profiles.devices]]
platforms = ["rvc2", "rvc4"]
requires = ["color_camera"]
requires_any = ["stereo", "tof"]
optional = ["imu"]
socket_requirements = [
  { socket = "CAM_A", requires = ["color_camera", "autofocus"] }
]
```

Use `requires_none` only when the presence of a capability actually prevents
the example from running. An unused IMU, for example, is not a reason to put
`imu` in `requires_none`. A known present capability fails `requires_none`;
an unverified one leaves the match `unknown`.

For a count range, `min` defaults to `1` and an omitted `max` has no upper
bound. Both bounds must be positive, and `max` must be at least `min`. The
checker needs only a valid subset of the connected devices: if a group asks
for two devices, a third unrelated device can remain unused. An upper bound
limits how many devices the example may use in that group; it does not make
other connected devices incompatible.

There is no profile ID, input selector, or frontend key in v1.0.0. Every
declaration assumes live input. Two profiles are needed if both peripheral and
standalone deployment are supported.

## Capability vocabulary

| Value               | Requirement on each selected device                                                                                             |
| ------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `camera`            | At least one color or mono camera                                                                                               |
| `color_camera`      | At least one color camera                                                                                                       |
| `mono_camera`       | At least one mono camera                                                                                                        |
| `stereo`            | At least one available calibrated stereo pair                                                                                   |
| `calibrated_camera` | Calibration for at least one connected camera                                                                                   |
| `tof`               | A ToF sensor                                                                                                                    |
| `thermal`           | A thermal sensor                                                                                                                |
| `imu`               | An IMU                                                                                                                          |
| `ir`                | An IR illumination driver detected by DepthAI; this does not identify dot versus flood emitters or an IR-sensitive image sensor |
| `ffc`               | An FFC carrier board                                                                                                            |
| `usb_host`          | The OAK can host an attached USB accessory                                                                                      |
| `usb_gadget`        | The OAK can present itself as a USB device, such as a UVC webcam                                                                |
| `autofocus`         | At least one camera module with autofocus hardware                                                                              |
| `fixed_focus`       | At least one fixed-focus camera module                                                                                          |

`usb_host` and `usb_gadget` describe device roles, not how the host reaches an
OAK through USB, Ethernet, or Wi-Fi. `ir` does not distinguish emitter types;
an example that genuinely requires a specific emitter will need a later schema
extension.

## Validate and check a setup

Python 3.11 or newer is required for `tomllib`. Install the checker dependencies
in a virtual environment:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r scripts/compatibility/requirements.txt
```

From the repository root:

```bash
# Validate a TOML file without opening any device.
.venv/bin/python scripts/check_compatibility.py --validate scripts/compatibility/reference.toml

# Validate every example compatibility.toml under the current directory.
.venv/bin/python scripts/check_compatibility.py --validate-all

# Print a JSON inventory of every device DepthAI discovers.
.venv/bin/python scripts/check_compatibility.py

# Once an example has compatibility.toml, check its peripheral profile.
.venv/bin/python scripts/check_compatibility.py --example path/to/example --mode peripheral

# Limit discovery to one device; repeat --device for a multi-device setup.
.venv/bin/python scripts/check_compatibility.py --device DEVICE_ID \
  --example path/to/example/compatibility.toml --mode standalone
```

`--example` and `--validate` accept either a TOML file or a directory
containing `compatibility.toml`. If an IP-only device is not discovered
automatically, pass its IP address with `--device`.

When changing the schema or checker, run the hardware-free tests locally:

```bash
.venv/bin/python -m unittest scripts.compatibility.tests.test_compatibility
```

The command prints JSON. `devices` contains device IDs, names, platforms,
confirmed and unknown capabilities, populated sockets, stereo pairs, and
per-camera sensor, type, focus, and calibration details. With `--example`,
`compatibility` contains an overall status and a result for each profile:

| Status         | Exit code | Meaning                                                                                 |
| -------------- | --------: | --------------------------------------------------------------------------------------- |
| `compatible`   |         0 | At least one profile has a confirmed device assignment                                  |
| `incompatible` |         1 | No profile can be satisfied by the inspected devices                                    |
| `unknown`      |         2 | A possible match depends on an unverified capability or a device could not be inspected |

Inventory-only mode returns 0 when at least one device was inspected and 2
otherwise. `--validate` returns 0 for a valid file and 2 for invalid input.
For matching profiles, `optional_capabilities` lists each selected device's
optional capabilities as `present`, `absent`, or `unknown`.

### Current checker limits

The checker uses DepthAI v3 camera features, available stereo pairs,
calibration, IMU type, and IR drivers. For focus, it uses
`CameraFeatures.hasAutofocusIC`; Luxonis advises against using the older
EEPROM-derived `hasAutofocus` value for this decision.
For `color_camera` and `mono_camera`, it uses the first type DepthAI reports
for each sensor. Some sensors report additional supported output types.

DepthAI does not currently give this checker a direct answer for USB host or
gadget availability, so those capabilities are reported as unknown. It
confirms `ffc` only when the reported device name contains `FFC`; otherwise
that capability remains unknown. It does not check Python or host OS
requirements yet (`runtime_checked` is `false`), nor connection, bandwidth,
power, accessories, calibration quality, or the example's runtime behavior.

See the [DepthAI Python API](https://docs.luxonis.com/software-v3/depthai/api/python/)
and [focus guide](https://docs.luxonis.com/hardware/platform/sensors/focus-type/)
for the hardware properties used by the checker.
