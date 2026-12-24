"""Saved maps in the app storage and the mode the app runs in."""

import json
import logging
import re
import shutil
import threading
import time
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

NAME_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}")
NAME_RULE = "Map names use letters, digits, '_' and '-' (at most 64 characters)."


@dataclass(frozen=True)
class Mode:
    """``mapping`` (``map`` is where the map is saved on stop, if anywhere) or
    ``localization`` (``map`` is the saved map to localize in)."""

    kind: str
    map: str | None = None

    def describe(self):
        if self.kind == "localization":
            return f"localization in the saved map {self.map!r}"
        if self.map:
            return f"mapping; the map is saved as {self.map!r} when the app stops"
        return "mapping a new map"

    def to_json(self):
        return {"mode": self.kind, "map": self.map}


MAPPING = Mode("mapping")


def valid_name(name):
    return isinstance(name, str) and NAME_PATTERN.fullmatch(name) is not None


class MapStore:
    """Maps saved under ``work_dir/maps/NAME`` and the persisted mode in
    ``work_dir/mode.json``.

    The mode file records the last mode chosen in the frontend, so the app
    comes back in it after a restart of the app or the device. ``--map`` and
    ``--localize`` (or their environment variables) take precedence over it.
    """

    def __init__(self, work_dir):
        self.root = Path(work_dir) / "maps"
        self.root.mkdir(parents=True, exist_ok=True)
        self.mode_file = Path(work_dir) / "mode.json"
        self.lock = threading.Lock()

    def path(self, name):
        return self.root / name

    def info(self, name):
        """Summary of a saved map, or None when there is no complete map."""
        directory = self.path(name)
        marker = directory / "map.json"
        try:
            summary = json.loads(marker.read_text())
            saved = marker.stat().st_mtime
        except (OSError, ValueError):
            return None
        return {
            "name": name,
            "saved": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(saved)),
            "saved_unix": saved,
            "images": int(summary.get("images", 0)),
            "landmarks": int(summary.get("landmarks", 0)),
        }

    def list(self):
        """Saved maps, newest first. Half-written ``*.partial`` maps are skipped."""
        maps = []
        for marker in self.root.glob("*/map.json"):
            name = marker.parent.name
            if valid_name(name):
                info = self.info(name)
                if info is not None:
                    maps.append(info)
        return sorted(maps, key=lambda m: m["saved_unix"], reverse=True)

    def check_loadable(self, name):
        """Raise ValueError with a reason when ``name`` cannot be localized in."""
        if not valid_name(name):
            raise ValueError(NAME_RULE)
        info = self.info(name)
        if info is None:
            saved = ", ".join(m["name"] for m in self.list()) or "none"
            raise ValueError(f"No saved map named {name!r}. Saved maps: {saved}.")
        if info["landmarks"] == 0:
            raise ValueError(f"The map {name!r} has no landmarks.")
        return info

    def delete(self, name):
        if not valid_name(name):
            raise ValueError(NAME_RULE)
        directory = self.path(name)
        if not directory.is_dir():
            raise ValueError(f"No saved map named {name!r}.")
        shutil.rmtree(directory)

    def load_mode(self):
        """The persisted mode, or None when there is none or it is unreadable."""
        try:
            data = json.loads(self.mode_file.read_text())
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as error:
            logger.warning(
                f"Ignoring the unreadable mode file {self.mode_file}: {error}"
            )
            return None
        if data.get("mode") == "localization" and valid_name(data.get("map")):
            return Mode("localization", data["map"])
        return MAPPING

    def save_mode(self, mode):
        with self.lock:
            temporary = self.mode_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(mode.to_json()))
            temporary.replace(self.mode_file)
