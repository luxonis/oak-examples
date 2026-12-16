# Examples Testing

We can test every example in a way where we verify that it is running for a certain period on a specific platform, python, and depthai version.

## Installation

Use **Python 3.12** by default. From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
python -m pip install -r tests/requirements.txt
```

Custom frontend tests require Node.js 22+ and npm. The peripheral Docker image includes them; the native peripheral launch scripts install Node into their test virtual environment.

## CI Python versions

Both workflows default to **Python 3.12**. Set `python_version` to `3.10`, `3.12`, `3.14`, or `all` for Linux peripheral tests. PR tests, Windows/macOS jobs, and standalone runners use 3.12; standalone app runtimes are defined in `oakapp.toml`.

## Per-example Pyright checks

The **Example Pyright** workflow checks changed examples on PRs to `main`, without
hardware or a `testable` label. Changes to the runner, test tooling or workflow check
all examples; manual runs also check all examples. **Example Pyright checks** is the
aggregate status for branch protection.

Each requirements file gets its own fresh uv environment with no SDK overrides.
Python comes from the nearest `.python-version`, defaulting to 3.12. Pyright runs
outside that environment and checks all its Python files without executing them.
[scripts/pyrightconfig.json](../scripts/pyrightconfig.json) enables missing attributes,
imports, undefined names and invalid type expressions; argument and call checks are
currently off. This complements the runtime tests below.

On Linux, with uv and Python 3.12 installed, run from the repository root:

```bash
python -m pip install -r tests/requirements-pyright.txt
python scripts/check_examples_pyright.py run --example apps/data-collection --output /tmp/pyright-data-collection
```

Use a fresh output directory for each run. `plan` lists every environment;
`plan --base origin/main` selects committed changes through `HEAD`. Reports include
Pyright diagnostics, setup logs and resolved package versions; CI also annotates errors.

Device Script files receive scoped declarations for their injected `node` global.
Optional `requirements-typing.txt` files supply type stubs without changing runtime
dependencies. `pyright-environment.json` can name packages supplied by an OAK base
image; Docker copies their sources from that image without executing ARM code.

## oakctl version for standalone tests

Standalone tests use the [latest public oakctl release](https://oakctl-releases.luxonis.com/version) by default. To pin a version, set `oakctl_version` in the [full workflow](../.github/workflows/tests.yml) or the [changed-examples workflow](../.github/workflows/tests_diff.yml). The job fails if the runner can't verify the requested version.

With `externally_managed_oak_artifacts=true`, the runner uses the testbed's version and ignores `oakctl_version`.

For local Docker builds, pass `--build-arg OAKCTL_VERSION=<version>`.

Standalone CI temporarily disables `oakctl-usbd` because oakctl can prefer an unreachable USB address over working Ethernet.

## Usage

If you want to run the tests locally we recommend you navigate to the root directory and then run the same command that is running in the Dockerfile:

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --root-dir . -- tests/
```

Test output appears in the CLI and in `out.log`. See the example requirements below for discovery rules.

All example tests disable DepthAI telemetry with `DEPTHAI_TELEMETRY=0`. The peripheral runner sets it in each example subprocess after applying `--environment-variables`, so a conflicting value cannot enable telemetry. The standalone runner passes `--env DEPTHAI_TELEMETRY=0` to `oakctl app run` to set it inside the app container on the device. These settings apply to direct pytest runs, Docker/HIL jobs, and the Linux/macOS and Windows test scripts.

**Note:** Because `root-dir` can also accept list of arguments always specify it last, don't use `=` after it and when list is complete use `--` to mark the end (as see in the examples).

You can also pass other custom options to the pytest command. Here is a list of all the custom ones:

```
  --root-dir=ROOT_DIR   One or more paths to directories containing examples (space-separated)..
  --timeout=TIMEOUT     Timeout for script execution (default: 30s).
  --startup-timeout=SECONDS
                        Deadline for custom frontend pipeline and HTTP startup (default: 300s).
  --frontend-build-timeout=SECONDS
                        Deadline for each npm install/build step (default: 600s).
  --depthai-version=DEPTHAI_VERSION
                        Specify a depthai version to override requirements.txt.
  --depthai-nodes-version=DEPTHAI_NODES_VERSION
                        Specify a depthai-nodes version to override requirements.txt. Can be either released version or branch from GH.
  --environment-variables=ENVIRONMENT_VARIABLES
                        List of additional environment variables (format: VAR1=VAL1 VAR2=VAL2).
  --virtual-display     Enable virtual display (sets DISPLAY=':99'). Only used for peripheral tests.
  --platform={rvc2,rvc4}
                        Specify a platform this is tested on (rvc2 or rvc4). Only used for filtering test examples.
  --python-version={3.10,3.12,3.14}
                        Specify a python version this is tested with (3.10, 3.12 or 3.14; default: 3.12). Only used for filtering test examples.
  --strict-mode={yes,no}
                        If set to 'yes', tests will fail on DepthAI warnings.
  --device=DEVICE       Device name, or ID/IP for custom frontend and standalone apps.
  --device_password=DEVICE_PASSWORD
                        Specify device password. If testing just peripheral then not required.
```

