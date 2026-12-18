import numpy as np
import depthai as dai


class IdentificationNode(dai.node.HostNode):
    """A host node that re-identifies objects based on their embeddings similarity to a database of embeddings.

    Attributes
    ----------
    csim : float
        The cosine similarity threshold used for merging.
    label_basename : str
        The basename of the labels (e.g., "person"). The labels will be in the format "basename_0", "basename_1", etc.
    """

    def __init__(self) -> None:
        super().__init__()
        self._cos_sim_threshold = None
        self._label_basename = None
        self._embeddings_dict = {}

    def setCosSimThreshold(self, csim: float) -> None:
        """Sets the cosine similarity threshold.

        @param csim: The cosine similarity threshold.
        @type csim: float
        """
        if not isinstance(csim, float):
            raise TypeError("Cosine similarity threshold must be a float.")
        if csim < 0 or csim > 1:
            raise ValueError("Cosine similarity threshold must be between 0 and 1.")
        self._cos_sim_threshold = csim

    def setLabelBasename(self, label_basename: str) -> None:
        """Sets the basename of the labels.

        @param label_basename: The basename of the labels.
        @type label_basename: str
        """
        if not isinstance(label_basename, str):
            raise TypeError("Label basename must be a string.")
        self._label_basename = label_basename

    def build(
        self, gather_data_msg, csim: float = 0.5, label_basename: str = "person"
    ) -> "IdentificationNode":
        self.link_args(gather_data_msg)
        self.setCosSimThreshold(csim)
        self.setLabelBasename(label_basename)
        return self

    def process(self, gather_data_msg) -> None:
        dets_msg: dai.ImgDetections = gather_data_msg.reference_data
        assert isinstance(dets_msg, dai.ImgDetections)

        rec_msg_list = gather_data_msg.items
        assert isinstance(rec_msg_list, list)
        assert all(isinstance(msg, dai.NNData) for msg in rec_msg_list)

        embeddings = [rec.getTensor("output", dequantize=True) for rec in rec_msg_list]
        labels = self._match_labels(embeddings)
        for detection, label, embedding in zip(dets_msg.detections, labels, embeddings):
            detection.labelName = label
            self._embeddings_dict[label] = embedding

        self.out.send(dets_msg)

    def _match_labels(self, embeddings: list[np.ndarray]) -> list[str]:
        """Match against the previous gallery, reserving each identity once per frame."""
        candidates = []
        for index, embedding in enumerate(embeddings):
            for label, saved in self._embeddings_dict.items():
                similarity = self._cos_sim(embedding, saved)
                if similarity >= self._cos_sim_threshold:
                    candidates.append((similarity, index, label))

        # Give the strongest match first choice, regardless of detection order.
        matches = {}
        used = set()
        for _, index, label in sorted(
            candidates, key=lambda item: item[0], reverse=True
        ):
            if index not in matches and label not in used:
                matches[index] = label
                used.add(label)

        next_id = len(self._embeddings_dict)
        for index in range(len(embeddings)):
            if index not in matches:
                matches[index] = f"{self._label_basename}_{next_id}"
                next_id += 1
        return [matches[index] for index in range(len(embeddings))]

    def _cos_sim(self, X: np.ndarray, Y: np.ndarray) -> float:
        Y = Y.T
        result = np.dot(X, Y) / (np.linalg.norm(X) * np.linalg.norm(Y, axis=0))
        return result.item()
