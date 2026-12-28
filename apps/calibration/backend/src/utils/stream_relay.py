"""RemoteConnection topics that outlive the pipelines feeding them.

Every calibration change restarts the pipeline. Adding and removing topics on a
RemoteConnection while a browser is subscribed stalled its WebSocket server, so
each topic is created once, never removed, and fed by every later pipeline.
"""

import time

import depthai as dai

QUEUE_SIZE = 4
# RemoteConnection keeps at most three unsent messages per browser and drops the
# rest. The cameras deliver their frames together, so sending them back to back
# lost camera and depth frames, and a lost camera frame breaks up the H.264 video.
SEND_INTERVAL_S = 0.004


class StreamRelay:
    def __init__(self, visualizer: dai.RemoteConnection) -> None:
        self._visualizer = visualizer
        self._topics: dict[str, dai.MessageQueue] = {}
        self._sources: dict[str, dai.MessageQueue] = {}

    def add_topics(self, topics: dict[str, str]):
        """Create the topics in `topics` that do not exist yet; it maps topic names to panel groups.

        Topics are never removed, so a camera that is gone after a reconnect keeps an idle topic.
        """
        for name, group in topics.items():
            if name not in self._topics:
                self._topics[name] = self._visualizer.addTopic(
                    name, group, maxSize=QUEUE_SIZE, blocking=False
                )

    @property
    def active(self):
        """Names of the topics the current pipeline feeds."""
        return list(self._sources)

    def attach(self, outputs: dict[str, dai.Node.Output]):
        """Feed the topics from `outputs`; call before the pipeline starts."""
        # Blocking: a full non-blocking queue drops its oldest message inside the
        # queue lock. Freeing a message created by a Python host node needs the
        # GIL, which the main thread holds while it waits for that lock in
        # `tryGetAll`, so the app deadlocked. A blocking producer waits for
        # `forward` instead.
        self._sources = {
            name: output.createOutputQueue(maxSize=QUEUE_SIZE, blocking=True)
            for name, output in outputs.items()
        }

    def detach(self):
        self._sources = {}

    def forward(self):
        for name, source in self._sources.items():
            for message in source.tryGetAll():
                self._topics[name].send(message)
                if isinstance(message, (dai.EncodedFrame, dai.ImgFrame)):
                    time.sleep(SEND_INTERVAL_S)
