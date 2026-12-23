from __future__ import annotations

from medusa_analyzer.graph_metrics import CONNECTIVITY_IDS, GLOBAL_METRICS, GRAPH_METRICS, graph_metric_id
from concurrent.futures import Future, ThreadPoolExecutor
from copy import copy, deepcopy
from dataclasses import dataclass
from threading import Event
from pathlib import Path
from typing import Any

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
    QWidget)

from medusa_analyzer.frontend.widgets.loading_overlay import LoadingOverlay
from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus
from medusa_analyzer.frontend.widgets.plot_style import PAPER, publication_style
from medusa_analyzer.frontend.widgets.plot_workflow.channel_selection import select_channels
from medusa_analyzer.frontend.widgets.plots.base_plot import _prepare_grouped_plot_data
from medusa_analyzer.frontend.widgets.plots import (BasePlot, ConnectivityPlot, GraphComparisonPlot,
    PlotDataIndex, PSDPlot, ScatterPlot, ViolinPlot)


_FULL_NETWORK_FEATURES = {"aec", "pli", "plv", "wpli"}


@dataclass(frozen=True)
class _PlotRequest:
    """Only inputs affecting the numerical data, independent of display options."""
    series: dict[str, tuple[str, str]]
    channels: tuple[int, ...]
    matrix: bool

    def prepare(self, state: dict, index: PlotDataIndex):
        # Worker thread. The index shares only the file lookup and bounded array cache.
        data = {}
        for name, (feature_id, band) in self.series.items():
            index.check_cancelled()
            grouped = _prepare_grouped_plot_data(state, feature_id, band, list(self.channels),
                                                 index, matrix=self.matrix)
            index.check_cancelled()
            if self.matrix:
                return ConnectivityPlot.group_matrices(grouped)
            data[name] = grouped
        return data


@dataclass
class _PlotJob:
    feature_id: str
    request: _PlotRequest
    cancel: Event
    progress: dict
    future: Future


