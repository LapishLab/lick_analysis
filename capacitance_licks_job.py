"""Extract capacitance lick onsets for every trace listed in a job."""

import argparse
import csv
import tempfile
from pathlib import Path

from lick_analysis.capacitance_licks import (
    DEFAULT_BASELINE_TAU_S,
    DEFAULT_OFFSET,
    DEFAULT_ONSET,
    detect_lick_onsets,
    validate_parameters,
)


def run_job(
    job_folder: str | Path, *,
    onset: float = DEFAULT_ONSET,
    offset: float = DEFAULT_OFFSET,
    baseline_tau_s: float = DEFAULT_BASELINE_TAU_S,
    channel: str = "both",
) -> list[Path]:
    """Write a CSV per session and return the output paths in manifest order."""
    validate_parameters(onset, offset, baseline_tau_s)
    job_folder = Path(job_folder).resolve()
    root_text = (job_folder / "data_root.txt").read_text(encoding="utf-8").strip()
    if not root_text:
        raise ValueError("data_root.txt is empty")
    data_root = (job_folder / root_text).resolve()
    if not data_root.is_dir():
        raise FileNotFoundError(f"Data root is not a directory: {data_root}")

    sessions = []
    seen = set()
    with (job_folder / "sessions.csv").open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames or not {"session", "capacitance"}.issubset(reader.fieldnames):
            raise ValueError("sessions.csv must have session and capacitance columns")
        for row_number, row in enumerate(reader, start=2):
            session = (row["session"] or "").strip()
            if not session or Path(session).name != session or session in {".", ".."}:
                raise ValueError(f"Invalid session on CSV row {row_number}: {session!r}")
            if session in seen:
                raise ValueError(f"Duplicate session on CSV row {row_number}: {session}")
            seen.add(session)

            capacitance = (row["capacitance"] or "").strip()
            if not capacitance:
                print(f"Skipping {session}: no capacitance trace listed", flush=True)
                continue
            session_dir = (data_root / session).resolve()
            trace = (session_dir / capacitance).resolve()
            if Path(capacitance).is_absolute() or not trace.is_relative_to(session_dir):
                raise ValueError(f"Invalid capacitance path on CSV row {row_number}: {capacitance!r}")
            if not trace.is_file():
                raise FileNotFoundError(f"Capacitance trace does not exist: {trace}")
            sessions.append((session, trace))

    outputs = []
    output_dir = job_folder / "capacitance_licks"
    for session, trace in sessions:
        events = detect_lick_onsets(
            trace, onset=onset, offset=offset, baseline_tau_s=baseline_tau_s, channel=channel,
        )
        output_dir.mkdir(exist_ok=True)
        output = output_dir / f"{session}.csv"
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="", dir=output_dir, delete=False,
        ) as handle:
            temporary = Path(handle.name)
            try:
                events.to_csv(handle, index=False)
                handle.close()
                temporary.replace(output)
            finally:
                temporary.unlink(missing_ok=True)
        outputs.append(output)
        print(f"Wrote {len(events)} lick onsets to {output}", flush=True)
    return outputs


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_folder", type=Path)
    parser.add_argument(
        "--onset", type=float, default=DEFAULT_ONSET,
        help="Onset threshold as a multiple of baseline (default: %(default)s)",
    )
    parser.add_argument(
        "--offset", type=float, default=DEFAULT_OFFSET,
        help="Release threshold as a multiple of baseline (default: %(default)s)",
    )
    parser.add_argument(
        "--baseline-tau-s", type=float, default=DEFAULT_BASELINE_TAU_S,
        help="Baseline time constant in seconds (default: %(default)s)",
    )
    parser.add_argument("--channel", choices=("left", "right", "both"), default="both")
    args = parser.parse_args()
    try:
        run_job(
            args.job_folder, onset=args.onset, offset=args.offset,
            baseline_tau_s=args.baseline_tau_s, channel=args.channel,
        )
    except (OSError, ValueError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
