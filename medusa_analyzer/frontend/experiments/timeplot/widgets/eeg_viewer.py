"""Embed the Kernel timeline with channel and band controls for continuous EEG.

Relevant Classes and Functions:
- EEGViewer adds recording-specific selections to the Kernel control panel.

Component Hierarchy:
eeg_viewer
    EEGViewer
        __init__, _configure_navigation, _after_add, _sync_time_window,
        _shift_window, _build_panel, _visualization_controls, _build_band_group, _build_channels_group,
        _layout_margins, _tighten_layout, _figure_edited, _on_legend_visible, _change_band,
        _enable_bands, _band_failed, _show_band, _on_channels_visible,
        _draw_selection, _toggle_event_category,
        _rebuild_series_visibility, _rebuild_visibility, _scrubber_events

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.timeplot provides samples and band filtering.
- medusa_analyzer.frontend.experiments.timeplot.widgets.figure_options embeds
  Matplotlib layout, axes and curve controls.
- medusa_analyzer.frontend.widgets.plot_workflow.channel_selection builds and selects the channel grid.
- medusa_analyzer.frontend.widgets.loading_overlay covers the viewer during filtering.
- medusa_analyzer.frontend.widgets.selection_status reports missing data and errors.
- medusa_analyzer.frontend.worker runs filters outside the GUI thread.
"""

from __future__ import annotations

import medusa_style as ms
import numpy as np
from matplotlib.axes import Axes
from matplotlib.lines import Line2D
from medusa.widgets.time_viewer import TimeLineViewerWindow
from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QFrame, QGroupBox, QHBoxLayout,
    QPushButton, QScrollArea, QTabWidget, QVBoxLayout, QWidget,
)

from medusa_analyzer.backend.experiments.timeplot import TimeplotData, prepare_band
from medusa_analyzer.frontend.widgets.loading_overlay import LoadingOverlay
from medusa_analyzer.frontend.widgets.plot_workflow.channel_selection import build_channel_table, select_channels
from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus
from medusa_analyzer.frontend.worker import TaskRunner, Worker
from .figure_options import AxisOptions, CurveOptions, SubplotOptions


