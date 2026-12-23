"""Figure actions and PNG export shared by the feature and ERP plots."""

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path

import medusa_style as ms
from matplotlib.figure import Figure
from medusa.widgets._toolbar import TOOLBAR_ICON_PX, pin_toolbar_width
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSizePolicy, QSpinBox,
    QToolBar, QToolButton, QVBoxLayout, QWidget)

from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus


def add_figure_header(layout: QVBoxLayout, on_export: Callable[[], None],
                      on_reset: Callable[[], None], *,
                      extra_actions: tuple[QAction, ...] = ()) -> tuple[QToolButton, SelectionStatus]:
    """Add Timeplot's toolbar actions and any plot-specific actions to a figure panel.

    Parameters
    ----------
    extra_actions : tuple of QAction, optional
        Actions to display after the shared export and reset controls.

    Returns
    -------
    tuple
        Export button for controlling availability and the export feedback label.

    MEDUSA Analyzer Dependencies:
    - medusa_analyzer.frontend.widgets.selection_status.SelectionStatus reports export results.
    """
    header = QHBoxLayout()
    title = QLabel("Figure")
    title.setObjectName("panelTitle")
    # Kernel's add_main_toolbar requires a QMainWindow. These figures live in frames.
    bar = QToolBar("Actions")
    bar.setMovable(False)
    bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    bar.setIconSize(QSize(TOOLBAR_ICON_PX, TOOLBAR_ICON_PX))
    export = bar.addAction(ms.qt.icon("download"), "Export…", on_export)
    bar.addAction(ms.qt.icon("refresh"), "Reset view", on_reset)
    bar.addActions(extra_actions)
    pin_toolbar_width(bar)

    # Keep export feedback in the header so saving does not resize the canvas.
    status = SelectionStatus()
    status.setWordWrap(False)
    status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
    header.addWidget(title)
    header.addStretch()
    header.addWidget(status, 1)
    header.addWidget(bar)
    layout.addLayout(header)
    return bar.widgetForAction(export), status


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
