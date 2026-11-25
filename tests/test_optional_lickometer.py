import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from lick_analysis.session import Session
from lick_analysis.session_finder import generate_row


class OptionalLickometerTests(unittest.TestCase):
    def test_session_and_index_survive_lickometer_construction_failure(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            session_directory = (
                Path(temporary_directory)
                / "2026-11-05_12-06-58_validation_rat31"
            )
            (session_directory / "fiber01").mkdir(parents=True)

            with patch("lick_analysis.session.Lickometer", side_effect=OSError("unreadable")):
                session = Session(session_directory)
                row = generate_row(session_directory, "fiber01lick", "fiber01")

            self.assertIsNone(session.lickometer)
            self.assertEqual(row.capacitance, "")
            self.assertEqual(row.session, session_directory.name)


if __name__ == "__main__":
    unittest.main()
