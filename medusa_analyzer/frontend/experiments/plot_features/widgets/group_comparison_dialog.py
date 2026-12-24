"""Show assumption diagnostics before running and downloading a feature comparison.

Relevant Classes and Functions:
- GroupComparisonDialog: Collects test and covariate choices and displays the report.
- _normality_text: Formats normality tests for display before method selection.

Component Hierarchy:
- group_comparison_dialog
  - GroupComparisonDialog: __init__, _build_settings, _build_covariate_panel,
    _start_task, _show_error, _set_covariate_panel_visible, _load_participants,
    _browse_participants, _show_participants, _prepare_preview, _show_preview,
    _update_run_button, _run_analysis, _show_report, _download_report.

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.group_comparison: Prepares diagnostics and runs the selected analysis.
- medusa_analyzer.backend.experiments.participant_covariates: Validates the participant table and types covariates.
- medusa_analyzer.frontend.widgets.plots.base_plot.PreparedPlotData: Carries the observations drawn in the violin plot.
- medusa_analyzer.frontend.widgets.selection_status.SelectionStatus: Displays task feedback and errors.
- medusa_analyzer.frontend.worker: Runs analysis tasks outside the GUI thread.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout,
    QHeaderView, QLabel, QPlainTextEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from medusa_analyzer.backend.experiments.group_comparison import (
    StatisticsPreview, StatisticsReport, analyze_plot_statistics, prepare_plot_statistics,
)
from medusa_analyzer.backend.experiments.participant_covariates import (
    Covariate, ParticipantTable, ParticipantsFileRequiredError, read_participants_tsv,
)
from medusa_analyzer.frontend.widgets.plots.base_plot import PreparedPlotData
from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus
from medusa_analyzer.frontend.worker import TaskRunner, Worker


def _run_task(function: Callable[..., object], *args: Any, progress_callback: Callable,
              log_callback: Callable, **kwargs: Any) -> object:
    """Adapt a comparison operation to Worker and preserve a request for a file picker."""
    del progress_callback, log_callback
    try:
        return function(*args, **kwargs)
    except ParticipantsFileRequiredError as missing:
        return missing


def _normality_text(preview: StatisticsPreview) -> str:
    """Format the Shapiro–Wilk results on the actual analysis sample."""
    lines = []
    for diagnostic in preview.diagnostics:
        if diagnostic.name != "Shapiro–Wilk":
            continue
        sample_size = f" (n = {diagnostic.sample_sizes[0]})" if diagnostic.sample_sizes else ""
        result = diagnostic.note if diagnostic.p_value is None else (
            f"W = {diagnostic.statistic:.6g}, p = {diagnostic.p_value:.6g}")
        lines.append(f"{diagnostic.target}{sample_size}\n{result}")
    return "\n\n".join(lines)


class GroupComparisonDialog(QDialog):
    """Show diagnostics before enabling test selection and report download."""

    report_ready = Signal(object)

    def __init__(self, parent: QWidget, data: PreparedPlotData, *, derivatives_path: str | None):
        """Open on the prepared plot snapshot and start its initial diagnostics."""
        super().__init__(parent)
        self.setWindowTitle("Report stats")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(690, 540)
        self._data = data
        self._derivatives_path = derivatives_path
        self._participants_path: Path | None = None
        self._preview: StatisticsPreview | None = None
        self._runner = TaskRunner()

        layout = QVBoxLayout(self)
        self._settings = self._build_settings()
        layout.addWidget(self._settings, 1)
        self.report_view = QPlainTextEdit(readOnly=True)
        self.report_view.setAccessibleName("Statistics report")
        self.report_view.hide()
        layout.addWidget(self.report_view, 1)
        self._status = SelectionStatus()
        layout.addWidget(self._status)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        self.run_button = buttons.addButton("Run analysis", QDialogButtonBox.ButtonRole.ActionRole)
        self.run_button.setProperty("accent", True)
        self.run_button.clicked.connect(self._run_analysis)
        self.download_button = buttons.addButton("Download Markdown…", QDialogButtonBox.ButtonRole.ActionRole)
        self.download_button.clicked.connect(self._download_report)
        self.download_button.hide()
        layout.addWidget(buttons)
        self._prepare_preview()

    def _build_settings(self) -> QWidget:
        """Build the diagnostic preview and analysis controls."""
        settings = QWidget()
        layout = QVBoxLayout(settings)
        layout.setContentsMargins(0, 0, 0, 0)
        heading = QLabel("Shapiro–Wilk normality test")
        heading.setObjectName("panelTitle")
        layout.addWidget(heading)
        self.normality_view = QPlainTextEdit(readOnly=True)
        self.normality_view.setAccessibleName(heading.text())
        layout.addWidget(self.normality_view, 1)

        self.adjust_covariates = QCheckBox("Adjust for covariates")
        if self._data.analysis_mode == "within" and len(self._data.groups) != 2:
            self.adjust_covariates.setEnabled(False)
            self.adjust_covariates.setToolTip("Covariate adjustment requires exactly two repeated conditions.")
        layout.addWidget(self.adjust_covariates)
        self._covariate_panel = self._build_covariate_panel()
        layout.addWidget(self._covariate_panel)
        self._covariate_panel.hide()
        self.adjust_covariates.toggled.connect(self._set_covariate_panel_visible)

        method_layout = QFormLayout()
        self.method = QComboBox()
        self.method.setPlaceholderText("Choose a method")
        self.method.currentIndexChanged.connect(self._update_run_button)
        method_layout.addRow("Comparison method", self.method)
        layout.addLayout(method_layout)
        return settings

    def _build_covariate_panel(self) -> QWidget:
        """Build the file chooser and explicitly typed column controls."""
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        path_row = QHBoxLayout()
        self._participant_label = QLabel("Participants table")
        self._participant_label.setWordWrap(True)
        path_row.addWidget(self._participant_label, 1)
        self.browse_button = QPushButton("Choose TSV…")
        self.browse_button.clicked.connect(lambda: self._browse_participants())
        path_row.addWidget(self.browse_button)
        layout.addLayout(path_row)

        self.covariates_table = QTableWidget(0, 2)
        self.covariates_table.setHorizontalHeaderLabels(["Column", "Use as"])
        self.covariates_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.covariates_table.verticalHeader().hide()
        self.covariates_table.setMinimumHeight(140)
        layout.addWidget(self.covariates_table)
        return panel

    def _start_task(self, message: str, function: Callable[..., object],
                    result_handler: Callable[..., None], *args: Any, **kwargs: Any) -> None:
        """Disable settings while the task runs and route the result to a GUI slot."""
        self._settings.setEnabled(False)
        self.run_button.setEnabled(False)
        self._status.set_status("info", message)
        worker = Worker(_run_task, function, *args, **kwargs)
        worker.signals.result.connect(result_handler)
        worker.signals.error.connect(self._show_error)
        self._runner.start(worker)

    @Slot(str)
    def _show_error(self, message: str) -> None:
        """Present the actionable error text and allow the user to revise settings."""
        self._settings.setEnabled(True)
        self._status.set_status("error", message.split("\nTraceback", 1)[0])
        self._update_run_button()

    @Slot(bool)
    def _set_covariate_panel_visible(self, enabled: bool) -> None:
        """Find the participants table on first use and refresh diagnostics after toggling adjustment."""
        self._covariate_panel.setVisible(enabled)
        if enabled and self._participants_path is None:
            self._load_participants()
        else:
            self._prepare_preview()

    def _load_participants(self, path: str | None = None) -> None:
        """Validate the default or explicitly selected participant table."""
        self._preview = None
        self.method.clear()
        self.method.setEnabled(False)
        self.normality_view.clear()
        self._participants_path = None
        self._participant_label.setText("Participants table")
        self.covariates_table.setRowCount(0)
        self._start_task("Reading participants table…", read_participants_tsv, self._show_participants,
                         self._derivatives_path, participants_path=path)

    def _browse_participants(self, start: str = "") -> None:
        """Pick an explicit TSV using the same validation as the default table."""
        initial = start or str(self._participants_path or self._derivatives_path or "")
        path, _ = QFileDialog.getOpenFileName(self, "Select participants table", initial, "TSV files (*.tsv)")
        if path and self.isVisible():
            self._load_participants(path)

    @Slot(object)
    def _show_participants(self, result: ParticipantTable | ParticipantsFileRequiredError) -> None:
        """Populate the table columns or open the picker when the default is missing."""
        self._settings.setEnabled(True)
        if isinstance(result, ParticipantsFileRequiredError):
            self._status.set_status("info", str(result))
            if self.isVisible():
                self._browse_participants(str(result.expected_path.parent) if result.expected_path else "")
            return

        self._participants_path = result.path
        self._participant_label.setText(str(result.path))
        columns = [column for column in result.columns if column != "participant_id"]
        self.covariates_table.setRowCount(len(columns))
        for row, name in enumerate(columns):
            item = QTableWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.covariates_table.setItem(row, 0, item)
            kind = QComboBox()
            kind.setAccessibleName(f"Type for {name}")
            kind.addItem("Do not adjust")
            kind.addItem("Numeric", "numeric")
            kind.addItem("Categorical", "categorical")
            kind.currentIndexChanged.connect(self._prepare_preview)
            self.covariates_table.setCellWidget(row, 1, kind)
        self._prepare_preview()

    @Slot()
    def _prepare_preview(self) -> None:
        """Build diagnostics for the current covariates before accepting a method."""
        self._preview = None
        self.method.clear()
        self.method.setEnabled(False)
        self.normality_view.clear()
        covariates = []
        if self.adjust_covariates.isChecked():
            for row in range(self.covariates_table.rowCount()):
                kind = self.covariates_table.cellWidget(row, 1).currentData()
                if kind:
                    covariates.append(Covariate(self.covariates_table.item(row, 0).text(), kind))
            if not covariates:
                message = ("Set the type of each covariate you want to include." if self.covariates_table.rowCount()
                           else "Choose a TSV with covariate columns.")
                self._status.set_status("info", message)
                self._update_run_button()
                return
        expected = {group.group_id: group.expected_subject_ids for group in self._data.groups}
        self._start_task("Calculating Shapiro–Wilk…", prepare_plot_statistics, self._show_preview, self._data,
                         expected_subjects=expected, covariates=covariates, participants_path=self._participants_path)

    @Slot(object)
    def _show_preview(self, preview: StatisticsPreview) -> None:
        """Display normality before enabling the available method choices."""
        self._preview = preview
        self.normality_view.setPlainText(_normality_text(preview))
        for method in preview.available_methods:
            label = "Adjusted means" if preview.participants_path else method.capitalize()
            self.method.addItem(label, method)
        self.method.setCurrentIndex(-1)
        self.method.setEnabled(True)
        self._settings.setEnabled(True)
        self._status.clear()
        self._update_run_button()

    @Slot()
    def _update_run_button(self) -> None:
        """Require both a prepared sample and an explicit method selection."""
        self.run_button.setEnabled(self._settings.isEnabled() and self._preview is not None
                                   and self.method.currentData() is not None)

    @Slot()
    def _run_analysis(self) -> None:
        """Apply the selected method to the same sample shown in the diagnostic preview."""
        if self.run_button.isEnabled():
            self._start_task("Running analysis…", analyze_plot_statistics, self._show_report,
                             self._preview, self.method.currentData())

    @Slot(object)
    def _show_report(self, report: StatisticsReport) -> None:
        """Show the selectable report and emit its structured result to the plot."""
        self._settings.hide()
        self.run_button.hide()
        self.report_view.setPlainText(report.text)
        self.report_view.show()
        self.download_button.show()
        self._status.clear()
        self.report_ready.emit(report)

    @Slot()
    def _download_report(self) -> None:
        """Save the displayed report as UTF-8 Markdown at the chosen path."""
        dialog = QFileDialog(self, "Download statistics report")
        dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
        dialog.setNameFilter("Markdown (*.md)")
        dialog.setDefaultSuffix("md")
        dialog.selectFile("statistics-report.md")
        if dialog.exec() == QDialog.DialogCode.Accepted:
            path = Path(dialog.selectedFiles()[0])
            try:
                path.write_text(self.report_view.toPlainText() + "\n", encoding="utf-8", newline="\n")
            except OSError as error:
                self._status.set_status("error", str(error))
            else:
                self._status.set_status("ready", f"Saved {path.name}")
        dialog.deleteLater()
