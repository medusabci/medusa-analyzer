"""Inline Matplotlib controls for a single Timeplot recording.

The standard figure editor creates a dialog with one form per line. A continuous
EEG with many event markers needs only one editable line at a time.

Relevant Classes and Functions:
- SubplotOptions embeds the standard subplot tool in the visualization panel.
- AxisOptions validates axis limits and applies title, labels and scales.
- CurveOptions edits a selected channel or point marker using Matplotlib styles.

Component Hierarchy:
figure_options
    SubplotOptions
        __init__, _on_value_changed, _tight_layout, _reset
    AxisOptions
        __init__, sync_limits, _time_extent, _limits, _set_scales, apply, restore
    CurveOptions
        __init__, _choices, bind, _select, apply

MEDUSA Analyzer Dependencies:
- medusa_analyzer.frontend.widgets.selection_status.SelectionStatus displays input errors.
"""

from __future__ import annotations

from math import isfinite

import numpy as np
from matplotlib import colors
from matplotlib.axes import Axes
from matplotlib.backends.backend_qt import SubplotToolQt
from matplotlib.backends.qt_editor import figureoptions
from matplotlib.backends.qt_editor._formlayout import ColorButton, to_qcolor
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import (
    QBoxLayout, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QPushButton, QSizePolicy,
)

from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus


class SubplotOptions(SubplotToolQt):
    """Keep Matplotlib's margin constraints, spacing controls and layout actions."""

    def __init__(self, figure: Figure):
        """Stack the native controls vertically inside the narrow sidebar."""
        super().__init__(figure, None)
        self.setWindowFlags(Qt.WindowType.Widget)
        self.layout().setDirection(QBoxLayout.Direction.TopToBottom)
        self.layout().setContentsMargins(0, 0, 0, 0)
        for button in self.findChildren(QPushButton):
            if button.text() == "Close":
                button.hide()
            elif button.text() == "Export values":
                button.setText("Show layout values")

    def _on_value_changed(self) -> None:
        """Preserve manually adjusted margins across canvas resizes."""
        super()._on_value_changed()
        self.manual = True

    def _tight_layout(self) -> None:
        """Keep the fitted layout until the user resets the margins."""
        super()._tight_layout()
        self.manual = True

    def _reset(self) -> None:
        """Return to the viewer's responsive layout."""
        super()._reset()
        self.manual = False


