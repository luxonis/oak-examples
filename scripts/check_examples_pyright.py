"""Run Pyright in each example's declared Python environment."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "tests"))
from example_layout import resolve_example  # noqa: E402

DEFAULT_PYTHON = "3.12"  # Same default as the peripheral runnability tests.

# Caching CUDA wheels can exhaust the runner's disk.
LARGE_ENVIRONMENTS = {
    "integrations/roboflow-workflow",
    "neural-networks/speech-recognition/whisper-tiny-en",
    "tutorials/custom-models/generate_model",
}


def git_files(repo):
    result = subprocess.check_output(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=repo,
    )
    return sorted(
        {
            Path(os.fsdecode(path))
            for path in result.split(b"\0")
            if path and os.path.lexists(repo / os.fsdecode(path))
        }
    )


def python_version(repo, root):
    for directory in (root, *root.parents):
        path = repo / directory / ".python-version"
        if path.is_file():
            value = path.read_text().strip()
            if not re.fullmatch(r"3\.(?:1[0-9]|[2-9][0-9])(?:\.\d+)?", value):
                raise ValueError(f"Unsupported Python version in {path}: {value!r}")
            return value
    return DEFAULT_PYTHON


def discover(repo):
    files = git_files(repo)
    requirements_files = [path for path in files if path.match("requirements*.txt")]
    environments = []
    for requirements in requirements_files:
        if requirements.name != "requirements.txt" or requirements.parts[0] in {
            "tests",
            "scripts",
            ".github",
            ".agents",
        }:
            continue
        root = requirements.parent
        for parent in requirements.parents:
            layout = resolve_example(repo / parent)
            if layout and layout.requirements == repo / requirements:
                root = parent
                break
        environments.append(
            {
                "root": root.as_posix(),
                "requirements": requirements.as_posix(),
                "studio_requirements": [
                    path.as_posix()
                    for path in requirements_files
                    if path.is_relative_to(root)
                ],
                "python": python_version(repo, requirements.parent),
                "files": [],
            }
        )
    owners = sorted(
        environments, key=lambda env: len(Path(env["root"]).parts), reverse=True
    )
    for path in files:
        if path.suffix != ".py":
            continue
        owner = next((env for env in owners if path.is_relative_to(env["root"])), None)
        if owner:
            owner["files"].append(path.relative_to(owner["root"]).as_posix())
    for env in environments:
        if not env["files"]:
            raise ValueError(f"No Python source found for {env['requirements']}")
    return environments


def select(environments, changed):
    if changed is None or any(
        path.startswith(("scripts/", "tests/", ".github/workflows/pyright.yml"))
        or Path(path).name == ".python-version"
        for path in changed
    ):
        return environments
    # A nested environment change also checks its enclosing example.
    return [
        env
        for env in environments
        if any(Path(path).is_relative_to(env["root"]) for path in changed)
    ]


def validate_removed_requirements(repo, environments, changed):
    if changed is None:
        return
    removed = [
        Path(path)
        for path in changed
        if Path(path).name == "requirements.txt"
        and not (repo / path).exists()
        and Path(path).parts[0] not in {"tests", "scripts", ".github", ".agents"}
    ]
    for path in git_files(repo) if removed else []:
        if path.suffix == ".py" and any(
            path.is_relative_to(req.parent) for req in removed
        ):
            if not any(path.is_relative_to(env["root"]) for env in environments):
                raise ValueError(
                    f"{path} lost its requirements file; Pyright coverage would be removed"
                )


def annotation(message, *, file=None, line=None, column=None):
    def escape(value):
        return str(value).replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")

    properties = ""
    if file:
        properties = " file=" + escape(file).replace(",", "%2C").replace(":", "%3A")
        if line:
            properties += f",line={line},col={column or 1}"
    print(f"::error{properties}::{escape(message)}")


# Script files are loaded by setScriptPath and receive these inputs from their pipelines.
# Give only these files the injected `node`; undefined host-side names remain errors.
SCRIPT_INPUTS = {
    "neural-networks/face-detection/gaze-estimation/utils/config_sender_script.py": {
        "frame_input": "ImgFrame",
        "config_input": "MessageGroup",
    },
    "neural-networks/pose-estimation/hand-pose/utils/script.py": {
        "frame_input": "ImgFrame",
        "num_configs_input": "Buffer",
        "config_input": "ImageManipConfig",
    },
    "neural-networks/speech-recognition/whisper-tiny-en/utils/led_changer_script.py": {
        "color_in": "NNData",
    },
}


def image_imports(root, output, workspace):
    """Read package source from the declared image without running ARM code or replacing it."""
    settings = root / "pyright-environment.json"
    if not settings.is_file():
        return []
    settings = json.loads(settings.read_text())
    base = tomllib.loads((root / "oakapp.toml").read_text())["base_image"]
    image = f"{base['service']}/{base['image_name']}:{base['image_tag']}"
    destination = workspace / "image-packages"
    destination.mkdir()
    container = subprocess.check_output(
        [
            "docker",
            "create",
            "--platform",
            "linux/arm64",
            "--entrypoint",
            "/bin/true",
            image,
        ],
        text=True,
        timeout=600,
    ).strip()
    try:
        for module in settings["image_modules"]:
            if not re.fullmatch(r"[a-zA-Z_]\w*", module):
                raise ValueError(f"Invalid image module: {module!r}")
            target = destination / module
            subprocess.run(
                [
                    "docker",
                    "cp",
                    f"{container}:{settings['site_packages']}/{module}",
                    str(target),
                ],
                check=True,
                timeout=120,
            )
        (output / "image.json").write_bytes(
            subprocess.check_output(
                ["docker", "image", "inspect", image],
                timeout=30,
            )
        )
    finally:
        subprocess.run(
            ["docker", "rm", container], check=True, capture_output=True, timeout=30
        )
    return [str(destination)]


def run_pyright(env, output, python, repo=REPO):
    output = output.resolve()
    scripts = {
        name: SCRIPT_INPUTS[str(Path(env["root"]) / name)]
        for name in env["files"]
        if str(Path(env["root"]) / name) in SCRIPT_INPUTS
    }
    if not scripts:
        return _run_pyright(env, output, python, repo)
    host = dict(env, files=[name for name in env["files"] if name not in scripts])
    analyses = (
        [_run_pyright(host, output / "host", python, repo)] if host["files"] else []
    )
    for index, (name, inputs) in enumerate(scripts.items()):
        directory = output / f"script-{index}"
        stubs = directory / "typings"
        stubs.mkdir(parents=True, exist_ok=True)
        fields = "\n".join(
            f"    {key}: _Input[dai.{value}]" for key, value in inputs.items()
        )
        (stubs / "__builtins__.pyi").write_text(
            "from typing import Generic, TypeVar, TypedDict\n"
            "import depthai as dai\n"
            "_T = TypeVar('_T')\n"
            "class _Input(Generic[_T]):\n    def get(self) -> _T: ...\n"
            "class _Output:\n    def send(self, message: dai.ADatatype) -> None: ...\n"
            f"class _Inputs(TypedDict):\n{fields}\n"
            "class _Node:\n    inputs: _Inputs\n    outputs: dict[str, _Output]\n"
            "    def warn(self, message: str) -> None: ...\n"
            "node: _Node\n"
        )
        analyses.append(
            _run_pyright(dict(env, files=[name]), directory, python, repo, stubs)
        )
    combined = dict(analyses[0])
    combined["generalDiagnostics"] = [
        d for a in analyses for d in a["generalDiagnostics"]
    ]
    combined["summary"] = {
        key: sum(a["summary"][key] for a in analyses) for key in analyses[0]["summary"]
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "analysis.json").write_text(json.dumps(combined, indent=2) + "\n")
    return combined


def _run_pyright(env, output, python, repo=REPO, stubs=None):
    """Run the pinned tool outside the example venv, resolving imports through it."""
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    root = repo / env["root"]
    files = [root / name for name in env["files"]]
    if not files or any(not path.is_file() for path in files):
        raise ValueError(
            "The selected environment must contain existing Python source files"
        )
    config = {
        "extends": str(REPO / "scripts/pyrightconfig.json"),
        "include": [os.path.relpath(path, output) for path in files],
        "extraPaths": [
            str(root),
            str(root / "backend/src"),
            str((repo / env["requirements"]).parent),
            *env.get("image_paths", []),
        ],
        "pythonVersion": ".".join(env["python"].split(".")[:2]),
        "pythonPlatform": "Linux",
    }
    if stubs is not None:
        config["stubPath"] = str(stubs.resolve())
    config_path = output / "pyrightconfig.json"
    config_path.write_text(json.dumps(config, indent=2) + "\n")
    child_env = dict(os.environ, DEPTHAI_TELEMETRY="0")
    for key in ("PYTHONPATH", "PYTHONHOME", "PYRIGHT_PYTHON_FORCE_VERSION"):
        child_env.pop(key, None)
    with (output / "analysis.json").open("w") as report, (output / "analysis.log").open(
        "w"
    ) as log:
        result = subprocess.run(
            [
                sys.executable,
                "-I",
                "-m",
                "pyright",
                "--outputjson",
                "--pythonpath",
                str(python),
                "--project",
                str(config_path),
            ],
            cwd=output,
            env=child_env,
            stdout=report,
            stderr=log,
            timeout=300,
        )
    analysis = json.loads((output / "analysis.json").read_text())
    summary = analysis["summary"]
    if result.returncode not in (0, 1) or bool(summary["errorCount"]) != bool(
        result.returncode
    ):
        raise RuntimeError(
            f"Pyright failed with exit code {result.returncode}; see analysis.log"
        )
    if summary["filesAnalyzed"] < len(files):
        raise RuntimeError(
            f"Pyright analyzed fewer than the {len(files)} selected files"
        )
    return analysis


def run_check(env, output, workspace, repo=REPO):
    output = output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = {"environment": env, "status": "error", "stage": "setup", "error": None}
    child_env = dict(os.environ, DEPTHAI_TELEMETRY="0", PYTHONNOUSERSITE="1")
    if env["root"] in LARGE_ENVIRONMENTS:
        child_env["UV_NO_CACHE"] = "1"
    # Never inherit a developer's alternate Python module search path.
    child_env.pop("PYTHONPATH", None)
    child_env.pop("PYTHONHOME", None)
    venv = workspace / "venv"
    python = venv / "bin" / "python"

    def command(args, stage, timeout=1200, stdout=None):
        report["stage"] = stage
        with (output / "setup.log").open("a") as log:
            log.write(f"\n{args!r}\n")
            log.flush()
            subprocess.run(
                args,
                cwd=repo / env["root"],
                env=child_env,
                stdout=stdout or log,
                stderr=log,
                check=True,
                timeout=timeout,
            )

    try:
        command(
            ["uv", "venv", "--python", env["python"], str(venv)],
            "create environment",
        )
        install = ["uv", "pip", "install", "--python", str(python)]
        if len(env["studio_requirements"]) > 1:
            combined = []
            for path in env["studio_requirements"]:
                combined.extend(["-r", str(repo / path)])
            command([*install, "--dry-run", *combined], "Studio dependency resolution")
        command(
            [*install, "-r", str(repo / env["requirements"])], "install requirements"
        )
        typing_requirements = (repo / env["requirements"]).with_name(
            "requirements-typing.txt"
        )
        if typing_requirements.is_file():
            command(
                [
                    *install,
                    "--no-deps",
                    "-r",
                    str(typing_requirements),
                ],
                "install type stubs",
            )
        command(
            ["uv", "pip", "check", "--python", str(python)], "dependency consistency"
        )
        with (output / "freeze.txt").open("w") as freeze:
            command(
                ["uv", "pip", "freeze", "--python", str(python)],
                "record package versions",
                stdout=freeze,
                timeout=60,
            )
        report["stage"] = "image imports"
        paths = image_imports(repo / env["root"], output, workspace)
        report["stage"] = "Pyright analysis"
        analysis = run_pyright(dict(env, image_paths=paths), output, python, repo)
        report["analysis"] = analysis
        report["status"] = "failed" if analysis["summary"]["errorCount"] else "passed"
        for problem in analysis["generalDiagnostics"]:
            if problem["severity"] != "error":
                continue
            location = problem["range"]["start"]
            annotation(
                f"{problem.get('rule', 'syntax')}: {problem['message']}",
                file=os.path.relpath(problem["file"], repo),
                line=location["line"] + 1,
                column=location["character"] + 1,
            )
    except (
        OSError,
        ValueError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as error:
        report["error"] = str(error)
        annotation(f"{env['root']}: {report['stage']} failed: {error}")
    (output / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(f"{env['root']}: {report['status']}", flush=True)
    return report


def summary(reports):
    failed = sum(r["status"] != "passed" for r in reports)
    if not reports:
        return "No examples selected for Pyright.\n"
    lines = [
        "## Example Pyright checks",
        "",
        f"**{len(reports) - failed} passed, {failed} failed**",
        "",
        "| Example | Result | Errors | Warnings |",
        "| --- | --- | ---: | ---: |",
    ]
    for report in sorted(
        reports, key=lambda r: (r["status"] == "passed", r["environment"]["root"])
    ):
        root = report["environment"]["root"].replace("|", r"\|")
        counts = report.get("analysis", {}).get("summary", {})
        result = "✅ Passed" if report["status"] == "passed" else "❌ Failed"
        if report["status"] == "error":
            result += f" ({report['stage']})"
        lines.append(
            f"| `{root}` | {result} | {counts.get('errorCount', '-')} | {counts.get('warningCount', '-')} |"
        )
    return "\n".join(lines) + "\n"


def run_checks(environments, output):
    reports = []
    for env in sorted(environments, key=lambda e: e["root"] not in LARGE_ENVIRONMENTS):
        print(f"Checking {env['root']}", flush=True)
        with tempfile.TemporaryDirectory() as tmp:
            reports.append(run_check(env, output / env["root"], Path(tmp)))
    text = summary(reports)
    print(text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a") as stream:
            stream.write(text)
    return int(any(r["status"] != "passed" for r in reports))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="List selected examples")
    plan.add_argument("--base", help="Compare this Git revision with HEAD")
    run = commands.add_parser("run", help="Run Pyright for all or selected examples")
    selection = run.add_mutually_exclusive_group()
    selection.add_argument("--example", help="Example root, relative to the repository")
    selection.add_argument(
        "--plan", type=Path, help="File produced by the plan command"
    )
    run.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    environments = discover(REPO)
    if args.command == "plan":
        changed = None
        if args.base:
            changed = (
                subprocess.check_output(
                    ["git", "diff", "--name-only", "-z", args.base, "HEAD"], cwd=REPO
                )
                .decode()
                .split("\0")
            )
            changed = [path for path in changed if path]
        validate_removed_requirements(REPO, environments, changed)
        environments = select(environments, changed)
        for env in environments:
            print(env["root"])
        return 0
    if args.example or args.plan:
        roots = (
            {Path(args.example).as_posix()}
            if args.example
            else set(args.plan.read_text().splitlines())
        )
        environments = [env for env in environments if env["root"] in roots]
        if missing := roots - {env["root"] for env in environments}:
            parser.error(f"No requirements environment found for {sorted(missing)}")
    return run_checks(environments, args.output)


if __name__ == "__main__":
    raise SystemExit(main())
