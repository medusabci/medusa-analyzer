"""Import MNE-Python Raw recordings into the MEDUSA 2.0 data model."""

import re
import warnings
from collections import defaultdict
from collections.abc import Mapping
from datetime import date, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
from numpy.typing import NDArray

from medusa.core.data import (
    BIDS_CHANNEL_TYPES,
    BidsInfo,
    Channel,
    ChannelSet,
    Events,
    Recording,
    Sensor,
    Signal,
)

if TYPE_CHECKING:
    from mne.io import BaseRaw

__all__ = ["mne_raw_to_medusa", "mne_to_medusa"]

_CHANNEL_TYPES = {
    "stim": "TRIG", "mag": "MEGMAG", "grad": "MEGOTHER", "ref_meg": "MEGOTHER",
    "exci": "DAC", "syst": "SYSCLOCK",
    "fnirs_cw_amplitude": "NIRSCWAMPLITUDE", "fnirs_od": "NIRSCWOPTICALDENSITY",
    "hbo": "NIRSCWHBO", "hbr": "NIRSCWHBR",
}
_ELECTRODES = {"eeg", "eog", "ecg", "emg", "seeg", "ecog", "dbs", "bio"}
_MARKER_OFFSETS = {"Stimulus/S": 0, "Response/R": 1000, "Optic/O": 2000, "Event/": 0}
_MARKER_CODE = re.compile(r"(Stimulus/S|Response/R|Optic/O|Event/)\s*([0-9]+)")
_MARKER_IDS = {"SyncStatus/Sync On": 99998, "New Segment/": 99999}
_SYSTEM_PREFIXES = {
    "EEG": "EEG",
    "SEEG": "iEEG", "ECOG": "iEEG", "DBS": "iEEG",
    "MEGMAG": "MEG", "MEGOTHER": "MEG",
}
_INFO_KEYS = (
    "description", "experimenter", "device_info", "proj_name", "proj_id",
    "line_freq", "highpass", "lowpass", "custom_ref_applied", "projs",
    "comps", "dig", "dev_head_t", "ctf_head_t", "dev_ctf_t", "helium_info",
    "meas_id", "file_id", "acq_pars", "acq_stim",
)
_EVENT_COLUMNS = {
    "trial_type": str, "value": object, "sample": int, "mne_sample": int,
    "source": str, "stim_channel": str, "trigger_duration": float,
    "previous_value": object, "annotation_channels": object,
    "annotation_extras": object, "annotation_onset": float,
}


def _metadata_value(value: Any) -> Any:
    """Convert MNE metadata into values supported by MEDUSA serialization."""
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, np.ndarray):
        return _metadata_value(value.tolist())
    if isinstance(value, np.generic):
        return _metadata_value(value.item())
    if isinstance(value, Mapping):
        return {str(key): _metadata_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_metadata_value(item) for item in value]
    if isinstance(value, float) and not np.isfinite(value):
        return None
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    warnings.warn(f"Storing MNE metadata of type {type(value).__name__} as text.",
                  stacklevel=2)
    return str(value)


