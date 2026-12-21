import depthai as dai


class FilterChain:
    """Edit a complete ImageFilters configuration in the order shown on screen."""

    def __init__(self, max_disparity: float):
        # Thresholds use encoded disparity units. Allow a 1% step across a surface.
        delta = max(1, min(255, round(max_disparity / 100)))
        filters = dai.node.ImageFilters
        speckle = []
        temporal = []
        spatial = []
        for size in (50, 150):
            blob = filters.SpeckleFilterParams()
            blob.enable = True
            blob.differenceThreshold = delta
            blob.speckleRange = size
            speckle.append((f"{size} px", blob))
        for alpha in (0.7, 0.3):
            history = filters.TemporalFilterParams()
            history.enable = True
            history.delta = delta
            history.alpha = alpha
            temporal.append((f"alpha {alpha}", history))
        for passes in (1, 2):
            smooth = filters.SpatialFilterParams()
            smooth.enable = True
            smooth.delta = delta
            smooth.numIterations = passes
            spatial.append((f"passes {passes}", smooth))

        self.settings = {
            "Speckle": speckle,
            "Temporal": temporal,
            "Spatial": spatial,
            "Median": [
                ("3x3", filters.MedianFilterParams.KERNEL_3x3),
                ("5x5", filters.MedianFilterParams.KERNEL_5x5),
            ],
        }
        self.order = list(self.settings)
        self.selected = 0
        self.level = dict.fromkeys(self.order, 0)

    def labels(self) -> list[str]:
        labels = []
        for i, name in enumerate(self.order):
            level = self.level[name]
            value = self.settings[name][level][0] if level >= 0 else "off"
            marker = ">" if i == self.selected else " "
            labels.append(f"{marker} {i + 1} {name}  {value}")
        return labels

    def handle_key(self, key: int) -> bool:
        """Return True only when the processing chain changes."""
        if ord("1") <= key <= ord("4"):
            self.selected = key - ord("1")
        elif key == ord("f"):
            name = self.order[self.selected]
            level = self.level[name] + 1
            self.level[name] = level if level < len(self.settings[name]) else -1
            return True
        elif key in (ord("["), ord("]")):
            target = self.selected + (1 if key == ord("]") else -1)
            if 0 <= target < len(self.order):
                self.order.insert(target, self.order.pop(self.selected))
                self.selected = target
                return True
        return False

    def config(self) -> dai.ImageFiltersConfig:
        # Send a complete chain to reset temporal history after edits.
        config = dai.ImageFiltersConfig()
        config.filterParams = [
            self.settings[name][self.level[name]][1]
            for name in self.order
            if self.level[name] >= 0
        ]
        return config
