from pathlib import Path
from typing import List, Tuple, Callable
from datetime import date, datetime
import json
import pandas as pd
import shutil
from medusa_analyzer.backend.converter.inspect_source import discover_source_files, inspect_converter_source
from medusa_analyzer.backend.converter.prune_output import prune_output
from medusa_analyzer.backend.converter.mne_to_medusa import mne_to_medusa
from medusa.core.legacy.convert import recorder_recording_to_v2, cvep_recording_to_v2, rcp_recording_to_v2, mi_recording_to_v2, edubiomat_recording_to_v2
from medusa.core.legacy.recording import Recording as LegacyRecording
from medusa.core import Recording
import numpy as np

SENSOR_NAMES = {'eeg': 'electrodes',
                'fnirs': 'optodes'}

def to_pascal_case(snake_str):
    """Convierte una cadena de snake_case a camelCase."""
    components = snake_str.split('_')
    return ''.join(x.title() for x in components)

def keys_to_pascal_case(data):
    """
    Recorre recursivamente diccionarios y listas para aplicar
    la conversión a camelCase exclusivamente a las claves.
    """
    if isinstance(data, dict):
        # Si es un diccionario, convierte la clave y llama recursivamente para el valor
        return {to_pascal_case(key): keys_to_pascal_case(value) for key, value in data.items()}
    elif isinstance(data, list):
        # Si es una lista, llama recursivamente sobre sus elementos por si contienen diccionarios
        return [keys_to_pascal_case(item) for item in data]
    else:
        # Caso base: devuelve el valor tal cual (int, float, str, booleanos)
        return data

def _remove_nulls(obj):
    if isinstance(obj, dict):
        return {k: _remove_nulls(v) for k, v in obj.items() if v is not None}
    elif isinstance(obj, list):
        return [_remove_nulls(item) for item in obj if item is not None]
    return obj


def _json_safe(obj):
    if isinstance(obj, dict):
        return {str(k): _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [_json_safe(item) for item in obj]
    if isinstance(obj, (datetime, date)):
        return obj.isoformat()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, np.generic):
        return obj.item()
    try:
        json.dumps(obj)
        return obj
    except TypeError:
        return str(obj)


def _recorder_timeline(data, content):
    """Express Recorder samples and marks relative to this stream's first sample."""
    times = np.asarray(content.times, dtype=float)
    if not times.size or not np.isfinite(times).all() or content.fs <= 0:
        raise ValueError("Invalid Recorder timestamps or sampling frequency")
    start = times[0]
    relative = times - start
    span = relative.max() + 1 / content.fs
    reference = data.data.get("eeg", content)
    ref_start = float(reference.times[0])
    ref_end = float(reference.times[-1])
    # Disjoint clocks cannot be synchronized precisely without common markers.
    estimated = start >= ref_end + 1 / reference.fs or start + span <= ref_start
    offset = ref_start if estimated else start
    # Uniform streams are reconstructed on an N/fs axis by the Analyzer.
    if not estimated and np.isclose(span, len(times) / content.fs, rtol=0.01):
        span = min(span, len(times) / content.fs)
    info = {"FirstSampleOffset": float(start),
            "EventAlignment": "estimated" if estimated else "relative"}
    if data.events is None:
        return relative, None, info
    df = data.events.df.copy()
    onset = df["onset"].astype(float)
    duration = df["duration"].astype(float)
    # Older kernels stored the absolute final EEG timestamp for unpaired marks.
    origin = data.experiment.get("time_origin")
    if origin is not None and "mark_type" in df:
        unclosed = df["mark_type"].eq("condition") & duration.eq(float(origin) + ref_end)
        duration = duration.mask(unclosed, (ref_end - onset).clip(lower=0))
    local = onset - offset
    stop = local + duration
    keep = (local < span) & ((local >= 0) | (stop > 0))
    df["onset"] = local.clip(lower=0)
    df["duration"] = (stop.clip(upper=span) - df["onset"]).clip(lower=0)
    if estimated:
        df["alignment_status"] = np.where(
            (local < 0) | (stop > span + 0.1), "estimated_partial", "estimated"
        )
    info["ExcludedEventCount"] = int((~keep).sum())
    return relative, df.loc[keep], info


