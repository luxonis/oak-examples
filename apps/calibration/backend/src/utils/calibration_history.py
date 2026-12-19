"""Calibrations replaced by this app, kept per device so a flash can be undone."""

import json
import logging
import time
import uuid
from pathlib import Path

logger = logging.getLogger(__name__)

MAX_ENTRIES = 10


class CalibrationHistory:
    def __init__(self, directory: Path, device_id: str) -> None:
        self._path = directory / f"calibration-history-{device_id}.json"
        self._data = self._load()

    @property
    def entries(self):
        """Newest first, without the calibration payload."""
        return [
            {
                "id": entry["id"],
                "label": entry["label"],
                "createdAt": entry["createdAt"],
            }
            for entry in reversed(self._data["entries"])
        ]

    @property
    def poses_pending(self):
        """True after approximate FFC poses were flashed and before Dynamic Calibration solved them."""
        return self._data["posesPending"]

    def add(self, label: str, calibration: dict):
        self._data["entries"].append(
            {
                "id": uuid.uuid4().hex[:12],
                "label": label,
                "createdAt": time.time(),
                "calibration": calibration,
            }
        )
        self._data["entries"] = self._data["entries"][-MAX_ENTRIES:]
        self._save()

    def find(self, entry_id: str):
        """Return the entry with `entry_id`, or None when it was dropped from the history."""
        return next(
            (entry for entry in self._data["entries"] if entry["id"] == entry_id), None
        )

    def set_poses_pending(self, pending: bool):
        self._data["posesPending"] = pending
        self._save()

    def _load(self):
        try:
            return json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"entries": [], "posesPending": False}
        except (OSError, json.JSONDecodeError) as error:
            logger.warning(
                "Ignoring unreadable calibration history %s: %s", self._path, error
            )
            return {"entries": [], "posesPending": False}

    def _save(self):
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self._path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self._data), encoding="utf-8")
        temporary.replace(self._path)
