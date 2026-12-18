from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from .config import ViewerSettings


# OpenCV reports decoded MP4 timestamps in milliseconds.
TIMESTAMP_TOLERANCE_MS = 0.001


@dataclass
class PiVideo:
    """A Pi video with its wall-clock frame timestamps and decoder."""

    pi_name: str
    video_path: Path
    start_time: pd.Timestamp
    frame_pts_ms: NDArray[np.float64]
    sorted_pts_ms: NDArray[np.float64]
    sorted_frame_indices: NDArray[np.int64]
    capture: cv2.VideoCapture
    cache_size: int
    sequential_decode_limit: int
    display_max_width: int
    container_time_offset_ms: float | None = None
    frame_cache: OrderedDict[int, NDArray[np.uint8]] = field(
        default_factory=OrderedDict,
        init=False,
    )
    next_frame_index: int | None = field(default=0, init=False)

    @classmethod
    def open(
        cls,
        pi_name: str,
        video_path: Path,
        pts_path: Path,
        settings: ViewerSettings,
    ) -> "PiVideo":
        start_time = pd.Timestamp(
            pd.to_datetime(
                video_path.stem,
                format="%Y%m%d_%H%M%S_%f",
                errors="raise",
            )
        )
        pts_ms = pd.to_numeric(
            pd.read_csv(pts_path, header=None).iloc[:, 0],
            errors="raise",
        ).to_numpy(dtype=np.float64)
        if not np.isfinite(pts_ms).all():
            raise ValueError(f"Non-finite frame timestamps in {pts_path}")

        capture = cv2.VideoCapture(str(video_path))
        if not capture.isOpened():
            raise RuntimeError(f"Could not open video {video_path}")

        video_frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
        usable_frame_count = min(len(pts_ms), video_frame_count)
        if usable_frame_count == 0:
            capture.release()
            raise ValueError(f"No timestamped frames were found for {video_path}")

        pts_ms = pts_ms[:usable_frame_count]
        frame_indices = np.arange(usable_frame_count, dtype=np.int64)
        sort_order = np.argsort(pts_ms, kind="stable")

        video = cls(
            pi_name=pi_name,
            video_path=video_path,
            start_time=start_time,
            frame_pts_ms=pts_ms,
            sorted_pts_ms=pts_ms[sort_order],
            sorted_frame_indices=frame_indices[sort_order],
            capture=capture,
            cache_size=settings.frame_cache_size,
            sequential_decode_limit=settings.sequential_decode_limit,
            display_max_width=settings.display_max_width,
        )
        try:
            video._check_container_timestamps()
        except Exception:
            capture.release()
            raise
        return video

    def _check_container_timestamps(self) -> None:
        """Check whether the MP4 uses the Pi's frame timestamps."""
        probe_count = min(8, len(self.frame_pts_ms))
        decoded_pts_ms = []
        for _ in range(probe_count):
            success, frame_bgr = self.capture.read()
            if not success:
                break
            decoded_pts_ms.append(self.capture.get(cv2.CAP_PROP_POS_MSEC))
            self._cache_frame(len(decoded_pts_ms) - 1, frame_bgr)
        if not decoded_pts_ms:
            raise RuntimeError(f"Could not decode frames from {self.video_path}")
        self.next_frame_index = len(decoded_pts_ms)

        # Repaired MP4s carry the camera timestamps. Older muxes may carry
        # a different clock, in which case only sequential indices are safe.
        offset_ms = decoded_pts_ms[0] - self.frame_pts_ms[0]
        if (
            len(decoded_pts_ms) == probe_count
            and np.all(np.diff(self.frame_pts_ms) > 2 * TIMESTAMP_TOLERANCE_MS)
            and np.allclose(
                decoded_pts_ms,
                self.frame_pts_ms[:probe_count] + offset_ms,
                rtol=0,
                atol=TIMESTAMP_TOLERANCE_MS,
            )
        ):
            self.container_time_offset_ms = offset_ms

    def _prepare_frame(self, frame_bgr) -> NDArray[np.uint8]:
        """Convert a decoded frame to a display-sized RGB array."""
        height, width = frame_bgr.shape[:2]
        if width > self.display_max_width:
            scale = self.display_max_width / width
            frame_bgr = cv2.resize(
                frame_bgr,
                (self.display_max_width, round(height * scale)),
                interpolation=cv2.INTER_AREA,
            )

        return np.asarray(
            cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB),
            dtype=np.uint8,
        )

    def _cache_frame(
        self,
        frame_index: int,
        frame_bgr,
    ) -> NDArray[np.uint8]:
        """Prepare and retain a recently decoded frame."""
        frame_rgb = self._prepare_frame(frame_bgr)
        self.frame_cache[frame_index] = frame_rgb
        self.frame_cache.move_to_end(frame_index)
        while len(self.frame_cache) > self.cache_size:
            self.frame_cache.popitem(last=False)
        return frame_rgb

    def _seek_by_timestamp(self, frame_index: int) -> NDArray[np.uint8] | None:
        """Seek before the target and confirm the timestamp after decoding."""
        if self.container_time_offset_ms is None:
            return None
        target_ms = self.frame_pts_ms[frame_index] + self.container_time_offset_ms
        self.next_frame_index = None
        for preroll_ms in (250, 2_000):
            seek_ms = max(0.0, target_ms - preroll_ms)
            if not self.capture.set(cv2.CAP_PROP_POS_MSEC, seek_ms):
                continue
            # OpenCV estimates the seek position from the average frame rate.
            # Only the timestamp reported after grab identifies the result.
            estimated_start = np.searchsorted(
                self.frame_pts_ms, seek_ms - self.container_time_offset_ms,
            )
            for _ in range(frame_index - estimated_start + 300):
                if not self.capture.grab():
                    break
                decoded_ms = self.capture.get(cv2.CAP_PROP_POS_MSEC)
                if abs(decoded_ms - target_ms) <= TIMESTAMP_TOLERANCE_MS:
                    success, frame_bgr = self.capture.retrieve()
                    if success:
                        self.next_frame_index = frame_index + 1
                        return self._cache_frame(frame_index, frame_bgr)
                    break
                if decoded_ms > target_ms:
                    break
        return None

    def _read_sequentially(
        self, frame_index: int,
    ) -> tuple[NDArray[np.uint8], int]:
        """Count frames from a known position when a seek cannot be verified."""
        if self.next_frame_index is None or self.next_frame_index > frame_index:
            if not self.capture.open(str(self.video_path)):
                raise RuntimeError(f"Could not reopen video {self.video_path}")
            self.next_frame_index = 0

        start_index = self.next_frame_index
        cache_start = max(start_index, frame_index - self.sequential_decode_limit)
        for index in range(start_index, cache_start):
            if not self.capture.grab():
                self.next_frame_index = None
                raise RuntimeError(f"Could not decode frame {index} from {self.video_path}")
            self.next_frame_index = index + 1

        for index in range(cache_start, frame_index + 1):
            success, frame_bgr = self.capture.read()
            if not success:
                self.next_frame_index = None
                # Some interrupted recordings list extra frames at the end.
                last_frame = self.frame_cache.get(index - 1)
                if last_frame is not None and len(self.frame_pts_ms) - index <= 300:
                    self.frame_pts_ms = self.frame_pts_ms[:index]
                    valid_pts = self.sorted_frame_indices < index
                    self.sorted_pts_ms = self.sorted_pts_ms[valid_pts]
                    self.sorted_frame_indices = self.sorted_frame_indices[valid_pts]
                    return last_frame, index - 1
                raise RuntimeError(f"Could not decode frame {index} from {self.video_path}")
            self.next_frame_index = index + 1
            frame_rgb = self._cache_frame(index, frame_bgr)
        return frame_rgb, frame_index

    def _decode_frame(
        self,
        requested_frame_index: int,
    ) -> tuple[NDArray[np.uint8], int]:
        """Decode via cache, sequential reads, or a random seek."""
        cached_frame = self.frame_cache.get(requested_frame_index)
        if cached_frame is not None:
            self.frame_cache.move_to_end(requested_frame_index)
            return cached_frame, requested_frame_index

        nearby = (
            self.next_frame_index is not None
            and 0 <= requested_frame_index - self.next_frame_index < self.sequential_decode_limit
        )
        if not nearby:
            frame_rgb = self._seek_by_timestamp(requested_frame_index)
            if frame_rgb is not None:
                return frame_rgb, requested_frame_index
        return self._read_sequentially(requested_frame_index)

    def nearest_frame(
        self,
        target_time: pd.Timestamp,
    ) -> tuple[NDArray[np.uint8], int, pd.Timestamp, float]:
        """Decode the video frame nearest to a Pi wall-clock time."""
        target_pts_ms = (target_time - self.start_time).total_seconds() * 1_000
        insertion_index = int(np.searchsorted(self.sorted_pts_ms, target_pts_ms))
        candidate_indices = [
            index
            for index in (insertion_index - 1, insertion_index)
            if 0 <= index < len(self.sorted_pts_ms)
        ]
        nearest_index = min(
            candidate_indices,
            key=lambda index: abs(self.sorted_pts_ms[index] - target_pts_ms),
        )

        requested_frame_index = int(self.sorted_frame_indices[nearest_index])
        frame_rgb, frame_index = self._decode_frame(requested_frame_index)
        frame_pts_ms = float(self.frame_pts_ms[frame_index])
        frame_time = pd.Timestamp(
            self.start_time + pd.to_timedelta(frame_pts_ms, unit="ms")
        )
        difference_ms = float(
            (frame_time - target_time).total_seconds() * 1_000
        )
        return frame_rgb, frame_index, frame_time, difference_ms

    def close(self) -> None:
        self.capture.release()


def open_pi_videos(
    camera_files: dict[str, tuple[Path, Path]],
    settings: ViewerSettings,
) -> dict[str, PiVideo]:
    """Open every Pi video, closing prior videos if a later one fails."""
    videos: dict[str, PiVideo] = {}
    try:
        for pi_name, (video_path, pts_path) in camera_files.items():
            videos[pi_name] = PiVideo.open(
                pi_name,
                video_path,
                pts_path,
                settings,
            )
    except Exception:
        for video in videos.values():
            video.close()
        raise
    return videos