def _convert_medusa_to_mpl(data: Recording, output_path: Path):

    if not hasattr(data, "bids"):
        raise ValueError("The 'bids' key is missing from data.")

    # 1. Extracción de entidades BIDS
    subject = data.bids.subject
    session = data.bids.session
    task = data.bids.task
    acq = data.bids.acquisition
    run = data.bids.run

    entities = []
    entities.append(f"sub-{subject}")
    if session is not None: entities.append(f"ses-{session}")
    if task is not None: entities.append(f"task-{task}")
    if acq is not None: entities.append(f"acq-{acq}")
    if run is not None: entities.append(f"run-{run}")

    base_name = "_".join(entities)

    # Construcción de la ruta del sujeto y sesión (ej. dataset/sub-01/ses-01/)
    subject_output_path = output_path / f"sub-{subject}"
    if session is not None:
        subject_output_path = subject_output_path / f"ses-{session}"

    # Detect a repeated recording before appending participant rows or writing streams.
    for data_type in data.data:
        directory = subject_output_path / data_type
        suffixes = [f"{data_type}.json", f"{data_type}.mpl", "channels.tsv", "sensors.tsv",
                    "events.tsv", "events.json"]
        for suffix in suffixes:
            target = directory / f"{base_name}_{suffix}"
            if target.exists():
                raise FileExistsError(f"Recording output already exists: {target}")

    # Get experiment info
    experiment = keys_to_pascal_case(data.experiment)
    # experiment['TaskInformation'] = experiment

    # 2. Datos de Participant guardados en el participants.tsv raíz
    sociodemographics = data.bids.participant
    if sociodemographics is not None:
        sociodemographics_file = output_path / "participants.tsv"
        row = {"participant_id": f"sub-{subject}"}
        row.update(sociodemographics)
        df_part = pd.DataFrame([row])

        # Si el TSV existe, se añade la fila al final sin rescribir el encabezado
        if sociodemographics_file.exists():
            df_part.to_csv(sociodemographics_file, mode='a', sep='\t', index=False, header=False)
        else:
            df_part.to_csv(sociodemographics_file, sep='\t', index=False)

    # 3. Carpetas de data_type (eeg, emg, etc.) y Sidecars asociados
    for data_type, content in data.data.items():
        full_output_path = subject_output_path / data_type
        full_output_path.mkdir(parents=True, exist_ok=True)

        # Guardado de metadata tabular como electrodes, channels o sensors en formato TSV
        chann_data = content.channel_set
        for key_tsv in ['channels', 'sensors']:
            current_key = getattr(chann_data, key_tsv)
            if current_key:
                try:
                    df_tsv = pd.DataFrame([vars(channel) for channel in current_key]).fillna('n/a')
                except:
                    df_tsv = pd.DataFrame.from_dict({key: vars(sensor) for key, sensor in current_key.items()},orient='index').fillna('n/a')
                df_tsv = df_tsv.rename(columns={
                    'uid': 'name',
                    'ch_type': 'type',
                    'sensor_type': 'type',
                    'unit': 'units'
                })
                if key_tsv == 'sensors':
                    key_tsv = SENSOR_NAMES.get(data_type,'sensors')

                    df_tsv['x'] = df_tsv['coordinates'].str[0]
                    df_tsv['y'] = df_tsv['coordinates'].str[1]
                    df_tsv['z'] = df_tsv['coordinates'].str[2]

                    # 2. Eliminar la columna original
                    df_tsv = df_tsv.drop(columns=['coordinates'])

                df_tsv.to_csv(full_output_path / f"{base_name}_{key_tsv}.tsv", mode="x", sep='\t', index=False)

        # Se genera el sidecar del datatype omitiendo el bloque pesado de la señal cruda
        sidecar = {k: v for k, v in data.sidecars[data_type].items()}
        if experiment is not None:
            sidecar.update(experiment)
        times = content.times
        event_rows = None
        if (experiment or {}).get("Kind") == "recorder-marks":
            times, event_rows, timing = _recorder_timeline(data, content)
            sidecar.update(timing)

        sidecar = _json_safe(_remove_nulls(sidecar))  # Eliminación de campos null
        with open(full_output_path / f"{base_name}_{data_type}.json", 'x', encoding='utf-8') as f:
            json.dump(sidecar, f, indent=4)

        # 3.5 Exportación de la señal cruda a formato EDF
        # Extracción de nombres de canales
        ch_names = [str(ch.label) for ch in content.channel_set.channels]
        # Estructuración del diccionario de salida
        signal_export = {
            "fs": float(content.fs),
            "channels": ch_names,
            "times": times.tolist(),
            "signal": content.signal.tolist()
        }

        # Se omite el parámetro 'indent' para evitar que el tamaño del archivo
        # crezca desproporcionadamente debido a la matriz de la señal.
        with open(full_output_path / f"{base_name}_{data_type}.mpl", 'x', encoding='utf-8') as f:
            json.dump(signal_export, f)

        _write_events_files(data.events, full_output_path, base_name, event_rows)

