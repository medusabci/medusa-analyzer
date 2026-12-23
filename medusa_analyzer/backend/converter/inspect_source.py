import re

from pathlib import Path
from typing import Dict, List, Tuple, Any, Callable

VALID_BIDS_ENTITIES = ['sub', 'ses', 'task', 'acq', 'run', 'recording']
accepted_suffix = 'rec'


def discover_source_files(root: Path, extensions) -> list[Path]:
    """Visit each directory once and retain the configured extension order."""
    buckets = {ext.lower(): [] for ext in extensions}
    for path in root.rglob("*"):
        bucket = buckets.get(path.suffix.lower())
        if bucket is not None and path.is_file():
            bucket.append(path)
    return [path for paths in buckets.values() for path in paths]


def inspect_converter_source(files: Path|List[Path], validation_type: str, path: Path | None = None,
                             progress_callback: Callable[[int], None] | None = None,
                             log_callback: Callable[[str, str], None] | None = None) -> List[Path|None]:
    """
    Valida un árbol de directorios para asegurar que los archivos .mat
    y sus carpetas contenedoras siguen la convención estándar de BIDS.
    """

    # Expresión regular para validar el formato de una entidad BIDS (ej. sub-01, task-rest)
    bids_entity_pattern = re.compile(r'^[a-zA-Z0-9]+-[a-zA-Z0-9]+$')

    if not files:
        return []
    idx_callback = 90 / len(files)

    valid_files = []

    for index, file in enumerate(files, 1):

        progress_callback(int(idx_callback*index - 0.5*idx_callback + 5))

        # Ignorar archivos o carpetas ocultas (que empiezan por .)
        if any(part.startswith('.') for part in file.parts):
            continue

        if validation_type != 'files':
            relative_path = file.relative_to(path)
            relative_path_parts = relative_path.parent.parts

            filename = file.stem
            if filename.lower().endswith(".rec"):
                filename = filename[:-4] + "_rec"
            filename_parts = filename.split('_')

            entities_file = {}

            # 1. Validar que el nombre del archivo contiene entidades correctas y en orden
            if filename_parts[-1] != accepted_suffix:
                log_callback(
                    f"[{filename}] Suffix {filename_parts[-1]} is not valid. MEDUSA Studio files must end with {accepted_suffix}.",
                    "warning")
                continue

            last_entity_index = -1
            invalid_entity = False
            for part in filename_parts[:-1]: # El último elemento en BIDS suele ser el sufijo (ej. 'eeg', 'meg', 'bold'), no una entidad
                if not bids_entity_pattern.match(part):
                    log_callback(
                        f"[{filename}] Entity {part} is not valid. It should follow the format 'key-value'.",
                        "warning")
                    invalid_entity = True
                    break

                key, value = part.split('-', 1)
                if key not in VALID_BIDS_ENTITIES:
                    log_callback(
                        f"[{filename}] Entity key '{key}' is not a valid or recognized BIDS entity.",
                        "warning")
                    invalid_entity = True
                    break
                else:
                    current_entity_index = VALID_BIDS_ENTITIES.index(key)
                    if current_entity_index < last_entity_index:
                        log_callback(
                            f"[{filename}] Entity '{key}' is out of order. Entities must follow the established BIDS sequence.",
                            "warning")
                        invalid_entity = True
                        break
                    last_entity_index = current_entity_index

                entities_file[key] = value

            if invalid_entity:
                continue
            # 2. Comprobar que existe la entidad obligatoria 'sub'
            if 'sub' not in entities_file:
                log_callback(f"[{filename}] Mandatory entity 'sub' is missing in the file name.",
                             "warning")
                continue

            # 3. Validar coherencia entre el nombre del archivo y el árbol de carpetas
            expected_sub = f"sub-{entities_file['sub']}"
            if expected_sub not in relative_path_parts:
                log_callback(
                    f"[{filename}] Incorrect folder structure. There is no folder named 'sub-{expected_sub}'.",
                    "warning")
                continue

            if 'ses' in entities_file:
                expected_ses = f"ses-{entities_file['ses']}"
                if expected_ses not in relative_path_parts:
                    log_callback(
                        f"[{filename}] Incorrect folder structure. There is no folder named 'ses-{expected_ses}'.",
                        "warning")
                    continue

                elif expected_sub in relative_path_parts:
                    # Validar que 'sub' sea una carpeta padre o anterior a 'ses' en la ruta
                    sub_index = relative_path_parts.index(expected_sub)
                    ses_index = relative_path_parts.index(expected_ses)
                    if sub_index > ses_index:
                        log_callback(
                            f"[{filename}] Incorrect folder hierarchy. Folder '{expected_sub}' must appear before '{expected_ses}'.",
                            "warning")
                        continue

            # 4. Validar que los nombres de las carpetas padre sigan nomenclatura compatible con BIDS
            # Las carpetas permitidas suelen ser de tipo sub-X, ses-Y.
            # Antes hemos validado que sub y ses existan y estén en su orden, pero esto evalúa que no haya carpetas
            # inválidas ente medias
            folders = {expected_sub}
            if "ses" in entities_file:
                folders.add(expected_ses)
            if not folders.issuperset(relative_path_parts):
                log_callback(f"[{relative_path}] Unexpected MEDUSA Studio folder structure.", "warning")
                continue
        valid_files.append(file)
    return valid_files

