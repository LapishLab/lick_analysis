"""Copy root-level lickometer recordings into their matching session folders.

Lickometer files are paired to the timestamp in each session's folder name.
A lickometer file can start from five minutes before through thirty minutes
after the session start.

Run with ``python copy_lickometer_to_sessions.py PATH_TO_SESSION_ROOT``.
"""

import argparse
import shutil
from datetime import timedelta
from pathlib import Path

from lick_analysis.lickometer import Lickometer
from lick_analysis.session import Session

# SESSION_ROOT = Path(r"/datastar/behavior_rooms/fiber/A/")
SESSION_ROOT = Path(r"/datastar/behavior_rooms/lickometer/")
LICKOMETER_FOLDER_NAME = "lickometer"
EARLY_START_TOLERANCE = timedelta(minutes=5)
LATE_START_TOLERANCE = timedelta(minutes=30)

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


def find_lickometer_files(session_root: Path) -> list[Lickometer]:
    source_folder = session_root / LICKOMETER_FOLDER_NAME
    if not source_folder.is_dir():
        raise NotADirectoryError(f"Root lickometer folder not found: {source_folder}")

    files = []
    for csv_path in source_folder.rglob("*.csv"):
        try:
            lickometer = Lickometer(csv_path.parent, csv=csv_path)
        except ValueError:
            continue
        if lickometer.board_id.lower() == "fiber01lickometer":
            files.append(lickometer)
    return files


def match_files(
    sessions: list[Session], lickometer_files: list[Lickometer]
) -> tuple[dict[Path, list[Lickometer]], list[Lickometer]]:
    """Match every lickometer CSV in the allowed window to each session."""
    matches: dict[Path, list[Lickometer]] = {}
    matched_files: set[Path] = set()
    for session in sessions:
        start_time = session.datetime
        earliest = start_time - EARLY_START_TOLERANCE
        latest = start_time + LATE_START_TOLERANCE
        session_matches = [
            lickometer_file
            for lickometer_file in lickometer_files
            if earliest <= lickometer_file.datetime <= latest
        ]
        if session_matches:
            matches[session.directory] = sorted(
                session_matches, key=lambda item: item.datetime
            )
            matched_files.update(item.csv for item in session_matches)

    unmatched_files = [
        lickometer_file
        for lickometer_file in lickometer_files
        if lickometer_file.csv not in matched_files
    ]
    return matches, unmatched_files


def copy_recording(lickometer_file: Lickometer, session_folder: Path) -> list[str]:
    """Copy a matched CSV and any raw and metadata files it tracks."""
    destination_folder = session_folder / LICKOMETER_FOLDER_NAME
    source_files = [
        path
        for path in (lickometer_file.csv, lickometer_file.raw, lickometer_file.metadata)
        if path is not None
    ]

    destination_folder.mkdir(parents=True, exist_ok=True)
    copied = []
    for source in source_files:
        shutil.copy2(source, destination_folder / source.name)
        copied.append(f"copied: {source.name}")
    return copied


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
            offset = lickometer_file.datetime - session.datetime
            actions = copy_recording(lickometer_file, session.directory)
            print(
                f"{session.name}: {lickometer_file.csv.name} "
                f"(start offset {offset.total_seconds():.1f} s); {', '.join(actions)}"
            )

    for lickometer_file in unmatched_files:
        print(f"Unmatched lickometer file: {lickometer_file.csv}")


if __name__ == "__main__":
    main()