def _write_events_files(events, output_path: Path, base_name: str, event_rows=None):
    if events and hasattr(events, 'df'):
        df_events = events.df if event_rows is None else event_rows
        # Export to TSV (BIDS uses 'n/a' for missing values)
        df_events.to_csv(output_path / f"{base_name}_events.tsv", mode="x", sep='\t', index=False, na_rep='n/a')

        # Generate and export JSON sidecar according to BIDS dictionary structure
        events_sidecar = {}
        if "alignment_status" in df_events:
            events_sidecar["AlignmentStatus"] = {
                "Description": "Alignment assumes simultaneous stream starts. Partial events were clipped to available samples."
            }
        for col_name, desc_text in events.descriptions.items():
            events_sidecar[to_pascal_case(col_name)] = desc_text
        events_sidecar = _json_safe(_remove_nulls(events_sidecar))  # Eliminación de campos null
        with open(output_path / f"{base_name}_events.json", 'x', encoding='utf-8') as f:
            json.dump(events_sidecar, f, indent=4)


def file_to_bids(input_path: Path, output_path: Path, bids_entities: dict[str, str] | None = None):
    """
    Lee un archivo JSON estructurado y lo exporta en un formato compatible con BIDS.
    """
    input_path = Path(input_path)
    output_path = Path(output_path)

    if str(input_path).lower().endswith((".h5", ".bson", ".rec.json", "_rec.json")):
        data = _load_medusa_recording(input_path)

        if bids_entities:
            data.bids = _bids_info_from_entities(
                bids_entities,
                existing=getattr(data, "bids", None),
            )

        _convert_medusa_to_mpl(data, output_path)
    else:
        entities = dict(bids_entities or {})
        entities["task"] = entities.get("task") or "rest"

        data_mds = mne_to_medusa(input_path)
        data_mds.bids = _bids_info_from_entities(entities, existing=data_mds.bids)
        data_mds.set_sidecar(TaskName=entities["task"])
        _convert_medusa_to_mpl(data_mds, output_path)


def _load_medusa_recording(input_path):
    try:
        # Try loading the recording directly as v2
        return Recording.load(str(input_path))

    except Exception as load_error:
        if not str(input_path).lower().endswith(".bson"):
            raise

        # Load the legacy recording
        mds_old = LegacyRecording.load(str(input_path))

        converters = [
            recorder_recording_to_v2,
            cvep_recording_to_v2,
            rcp_recording_to_v2,
            mi_recording_to_v2,
            edubiomat_recording_to_v2,
        ]

        errors = []

        # Try each legacy-to-v2 converter
        for converter in converters:
            try:
                recording = converter(mds_old)

                if not isinstance(recording, Recording):
                    raise TypeError("Invalid Recording v2 object")

                return recording

            except Exception as exc:
                errors.append(f"{converter.__name__}: {exc}")

        raise RuntimeError(
            f"Could not convert legacy recording: {input_path}\n"
            + "\n".join(errors)
        ) from load_error


def _bids_info_from_entities(entities: dict[str, str], existing=None):
    from medusa.core.data import BidsInfo

    return BidsInfo(
        subject=entities.get("sub") or getattr(existing, "subject", None),
        session=_optional_entity(entities, "ses") or getattr(existing, "session", None),
        task=entities.get("task") or getattr(existing, "task", None),
        acquisition=_optional_entity(entities, "acq") or getattr(existing, "acquisition", None),
        run=_optional_entity(entities, "run") or getattr(existing, "run", None),
        participant=getattr(existing, "participant", None),
        scan=getattr(existing, "scan", None),
    )


