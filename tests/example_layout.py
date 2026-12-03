from dataclasses import dataclass
from pathlib import Path
from typing import Optional


@dataclass(frozen=True)
class ExampleLayout:
    main: Path
    requirements: Path
    frontend: Optional[Path]


def resolve_example(example_dir: Path) -> Optional[ExampleLayout]:
    """Resolve script and frontend/backend layouts from an example root."""
    candidates = [(example_dir / "main.py", example_dir / "requirements.txt")]
    if (example_dir / "oakapp.toml").is_file():
        candidates.extend(
            (example_dir / "backend/src/main.py", example_dir / path)
            for path in ("backend/requirements.txt", "backend/src/requirements.txt")
        )
    for main, requirements in candidates:
        if main.is_file() and requirements.is_file():
            frontend = example_dir / "frontend"
            return ExampleLayout(
                main,
                requirements,
                frontend if (frontend / "package.json").is_file() else None,
            )
    return None