def _sensor_positions(
    raw: "BaseRaw", kinds: list[str], channel_types: list[str],
) -> tuple[dict[str, Sensor], dict | None]:
    """Recover channel positions and describe their original frames."""
    from mne._fiff.constants import FIFF
    from mne.transforms import _frame_to_str

    dig = raw.info.get("dig") or []
    zero_positions = {
        (point["coord_frame"], point["ident"]) for point in dig
        if point["kind"] == FIFF.FIFFV_POINT_EEG
        and point["ident"] > 0 and np.all(point["r"] == 0)
    }
    sensors, frames = {}, set()
    modality_frames = defaultdict(set)
    for ch, kind, channel_type in zip(raw.info["chs"], kinds, channel_types, strict=True):
        loc = ch["loc"][:3]
        frame_code = ch["coord_frame"]
        frame = _frame_to_str.get(frame_code, f"FIFF {int(frame_code)}")
        # MNE also uses an all-zero loc as a placeholder. Require a matching
        # digitized electrode before treating it as a recorded origin.
        has_position = np.all(np.isfinite(loc)) and (
            np.any(loc)
            or (kind == "eeg" and (frame_code, ch["logno"]) in zero_positions)
        )
        metric = frame != "mri_voxel"
        if has_position and not metric:
            warnings.warn(f"Voxel coordinates for {ch['ch_name']!r} were retained "
                          "in the original MNE channel metadata.", stacklevel=2)
        if not has_position and kind not in _ELECTRODES:
            continue
        name = ch["ch_name"]
        sensors[name] = Sensor(
            name, coordinates=loc.copy() if has_position and metric else None,
            mne_coord_frame=frame, mne_coord_frame_code=int(frame_code),
            mne_coordinate_units="m" if has_position and metric else None,
        )
        if has_position and metric:
            frames.add(frame)
            prefix = _SYSTEM_PREFIXES.get(channel_type)
            if prefix is not None:
                modality_frames[prefix].add(frame)

    if len(frames) > 1:
        warnings.warn("MNE sensors use multiple coordinate frames. Read "
                      "mne_coord_frame on each sensor before combining positions.",
                      stacklevel=2)
    coord_system = {}
    for prefix, native_frames in modality_frames.items():
        if len(native_frames) == 1:
            frame = next(iter(native_frames))
            coord_system[f"{prefix}CoordinateSystem"] = "Other"
            coord_system[f"{prefix}CoordinateUnits"] = "m"
            coord_system[f"{prefix}CoordinateSystemDescription"] = f"MNE coordinate frame: {frame}"
    return sensors, coord_system or None


def _convert_signal(raw: "BaseRaw") -> Signal:
    """Keep all columns on the Raw clock and attach their sensors and units."""
    from mne._fiff.constants import FIFF
    from mne.io.brainvision.brainvision import RawBrainVision

    units = {
        FIFF.FIFF_UNIT_NONE: "n/a", FIFF.FIFF_UNIT_UNITLESS: "1",
        FIFF.FIFF_UNIT_V: "uV", FIFF.FIFF_UNIT_T: "T",
        FIFF.FIFF_UNIT_T_M: "T/m", FIFF.FIFF_UNIT_MOL: "mol",
        FIFF.FIFF_UNIT_MOL_M3: "mol/m^3", FIFF.FIFF_UNIT_S: "S",
        FIFF.FIFF_UNIT_CEL: "degC", FIFF.FIFF_UNIT_PX: "px",
        FIFF.FIFF_UNIT_M: "m", FIFF.FIFF_UNIT_RAD: "rad", FIFF.FIFF_UNIT_A: "A",
        FIFF.FIFF_UNIT_SEC: "s", FIFF.FIFF_UNIT_HZ: "Hz",
        FIFF.FIFF_UNIT_V_M2: "V/m^2",
    }
    kinds = raw.get_channel_types()
    channel_types = [_CHANNEL_TYPES.get(kind, kind.upper()) for kind in kinds]
    data = raw.get_data()
    sensors, coord_system = _sensor_positions(raw, kinds, channel_types)
    channels, unknown_units = [], set()
    bads = set(raw.info["bads"])
    original_units = getattr(raw, "_orig_units", None) or {}
    # BrainVision calibrates these units even when it marks a column MISC
    # with FIFF_UNIT_NONE. Use only units the reader still exposes.
    brainvision_units = {
        "V": FIFF.FIFF_UNIT_V, "mV": FIFF.FIFF_UNIT_V,
        "µV": FIFF.FIFF_UNIT_V, "uV": FIFF.FIFF_UNIT_V, "nV": FIFF.FIFF_UNIT_V,
        "S": FIFF.FIFF_UNIT_S, "µS": FIFF.FIFF_UNIT_S, "uS": FIFF.FIFF_UNIT_S,
    } if isinstance(raw, RawBrainVision) else {}
    # MNE readers expose calibrated samples. Applying unit_mul or the file
    # unit again could rescale the data twice.
    for index, (ch, kind, channel_type) in enumerate(
        zip(raw.info["chs"], kinds, channel_types, strict=True)
    ):
        name, code = ch["ch_name"], ch["unit"]
        source_unit = original_units.get(name)
        effective_code = brainvision_units.get(source_unit, code) if code == FIFF.FIFF_UNIT_NONE else code
        if channel_type not in BIDS_CHANNEL_TYPES:
            channel_type = "OTHER"
        unit = units.get(effective_code, "n/a")
        if kind == "stim":
            unit = "1"
        elif effective_code == FIFF.FIFF_UNIT_V:
            data[index] *= 1e6
        elif kind in {"hbo", "hbr"} and code == FIFF.FIFF_UNIT_MOL:
            # MNE exposes haemoglobin concentration in molar units.
            unit = "mol/L"
        elif code not in units:
            unknown_units.add(int(code))
        channels.append(Channel(
            name, ch_type=channel_type, unit=unit,
            sensor=name if name in sensors else None,
            status="bad" if name in bads else "good",
            mne_type=kind, mne_unit_code=int(code),
            mne_original_unit=source_unit,
            mne_channel_info=_metadata_value(ch),
        ))

    if unknown_units:
        warnings.warn(f"Unmapped MNE unit codes {sorted(unknown_units)}. "
                      "Samples were retained in their MNE units.", stacklevel=2)
    channel_set = ChannelSet(channels=channels, sensors=sensors, coord_system=coord_system)
    return Signal(data.T, fs=float(raw.info["sfreq"]), channel_set=channel_set,
                  times=raw.times)


