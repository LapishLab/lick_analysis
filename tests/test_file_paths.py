import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from lick_analysis.lickometer import Lickometer
from lick_analysis.pi import Pi
from lick_analysis.session import Session


class SessionTests(unittest.TestCase):
    def test_lickometer_finds_optional_raw_and_metadata_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            directory = Path(temporary_directory)
            csv = directory / "test_2026_11_05_130812.csv"
            csv.touch()

            recording = Lickometer(directory)
            self.assertIsNone(recording.raw)
            self.assertIsNone(recording.metadata)

            lick = csv.with_suffix(".lick")
            lick.touch()
            metadata = csv.with_suffix(".metadata.json")
            metadata.touch()
            recording = Lickometer(directory, csv=csv)
            self.assertEqual(recording.raw, lick)
            self.assertEqual(recording.metadata, metadata)

            mlk = csv.with_suffix(".mlk")
            mlk.touch()
            self.assertEqual(Lickometer(directory).raw, mlk)

    def test_lickometer_rejects_missing_and_invalid_recordings(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            session = Path(temporary_directory)
            directory = session / "lickometer"
            with self.assertRaises(NotADirectoryError):
                Lickometer(directory)

            directory.mkdir()
            with self.assertRaises(FileNotFoundError):
                Lickometer(directory)

            csv = directory / "trace.csv"
            csv.touch()
            with self.assertRaisesRegex(ValueError, "Invalid lickometer CSV filename"):
                Lickometer(directory)

            csv.rename(directory / "test_2026_02_30_130812.csv")
            with self.assertRaises(ValueError):
                Lickometer(directory)

            (directory / "test_2026_11_05_130812.csv").touch()
            with self.assertRaisesRegex(ValueError, "Found 2 lickometer CSVs"):
                Lickometer(directory)

    def test_session_extracts_recording_datetimes(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            session = Path(temporary_directory) / "2026-11-05_12-06-58_validation_rat31"
            pi = session / "fiber01"
            for relative_path in (
                "cam/20261105_120729_126317.mp4",
                "gpio/20261105_120728_023100.csv",
                "mic/20261105_120730_000001.wav",
            ):
                path = pi / relative_path
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            lickometer = session / "lickometer" / "test_2026_11_05_130812.csv"
            lickometer.parent.mkdir()
            lickometer.touch()

            paths = Session(session)
            self.assertEqual(paths.directory, session)
            self.assertEqual(paths.name, session.name)
            self.assertEqual(paths.experiment, "validation")
            self.assertEqual(paths.id, "31")
            self.assertEqual(paths.datetime, datetime(2026, 11, 5, 12, 6, 58))
            self.assertEqual(paths.pis["fiber01"].camera.datetime, datetime(2026, 11, 5, 12, 7, 29, 126317))
            self.assertEqual(paths.pis["fiber01"].gpio.datetime, datetime(2026, 11, 5, 12, 7, 28, 23100))
            self.assertEqual(paths.pis["fiber01"].microphone.datetime, datetime(2026, 11, 5, 12, 7, 30, 1))
            self.assertIsInstance(paths.lickometer, Lickometer)
            self.assertEqual(paths.lickometer.directory, lickometer.parent)
            self.assertEqual(paths.lickometer.csv, lickometer)
            self.assertEqual(paths.lickometer.datetime, datetime(2026, 11, 5, 13, 8, 12))
            self.assertEqual(paths.lickometer.board_id, "test")

    def test_recording_datetime_parsers_handle_missing_and_invalid_names(self):
        self.assertIsNone(Pi.parse_datetime(None))
        self.assertIsNone(Pi.parse_datetime(Path("video.mp4")))
        self.assertIsNone(Pi.parse_datetime(Path("20260230_120729_126317.mp4")))
        self.assertEqual(Pi.parse_datetime(Path("20261105_120729.mp4")), datetime(2026, 11, 5, 12, 7, 29))
        for path in (
            None,
            Path("trace.csv"),
            Path("2026_11_05_130812.csv"),
            Path("test_2026_02_30_130812.csv"),
        ):
            with self.subTest(path=path), self.assertRaises(ValueError):
                Lickometer.parse_filename(path)
        self.assertEqual(
            Lickometer.parse_filename(Path("fiber01Lickometer_2026_11_05_130812.csv")),
            ("fiber01Lickometer", datetime(2026, 11, 5, 13, 8, 12)),
        )
        self.assertEqual(
            Lickometer.parse_filename(Path("board_A_2026_11_05_130812.csv")),
            ("board_A", datetime(2026, 11, 5, 13, 8, 12)),
        )

    def test_session_parses_name(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            valid_datetime = datetime(2026, 11, 5, 12, 6, 58)
            for name, expected in (
                ("2026-11-05_12-06-58_validation_rat31", (valid_datetime, "validation", "31")),
                ("2026-11-05_12-06-58_NAc_dlight_ratA-1", (valid_datetime, "NAc_dlight", "a-1")),
                ("2026-11-05_12-06-58_validation_GroupAlpha", (valid_datetime, "validation", "alpha")),
            ):
                with self.subTest(name=name):
                    session = root / name
                    (session / "fiber01").mkdir(parents=True)
                    (session / "lickometer").mkdir()
                    parsed = Session(session)
                    self.assertEqual(Session.parse_name(name), expected)
                    self.assertEqual((parsed.datetime, parsed.experiment, parsed.id), expected)
                    self.assertIsNone(parsed.lickometer)

            for name in (
                "2026-11-05_12-06-58",
                "2026-11-05_validation_rat31",
                "2026-02-30_12-06-58_validation_rat31",
                "2026-11-05_25-06-58_validation_rat31",
                "2026-11-05_12-06-58_validation",
                "2026-11-05_12-06-58_validation_rat",
                "2026-11-05_12-06-58_groupAlpha_validation",
            ):
                with self.subTest(name=name):
                    session = root / name
                    (session / "fiber01").mkdir(parents=True)
                    with self.assertRaisesRegex(ValueError, "Invalid session"):
                        Session.parse_name(name)
                    with self.assertRaisesRegex(ValueError, "Invalid session"):
                        Session(session)


if __name__ == "__main__":
    unittest.main()
