# Example compatibility files

`compatibility.toml` declares device and deployment requirements. `AGENTS.md`
records constraints outside the schema. See [CONTRIBUTING.md](../CONTRIBUTING.md#agent-documentation)
for maintenance rules and [schema.py](../scripts/compatibility/schema.py) for
fields, defaults, and validation. The checker accepts `schema_version = "1.0.0"`.

## Writing a declaration

Profiles are alternative setups. A profile must satisfy every device group,
with distinct devices assigned to each group. All requirements in a group apply
to the same assigned device, or to every assigned device when `count` exceeds one.

- `platforms` lists allowed platforms. All selected devices must share a platform
  unless `platform_mixing = true`.
- `requires` needs all listed capabilities; a nonempty `requires_any` needs at
  least one; `requires_none` forbids the listed capabilities. Extra capabilities
  are allowed unless explicitly forbidden.
- `optional` reports availability without affecting compatibility. The example
  must work without those capabilities.
- `camera_sockets` checks for populated sockets. `socket_requirements` checks
  capabilities on those sockets. Device-level camera requirements can match
  different sensors on the same device.

This setup needs stereo depth and an autofocus color camera on CAM_A. IMU is optional:

```toml
schema_version = "1.0.0"
summary = "Live stereo depth with autofocus color capture."

[[profiles]]
mode = "peripheral"

[[profiles.devices]]
platforms = ["rvc2", "rvc4"]
requires = ["stereo"]
optional = ["imu"]
socket_requirements = [
  { socket = "CAM_A", requires = ["color_camera", "autofocus"] }
]
```

`count` defaults to one. For a range such as `{ min = 1, max = 3 }`, the checker
selects only the minimum. Extra connected devices are allowed; `max` does not
limit the connected inventory. Two groups must have roles `main` and `other`.
See [reference.toml](../scripts/compatibility/reference.toml) for a multi-device example.

Use separate profiles for peripheral and standalone execution. The caller supplies
`--mode`; standalone profiles allow only RVC4.

Declare the default entrypoint/input and packaged standalone command. Version 1
has no input or profile selector: do not add a weaker profile that only works
with an unselected CLI option. Describe replay, alternate scripts, and other
conditional requirements in `AGENTS.md`. Repository depth declarations use stereo
except for the dedicated ToF example.

## Hardware semantics and limits

| Capability                              | Meaning                                                                                                                                  |
| --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------- |
| `camera`, `color_camera`, `mono_camera` | A color or mono image sensor, restricted to the named type where specified. ToF and thermal do not satisfy `camera`.                     |
| `stereo`                                | An available calibrated stereo pair, not necessarily the sockets in `camera_sockets`.                                                    |
| `calibrated_camera`                     | Calibration for at least one camera, or for the named socket in a socket requirement.                                                    |
| `tof`, `thermal`, `imu`                 | A sensor of the named type.                                                                                                              |
| `autofocus`, `fixed_focus`              | A camera with that focus hardware, or the named camera in a socket requirement.                                                          |
| `ir`                                    | A detected IR illumination driver. Does not distinguish dot from flood emitters or mean an IR-sensitive sensor.                          |
| `ffc`                                   | An FFC carrier. Confirmed only when the device name contains `FFC`; otherwise unknown.                                                   |
| `usb_host`, `usb_gadget`                | The OAK can host an accessory or act as a USB device. These are device roles, not connection types; the checker reports both as unknown. |

Detection uses DepthAI's first reported sensor type, `hasAutofocusIC` for focus,
and `getAvailableStereoPairs()` for stereo. Do not substitute EEPROM-derived
`hasAutofocus` for focus detection. See the [DepthAI API](https://docs.luxonis.com/software-v3/depthai/api/python/)
and [focus guide](https://docs.luxonis.com/hardware/platform/sensors/focus-type/).

`runtime` can declare `python_version` as a PEP 440 specifier and `host_os`, but
the checker does not evaluate them: `runtime_checked` is always `false`. It also
does not verify model assets, credentials, network services, bandwidth, power,
cables, accessories, calibration quality, or successful execution.

## Commands

Use Python 3.11 or newer. From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r scripts/compatibility/requirements.txt

# Validate without opening devices.
.venv/bin/python scripts/check_compatibility.py --validate scripts/compatibility/reference.toml
.venv/bin/python scripts/check_compatibility.py --validate-all

# Inspect devices, then check an example in the intended mode.
.venv/bin/python scripts/check_compatibility.py
.venv/bin/python scripts/check_compatibility.py --example path/to/example --mode peripheral
.venv/bin/python scripts/check_compatibility.py --example path/to/example --mode standalone \
  --device DEVICE_ID

# Test schema/checker changes without hardware.
.venv/bin/python -m unittest scripts.compatibility.tests.test_compatibility
```

`--validate` and `--example` accept a TOML file or example directory.
`--validate-all` searches below the current directory. Repeat `--device` for
multiple devices; selectors can also be IP addresses.

## Interpreting results

With `--example`, JSON includes inventory, inspection errors, per-profile results,
assigned device IDs, and optional capability states. The overall result is:

| Status         | Exit code | Meaning                                                                        |
| -------------- | --------: | ------------------------------------------------------------------------------ |
| `compatible`   |         0 | At least one profile has a confirmed device assignment.                        |
| `incompatible` |         1 | No profile matches the inspected devices.                                      |
| `unknown`      |         2 | A possible match depends on an unverified capability or an inspection failure. |

Unknown does not confirm required presence or absence. For `requires_any`, one
confirmed, non-forbidden capability is sufficient; unknown alternatives matter
only if none is confirmed. Forbidden capabilities cannot satisfy `requires_any`.
Optional states are `present`, `absent`, or `unknown` and do not affect the result.

Inventory mode returns 0 if any device was inspected, even if others failed, or
2 if none was. Validation returns 0 for valid input and 2 for invalid input.
