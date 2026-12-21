import json
import os
from shutil import copy2, rmtree
from tempfile import mkdtemp
from pathlib import Path
from collections import Counter


def _get_core_name(filename: str) -> str:
    """Extrae el nombre base del archivo omitiendo entidades dependientes (sub, ses, run)."""
    parts = filename.replace('.json', '').split('_')
    core_parts = [
        p for p in parts
        if not p.startswith('sub-')
        and not p.startswith('ses-')
        and not p.startswith('run-')
        and not p.startswith('acq-')
    ]
    return '_'.join(core_parts) + '.json'

def _load_json(path: Path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON file during inheritance pruning: {path}: {exc}") from exc


def _promote(parts, files, target_dir, prefix=""):
    groups = {}
    for path in files:
        groups.setdefault(_get_core_name(path.name), []).append(path)

    for core, paths in groups.items():
        if len(paths) < 2:
            continue
        target = target_dir / f"{prefix}{core}"
        counts = Counter(json.dumps(parts[path], sort_keys=True) for path in paths)
        common, count = counts.most_common(1)[0]
        if count <= len(paths) / 2:
            continue
        value = json.loads(common)
        # An existing inherited value may also apply to other recordings.
        if target in parts and parts[target] != value:
            continue
        parts[target] = value
        for path in paths:
            if path != target and parts[path] == value:
                del parts[path]


def _promote_parts(root, parts):
    subjects = [p for p in root.glob("sub-*") if p.is_dir()]
    for subject in subjects:
        nested = [p for p in parts if subject in p.parents and p.parent != subject]
        _promote(parts, nested, subject, subject.name + "_")
    _promote(parts, [p for p in parts if p.relative_to(root).parts[0].startswith("sub-")
                     and p.parent != root], root)


def _commit(root, originals, result):
    # Stage on the same filesystem so each replacement is atomic. Keep backups
    # until both the replacements and removal of redundant files succeed.
    work = Path(mkdtemp(dir=root, prefix=".prune-"))
    keep_backups = False
    try:
        staged, backups = {}, {}
        removed = originals.keys() - result.keys()
        for path, data in result.items():
            if path in originals and data == originals[path]:
                continue
            temp = work / f"new-{len(staged)}"
            temp.write_text(json.dumps(data, indent=4), encoding="utf-8")
            staged[path] = temp
        for path in (staged.keys() & originals.keys()) | removed:
            backup = work / "originals" / path.relative_to(root)
            backup.parent.mkdir(parents=True, exist_ok=True)
            copy2(path, backup)
            backups[path] = backup

        changed = []
        try:
            for path, temp in staged.items():
                if path in originals:
                    temp.replace(path)
                else:
                    if os.name == "nt":
                        temp.rename(path)  # Windows refuses to replace an existing file.
                    else:
                        path.hardlink_to(temp)
                changed.append(path)
            for path in sorted(removed):
                path.unlink()
                changed.append(path)
        except BaseException:
            for path in reversed(changed):
                try:
                    if path in backups:
                        backups[path].replace(path)
                    else:
                        path.unlink()
                except OSError:
                    keep_backups = True
            if keep_backups:
                raise RuntimeError(f"Incomplete rollback. Recovery files retained in {work}")
            raise
    finally:
        if not keep_backups:
            rmtree(work)


def prune_output(bids_root: Path):
    """Plan inheritance in memory before changing any dataset files."""
    root = Path(bids_root)
    originals, tasks, hardware = {}, {}, {}
    for path in root.rglob("*.json"):
        relative = path.relative_to(root)
        if (path.name in {"dataset_description.json", "participants.json"}
                or relative.parts[0].startswith(".prune-")
                or relative.parts[0] == "derivatives" or "_temp" in path.name):
            continue
        data = _load_json(path)
        if not isinstance(data, dict) or not data:
            continue
        originals[path] = data
        if "TaskInformation" in data:
            tasks[path] = {"TaskInformation": data["TaskInformation"]}
        other = {k: v for k, v in data.items() if k != "TaskInformation"}
        if other:
            hardware[path] = other

    _promote_parts(root, tasks)
    _promote_parts(root, hardware)
    result = {path: {**tasks.get(path, {}), **hardware.get(path, {})}
              for path in tasks.keys() | hardware.keys()}
    _commit(root, originals, result)
