# Capacitance lick onsets

```bash
python capacitance_licks_job.py /path/to/job_folder --onset 1.20 --offset 1.10 --baseline-tau-s 2.6
```

Thresholds are multiples of each channel's baseline. The defaults are 1.20
for onset and 1.10 for release. Both channels are analyzed independently by
default. Use `--channel left` or `--channel right` to analyze just one.

The first sample initializes the baseline. Each later sample is scored against
the preceding baseline, then updates it with an exponential moving average
using the elapsed time since the previous sample. The baseline continues to
update during contact. The default time constant is 2.6 seconds.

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
