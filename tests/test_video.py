from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import cv2
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from lick_analysis.config import ViewerSettings
from lick_analysis.video import PiVideo
from prediction_video_viewer import PredictionVideoViewer


class VideoCapture:
    """Expose frame identity in the image, even when a seek lands early."""

    def __init__(self, timestamps_ms):
        self.timestamps_ms = timestamps_ms
        self.open("")

    def open(self, _path):
        self.position = 0
        return True

    def isOpened(self):
        return True

    def get(self, prop):
        if prop == cv2.CAP_PROP_FRAME_COUNT:
            return len(self.timestamps_ms)
        if prop == cv2.CAP_PROP_POS_MSEC:
            return self.timestamps_ms[self.position - 1]
        raise AssertionError(f"Unexpected property {prop}")

    def set(self, prop, value):
        if prop == cv2.CAP_PROP_POS_FRAMES:
            self.position = max(0, int(value) - 3)
        elif prop == cv2.CAP_PROP_POS_MSEC:
            self.position = max(0, int(np.searchsorted(self.timestamps_ms, value)) - 3)
        else:
            raise AssertionError(f"Unexpected property {prop}")
        return True

    def grab(self):
        if self.position == len(self.timestamps_ms):
            return False
        self.position += 1
        return True

    def retrieve(self):
        return True, np.full((2, 2, 3), self.position - 1, dtype=np.uint8)

    def read(self):
        return self.retrieve() if self.grab() else (False, None)

    def release(self):
        pass


class PiVideoTests(TestCase):
    def check_video_frames(self, camera_timestamps_ms, container_timestamps_ms):
        capture = VideoCapture(container_timestamps_ms)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "20261028_155145_422145.mp4"
            pts_path = path.with_suffix(".pts")
            np.savetxt(pts_path, camera_timestamps_ms)
            with patch("lick_analysis.video.cv2.VideoCapture", return_value=capture):
                video = PiVideo.open("lick", path, pts_path, ViewerSettings())
                self.addCleanup(video.close)
                for expected_index in (100, 101, 31, 100, 102, 119):
                    with self.subTest(frame=expected_index):
                        timestamp = video.start_time + pd.to_timedelta(
                            camera_timestamps_ms[expected_index], unit="ms",
                        )
                        frame, index, frame_time, difference_ms = video.nearest_frame(timestamp)
                        self.assertEqual(index, expected_index)
                        self.assertEqual(frame_time, timestamp)
                        self.assertEqual(difference_ms, 0)
                        np.testing.assert_array_equal(frame, expected_index)

    def test_random_seek_matches_sequential_frame_identity(self):
        timestamps = np.cumsum(np.tile([8.0, 8.0, 16.0], 40))
        self.check_video_frames(timestamps, timestamps - timestamps[0])

    def test_legacy_container_clock_uses_sequential_frame_indices(self):
        timestamps = np.cumsum(np.tile([8.0, 8.0, 16.0], 40))
        self.check_video_frames(timestamps, np.arange(len(timestamps)) * 10.0)



class PredictionVideoViewerTests(TestCase):
    def test_jumps_and_steps_show_the_predicted_frame(self):
        timestamps = np.cumsum(np.tile([8.0, 8.0, 16.0], 80))
        frame_numbers = np.arange(20, 230)
        predictions = pd.DataFrame({
            "frame": frame_numbers,
            "timestamp_ms": timestamps[frame_numbers],
            "contact_probability": np.full(len(frame_numbers), 0.5),
        })
        for write_sidecar in (True, False):
            with self.subTest(sidecar=write_sidecar), TemporaryDirectory() as directory:
                path = Path(directory) / "clip.mp4"
                if write_sidecar:
                    np.savetxt(path.with_suffix(".pts"), timestamps)
                capture = VideoCapture(timestamps - timestamps[0])
                with patch("lick_analysis.video.cv2.VideoCapture", return_value=capture):
                    viewer = PredictionVideoViewer(predictions, path)
                    try:
                        for target in (155, 55):
                            viewer._on_click(SimpleNamespace(
                                button=1, inaxes=viewer.zoom_axis, xdata=timestamps[target] / 1000,
                            ))
                            self.assertEqual(viewer.current_frame, target)
                            np.testing.assert_array_equal(viewer.image.get_array(), target)
                            viewer._on_key(SimpleNamespace(key="right"))
                            self.assertEqual(viewer.current_frame, target + 1)
                            np.testing.assert_array_equal(viewer.image.get_array(), target + 1)
                    finally:
                        viewer.close()
                        plt.close(viewer.figure)
