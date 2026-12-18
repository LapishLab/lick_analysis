# Capacitance lick onsets

```bash
python capacitance_licks_job.py /path/to/job_folder --onset 1.20 --offset 1.10 --baseline-tau-s 60
```

Thresholds are multiples of each channel's baseline. The defaults are 1.20
for onset and 1.10 for release. Both channels are analyzed independently by
default. Use `--channel left` or `--channel right` to analyze just one.

The first sample initializes the baseline. Each later sample is scored against
the preceding baseline, then updates it with an exponential moving average
using the elapsed time since the previous sample. The baseline continues to
update during contact. The default time constant is 60 seconds.

The job reads `sessions.csv` and resolves each trace as
`<data_root>/<session>/<capacitance>` using `data_root.txt`. Relative data roots
are resolved from the job folder. It reports and skips blank capacitance entries
and reports an error for a listed trace that is missing.

The job writes `capacitance_licks/<session>.csv` with `timestamp_ms` and
`channel` columns, regenerating files on each run. Each timestamp is the
cumulative recording time of the first sample that reaches the onset
threshold while the detector is ready. The detector is ready again after two
consecutive samples at or below the release threshold. If both thresholds
are equal, the two release samples must be strictly below the shared threshold.

For a single trace, call
`lick_analysis.capacitance_licks.detect_lick_onsets(trace)`.

## Compare video and capacitance lick rates

```bash
python compare_lick_rates_job.py /path/to/job_folder
```

The comparison uses the video path in `sessions.csv` and the camera Pi's
GPIO sync pulses to map `predictions_licks/<session>.csv` timestamps to the
lickometer clock. The per-frame CSV in `predictions/` defines the video
prediction coverage. The capacitance rate counts onsets from all channels
in `capacitance_licks/<session>.csv`.

The comparison counts onsets in one-second windows stepped every 100 ms from
the earliest recording start. A window includes its start and excludes its
end. Each rate is plotted at the window center only where the source covers
the full window. The plot spans both recordings, shades intervals covered by
only one source, and lists each source's start and end times in the legend.
The bottom axis shows lickometer time. The top axis shows seconds from the
video start, aligned using the same synchronization pulses.
Plots are saved to `lick_rate_plots/<session>.png`.

Add `--interactive` to open each plot in a Matplotlib window with zoom and pan
controls. Close the window to continue to the next session. This mode requires
a Matplotlib GUI backend and also saves the PNGs.

`lick_rate_summary.csv` reports the numbers of paired and active windows,
both lick totals, both mean rates, the mean absolute rate error in licks/s,
and the percent rate deviation for each session. These metrics use only windows
fully covered by both recordings. Each total counts an onset once, even when
it appears in multiple windows. For percent rate deviation, divide each window's
absolute rate difference by the higher of its two rates, then average those
ratios and multiply by 100. This average includes only active windows, where at
least one rate is positive. The percentage is blank if there are no active
windows.

## View synchronized Pi recordings

```bash
python combined_pi_analysis.py /path/to/job_folder
```

The viewer reads `data_root.txt` and walks `sessions.csv` in order. It resolves
`capacitance`, `lick_video`, and the optional `top_video` relative to each session
directory. Each listed video needs a matching `.pts` file and a GPIO sync log
from its Pi. If a lick video is listed and `predictions/<session>.csv` exists in
the job folder, the viewer overlays its contact probabilities in both the
full-session overview and the zoomed view. The job skips
sessions with a blank capacitance entry or no listed videos. Close each viewer
window to open the next session.

When available, `capacitance_licks/<session>.csv` and
`predictions_licks/<session>.csv` add separate rows of lick dots at the top of
both time views. Video lick markers use the lick camera's synchronization and
follow the video lag control.
