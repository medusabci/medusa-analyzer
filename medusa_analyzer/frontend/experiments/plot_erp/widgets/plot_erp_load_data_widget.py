from __future__ import annotations

from pathlib import Path
from typing import Any

from medusa_analyzer.frontend.widgets.plot_workflow.load_data_widget import PlotWorkflowLoadDataWidget
from medusa_analyzer.frontend.widgets.plots.epoch_data import _load_epoch_file
from medusa_analyzer.frontend.widgets.plots.recording_ids import normalize_recording_id


class PlotERPLoadDataWidget(PlotWorkflowLoadDataWidget):
    @classmethod
    def page_title(cls) -> str:
        return "Load segmented epochs"

    @classmethod
    def page_description(cls) -> str:
        return "Select the derivatives folder that contains segmented epoch files."

    @classmethod
    def data_files_state_key(cls) -> str:
        return "epoch_files"

    def _discover_data_files(self, derivatives_path: Path) -> list[str]:
        allowed_extensions = {str(ext).lower() for ext in self.config.get("allowed_extensions", [])}
        segmented_path = derivatives_path / "segmented"
        if not segmented_path.is_dir():
            raise ValueError("Missing segmented folder. Plot ERP requires segmented epochs in derivatives/segmented.")
        files = []
        for file_path in segmented_path.rglob("*"):
            stem = file_path.stem
            if "_param-" in stem or "_band-" not in stem or "_segment-" not in stem:
                continue
            if allowed_extensions and file_path.suffix.lower() not in allowed_extensions:
                continue
            if file_path.is_file() and file_path.stat().st_size:
                files.append(str(file_path))
        if not files:
            raise ValueError("No segmented epochs found. Check the segmented folder for files "
                             "with _band- and _segment- in their names.")
        return sorted(files)

    def _validate_plot_input(self, config_data: dict[str, Any], sample: Path) -> None:
        if not self._check_sample(sample, _load_epoch_file):
            raise ValueError(f"Could not read the epoch signal and time vector from {sample.name}.")

    def _build_metadata(self, derivatives_path: Path, config_path: Path, config_data: dict[str, Any],
        channel_names: list[str], feature_files: list[str]) -> dict[str, Any]:
        metadata = super()._build_metadata(derivatives_path, config_path, config_data, channel_names, feature_files)
        metadata.pop("Selected features", None)
        metadata.pop("Feature files", None)
        metadata["Segmented files"] = len(feature_files)
        return metadata

    @classmethod
    def _recordings_from_derivatives(cls, derivatives_path: Path | None,
        ignored_prefixes: tuple[str, ...]) -> list[str]:
        return cls._recordings_from_segmented_files(derivatives_path, ignored_prefixes)

    def _recordings_from_discovered_files(self, file_paths: list[str],
        ignored_prefixes: tuple[str, ...]) -> list[str]:
        recordings = []
        for file_path in file_paths:
            path = Path(str(file_path))
            stem = path.stem
            if "_band-" in stem and "_segment-" in stem:
                recordings.append(normalize_recording_id(str(path), ignored_prefixes))
        return sorted({recording for recording in recordings if recording})


__all__ = ["PlotERPLoadDataWidget"]
