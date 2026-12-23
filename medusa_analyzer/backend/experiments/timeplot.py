"""Read continuous Analyzer outputs and prepare independent EEG views.

Relevant Classes and Functions:
- TimeplotRecording identifies one output and its original BIDS recording.
- TimeplotData holds the continuous matrix, sample clock and optional events.
- load_timeplot reads and validates one recording when its tab opens.
- prepare_band computes a requested analysis band from the continuous signal.

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.eeg_run_pipeline provides the event
  reader and the same pre-segmentation FIR filter used during analysis.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from .eeg_run_pipeline import _load_events_for_recording, filter_eeg_band


@dataclass(frozen=True)
class TimeplotRecording:
    """Keep the full relative path to distinguish subjects, sessions and runs."""

    path: Path
    relative_path: Path
    datatype: str
    source: Path


@dataclass(frozen=True)
class TimeplotData:
    """Continuous samples by channels, timestamps in seconds and BIDS events."""

    signal: np.ndarray
    times: np.ndarray
    fs: float
    channels: list[str]
    events: pd.DataFrame | None


def _read_events(source: Path) -> pd.DataFrame | None:
    """Group BIDS markers by label and distinguish points from intervals.

    Parameters
    ----------
    source : Path
        Original recording path used to locate the matching events TSV.

    Returns
    -------
    pandas.DataFrame or None
        Onsets and durations in seconds with a categorical display label,
        or None if the sidecar is missing or has no rows.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.backend.experiments.eeg_run_pipeline._load_events_for_recording
      follows the pipeline's recording and session folder conventions.
    """
    events = _load_events_for_recording(source)
    if events.empty:
        return None
    if "onset" not in events:
        raise ValueError("The events TSV must contain onset in seconds.")
    if "duration" not in events:
        # Kernel treats an onset-only table as point markers.
        events["duration"] = 0.0
    for column in ("onset", "duration"):
        events[column] = pd.to_numeric(events[column], errors="raise")
        if not np.isfinite(events[column]).all():
            raise ValueError(f"Event {column} must contain finite values in seconds.")
    if (events["duration"] < 0).any():
        raise ValueError("Event duration cannot be negative.")
    # MNE trigger rows may have a numeric code but no annotation label.
    labels = events.get("trial_type", events.get("value"))
    kind = np.where(events["duration"] > 0, "interval", "point")
    if labels is None:
        events["category"] = kind
    else:
        labels = labels.astype("string")
        if "value" in events:
            labels = labels.fillna(events["value"].astype("string"))
        events["category"] = labels.fillna("Unlabelled") + " · " + kind
    return events


def load_timeplot(recording: TimeplotRecording, *, progress_callback: Callable[[int], None],
                  log_callback: Callable[[str, str], None]) -> TimeplotData:
    """Load a single continuous output on a worker thread.

    Parameters
    ----------
    recording : TimeplotRecording
        Selected JSON output and source path.
    progress_callback, log_callback : callable
        Worker callbacks for progress and diagnostic messages.

    Returns
    -------
    TimeplotData
        Original channel order and timestamps converted to seconds.

    Raises
    ------
    ValueError
        If the continuous data or its time base is inconsistent.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.backend.experiments.timeplot._read_events reads markers.
    """
    log_callback(f"Reading {recording.relative_path}", "info")
    with recording.path.open(encoding="utf-8") as file:
        payload = json.load(file)
    progress_callback(50)
    required = {"signal", "times", "time_unit", "channels", "fs"}
    if not isinstance(payload, dict) or not required.issubset(payload):
        raise ValueError("Preprocessed JSON requires signal, channels, fs, times and time_unit.")
    channels = payload["channels"]
    if not isinstance(channels, list) or not channels or not all(
            isinstance(name, str) and name.strip() for name in channels):
        raise ValueError("Expected a non-empty list of channel labels.")
    fs = float(payload["fs"])
    if not np.isfinite(fs) or fs <= 0:
        raise ValueError("Sampling frequency must be positive and finite.")
    times = np.asarray(payload["times"], dtype=float)
    signal = np.asarray(payload.pop("signal"), dtype=float)
    if times.ndim != 1 or times.size < 2 or not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
        raise ValueError("Expected at least two strictly increasing, finite timestamps.")
    if payload["time_unit"] == "ms":
        times /= 1000
    elif payload["time_unit"] != "s":
        raise ValueError("Expected time_unit in seconds (s) or milliseconds (ms).")
    if signal.shape != (times.size, len(channels)):
        raise ValueError("Signal shape must match the number of timestamps and channels.")
    events = _read_events(recording.source)
    progress_callback(100)
    return TimeplotData(signal, times, fs, channels, events)


def prepare_band(data: TimeplotData, band: dict, preprocessing: dict, *,
                 progress_callback: Callable[[int], None],
                 log_callback: Callable[[str, str], None]) -> np.ndarray:
    """Filter one requested band on the worker thread, preserving broadband.

    Parameters
    ----------
    data : TimeplotData
        Full preprocessed recording.
    band, preprocessing : dict
        Selected band limits in Hz and saved pipeline settings.
    progress_callback, log_callback : callable
        Worker callbacks for progress and diagnostic messages.

    Returns
    -------
    np.ndarray
        Filtered samples by channels, in recording order.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.backend.experiments.eeg_run_pipeline.filter_eeg_band
      applies the original analysis filter.
    """
    log_callback(f"Filtering {band['id']}...", "info")
    signal = filter_eeg_band(data.signal, data.fs, band, preprocessing)
    progress_callback(100)
    return signal
