"""Restarts the SLAM when it has lost track for too long, diverged or uses too much memory, and starts the map
over with it.

A fresh okvis_live frees the memory the old one held (it keeps every keyframe) and starts a new SLAM world
frame. Poses of the new run cannot be related to the old map, so the voxel map, the trajectory and the
placed objects are cleared with it; with --save-ply the old map is written to its own file first.
"""

import logging
import time
from pathlib import Path

from .slam import SlamWatchdog, rss_mib

logger = logging.getLogger(__name__)


def segment_path(path, n):
    """map.ply -> map.1.ply for the map of SLAM run n."""
    path = Path(path)
    return path.with_name(f"{path.stem}.{n}{path.suffix or '.ply'}")


class SlamResetter:
    def __init__(self, slam, mapper, objects, lost_s, save_ply=None, max_rss_mib=0):
        self.slam = slam
        self.max_rss_mib = float(
            max_rss_mib
        )  # okvis_live memory that starts a new SLAM run; 0: no limit
        self._rss_checked = 0.0
        self.mapper = mapper
        self.objects = objects
        self.watchdog = SlamWatchdog(lost_s)
        self.save_ply = save_ply
        self.resets = 0
        self.last = None  # (monotonic time, reason) of the last reset
        self.reinit_s = []  # seconds from each reset to the first tracked pose
        self._waiting_since = None

    @property
    def enabled(self):
        return self.watchdog.lost_s > 0

    def on_pose(self, t_ns, p, R, quality, flags):
        """The SLAM pose callback: feeds the map and the watchdog."""
        self.mapper.on_pose(t_ns, p, R, quality)
        self.watchdog.on_pose(t_ns, p, quality, flags, time.monotonic())

    def start(self):
        self.watchdog.reset(time.monotonic())
        self.slam.start()

    def check(self, now=None):
        """Call regularly. Resets when the watchdog or a stopped SLAM process asks for it; returns the reason."""
        now = time.monotonic() if now is None else now
        if self._waiting_since is not None and self.slam.tracking_since is not None:
            self.reinit_s.append(
                round(self.slam.tracking_since - self._waiting_since, 1)
            )
            self._waiting_since = None
            logger.info(f"SLAM tracking again {self.reinit_s[-1]} s after the reset.")
        reason = self.watchdog.reason(now)
        if reason is None and self.max_rss_mib > 0 and now - self._rss_checked >= 1.0:
            self._rss_checked = now
            rss = rss_mib(self.slam.pid())
            if rss is not None and rss > self.max_rss_mib:
                reason = (
                    f"okvis_live memory {rss:.0f} MiB over {self.max_rss_mib:.0f} MiB"
                )
        if reason is None and not self.slam.alive():
            if not self.enabled:
                raise RuntimeError(f"The SLAM process stopped: {self.slam.error}")
            reason = f"process stopped ({self.slam.error})"
        if reason is not None:
            self.reset(reason, now)
        return reason

    def reset(self, reason, now=None):
        now = time.monotonic() if now is None else now
        rss = rss_mib(self.slam.pid())
        st = self.mapper.state()
        # The status overlay reads these from the map node thread: set the record before the count it goes with.
        self.last = (now, reason)
        self.resets += 1
        logger.warning(
            f"SLAM reset {self.resets}: {reason}. okvis_live RSS before {rss if rss is None else round(rss)} MiB, "
            f"{self.slam.keyframes} keyframes, {self.slam.poses} poses; clearing {st['occupied']} occupied voxels "
            f"and {self.objects.state()['objects']} objects."
        )
        self.slam.stop()
        if self.save_ply:
            path = segment_path(self.save_ply, self.resets)
            path.write_bytes(self.mapper.map.ply())
            logger.info(f"Voxel map before the reset saved to {path}")
        self.mapper.clear()
        self.objects.clear()
        self.watchdog.reset(now)
        self._waiting_since = time.monotonic()
        self.slam.start()

    def status(self, now=None):
        """A line for the status overlay, or None."""
        resets, last = (
            self.resets,
            self.last,
        )  # one snapshot: a reset may be under way in another thread
        if not resets or last is None:
            return None
        now = time.monotonic() if now is None else now
        return f"SLAM resets: {resets} (last {now - last[0]:.0f} s ago: {last[1]})"
