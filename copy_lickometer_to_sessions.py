"""Copy root-level lickometer recordings into their matching session folders.

Lickometer files are paired to the timestamp in each session's folder name.
A lickometer file can start from five minutes before through thirty minutes
after the session start.

Run with ``python copy_lickometer_to_sessions.py PATH_TO_SESSION_ROOT``.
"""

import argparse
import shutil
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from lick_analysis.lickometer import Lickometer
from lick_analysis.session import Session

# SESSION_ROOT = Path(r"/datastar/behavior_rooms/fiber/A/")
SESSION_ROOT = Path(r"/datastar/behavior_rooms/lickometer/")
LICKOMETER_FOLDER_NAME = "lickometer"
EARLY_START_TOLERANCE = timedelta(minutes=5)
LATE_START_TOLERANCE = timedelta(minutes=30)

@dataclass(frozen=True)
class LickometerFile:
    csv_path: Path
    start_time: datetime


def find_sessions(session_root: Path) -> list[Session]:
    """Find sessions with valid folder names."""
    sessions: list[Session] = []

    for session_folder in sorted(session_root.iterdir(), key=lambda path: path.name.lower()):
        if not session_folder.is_dir() or session_folder.name == LICKOMETER_FOLDER_NAME:
            continue
        try:
            session = Session(session_folder)
        except Exception:
            continue
        sessions.append(session)

    return sessions


def find_lickometer_files(session_root: Path) -> list[LickometerFile]:
    source_folder = session_root / LICKOMETER_FOLDER_NAME
    if not source_folder.is_dir():
        raise NotADirectoryError(f"Root lickometer folder not found: {source_folder}")

    files = []
    for csv_path in source_folder.rglob("*.csv"):
        try:
            board_id, start_time = Lickometer.parse_filename(csv_path)
        except ValueError:
            continue
        if board_id.lower() == "fiber01lickometer":
            files.append(LickometerFile(csv_path, start_time))
    return files


def match_files(
    sessions: list[Session], lickometer_files: list[LickometerFile]
) -> tuple[dict[Path, list[LickometerFile]], list[LickometerFile]]:
    """Match every lickometer CSV in the allowed window to each session."""
    matches: dict[Path, list[LickometerFile]] = {}
    matched_files: set[Path] = set()
    for session in sessions:
        start_time = session.datetime
        earliest = start_time - EARLY_START_TOLERANCE
        latest = start_time + LATE_START_TOLERANCE
        session_matches = [
            lickometer_file
            for lickometer_file in lickometer_files
            if earliest <= lickometer_file.start_time <= latest
        ]
        if session_matches:
            matches[session.directory] = sorted(
                session_matches, key=lambda item: item.start_time
            )
            matched_files.update(item.csv_path for item in session_matches)

    unmatched_files = [
        lickometer_file
        for lickometer_file in lickometer_files
        if lickometer_file.csv_path not in matched_files
    ]
    return matches, unmatched_files


def copy_recording(lickometer_file: LickometerFile, session_folder: Path) -> list[str]:
    """Copy a matched CSV and its optional same-stem MLK file."""
    destination_folder = session_folder / LICKOMETER_FOLDER_NAME
    source_files = [lickometer_file.csv_path]
    mlk_path = lickometer_file.csv_path.with_suffix(".mlk")
    if mlk_path.is_file():
        source_files.append(mlk_path)

    destination_files = [destination_folder / source.name for source in source_files]
    for source, destination in zip(source_files, destination_files):
        if destination.exists() and not _same_file_contents(source, destination):
            raise FileExistsError(
                f"Refusing to overwrite different existing file: {destination}"
            )

    destination_folder.mkdir(parents=True, exist_ok=True)
    copied = []
    for source, destination in zip(source_files, destination_files):
        if destination.exists():
            copied.append(f"already present: {destination.name}")
            continue
        shutil.copy2(source, destination)
        copied.append(f"copied: {destination.name}")
    return copied


def _same_file_contents(first: Path, second: Path) -> bool:
    if first.stat().st_size != second.stat().st_size:
        return False
    with first.open("rb") as first_file, second.open("rb") as second_file:
        while True:
            first_chunk = first_file.read(1024 * 1024)
            second_chunk = second_file.read(1024 * 1024)
            if first_chunk != second_chunk:
                return False
            if not first_chunk:
                return True


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Match root lickometer files to session timestamps."
    )
    parser.add_argument(
        "session_root",
        nargs="?",
        type=Path,
        default=Path(SESSION_ROOT),
        help="root containing session folders and the root lickometer folder",
    )
    args = parser.parse_args()

    if not args.session_root.is_dir():
        raise NotADirectoryError(f"Session root does not exist: {args.session_root}")

    sessions = find_sessions(args.session_root)
    lickometer_files = find_lickometer_files(args.session_root)
    matches, unmatched_files = match_files(sessions, lickometer_files)

    for session in sessions:
        session_matches = matches.get(session.directory, [])
        if not session_matches:
            print(f"No lickometer file matched: {session.name}")
            continue

        for lickometer_file in session_matches:
            offset = lickometer_file.start_time - session.datetime
            try:
                actions = copy_recording(lickometer_file, session.directory)
            except FileExistsError as error:
                print(f"Conflict for {session.name}: {error}")
                continue
            print(
                f"{session.name}: {lickometer_file.csv_path.name} "
                f"(start offset {offset.total_seconds():.1f} s); {', '.join(actions)}"
            )

    for lickometer_file in unmatched_files:
        print(f"Unmatched lickometer file: {lickometer_file.csv_path}")


if __name__ == "__main__":
    main()
