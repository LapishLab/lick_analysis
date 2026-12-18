"""Open a synchronized Pi video and capacitance viewer for each session in a job."""

import argparse
import csv
from pathlib import Path

from lick_analysis.session_finder import CSV_FILENAME, DATA_DIRECTORY_FILENAME
from lick_analysis.session_viewer import show_session


def _session_file(session_dir: Path, entry: str, column: str, row_number: int) -> Path:
    path = session_dir / entry
    if Path(entry).is_absolute() or not path.resolve().is_relative_to(session_dir.resolve()):
        raise ValueError(f"Invalid {column} path on CSV row {row_number}: {entry!r}")
    if not path.is_file():
        raise FileNotFoundError(f"{column} file does not exist: {path}")
    return path


def run_job(job_folder: str | Path) -> None:
    """View sessions in manifest order, waiting for each viewer to close."""
    job_folder = Path(job_folder).resolve()
    root_text = (job_folder / DATA_DIRECTORY_FILENAME).read_text(encoding="utf-8").strip()
    if not root_text:
        raise ValueError(f"{DATA_DIRECTORY_FILENAME} is empty")
    data_root = (job_folder / root_text).resolve()
    if not data_root.is_dir():
        raise NotADirectoryError(f"Data root is not a directory: {data_root}")

    seen = set()
    with (job_folder / CSV_FILENAME).open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not {"session", "capacitance", "lick_video"}.issubset(reader.fieldnames or []):
            raise ValueError(f"{CSV_FILENAME} must have session, capacitance, and lick_video columns")
        for row in reader:
            name = (row["session"] or "").strip()
            if not name or Path(name).name != name or name in {".", ".."}:
                raise ValueError(f"Invalid session on CSV row {reader.line_num}: {name!r}")
            if name in seen:
                raise ValueError(f"Duplicate session on CSV row {reader.line_num}: {name}")
            seen.add(name)

            capacitance = (row["capacitance"] or "").strip()
            videos = {
                column: entry for column in ("lick_video", "top_video")
                if (entry := (row.get(column) or "").strip())
            }
            if not capacitance or not videos:
                print(f"Skipping {name}: no capacitance trace or video listed", flush=True)
                continue

            session_dir = data_root / name
            capacitance_csv = _session_file(session_dir, capacitance, "capacitance", reader.line_num)
            video_paths = {
                column: _session_file(session_dir, entry, column, reader.line_num)
                for column, entry in videos.items()
            }
            predictions = job_folder / "predictions" / f"{name}.csv"
            prediction_csv = predictions if "lick_video" in video_paths and predictions.is_file() else None
            capacitance_licks = job_folder / "capacitance_licks" / f"{name}.csv"
            video_licks = job_folder / "predictions_licks" / f"{name}.csv"
            print(f"Opening {name}", flush=True)
            show_session(
                session_dir,
                capacitance_csv,
                **video_paths,
                prediction_csv=prediction_csv,
                capacitance_licks_csv=capacitance_licks if capacitance_licks.is_file() else None,
                video_licks_csv=video_licks if "lick_video" in video_paths and video_licks.is_file() else None,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_folder", type=Path)
    args = parser.parse_args()
    try:
        run_job(args.job_folder)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