def _trigger_events(raw: "BaseRaw", data: NDArray) -> list[dict]:
    """Extract runs of nonzero integer trigger codes from each stim channel."""
    fs = float(raw.info["sfreq"])
    events = []
    for index, kind in enumerate(raw.get_channel_types()):
        if kind != "stim":
            continue
        name = raw.ch_names[index]
        codes = data[:, index]
        if not len(codes):
            continue
        if np.iscomplexobj(codes):
            if np.any(codes.imag != 0):
                warnings.warn(f"Complex trigger channel {name!r} has no integer events.",
                              stacklevel=2)
                continue
            codes = codes.real
        starts = np.r_[0, np.flatnonzero(codes[1:] != codes[:-1]) + 1]
        stops = np.r_[starts[1:], len(codes)]
        valid = np.isfinite(codes) & (codes == np.trunc(codes))
        if not np.all(valid):
            warnings.warn(f"Invalid trigger values in {name!r} were skipped in Events "
                          "and retained in Signal.", stacklevel=2)
        for start, stop in zip(starts, stops, strict=True):
            if not valid[start] or codes[start] == 0:
                continue
            previous = 0 if start == 0 else None
            if start and valid[start - 1]:
                previous = int(codes[start - 1])
            duration = (int(stop) - int(start)) / fs
            events.append({
                "source": "trigger", "onset": int(start) / fs, "duration": duration,
                "value": int(codes[start]), "sample": int(start), "stim_channel": name,
                "trigger_duration": duration, "previous_value": previous,
            })
    return events


