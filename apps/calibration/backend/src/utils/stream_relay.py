"""RemoteConnection topics that outlive the pipelines feeding them.

Every calibration change restarts the pipeline. Adding and removing topics on a
RemoteConnection while a browser is subscribed stalled its WebSocket server, so
the topics are created once and each pipeline's outputs are forwarded into them.
"""

import depthai as dai

QUEUE_SIZE = 4


class StreamRelay:
    def __init__(
        self, visualizer: dai.RemoteConnection, topics: dict[str, str]
    ) -> None:
        """Create one topic per name in `topics`, which maps topic names to their panel group."""
        self._topics = {
            name: visualizer.addTopic(name, group, maxSize=QUEUE_SIZE, blocking=False)
            for name, group in topics.items()
        }
        self._sources: dict[str, dai.MessageQueue] = {}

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