class AxisOptions(QGroupBox):
    """Edit the current axes without replacing the Kernel's sample data."""

    applied = Signal()

    def __init__(self, axes: Axes, times: np.ndarray):
        """Create time and amplitude fields for the recording extent in seconds.

        Parameters
        ----------
        axes : Axes
            Timeline axes managed by the Kernel viewer.
        times : np.ndarray
            Strictly increasing sample times in seconds, shape (n_samples,).

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.widgets.selection_status.SelectionStatus
          reports invalid limits before the axes are changed.
        """
        super().__init__("Axes")
        self.axes = axes
        self.times = times
        self.extent = self._time_extent("linear")
        self.title_edit = QLineEdit()
        self.minimum, self.maximum, self.labels, self.scales = {}, {}, {}, {}
        form = QFormLayout(self)
        form.addRow("Title", self.title_edit)
        for name in ("x", "y"):
            form.addRow(QLabel(f"{name.upper()}-Axis"))
            self.minimum[name] = QLineEdit()
            self.maximum[name] = QLineEdit()
            self.labels[name] = QLineEdit()
            self.scales[name] = QComboBox()
            self.scales[name].addItems(["linear", "log", "symlog", "logit"])
            form.addRow("Min", self.minimum[name])
            form.addRow("Max", self.maximum[name])
            form.addRow("Label", self.labels[name])
            form.addRow("Scale", self.scales[name])
        self.auto_legend = QCheckBox("Regenerate automatic legend")
        self.status = SelectionStatus()
        apply = QPushButton("Apply axes")
        apply.clicked.connect(self.apply)
        form.addRow(self.auto_legend)
        form.addRow(self.status)
        form.addRow(apply)
        self._settings = None
        self._scales = {}
        self.custom_ylim = None

    def sync_limits(self, axes: Axes) -> None:
        """Display current bounds following navigation, zoom or channel paging."""
        ylim = axes.get_ylim()
        # A reset or page change supersedes the former manual amplitude range.
        if self.custom_ylim != ylim:
            self.custom_ylim = ylim if axes.get_yscale() in ("log", "logit") else None
        for name, limits in (("x", axes.get_xlim()), ("y", ylim)):
            for fields, value in zip((self.minimum, self.maximum), limits):
                text = str(float(value))
                if fields[name].text() != text:
                    fields[name].setText(text)

    def _time_extent(self, scale: str) -> tuple[float, float]:
        """Return the first and last sample that can be shown on this scale."""
        # Kernel draws traces without autoscaling. Matplotlib's data limits may
        # therefore describe only the event artists, even for long recordings.
        start = self.times.searchsorted(0, side="right") if scale in ("log", "logit") else 0
        end = self.times.searchsorted(1) if scale == "logit" else self.times.size
        if end - start < 2:
            raise ValueError(f"The {scale} scale needs at least two valid time samples.")
        return float(self.times[start]), float(self.times[end - 1])

    def _limits(self, name: str, extent: tuple[float, float] | None = None) -> tuple[float, float]:
        """Validate both bounds and the scale domain before applying either axis."""
        try:
            low, high = float(self.minimum[name].text()), float(self.maximum[name].text())
        except ValueError as exc:
            raise ValueError(f"{name.upper()} limits must be numbers.") from exc
        if not (isfinite(low) and isfinite(high) and low < high):
            raise ValueError(f"{name.upper()} limits must be finite with Min below Max.")
        scale = self.scales[name].currentText()
        if extent is not None:
            first, last = extent
            if not first <= low < high <= last:
                raise ValueError(f"Time must be between {first:g} and {last:g} s.")
        if scale == "log" and low <= 0:
            raise ValueError("Log limits must be positive.")
        if scale == "logit" and not 0 < low < high < 1:
            raise ValueError("Logit limits must be strictly between 0 and 1.")
        return low, high

    def _set_scales(self) -> None:
        """Restore the applied scales while keeping the fixed electrode tick labels."""
        if self.axes.get_xscale() != self._scales["x"]:
            # The Kernel amplitude bar is anchored at x=0, outside the logit domain.
            options = {"nonpositive": "clip"} if self._scales["x"] == "logit" else {}
            self.axes.set_xscale(self._scales["x"], **options)
        if self.axes.get_yscale() != self._scales["y"]:
            axis = self.axes.yaxis
            locator, formatter = axis.get_major_locator(), axis.get_major_formatter()
            self.axes.set_yscale(self._scales["y"])
            axis.set_major_locator(locator)
            axis.set_major_formatter(formatter)

    def apply(self) -> None:
        """Validate the whole form, update both axes and request a legend refresh."""
        scales = {name: combo.currentText() for name, combo in self.scales.items()}
        try:
            extent = self._time_extent(scales["x"])
            xlim, ylim = self._limits("x", extent), self._limits("y")
        except ValueError as exc:
            self.status.set_status("error", str(exc))
            return
        self.status.clear()
        self._settings = dict(title=self.title_edit.text(), xlabel=self.labels["x"].text(),
                              ylabel=self.labels["y"].text())
        self._scales = scales
        self.extent = extent
        # Editing just a title or a time range must leave automatic channel fitting on.
        keep_ylim = self.custom_ylim is not None or ylim != self.axes.get_ylim() or scales["y"] in ("log", "logit")
        self.axes.set(**self._settings)
        self._set_scales()
        self.axes.set_xlim(xlim)
        self.axes.set_ylim(ylim)
        self.custom_ylim = ylim if keep_ylim else None
        self.applied.emit()

    def restore(self) -> None:
        """Restore applied labels and scales on the new collection of channels."""
        if self._settings is not None:
            self.axes.set(**self._settings)
            self._set_scales()
            if self.custom_ylim is not None:
                self.axes.set_ylim(self.custom_ylim)
        self.title_edit.setText(self.axes.get_title())
        for name, axis in (("x", self.axes.xaxis), ("y", self.axes.yaxis)):
            self.labels[name].setText(axis.get_label_text())
            self.scales[name].setCurrentText(axis.get_scale())
        self.sync_limits(self.axes)
        self.status.clear()


