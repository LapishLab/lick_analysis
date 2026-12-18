"""Plot and summarize synchronized video and capacitance lick rates for a job."""

import argparse
import csv
from contextlib import contextmanager
from pathlib import Path

import numpy as np
import pandas as pd
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from lick_analysis import Pi, Session, SyncParameters, build_pi_sync_lookup_tables, load_lickometer_data
from lick_analysis.synchronization import interpolate_sync_seconds, pi_times_to_esp32_times


WINDOW_MS = 1_000
STEP_MS = 100
SUMMARY_COLUMNS = (
    "session", "status", "overlap_windows", "active_windows", "mean_video_rate_hz",
    "mean_capacitance_rate_hz", "mean_absolute_rate_error_hz", "percent_rate_deviation",
    "total_video_licks", "total_capacitance_licks",
)


def read_timestamps(path: Path) -> np.ndarray:
    times = pd.read_csv(path, usecols=["timestamp_ms"])["timestamp_ms"].to_numpy(dtype=float)
    if not np.isfinite(times).all():
        raise ValueError(f"{path} contains nonfinite timestamps")
    return times


def window_rates(times_ms: np.ndarray, starts_ms: np.ndarray) -> np.ndarray:
    """Count events in each half-open window and convert the counts to Hz."""
    times_ms = np.sort(times_ms)
    start_indices = np.searchsorted(times_ms, starts_ms)
    end_indices = np.searchsorted(times_ms, starts_ms + WINDOW_MS)
    return (end_indices - start_indices) / (WINDOW_MS / 1_000)


def summarize_rates(
    session: str, video_rates: np.ndarray, capacitance_rates: np.ndarray,
    total_video_licks: int, total_capacitance_licks: int,
) -> dict:
    """Summarize the rates and lick totals for paired windows."""
    totals = {"total_video_licks": total_video_licks, "total_capacitance_licks": total_capacitance_licks}
    if not video_rates.size:
        return {
            "session": session, "status": "no_overlap", "overlap_windows": 0, "active_windows": 0, **totals,
        }
    mean_video = video_rates.mean()
    mean_capacitance = capacitance_rates.mean()
    absolute_error = np.abs(video_rates - capacitance_rates)
    max_rates = np.maximum(video_rates, capacitance_rates)
    active = max_rates > 0
    active_count = int(active.sum())
    return {
        "session": session,
        "status": "compared",
        "overlap_windows": video_rates.size,
        "active_windows": active_count,
        "mean_video_rate_hz": mean_video,
        "mean_capacitance_rate_hz": mean_capacitance,
        "mean_absolute_rate_error_hz": absolute_error.mean(),
        "percent_rate_deviation": (
            100 * np.mean(absolute_error[active] / max_rates[active]) if active_count else None
        ),
        **totals,
    }


@contextmanager
def comparison_figure(interactive: bool):
    """Create a figure and, when requested, display it after it is drawn and saved."""
    if not interactive:
        figure = Figure(figsize=(14, 4), layout="constrained")
        FigureCanvasAgg(figure)
        yield figure
        return

    from matplotlib import pyplot as plt

    with plt.ioff():
        try:
            figure = plt.figure(figsize=(14, 4), layout="constrained")
        except ImportError as exc:
            raise ValueError(f"Cannot open an interactive plot: {exc}") from exc
        try:
            if figure.canvas.required_interactive_framework is None:
                raise ValueError("--interactive requires a Matplotlib GUI backend")
            yield figure
            plt.show(block=True)
        finally:
            plt.close(figure)


