"""Open one lazy, independent Kernel viewer per selected recording.

Relevant Classes and Functions:
- VIEWERS maps available signal types to embedded viewer classes.
- _RecordingTab loads its recording once, when first activated.
- TimeplotVisualizationWidget synchronizes the tabs with the selection step.

Component Hierarchy:
visualization
    _RecordingTab
        __init__, activate, _loaded, _failed
    TimeplotVisualizationWidget
        __init__, on_step_activated, _activate_tab

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.timeplot loads continuous recordings.
- medusa_analyzer.frontend.experiments.timeplot.widgets.eeg_viewer supplies the EEG viewer.
- medusa_analyzer.frontend.widgets.loading_overlay shows the current load operation.
- medusa_analyzer.frontend.widgets.selection_status displays per-recording errors.
- medusa_analyzer.frontend.worker schedules file I/O outside the GUI thread.
"""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QTabWidget, QVBoxLayout, QWidget

from medusa_analyzer.backend.experiments.timeplot import TimeplotData, TimeplotRecording, load_timeplot
from medusa_analyzer.frontend.widgets.loading_overlay import LoadingOverlay
from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus
from medusa_analyzer.frontend.worker import TaskRunner, Worker
from .eeg_viewer import EEGViewer


VIEWERS = {"eeg": EEGViewer}


class _RecordingTab(QWidget):
    """Keep heavy sample arrays out of workflow state and inactive, unopened tabs."""

    def __init__(self, recording: TimeplotRecording, preprocessing: dict, settings: dict):
        """Prepare an empty tab for the selected recording.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.worker.TaskRunner owns the loading task.
        - medusa_analyzer.frontend.widgets.loading_overlay.LoadingOverlay and
          medusa_analyzer.frontend.widgets.selection_status.SelectionStatus
          report progress and errors for this recording.
        """
        super().__init__()
        self.recording = recording
        self.preprocessing = preprocessing
        self.settings = settings
        self.runner = TaskRunner()
        self.viewer = None
        self.status = SelectionStatus()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.status)
        self.overlay = LoadingOverlay(self)

    def activate(self) -> None:
        """Load the samples once when the tab first becomes current.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.worker.Worker calls
          medusa_analyzer.backend.experiments.timeplot.load_timeplot.
        """
        if self.viewer is not None or not self.overlay.isHidden():
            return
        self.status.clear()
        self.overlay.start("Loading recording…")
        worker = Worker(load_timeplot, self.recording)
        worker.signals.result.connect(self._loaded)
        worker.signals.error.connect(self._failed)
        worker.signals.finished.connect(self.overlay.hide)
        self.runner.start(worker)

    def _loaded(self, data: TimeplotData) -> None:
        """Create the registered viewer on the GUI thread."""
        try:
            self.viewer = VIEWERS[self.recording.datatype](data, self.preprocessing, **self.settings)
        except (ValueError, KeyError, TypeError, RuntimeError) as exc:
            self._failed(str(exc))
            return
        self.layout().addWidget(self.viewer, 1)

    def _failed(self, error: str) -> None:
        """Keep failures local to the recording that could not be plotted."""
        message = error.partition("\n")[0]
        self.status.set_status("error", f"Could not display {self.recording.path.name}. {message}")


class TimeplotVisualizationWidget(QTabWidget):
    """Display compatible recordings with independent navigation and controls."""

    def __init__(self, experiment_info: dict, defaults: dict, state: dict):
        """Use the workflow's shared selection when entering this step."""
        super().__init__()
        self.state = state
        self.settings = defaults["visualization"]
        self.setUsesScrollButtons(True)
        self.currentChanged.connect(self._activate_tab)

    def on_step_activated(self) -> None:
        """Retain open views for unchanged selections and release removed tabs.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.experiments.timeplot.widgets.visualization._RecordingTab
          owns the viewer and samples for each compatible recording.
        """
        selected = [rec for rec in self.state.get("selected_recordings", []) if rec.datatype in VIEWERS]
        current = self.currentWidget()
        with QSignalBlocker(self):
            # Identity distinguishes a fresh scan of the same files after a pipeline rerun.
            previous = {id(self.widget(i).recording): self.widget(i) for i in range(self.count())}
            self.clear()
            for recording in selected:
                tab = previous.pop(id(recording), None)
                if tab is None:
                    tab = _RecordingTab(recording, self.state["preprocessing"], self.settings)
                index = self.addTab(tab, recording.path.stem)
                self.setTabToolTip(index, recording.relative_path.as_posix())
            for tab in previous.values():
                tab.deleteLater()
            if current is not None and self.indexOf(current) >= 0:
                self.setCurrentWidget(current)
        self._activate_tab(self.currentIndex())

    def _activate_tab(self, index: int) -> None:
        """Read only the recording the user is about to inspect."""
        if index >= 0:
            self.widget(index).activate()