def _optional_entity(entities: dict[str, str], key: str) -> str | None:
    value = entities.get(key)
    return value or None


def run_conversion(input_data: List[str], output_path: str, extensions: Tuple[str, ...] = ('.mat', '.h5py'),
                   progress_callback: Callable[[int], None] | None = None,
                   log_callback: Callable[[str, str], None] | None = None) -> None:
    """
    Ejecuta el proceso de conversión para la ruta especificada.

    Args:
        path: La ruta al directorio o archivo que se va a convertir.

    Returns:
        bool: Devuelve True si la conversión fue exitosa, False en caso contrario.
    """
    progress_callback(0)
    log_callback(f"MEDUSA file converter started", "")
    log_callback(f"Reading input data...", "")

    output_path = Path(output_path)
    try:
        output_path.mkdir(parents=True, exist_ok=True)
    except Exception as e:
        error_msg = rf"Cannot create output folder: {e}."
        log_callback(error_msg, "error")
        raise Exception(error_msg)

    if len(input_data) == 1 and Path(input_data[0]).is_dir():
        root_path = Path(input_data[0])
        # Iterar de forma recursiva buscando solo archivos con las extensiones indicadas
        candidates = discover_source_files(root_path, extensions)
        files = inspect_converter_source(candidates, "studio", root_path,
                                         progress_callback=lambda _: None, log_callback=log_callback)

        if not files:
            # 4. Crear un mensaje de error más informativo
            extension_list_str = ", ".join([f"{ext}" for ext in extensions])
            error_msg = f"No valid recordings found with these extensions: {extension_list_str}."
            log_callback(error_msg, "error")
            raise Exception(error_msg)
    else:
        files = [Path(file) for file in input_data]
        root_path = files[0].parent

    # Gestión de dataset_description.json en la raíz del output
    dataset_desc_src = root_path / "dataset_description.json"
    # Se evalúa solo si no existe ya en el destino para evitar sobreescrituras en bucles
    try:
        description = output_path / "dataset_description.json"
        if description.exists():
            log_callback("Keeping existing dataset_description.json", "")
        elif dataset_desc_src.exists():
            with dataset_desc_src.open("rb") as source, description.open("xb") as target:
                shutil.copyfileobj(source, target)
        else:
            default_dataset_desc = {
                "Name": output_path.name,
                "BIDSVersion": "MEDUSA-derived BIDS"
            }
            with open(output_path / "dataset_description.json", 'x', encoding='utf-8') as f:
                json.dump(default_dataset_desc, f, indent=4)
    except Exception as e:
        error_msg = f"Unable to create dataset_description.json. Verify permissions."
        log_callback(error_msg, "error")
        raise Exception(error_msg)

    progress_callback(5)
    log_callback(rf"Successfully read input data","")
    log_callback(rf"{len(files)} files detected","")
    log_callback(rf"Starting conversion...","")

    idx_callback = 90 / len(files)

    valid_files = []
    for index, file in enumerate(files, 1):
        try:
            file_to_bids(file, output_path)

            progress_callback(int(idx_callback * index - 0.5 * idx_callback + 5))
            log_callback(f"[{file.stem}] Successfully converted", "")
        except Exception as e:
            error_msg = f"[{file.stem}] Exception {e} during conversion"
            log_callback(error_msg, "error")
        else:
            valid_files.append(file)

    progress_callback(95)
    log_callback(rf"Successfully converted {len(valid_files)} files","")
    log_callback(rf"Starting inheritance-based file pruning...","")

    try:
        prune_output(output_path)
    except Exception as e:
        error_msg = f"Exception during dataset inheritance-based file pruning: {e}"
        log_callback(error_msg, "error")
        raise Exception(error_msg)

    progress_callback(100)
    log_callback(rf"Inheritance-based file pruning successfully run","")
    log_callback(rf"Conversion completed: {len(valid_files)} of {len(files)} files converted successfully","")


    return
