import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from lick_analysis import AudioPi, GpioPi, Pi, VideoPi
from lick_analysis.session_finder import generate_row


class PiSubclassTests(unittest.TestCase):
    def test_failed_recording_does_not_prevent_other_recordings(self):
        recording_types = {
            "GpioPi": ("gpio", GpioPi),
            "AudioPi": ("microphone", AudioPi),
            "VideoPi": ("camera", VideoPi),
        }
        with tempfile.TemporaryDirectory() as temporary_directory:
            for class_name, (attribute, _) in recording_types.items():
                with self.subTest(class_name=class_name):
                    with patch(f"lick_analysis.pi.{class_name}", side_effect=OSError("recording failed")):
                        pi = Pi(Path(temporary_directory))
                    self.assertIsNone(getattr(pi, attribute))
                    for other_attribute, other_type in recording_types.values():
                        if other_attribute != attribute:
                            self.assertIsInstance(getattr(pi, other_attribute), other_type)

    def test_each_subclass_finds_its_recording_through_pi(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            gpio_csv = directory / "gpio" / "20261105_120728.csv"
            audio = directory / "mic" / "20261105_120730.wav"
            video = directory / "cam" / "20261105_120729.mp4"
            for path in (gpio_csv, audio, video):
                path.parent.mkdir()
                path.touch()
            audio_csv = audio.with_suffix(".csv")
            video_pts = video.with_suffix(".pts")
            audio_csv.touch()
            video_pts.touch()

            gpio_pi = GpioPi(directory)
            audio_pi = AudioPi(directory)
            video_pi = VideoPi(directory)
            pi = Pi(directory)

            self.assertIsInstance(gpio_pi, Pi)
            self.assertIsInstance(audio_pi, Pi)
            self.assertIsInstance(video_pi, Pi)
            self.assertEqual(gpio_pi.csv, gpio_csv)
            self.assertEqual(audio_pi.audio, audio)
            self.assertEqual(audio_pi.csv, audio_csv)
            self.assertEqual(video_pi.video, video)
            self.assertEqual(video_pi.pts, video_pts)
            self.assertEqual(pi.gpio.csv, gpio_csv)
            self.assertEqual(pi.microphone.audio, audio)
            self.assertEqual(pi.camera.video, video)
            self.assertEqual(pi.gpio.datetime, datetime(2026, 11, 5, 12, 7, 28))
            self.assertEqual(pi.microphone.datetime, datetime(2026, 11, 5, 12, 7, 30))
            self.assertEqual(pi.camera.datetime, datetime(2026, 11, 5, 12, 7, 29))
            self.assertFalse(hasattr(pi, "video"))
            self.assertFalse(hasattr(pi, "video_pts"))
            self.assertFalse(hasattr(pi, "video_datetime"))

    def test_missing_companion_files_remain_optional(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            (directory / "mic").mkdir()
            (directory / "mic" / "20261105_120730.wav").touch()
            (directory / "cam").mkdir()
            (directory / "cam" / "20261105_120729.mp4").touch()

            pi = Pi(directory)
            self.assertIsNone(pi.gpio.csv)
            self.assertIsNone(pi.microphone.csv)
            self.assertIsNone(pi.camera.pts)

    def test_session_index_allows_failed_camera_construction(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            session = Path(temporary_directory) / "2026-11-05_12-06-58_validation_rat31"
            (session / "fiber01").mkdir(parents=True)
            with patch("lick_analysis.pi.VideoPi", side_effect=OSError("camera unavailable")):
                row = generate_row(session, "fiber01", "fiber01")
            self.assertEqual(row.lick_video, "")
            self.assertEqual(row.top_video, "")


if __name__ == "__main__":
    unittest.main()
