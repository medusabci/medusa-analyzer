"""Discover preprocessed signals and select compatible Timeplot recordings.

Relevant Classes and Functions:
- discover_recordings indexes output paths without loading sample matrices.
- TimeplotLoadDataWidget lists available and unsupported signal types.

Component Hierarchy:
load_data
    TimeplotLoadDataWidget
        __init__, _build_selection, _loaded, _clear_loaded_state,
        _set_checked, _sync_selection, can_continue

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.timeplot identifies recording files.
- medusa_analyzer.frontend.validation.bids_validator parses BIDS suffixes.
- medusa_analyzer.frontend.widgets.load_data runs the folder selection worker.
- medusa_analyzer.frontend.widgets.plot_workflow.load_data_widget reads config.
- medusa_analyzer.frontend.widgets.plot_workflow.group_assignment_widget filters rows.
- medusa_analyzer.frontend.experiments.timeplot.widgets.visualization registers viewers.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QHeaderView, QHBoxLayout, QLineEdit, QPushButton, QTableWidget, QTableWidgetItem,
)

from medusa_analyzer.backend.experiments.timeplot import TimeplotRecording
from medusa_analyzer.frontend.validation.bids_validator import parse_bids_name
from medusa_analyzer.frontend.widgets.load_data import LoadDataAction, LoadDataWidget, WorkerCall
from medusa_analyzer.frontend.widgets.plot_workflow.group_assignment_widget import _filter_table_items
from medusa_analyzer.frontend.widgets.plot_workflow.load_data_widget import read_derivatives_config
from .visualization import VIEWERS


def discover_recordings(folder: str, settings: dict, *, progress_callback: Callable[[int], None],
                        log_callback: Callable[[str, str], None]) -> dict:
    """Match continuous outputs to original paths, including relocated datasets.

    Parameters
    ----------
    folder : str
        Dataset, derivatives or preprocessed directory.
    settings : dict
        Expected derivatives directory and configuration file names.
    progress_callback, log_callback : callable
        Progress and message callbacks supplied by the load worker.

    Returns
    -------
    dict
        Recording descriptors and saved preprocessing options.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.frontend.widgets.plot_workflow.load_data_widget.read_derivatives_config
      validates the common derivatives structure.
    - medusa_analyzer.frontend.experiments.timeplot.widgets.load_data._index_recordings
      matches saved recordings to continuous outputs.
    """
    path = Path(folder)
    if path.name.lower() == "preprocessed":
        path = path.parent
    derivatives, config = read_derivatives_config(
        path, settings["required_folder_name"], settings["required_config_file"],
        progress_callback, log_callback)
    output = derivatives / "preprocessed"
    if not output.is_dir():
        raise ValueError("The derivatives folder has no preprocessed directory.")
    preprocessing = config.get("preprocessing", {})
    if not isinstance(preprocessing, dict):
        raise ValueError("Expected preprocessing settings in config.json to be a JSON object.")
    bands = preprocessing.get("selected_frequency_bands", [])
    if not isinstance(bands, list) or not all(
            isinstance(band, dict) and isinstance(band.get("id"), str) and band["id"].strip() for band in bands):
        raise ValueError("Invalid selected_frequency_bands in config.json. Each band requires an ID.")
    log_callback("Finding preprocessed recordings...", "info")
    recordings = _index_recordings(output, config)
    if not recordings:
        raise ValueError("No preprocessed recordings were found.")
    progress_callback(100)
    return {"recordings": recordings, "preprocessing": preprocessing}


def _index_recordings(output: Path, config: dict) -> list[TimeplotRecording]:
    """Match saved recording paths to the actual files under preprocessed.

    Parameters
    ----------
    output : Path
        Directory containing the continuous JSON files.
    config : dict
        Saved pipeline state, including the original BIDS root when known.

    Returns
    -------
    list of TimeplotRecording
        Sorted inventory, including signal types without an installed viewer.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.frontend.validation.bids_validator.parse_bids_name identifies
      signal types omitted from the saved selection.
    - medusa_analyzer.backend.experiments.timeplot.TimeplotRecording stores paths.
    """
    sources = {}
    for row in config.get("selected_recordings", []):
        if row.get("relative_path"):
            original = Path(row["relative_path"].replace("\\", "/"))
            sources[original.with_suffix(".json")] = (original, row)
    root = output.parent.parent
    local_dataset = (root / "dataset_description.json").is_file()
    recordings = []
    for file in sorted(output.rglob("*.json")):
        relative = file.relative_to(output)
        original, row = sources.get(relative, (relative, {}))
        parsed = parse_bids_name(file)
        if not row and "sub" not in parsed["entities"]:
            continue
        datatype = str(row.get("datatype") or parsed["suffix"]).strip().lower()
        # A moved dataset takes precedence over absolute paths saved at analysis time.
        local = root / original
        if local_dataset or (local.parent != root and local.parent.is_dir()):
            source = local
        elif config.get("bids_root"):
            source = Path(config["bids_root"]) / original
        else:
            source = Path(row["path"]) if row.get("path") else local
        recordings.append(TimeplotRecording(file, relative, datatype, source))
    return recordings


class TimeplotLoadDataWidget(LoadDataWidget):
    """Select any subset of the recordings with a registered viewer."""

    def __init__(self, experiment_info: dict, defaults: dict, state: dict):
        """Configure the shared folder picker and recording selection table.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.widgets.load_data.LoadDataWidget runs
          discover_recordings through a LoadDataAction and WorkerCall.
        """
        config = defaults["load_data"]
        action = LoadDataAction(
            id="recordings", label="Select folder",
            select=lambda widget: widget.select_directory("Select dataset, derivatives or preprocessed"),
            build_call=lambda path: WorkerCall(discover_recordings, (path, config)),
            display_names=lambda path: [path], status_text="Finding preprocessed recordings...",
        )
        super().__init__(config, state, [action], "Load data",
                         "Select a dataset, derivatives or preprocessed folder. "
                         "Choose the recordings to open in separate tabs.", {})
        self.files.setFixedHeight(44)
        self.status_label.set_status("idle", "Select a folder to list preprocessed recordings.")
        self.recordings: list[TimeplotRecording] = []
        self._build_selection()

    def _build_selection(self) -> None:
        """Add searchable recording rows and batch actions to the load panel.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.widgets.plot_workflow.group_assignment_widget._filter_table_items
          filters paths using the same search rules as group assignment.
        """
        actions = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find a subject, session or recording…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda text: _filter_table_items(self.table, text))
        actions.addWidget(self.search, 1)
        for title, checked in (("Select visible", True), ("Clear", False)):
            button = QPushButton(title)
            button.setProperty("variant", "secondary" if checked else "ghost")
            button.clicked.connect(lambda _, value=checked: self._set_checked(value))
            actions.addWidget(button)
        self.table = QTableWidget(0, 3)
        self.table.setProperty("role", "assignment-table")
        self.table.setHorizontalHeaderLabels(["Recording", "Signal", "Timeplot"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setMinimumHeight(240)
        self.table.itemChanged.connect(self._sync_selection)
        layout = self.files.parentWidget().layout()
        layout.insertLayout(2, actions)
        layout.insertWidget(3, self.table, 1)
        self.content.layout().setStretchFactor(self.files.parentWidget(), 1)

    def _loaded(self, results: dict) -> None:
        """List every recording and disable rows without a compatible viewer."""
        self.recordings = results["recordings"]
        self.state["input_data"] = [self._selected_source]
        self.state["preprocessing"] = results["preprocessing"]
        with QSignalBlocker(self.table):
            self.table.setRowCount(len(self.recordings))
            for row, recording in enumerate(self.recordings):
                available = recording.datatype in VIEWERS
                fields = (recording.relative_path.as_posix(), recording.datatype.upper(),
                          "Available" if available else "Unavailable")
                for column, text in enumerate(fields):
                    item = QTableWidgetItem(text)
                    item.setToolTip(text)
                    if not available:
                        item.setFlags(Qt.ItemFlag.NoItemFlags)
                    elif column == 0:
                        item.setCheckState(Qt.CheckState.Unchecked)
                    self.table.setItem(row, column, item)
        self._sync_selection()

    def _clear_loaded_state(self) -> None:
        """Remove selection and settings before starting a new folder scan."""
        super()._clear_loaded_state()
        self.recordings = []
        self.search.clear()
        self.table.setRowCount(0)
        self.state.pop("selected_recordings", None)
        self.state.pop("preprocessing", None)

    def _set_checked(self, checked: bool) -> None:
        """Select all compatible visible rows or clear the entire selection."""
        with QSignalBlocker(self.table):
            for row, recording in enumerate(self.recordings):
                if recording.datatype in VIEWERS and (not checked or not self.table.isRowHidden(row)):
                    self.table.item(row, 0).setCheckState(
                        Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._sync_selection()

    def _sync_selection(self) -> None:
        """Store only checked, supported records and refresh navigation."""
        selected = [rec for row, rec in enumerate(self.recordings)
                    if rec.datatype in VIEWERS and self.table.item(row, 0).checkState() == Qt.CheckState.Checked]
        self.state["selected_recordings"] = selected
        compatible = sum(rec.datatype in VIEWERS for rec in self.recordings)
        if self.recordings and not compatible:
            self.status_label.set_status("warning", "No compatible recordings. Timeplot currently supports EEG.")
        elif self.recordings:
            self.status_label.set_status("ready" if selected else "idle",
                                         f"{len(selected)} selected · {compatible} available · "
                                         f"{len(self.recordings) - compatible} unsupported")
        self.changed.emit()

    def can_continue(self) -> bool:
        """Require a compatible selection and a completed scan."""
        return bool(self.state.get("selected_recordings")) and not self.overlay.isVisible()