def summarize_source_dataset(files: List[Path]) -> Dict[str, int|List[Any]]:

    subs = set()
    tasks = set()
    sess = set()

    # 1. Recorrer cada fichero para extraer la información
    for file in files:
        # .stem coge el nombre del fichero sin la extensión final (ej: .nii.gz)
        base_name = file.stem

        # Partimos el nombre por las _ para obtener las entidades BIDS
        parts = base_name.split('_')

        for part in parts:
            # Separamos la clave del valor (ej: 'sub-01' -> ['sub', '01'])
            if '-' in part:
                key, value = part.split('-', 1)

                if key == 'sub':
                    subs.add(value)
                elif key == 'ses':
                    sess.add(value)
                elif key == 'task':
                    tasks.add(value)

    # 2. Calcular el resumen a partir de la información recolectada
    total_files = len(files)
    n_subs = len(subs)
    n_tasks = len(tasks)

    # 3. Crear el diccionario final con el resumen
    return {
        "Total files": total_files,
        "Number of subjects": n_subs,
        "Number of tasks": n_tasks,
        "Task list": list(tasks)
    }

def load_converter_source(input_data: Path|List[Path], validation_type: str, extensions: Tuple[str, ...] | None = None,
                         progress_callback: Callable[[int], None] | None = None,
                         log_callback: Callable[[str, str], None] | None = None):

    progress_callback(5)
    log_callback(rf"Analysing input data...", "")

    if validation_type == 'studio':
        if not input_data.is_dir():
            raise ValueError(f"MEDUSA Studio folder does not exist: {input_data}")
        # Iterar de forma recursiva buscando solo archivos con las extensiones indicadas
        files = discover_source_files(input_data, extensions)
        if not files:
            # 4. Crear un mensaje de error más informativo
            extension_list_str = ", ".join([f"{ext}" for ext in extensions])
            error_msg = f"No files with the following extensions were found: {extension_list_str}."
            log_callback(error_msg,"error")
            raise Exception(error_msg)
        valid_files = inspect_converter_source(files, validation_type, input_data, progress_callback, log_callback)
    else:
        files = input_data
        for path in files:
            if not path.is_file():
                raise ValueError(f"Recording file not found: {path}")
            if extensions and path.suffix.lower() not in extensions:
                raise ValueError(f"Unsupported recording file: {path.name}")
        valid_files = inspect_converter_source(files, validation_type, None, progress_callback, log_callback)

    if not valid_files:
        error_msg = rf"From a total number of {len(files)} files, none of them were valid. Please check that you have recorded them with the proper MEDUSA version (≥2026)."
        log_callback(error_msg, "error")
        raise Exception(error_msg)

    # File names alone cannot distinguish a recording from an unrelated JSON file.
    from medusa.core import Recording
    sample = valid_files[0]
    log_callback(f"Checking recording {sample.name}...", "info")
    try:
        recording = Recording.load(str(sample))
    except Exception as exc:
        raise ValueError(f"Could not read {sample.name} as a MEDUSA recording. {exc}") from exc
    if not recording.data:
        raise ValueError(f"No recording data found in {sample.name}.")

    progress_callback(95)
    log_callback(rf"Successfully validated input data","")
    log_callback(rf"{len(valid_files)} files detected","")
    log_callback(rf"Creating dataset summary...","")
    summary = summarize_source_dataset(valid_files)
    log_callback(rf"Dataset summary created","")
    log_callback(rf"Input data analysis finished","")
    progress_callback(100)

    return summary

# # --- Ejemplo de Uso ---
# if __name__ == "__main__":
#     results = read_converter_input(rf'D:\MEDUSA\medusa-analyzer-KEOPS\sample_data\medusa_files_new_model', 'files', ('.json',))
#     print(results)
