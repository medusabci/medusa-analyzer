"""PNG export shared by the feature and ERP plots."""

from copy import deepcopy
from pathlib import Path

from matplotlib.figure import Figure
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QSpinBox, QVBoxLayout, QWidget)

from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus


def add_figure_header(layout: QVBoxLayout) -> tuple[QPushButton, SelectionStatus]:
    header = QHBoxLayout()
    title = QLabel("Figure")
    title.setObjectName("panelTitle")
    button = QPushButton("Export")
    button.setProperty("accent", True)
    button.setProperty("role", "plot-export-button")

    # Keep export feedback in the header so saving does not resize the canvas.
    status = SelectionStatus()
    status.setWordWrap(False)
    status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
    header.addWidget(title)
    header.addStretch()
    header.addWidget(status, 1)
    header.addWidget(button)
    layout.addLayout(header)
    return button, status


def _dimension_input(inches: float) -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setDecimals(2)
    spin.setRange(min(1.0, inches), max(40.0, inches))
    spin.setSingleStep(0.5)
    spin.setValue(inches)
    return spin


def export_plot(parent: QWidget, figure: Figure, filename: str, last_export: dict,
                status: SelectionStatus) -> None:
    dialog = QDialog(parent)
    dialog.setWindowTitle("Export plot")
    layout = QGridLayout(dialog)
    layout.setContentsMargins(18, 18, 18, 18)
    layout.setSpacing(10)

    # Matplotlib updates the size in inches when the user drags the splitter.
    width, height = figure.get_size_inches()
    width_spin = _dimension_input(width)
    height_spin = _dimension_input(height)
    dpi_spin = QSpinBox()
    dpi_spin.setRange(72, 1200)
    dpi_spin.setValue(last_export.get("dpi", 300))
    path_input = QLineEdit(last_export.get("path", ""))
    path_input.setPlaceholderText("Select export path")
    browse_button = QPushButton("Browse")
    browse_button.setProperty("variant", "secondary")
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)

    def browse_path() -> None:
        current_path = path_input.text().strip() or filename
        selected_path, _ = QFileDialog.getSaveFileName(dialog, "Export plot", current_path, "PNG image (*.png)")
        if selected_path:
            path_input.setText(selected_path)

    browse_button.clicked.connect(browse_path)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)

    for row, (label, control) in enumerate((
        ("Width (in)", width_spin), ("Height (in)", height_spin), ("DPI", dpi_spin), ("Path", path_input),
    )):
        layout.addWidget(QLabel(label), row, 0)
        layout.addWidget(control, row, 1)
    layout.addWidget(browse_button, 3, 2)
    layout.addWidget(buttons, 4, 0, 1, 3)

    try:
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        path = path_input.text().strip()
        if not path:
            status.setToolTip("")
            status.set_status("error", "Select an export path.")
            return

        # A manual size override must leave the live canvas and its layout intact.
        output = deepcopy(figure)
        output.set_size_inches(width_spin.value(), height_spin.value(), forward=False)
        if not output.get_constrained_layout():
            output.tight_layout()
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        output.savefig(path, dpi=dpi_spin.value())
        last_export.update(dpi=dpi_spin.value(), path=path)
        status.setToolTip(path)
        status.set_status("ready", f"Saved {Path(path).name}")
    except Exception as error:
        status.setToolTip(str(error))
        status.set_status("error", str(error))
    finally:
        dialog.deleteLater()