**Note:** The platform and Python values are only used for filtering examples that are known to fail on some combinations when run locally. When run through GitHub workflow on a HIL setup these are taken into account (we build an image with a specific Python version and take a device from the specified platform).

**Note:** If you want to run only peripheral or only standalone tests then set full path to those tests in pytest command. Eg. to only test peripheral:

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --root-dir . -- tests/test_examples_peripheral.py
```

If you for example want to run the test on a single example you can do it like this which will run it only on the `generic example`.

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --root-dir neural-networks/generic-example -- tests/
```

## Example requirements

Both runners discover examples recursively under `--root-dir` using the same layouts. Paths below are relative to the example root:

| Layout        | Required files                                                   |
| ------------- | ---------------------------------------------------------------- |
| Simple script | `main.py`, `requirements.txt`                                    |
| Backend app   | `oakapp.toml`, `backend/src/main.py`, `backend/requirements.txt` |

Backend apps also accept `backend/src/requirements.txt` as a fallback. Hidden directories, `node_modules`, `dist`, and `__pycache__` are excluded; a backend app is collected once at its root. Entrypoint paths are fixed by these conventions, not read from `oakapp.toml`. Known-failure rules may skip discovered examples.

- **Peripheral:** the Python entrypoint must run from the example root and stay alive for `--timeout`.
- **Standalone:** either layout additionally needs a working `oakapp.toml` that builds and launches the app with `oakctl app run .` on RVC4. The app must log `Pipeline started.` after pipeline startup and remain running for `--timeout`. Frontend builds and serving are handled by the app's container configuration; this runner checks device app status, not frontend HTTP content.
- **Custom frontend in peripheral mode:** either layout is detected by `frontend/package.json`. It needs a lockfile compatible with `npm ci` and an `npm run build` script producing `dist/index.html`. The backend must accept `--frontend-dir` (and `--device` when supplied), serve that directory at `http://127.0.0.1:8082`, and log `Pipeline started.` after pipeline startup.

## Known Failing Examples (Rule System)

Some examples are known to fail under specific conditions (platform, OS, mode, Python
version, DepthAI version, etc.). These are defined in [`constants.py`](./constants.py) inside the
`KNOWN_FAILING` dictionary. During test execution, these rules are evaluated and any
example that matches a failing rule is skipped with the provided reason.

### Rule System Overview

Each failing example contains:

- `reason` – A human-readable explanation of why the example is expected to fail.
- `rules` – A tree of logical conditions describing under which environments the
  example should be treated as failing.

### Rule Tree Structure

A rule tree is composed of logical groups:

```json
{ "and": [ <rules> ] }
{ "or":  [ <rules> ] }
```

- `"and"` — All rules inside must match for the example to be considered failing.
- `"or"`  — Any rule inside may match for the example to be considered failing.

**Every rule block must contain either an `"and"` or `"or"` group**, even when there
is only a single condition.

### Leaf Rules

Leaf rules describe a single condition and take the form:

```json
{ "<condition_name>": <failing_value> }
```

Leaf rules **must contain exactly one condition**.

Supported condition names and values:

| Field             | Allowed Values Example                             | Meaning                                    |
| ----------------- | -------------------------------------------------- | ------------------------------------------ |
| `mode`            | `"all"` or `["peripheral"]`, `["standalone"]`      | Test mode fails under these values         |
| `platform`        | `"all"` or `["rvc2"]`, `["rvc4"]`                  | Hardware platform conditions               |
| `python_version`  | `"all"` or `["3.10"]`, `["3.12"]`, `["3.14"]`      | Python versions that are failing           |
| `depthai_version` | `"all"` or version spec: `">3.0.0rc1"`, `"<3.1.0"` | Fails if DepthAI version matches condition |
| `os`              | `"all"` or `["mac"]`, `["win"]`, `["linux"]`       | Operating system where this fails          |

**A leaf returns True (→ failing) when the current environment matches its
condition.**

### Examples

#### 1. Fail only when running in peripheral mode

```json
"rules": {
    "and": [
        { "mode": ["peripheral"] }
    ]
}
```

#### 2. Fail only on RVC4 devices

```json
"rules": {
    "and": [
        { "platform": ["rvc4"] }
    ]
}
```

#### 3. Fail when platform is RVC2 **or** OS is mac

```json
"rules": {
    "or": [
        { "platform": ["rvc2"] },
        { "os": ["mac"] }
    ]
}
```

#### 4. Fail under both conditions (mode=all AND platform=all)

```json
"rules": {
    "and": [
        { "mode": "all" },
        { "platform": "all" }
    ]
}
```

#### 5. Mixed logic:

Fail when **(mode=all AND platform=rvc2)** OR **(platform=all)**

```json
"rules": {
    "or": [
        {
            "and": [
                { "mode": "all" },
                { "platform": ["rvc2"] }
            ]
        },
        { "platform": "all" }
    ]
}
```

### How Tests Use These Rules

During test collection and filtering:

1. The current environment (mode, platform, python, os, DepthAI version) is collected.
2. Each example’s rule tree is evaluated recursively.
3. If the rules evaluate to `True`, the example is marked as a known failing case and is
   skipped with the associated reason.
4. Otherwise, the example is tested normally.

This system makes it easy to describe complex skip logic without hard-coding behavior
inside the test runner.
