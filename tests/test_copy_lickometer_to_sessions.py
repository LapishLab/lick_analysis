import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from copy_lickometer_to_sessions import (
    copy_recording,
    find_lickometer_files,
    find_sessions,
    match_files,
)


class CopyLickometerToSessionsTests(unittest.TestCase):
    def test_find_sessions_skips_folders_that_cannot_create_a_session(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            valid = root / "2026-11-05_12-00-00_validation_rat31"
            invalid_name = root / "2026-11-05_12-00-00_validation"
            missing_pi = root / "2026-11-05_13-00-00_validation_rat32"
            (valid / "fiber01").mkdir(parents=True)
            (invalid_name / "fiber01").mkdir(parents=True)
            missing_pi.mkdir()

            self.assertEqual([session.directory for session in find_sessions(root)], [valid])

    def test_matches_session_timestamp_without_video_and_copies_recording_files(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            session_folder = root / "2026-11-05_12-00-00_validation_rat31"
            (session_folder / "pi-data_001" / "fiber01").mkdir(parents=True)

            source = root / "lickometer" / "fiber01Lickometer_2026_11_05_115600.csv"
            source.parent.mkdir()
            source.write_text("recording")
            source.with_suffix(".mlk").write_text("metadata")
            source.with_suffix(".metadata.json").write_text('{"sample": 1}')
            (source.parent / "other_2026_11_05_115600.csv").touch()
            (source.parent / "invalid.csv").touch()

            sessions = find_sessions(root)
            recordings = find_lickometer_files(root)
            matches, unmatched = match_files(sessions, recordings)

            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0].datetime, datetime(2026, 11, 5, 12))
            self.assertEqual([recording.csv for recording in recordings], [source])
            self.assertEqual([recording.csv for recording in matches[session_folder]], [source])
            self.assertEqual(unmatched, [])

            actions = copy_recording(recordings[0], session_folder)
            self.assertEqual(
                actions,
                [
                    f"copied: {source.name}",
                    f"copied: {source.stem}.mlk",
                    f"copied: {source.stem}.metadata.json",
                ],
            )
            self.assertEqual((session_folder / "lickometer" / source.name).read_text(), "recording")
            self.assertEqual((session_folder / "lickometer" / f"{source.stem}.mlk").read_text(), "metadata")
            self.assertEqual((session_folder / "lickometer" / f"{source.stem}.metadata.json").read_text(), '{"sample": 1}')

            source.write_text("updated recording")
            source.with_suffix(".mlk").write_text("updated metadata")
            source.with_suffix(".metadata.json").write_text('{"sample": 2}')
            self.assertEqual(copy_recording(recordings[0], session_folder), actions)
            self.assertEqual((session_folder / "lickometer" / source.name).read_text(), "updated recording")
            self.assertEqual((session_folder / "lickometer" / f"{source.stem}.mlk").read_text(), "updated metadata")
            self.assertEqual((session_folder / "lickometer" / f"{source.stem}.metadata.json").read_text(), '{"sample": 2}')

    def test_copies_lick_raw_file_without_metadata(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            source = root / "lickometer" / "fiber01Lickometer_2026_11_05_115600.csv"
            source.parent.mkdir()
            source.write_text("recording")
            source.with_suffix(".lick").write_text("raw")
            session_folder = root / "session"

            recording = find_lickometer_files(root)[0]
            self.assertIsNone(recording.metadata)
            self.assertEqual(
                copy_recording(recording, session_folder),
                [f"copied: {source.name}", f"copied: {source.stem}.lick"],
            )
            self.assertEqual((session_folder / "lickometer" / f"{source.stem}.lick").read_text(), "raw")


if __name__ == "__main__":
    unittest.main()
