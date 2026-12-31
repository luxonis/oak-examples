import logging
from pathlib import Path

from box import Box

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class YamlFilesLoader:
    """Loads all YAML configuration files and exposes them as Box objects."""

    def __init__(self, base_dir: Path):
        self._base: Path = base_dir
        self.nn: Box | None = None
        self.camera: Box | None = None

    def load_all(self):
        logger.info(f"[YamlConfigManager] Loading from: {self._base.resolve()}")

        def safe_load(name: str, file: str) -> Box:
            path = self._base / file
            if not path.exists():
                raise FileNotFoundError(f"Missing YAML: {path}")
            logger.info(f"[YamlConfigManager] ✓ Loaded {name}: {path.name}")
            return Box.from_yaml(filename=path)

        self.nn = safe_load("nn", "nn.yaml")
        self.camera = safe_load("video", "camera.yaml")
        self.reference_adaptation = safe_load(
            "reference_adaptation", "reference_adaptation.yaml"
        )
