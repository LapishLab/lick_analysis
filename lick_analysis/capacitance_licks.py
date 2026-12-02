"""Detect lick onsets in a single lickometer CSV."""

from pathlib import Path

import numpy as np
import pandas as pd

from .experiment import load_lickometer_data


DEFAULT_ONSET = 1.20
DEFAULT_OFFSET = 1.10
DEFAULT_BASELINE_TAU_S = 60.0
RELEASE_SAMPLES = 2


def validate_parameters(onset: float, offset: float, baseline_tau_s: float) -> None:
    if not (np.isfinite(onset) and 1 < offset <= onset):
        raise ValueError("thresholds must be finite multiples satisfying 1 < offset <= onset")
    if not (np.isfinite(baseline_tau_s) and baseline_tau_s > 0):
        raise ValueError("baseline time constant must be finite and positive")


def detect_lick_onsets(
    trace: str | Path, *,
    onset: float = DEFAULT_ONSET,
    offset: float = DEFAULT_OFFSET,
    baseline_tau_s: float = DEFAULT_BASELINE_TAU_S,
    channel: str = "both",
) -> pd.DataFrame:
    """Return sampled onset times in milliseconds from the start of the trace."""
    validate_parameters(onset, offset, baseline_tau_s)
    if channel not in ("left", "right", "both"):
        raise ValueError("channel must be left, right, or both")

    data = load_lickometer_data(Path(trace))
    elapsed_us = data["elapsed_us"].to_numpy()
    if not np.isfinite(elapsed_us).all() or (elapsed_us < 0).any():
        raise ValueError(f"{trace}: elapsed_us must contain finite, nonnegative intervals")
    timestamp_ms = np.cumsum(elapsed_us, dtype=np.float64) / 1_000
    baseline_weights = -np.expm1(-(elapsed_us / 1_000_000) / baseline_tau_s)
    events = []
    channels = ("left", "right") if channel == "both" else (channel,)
    for name in channels:
        values = data[name].to_numpy()
        if not np.isfinite(values).all() or (values < 0).any():
            raise ValueError(f"{trace}: {name} must contain finite, nonnegative capacitance values")
        baseline = float(values[0])
        active = False
        release_count = 0
        crossings = []
        for row in range(1, len(values)):
            value = float(values[row])
            if active:
                release_threshold = baseline * offset
                below_release = value < release_threshold if offset == onset else value <= release_threshold
                release_count = release_count + 1 if below_release else 0
                if release_count == RELEASE_SAMPLES:
                    active = False
                    release_count = 0
            elif value > baseline and value >= baseline * onset:
                crossings.append(row)
                active = True

            # Score against the preceding baseline, then update regardless of contact state.
            baseline += float(baseline_weights[row]) * (value - baseline)
        events.append(pd.DataFrame({
            "timestamp_ms": timestamp_ms[crossings],
            "channel": name,
        }))
    return pd.concat(events, ignore_index=True).sort_values(
        "timestamp_ms", kind="stable", ignore_index=True,
    )