def plot_session_rates(
    job: Path, session: Session, video: Path, trace: Path, output: Path, *, interactive: bool = False,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Save the full-span plot and return paired rates and lick totals."""
    video_start = Pi.parse_datetime(video)
    if not video.is_file():
        raise FileNotFoundError(f"Video does not exist: {video}")
    if video_start is None:
        raise ValueError(f"Cannot parse video start time from {video.name}")
    camera_pi = next((pi for pi in session.pis.values() if video.is_relative_to(pi.directory)), None)
    if camera_pi is None or camera_pi.gpio is None or camera_pi.gpio.csv is None:
        raise FileNotFoundError(f"No camera Pi GPIO log found for {video}")

    capacitance = load_lickometer_data(trace)
    sync = build_pi_sync_lookup_tables(
        camera_pi.directory.name, camera_pi.gpio.csv, capacitance, SyncParameters(),
    )
    filename = f"{session.name}.csv"
    video_licks = read_timestamps(job / "predictions_licks" / filename)
    video_frames = read_timestamps(job / "predictions" / filename)
    if not video_frames.size:
        raise ValueError("No video frame predictions")
    # Map the video coverage together with the onset timestamps.
    video_ms = np.concatenate(([video_frames.min(), video_frames.max()], video_licks))
    pi_times = pd.Series(video_start + pd.to_timedelta(video_ms, unit="ms"))
    aligned_ms = 1_000 * pi_times_to_esp32_times(pi_times, sync)
    video_sync_s = (sync["pi_time"] - video_start).dt.total_seconds().to_numpy(dtype=float)
    esp32_sync_s = sync["esp32_time_s"].to_numpy(dtype=float)
    if not np.all(np.diff(esp32_sync_s) > 0):
        raise ValueError("ESP32 synchronization times must be strictly increasing")

    cap_times_ms = 1_000 * capacitance["time_s"].to_numpy()
    cap_licks_ms = read_timestamps(job / "capacitance_licks" / filename)
    video_start_ms, video_end_ms = aligned_ms[:2]
    cap_start_ms, cap_end_ms = cap_times_ms[[0, -1]]
    first_ms = min(video_start_ms, cap_start_ms)
    last_ms = max(video_end_ms, cap_end_ms)
    starts_ms = np.arange(first_ms, last_ms, STEP_MS)
    video_rates = window_rates(aligned_ms[2:], starts_ms)
    capacitance_rates = window_rates(cap_licks_ms, starts_ms)

    with comparison_figure(interactive) as figure:
        axes = figure.subplots()
        for name, color, rates, start_ms, end_ms, other_start_ms, other_end_ms in (
            ("Video", "#0072B2", video_rates, video_start_ms, video_end_ms, cap_start_ms, cap_end_ms),
            ("Capacitance", "#D55E00", capacitance_rates, cap_start_ms, cap_end_ms, video_start_ms, video_end_ms),
        ):
            covered = (starts_ms >= start_ms) & (starts_ms + WINDOW_MS <= end_ms)
            centers_s = (starts_ms[covered] + WINDOW_MS / 2) / 1_000
            rates = rates[covered]
            axes.fill_between(centers_s, 0, rates, color=color, alpha=0.20, linewidth=0)
            axes.plot(
                centers_s, rates, color=color, linewidth=1.1, alpha=0.50,
                label=f"{name} ({start_ms / 1_000:.3f} to {end_ms / 1_000:.3f} s)",
            )
            for left_ms, right_ms in (
                (start_ms, min(end_ms, other_start_ms)),
                (max(start_ms, other_end_ms), end_ms),
            ):
                if left_ms < right_ms:
                    axes.axvspan(left_ms / 1_000, right_ms / 1_000, color=color, alpha=0.13, linewidth=0)
        axes.set(
            title=session.name,
            xlabel="Window center on lickometer clock (s)",
            ylabel="Lick rate (licks/s)",
            xlim=(first_ms / 1_000, last_ms / 1_000),
            ylim=(0, None),
        )
        video_axis = axes.secondary_xaxis(
            "top",
            functions=(
                lambda seconds: interpolate_sync_seconds(seconds, esp32_sync_s, video_sync_s),
                lambda seconds: interpolate_sync_seconds(seconds, video_sync_s, esp32_sync_s),
            ),
        )
        video_axis.set_xlabel("Time from video start (s)")
        axes.grid(axis="y", alpha=0.25)
        axes.legend(loc="upper right")
        output.parent.mkdir(exist_ok=True)
        figure.savefig(output, dpi=160)

    overlap = (starts_ms >= max(video_start_ms, cap_start_ms)) & (
        starts_ms + WINDOW_MS <= min(video_end_ms, cap_end_ms)
    )
    paired_starts_ms = starts_ms[overlap]
    video_rates = video_rates[overlap]
    capacitance_rates = capacitance_rates[overlap]
    if not paired_starts_ms.size:
        return video_rates, capacitance_rates, 0, 0

    # The paired windows form a continuous interval since STEP_MS <= WINDOW_MS.
    # Count each onset once across that interval.
    overlap_start_ms = paired_starts_ms[0]
    overlap_end_ms = paired_starts_ms[-1] + WINDOW_MS
    video_licks_ms = aligned_ms[2:]
    total_video_licks = np.count_nonzero((video_licks_ms >= overlap_start_ms) & (video_licks_ms < overlap_end_ms))
    total_capacitance_licks = np.count_nonzero((cap_licks_ms >= overlap_start_ms) & (cap_licks_ms < overlap_end_ms))
    return video_rates, capacitance_rates, total_video_licks, total_capacitance_licks


def run_job(job: Path, *, interactive: bool = False) -> list[Path]:
    job = job.resolve()
    root_text = (job / "data_root.txt").read_text(encoding="utf-8").strip()
    if not root_text:
        raise ValueError("data_root.txt is empty")
    data_root = (job / root_text).resolve()
    outputs = []
    errors = []
    summary = []
    with (job / "sessions.csv").open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        if not {"session", "lick_video", "capacitance"}.issubset(reader.fieldnames or []):
            raise ValueError("sessions.csv must have session, lick_video, and capacitance columns")
        for row in reader:
            name = (row["session"] or "").strip()
            if not name or Path(name).name != name or name in {".", ".."}:
                raise ValueError(f"Invalid session name on CSV line {reader.line_num}: {name!r}")
            video = (row["lick_video"] or "").strip()
            trace = (row["capacitance"] or "").strip()
            if not video or not trace:
                print(f"Skipping {name}: no video or capacitance trace listed", flush=True)
                summary.append({
                    "session": name, "status": "missing_recording", "overlap_windows": 0, "active_windows": 0,
                })
                continue
            session_dir = data_root / name
            output = job / "lick_rate_plots" / f"{name}.png"
            try:
                video_rates, capacitance_rates, total_video_licks, total_capacitance_licks = plot_session_rates(
                    job, Session(session_dir), session_dir / video, session_dir / trace, output,
                    interactive=interactive,
                )
            except (OSError, ValueError) as exc:
                errors.append(f"{name}: {exc}")
                summary.append({"session": name, "status": "error", "overlap_windows": 0, "active_windows": 0})
                continue
            summary.append(summarize_rates(name, video_rates, capacitance_rates, total_video_licks, total_capacitance_licks))
            outputs.append(output)
            print(f"Wrote {output}", flush=True)
    summary_path = job / "lick_rate_summary.csv"
    with summary_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=SUMMARY_COLUMNS)
        writer.writeheader()
        writer.writerows(summary)
    print(f"Wrote {summary_path}", flush=True)
    if errors:
        raise ValueError("Could not plot the following sessions:\n" + "\n".join(errors))
    return outputs


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job_folder", type=Path)
    parser.add_argument("--interactive", action="store_true", help="Show each plot and wait for its window to close")
    args = parser.parse_args()
    try:
        run_job(args.job_folder, interactive=args.interactive)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