def _annotation_events(raw: "BaseRaw", event_ids: Mapping[str, int]) -> list[dict]:
    """Keep annotation timing at full precision plus its nearest sample."""
    annotations = raw.annotations
    origin = annotations.orig_time
    measurement = raw.info["meas_date"]
    offset = -raw.first_time
    if origin is not None and measurement is not None:
        offset += (origin - measurement).total_seconds()
    extras = getattr(annotations, "extras", None)
    events = []
    for index, (onset, duration, description, channels) in enumerate(zip(
        annotations.onset, annotations.duration, annotations.description,
        annotations.ch_names, strict=True,
    )):
        description = str(description)
        code = event_ids.get(description, _MARKER_IDS.get(description))
        marker = _MARKER_CODE.fullmatch(description)
        if code is None and marker is not None:
            code = int(marker[2]) + _MARKER_OFFSETS[marker[1]]
        if code is None and re.fullmatch(r"[+-]?[0-9]+", description.strip()):
            code = int(description)
        relative = float(onset) + offset
        events.append({
            "source": "annotation", "onset": relative, "duration": float(duration),
            "trial_type": description, "value": None if code is None else int(code),
            "sample": round(relative * raw.info["sfreq"]),
            "annotation_channels": list(channels),
            "annotation_extras": _metadata_value(extras[index]) if extras is not None else {},
            "annotation_onset": float(onset),
        })
    return events


def _convert_events(
    raw: "BaseRaw", data: NDArray, event_ids: Mapping[str, int], merge: bool,
) -> Events:
    """Merge matching trigger/annotation pairs and keep independent events."""
    events = _trigger_events(raw, data)
    candidates = defaultdict(list)
    if merge:
        for trigger in events:
            candidates[trigger["sample"], trigger["value"]].append(trigger)
    for annotation in _annotation_events(raw, event_ids):
        description = annotation["trial_type"].lower()
        scoped = annotation["annotation_channels"]
        matches = [
            row for row in candidates.get((annotation["sample"], annotation["value"]), [])
            if not scoped or row["stim_channel"] in scoped
        ]
        if (len(matches) == 1 and matches[0]["source"] == "trigger"
                and not description.startswith(("bad", "edge"))):
            matches[0].update(annotation, source="trigger+annotation")
        else:
            events.append(annotation)

    rows = []
    for event in sorted(events, key=lambda row: row["onset"]):
        row = dict.fromkeys(_EVENT_COLUMNS)
        row.update(event, mne_sample=event["sample"] + int(raw.first_samp))
        # Keep integer IDs exact when pandas receives both IDs and missing values.
        for key in ("value", "previous_value"):
            if row[key] is None:
                row[key] = "n/a"
        rows.append(row)
    return Events(optional_columns=_EVENT_COLUMNS, descriptions={
        "sample": "Zero-based nearest sample in the converted signal",
        "mne_sample": "Nearest sample including MNE first_samp",
        "annotation_onset": "Stored annotation onset before origin conversion",
        "trigger_duration": "Duration in seconds of the nonzero trigger run",
    }).append(rows)


def _recording_metadata(raw: "BaseRaw", subject: str | None) -> tuple[BidsInfo, dict]:
    """Preserve acquisition identity and MNE-specific context."""
    info = raw.info
    participant = _metadata_value(info.get("subject_info") or {})
    if subject is None:
        candidate = participant.get("his_id", participant.get("id"))
        subject = str(candidate) if candidate is not None else "unknown"
        if not re.fullmatch(r"[A-Za-z0-9+]+", subject):
            subject = "unknown"
    date_acquired = info["meas_date"]
    scan = {}
    if date_acquired is not None:
        scan["acq_time"] = (date_acquired + timedelta(seconds=raw.first_time)).isoformat()
    metadata = {key: _metadata_value(info[key]) for key in _INFO_KEYS
                if info.get(key) is not None}
    metadata.update(
        first_samp=int(raw.first_samp), first_time=float(raw.first_time),
        meas_date=_metadata_value(date_acquired),
        annotation_orig_time=_metadata_value(raw.annotations.orig_time),
        raw_class=raw.__class__.__name__,
        filenames=[str(path) for path in raw.filenames if path is not None],
    )
    if getattr(raw, "impedances", None):
        metadata["impedances"] = _metadata_value(raw.impedances)
    return BidsInfo(subject, participant=participant, scan=scan), metadata