class EEGViewer(TimeLineViewerWindow):
    """Keep the Kernel's navigation, event controls, overview and export in one tab."""

    def __init__(self, data: TimeplotData, preprocessing: dict, *, channels_visible: int):
        """Display broadband first and keep one active band per recording.

        Parameters
        ----------
        data : TimeplotData
            Preprocessed signal, timestamps in seconds and optional event table.
        preprocessing : dict
            Saved band definitions and filter parameters.
        channels_visible : int
            Initial maximum number of traces per page.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.worker.TaskRunner schedules band filtering.
        - medusa_analyzer.frontend.widgets.loading_overlay.LoadingOverlay indicates progress.
        """
        self.data = data
        self.preprocessing = preprocessing
        self.active_band = 0
        self.samples = data.signal
        self.page_size = channels_visible
        self.hidden_events: set[str] = set()
        super().__init__(cha_labels=data.channels, channels_visible=channels_visible)
        self.setWindowFlags(Qt.WindowType.Widget)
        self._configure_navigation()
        self.statusBar().hide()
        self._canvas.mpl_connect("resize_event", lambda event: self._tighten_layout())
        self.runner = TaskRunner()
        self.overlay = LoadingOverlay(self)
        self.redraw = QTimer(self)
        self.redraw.setSingleShot(True)
        self.redraw.setInterval(100)
        self.redraw.timeout.connect(self._draw_selection)
        self.channel_table.itemSelectionChanged.connect(self.redraw.start)
        self.band_combo.currentIndexChanged.connect(self._change_band)
        self._draw_selection()

    def _configure_navigation(self) -> None:
        """Replace history actions with time steps and keep the Kernel export and reset."""
        for key in ("home", "configure_subplots", "edit_parameters", "save_figure"):
            self._nav.removeAction(self._nav._actions[key])
        # Matplotlib updates the original actions' enabled state on every history change.
        self.time_actions = {}
        for key, direction in (("back", -1), ("forward", 1)):
            history = self._nav._actions[key]
            action = QAction(history.icon(), history.text(), self._nav)
            action.setToolTip(f"Move {key} by the time step")
            action.triggered.connect(lambda checked=False, step=direction: self._shift_window(step))
            self._nav.insertAction(history, action)
            self._nav.removeAction(history)
            self.time_actions[direction] = action

    def _after_add(self) -> None:
        """Bind the inline controls to the artists created by Kernel for this view.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.experiments.timeplot.widgets.figure_options
          restores axis labels and channel styles after the figure is rebuilt.
        """
        super()._after_add()
        self.axis_options.setEnabled(True)
        self.axis_options.restore()
        lines = dict(zip(self._engine_labels(), self._engine.artists["lines"]))
        for index, artist in enumerate(self._engine.artists.get("events", [])):
            if isinstance(artist, Line2D):
                lines[f"Event {index + 1} · {artist.get_xdata()[0]:g} s"] = artist
        self.curve_options.bind(lines)
        self._ax.callbacks.connect("xlim_changed", self._sync_time_window)
        self._ax.callbacks.connect("ylim_changed", self.axis_options.sync_limits)
        self._sync_time_window(self._ax)
        self._figure_edited()

    def _sync_time_window(self, axes: Axes) -> None:
        """Keep toolbar zoom, time buttons and the overview on the same interval."""
        lo, hi = map(float, axes.get_xlim())
        start, stop = self.axis_options.extent
        extent_changed = self._t_extent != (start, stop)
        if extent_changed:
            # Use the same navigable sample range for Kernel's reset, step and overview.
            self._t_extent = (start, stop)
            self._refresh_scrubber()
        if extent_changed or (lo, hi) != tuple(self._vis_window):
            # Pan and zoom change Matplotlib limits directly, outside the Kernel controls.
            lo, hi = self._make_window_feasible(lo, hi, hi - lo)
            axes.set_xlim(lo, hi, emit=False)
            self._vis_window = [lo, hi]
            self._scrubber.set_window(lo, hi)
            self._update_status()
        self.time_actions[-1].setEnabled(lo > start)
        self.time_actions[1].setEnabled(hi < stop)
        self._window = hi - lo
        self._sync_spin(self._window_spin, self._window)
        self.axis_options.sync_limits(axes)

    def _shift_window(self, direction: int) -> None:
        """Step by the Kernel time increment without undoing a vertical zoom."""
        if self._vis_window is None:
            return
        # Kernel's full viewport refresh also fits all channels. Its scrubber
        # applies just the time change, preserving custom amplitude limits.
        lo, hi = self._vis_window
        offset = direction * self._step
        window = self._make_window_feasible(lo + offset, hi + offset, hi - lo)
        self._on_scrubber_window(*window)
        self._scrubber.set_window(*window)

    def _build_panel(self) -> QTabWidget:
        """Group Kernel controls into scrollable pages like Plot Features.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.widgets.selection_status.SelectionStatus
          shows missing events and failed band changes.
        """
        tabs = QTabWidget()
        tabs.setProperty("role", "plot-control-tabs")
        tabs.setMinimumWidth(340)
        self.notice = SelectionStatus()
        # Move the Kernel's live event list out of the combined legend group.
        legend = self._build_legend_group()
        legend.setTitle("Legend")
        general = [self._build_band_group(), self.notice, self._build_channels_group(), self._vis_container]
        if self.data.events is None:
            general.append(SelectionStatus("No events found in the source dataset.", "warning"))
        view = [legend, *self._visualization_controls()]
        for title, controls in (("General options", general), ("Visualization", view)):
            panel = QWidget()
            layout = QVBoxLayout(panel)
            layout.setContentsMargins(14, 14, 14, 14)
            layout.setSpacing(12)
            for control in controls:
                layout.addWidget(control)
            layout.addStretch()
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setWidget(panel)
            tabs.addTab(scroll, title)
        return tabs

    def _visualization_controls(self) -> list[QWidget]:
        """Show one set of visualization controls at a time in the existing tab.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.experiments.timeplot.widgets.figure_options
          supplies SubplotOptions, AxisOptions and CurveOptions.
        """
        self.subplot_options = SubplotOptions(self._canvas.fig)
        self.axis_options = AxisOptions(self._ax, self.data.times)
        self.curve_options = CurveOptions()
        self.axis_options.applied.connect(self._figure_edited)
        self.curve_options.applied.connect(self._figure_edited)
        self.options_combo = QComboBox()
        sections = {
            "Amplitude and time": [*self._build_view_controls(), self._build_time_group()],
            "Subplots": [self.subplot_options],
            "Axes": [self.axis_options],
            "Curves": [self.curve_options],
        }
        self._amp_group.setObjectName("timeplotAmplitude")
        self.options_combo.addItems(list(sections))
        controls = [self.options_combo]
        for index, widgets in enumerate(sections.values()):
            for widget in widgets:
                if index:
                    widget.hide()
                self.options_combo.currentIndexChanged.connect(
                    lambda active, control=widget, target=index: control.setVisible(active == target))
                controls.append(widget)
        return controls

    def _build_band_group(self) -> QGroupBox:
        """List the broadband signal and the available preprocessing bands."""
        group = QGroupBox("Band")
        layout = QVBoxLayout(group)
        self.band_combo = QComboBox()
        self.band_combo.addItem("Broadband")
        for band in self.preprocessing.get("selected_frequency_bands", []):
            if band["id"].lower() != "broadband":
                name = band.get("title") or band["id"]
                self.band_combo.addItem(f"{name} ({band['low_cut']:g}–{band['high_cut']:g} Hz)", band)
        self.band_combo.setEnabled(self.band_combo.count() > 1)
        layout.addWidget(self.band_combo)
        return group

    def _build_channels_group(self) -> QGroupBox:
        """Place channel selection above Kernel's visibility, paging and order controls.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.widgets.plot_workflow.channel_selection
          supplies the Plot Features grid and batch selection.
        """
        group = super()._build_channels_group()
        layout = group.layout()
        header = QHBoxLayout()
        all_channels = QPushButton("All")
        all_channels.setProperty("variant", "secondary")
        header.addWidget(all_channels)
        clear = QPushButton("Clear")
        clear.setProperty("variant", "ghost")
        header.addWidget(clear)
        layout.insertLayout(0, header)
        self.channel_table = build_channel_table(self.data.channels)
        self.channel_table.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.channel_table.resizeRowsToContents()
        height = self.channel_table.verticalHeader().length() + 2 * self.channel_table.frameWidth()
        self.channel_table.setFixedHeight(min(height, 150))
        indices = list(range(len(self.data.channels)))
        all_channels.clicked.connect(lambda: select_channels(self.channel_table, indices))
        clear.clicked.connect(self.channel_table.clearSelection)
        select_channels(self.channel_table, indices)
        layout.insertWidget(1, self.channel_table)
        return group

    def _layout_margins(self) -> dict[str, float]:
        """Reserve room for the time axis and amplitude scale at small tab sizes."""
        width, height = self._canvas.get_width_height()
        margins = super()._layout_margins()
        margins["bottom"] = min(.4, 50 / max(height, 1))
        margins["right"] = 1 - min(.3, 95 / max(width, 1))
        margins["left"] = min(.25, (75 if self._ax.get_ylabel() else 55) / max(width, 1))
        if self._ax.get_title():
            margins["top"] = 1 - min(.3, 32 / max(height, 1))
        return margins

    def _tighten_layout(self) -> None:
        """Keep custom subplot margins until reset, otherwise adapt them to the tab."""
        if not self.subplot_options.manual:
            super()._tighten_layout()
            self.subplot_options.update_from_current_subplotpars()

    def _figure_edited(self) -> None:
        """Refresh margins, the amplitude reference and legend for the edited axes."""
        # A constant-height bar cannot represent amplitude on a nonlinear y-axis.
        linear = self._ax.get_yscale() == "linear"
        if self._engine.scale_bar != linear:
            self._engine.scale_bar = linear
            if linear:
                self._engine.set_gain(self._gain)
            else:
                self._engine.artists["scale_bar"].set_visible(False)
        self._tighten_layout()
        self._on_legend_visible(self._legend_check.isChecked())

    def _on_legend_visible(self, checked: bool) -> None:
        """Respect Show legend when regenerating labels from edited Matplotlib lines."""
        super()._on_legend_visible(checked)
        if checked and self._engine is not None and self.axis_options.auto_legend.isChecked():
            handles, labels = self._ax.get_legend_handles_labels()
            if handles:
                self._ax.legend(handles, labels)

    def _change_band(self, index: int) -> None:
        """Compute only the requested band from the original continuous samples.

        MEDUSA Analyzer Dependencies:
        - medusa_analyzer.frontend.worker.Worker runs
          medusa_analyzer.backend.experiments.timeplot.prepare_band asynchronously.
        """
        self.notice.clear()
        if index == 0:
            self._show_band(self.data.signal)
            return
        self.band_combo.setEnabled(False)
        self.overlay.start("Filtering EEG…")
        worker = Worker(prepare_band, self.data, self.band_combo.currentData(), self.preprocessing)
        worker.signals.result.connect(self._show_band)
        worker.signals.error.connect(self._band_failed)
        worker.signals.finished.connect(self.overlay.hide)
        worker.signals.finished.connect(self._enable_bands)
        self.runner.start(worker)

    def _enable_bands(self) -> None:
        """Allow another selection after the active filter job finishes."""
        self.band_combo.setEnabled(True)

    def _band_failed(self, error: str) -> None:
        """Keep the last valid band and explain why filtering failed."""
        with QSignalBlocker(self.band_combo):
            self.band_combo.setCurrentIndex(self.active_band)
        message = error.partition("\n")[0]
        self.notice.set_status("error", f"Could not filter this band. {message}")

    def _show_band(self, samples: np.ndarray) -> None:
        """Replace the current band without retaining previous filtered arrays."""
        self.samples = samples
        self.active_band = self.band_combo.currentIndex()
        self._draw_selection()

    def _on_channels_visible(self, value: int) -> None:
        """Retain the requested page size even when fewer channels are selected."""
        self.page_size = value
        super()._on_channels_visible(value)

    def _draw_selection(self) -> None:
        """Replace the Kernel series in recording order while preserving time and gain."""
        self.redraw.stop()
        indices = sorted(item.data(Qt.ItemDataRole.UserRole) for item in self.channel_table.selectedItems())
        if not indices:
            self.clear()
            self.axis_options.setEnabled(False)
            self.curve_options.bind({})
            for action in self.time_actions.values():
                action.setEnabled(False)
            self.notice.set_status("idle", "Select at least one channel.")
            return
        self.notice.clear()
        window, gain = self._vis_window, self._snapshot_scale()
        page = self._vis_ch if self._n_cha == len(indices) else None
        self._channels_visible = self.page_size
        # Kernel overlays share one channel layout. Replace it for a new subset.
        self.clear()
        self._cha_labels = [self.data.channels[i] for i in indices]
        samples = self.samples if len(indices) == len(self.data.channels) else self.samples[:, indices]
        self.add_timeline(samples, times=self.data.times, label=self.band_combo.itemText(self.active_band),
                          events=self.data.events, event_hue="category")
        if page is not None:
            self._vis_ch = page
            if self.axis_options.custom_ylim is None:
                self._apply_channel_ylim()
        self._restore_scale(gain)
        if window is not None:
            self._on_scrubber_window(*window)
            self._scrubber.set_window(*window)

    def _toggle_event_category(self, cat: str, on: bool) -> None:
        """Remember the Kernel event visibility choices across redraws."""
        if on:
            self.hidden_events.discard(cat)
        else:
            self.hidden_events.add(cat)
        super()._toggle_event_category(cat, on)
        self._refresh_scrubber()
        self._scrubber.set_window(*self._vis_window)

    def _rebuild_series_visibility(self, layout: QVBoxLayout) -> None:
        """Omit the series toggle because Timeplot displays a single selected band."""

    def _rebuild_visibility(self) -> None:
        """Apply the tab's event choices before Kernel rebuilds its checkboxes."""
        if self._engine is not None:
            # Matplotlib may create tick labels after the scoped Kernel style exits.
            ink = ms.current_theme().plot_fg
            self._ax.xaxis.label.set_color(ink)
            self._ax.tick_params(axis="x", colors=ink)
            for category in self.hidden_events:
                super()._toggle_event_category(category, False)
            if not self._legend_check.isChecked():
                self._on_legend_visible(False)
        super()._rebuild_visibility()

    def _scrubber_events(self) -> tuple:
        """Mirror the active event categories in the recording overview."""
        events, colors = super()._scrubber_events()
        if events is not None and self.hidden_events:
            events = events.loc[~events["category"].isin(self.hidden_events)]
        return events, colors