class PlotFeaturesVisualizationWidget(QScrollArea):
    changed = Signal()
    preparation_progress = Signal(int)

    def __init__(self, experiment_info: dict, defaults: dict, state: dict):
        del experiment_info
        super().__init__()

        self.state = state
        self.config = defaults.get("plots", {})
        self.plot_types = list(self.config.get("available_plot_types", []))
        self.feature_tabs: dict[str, dict[str, Any]] = {}
        self._refreshing = False
        self._data_index: PlotDataIndex | None = None
        self._data_index_key = ""
        self._indexed_files = None
        self._draw_timer = QTimer(self)
        self._draw_timer.setSingleShot(True)
        self._draw_timer.timeout.connect(self._draw_current_feature)
        self._plot_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plot-features")
        self.destroyed.connect(lambda _obj=None, pool=self._plot_pool:
                               pool.shutdown(wait=False, cancel_futures=True))
        self._job_timer = QTimer(self)
        self._job_timer.setInterval(30)
        self._job_timer.timeout.connect(self._check_plot)
        self._plot_job: _PlotJob | None = None
        self._prepared_request: _PlotRequest | None = None
        self._prepared_data = None

        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)

        self.content = QWidget()
        self.setWidget(self.content)
        root = QVBoxLayout(self.content)
        root.setContentsMargins(4, 4, 4, 4)
        root.setSpacing(18)

        title = QLabel("Plot visualization")
        title.setObjectName("pageTitle")
        description = QLabel("Configure one plot for each selected feature.")
        description.setObjectName("muted")
        description.setWordWrap(True)
        root.addWidget(title)
        root.addWidget(description)

        self.tabs = QTabWidget()
        self.tabs.setProperty("role", "features-tabs")
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.tabs.currentChanged.connect(lambda _index: self._schedule_current_feature_draw())
        root.addWidget(self.tabs, 1)

        self.status_label = SelectionStatus()
        root.addWidget(self.status_label)

        self._refresh_from_state()
        self._schedule_current_feature_draw()

    def _refresh_from_state(self) -> None:
        """Reconstruye las tabs a partir de las features seleccionadas."""
        self._refreshing = True
        if "plot_selected_features" in self.state:
            selected_features = [str(feature) for feature in self.state.get("plot_selected_features", [])]
        else:
            selected_features = []
            config_data = self.state.get("plot_features_config")
            if isinstance(config_data, dict) and isinstance(config_data.get("selected_features"), list):
                selected_features = [str(feature) for feature in config_data["selected_features"]]

        selected_features = list(dict.fromkeys(graph_metric_id(f) for f in selected_features))
        self._selected_metrics = selected_features

        self._cancel_plot()
        self._prepared_request = None
        self._prepared_data = None
        for tab in self.feature_tabs.values():
            tab["page"].deleteLater()
        self.feature_tabs.clear()
        self.tabs.clear()
        stored_configs = self.state.setdefault("plot_feature_configs", {})
        if not isinstance(stored_configs, dict):
            stored_configs = {}
            self.state["plot_feature_configs"] = stored_configs

        for feature_id in list(stored_configs):
            if feature_id not in selected_features:
                stored_configs.pop(feature_id, None)

        # Reserve the last step for connecting the active plot to its loader.
        for number, feature_id in enumerate(selected_features, start=1):
            available_plots = self._available_plots_for_feature(feature_id)
            page = self._build_feature_tab(feature_id, available_plots)
            self.tabs.addTab(page, self._feature_title(feature_id))
            self.preparation_progress.emit(100 * number // (len(selected_features) + 1))

        self._refreshing = False
        for feature_id in selected_features:
            self._sync_feature_config(feature_id, emit_changed=False, draw_plot=False)

        if not selected_features:
            self.status_label.set_status("error", "Select at least one feature before configuring plots.")
        else:
            self.status_label.set_status("ready", f"{len(selected_features)} plot tab(s) ready.")

    def _build_feature_tab(self, feature_id: str, available_plots: list[dict[str, Any]]) -> QWidget:
        """Construye una tab completa: controles a la izquierda y canvas a la derecha."""
        page = QWidget()
        page.setProperty("role", "feature-tab-page")
        root = QVBoxLayout(page)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(14)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(splitter, 1)

        control_scroll = QScrollArea()
        control_scroll.setWidgetResizable(True)
        control_scroll.setFrameShape(QFrame.Shape.NoFrame)
        control_panel = QFrame()
        control_panel.setProperty("panel", True)
        control_layout = QVBoxLayout(control_panel)
        control_layout.setContentsMargins(20, 18, 20, 18)
        control_layout.setSpacing(12)
        control_scroll.setWidget(control_panel)

        plot_panel = QFrame()
        plot_panel.setProperty("role", "plot-type-panel")
        plot_layout = QVBoxLayout(plot_panel)
        plot_layout.setContentsMargins(16, 14, 16, 14)
        plot_layout.setSpacing(8)
        plot_label = QLabel("Plot type")
        plot_label.setObjectName("plotTypeTitle")
        plot_select_label = QLabel("Select")
        plot_select_label.setObjectName("plotTypeSelectLabel")
        plot_combo = QComboBox()
        plot_combo.setProperty("role", "plot-type-combo")
        for plot_info in available_plots:
            plot_combo.addItem(str(plot_info.get("title", plot_info.get("id", "Plot"))), str(plot_info.get("id", "")))
        if not available_plots:
            plot_combo.addItem("No compatible plot", "")
            plot_combo.setEnabled(False)
        plot_layout.addWidget(plot_label)
        plot_layout.addWidget(plot_select_label)
        plot_layout.addWidget(plot_combo)
        control_layout.addWidget(plot_panel)

        options_tabs = QTabWidget()
        options_tabs.setProperty("role", "plot-control-tabs")
        general_tab = QWidget()
        general_layout = QVBoxLayout(general_tab)
        general_layout.setContentsMargins(14, 14, 14, 14)
        general_layout.setSpacing(12)
        visualization_tab = QWidget()
        visualization_layout = QVBoxLayout(visualization_tab)
        visualization_layout.setContentsMargins(14, 14, 14, 14)
        visualization_layout.setSpacing(12)

        channel_header = QHBoxLayout()
        channel_title = QLabel("Channels")
        channel_title.setObjectName("panelTitle")
        average_all_button = QPushButton("Average all")
        average_all_button.setProperty("variant", "secondary")
        clear_channels_button = QPushButton("Clear")
        clear_channels_button.setProperty("variant", "ghost")
        channel_header.addWidget(channel_title)
        channel_header.addStretch()
        channel_header.addWidget(average_all_button)
        channel_header.addWidget(clear_channels_button)
        general_layout.addLayout(channel_header)

        channel_note = QLabel("Select one or more channels. Multiple selected channels will be averaged.")
        channel_note.setObjectName("assignmentInstruction")
        channel_note.setWordWrap(True)
        general_layout.addWidget(channel_note)

        channel_table = QTableWidget()
        channel_table.setProperty("role", "assignment-table")
        channel_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        channel_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        channel_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        channel_table.verticalHeader().hide()
        channel_table.horizontalHeader().hide()
        channel_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        channels = self._channel_names()
        columns = 4 if len(channels) > 12 else max(1, min(3, len(channels)))
        rows = max(1, (len(channels) + columns - 1) // columns)
        channel_table.setColumnCount(columns)
        channel_table.setRowCount(rows)
        for index, channel_name in enumerate(channels):
            item = QTableWidgetItem(str(channel_name))
            item.setData(Qt.ItemDataRole.UserRole, index)
            channel_table.setItem(index // columns, index % columns, item)
        for column in range(columns):
            channel_table.horizontalHeader().setSectionResizeMode(column, channel_table.horizontalHeader().ResizeMode.Stretch)
        self._fit_table_height_to_contents(channel_table)
        general_layout.addWidget(channel_table)
        if feature_id in _FULL_NETWORK_FEATURES:
            for control in (channel_title, average_all_button, clear_channels_button, channel_note, channel_table):
                control.hide()

        band_label = QLabel("Band")
        band_label.setObjectName("panelTitle")
        band_combo = QComboBox()
        bands = self._bands_for_feature(feature_id)
        for band in bands:
            band_combo.addItem(str(band["title"]), str(band["id"]))
        if not bands:
            band_combo.addItem("No compatible band", "")
            band_combo.setEnabled(False)
        general_layout.addWidget(band_label)
        general_layout.addWidget(band_combo)
        source_label = QLabel("Connectivity method")
        source_label.setObjectName("panelTitle")
        source_combo = QComboBox()
        general_layout.addWidget(source_label)
        general_layout.addWidget(source_combo)
        comparison_note = QLabel("Markers show group medians. Vertical lines span the 25th to 75th percentiles.")
        comparison_note.setWordWrap(True)
        general_layout.addWidget(comparison_note)
        general_layout.addStretch()

        visualization_title = QLabel("Visualization options")
        visualization_title.setObjectName("panelTitle")
        dynamic_widget = QWidget()
        dynamic_layout = QGridLayout(dynamic_widget)
        dynamic_layout.setContentsMargins(0, 0, 0, 0)
        dynamic_layout.setHorizontalSpacing(10)
        dynamic_layout.setVerticalSpacing(8)
        visualization_layout.addWidget(visualization_title)
        visualization_layout.addWidget(dynamic_widget)
        visualization_layout.addStretch()

        options_tabs.addTab(general_tab, "General options")
        options_tabs.addTab(visualization_tab, "Visualization")
        control_layout.addWidget(options_tabs, 1)
        control_layout.addStretch()

        figure_panel = QFrame()
        figure_panel.setProperty("panel", True)
        figure_layout = QVBoxLayout(figure_panel)
        figure_layout.setContentsMargins(12, 12, 12, 12)
        figure_header = QHBoxLayout()
        figure_header.setContentsMargins(0, 0, 0, 0)
        figure_title = QLabel("Figure")
        figure_title.setObjectName("panelTitle")
        export_button = QPushButton("Export")
        export_button.setProperty("accent", True)
        export_button.setProperty("role", "plot-export-button")
        export_status = SelectionStatus()
        figure_header.addWidget(figure_title)
        figure_header.addStretch()
        figure_header.addWidget(export_button)
        figure_layout.addLayout(figure_header)
        figure = Figure(figsize=(8, 5), dpi=100, facecolor=PAPER.plot_bg, edgecolor=PAPER.plot_bg)
        canvas = FigureCanvas(figure)
        canvas.setMinimumHeight(420)
        export_button.setEnabled(False)
        figure_layout.addWidget(canvas, 1)
        figure_layout.addWidget(export_status)

        splitter.addWidget(control_scroll)
        splitter.addWidget(figure_panel)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([360, 720])

        self.feature_tabs[feature_id] = {
            "page": page,
            "plot_combo": plot_combo,
            "channel_note": channel_note,
            "select_all": average_all_button,
            "available_plots": available_plots,
            "channel_table": channel_table,
            "band_combo": band_combo,
            "source_label": source_label,
            "source_combo": source_combo,
            "comparison_note": comparison_note,
            "dynamic_layout": dynamic_layout,
            "dynamic_widget": dynamic_widget,
            "dynamic_controls": {},
            "figure": figure,
            "canvas": canvas,
            "loading": LoadingOverlay(canvas),
            "export_status": export_status,
            "export_button": export_button,
            "last_export": {"width": 8.0, "height": 5.0, "dpi": 300, "path": ""},
        }

        stored = self.state.get("plot_feature_configs", {}).get(feature_id, {})
        if isinstance(stored, dict):
            plot_type = str(stored.get("plot_type") or "")
            if plot_type:
                index = plot_combo.findData(plot_type)
                if index >= 0:
                    plot_combo.setCurrentIndex(index)

            band_id = str(stored.get("selected_band") or "")
            if band_id:
                index = band_combo.findData(band_id)
                if index >= 0:
                    band_combo.setCurrentIndex(index)

        # A previous session may have saved a subset before the selector was hidden.
        selected_channels = stored.get("selected_channels") if isinstance(stored, dict) else None
        if feature_id in _FULL_NETWORK_FEATURES or not isinstance(selected_channels, list):
            self._select_channels(channel_table, list(range(len(channels))))
        else:
            self._select_channels(channel_table, [int(ch) for ch in selected_channels if str(ch).isdigit()])

        self._rebuild_dynamic_controls(feature_id)
        plot_combo.currentIndexChanged.connect(lambda _index, feature=feature_id: self._rebuild_dynamic_controls(feature))
        source_combo.currentIndexChanged.connect(lambda _index: self._sync_feature_config(feature_id))
        band_combo.currentIndexChanged.connect(lambda _index, feature=feature_id: self._sync_feature_config(feature))
        channel_table.itemSelectionChanged.connect(lambda feature=feature_id: self._sync_feature_config(feature))
        average_all_button.clicked.connect(lambda: self._select_channels(channel_table, list(range(len(channels)))))
        clear_channels_button.clicked.connect(channel_table.clearSelection)
        export_button.clicked.connect(lambda _checked=False, feature=feature_id: self._export_feature_figure(feature))

        return page

    def _rebuild_dynamic_controls(self, feature_id: str) -> None:
        """Crea los widgets de Visualization options según el plot seleccionado."""
        tab = self.feature_tabs[feature_id]
        layout = tab["dynamic_layout"]
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        tab["dynamic_controls"] = {}
        plot_info = self._plot_info_for_tab(feature_id)
        params = []
        if plot_info:
            params = list(plot_info.get("default_params", {}).get("visualization", []))

        current_plot_id = str(tab["plot_combo"].currentData() or "")
        stored_config = self.state.get("plot_feature_configs", {}).get(feature_id, {})
        stored_params = stored_config.get("visualization", {})
        network = current_plot_id in ConnectivityPlot.views
        tab["select_all"].setText("Select all" if network else "Average all")
        tab["channel_note"].setText(
            "Unselected channels appear in grey. Only links between selected channels are ranked."
            if network else "Select one or more channels. Multiple selected channels will be averaged.")
        if not isinstance(stored_params, dict):
            stored_params = {}
        previous = stored_config.get("plot_type")
        if previous != current_plot_id:
            if network and previous in ConnectivityPlot.views:
                stored_params = {k: v for k, v in stored_params.items() if k != "keep_percent"}
            else:
                stored_params = {}

        for row, param in enumerate(params):
            param_id = str(param.get("id", ""))
            param_type = str(param.get("type", "text"))
            label = QLabel(str(param.get("title", param_id)))
            layout.addWidget(label, row, 0)

            default_value = self._resolved_default(feature_id, param)
            value = stored_params.get(param_id, default_value)
            if param_type == "checkbox":
                control = QCheckBox()
                control.setChecked(bool(value))
                control.toggled.connect(lambda _checked, feature=feature_id: self._sync_feature_config(feature))
                layout.addWidget(control, row, 1)
            elif param_type == "int":
                control = QSpinBox()
                control.setRange(int(param.get("min", 0)), int(param.get("max", 9999)))
                control.setValue(int(value))
                control.valueChanged.connect(lambda _value, feature=feature_id: self._sync_feature_config(feature))
                layout.addWidget(control, row, 1)
            elif param_type == "float":
                control = QDoubleSpinBox()
                control.setRange(float(param.get("min", -999999.0)), float(param.get("max", 999999.0)))
                control.setDecimals(3)
                control.setSingleStep(float(param.get("step", 0.1)))
                control.setValue(float(value))
                control.valueChanged.connect(lambda _value, feature=feature_id: self._sync_feature_config(feature))
                layout.addWidget(control, row, 1)
            elif param_type == "combo":
                control = QComboBox()
                for option in param.get("options", []):
                    control.addItem(str(option.get("title", option.get("id", ""))), str(option.get("id", "")))
                index = control.findData(str(value))
                if index >= 0:
                    control.setCurrentIndex(index)
                control.currentIndexChanged.connect(lambda _index, feature=feature_id: self._sync_feature_config(feature))
                layout.addWidget(control, row, 1)
            elif param_type == "feature_band_combo":
                control = QComboBox()
                current_feature = feature_id
                current_band = str(tab["band_combo"].currentData() or "")
                for option in self._feature_band_options():
                    control.addItem(option["title"], option["value"])
                if value is None and control.count() > 0:
                    for index in range(control.count()):
                        if control.itemData(index) != f"{current_feature}|{current_band}":
                            control.setCurrentIndex(index)
                            break
                elif value is not None:
                    index = control.findData(str(value))
                    if index >= 0:
                        control.setCurrentIndex(index)
                control.currentIndexChanged.connect(lambda _index, feature=feature_id: self._sync_feature_config(feature))
                layout.addWidget(control, row, 1)
            elif param_type == "range":
                row_widget = QWidget()
                row_layout = QHBoxLayout(row_widget)
                row_layout.setContentsMargins(0, 0, 0, 0)
                min_input = QLineEdit()
                max_input = QLineEdit()
                min_input.setPlaceholderText("Auto")
                max_input.setPlaceholderText("Auto")
                if isinstance(value, list) and len(value) == 2:
                    min_input.setText("" if value[0] is None else str(value[0]))
                    max_input.setText("" if value[1] is None else str(value[1]))
                min_input.textChanged.connect(lambda _text, feature=feature_id: self._sync_feature_config(feature))
                max_input.textChanged.connect(lambda _text, feature=feature_id: self._sync_feature_config(feature))
                row_layout.addWidget(min_input)
                row_layout.addWidget(max_input)
                control = (min_input, max_input)
                layout.addWidget(row_widget, row, 1)
            else:
                control = QLineEdit()
                control.setText(str(value))
                control.textChanged.connect(lambda _text, feature=feature_id: self._sync_feature_config(feature))
                layout.addWidget(control, row, 1)

            if previous == current_plot_id and param_id in ("x_label", "y_label"):
                default_value = stored_config.get("axis_defaults", {}).get(param_id, default_value)
            tab["dynamic_controls"][param_id] = {"control": control, "type": param_type,
                                                 "default": default_value}

        layout.setColumnStretch(1, 1)
        self._sync_feature_config(feature_id)

    def _sync_feature_config(self, feature_id: str, emit_changed: bool = True, draw_plot: bool = True) -> None:
        """Lee los controles de una tab, guarda el state y actualiza el canvas."""
        if self._refreshing or feature_id not in self.feature_tabs:
            return

        tab = self.feature_tabs[feature_id]
        plot_id = str(tab["plot_combo"].currentData() or "")
        selected_channels = []
        for item in tab["channel_table"].selectedItems():
            channel_index = item.data(Qt.ItemDataRole.UserRole)
            if isinstance(channel_index, int):
                selected_channels.append(channel_index)
        selected_channels = sorted(set(selected_channels))
        selected_band = tab["band_combo"].currentData()

        visualization = {}
        for param_id, data in tab["dynamic_controls"].items():
            control = data["control"]
            control_type = data["type"]
            if control_type == "checkbox":
                visualization[param_id] = control.isChecked()
            elif control_type in ("int", "float"):
                visualization[param_id] = control.value()
            elif control_type in ("combo", "feature_band_combo"):
                visualization[param_id] = control.currentData()
            elif control_type == "range":
                values = []
                for input_widget in control:
                    text = input_widget.text().strip()
                    if not text:
                        values.append(None)
                        continue
                    try:
                        values.append(float(text))
                    except ValueError:
                        values.append(None)
                visualization[param_id] = values
            else:
                visualization[param_id] = control.text()

        x_feature, x_band = self._parse_feature_band_value(visualization.get("x_feature"))
        comparison = plot_id == "graph_comparison"
        tab["comparison_note"].setVisible(comparison)
        sources = self._graph_sources(feature_id, selected_band)
        if x_feature in GRAPH_METRICS:
            x_sources = self._graph_sources(x_feature, x_band)
            sources = [s for s in sources if s in x_sources] if feature_id in GRAPH_METRICS else x_sources
        combo = tab["source_combo"]
        uses_graph = feature_id in GRAPH_METRICS or x_feature in GRAPH_METRICS
        for control in (combo, tab["source_label"]):
            control.setVisible(uses_graph and not comparison)
        if sources != [combo.itemData(i) for i in range(combo.count())]:
            stored = self.state["plot_feature_configs"].get(feature_id, {})
            previous = combo.currentData() or stored.get("selected_connectivity")
            combo.blockSignals(True)
            combo.clear()
            for source in sources:
                combo.addItem(self._feature_title(source), source)
            combo.setCurrentIndex(max(0, combo.findData(previous)))
            combo.blockSignals(False)
        source = combo.currentData()
        axis_defaults = {}
        if uses_graph:
            for axis, metric in (("x_label", x_feature), ("y_label", feature_id)):
                data = tab["dynamic_controls"].get(axis)
                if not data:
                    continue
                label = (tab["dynamic_controls"]["x_feature"]["control"].currentText()
                         if axis == "x_label" and x_feature else
                         f"{self._feature_title(feature_id)} - {tab['band_combo'].currentText()}")
                if metric in GRAPH_METRICS and source and not comparison:
                    label += f" ({self._feature_title(source)})"
                if visualization[axis] == data["default"]:
                    control = data["control"]
                    control.blockSignals(True)
                    control.setText(label)
                    control.blockSignals(False)
                    visualization[axis] = label
                data["default"] = label
                axis_defaults[axis] = label
        if feature_id in GLOBAL_METRICS:
            needs_channels = plot_id == "scatter" and bool(x_feature) and graph_metric_id(x_feature) not in GLOBAL_METRICS
            tab["channel_table"].setEnabled(needs_channels)
            tab["select_all"].setEnabled(needs_channels)
            tab["channel_note"].setText("Channel selection applies only to the X parameter."
                                        if needs_channels else "Global graph metrics use the whole network.")

        self.state.setdefault("plot_feature_configs", {})[feature_id] = {
            "plot_type": plot_id,
            **({"selected_connectivity": source, "axis_defaults": axis_defaults} if uses_graph else {}),
            "selected_channels": selected_channels,
            "selected_band": selected_band,
            "visualization": visualization,
        }

        if draw_plot and feature_id == self._current_feature_id():
            self._schedule_current_feature_draw(200)
        if emit_changed:
            self.changed.emit()

    def _schedule_current_feature_draw(self, delay_ms=0) -> None:
        if self._refreshing:
            return
        feature_id = self._current_feature_id()
        if self._plot_job is not None and self._plot_job.feature_id == feature_id:
            # A style edit or a connectivity mask can reuse an ongoing read.
            try:
                request = self._plot_request(feature_id)
            except ValueError:
                request = None
            if request == self._plot_job.request:
                self._draw_timer.start(delay_ms)
                return
        self._cancel_plot()
        if feature_id is not None:
            tab = self.feature_tabs[feature_id]
            tab["export_button"].setEnabled(False)
            tab["export_status"].clear()
            self._draw_timer.start(delay_ms)

    def _cancel_plot(self):
        self._draw_timer.stop()
        self._job_timer.stop()
        # Only the current future is polled. A superseded worker can finish its
        # current read, but can never publish data or errors to another tab.
        job, self._plot_job = self._plot_job, None
        if job is not None:
            job.cancel.set()
            job.future.cancel()
            self.feature_tabs[job.feature_id]["loading"].hide()

    def _plot_request(self, feature_id: str) -> _PlotRequest:
        config = self.state["plot_feature_configs"][feature_id]
        plot_id = config["plot_type"]
        band = config["selected_band"]
        channels = tuple(config["selected_channels"])
        if not plot_id:
            raise ValueError("No compatible plot selected.")
        if not band:
            raise ValueError("Select a band before plotting.")
        if plot_id in ConnectivityPlot.views:
            # Channel selection masks links after averaging the full matrices.
            return _PlotRequest({"y": (feature_id, band)}, (), True)
        if not channels and self.feature_tabs[feature_id]["channel_table"].isEnabled():
            raise ValueError("Select at least one channel before plotting.")
        if plot_id == "graph_comparison":
            series = {self._feature_title(source): (f"{feature_id}_{source}", band)
                      for source in self._graph_sources(feature_id, band)}
        else:
            source = config.get("selected_connectivity")
            y_id = f"{feature_id}_{source}" if feature_id in GRAPH_METRICS else feature_id
            series = {"y": (y_id, band)}
            if plot_id == "scatter":
                x_id, x_band = self._parse_feature_band_value(config["visualization"].get("x_feature"))
                if not x_id or not x_band:
                    raise ValueError("Select an X parameter before plotting.")
                if x_id in GRAPH_METRICS:
                    if not source:
                        raise ValueError("No shared connectivity method for these parameters.")
                    x_id = f"{x_id}_{source}"
                series["x"] = (x_id, x_band)
        return _PlotRequest(series, channels, False)

    def _draw_current_feature(self):
        self._draw_timer.stop()
        if self._plot_job is not None:
            self._check_plot()
            return
        feature_id = self._current_feature_id()
        if feature_id is None:
            return
        tab = self.feature_tabs[feature_id]
        try:
            request = self._plot_request(feature_id)
        except ValueError as error:
            self._finish_plot(feature_id, error=str(error))
            return

        if request == self._prepared_request:
            self._finish_plot(feature_id, self._prepared_data)
            return

        state = {key: deepcopy(self.state[key]) for key in (
            "analysis_mode", "groups", "plot_selected_subjects", "plot_selected_recordings",
            "data_assignment") if key in self.state}
        state["channel_names"] = self._channel_names()
        index = copy(self._data_index_for_state())
        index.cancel_event = Event()
        progress = {}
        index.iac_progress = lambda name, percent: progress.update(name=name, percent=percent)
        # Keep the existing preview visible for fast cache hits.
        tab["loading"].setToolTip("")
        if not tab["figure"].axes:
            tab["loading"].start("Updating plot…")
        future = self._plot_pool.submit(request.prepare, state, index)
        self._plot_job = _PlotJob(feature_id, request, index.cancel_event, progress, future)
        self._job_timer.start()

    def _check_plot(self):
        job = self._plot_job
        if job is None:
            return
        if not job.future.done():
            overlay = self.feature_tabs[job.feature_id]["loading"]
            if overlay.isHidden():
                overlay.start("Updating plot…")
            if job.progress:
                overlay.message.setText(f"Reading IAC ({job.progress['percent']}%)")
                overlay.setToolTip(job.progress["name"])
            return
        if self._draw_timer.isActive():
            return
        self._job_timer.stop()
        self._plot_job = None
        try:
            data = job.future.result()
        except Exception as error:
            self._finish_plot(job.feature_id, error=str(error))
            return
        self._prepared_request = job.request
        self._prepared_data = data
        self._finish_plot(job.feature_id, data)

    def hideEvent(self, event):
        self._cancel_plot()
        super().hideEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._schedule_current_feature_draw()

    def _current_feature_id(self) -> str | None:
        current_widget = self.tabs.currentWidget()
        return next((key for key, tab in self.feature_tabs.items() if tab["page"] is current_widget), None)

    @publication_style()
    def _finish_plot(self, feature_id, data=None, error=None):
        tab = self.feature_tabs[feature_id]
        config = self.state["plot_feature_configs"][feature_id]
        figure = tab["figure"]
        figure.clear()
        ax = figure.add_subplot(111)
        try:
            if error is None:
                self._draw_feature_plot(ax, config, data)
        except Exception as exc:
            error = str(exc)
        finally:
            tab["loading"].hide()

        if error is not None:
            figure.clear()
            ax = figure.add_subplot(111)
            self._draw_empty_plot(ax, config["visualization"], error)
        if not figure.get_constrained_layout():
            figure.tight_layout()
        tab["canvas"].draw_idle()
        tab["export_button"].setEnabled(error is None)

    def _draw_feature_plot(self, ax, config, data):
        """Draw prepared data on the Qt thread. No file reads or group reductions here."""
        plot_id = config["plot_type"]
        visualization = config["visualization"]
        if plot_id == "graph_comparison":
            if not any(series.has_observations() for series in data.values()):
                raise ValueError("No observations for the selected methods.")
            plot = GraphComparisonPlot(ax, visualization)
            plot.load_data(data)
            plot.draw()
        elif plot_id in ConnectivityPlot.views:
            if not any(matrix is not None for _, matrix in data):
                raise ValueError("No observations found for this feature, band and selection.")
            plot = ConnectivityPlot(ax, visualization, plot_id)
            plot.set_channels(self._channel_names(), config["selected_channels"])
            plot.load_data(data)
            plot.draw()
        elif plot_id == "scatter":
            plot = ScatterPlot(ax, visualization)
            plot.load_prepared_data(data["y"], data["x"])
            if not plot._points:
                raise ValueError("No paired observations found for this scatter plot.")
            plot.draw(data["y"].colors_by_name())
        else:
            plot_class = {"psd": PSDPlot, "violin": ViolinPlot}.get(plot_id)
            if plot_class is None:
                raise ValueError(f"{plot_id} plotting is not available yet.")
            if not data["y"].has_observations():
                raise ValueError("No observations found for this feature, band and selection.")
            plot = plot_class(ax, visualization)
            plot.load_prepared_data(data["y"])
            plot.draw(data["y"].colors_by_name())

    def _draw_empty_plot(self, ax, visualization: dict[str, Any], message: str) -> None:
        title = str(visualization.get("title") or "")
        x_label = str(visualization.get("x_label") or "")
        y_label = str(visualization.get("y_label") or "")
        ax.set_title(title, fontsize=int(visualization.get("title_size", 14)),
            fontweight=str(visualization.get("title_weight", "normal")))
        ax.set_xlabel(x_label, fontsize=int(visualization.get("font_size", 10)),
            fontweight=str(visualization.get("font_weight", "normal")))
        ax.set_ylabel(y_label, fontsize=int(visualization.get("font_size", 10)),
            fontweight=str(visualization.get("font_weight", "normal")))
        ax.text(0.5, 0.5, message, transform=ax.transAxes, ha="center", va="center",
            color=PAPER.text_secondary, fontsize=12, wrap=True)
        ax.grid(True, linestyle="--", alpha=0.3)

    def _data_index_for_state(self) -> PlotDataIndex:
        derivatives_path = str(self.state.get("derivatives_path") or "")
        ignored_prefixes = self.state.get("plot_features_recording_ignored_prefixes")
        if isinstance(ignored_prefixes, list):
            ignored_key = ",".join(str(prefix) for prefix in ignored_prefixes)
        else:
            ignored_key = ""
        data_index_key = f"{derivatives_path}|{ignored_key}"
        files = self.state.get("feature_files")
        if self._data_index is None or self._data_index_key != data_index_key or files is not self._indexed_files:
            self._indexed_files = files
            self._data_index = BasePlot.data_index_from_state(self.state)
            self._data_index_key = data_index_key
        return self._data_index

    @staticmethod
    def _parse_feature_band_value(value: Any) -> tuple[str, str]:
        text = str(value or "")
        if "|" not in text:
            return "", ""
        feature_id, band_id = text.split("|", 1)
        return feature_id, band_id

    def _export_feature_figure(self, feature_id: str) -> None:
        tab = self.feature_tabs[feature_id]
        if feature_id != self._current_feature_id() or not tab["export_button"].isEnabled():
            return
        last_export = tab["last_export"]
        dialog = QDialog(self)
        dialog.setWindowTitle("Export plot")
        layout = QGridLayout(dialog)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(10)

        width_spin = QDoubleSpinBox()
        width_spin.setRange(1.0, 40.0)
        width_spin.setDecimals(1)
        width_spin.setSingleStep(0.5)
        width_spin.setValue(float(last_export.get("width", 8.0)))
        height_spin = QDoubleSpinBox()
        height_spin.setRange(1.0, 40.0)
        height_spin.setDecimals(1)
        height_spin.setSingleStep(0.5)
        height_spin.setValue(float(last_export.get("height", 5.0)))
        dpi_spin = QSpinBox()
        dpi_spin.setRange(72, 1200)
        dpi_spin.setValue(int(last_export.get("dpi", 300)))
        path_input = QLineEdit()
        path_input.setText(str(last_export.get("path") or ""))
        path_input.setPlaceholderText("Select export path")
        browse_button = QPushButton("Browse")
        browse_button.setProperty("variant", "secondary")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)

        def browse_path() -> None:
            current_path = path_input.text().strip() or f"{self._feature_title(feature_id).replace(' ', '_').lower()}.png"
            selected_path, _ = QFileDialog.getSaveFileName(dialog, "Export plot", current_path, "PNG image (*.png)")
            if selected_path:
                path_input.setText(selected_path)

        browse_button.clicked.connect(browse_path)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)

        layout.addWidget(QLabel("Width"), 0, 0)
        layout.addWidget(width_spin, 0, 1)
        layout.addWidget(QLabel("Height"), 1, 0)
        layout.addWidget(height_spin, 1, 1)
        layout.addWidget(QLabel("DPI"), 2, 0)
        layout.addWidget(dpi_spin, 2, 1)
        layout.addWidget(QLabel("Path"), 3, 0)
        layout.addWidget(path_input, 3, 1)
        layout.addWidget(browse_button, 3, 2)
        layout.addWidget(buttons, 4, 0, 1, 3)

        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        path_text = path_input.text().strip()
        if not path_text:
            tab["export_status"].set_status("error", "Select an export path.")
            return

        try:
            figure = deepcopy(tab["figure"])
            figure.set_size_inches(width_spin.value(), height_spin.value(), forward=False)
            if not figure.get_constrained_layout():
                figure.tight_layout()
            Path(path_text).parent.mkdir(parents=True, exist_ok=True)
            figure.savefig(path_text, dpi=dpi_spin.value())
            tab["last_export"] = {"width": width_spin.value(), "height": height_spin.value(),
                "dpi": dpi_spin.value(), "path": path_text}
            tab["export_status"].set_status("ready", f"Saved to {path_text}")
        except Exception as error:
            tab["export_status"].set_status("error", str(error))

    def _available_plots_for_feature(self, feature_id: str) -> list[dict[str, Any]]:
        config_data = self.state.get("plot_features_config")
        experiment_id = str(config_data.get("experiment_id", "eeg")) if isinstance(config_data, dict) else "eeg"
        available = []
        for plot_info in self.plot_types:
            experiments = {str(item) for item in plot_info.get("compatible_experiments", [])}
            features = {str(item) for item in plot_info.get("allowed_features", [])}
            if experiment_id in experiments and graph_metric_id(feature_id) in features:
                available.append(plot_info)
        return available

    def _plot_info_for_tab(self, feature_id: str) -> dict[str, Any] | None:
        tab = self.feature_tabs.get(feature_id)
        if tab is None:
            return None

        plot_id = str(tab["plot_combo"].currentData() or "")
        for plot_info in tab["available_plots"]:
            if str(plot_info.get("id")) == plot_id:
                return plot_info
        return None

    def _resolved_default(self, feature_id: str, param: dict[str, Any]):
        value = deepcopy(param.get("default"))
        if not isinstance(value, str):
            return value

        tab = self.feature_tabs.get(feature_id, {})
        band_title = tab["band_combo"].currentText() if "band_combo" in tab else "Broadband"
        x_parameter = ""
        x_control_data = tab.get("dynamic_controls", {}).get("x_feature")
        if x_control_data is not None and hasattr(x_control_data["control"], "currentText"):
            x_parameter = x_control_data["control"].currentText()
        elif "{x_parameter}" in value:
            for option in self._feature_band_options():
                x_parameter = option["title"]
                break

        return value.replace("{feature_title}", self._feature_title(feature_id)).replace("{band_title}", band_title
            ).replace("{x_parameter}", x_parameter)

    def _channel_names(self) -> list[str]:
        channels = self.state.get("channel_names")
        if isinstance(channels, list) and channels:
            return [str(channel) for channel in channels]

        config_data = self.state.get("plot_features_config")
        metadata = config_data.get("metadata") if isinstance(config_data, dict) else {}
        channel_set = metadata.get("channel_set") if isinstance(metadata, dict) else []
        return [str(channel) for channel in channel_set] if isinstance(channel_set, list) else []

    def _bands_from_config(self) -> list[dict[str, str]]:
        config_data = self.state.get("plot_features_config")
        preprocessing = config_data.get("preprocessing") if isinstance(config_data, dict) else {}
        bands = preprocessing.get("selected_frequency_bands") if isinstance(preprocessing, dict) else []
        if not isinstance(bands, list) or not bands:
            feature_params = config_data.get("feature_params") if isinstance(config_data, dict) else {}
            relative_band_power = self._feature_params(feature_params, "relative_band_power")
            bands = relative_band_power.get("selected_frequency_bands") if isinstance(relative_band_power, dict) else []

        normalized = self._normalize_bands(bands)

        if not normalized:
            normalized.append({"id": "broadband", "title": "Broadband"})
        return sorted(normalized, key=lambda band: 0 if band["id"].lower() == "broadband" else 1)

    def _bands_for_feature(self, feature_id: str) -> list[dict[str, str]]:
        if self._is_relative_band_power(feature_id):
            config_data = self.state.get("plot_features_config")
            feature_params = config_data.get("feature_params") if isinstance(config_data, dict) else {}
            relative_band_power = self._feature_params(feature_params, "relative_band_power")
            bands = relative_band_power.get("selected_frequency_bands") if isinstance(relative_band_power, dict) else []
            normalized = self._normalize_bands(bands) or self._bands_from_config()
            normalized = [band for band in normalized if band["id"].lower() != "broadband"]
        else:
            normalized = self._bands_from_config()

        return self._filter_bands_with_parameter_data(feature_id, normalized)

    def _graph_sources(self, feature_id, band_id):
        if feature_id not in GRAPH_METRICS:
            return []
        index = self._data_index_for_state()
        if index.records:
            return [s for s in CONNECTIVITY_IDS if index.has_feature_band(f"{feature_id}_{s}", band_id)]
        config = self.state.get("plot_features_config") or {}
        selected = config.get("graph_sources") or config.get("selected_features", [])
        return [s for s in CONNECTIVITY_IDS if s in selected]

    def _filter_bands_with_parameter_data(self, feature_id: str, bands: list[dict[str, str]]) -> list[dict[str, str]]:
        data_index = self._data_index_for_state()
        if not data_index.records:
            return bands

        if feature_id in GRAPH_METRICS:
            return [band for band in bands if self._graph_sources(feature_id, band["id"])]
        if not data_index.available_band_ids(feature_id):
            return []

        return [band for band in bands if data_index.has_feature_band(feature_id, band["id"])]

    def _feature_band_options(self) -> list[dict[str, str]]:
        features = self._selected_metrics
        options = []
        for feature_id in features:
            if feature_id == "psd" or feature_id in CONNECTIVITY_IDS:
                continue
            for band in self._bands_for_feature(feature_id):
                title = f"{self._feature_title(feature_id)} - {band['title']}"
                options.append({"value": f"{feature_id}|{band['id']}", "title": title})
        return options

    @staticmethod
    def _normalize_bands(bands: Any) -> list[dict[str, str]]:
        normalized = []
        for band in bands if isinstance(bands, list) else []:
            if not isinstance(band, dict):
                continue
            band_id = str(band.get("id") or band.get("title") or "").strip()
            if not band_id:
                continue
            title = str(band.get("title") or band_id.replace("_", " ").title())
            normalized.append({"id": band_id, "title": title})
        return sorted(normalized, key=lambda band: 0 if band["id"].lower() == "broadband" else 1)

    @staticmethod
    def _feature_params(feature_params: Any, *feature_ids: str) -> dict[str, Any]:
        if not isinstance(feature_params, dict):
            return {}
        for feature_id in feature_ids:
            params = feature_params.get(feature_id)
            if isinstance(params, dict):
                return params
        return {}

    @staticmethod
    def _is_relative_band_power(feature_id: str) -> bool:
        return str(feature_id) == "relative_band_power"

    def _select_channels(self, table: QTableWidget, channel_indices: list[int]) -> None:
        select_channels(table, channel_indices)

    @staticmethod
    def _fit_table_height_to_contents(table: QTableWidget) -> None:
        """Ajusta la altura minima para que se vea toda la tabla sin recortar filas."""
        table.resizeRowsToContents()
        frame_height = table.frameWidth() * 2
        header_height = table.horizontalHeader().height() if table.horizontalHeader().isVisible() else 0
        rows_height = sum(table.rowHeight(row) for row in range(table.rowCount()) if not table.isRowHidden(row))
        table.setMinimumHeight(frame_height + header_height + rows_height)

    def _feature_title(self, feature_id: str) -> str:
        titles = {
            "psd": "PSD",
            "erp": "ERP",
            "ctm": "CTM",
            "aec": "AEC",
            "iac": "IAC",
            "plv": "PLV",
            "pli": "PLI",
            "wpli": "wPLI",
        }
        metric = graph_metric_id(feature_id)
        if metric != feature_id:
            return f"{self._feature_title(metric)} ({titles[feature_id.split('_')[-1]]})"
        return titles.get(feature_id, feature_id.replace("_", " ").title())

    def on_step_activated(self) -> None:
        self._refresh_from_state()
        self._draw_current_feature()

    def can_continue(self) -> bool:
        if self.tabs.count() == 0:
            return False
        for feature_id, tab in self.feature_tabs.items():
            config = self.state.get("plot_feature_configs", {}).get(feature_id, {})
            if not config.get("plot_type") or not tab["channel_table"].selectedItems():
                return False
        return True


__all__ = ["PlotFeaturesVisualizationWidget"]
