import multiprocessing as mp
from urllib.parse import quote
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from queue import Empty
import numpy as np
from scipy.sparse.csgraph import shortest_path
from time import perf_counter
from scipy.stats import kurtosis, skew
import csv
import hashlib
from pathlib import Path
import json
from tempfile import NamedTemporaryFile

from medusa.signal import frequency_filtering, spatial_filtering, artifact_removal, segmentation, transforms
from medusa.signal.metrics import *
from medusa_analyzer.graph_metrics import CONNECTIVITY_IDS, GRAPH_METRICS, GLOBAL_METRICS
import pandas as pd
import warnings
from typing import Callable


def run_eeg_feature_extraction(state,
                 progress_callback: Callable[[int], None] | None = None,
                 log_callback: Callable[[str, str], None] | None = None) -> dict | None:
    """
    Main pipeline function of the eeg features extraction that executes preprocessing, segmentation, and parameter
    computation for all selected files based on the provided configuration.
    """

    progress_callback = progress_callback or (lambda value: None)
    log_callback = log_callback or (lambda message, role: None)
    # Get the selected files and associated variables
    selected_recordings = sorted(
        state['selected_recordings'],
        key=lambda recording: (
            str(recording.get('subject') or '').casefold(),
            str(recording.get('session') or '').casefold(),
            str(recording.get('run') or '').casefold(),
            str(recording.get('relative_path') or recording.get('path') or '').casefold(),
        ),
    )
    total_files = len(selected_recordings)

    # To store rejection summary and execution logs
    rejection_summary = []
    execution_logs = []

    # Logs
    progress_callback(0)
    msg = f"MEDUSA EEG FEATURES EXTRACTION started"
    log_callback(msg, "")
    execution_logs.append(msg)
    msg = f"{total_files} files will be processed..."
    log_callback(msg, "")
    execution_logs.append(msg)
    execution_logs.append("Metric timings include shared work in the first metric that needs it.")

    workers = _worker_count(state, selected_recordings)
    log_callback(f"Recording workers: {workers}", "")
    error_found = False
    progress = [0] * total_files

    last_percent = 0

    def update(index, value):
        nonlocal last_percent
        progress[index] = max(progress[index], min(value, 100))
        percent = min(99, sum(progress) // total_files)
        if percent > last_percent:
            last_percent = percent
            progress_callback(percent)

    if workers > 1:
        results = _parallel_recordings(state, selected_recordings, workers, update, log_callback)
    else:
        results = (_process_recording(state, file, i, total_files,
                                      lambda value: update(i, value), log_callback)
                   for i, file in enumerate(selected_recordings))
    for i, (rows, logs, failed) in enumerate(results):
        rejection_summary.extend(rows)
        execution_logs.extend(logs)
        error_found |= failed
        update(i, 100)

    # Save logs and summary
    try:
        msg = f"Saving logs..."
        log_callback(msg, "")
        execution_logs.append(msg)

        derivatives_path = Path(state['output_derivatives_path'])
        derivatives_path.mkdir(exist_ok=True)

        # Save rejection summary to CSV
        if rejection_summary:
            csv_path = get_unique_file_path(derivatives_path / "rejection_summary.csv")
            with open(csv_path, mode='w', newline='') as csv_file:
                fieldnames = ['subject', 'base_event', 'event', 'prc_rejected', 'n_rejected']
                writer = csv.DictWriter(csv_file, fieldnames=fieldnames)
                writer.writeheader()
                for row in rejection_summary:
                    writer.writerow(row)
                row = {
                    'subject': f"K STDs: {state['segmentation']['thresholding']['sigma']}",
                    'base_event': f"Samples: {state['segmentation']['thresholding']['samples']}",
                    'event': f"N Channels: {state['segmentation']['thresholding']['channels']}"
                }
                writer.writerow(row)
            msg = f"Rejection summary saved to {csv_path}."
            log_callback(msg, "")
            execution_logs.append(msg)

        # Save execution warnings/errors to TXT
        if execution_logs:
            log_path = get_unique_file_path(derivatives_path / "error_log.txt")
            with open(log_path, mode='w', encoding='utf-8') as txt_file:
                for log_entry in execution_logs:
                    txt_file.write(log_entry + "\n")
            msg = f"Execution logs saved to {log_path}."
            log_callback(msg, "")
            execution_logs.append(msg)

        msg = f"Logs successfully saved."
        log_callback(msg, "")
        execution_logs.append(msg)

    except Exception as e:
        msg = f"Error saving logs: {e}"
        log_callback(msg, "warning")
        execution_logs.append("[WARNING] " + msg)

    if error_found:
        msg = "Error(s) found during processing, please check logs"
        log_callback(msg, "warning")
        errors = [line for line in execution_logs if line.startswith("[ERROR]")]
        return {"valid": False, "errors": errors or [msg]}

    log_callback("MEDUSA EEG FEATURES EXTRACTION successfully finished", "")
    progress_callback(100)


def _available_memory():
    if sys.platform == "win32":
        import ctypes
        # MEMORYSTATUSEX starts with two DWORDs followed by seven DWORDLONGs.
        status = (ctypes.c_uint64 * 8)()
        status[0] = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status[2]
    else:
        try:
            return os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        except (ValueError, OSError, AttributeError):
            pass
    return 0


def _worker_count(state, recordings):
    limit = int(state.get("max_workers", os.getenv("MEDUSA_EEG_WORKERS", "2")))
    if limit <= 1 or len(recordings) < 2 or getattr(sys, "frozen", False):
        return 1
    # Never allow simultaneous writes to the same output recording.
    targets = {Path(r["relative_path"]).with_suffix(".json").resolve() for r in recordings}
    if len(targets) != len(recordings):
        return 1
    try:
        largest = max(Path(r["path"]).stat().st_size for r in recordings)
    except OSError:
        return 1
    # Reserve headroom for the GUI and native arrays. This is an estimate,
    # especially for orthogonalized connectivity and long recordings.
    budget = max(2 << 30, largest * 12)
    return max(1, min(limit, len(recordings), os.cpu_count() or 1,
                      (_available_memory() - (1 << 30)) // budget))


def _init_worker(events):
    global _worker_events
    _worker_events = events


def _worker_recording(state, file, index, count):
    def progress(value):
        _worker_events.put((index, value, None))

    def log(message, role):
        _worker_events.put((index, message, role))

    result = _process_recording(state, file, index, count, progress, log)
    progress(100)
    return result


def _parallel_recordings(state, recordings, workers, update, log):
    # Only small notifications cross the queue. Qt callbacks and the combined
    # log/rejection reports stay in the parent process.
    ctx = mp.get_context("spawn")
    events = ctx.Queue()
    config = {k: state[k] for k in ("metadata", "preprocessing", "segmentation",
              "output_derivatives_path", "selected_features", "feature_params") if k in state}
    try:
        with ProcessPoolExecutor(workers, mp_context=ctx, initializer=_init_worker,
                                 initargs=(events,)) as pool:
            jobs = [pool.submit(_worker_recording, config, file, i, len(recordings))
                    for i, file in enumerate(recordings)]
            while True:
                try:
                    index, value, role = events.get(timeout=0.1)
                except Empty:
                    if all(job.done() for job in jobs):
                        break
                    continue
                if role is None:
                    update(index, value)
                else:
                    log(value, role)
            for job in jobs:
                yield job.result()
    finally:
        events.close()


def _process_recording(state, file, idx_file, total_files, progress_callback, log_callback):
    subj_id = Path(file['path']).stem

    # Store the bands if band segmentation is enabled, otherwise use broadband
    bands = state['preprocessing']['selected_frequency_bands']
    # Sorted bands to have broadband in the first position
    bands = sorted(bands, key=lambda b: 0 if b['id'].lower() == 'broadband' else 1)

    # Calculate total steps
    total_events = sum(
        len(group.get("duration_events", [])) + len(group.get("instant_events", []))
        for group in state["segmentation"]["event_groups"]
    )
    offset_event_a = 0.5
    offset_event_b = 2.5
    offset_band = 1
    offset_file = 1
    steps_per_event = offset_event_a + offset_event_b # Pasos dentro de un evento base
    steps_per_band = offset_band + (total_events * steps_per_event)  # Offset de banda + lo que ocupan sus condiciones
    steps_per_file = offset_file + (len(bands) * steps_per_band)  # Offset de archivo + lo que ocupan sus bandas
    total_steps = steps_per_file

    error_found = False

    rejection_summary, execution_logs = [], []
    try:
        checkpoint = _RecordingCheckpoint(state, file)
        if checkpoint.is_complete():
            msg = f"[{subj_id}] Already completed for this pipeline configuration. Skipping."
            log_callback(msg, "")
            progress_callback(100)
            return checkpoint.data["rejection_summary"], [msg], False

        #0 Load data
        data = build_recording(file['path'], file['datatype'])
        datatype = file['datatype']

        # Logs
        msg = f"Processing file {idx_file + 1}/{total_files}: {subj_id}"
        log_callback(msg,"")
        execution_logs.append(msg)

        # Get information from recording
        raw_signal = data.data[datatype].signal
        times = data.data[datatype].times
        fs = data.data[datatype].fs
        n_cha = data.data[datatype].channel_set.n_channels
        channs = data.data[datatype].channel_set.labels
        events = _load_events_for_recording(file['path'])

        response_status, response_level = _event_response_status(events)
        msg = f"[{subj_id}] {response_status}"
        log_callback(msg, response_level)
        execution_logs.append((f"[{response_level.upper()}] " if response_level else "") + msg)

        # Ensure consistent sampling frequency
        if fs != state['metadata']['sampling_frequency']:
            error_found = True
            msg = f"[{subj_id}] Does not have the sampling frequency of the selected pipeline."
            log_callback(msg, "error")
            execution_logs.append("[ERROR] " + msg)
            msg = f"[{subj_id}] Expected {state['metadata']['sampling_frequency']}, but got {fs}."
            log_callback(msg, "error")
            execution_logs.append("[ERROR] " + msg)
            return rejection_summary, execution_logs, True

        # Logs
        msg = f"[{subj_id}] File loaded. Data successfully extracted"
        log_callback(msg, "")
        execution_logs.append(msg)

        progress_callback(int(50 * offset_file / total_steps))
        ## First step: Preprocessing
        processed_signal = raw_signal.copy()
        if state['preprocessing']['car'] \
                or any(filtro['enabled'] for filtro in state['preprocessing']['filters'].values()):
            processed_signal = apply_preprocessing(processed_signal, fs, state['preprocessing'])


        # Convert once when building the output payload.
        save_outputs(
            build_output_dict(processed_signal, _convert(times), channs, fs),
            file, None, None, 'preprocessed', state, write_output=checkpoint.write_output
        )

        # Logs
        progress_callback(int(100 * offset_file / total_steps))
        msg = f"[{subj_id}] File successfully preprocessed."
        log_callback(msg, "")
        execution_logs.append(msg)
        msg = f"[{subj_id}] Continuing with file processing..."
        log_callback(msg, "")
        execution_logs.append(msg)

        ## Second step: Get indices of the thresholding
        if state['segmentation']["thresholding"]['enabled']:



            epochs,_ = segment_signal(processed_signal, times, fs, events, state['segmentation'])
            epochs = _merge_segment_epochs(epochs)

            # Get the thresholding parameters
            thres_k = state['segmentation']['thresholding']['sigma']
            thres_samples = state['segmentation']['thresholding']["samples"]
            thres_channels = state['segmentation']['thresholding']["channels"]
            idx_reject = dict()
            for base_evt, epochs_base in epochs.items():
                idx_reject[base_evt] = {}
                for evt, epochs_base_evt in epochs_base.items():
                    # Get the indices of rejected epochs
                    thres_mean = np.nanmean(np.nanmean(epochs_base_evt, axis=1), axis=0)
                    thres_std = np.nanmean(np.nanstd(epochs_base_evt, axis=1), axis=0)
                    prc_rejected, _, idx_reject[base_evt][evt] = artifact_removal.reject_noisy_segments(
                        epochs_base_evt, thres_mean, thres_std,
                        k=thres_k, n_samp=thres_samples, n_channels=thres_channels)

                    # Store rejection summary
                    prc_rejected = np.round(prc_rejected, 2)
                    n_rejected = int((prc_rejected * epochs[base_evt][evt].shape[0]) / 100)
                    rejection_summary.append({
                        'subject': subj_id,
                        'base_event': base_evt,
                        'event': evt,
                        'prc_rejected': prc_rejected,
                        'n_rejected': n_rejected
                    })

            del epochs

        ## Third step: Band segmentation
        # For each band...
        for idx_band, band in enumerate(bands):
            # Band info
            band_name = band['id'].lower()
            processed_signal_band = filter_eeg_band(processed_signal, fs, band, state['preprocessing'])

            ## Fourth step: Segmentation
            epochs, times_epochs = segment_signal(processed_signal_band, times, fs, events, state['segmentation'], log_callback, execution_logs, subj_id)
            epochs = _merge_segment_epochs(epochs, log_callback if idx_band == 0 else None,
                                           execution_logs, subj_id)

            band_start = offset_file + idx_band * steps_per_band
            progress_callback(int(100 * (band_start + offset_band) / total_steps))
            evt_counter = 0
            for base_evt, epochs_base in epochs.items():
                for evt, epochs_base_evt in epochs_base.items():
                    # Logs
                    event_start = band_start + offset_band + evt_counter * steps_per_event
                    evt_counter += 1
                    msg = f"[{subj_id}] Starting segmentation for event combination '{base_evt}' and '{evt}'..."
                    log_callback(msg, "")
                    execution_logs.append(msg)

                    ## Fifth step: Apply thresholding rejection if enabled
                    if state['segmentation']["thresholding"]['enabled']:
                        # If all the epochs are rejected, skip this condition
                        if np.all(idx_reject[base_evt][evt]):
                            progress_callback(int(100 * (event_start + steps_per_event) / total_steps))
                            # Logs
                            msg = f"[{subj_id}] All epochs corresponding to event combination '{base_evt}' and '{evt}' have been rejected. Skipping."
                            log_callback(msg, "warning")
                            execution_logs.append("[WARNING] " + msg)
                            continue

                        # Remove the rejected epochs from the epochs array
                        epochs[base_evt][evt] = np.delete(epochs[base_evt][evt], idx_reject[base_evt][evt], axis=0)

                    ## Sixth step: Apply resampling if enabled
                    current_fs = fs
                    current_times_epochs = times_epochs.copy()
                    if epochs[base_evt][evt] is not None and state['segmentation']['resampling']['enabled']:
                        resample_fs = state['segmentation']['resampling']['target_sampling_frequency']
                        time_start_ms = float(current_times_epochs[0]) if len(current_times_epochs) else 0.0
                        window = [time_start_ms, time_start_ms + (epochs[base_evt][evt].shape[1] / fs) * 1000]
                        epochs[base_evt][evt] = segmentation.resample_segments(
                            epochs[base_evt][evt], window, resample_fs)
                        current_fs = resample_fs

                        # Recalcular el vector de tiempos para que coincida con las nuevas dimensiones de las épocas
                        current_times_epochs = time_start_ms + (
                            np.arange(epochs[base_evt][evt].shape[1]) / current_fs) * 1000

                    # Logs
                    metric_start = event_start + offset_event_a
                    progress_callback(int(100 * metric_start / total_steps))
                    msg = f"[{subj_id}] Segmentation successfully computed for event combination '{base_evt}' and '{evt}' in band '{band_name}'."
                    log_callback(msg, "")
                    execution_logs.append(msg)
                    msg = f"[{subj_id}] Starting parameter computation..."
                    log_callback(msg, "")
                    execution_logs.append(msg)

                    # Save the segmented signals (if required), separately for each event
                    save_outputs(
                        build_output_dict(epochs[base_evt][evt], _convert(current_times_epochs), channs,
                            current_fs, time_unit="ms"),
                        file, band_name, (base_evt, evt), 'segmented', state,
                        write_output=checkpoint.write_output,
                    )

                    if n_cha == 1:
                        epochs[base_evt][evt] = epochs[base_evt][evt][:, :, None]

                    ## Seventh step: Parameter computation
                    timings = []
                    def report_metric(index, total, name):
                        timings.append((name, perf_counter()))
                        step = metric_start + offset_event_b * (index - 1) / total
                        progress_callback(int(100 * step / total_steps))
                        log_callback(
                            f"[{subj_id}] {band_name} / {evt} | Metric {index}/{total} - {name}",
                            "metric",
                        )

                    params = compute_parameters(
                        epochs[base_evt][evt], current_fs, band, state,
                        metric_callback=report_metric,
                    )
                    end = perf_counter()
                    for (name, start), (_, stop) in zip(timings, timings[1:] + [(None, end)]):
                        execution_logs.append(f"[{subj_id}] {band_name}/{evt} {name}: {stop-start:.6f} s")
                    save_outputs(params, file, band_name, (base_evt, evt), 'parameters', state,
                                 write_output=checkpoint.write_output)

                    # Logs
                    progress_callback(int(100 * (event_start + steps_per_event) / total_steps))
                    msg = f"[{subj_id}] Parameters successfully computed for event combination '{base_evt}' and '{evt}' in band '{band_name}'."
                    log_callback(msg, "")
                    execution_logs.append(msg)

            progress_callback(int(100 * (band_start + steps_per_band) / total_steps))

        checkpoint.complete(rejection_summary)

    # Exception handling
    except Exception as e:
        error_found = True
        msg = f"[{subj_id}] Error found during processing: {e}."
        log_callback(msg, "error")
        execution_logs.append("[ERROR] " + msg)
    return rejection_summary, execution_logs, error_found


def _file_stamp(path):
    stat = path.stat()
    return [stat.st_size, stat.st_mtime_ns]


def _write_json_atomically(path, data):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                            delete=False) as stream:
        temporary_path = Path(stream.name)
        try:
            json.dump(data, stream)
            stream.close()
            temporary_path.replace(path)
        finally:
            stream.close()
            temporary_path.unlink(missing_ok=True)


class _RecordingCheckpoint:
    def __init__(self, state, file):
        self.root = Path(state["output_derivatives_path"]).resolve()
        relative_output = Path(file["relative_path"]).with_suffix(".json")
        self.path = self.root / ".eeg_pipeline_checkpoints" / relative_output
        self.source = Path(file["path"]).resolve()
        self.configuration = {
            "datatype": file["datatype"],
            "sampling_frequency": state["metadata"]["sampling_frequency"],
            **{key: state.get(key) for key in
               ("preprocessing", "segmentation", "selected_features", "feature_params")},
        }
        signature = self._signature()
        self.data = {"signature": signature, "outputs": {}, "completed": False}
        try:
            previous = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        if previous["signature"] == signature:
            self.data = previous
        elif any((self.root / name).exists() for name in previous["outputs"]):
            raise ValueError("Recording input or pipeline configuration changed. Choose a new output folder.")

    def _signature(self):
        events_path = _find_events_for_recording(self.source)
        inputs = [self.source] + ([events_path] if events_path is not None else [])
        payload = {
            "segment_naming_version": 2,
            "inputs": {str(path): _file_stamp(path) for path in inputs},
            "configuration": _convert(self.configuration),
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()

    def is_complete(self):
        if not self.data["completed"] or not self.data["outputs"]:
            return False
        try:
            return all(_file_stamp(self.root / name) == stamp
                       for name, stamp in self.data["outputs"].items())
        except OSError:
            return False

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        _write_json_atomically(self.path, self.data)

    def write_output(self, path, data):
        name = path.resolve().relative_to(self.root).as_posix()
        outputs = self.data["outputs"]
        if name not in outputs and path.exists():
            raise FileExistsError(f"Output already exists without a checkpoint: {path}. Choose a new output folder.")
        if self.data["completed"] or name not in outputs:
            self.data["completed"] = False
            outputs[name] = None
            self._save()
        _write_json_atomically(path, data)
        outputs[name] = _file_stamp(path)

    def complete(self, rejection_summary):
        if self._signature() != self.data["signature"]:
            raise ValueError("Recording input changed during processing.")
        self.data["rejection_summary"] = _convert(rejection_summary)
        self.data["completed"] = True
        self._save()


#################### HELPER FUNCTIONS

def build_recording(path, datatype):
    from medusa.core.data import Recording, Signal, ChannelSet, BidsInfo

    with open(path) as json_data:
        data = json.load(json_data)

    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", message=r".*not in montage.*", category=UserWarning)
        rec = Recording(BidsInfo(
            subject="dummy", session="dummy", task="dummy", run=1,
            participant={"age": 0, "sex": "F", "handedness": "right"}))
        cs = ChannelSet()
        cs.add_unipolar_eeg_channels(
            data['channels'],
            reference="DummyRef", ground="DummyGnd")
    sig = Signal(data['signal'],
                     fs=data['fs'], channel_set=cs)
    rec.add_signal(datatype, sig)

    return rec

def _convert(obj):
    if isinstance(obj, np.ndarray):
        return _convert(obj.tolist()) # Se añade recursividad
    elif isinstance(obj, np.integer):
        return int(obj)
    elif isinstance(obj, np.floating):
        return float(obj)
    elif isinstance(obj, dict):
        return {k: _convert(v) for k, v in obj.items()}
    elif isinstance(obj, (list, tuple)):
        return [_convert(v) for v in obj]
    return obj

def build_output_dict(signal, times, ch_names, fs, time_unit="s"):

    output_dic = {
        "fs": fs,
        "channels": ch_names,
        "times": times,
        "time_unit": time_unit,
        "signal": _convert(signal)
    }
    return output_dic

def _normalization_config(state):
    normalization = state.get('normalization') or {}
    if not isinstance(normalization, dict):
        raise ValueError("Segmentation normalization must be a dictionary with 'enabled' and 'mode'.")
    if 'duration' in normalization or 'instant' in normalization:
        normalization = normalization.get('duration') or normalization.get('instant') or {}
    missing_keys = {'enabled', 'mode'} - set(normalization)
    if missing_keys:
        missing = ', '.join(sorted(missing_keys))
        raise ValueError(f"Segmentation normalization is missing required key(s): {missing}.")
    return normalization


def _find_events_for_recording(recording_path: str | Path) -> Path | None:
    recording_path = Path(recording_path)
    base_name = recording_path.name.rsplit('_', 1)[0]
    candidates = [
        recording_path.parent / f"{base_name}_events.tsv",
        recording_path.parent.parent / f"{base_name}_events.tsv",
    ]
    return next((path for path in candidates if path.exists()), None)


def _load_events_for_recording(recording_path: str | Path) -> pd.DataFrame:
    events_path = _find_events_for_recording(recording_path)
    if events_path is not None:
        return pd.read_table(events_path)
    return pd.DataFrame(columns=["onset", "duration", "trial_type"])


def _event_response_status(events: pd.DataFrame) -> tuple[str, str]:
    """Describe whether the loaded events contain usable response values."""
    if events.empty:
        return "No events were found", "warning"

    if "response" not in events.columns:
        return (
            f"Events loaded ({len(events)} row(s)). No response column were found.",
            "warning",
        )

    response = events["response"]
    empty_values = response.isna() | response.astype(str).str.strip().str.lower().isin(
        {"", "n/a", "na", "nan", "none", "null"}
    )
    valid_count = int((~empty_values).sum())
    if valid_count == 0:
        return (
            f"Events loaded ({len(events)} row(s)); response column is empty.",
            "warning",
        )

    return (
        f"Events loaded ({len(events)} row(s)); response has {valid_count} non-empty value(s).",
        "",
    )


def _resolve_event(events, evt):
    if isinstance(evt, dict):
        if "trial_type" not in events.columns or "response" not in events.columns:
            return pd.DataFrame(columns=events.columns), f"{evt.get('trial_type')}_resp{evt.get('response')}"
        trial_type = evt['trial_type']
        response = evt['response']

        current_evts = events[
            (events['trial_type'] == trial_type) &
            (events['response'] == response)
        ]

        evt_name = f"{trial_type}_resp{response}"
    else:
        if "trial_type" not in events.columns:
            return pd.DataFrame(columns=events.columns), evt
        current_evts = events[events['trial_type'] == evt]
        evt_name = evt

    return current_evts, evt_name


def segment_signal(signal, times, fs, events, state,
                   log_callback = None, execution_logs = None, subj_id = None):

    # Get segmentation params, time vector and normalization type in a medusa-compatible format
    if state['segmentation_strategy'] == 'window-based':
        segment_length = state['epoch_parameters']['duration_events']['duration_epoch_length_ms']
        n_samples = int(np.round((segment_length / 1000.0) * fs))
        times_epochs_ms = (np.arange(n_samples) / fs) * 1000
        stride = state['epoch_parameters']['duration_events']['stride_percent']
        stride = None if stride == 0 else int((stride/100) * n_samples)

    else:
        epoch_window = [state['epoch_parameters']['instant_events']['start'],
                    state['epoch_parameters']['instant_events']['end']]
        baseline = [state['epoch_parameters']['instant_events']['baseline_start'],
                    state['epoch_parameters']['instant_events']['baseline_end']]
        # MEDUSA rounds the two boundaries separately and excludes the end.
        first, stop = np.round(np.asarray(epoch_window) * fs / 1000).astype(int)
        times_epochs_ms = np.arange(first, stop) * 1000 / fs

    normalization = _normalization_config(state)
    norm = None
    if normalization.get('enabled'):
        norm = 'z' if normalization.get('mode') == 'mean_std' else 'dc'
    else:
        baseline = None

    epochs = dict()
    for base_evt in state['event_groups']:
        base_event = base_evt.get('base_event') or 'full_recording'

        # Construcción del evento base
        if base_event == 'full_recording':
            base_name = base_event
            # Se crea un evento ficticio que abarca desde la primera muestra hasta el final.
            # Se añade un margen (+ 1.0 seg) para asegurar que searchsorted alcance el último índice.
            total_duration = times[-1] - times[0] + 1.0
            current_base_evt = pd.DataFrame([{'onset': times[0], 'duration': total_duration}])

        else:
            current_base_evt, base_name = _resolve_event(events, base_event)
        epochs.setdefault(base_name, {})
        for row_base in current_base_evt.itertuples(index=False):
            start_idx = np.searchsorted(times, row_base.onset)
            end_idx = np.searchsorted(times, row_base.onset + row_base.duration)
            signal_base = signal[start_idx:end_idx, :]
            times_base = times[start_idx:end_idx]

            # If segmentation type is 'condition'
            all_events = base_evt['duration_events'] + base_evt['instant_events']
            for evt in all_events:
                evt_trial_type = evt.get('trial_type') if isinstance(evt, dict) else evt
                if evt_trial_type == 'full_recording':
                    current_evts = pd.DataFrame([{
                        'onset': times[0],
                        'duration': times[-1] - times[0] + 1.0,
                    }])
                    evt_name = 'full_recording'
                else:
                    current_evts, evt_name = _resolve_event(events, evt)

                if state['segmentation_strategy'] == 'window-based':

                    for row_evt in current_evts.itertuples(index=False):
                        start_idx = np.searchsorted(times_base, row_evt.onset)
                        end_idx = np.searchsorted(times_base, row_evt.onset + row_evt.duration)
                        # Validar que los índices están dentro del rango y forman un segmento válido
                        if start_idx >= len(times_base) or end_idx > len(times_base):
                            continue  # Ignorar esta iteración y pasar al siguiente evento

                        signal_evt = signal_base[start_idx:end_idx, :]

                        # Get epochs for the current condition
                        epochs_tmp = segmentation.segment_signal(
                            signal_evt, (segment_length/1000) * fs, stride, norm=norm)

                        if epochs_tmp is not None:
                            if evt_name in epochs[base_name]:
                                epochs[base_name][evt_name] = np.concatenate(
                                    (epochs[base_name][evt_name], epochs_tmp), axis=0)
                            else:
                                epochs[base_name][evt_name] = epochs_tmp
                            del epochs_tmp

                else:
                    if not len(times_base) or current_evts.empty:
                        continue
                    onsets = current_evts.onset.to_numpy()
                    onsets = onsets[(onsets >= row_base.onset) &
                                    (onsets < row_base.onset + row_base.duration)]
                    if not len(onsets):
                        continue
                    valid = segmentation.check_event_segments_feasibility(
                        times_base, onsets, fs, epoch_window).valid.copy()
                    if baseline is not None:
                        valid &= segmentation.check_event_segments_feasibility(
                            times_base, onsets, fs, baseline).valid
                    if not valid.all() and log_callback is not None:
                        msg = (f"[{subj_id}] Skipped {np.count_nonzero(~valid)} incomplete "
                               f"epoch(s) for {base_name} / {evt_name} at {row_base.onset} s.")
                        log_callback(msg, "warning")
                        if execution_logs is not None:
                            execution_logs.append("[WARNING] " + msg)
                    if valid.any():
                        block = segmentation.segment_signal_around_events(
                            times_base, signal_base, onsets[valid], fs, epoch_window,
                            baseline, norm=norm)
                        epochs[base_name].setdefault(evt_name, []).append(block)

    if state['segmentation_strategy'] != 'window-based':
        for conditions in epochs.values():
            for name, blocks in conditions.items():
                conditions[name] = np.concatenate(blocks, axis=0)

    return epochs, times_epochs_ms


def get_unique_file_path(path: Path) -> Path:
    """
    Comprueba si la ruta existe. Si es así, añade un sufijo _1, _2...
    antes de la extensión hasta encontrar un nombre disponible.
    """
    if not path.exists():
        return path

    counter = 1
    while True:
        new_path = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        if not new_path.exists():
            return new_path
        counter += 1


def _segment_label(event):
    parts = event if isinstance(event, tuple) else (event,)
    labels = [str(part).replace('_', '').replace('-', '')
              for part in parts if part != 'full_recording']
    if any(not label for label in labels):
        raise ValueError("An event name must contain a character other than '-' or '_'.")
    return '+'.join(quote(label, safe='') for label in labels) or 'fullrecording'


def _merge_segment_epochs(epochs, log_callback=None, execution_logs=None, subj_id=None):
    by_label = {}
    for base_event, conditions in epochs.items():
        for event_name, event_epochs in conditions.items():
            label = _segment_label((base_event, event_name))
            by_label.setdefault(label, []).append((base_event, event_name, event_epochs))

    merged = {}
    for label, blocks in by_label.items():
        base_event, event_name, event_epochs = blocks[0]
        if len(blocks) > 1:
            event_epochs = np.concatenate([block[2] for block in blocks], axis=0)
            if log_callback is not None:
                combinations = ", ".join(f"{base!r} / {event!r}" for base, event, _ in blocks)
                message = f"[{subj_id}] Merging event combinations {combinations} into segment '{label}'."
                log_callback(message, "warning")
                if execution_logs is not None:
                    execution_logs.append("[WARNING] " + message)
        merged.setdefault(base_event, {})[event_name] = event_epochs
    return merged


def _write_output(path, data):
    try:
        stream = path.open('x', encoding='utf-8')
    except FileExistsError as exc:
        raise FileExistsError(f"Output already exists: {path}. Choose a new output folder.") from exc
    try:
        with stream:
            json.dump(data, stream)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def save_outputs(data, file, band_name, evt, key, state, *, write_output=_write_output):
    """
    Guarda los resultados del pipeline en estructura semi-BIDS dentro de /derivatives.

    Estructura:
    derivatives/
        ├── preprocessed/
        ├── segmented/
        └── parameters/
    """

    selected_folder = Path(state["output_derivatives_path"])
    selected_folder.mkdir(exist_ok=True)

    if evt is not None:
        evt = _segment_label(evt)

    # Obtener info del sujeto y sesión desde el nombre del archivo base
    filename = file['relative_path']
    # --- Saving preprocessed signals (.rec.bson) ---
    if key == "preprocessed":
        output_path = selected_folder / "preprocessed" / filename
        output_path = output_path.with_suffix('.json')
        output_path.parent.mkdir(parents=True, exist_ok=True)

        write_output(output_path, data)

        # worker.log.emit(f"✅ Preprocessed saved: {output_path}", "")

    # --- Saving segmented signals (.json) ---
    elif key == "segmented":
        output_path = selected_folder / "segmented" / filename
        output_path.parent.mkdir(parents=True, exist_ok=True)

        output_path = output_path.with_stem(f"{output_path.stem}_band-{band_name.replace('-', '')}_segment-{evt}").with_suffix('.json')

        write_output(output_path, data)

        # worker.log.emit(f"✅ Segmented saved: {output_path}", "")

    # --- Saving parameters ---
    elif key == "parameters":
        output_path_base = selected_folder / "parameters" / filename
        output_path_base.parent.mkdir(parents=True, exist_ok=True)

        # Keep the final on-disk schema used by Plot Features for every band.
        for k, v in data.items():
            metric_label = k.replace('_', '-')

            output_path = output_path_base.with_stem(f"{output_path_base.stem}_param-{metric_label.replace('-', '')}"
                                                f"_band-{band_name.replace('-', '')}_segment-{evt}").with_suffix('.json')

            if isinstance(v, list) and len(v) > 0 and isinstance(v[0], dict) and 'band' in v[0]:
                for entry in v:
                    bname = entry.get('band', 'unknown')
                    val = np.asarray(entry.get('value'))

                    output_path = output_path_base.with_stem(f"{output_path_base.stem}_param-{metric_label.replace('-', '')}"
                                                        f"_band-{bname.replace('-', '')}_segment-{evt}").with_suffix('.json')

                    output_dict = {"param": _convert(val), "info": metric_label}
                    write_output(output_path, output_dict)

                    # worker.log.emit(f"✅ Parameter saved: {output_path}", "")

            else:
                output_dict = {"param": _convert(v), "info": metric_label}
                write_output(output_path, output_dict)

            # worker.log.emit(f"✅ Parameter saved: {output_path}", "")


#################### PREPROCESSING

def filter_eeg_band(signal: np.ndarray, fs: float, band: dict, preprocessing: dict) -> np.ndarray:
    """Return one continuous analysis band before segmentation.

    Parameters
    ----------
    signal : np.ndarray
        Preprocessed samples by channels, left unchanged.
    fs : float
        Sampling rate in Hz.
    band : dict
        Band ID and low_cut/high_cut limits in Hz.
    preprocessing : dict
        Pipeline settings containing the bandpass FIR order and window.

    Returns
    -------
    np.ndarray
        Same shape and units as the input. Broadband is an unfiltered copy.
    """
    low_cut, high_cut = band['low_cut'], band['high_cut']
    if band['id'].lower() == 'broadband':
        return signal.copy()
    # FIR design requires a cutoff strictly below Nyquist.
    if high_cut == fs / 2:
        high_cut -= 1e-6
    settings = preprocessing['filters']['bandpass']
    return frequency_filtering.FIRFilter(
        settings['order'], [low_cut, high_cut], 'bandpass', window=settings['window']
    ).fit_transform(signal.copy(), fs)


def apply_preprocessing(signal, fs, state):
    """
    Apply bandpass, notch filtering, and Common Average Reference (CAR).
    """
    # Bandpass filter
    for filter in state['filters'].values():
        if filter['enabled']:
            if filter['filter_design'] == 'fir':
                signal = frequency_filtering.FIRFilter(filter['order'], [filter['low_cut'], filter['high_cut']], filter['filter_type'],
                                          window=filter['window']).fit_transform(signal, fs)
            else:
                signal = frequency_filtering.IIRFilter(filter['order'], [filter['low_cut'], filter['high_cut']], filter['filter_type'],
                                          filt_method='sosfiltfilt').fit_transform(signal, fs)

    # CAR and return
    return spatial_filtering.car(signal) if state['car'] else signal

##################### COMPUTE PARAMS

def _feature_params(state, feature_id):
    params = state.get("feature_params", {})
    if not isinstance(params, dict):
        return {}
    feature_params = params.get(feature_id)
    return feature_params if isinstance(feature_params, dict) else {}


def _lz_scales(state):
    settings = _feature_params(state, "multiscale_lempel_ziv_complexity")
    scales = settings.get("scales", _feature_params(state, "multiscale_lzc").get("scales"))
    if isinstance(scales, str):
        scales = json.loads(scales)
    # The kernel uses the first two windows to derive the common crop.
    if (not isinstance(scales, (list, tuple)) or len(scales) < 2
            or any(type(w) is not int or w < 1 or w % 2 == 0 for w in scales)
            or any(a >= b for a, b in zip(scales, scales[1:]))):
        raise ValueError("Multiscale Lempel-Ziv requires at least two increasing positive odd scales.")
    return scales


def _band_label(band):
    if not isinstance(band, dict):
        return ""
    label = str(band.get("id") or band.get("title") or "").strip()
    return label.lower().replace(" ", "_")


def _graph_complexity(weights):
    from medusa import graph

    # Kernel 2.0 checks W.all() before using only the strict upper triangle.
    # Give the ignored diagonal a nonzero sentinel on dense networks.
    edges = weights[np.triu_indices(len(weights), 1)]
    if edges.size <= 1 or not edges.any():
        return 0.0
    if edges.all():
        np.fill_diagonal(weights, 1)
        return graph.complexity(weights)
    # For sparse networks retain absent edges in the uniform reference.
    p = edges / edges.sum()
    positive = p[p > 0]
    entropy = -(positive @ np.log2(positive)) / np.log2(p.size)
    divergence = np.linalg.norm(p - 1 / p.size) * np.sqrt(p.size / (p.size - 1))
    return entropy * divergence


def _global_distances(weights):
    # Only global results are exported. Zero weights represent missing edges.
    lengths = np.divide(1., weights, out=np.zeros_like(weights), where=weights != 0)
    distances = shortest_path(lengths, method="FW", directed=False)
    paths = distances[~np.eye(len(weights), dtype=bool)]
    return paths.mean(), np.mean(1. / paths)


def _aec(epochs, orthogonalize):
    if not orthogonalize or epochs.ndim != 3 or not len(epochs):
        return connectivity.aec(epochs, orthogonalize)
    # The kernel builds a channels? by channels? correlation matrix per
    # concurrent epoch. Limit both that and the expanded analytic signal.
    _, samples, channels = epochs.shape
    per_epoch = 8 * channels**4 + 64 * samples * channels**2
    batch = max(1, min(8, (256 << 20) // max(1, per_epoch)))
    return np.concatenate([connectivity.aec(epochs[i:i + batch], True)
                           for i in range(0, len(epochs), batch)], axis=0)


def _phase_parameters(epochs, names):
    # MEDUSA phase metrics are symmetric. Bound temporary storage by batching
    # epochs and evaluate each unordered channel pair only once.
    signal = epochs[None, ...] if epochs.ndim == 2 else epochs
    count, samples, channels = signal.shape
    i, j = np.triu_indices(channels, 1)
    batch = max(1, 1_000_000 // max(1, samples * len(i)))
    outputs = {}
    for start in range(0, count, batch):
        analytic = transforms.hilbert(signal[start:start + batch])
        if "aec" in names:
            if "aec" not in outputs:
                outputs["aec"] = np.empty((count, channels, channels))
            for offset, envelope in enumerate(np.log(np.abs(analytic) ** 2)):
                outputs["aec"][start + offset] = np.corrcoef(envelope, rowvar=False)
        phase = np.angle(analytic)
        delta = np.ascontiguousarray(phase[:, :, i] - phase[:, :, j])
        values = {}
        if "plv" in names:
            values["plv"] = np.abs(np.sum(np.exp(1j * delta), axis=1)) / samples
        if "pli" in names or "wpli" in names:
            imaginary = np.sin(delta)
            if "pli" in names:
                values["pli"] = np.abs(np.mean(np.sign(imaginary), axis=1))
            if "wpli" in names:
                with np.errstate(divide="ignore", invalid="ignore"):
                    values["wpli"] = np.nan_to_num(
                        np.abs(imaginary.mean(axis=1)) / np.abs(imaginary).mean(axis=1))
        for name, pairs in values.items():
            if name not in outputs:
                outputs[name] = np.ones((count, channels, channels), dtype=pairs.dtype)
            block = outputs[name][start:start + batch]
            block[:, i, j] = block[:, j, i] = pairs
    return {name: value[0] if epochs.ndim == 2 else value for name, value in outputs.items()}


def _graph_parameters(params, selected_features, sources, report=None):
    from medusa import graph

    graph_funcs = {
        "assortativity": graph.assortativity,
        "betweenness_centrality": graph.betweenness,
        "clustering_coefficient": graph.clustering_coefficient,
        "complexity": _graph_complexity,
        "degree": graph.degree,
        "density": graph.density,
        "efficiency": graph.efficiency,
        "eigen_centrality": graph.eigen_centrality,
        "modularity": graph.modularity,
        "participation_coefficient": graph.participation_coefficient,
        "path_length": graph.path_length,
        "transitivity": graph.transitivity,
    }
    if not sources:
        raise ValueError("Graph metrics require a connectivity measure.")
    for source in sources:
        matrices = np.asarray(params[source], dtype=float)
        if source == "iac":
            matrices = matrices.mean(axis=-1)
        if matrices.ndim == 2:
            matrices = matrices[None, ...]
        if matrices.ndim != 3 or matrices.shape[1] != matrices.shape[2] or matrices.shape[1] < 2:
            raise ValueError(f"{source}: graph metrics require square matrices with at least two channels.")
        results = {key: [] for key in graph_funcs if key in selected_features}
        # Prepare undirected weights once, then finish all epochs of each metric.
        magnitudes = np.abs(matrices)
        weights_by_epoch = (magnitudes + magnitudes.swapaxes(1, 2)) / 2
        for epoch, weights in enumerate(weights_by_epoch):
            np.fill_diagonal(weights, 0)
            if not np.isfinite(weights).all():
                raise ValueError(f"{source}, epoch {epoch + 1}: non-finite graph weights.")
        communities = []
        path_lengths = []
        for key, values in results.items():
            if report:
                report(key, source)
            for epoch, weights in enumerate(weights_by_epoch):
                with np.errstate(divide="ignore", invalid="ignore"):
                    if key == "efficiency":
                        length, result = _global_distances(weights)
                        path_lengths.append(length)
                    elif key == "path_length":
                        result = path_lengths[epoch] if path_lengths else _global_distances(weights)[0]
                    elif key == "density":
                        degree = results["degree"][epoch] if "degree" in results else graph.degree(weights)
                        n = len(weights)
                        result = degree.sum() / (n * (n - 1) / 2)
                    elif key == "modularity":
                        result, labels = graph.modularity(weights.copy())
                        communities.append(labels.ravel())
                    elif key == "participation_coefficient":
                        # Use the same stochastic partition as the exported modularity.
                        labels = communities[epoch] if communities else graph.modularity(weights.copy())[1].ravel()
                        strength = weights.sum(axis=1)
                        fractions = np.array([weights[:, labels == label].sum(axis=1)
                                              for label in np.unique(labels)]) / strength
                        result = np.where(strength > 0, 1 - (fractions ** 2).sum(axis=0), 0)
                    else:
                        # Some kernel functions modify the input in place.
                        result = graph_funcs[key](weights.copy())
                # Density, efficiency, modularity and path length return extra diagnostics.
                if isinstance(result, tuple):
                    result = result[0]
                values.append(float(result) if key in GLOBAL_METRICS else np.asarray(result).reshape(len(weights)))
        for key, values in results.items():
            params[f"{key}_{source}"] = np.asarray(values)


def compute_parameters(epochs, fs, band, state, metric_callback=None):
    # Initialize dict that will contain all the computed parameters
    params = {}
    selected_features = {str(feature) for feature in state.get('selected_features', [])}
    graph_metrics = selected_features & GRAPH_METRICS
    if graph_metrics and selected_features.isdisjoint(CONNECTIVITY_IDS):
        raise ValueError("Graph metrics require a connectivity measure.")

    ## BASIC STATISTICAL PARAMETERS
    stat_funcs = {
        'mean': np.mean,
        'variance': np.var,
        'median': np.median,
        'kurtosis': kurtosis,
        'skewness': skew
    }
    spectral_funcs = {
        "absolute_band_power": spectral.band_power,
        "median_frequency": spectral.median_frequency,
        "spectral_entropy": nonlinear.shannon_spectral_entropy
    }

    nonlinear_funcs = {
        'ctm': lambda: nonlinear.central_tendency_measure(epochs, state['feature_params']['ctm']['r']),
        'sample_entropy': lambda: nonlinear.sample_entropy(epochs,
                                                           state['feature_params']['sample_entropy']['m'],
                                                           state['feature_params']['sample_entropy']['r']),
        'multiscale_sample_entropy': lambda: nonlinear.multiscale_entropy(epochs,
                                                                          state['feature_params']['multiscale_sample_entropy']['max_scale'],
                                                                          state['feature_params']['multiscale_sample_entropy']['m'],
                                                                          state['feature_params']['multiscale_sample_entropy']['r']),
        'lempel_ziv_complexity': lambda: nonlinear.lempelziv_complexity(epochs),
        'multiscale_lempel_ziv_complexity': lambda: nonlinear.multiscale_lempelziv_complexity(epochs, _lz_scales(state))
    }

    connectivity_funcs = {
        'iac': lambda: connectivity.iac(epochs, _feature_params(state, 'iac').get('orthogonalize', True)),
        'aec': lambda: _aec(epochs, _feature_params(state, 'aec').get('orthogonalize', True)),
        'plv': lambda: connectivity.plv(epochs),
        'pli': lambda: connectivity.pli(epochs),
        'wpli': lambda: connectivity.wpli(epochs),
    }

    # Keep execution and progress in the same order. PSD can be an
    # intermediate result even when it isn't requested as an output.
    spectral_names = list(spectral_funcs)
    if band["id"].lower() == "broadband":
        spectral_names.insert(0, "relative_band_power")
    needs_psd = "psd" in selected_features or not selected_features.isdisjoint(spectral_names)
    order = [*stat_funcs, "psd", *spectral_names, *nonlinear_funcs, *connectivity_funcs]
    sources = [name for name in connectivity_funcs if name in selected_features]
    phase_names = selected_features & {"plv", "pli", "wpli"}
    if "aec" in selected_features and not _feature_params(state, "aec").get("orthogonalize", True):
        phase_names.add("aec")
    if len(phase_names) < 2 or epochs.ndim not in (2, 3) or not epochs.size or not np.isfinite(epochs).all():
        phase_names.clear()
    phase_results = {}
    total = len(selected_features.intersection(order)) + len(sources) * len(graph_metrics)
    index = 0

    def report(name, source=None):
        nonlocal index
        if metric_callback is None:
            return
        index += 1
        label = (name.upper() if name in connectivity_funcs or name in {"ctm", "psd"}
                 else name.replace("_", " ").capitalize())
        if source:
            label += f" ({source.upper()})"
        metric_callback(index, total, label)

    # Account if only one (2D array) or multiple epoch are present (3D array)
    axis = 0 if epochs.ndim == 2 else 1
    for name in order:
        if name in selected_features:
            report(name)
        elif name != "psd" or not needs_psd:
            continue

        if name in stat_funcs:
            params[name] = stat_funcs[name](epochs, axis=axis)
        elif name == "psd":
            settings = _feature_params(state, "psd")
            fxx, psd = transforms.power_spectral_density(
                epochs, fs,
                float(settings.get("segment_percent", 80)) / 100,
                float(settings.get("overlap_percent", 50)) / 100,
                settings.get("window", "hamming"),
            )
            if name in selected_features:
                params[name] = {"values": psd, "freqs": fxx}
        elif name == "relative_band_power":
            settings = _feature_params(state, name)
            broadband = [band["low_cut"], band["high_cut"]]
            values = []
            for target in settings.get("selected_frequency_bands", []):
                label = _band_label(target)
                if label and label != "broadband":
                    limits = [target["low_cut"], target["high_cut"]]
                    power = spectral.band_power(psd, fs, limits, "relative", broadband)
                    values.append({"band": label, "value": power})
            if values:
                params[name] = values
        elif name in spectral_funcs:
            limits = [band["low_cut"], band["high_cut"]]
            if name == "absolute_band_power":
                params[name] = spectral_funcs[name](psd, fs, limits, "absolute")
            else:
                params[name] = spectral_funcs[name](psd, fs, limits)
        elif name in nonlinear_funcs:
            params[name] = nonlinear_funcs[name]()
        elif name in phase_names:
            if not phase_results:
                phase_results = _phase_parameters(epochs, phase_names)
            params[name] = phase_results[name]
        else:
            params[name] = connectivity_funcs[name]()

    # Graph metrics depend on the connectivity matrices computed above.
    if graph_metrics:
        _graph_parameters(params, selected_features, sources, report)

    return params