def mne_raw_to_medusa(
    raw: "BaseRaw", *, subject: str | None = None,
    annotation_event_ids: Mapping[str, int] | None = None,
    merge_events: bool = True,
) -> Recording:
    """Convert a loaded MNE Raw without modifying it.

    Parameters
    ----------
    raw
        MNE raw recording, including lazy file-backed instances.
    subject
        BIDS subject label. Defaults to a usable MNE identifier or "unknown".
    annotation_event_ids
        Mapping of descriptions to known codes. Numeric descriptions and
        recognizable BrainVision markers also supply codes by default.
    merge_events
        Merge an annotation with an unambiguous trigger on the nearest
        sample and with the same code. BAD and EDGE annotations remain separate.

    Returns
    -------
    recording
        A MEDUSA recording with one mixed-channel signal and an events timeline.

    Raises
    ------
    TypeError
        If raw is not an MNE BaseRaw instance.
    ValueError
        If the subject label is invalid.

    Notes
    -----
    Signal and event times share the first retained sample as their origin.
    Voltage channels are stored in microvolts. Sensor coordinates retain their
    MNE position and frame in metres wherever a metric position is available.

    Examples
    --------
    >>> import mne
    >>> import numpy as np
    >>> from mne_to_medusa import mne_raw_to_medusa
    >>> info = mne.create_info(["Cz"], 250., "eeg")
    >>> raw = mne.io.RawArray(np.zeros((1, 250)), info, verbose=False)
    >>> recording = mne_raw_to_medusa(raw, subject="01")
    """
    from mne.io import BaseRaw

    if not isinstance(raw, BaseRaw):
        raise TypeError("raw must be an mne.io.BaseRaw instance.")

    bids, metadata = _recording_metadata(raw, subject)
    signal = _convert_signal(raw)
    stream = signal.bids_datatype() or "signal"
    recording = Recording(bids).add_signal(stream, signal)
    recording.set_events(_convert_events(raw, signal.signal,
                                        annotation_event_ids or {}, merge_events))
    recording.set_experiment({"mne": metadata})

    device = metadata.get("device_info") or {}
    fields = {
        "PowerLineFrequency": metadata.get("line_freq"),
        "Manufacturer": device.get("manufacturer"),
        "ManufacturersModelName": device.get("model"),
        "DeviceSerialNumber": device.get("serial"),
    }
    recording.set_sidecar(stream, **{
        key: value for key, value in fields.items()
        if value is not None and key in recording.sidecars[stream]
    })
    return recording


def mne_to_medusa(
    file_path: str | Path, *, subject: str | None = None,
    annotation_event_ids: Mapping[str, int] | None = None,
    merge_events: bool = True, **kwargs: Any,
) -> Recording:
    """Load a file with mne.io.read_raw and convert it to MEDUSA.

    Parameters
    ----------
    file_path
        Path to the raw file accepted by MNE. For multi-file formats, pass
        the entry file, such as the BrainVision header.
    subject, annotation_event_ids, merge_events
        Options passed to mne_raw_to_medusa.
    **kwargs
        Options passed to the MNE reader, such as verbose or preload.

    Returns
    -------
    recording
        The converted MEDUSA recording.

    Examples
    --------
    >>> from pathlib import Path
    >>> from tempfile import TemporaryDirectory
    >>> import mne
    >>> import numpy as np
    >>> from mne_to_medusa import mne_to_medusa
    >>> raw = mne.io.RawArray(np.zeros((1, 10)),
    ...                       mne.create_info(["Cz"], 100., "eeg"), verbose=False)
    >>> with TemporaryDirectory() as folder:
    ...     source = Path(folder) / "example_raw.fif"
    ...     _ = raw.save(source, verbose=False)
    ...     recording = mne_to_medusa(source, subject="01", verbose=False)
    ...     recording.save(str(Path(folder) / "example.rec.h5"))
    """
    from mne.io import read_raw

    with read_raw(Path(file_path), **kwargs) as raw:
        return mne_raw_to_medusa(raw, subject=subject,
                                 annotation_event_ids=annotation_event_ids,
                                 merge_events=merge_events)
