"""Copy root-level lickometer recordings into their matching session folders.

Lickometer files are paired to the timestamp in each session's folder name.
A lickometer file can start from five minutes before through thirty minutes
after the session start.

Run with ``python copy_lickometer_to_sessions.py PATH_TO_SESSION_ROOT``.
Use ``--no-skip-on-existing`` to copy into sessions with existing recordings.
"""

import argparse
import shutil
from datetime import timedelta
from pathlib import Path

from lick_analysis.lickometer import Lickometer
from lick_analysis.session import Session

# SESSION_ROOT = Path(r"/datastar/behavior_rooms/fiber/A/")
SESSION_ROOT = r"/datastar/behavior_rooms/lickometer/"
LICKOMETER_FOLDER_NAME = "lickometer"
EARLY_START_TOLERANCE = timedelta(minutes=5)
LATE_START_TOLERANCE = timedelta(minutes=10)


def parse_args(skip_on_existing: bool = True) -> argparse.Namespace:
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
    parser.add_argument(
        "--skip-on-existing",
        action=argparse.BooleanOptionalAction,
        default=skip_on_existing,
        help="skip sessions whose lickometer folder already contains recording files",
    )
    return parser.parse_args()


def main(skip_on_existing: bool = True) -> None:
    args = parse_args(skip_on_existing)

    if not args.session_root.is_dir():
        raise NotADirectoryError(f"Session root does not exist: {args.session_root}")

    sessions = find_sessions(args.session_root)
    lickometer_files = find_lickometer_files(args.session_root)
    matches = match_files(sessions, lickometer_files)

    for session in sessions:
        if args.skip_on_existing and has_existing_recording(session.directory):
            print(f"Skipped {session.name}: existing lickometer files")
            continue

        session_matches = matches.get(session.directory, [])
        if not session_matches:
            print(f"No lickometer file matched: {session.name}")
            continue

        for lickometer_file in session_matches:
            offset = lickometer_file.datetime - session.datetime
            actions = copy_recording(lickometer_file, session.directory, skip_on_existing=False)
            print(
                f"{session.name}: {lickometer_file.csv.name} "
                f"(start offset {offset.total_seconds():.1f} s); {', '.join(actions)}"
            )


def find_sessions(session_root: Path) -> list[Session]:
    """Find sessions with valid folder names."""
    sessions: list[Session] = []
    for p in session_root.iterdir():
        try:
            sessions.append(Session(p))
        except Exception:
            print(f'Could not parse {p.name} into session')
            continue
    return sessions


def find_lickometer_files(session_root: Path) -> list[Lickometer]:
    source_folder = session_root / LICKOMETER_FOLDER_NAME
    if not source_folder.is_dir():
        raise NotADirectoryError(f"Root lickometer folder not found: {source_folder}")

    lickometers = []
    for csv_path in source_folder.rglob("*.csv"):
        try:
            lickometers.append(Lickometer(csv_path.parent, csv=csv_path))
        except ValueError:
            print(f'Could not generate lickometer class for {csv_path.name}')
            continue
    return lickometers


def match_files(sessions: list[Session], lickometers: list[Lickometer]) -> dict[Path, list[Lickometer]]:
    """Match every lickometer CSV in the allowed window to each session."""
    matches: dict[Path, list[Lickometer]] = {}
    for session in sessions: 
        earliest = session.datetime - EARLY_START_TOLERANCE
        latest = session.datetime + LATE_START_TOLERANCE
        matches[session.directory] = [l for l in lickometers if earliest <= l.datetime <= latest]
    return matches


def has_existing_recording(session_folder: Path) -> bool:
    destination_folder = session_folder / LICKOMETER_FOLDER_NAME
    return destination_folder.is_dir() and any(
        path.is_file() and path.name.endswith((".csv", ".mlk", ".lick", ".metadata.json"))
        for path in destination_folder.iterdir()
    )


def copy_recording(
    lickometer_file: Lickometer, session_folder: Path, skip_on_existing: bool = True
) -> list[str]:
    """Copy a matched CSV and any raw and metadata files it tracks."""
    if skip_on_existing and has_existing_recording(session_folder):
        return ["skipped: existing lickometer files"]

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


if __name__ == "__main__":
    main()