class CurveOptions(QGroupBox):
    """Use one style form for the active channel or event line."""

    applied = Signal()

    def __init__(self):
        """Reuse the Matplotlib editor's styles, marker choices and RGBA picker."""
        super().__init__("Curves")
        self._lines = {}
        self._styles = {}
        self.selector = QComboBox()
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.currentIndexChanged.connect(self._select)
        self.label = QLineEdit()
        self.choices = {
            "linestyle": self._choices(figureoptions.LINESTYLES),
            "drawstyle": self._choices(figureoptions.DRAWSTYLES),
            "marker": self._choices(figureoptions.MARKERS),
        }
        self.sizes = {"linewidth": QDoubleSpinBox(), "markersize": QDoubleSpinBox()}
        for size in self.sizes.values():
            size.setMinimum(0)
            size.setMaximum(1e6)
            size.setSingleStep(.25)
        self.colors = {name: ColorButton() for name in ("color", "markerfacecolor", "markeredgecolor")}
        form = QFormLayout(self)
        form.addRow("Curve", self.selector)
        form.addRow("Label", self.label)
        form.addRow("Line style", self.choices["linestyle"])
        form.addRow("Draw style", self.choices["drawstyle"])
        form.addRow("Width", self.sizes["linewidth"])
        form.addRow("Color (RGBA)", self.colors["color"])
        form.addRow("Marker", self.choices["marker"])
        form.addRow("Size", self.sizes["markersize"])
        form.addRow("Face color (RGBA)", self.colors["markerfacecolor"])
        form.addRow("Edge color (RGBA)", self.colors["markeredgecolor"])
        apply = QPushButton("Apply curve")
        apply.clicked.connect(self.apply)
        form.addRow(apply)

    @staticmethod
    def _choices(options: dict) -> QComboBox:
        """Use descriptive names while retaining Matplotlib's original style keys."""
        combo = QComboBox()
        combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for key, title in options.items():
            if combo.findText(title) < 0:
                combo.addItem(title, key)
        return combo

    def bind(self, lines: dict[str, Line2D]) -> None:
        """Rebind names to new artists and restore edits by channel or event identity."""
        current = self.selector.currentText()
        self._lines = lines
        with QSignalBlocker(self.selector):
            self.selector.clear()
            self.selector.addItems(list(lines))
            self.selector.setCurrentText(current)
        for key, style in self._styles.items():
            if key in lines:
                lines[key].set(**style)
        self.setEnabled(bool(lines))
        if lines:
            self._select()

    def _select(self) -> None:
        """Read the selected line into the editor without modifying it."""
        line = self._lines[self.selector.currentText()]
        label = line.get_label()
        self.label.setText(self.selector.currentText() if label.startswith("_child") else label)
        for name, combo in self.choices.items():
            key = getattr(line, f"get_{name}")()
            combo.setCurrentIndex(combo.findData(key))
        for name, spin in self.sizes.items():
            spin.setValue(getattr(line, f"get_{name}")())
        for name, button in self.colors.items():
            color = getattr(line, f"get_{name}")()
            button.set_color(to_qcolor(colors.to_rgba(color, line.get_alpha())))

    def apply(self) -> None:
        """Apply and remember the selected line's label, stroke and marker settings."""
        key = self.selector.currentText()
        style = dict(label=self.label.text(), alpha=None)
        style.update({name: combo.currentData() for name, combo in self.choices.items()})
        style.update({name: spin.value() for name, spin in self.sizes.items()})
        style.update({name: button.get_color().getRgbF() for name, button in self.colors.items()})
        self._lines[key].set(**style)
        self._styles[key] = style
        self.applied.emit()
