#!/usr/bin/env python3
"""CLI for validating example compatibility files and checking connected devices."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.compatibility.checker import main


if __name__ == "__main__":
    raise SystemExit(main())
