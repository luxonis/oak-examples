# Contributing to oak-examples

`main` contains DepthAI v3 examples; `master` contains legacy DepthAI v2 examples.

## Setup

Clone the repository or your fork, then create a branch for your change. Use `--depth 1` for a smaller clone:

```bash
git clone --depth 1 --branch main https://github.com/luxonis/oak-examples.git
```

Use a descriptive branch name such as `feat/...`, `fix/...`, or `test/...`. Install development tools:

```bash
pip install -r requirements-dev.txt
```

## Making changes

### Example selection and implementation

- Compare the purpose and output with nearby examples in [INDEX.md](INDEX.md) and the category README. Adapt the closest example when the difference is small; explain any necessary overlap in the PR.
- Check the current DepthAI API and released `depthai-nodes` components before writing a custom node, recorder, synchronizer, filter, or UI. Use an existing component when it covers the example's purpose; explain custom behavior in the PR when it does not.
- Use concise `kebab-case` directory names for new examples.
- New examples on `main` should use DepthAI v3 patterns.
- Keep required runtime dependencies in the example's `requirements.txt`. Pin compatible released versions of DepthAI and depthai-nodes; check nearby examples and the APIs actually used when changing pins. Use a temporary commit dependency only while coordinating an unreleased upstream change, and replace it with a release before merging.
- List packages imported directly by the example explicitly, even if another dependency currently installs them. Prefer headless OpenCV when the example does not use OpenCV's desktop UI, and remove system GUI libraries that are no longer needed.
- Use the DepthAI Visualizer and its controls for visualization and interaction unless the example specifically requires another UI or output path. Use `logging` for operational messages.
- Keep example code and comments focused on the behavior readers need to understand. Remove dead options, unused UI, task-specific TODOs, version-history commentary, and compatibility branches for versions the example does not support.
- Keep media assets small and store demo media in `/media` when adding human-facing README material.
- Update the relevant top-level category README table when adding a new example.

### Example README

- Use nearby examples as loose structure guides: short purpose, optional `## Demo`, `## Usage` with requirements and options, `## Peripheral Mode` when supported, and `## Standalone Mode (RVC4 only)` when supported. Adapt the sections to the actual example and add headings where they help explain its behavior.
- Put run commands and their expected behavior under the appropriate mode. Check CLI options against the entrypoint and standalone settings against `oakapp.toml` or the backend launch script.
- Describe hardware requirements and limitations that affect whether someone can run the example. Add a compact screenshot or GIF when visual output is central and useful to judge.

### Agent documentation

Every example must have `AGENTS.md` and `compatibility.toml`. Keep both current when changing the example.

- Declare platforms, modes, device counts, capabilities, sockets, and runtime restrictions in `compatibility.toml`. Keep it comment-free. See [the schema and checker reference](docs/compatibility.md).
- Link `[compatibility.toml](compatibility.toml)` from the guide's `Quick Facts`; do not repeat its requirements in prose.
- Use `AGENTS.md` for architecture, runtime setup, safe modifications, and validation. Put non-obvious requirements the schema cannot express in `Constraints`, such as resource limits, calibration relationships, external services, and alternate input paths.
- Derive both files from current code and runtime configuration. Mention package versions only when they affect how an agent should work.
- Keep agent-critical details in the guide, even if they also appear in the human-facing `README.md`. Refer to [ESSENTIAL_KNOWLEDGE.md](ESSENTIAL_KNOWLEDGE.md) for shared concepts.

Start the guide with `# AGENTS.md` as its only H1. Use these H2 sections once, in order:

`Summary`, `Use This Example When`, `Do Not Use This Example When`, `Quick Facts`, `Read First`, `Architecture`, `Constraints`, `Related Examples`, `Validation`.

Optional H2 sections, in order:

- After `Architecture`: `Data Flow`, `Modification Guide`, `Common Adaptations`.
- After `Constraints`: `Non-Obvious Repo Conventions`.

Use H3 headings for any further structure. Keep the first `Summary` paragraph to one or two sentences; it supplies the generated [INDEX.md](INDEX.md) entry.

Install the [schema dependencies](docs/compatibility.md#commands), then validate from the repository root:

```bash
python3 scripts/validate_agents_docs.py
python3 scripts/check_compatibility.py --validate-all
```

CI checks file coverage, local manifest links, guide structure, and schema validity. These checks do not prove that an example runs on hardware.

### Testing

The runnability tests discover both `main.py`/`requirements.txt` scripts and frontend/backend app layouts. Peripheral tests build custom frontends and verify pipeline startup and static HTTP serving before measuring run duration. See [tests/README.md](tests/README.md) for prerequisites and coverage.

#### Required startup log

OAK4 standalone apps and custom frontend peripheral apps must log exactly `Pipeline started.` after successful pipeline startup. The test runners wait for this message before timing the run; oakctl's `App output:` header does not count.

Configure Python logging in the entrypoint:

```python
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

pipeline.start()
logger.info("Pipeline started.")
```

The message must reach stdout or stderr captured by `oakctl app run`. Helpers should use `logging.getLogger(__name__)` without configuring logging; ROS examples should use the ROS node logger. With a blocking `pipeline.run()`, use explicit startup and a processing loop so the message can be logged after startup succeeds.

#### Running tests

Run all example tests locally from the repository root:

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --root-dir . -- tests/
```

Run only peripheral tests:

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --root-dir . -- tests/test_examples_peripheral.py
```

Run tests for one example:

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --root-dir neural-networks/generic-example -- tests/
```

Useful local filters:

```bash
pytest -v -r a --log-cli-level=INFO --log-file=out.log --color=yes --platform rvc4 --python-version 3.12 --root-dir neural-networks/generic-example -- tests/
```

If an example is intentionally incompatible with a mode, platform, Python version, OS, or DepthAI version, add or update its rule in [tests/constants.py](tests/constants.py). See [tests/README.md](tests/README.md) for the known-failing rule format.

Before finishing, verify the example in a fresh environment with its declared requirements and run the most relevant local test command available for the change. If hardware or dependency constraints prevent local testing, state that explicitly in the PR.

### Bootstrap compatibility

- OAK project bootstrapping may use these examples as host-script or standalone project seeds; keep example `AGENTS.md` files usable outside the monorepo.
- Put cross-example references under a section named exactly `## Related Examples`; bootstrap tooling preserves that section when links are portable GitHub `main` URLs.
- Use GitHub URLs pinned to `main` for cross-example links, for example `https://github.com/luxonis/oak-examples/tree/main/custom-frontend/raw-stream`.
- Keep relative links scoped to files inside the example directory. Do not use `../` links to sibling or parent examples.

### Index maintenance

Regenerate [INDEX.md](INDEX.md) after adding, removing, moving, or materially changing an example:

```bash
python3 scripts/generate_agents_index.py
```

Do not hand-edit generated example entries in [INDEX.md](INDEX.md); update example metadata/docs or the generator instead.

Verify the generated index before finishing:

```bash
python3 scripts/generate_agents_index.py --check
```

CI runs the same check on pull requests.

## Making the PR

- Describe the problem, change, and validation. Link the related issue. For bug fixes, include reproduction steps, device/platform details, and relevant logs.
- Mark unfinished work as a draft and list open questions.
- Request review from the relevant issue participant or team lead. If unsure, assign `klemen1999` to route it.

## CI/CD requirements before merge

- Pre-commit must pass. Run it locally and push fixes if it fails.
- Tests must pass. Add the `testable` label to run tests for changed examples.
