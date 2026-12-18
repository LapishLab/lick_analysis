from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from numpy.typing import NDArray

from .config import ViewerSettings


# OpenCV reports decoded MP4 timestamps in milliseconds.
TIMESTAMP_TOLERANCE_MS = 0.001


class VideoFrames:
    """Decode frames by index, using camera timestamps to verify seeks when available."""

    def __init__(
        self,
        video_path: Path,
        settings: ViewerSettings,
        pts_path: Path | None = None,
    ):
        self.video_path = video_path
        self.frame_pts_ms = None
        if pts_path is not None:
            pts_ms = pd.to_numeric(
                pd.read_csv(pts_path, header=None).iloc[:, 0],
                errors="raise",
            ).to_numpy(dtype=np.float64)
            if not np.isfinite(pts_ms).all():
                raise ValueError(f"Non-finite frame timestamps in {pts_path}")
            self.frame_pts_ms = pts_ms

        self.capture = cv2.VideoCapture(str(video_path))
        try:
            if not self.capture.isOpened():
                raise RuntimeError(f"Could not open video {video_path}")
            self.frame_count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT))
            if self.frame_count < 1:
                raise ValueError(f"No frames were found for {video_path}")

            self.cache_size = settings.frame_cache_size
            self.sequential_decode_limit = settings.sequential_decode_limit
            self.display_max_width = settings.display_max_width
            self.container_time_offset_ms: float | None = None
            self.frame_cache: OrderedDict[int, NDArray[np.uint8]] = OrderedDict()
            self.next_frame_index: int | None = 0
            if self.frame_pts_ms is not None:
                self.frame_pts_ms = self.frame_pts_ms[:self.frame_count]
                self._check_container_timestamps()
        except Exception:
            self.capture.release()
            raise

    def _check_container_timestamps(self) -> None:
        """Check whether the MP4 uses the Pi's frame timestamps."""
        pts_ms = self.frame_pts_ms
        assert pts_ms is not None
        probe_count = min(8, len(pts_ms))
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
        offset_ms = decoded_pts_ms[0] - pts_ms[0]
        if (
            len(decoded_pts_ms) == probe_count
            and np.all(np.diff(pts_ms) > 2 * TIMESTAMP_TOLERANCE_MS)
            and np.allclose(
                decoded_pts_ms,
                pts_ms[:probe_count] + offset_ms,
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
        pts_ms = self.frame_pts_ms
        offset_ms = self.container_time_offset_ms
        if pts_ms is None or offset_ms is None or frame_index >= len(pts_ms):
            return None
        target_ms = pts_ms[frame_index] + offset_ms
        self.next_frame_index = None
        for preroll_ms in (250, 2_000):
            seek_ms = max(0.0, target_ms - preroll_ms)
            if not self.capture.set(cv2.CAP_PROP_POS_MSEC, seek_ms):
                continue
            # OpenCV estimates the seek position from the average frame rate.
            # Only the timestamp reported after grab identifies the result.
            estimated_start = np.searchsorted(
                pts_ms, seek_ms - offset_ms,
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
                if last_frame is not None and self.frame_count - index <= 300:
                    self.frame_count = index
                    return last_frame, index - 1
                raise RuntimeError(f"Could not decode frame {index} from {self.video_path}")
            self.next_frame_index = index + 1
            frame_rgb = self._cache_frame(index, frame_bgr)
        return frame_rgb, frame_index

    def read_frame(
        self,
        requested_frame_index: int,
    ) -> tuple[NDArray[np.uint8], int]:
        """Decode a frame by its sequential index and return the actual index."""
        if not 0 <= requested_frame_index < self.frame_count:
            raise ValueError(f"Frame {requested_frame_index} outside video {self.video_path}")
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

    def close(self) -> None:
        self.capture.release()


class PiVideo(VideoFrames):
    """A Pi video with wall-clock timestamps for synchronized display."""

    @classmethod
    def open(
        cls,
        pi_name: str,
        video_path: Path,
        pts_path: Path,
        settings: ViewerSettings,
    ) -> "PiVideo":
        start_time = pd.to_datetime(
            video_path.stem,
            format="%Y%m%d_%H%M%S_%f",
            errors="raise",
        )
        video = cls(video_path, settings, pts_path)
        video.pi_name = pi_name
        video.start_time = start_time
        pts_ms = video.frame_pts_ms
        assert pts_ms is not None
        video.frame_count = min(len(pts_ms), video.frame_count)
        pts_ms = pts_ms[:video.frame_count]
        video.sorted_frame_indices = np.argsort(pts_ms, kind="stable")
        video.sorted_pts_ms = pts_ms[video.sorted_frame_indices]
        return video

    def nearest_frame(
        self,
        target_time: pd.Timestamp,
    ) -> tuple[NDArray[np.uint8], int, pd.Timestamp, float]:
        """Decode the video frame nearest to a Pi wall-clock time."""
        target_pts_ms = (target_time - self.start_time).total_seconds() * 1_000
        if len(self.sorted_frame_indices) > self.frame_count:
            valid_pts = self.sorted_frame_indices < self.frame_count
            self.sorted_pts_ms = self.sorted_pts_ms[valid_pts]
            self.sorted_frame_indices = self.sorted_frame_indices[valid_pts]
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
        frame_rgb, frame_index = self.read_frame(requested_frame_index)
        pts_ms = self.frame_pts_ms
        assert pts_ms is not None
        frame_pts_ms = float(pts_ms[frame_index])
        frame_time = pd.Timestamp(
            self.start_time + pd.to_timedelta(frame_pts_ms, unit="ms")
        )
        difference_ms = float(
            (frame_time - target_time).total_seconds() * 1_000
        )
        return frame_rgb, frame_index, frame_time, difference_ms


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
