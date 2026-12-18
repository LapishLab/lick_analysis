"""Open synchronized capacitance, Pi video, and predictions for one session."""

from pathlib import Path

import pandas as pd

from .config import SyncParameters, ViewerSettings
from .experiment import load_lickometer_data, read_timestamps
from .session import Session
from .synchronization import build_pi_sync_lookup_tables
from .video import open_pi_videos
from .viewer import LickometerViewer


def _video_start_time(video_path: Path) -> pd.Timestamp:
    return pd.to_datetime(video_path.stem, format="%Y%m%d_%H%M%S_%f")


def load_lick_prediction(csv_path: Path, video_path: Path) -> pd.DataFrame:
    """Read per-frame predictions on the selected video's Pi clock."""
    data = pd.read_csv(csv_path)
    required = {"timestamp_ms", "contact_probability"}
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"{csv_path} is missing required columns: {sorted(missing)}")
    if data.empty:
        raise ValueError(f"{csv_path} contains no data rows")
    for column in required:
        data[column] = pd.to_numeric(data[column], errors="raise")
    if data[list(required)].isna().any().any():
        raise ValueError(f"{csv_path} contains missing prediction values")
    data["pi_time"] = _video_start_time(video_path) + pd.to_timedelta(data["timestamp_ms"], unit="ms")
    return data


def show_session(
    session_dir: Path,
    capacitance_csv: Path,
    *,
    lick_video: Path | None = None,
    top_video: Path | None = None,
    prediction_csv: Path | None = None,
    capacitance_licks_csv: Path | None = None,
    video_licks_csv: Path | None = None,
) -> None:
    """Open the session viewer and wait for it to close."""
    video_paths = list(dict.fromkeys(path for path in (lick_video, top_video) if path is not None))
    if not video_paths:
        raise ValueError("At least one Pi video is required")
    if lick_video is None and (prediction_csv is not None or video_licks_csv is not None):
        raise ValueError("Lick predictions require a lick video")

    session = Session(session_dir)
    capacitance = load_lickometer_data(capacitance_csv)
    sync_parameters = SyncParameters()
    viewer_settings = ViewerSettings()
    sync_tables = {}
    camera_files = {}
    camera_pis = {}
    for video_path in video_paths:
        pi = next((pi for pi in session.pis.values() if video_path.is_relative_to(pi.directory)), None)
        if pi is None:
            raise ValueError(f"No session Pi directory contains {video_path}")
        pi_name = pi.directory.name
        if pi_name in camera_files:
            raise ValueError(f"Multiple videos listed for Pi {pi_name}")
        if pi.gpio is None or pi.gpio.csv is None:
            raise FileNotFoundError(f"GPIO CSV not found for {pi_name}")
        pts_path = video_path.with_suffix(".pts")
        if not pts_path.is_file():
            raise FileNotFoundError(f"Frame timestamps not found: {pts_path}")
        sync_tables[pi_name] = build_pi_sync_lookup_tables(pi_name, pi.gpio.csv, capacitance, sync_parameters)
        camera_files[pi_name] = (video_path, pts_path)
        camera_pis[video_path] = pi_name

    prediction = None
    if prediction_csv is not None and lick_video is not None:
        prediction = load_lick_prediction(prediction_csv, lick_video)
    capacitance_lick_times_s = None
    if capacitance_licks_csv is not None:
        capacitance_lick_times_s = read_timestamps(capacitance_licks_csv) / 1_000
    video_lick_pi_times = None
    if video_licks_csv is not None and lick_video is not None:
        offsets = pd.to_timedelta(read_timestamps(video_licks_csv), unit="ms")
        video_lick_pi_times = pd.Series(_video_start_time(lick_video) + offsets)

    videos = open_pi_videos(camera_files, viewer_settings)
    try:
        viewer = LickometerViewer(
            capacitance,
            sync_tables,
            videos,
            viewer_settings,
            title=session.name,
            lick_prediction=prediction,
            lick_prediction_pi=camera_pis[video_paths[0]],
            capacitance_lick_times_s=capacitance_lick_times_s,
            video_lick_pi_times=video_lick_pi_times,
        )
    except Exception:
        for video in videos.values():
            video.close()
        raise
    viewer.show()
