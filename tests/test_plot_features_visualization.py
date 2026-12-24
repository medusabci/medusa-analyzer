import importlib
import json
import threading
import unittest
from copy import deepcopy
from unittest.mock import patch
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest
from pathlib import Path
from tempfile import TemporaryDirectory

from matplotlib.figure import Figure
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox, QFileDialog, QLabel, QMessageBox,
    QLineEdit, QPushButton, QScrollArea, QSpinBox, QSplitter, QToolBar)

from medusa_analyzer.frontend.experiments import create_experiment_page, discover_experiments
from medusa_analyzer.frontend.widgets.plots import base_plot


visualization_module = importlib.import_module(
    "medusa_analyzer.frontend.experiments.plot_features.widgets.plot_features_visualization_widget"
)
PlotFeaturesVisualizationWidget = visualization_module.PlotFeaturesVisualizationWidget


def _defaults() -> dict:
    return {
        "plots": {
            "available_plot_types": [
                {
                    "id": "psd",
                    "title": "PSD Plot",
                    "compatible_experiments": ["eeg"],
                    "allowed_features": ["psd"],
                    "default_params": {"visualization": []},
                },
                {
                    "id": "violin",
                    "title": "Violin plot",
                    "compatible_experiments": ["eeg"],
                    "allowed_features": ["absolute_band_power", "relative_band_power"],
                    "default_params": {"visualization": []},
                },
            ],
        },
    }


def _recording_id(session: str) -> str:
    return f"{session}_task-test_run-1_eeg"


def _write_param(derivatives: Path, subject: str, session: str, feature_token: str, band: str, value,
    freqs: list[float] | None = None) -> None:
    folder = derivatives / "parameters" / subject / session / "eeg"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{subject}_{session}_task-test_run-1_eeg_param-{feature_token}_band-{band}_segment-rest"
    payload = {"param": {"values": value, "freqs": freqs}} if freqs is not None else {
        "param": value,
        "info": feature_token,
    }
    (folder / f"{stem}.mpl").write_text(json.dumps(payload), encoding="utf-8")


class PlotFeaturesVisualizationWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_until(self, ready):
        for _ in range(500):
            if ready():
                return
            QTest.qWait(10)
        self.fail("Timed out waiting for plot update")

    def wait_for_plot(self, widget):
        self.wait_until(lambda: not widget._draw_timer.isActive() and widget._plot_job is None)
        self.app.processEvents()

    def make_psd_widget(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        _write_param(Path(folder.name), "sub-01", "ses-01", "psd", "broadband",
                     [[[1, 2, 3], [4, 5, 6]]], [1, 2])
        state = {
            "derivatives_path": folder.name, "plot_selected_subjects": ["sub-01"],
            "groups": {"g": {"group_name": "Rest", "files": [_recording_id("ses-01")]}},
            "channel_names": ["Fz", "Cz", "Pz"], "plot_selected_features": ["psd"],
        }
        widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
        self.addCleanup(widget.close)
        widget.show()
        return widget, widget.feature_tabs["psd"]

    def make_violin_comparison(self, root: Path):
        """Draw two conditions with complete pairs and one absent subject."""
        derivatives = root / "derivatives"
        noise = [0.2, 0.2, -0.4, -0.4, 0.2, 0.2]
        for index, residual in enumerate(noise):
            subject = f"sub-{index + 1:02}"
            baseline = 10 + index
            delta = 2.5 + .25 * (index - 2) + residual
            _write_param(derivatives, subject, "ses-01", "absolutebandpower", "alpha", [[baseline, baseline + 2]])
            _write_param(derivatives, subject, "ses-02", "absolutebandpower", "alpha",
                         [[baseline + delta, baseline + delta + 4]])
        state = {
            "derivatives_path": str(derivatives), "analysis_mode": "within",
            "plot_selected_subjects": [f"sub-{i:02}" for i in range(1, 8)],
            "plot_selected_features": ["absolute_band_power"], "channel_names": ["Fz", "Cz"],
            "groups": {str(i): {"group_name": f"Condition {i}", "files": [_recording_id(f"ses-{i:02}")]}
                       for i in (1, 2)},
            "plot_features_config": {"preprocessing": {
                "selected_frequency_bands": [{"id": "alpha", "title": "Alpha"}]}},
        }
        path = Path(visualization_module.__file__).parents[1] / "defaults.json"
        widget = PlotFeaturesVisualizationWidget({}, json.loads(path.read_text(encoding="utf-8")), state)
        self.addCleanup(widget.close)
        tab = widget.feature_tabs["absolute_band_power"]
        tab["plot_combo"].setCurrentIndex(tab["plot_combo"].findData("violin"))
        widget.show()
        self.wait_for_plot(widget)
        return widget, tab

    def test_violin_report_shows_normality_first_and_downloads_markdown(self):
        """Use the latest drawn samples for the chosen rank test and download the report."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            widget, tab = self.make_violin_comparison(root)
            self.assertTrue(tab["report_action"].isEnabled())
            widget._select_channels(tab["channel_table"], [1])
            self.assertFalse(tab["report_action"].isEnabled())
            self.wait_for_plot(widget)
            self.assertTrue(tab["report_action"].isEnabled())
            toolbar = tab["page"].findChild(QToolBar)
            toolbar.widgetForAction(tab["report_action"]).click()
            dialog = tab["page"].findChild(visualization_module.GroupComparisonDialog)
            self.assertIsNotNone(dialog)
            self.wait_until(dialog.method.isEnabled)
            self.assertIs(dialog._data, tab["report_data"])
            normality = dialog.normality_view.toPlainText()
            self.assertIn("Paired differences", normality)
            self.assertIn("n = 6", normality)
            self.assertIn("W =", normality)
            self.assertIsNone(dialog.method.currentData())
            self.assertFalse(dialog.run_button.isEnabled())
            self.assertTrue(dialog.report_view.isHidden())

            dialog.method.setCurrentIndex(dialog.method.findData("ranks"))
            dialog.run_button.click()
            self.wait_until(dialog.report_view.isVisible)
            report = dialog.report_view.toPlainText()
            self.assertIn("Wilcoxon signed-rank test", report)
            self.assertIn("sub-07", report)
            self.assertTrue(dialog.report_view.isReadOnly())
            path = root / "comparison.md"
            with (patch.object(QFileDialog, "exec", return_value=QDialog.DialogCode.Accepted),
                  patch.object(QFileDialog, "selectedFiles", return_value=[str(path)])):
                dialog.download_button.click()
            self.assertEqual(path.read_text(encoding="utf-8"), report + "\n")
            dialog.close()

    def test_violin_plot_statistics_uses_report_and_redraws_with_editable_thresholds(self):
        """Draw marks from the report, reuse it for styling, and discard it for new samples."""
        with TemporaryDirectory() as folder:
            widget, tab = self.make_violin_comparison(Path(folder))
            controls = tab["dynamic_controls"]
            checkbox = controls["plot_stats"]["control"]
            one_star = controls["stats_one_star_p"]["control"]
            two_stars = controls["stats_two_star_p"]["control"]
            self.assertFalse(checkbox.isChecked())
            self.assertAlmostEqual(one_star.value(), .05)
            self.assertAlmostEqual(two_stars.value(), .01)

            def marks():
                """Read significance labels from the live figure."""
                return [item.get_text() for item in tab["figure"].axes[0].texts if item.get_text() in {"*", "**"}]

            checkbox.setChecked(True)
            self.wait_for_plot(widget)
            self.assertIn("Run Report stats", tab["statistics_status"].text())
            self.assertEqual(marks(), [])
            tab["report_action"].trigger()
            dialog = tab["page"].findChild(visualization_module.GroupComparisonDialog)
            self.wait_until(dialog.method.isEnabled)
            dialog.method.setCurrentIndex(dialog.method.findData("ranks"))
            dialog.run_button.click()
            self.wait_until(dialog.report_view.isVisible)
            self.wait_for_plot(widget)
            dialog.close()
            self.assertEqual(marks(), ["*"])
            saved_report = tab["comparison_report"][1]

            two_stars.setValue(.04)
            self.wait_for_plot(widget)
            self.assertEqual(marks(), ["**"])
            self.assertIs(tab["comparison_report"][1], saved_report)
            checkbox.setChecked(False)
            self.wait_for_plot(widget)
            self.assertEqual(marks(), [])
            checkbox.setChecked(True)
            self.wait_for_plot(widget)
            self.assertEqual(marks(), ["**"])

            path = Path(folder) / "significance.png"
            save_figure = Figure.savefig

            def choose_png(export_dialog):
                """Set the output path and confirm the export settings."""
                export_dialog.findChild(QLineEdit).setText(str(path))
                export_dialog.findChild(QSpinBox).setValue(80)
                return QDialog.DialogCode.Accepted

            def save_with_marks(figure, *args, **kwargs):
                """Check that the exported copy of the figure still has its marks."""
                self.assertIn("**", [item.get_text() for item in figure.axes[0].texts])
                return save_figure(figure, *args, **kwargs)

            with (patch.object(QDialog, "exec", choose_png), patch.object(Figure, "savefig", save_with_marks)):
                tab["export_button"].click()
            self.assertFalse(QImage(str(path)).isNull())

            one_star.setValue(.03)
            self.wait_for_plot(widget)
            self.assertEqual(marks(), [])
            self.assertEqual(tab["statistics_status"].property("status"), "error")
            one_star.setValue(.05)
            self.wait_for_plot(widget)
            self.assertEqual(marks(), ["**"])
            widget._select_channels(tab["channel_table"], [0])
            self.wait_for_plot(widget)
            self.assertEqual(marks(), [])
            self.assertIsNone(tab["comparison_report"])
            self.assertIn("Run Report stats", tab["statistics_status"].text())

    def test_violin_covariates_use_file_picker_and_refresh_residual_diagnostics(self):
        """Show a TSV error, then pass typed covariates to the adjusted analysis."""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            invalid = root / "invalid.tsv"
            invalid.write_text("age\n22\n", encoding="utf-8")
            valid = root / "chosen.tsv"
            rows = "".join(f"sub-{i:02}\t{i + 19}\n" for i in range(1, 7))
            valid.write_text("participant_id\tage\n" + rows, encoding="utf-8")
            widget, tab = self.make_violin_comparison(root)
            tab["report_action"].trigger()
            dialog = tab["page"].findChild(visualization_module.GroupComparisonDialog)
            self.wait_until(dialog.method.isEnabled)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(invalid), "")) as picker:
                dialog.adjust_covariates.click()
                self.wait_until(lambda: dialog._status.property("status") == "error")
                picker.assert_called_once()
                self.assertIn("participant_id", dialog._status.text())
            self.assertFalse(dialog.run_button.isEnabled())

            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(valid), "")):
                dialog.browse_button.click()
                self.wait_until(lambda: dialog.covariates_table.rowCount() == 1)
            self.assertFalse(dialog.method.isEnabled())
            kind = dialog.covariates_table.cellWidget(0, 1)
            kind.setCurrentIndex(kind.findData("numeric"))
            self.wait_until(dialog.method.isEnabled)
            self.assertIn("model residuals", dialog.normality_view.toPlainText())
            self.assertEqual(dialog.method.findData("ranks"), -1)
            self.assertFalse(dialog.run_button.isEnabled())
            dialog.method.setCurrentIndex(dialog.method.findData("means"))
            dialog.run_button.click()
            self.wait_until(dialog.report_view.isVisible)
            self.assertIn("Paired difference regression (HC3)", dialog.report_view.toPlainText())
            self.assertIn("Participants table", dialog.report_view.toPlainText())
            dialog.close()

    def test_channel_edits_are_coalesced_and_only_latest_result_is_drawn(self):
        widget, tab = self.make_psd_widget()
        table = tab["channel_table"]
        started = threading.Event()
        release = threading.Event()
        calls = []
        prepare = visualization_module._prepare_grouped_plot_data

        def delayed(state, feature, band, channels, index, **kwargs):
            calls.append((channels, threading.get_ident()))
            if len(calls) == 1:
                started.set()
                release.wait(timeout=5)
            return prepare(state, feature, band, channels, index, **kwargs)

        with (patch.object(visualization_module, "_prepare_grouped_plot_data", delayed),
              patch.object(widget, "_draw_feature_plot", wraps=widget._draw_feature_plot) as draw):
            try:
                self.wait_until(started.is_set)
                job = widget._plot_job
                self.assertTrue(tab["loading"].isVisible())
                self.assertTrue(table.isEnabled())
                angle = tab["loading"].spinner.angle
                self.wait_until(lambda: tab["loading"].spinner.angle != angle)
                for channel in [0, 1, 2]:
                    widget._select_channels(table, [channel])
                self.assertTrue(job.cancel.is_set())
                self.assertEqual(widget.state["plot_feature_configs"]["psd"]["selected_channels"], [2])
                self.assertFalse(tab["export_button"].isEnabled())
                with patch.object(QDialog, "exec") as dialog:
                    widget._export_feature_figure("psd")
                    dialog.assert_not_called()
            finally:
                release.set()
            QTest.qWait(70)
            self.assertEqual(len(calls), 1)
            self.wait_for_plot(widget)
            draw.assert_called_once()
        self.assertEqual([channels for channels, _ in calls], [[0, 1, 2], [2]])
        self.assertTrue(all(thread != threading.get_ident() for _, thread in calls))
        self.assertEqual(tab["figure"].axes[0].lines[0].get_ydata().tolist(), [3, 6])
        self.assertTrue(tab["export_button"].isEnabled())
        self.assertTrue(tab["loading"].isHidden())

    def test_plot_failure_recovers_and_hiding_cancels_pending_edit(self):
        widget, tab = self.make_psd_widget()
        with patch.object(visualization_module, "_prepare_grouped_plot_data", side_effect=ValueError("Bad file")):
            self.wait_for_plot(widget)
        self.assertEqual(tab["figure"].axes[0].texts[0].get_text(), "Bad file")
        self.assertTrue(tab["loading"].isHidden())
        self.assertFalse(tab["export_button"].isEnabled())
        widget._select_channels(tab["channel_table"], [1])
        widget.hide()
        self.assertFalse(widget._draw_timer.isActive())
        widget.show()
        self.wait_for_plot(widget)
        self.assertEqual(tab["figure"].axes[0].lines[0].get_ydata().tolist(), [2, 5])
        self.assertTrue(tab["export_button"].isEnabled())

    def test_loading_covers_navigation_tab_creation_and_first_plot(self):
        definition = next(item for item in discover_experiments() if item.id == "plot_features")
        page = create_experiment_page(definition)
        self.addCleanup(page.close)
        page.state.update(
            plot_features_config={"selected_features": ["psd", "absolute_band_power"]},
            channel_names=["Fz", "Cz"],
            derivatives_path="unused",
        )
        page.show()
        page._activate_step(len(page.steps) - 2)
        page.navigator.current_widget().table_select_all()
        self.app.processEvents()

        plots = page.steps[-1]["widget"]
        events = []
        spinner = page.overlay.spinner
        plots.tabs.currentChanged.connect(lambda _: events.append(("tab", spinner.isVisible() and spinner.timer.isActive())))
        with (
            patch.object(spinner, "paintEvent", wraps=spinner.paintEvent) as paint,
            patch.object(plots, "_draw_feature_plot", side_effect=lambda *args, **kwargs:
                         events.append(("draw", plots.feature_tabs["psd"]["loading"].isVisible()))),
        ):
            page.stack.currentChanged.connect(lambda _: events.append(("switch", paint.called)))
            page.next_button.click()
            self.wait_for_plot(plots)
        self.assertEqual(events, [("switch", True), ("tab", True), ("draw", True)])
        self.assertEqual(plots.tabs.count(), 2)
        self.assertFalse(spinner.timer.isActive())
        self.assertTrue(page.overlay.isHidden())
        self.assertTrue(plots.feature_tabs["psd"]["loading"].isHidden())

        with patch.object(plots, "on_step_activated", side_effect=ValueError("Invalid data")):
            with self.assertRaisesRegex(ValueError, "Invalid data"):
                page._activate_step(len(page.steps) - 1)
        self.assertTrue(page.overlay.isHidden())
        self.assertFalse(spinner.timer.isActive())

    def test_export_reads_current_width_and_height_after_dragging_the_splitter(self):
        widget, tab = self.make_psd_widget()
        widget.resize(1100, 840)
        self.wait_for_plot(widget)
        sizes = []

        def capture_size(dialog):
            sizes.append(tuple(control.value() for control in dialog.findChildren(QDoubleSpinBox)))
            return QDialog.DialogCode.Rejected

        with patch.object(QDialog, "exec", capture_size):
            before = tuple(tab["figure"].get_size_inches())
            tab["export_button"].click()
            handle = tab["page"].findChild(QSplitter).handle(1)
            center = handle.rect().center()
            QTest.mousePress(handle, Qt.MouseButton.LeftButton, pos=center)
            QTest.mouseMove(handle, center - QPoint(100, 0))
            QTest.mouseRelease(handle, Qt.MouseButton.LeftButton, pos=center)
            self.app.processEvents()
            after = tuple(tab["figure"].get_size_inches())
            tab["export_button"].click()

        self.assertGreater(after[0], before[0])
        self.assertEqual(sizes, [tuple(round(x, 2) for x in size) for size in (before, after)])
        self.assertTrue(tab["export_status"].isHidden())

    def test_stream_iac_averages_samples_before_epochs_across_chunks(self):
        import numpy as np
        from medusa_analyzer.frontend.widgets.plots.base_plot import _stream_iac_matrix, _connectivity_matrix

        with TemporaryDirectory() as folder:
            path = Path(folder) / "iac.json"
            samples = np.arange(120., dtype=float).reshape(3, 2, 2, 10)
            samples[0, 0, 1, :8] = np.nan
            for values in (samples, samples[0], samples.mean(axis=-1)):
                path.write_text(json.dumps({"param": values.tolist(), "info": "iac"}))
                result = _stream_iac_matrix(path, 2, chunk_size=17)
                np.testing.assert_allclose(result.values, _connectivity_matrix(values, "iac", 2).values)

    def test_iac_reads_only_when_activated_and_caches_reduced_matrix(self):
        path = Path(visualization_module.__file__).parents[1] / "defaults.json"
        defaults = json.loads(path.read_text(encoding="utf-8"))
        with TemporaryDirectory() as folder:
            _write_param(Path(folder), "sub-01", "ses-01", "iac", "alpha",
                         [[[[0, 0], [1, 2]], [[1, 2], [0, 0]]]])
            file = next(Path(folder).rglob("*.mpl"))
            file.rename(file.with_suffix(".json"))
            state = {
                "derivatives_path": folder, "analysis_mode": "within",
                "plot_selected_features": ["degree", "iac"], "plot_selected_subjects": ["sub-01"],
                "channel_names": ["Fz", "Cz"],
                "groups": {"g": {"group_name": "Rest", "files": [_recording_id("ses-01")]}},
                "plot_features_config": {"experiment_id": "eeg", "preprocessing": {
                    "selected_frequency_bands": [{"id": "alpha", "title": "Alpha"}]}},
            }
            widget = PlotFeaturesVisualizationWidget({}, defaults, state)
            widget.show()
            self.wait_for_plot(widget)
            index = widget._data_index
            self.assertFalse(index._loaded_by_path)
            tab = widget.feature_tabs["iac"]
            started = threading.Event()
            release = threading.Event()
            read = base_plot._load_parameter_file

            def slow_read(path):
                started.set()
                release.wait(timeout=5)
                return read(path)

            with patch.object(base_plot, "_load_parameter_file", side_effect=slow_read) as reads:
                try:
                    widget.tabs.setCurrentWidget(tab["page"])
                    self.wait_until(started.is_set)
                    job = widget._plot_job
                    widget._select_channels(tab["channel_table"], [0])
                    self.assertIs(widget._plot_job, job)
                    self.assertFalse(job.cancel.is_set())
                finally:
                    release.set()
                self.wait_for_plot(widget)
                reads.assert_called_once()
            self.assertEqual(tab["figure"].axes[0].get_xticklabels()[1].get_color(), "#aaaaaa")
            self.assertEqual(len(index._loaded_by_path), 1)
            with patch.object(base_plot, "_load_parameter_file", side_effect=AssertionError("cache miss")):
                matrix = index.values_for("iac", "alpha", "sub-01", _recording_id("ses-01"),
                                          [1], 2, matrix=True)[0].values
            self.assertEqual(matrix.shape, (2, 2))
            self.assertEqual(matrix[0, 1], 1.5)
            self.assertTrue(tab["export_button"].isEnabled())
            self.assertEqual(tab["figure"].axes[0].get_title(), "Rest")
            widget.close()

    def test_comparison_violins_by_method_and_group(self):
        import numpy as np
        from matplotlib.collections import PolyCollection
        from matplotlib.figure import Figure
        from medusa_analyzer.frontend.widgets.plots import (
            GraphComparisonPlot, PreparedGroupData, PreparedObservation, PreparedPlotData)

        def group(name, values):
            return PreparedGroupData(name, name, None, [
                PreparedObservation(str(i), np.asarray(v)) for i, v in enumerate(values)])

        ax = Figure().subplots()
        plot = GraphComparisonPlot(ax, {"show_points": False})
        plot.load_data({
            "AEC": PreparedPlotData("degree_aec", "alpha", "within", "subject",
                                    [group("A", [1, 2, 4]), group("B", [2, 3, 5])]),
            "PLV": PreparedPlotData("degree_plv", "alpha", "within", "subject",
                                    [group("A", [3, 3]), group("B", [1, 4, 6])]),
        })
        plot.draw()
        bodies = [c for c in ax.collections if isinstance(c, PolyCollection)]
        centers = [np.mean(body.get_paths()[0].get_extents().intervalx) for body in bodies]
        np.testing.assert_allclose(centers, [-0.2, 0.2, 1.2])
        plot.plot_params["show_violins"] = False
        plot.draw()
        self.assertFalse(any(isinstance(c, PolyCollection) for c in ax.collections))
        self.assertEqual(len(ax.lines), 4)

    def test_scatter_x_label_follows_parameter_and_band_until_edited(self):
        path = Path(visualization_module.__file__).parents[1] / "defaults.json"
        defaults = json.loads(path.read_text(encoding="utf-8"))
        with TemporaryDirectory() as folder:
            for feature, band in (("mean", "alpha"), ("variance", "alpha"), ("variance", "beta")):
                _write_param(Path(folder), "sub-01", "ses-01", feature, band, [[1.0, 2.0]])
            state = {
                "derivatives_path": folder, "analysis_mode": "within",
                "plot_selected_features": ["mean", "variance"], "plot_selected_subjects": ["sub-01"],
                "channel_names": ["Fz", "Cz"],
                "groups": {"g": {"group_name": "Rest", "files": [_recording_id("ses-01")]}},
                "plot_features_config": {"experiment_id": "eeg", "preprocessing": {
                    "selected_frequency_bands": [{"id": "alpha", "title": "Alpha"},
                                                 {"id": "beta", "title": "Beta"}]}},
            }
            widget = PlotFeaturesVisualizationWidget({}, defaults, state)
            self.addCleanup(widget.close)
            tab = widget.feature_tabs["mean"]
            tab["plot_combo"].setCurrentIndex(tab["plot_combo"].findData("scatter"))
            controls = tab["dynamic_controls"]
            parameter = controls["x_feature"]["control"]
            label = controls["x_label"]["control"]

            for value in ("mean|alpha", "variance|alpha", "variance|beta"):
                index = parameter.findData(value)
                self.assertGreaterEqual(index, 0)
                parameter.setCurrentIndex(index)
                self.wait_for_plot(widget)
                self.assertEqual(label.text(), parameter.currentText())
                self.assertEqual(tab["figure"].axes[0].get_xlabel(), parameter.currentText())

            label.setText("Custom X")
            parameter.setCurrentIndex(parameter.findData("variance|alpha"))
            self.wait_for_plot(widget)
            self.assertEqual(label.text(), "Custom X")
            self.assertEqual(tab["figure"].axes[0].get_xlabel(), "Custom X")

            for other in widget.feature_tabs.values():
                toolbar = other["page"].findChild(QToolBar)
                self.assertIsNotNone(toolbar)
                self.assertEqual([a.text() for a in toolbar.actions()], ["Export…", "Reset view", "Report stats"])
                self.assertTrue(all(not a.icon().isNull() for a in toolbar.actions()))
                self.assertIs(toolbar.widgetForAction(toolbar.actions()[0]), other["export_button"])
            with patch.object(QMessageBox, "information") as unavailable:
                tab["report_action"].trigger()
                unavailable.assert_called_once_with(widget, "Report stats", "Statistics are unavailable for this plot type.")
            parameter.setCurrentIndex(parameter.findData("variance|beta"))
            widget._select_channels(tab["channel_table"], [1])
            controls["marker_size"]["control"].setValue(60)
            controls["show_line"]["control"].setChecked(False)
            controls["ylim"]["control"][1].setText("10")
            other_config = deepcopy(state["plot_feature_configs"]["variance"])
            toolbar = tab["page"].findChild(QToolBar)
            toolbar.widgetForAction(toolbar.actions()[1]).click()
            self.wait_for_plot(widget)
            config = state["plot_feature_configs"]["mean"]
            self.assertEqual(state["plot_feature_configs"]["variance"], other_config)
            self.assertEqual(config["selected_channels"], [1])
            self.assertEqual(config["selected_band"], "alpha")
            self.assertEqual(config["plot_type"], "scatter")
            self.assertEqual(config["visualization"]["x_feature"], "variance|beta")
            self.assertEqual(config["visualization"]["marker_size"], 30)
            self.assertTrue(config["visualization"]["show_line"])
            self.assertEqual(config["visualization"]["ylim"], [None, None])
            x_parameter = tab["dynamic_controls"]["x_feature"]["control"]
            self.assertEqual(tab["figure"].axes[0].get_xlabel(), x_parameter.currentText())

    def test_global_graph_violin_and_scatter(self):
        from medusa_analyzer.graph_metrics import GRAPH_METRICS
        path = Path(visualization_module.__file__).parents[1] / "defaults.json"
        defaults = json.loads(path.read_text(encoding="utf-8"))
        with TemporaryDirectory() as folder:
            for name in ("densityplv", "efficiencyplv"):
                _write_param(Path(folder), "sub-01", "ses-01", name, "alpha", [0.3, 0.6])
            for name in ("densityaec", "efficiencyaec"):
                _write_param(Path(folder), "sub-01", "ses-01", name, "alpha", [0.1, 0.3])
            state = {
                "derivatives_path": folder, "analysis_mode": "within",
                "plot_selected_features": ["density", "efficiency"], "plot_selected_subjects": ["sub-01"],
                "channel_names": ["Fz", "Cz"],
                "groups": {"g": {"group_name": "Rest", "files": [_recording_id("ses-01")]}},
                "plot_features_config": {"experiment_id": "eeg", "preprocessing": {
                    "selected_frequency_bands": [{"id": "alpha", "title": "Alpha"}]}},
            }
            widget = PlotFeaturesVisualizationWidget({}, defaults, state)
            self.app.processEvents()
            for metric in GRAPH_METRICS:
                plots = widget._available_plots_for_feature(metric)
                self.assertEqual({p["id"] for p in plots}, {"violin", "scatter", "graph_comparison"})
            tab = widget.feature_tabs["density"]
            self.assertEqual(list(widget.feature_tabs), ["density", "efficiency"])
            source = tab["source_combo"]
            self.assertEqual([source.itemText(i) for i in range(source.count())], ["AEC", "PLV"])
            source.setCurrentIndex(source.findData("plv"))
            self.assertEqual(state["plot_feature_configs"]["density"]["selected_connectivity"], "plv")
            tab["channel_table"].clearSelection()
            for kind in ("violin", "scatter"):
                combo = tab["plot_combo"]
                combo.setCurrentIndex(combo.findData(kind))
                self.wait_for_plot(widget)
                self.assertFalse(tab["channel_table"].isEnabled())
                ax = tab["figure"].axes[0]
                self.assertTrue(ax.collections, [t.get_text() for t in ax.texts])
            self.assertAlmostEqual(ax.collections[0].get_offsets()[0, 1], 0.45)
            source.setCurrentIndex(source.findData("aec"))
            self.wait_for_plot(widget)
            self.assertAlmostEqual(tab["figure"].axes[0].collections[0].get_offsets()[0, 1], 0.2)
            combo.setCurrentIndex(combo.findData("graph_comparison"))
            self.wait_for_plot(widget)
            self.assertTrue(tab["dynamic_controls"]["show_violins"]["control"].isChecked())
            self.assertTrue(source.isHidden())
            self.assertTrue(tab["source_label"].isHidden())
            ax = tab["figure"].axes[0]
            self.assertEqual([t.get_text() for t in ax.get_xticklabels()], ["AEC", "PLV"])
            self.assertEqual([round(line.get_ydata()[0], 2) for line in ax.lines], [0.2, 0.45])
            combo.setCurrentIndex(combo.findData("violin"))
            self.assertFalse(source.isHidden())
            self.assertEqual(source.currentData(), "aec")
            widget.close()

    def test_full_network_features_hide_channels_and_ignore_saved_subsets(self):
        path = Path(visualization_module.__file__).parents[1] / "defaults.json"
        features = ["aec", "pli", "plv", "wpli"]
        state = {
            "derivatives_path": "unused", "channel_names": ["Fz", "Cz", "Pz"],
            "plot_selected_features": features + ["psd"],
            "plot_feature_configs": {key: {"selected_channels": [1]} for key in features + ["psd"]},
        }
        widget = PlotFeaturesVisualizationWidget({}, json.loads(path.read_text(encoding="utf-8")), state)
        self.addCleanup(widget.close)
        widget.show()
        for feature in features:
            tab = widget.feature_tabs[feature]
            widget.tabs.setCurrentWidget(tab["page"])
            self.assertTrue(tab["band_combo"].isVisible())
            self.assertFalse(tab["channel_table"].isVisible())
            self.assertFalse(tab["channel_note"].isVisible())
            for control in tab["page"].findChildren(QLabel) + tab["page"].findChildren(QPushButton):
                if control.text() in ("Channels", "Clear", "Select all", "Average all"):
                    self.assertFalse(control.isVisible())
            self.assertEqual(state["plot_feature_configs"][feature]["selected_channels"], [0, 1, 2])
        widget.tabs.setCurrentWidget(widget.feature_tabs["psd"]["page"])
        self.assertTrue(widget.feature_tabs["psd"]["channel_table"].isVisible())
        self.assertEqual(state["plot_feature_configs"]["psd"]["selected_channels"], [1])
        self.assertTrue(widget.can_continue())

    def test_connectivity_views(self):
        import numpy as np
        from medusa_analyzer.frontend.widgets.plots.connectivity_plot import strongest_links
        from medusa_analyzer.frontend.widgets.plots.base_plot import _connectivity_matrix

        matrix = np.array([[1, -.8, .2, .9], [-.8, 1, .4, .1],
                           [.2, .4, 1, .3], [.9, .1, .3, 1]])
        samples = np.stack([matrix, matrix * 3], axis=-1)
        np.testing.assert_allclose(_connectivity_matrix(samples, "iac", 4).values, matrix * 2)
        links = strongest_links(matrix, np.array([True, True, True, False]), 10)
        self.assertEqual(np.isfinite(links).sum(), 2)
        self.assertEqual(links[1, 0], -.8)

        path = Path(visualization_module.__file__).parents[1] / "defaults.json"
        defaults = json.loads(path.read_text(encoding="utf-8"))
        with TemporaryDirectory() as folder:
            _write_param(Path(folder), "sub-01", "ses-01", "aec", "alpha", [matrix.tolist()])
            state = {
                "derivatives_path": folder, "analysis_mode": "within",
                "plot_selected_features": ["aec"], "plot_selected_subjects": ["sub-01"],
                "channel_names": ["Fz", "Cz", "Pz", "Oz"],
                "groups": {"g": {"group_name": "Rest", "files": [_recording_id("ses-01")]}},
                "plot_features_config": {"experiment_id": "eeg", "preprocessing": {
                    "selected_frequency_bands": [{"id": "alpha", "title": "Alpha"}]}},
            }
            widget = PlotFeaturesVisualizationWidget({}, defaults, state)
            self.app.processEvents()
            tab = widget.feature_tabs["aec"]
            for feature in ("aec", "iac", "plv", "pli", "wpli"):
                plots = widget._available_plots_for_feature(feature)
                self.assertTrue({"violin", "scatter"}.isdisjoint(p["id"] for p in plots))
            for view in ("heatmap", "scalp", "circle"):
                combo = tab["plot_combo"]
                combo.setCurrentIndex(combo.findData("connectivity_" + view))
                tab["dynamic_controls"]["keep_percent"]["control"].setValue(10)
                tab["dynamic_controls"]["colormap"]["control"].setCurrentText("plasma")
                self.wait_for_plot(widget)
                tab["canvas"].draw()
                with patch.object(QMessageBox, "information") as unavailable:
                    tab["report_action"].trigger()
                    unavailable.assert_called_once()
                ax = tab["figure"].axes[0]
                self.assertEqual(ax.get_title(), "Rest", [t.get_text() for t in ax.texts])
                labels = ax.get_xticklabels() if view == "heatmap" else ax.texts
                self.assertEqual([label.get_text() for label in labels], state["channel_names"])
                self.assertTrue(all(label.get_color() != "#aaaaaa" for label in labels))

            path = Path(folder) / "network.png"
            tab["last_export"].update(dpi=120, path=str(path))
            size = tab["figure"].get_size_inches().copy()
            pixels = bytes(tab["canvas"].buffer_rgba())

            def set_size(dialog):
                width, height = dialog.findChildren(QDoubleSpinBox)
                width.setValue(6)
                height.setValue(4)
                return QDialog.DialogCode.Accepted

            with patch.object(QDialog, "exec", set_size):
                widget._export_feature_figure("aec")
            saved = QImage(str(path))
            self.assertEqual((saved.width(), saved.height()), (720, 480), tab["export_status"].text())
            np.testing.assert_array_equal(tab["figure"].get_size_inches(), size)
            tab["canvas"].draw()
            self.assertTrue(bytes(tab["canvas"].buffer_rgba()) == pixels)
            widget.close()

    def test_plot_type_combo_has_select_label(self):
        state = {
            "plot_selected_features": ["psd"],
            "channel_names": ["Fz", "Cz", "Pz"],
        }

        widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
        widget.show()
        self.app.processEvents()

        self.assertIsInstance(widget, QScrollArea)
        labels = [label.text() for label in widget.findChildren(QLabel)
            if label.objectName() == "plotTypeSelectLabel"]
        self.assertEqual(labels, ["Select"])

    def test_channel_table_minimum_height_matches_rendered_rows(self):
        state = {
            "plot_selected_features": ["psd"],
            "channel_names": [f"Ch {index}" for index in range(24)],
        }

        widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
        widget.show()
        self.app.processEvents()

        channel_table = widget.feature_tabs["psd"]["channel_table"]
        rendered_height = channel_table.frameWidth() * 2
        if channel_table.horizontalHeader().isVisible():
            rendered_height += channel_table.horizontalHeader().height()
        rendered_height += sum(channel_table.rowHeight(row) for row in range(channel_table.rowCount()))

        self.assertGreaterEqual(channel_table.minimumHeight(), rendered_height)

    def test_relative_band_power_uses_named_bands_from_feature_params(self):
        state = {
            "plot_selected_features": ["relative_band_power"],
            "channel_names": ["Fz", "Cz", "Pz"],
            "plot_features_config": {
                "experiment_id": "eeg",
                "preprocessing": {
                    "selected_frequency_bands": [
                        {"id": "broadband", "title": "Broadband", "low_cut": 0.5, "high_cut": 45.0},
                    ],
                },
                "feature_params": {
                    "relative_band_power": {
                        "selected_frequency_bands": [
                            {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                            {"id": "beta", "title": "Beta", "low_cut": 13.0, "high_cut": 30.0},
                            {"id": "broadband", "title": "Broadband", "low_cut": 0.5, "high_cut": 45.0},
                        ],
                    },
                },
            },
        }

        widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
        widget.show()
        self.app.processEvents()

        band_combo = widget.feature_tabs["relative_band_power"]["band_combo"]
        self.assertEqual(band_combo.currentData(), "alpha")
        self.assertEqual([band_combo.itemData(index) for index in range(band_combo.count())], ["alpha", "beta"])

    def test_absolute_and_relative_band_power_draw_from_current_parameter_files(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            rec_1 = _recording_id("ses-01")
            rec_2 = _recording_id("ses-02")
            for subject, session, absolute_value, relative_value in [
                ("sub-01", "ses-01", [[1.0, 3.0], [5.0, 7.0]], [[0.1, 0.3], [0.5, 0.7]]),
                ("sub-02", "ses-01", [[9.0, 11.0], [13.0, 15.0]], [[0.9, 1.1], [1.3, 1.5]]),
                ("sub-01", "ses-02", [[17.0, 19.0], [21.0, 23.0]], [[1.7, 1.9], [2.1, 2.3]]),
                ("sub-02", "ses-02", [[25.0, 27.0], [29.0, 31.0]], [[2.5, 2.7], [2.9, 3.1]]),
            ]:
                _write_param(derivatives, subject, session, "absolutebandpower", "alpha", absolute_value)
                _write_param(derivatives, subject, session, "relativebandpower", "alpha", relative_value)

            state = {
                "derivatives_path": str(derivatives),
                "analysis_mode": "within",
                "plot_selected_features": ["absolute_band_power", "relative_band_power"],
                "plot_selected_subjects": ["sub-01", "sub-02"],
                "channel_names": ["Fz", "Cz"],
                "groups": {
                    "group_1": {
                        "group_name": "Condition A",
                        "group_color": "#33AA77",
                        "subjects": [],
                        "files": [rec_1, rec_2],
                    },
                },
                "plot_features_config": {
                    "experiment_id": "eeg",
                    "preprocessing": {
                        "selected_frequency_bands": [
                            {"id": "broadband", "title": "Broadband", "low_cut": 0.5, "high_cut": 45.0},
                            {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                        ],
                    },
                    "feature_params": {
                        "relative_band_power": {
                            "selected_frequency_bands": [
                                {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                            ],
                        },
                    },
                },
            }

            widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
            widget.show()
            self.app.processEvents()

            for feature_id in ("absolute_band_power", "relative_band_power"):
                widget.tabs.setCurrentWidget(widget.feature_tabs[feature_id]["page"])
                band_combo = widget.feature_tabs[feature_id]["band_combo"]
                alpha_index = band_combo.findData("alpha")
                self.assertGreaterEqual(alpha_index, 0)
                band_combo.setCurrentIndex(alpha_index)
                self.wait_for_plot(widget)

                ax = widget.feature_tabs[feature_id]["figure"].axes[0]
                self.assertGreater(len(ax.collections) + len(ax.lines), 0)
                self.assertFalse(any(text.get_text().startswith("No observations found") for text in ax.texts))

    def test_band_combo_is_filtered_to_parameter_files(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            for subject in ["sub-01", "sub-02"]:
                _write_param(derivatives, subject, "ses-01", "absolutebandpower", "alpha", [[1.0, 3.0]])
                _write_param(derivatives, subject, "ses-01", "absolutebandpower", "broadband", [[5.0, 7.0]])
                _write_param(derivatives, subject, "ses-01", "relativebandpower", "alpha", [[0.1, 0.3]])

            all_default_bands = [
                {"id": "broadband", "title": "Broadband", "low_cut": 0.5, "high_cut": 45.0},
                {"id": "delta", "title": "Delta", "low_cut": 0.5, "high_cut": 4.0},
                {"id": "theta", "title": "Theta", "low_cut": 4.0, "high_cut": 8.0},
                {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                {"id": "beta", "title": "Beta", "low_cut": 13.0, "high_cut": 30.0},
                {"id": "gamma", "title": "Gamma", "low_cut": 30.0, "high_cut": 45.0},
            ]
            state = {
                "derivatives_path": str(derivatives),
                "analysis_mode": "within",
                "plot_selected_features": ["absolute_band_power", "relative_band_power"],
                "plot_selected_subjects": ["sub-01", "sub-02"],
                "channel_names": ["Fz", "Cz"],
                "groups": {
                    "group_1": {
                        "group_name": "Condition A",
                        "group_color": "#33AA77",
                        "subjects": [],
                        "files": [_recording_id("ses-01")],
                    },
                },
                "plot_features_config": {
                    "experiment_id": "eeg",
                    "preprocessing": {"selected_frequency_bands": all_default_bands},
                    "feature_params": {
                        "relative_band_power": {"selected_frequency_bands": all_default_bands},
                    },
                },
            }

            widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
            self.addCleanup(widget.close)
            widget.show()
            self.wait_for_plot(widget)

            absolute_combo = widget.feature_tabs["absolute_band_power"]["band_combo"]
            relative_combo = widget.feature_tabs["relative_band_power"]["band_combo"]

            self.assertEqual([absolute_combo.itemData(index) for index in range(absolute_combo.count())],
                ["broadband", "alpha"])
            self.assertEqual([relative_combo.itemData(index) for index in range(relative_combo.count())], ["alpha"])

    def test_absolute_and_relative_band_power_stay_empty_without_parameter_files(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            freqs = [0.0, 5.0, 10.0, 15.0, 20.0]
            for subject in ["sub-01", "sub-02"]:
                psd = [
                    [[1.0, 1.0], [1.0, 1.0], [2.0, 2.0], [1.0, 1.0], [1.0, 1.0]],
                    [[1.0, 1.0], [1.0, 1.0], [3.0, 3.0], [1.0, 1.0], [1.0, 1.0]],
                ]
                _write_param(derivatives, subject, "ses-01", "psd", "alpha", psd, freqs)
                _write_param(derivatives, subject, "ses-01", "psd", "broadband", psd, freqs)

            state = {
                "derivatives_path": str(derivatives),
                "analysis_mode": "within",
                "plot_selected_features": ["absolute_band_power", "relative_band_power"],
                "plot_selected_subjects": ["sub-01", "sub-02"],
                "channel_names": ["Fz", "Cz"],
                "groups": {
                    "group_1": {
                        "group_name": "Condition A",
                        "group_color": "#33AA77",
                        "subjects": [],
                        "files": [_recording_id("ses-01")],
                    },
                },
                "plot_features_config": {
                    "experiment_id": "eeg",
                    "preprocessing": {
                        "selected_frequency_bands": [
                            {"id": "broadband", "title": "Broadband", "low_cut": 0.0, "high_cut": 20.0},
                            {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                        ],
                    },
                    "feature_params": {
                        "relative_band_power": {
                            "selected_frequency_bands": [
                                {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                            ],
                        },
                    },
                },
            }

            widget = PlotFeaturesVisualizationWidget({}, _defaults(), state)
            widget.show()
            self.app.processEvents()

            for feature_id in ("absolute_band_power", "relative_band_power"):
                band_combo = widget.feature_tabs[feature_id]["band_combo"]
                widget.tabs.setCurrentWidget(widget.feature_tabs[feature_id]["page"])
                self.wait_for_plot(widget)

                ax = widget.feature_tabs[feature_id]["figure"].axes[0]
                self.assertEqual(widget.feature_tabs[feature_id]["band_combo"].currentText(), "No compatible band")
                self.assertTrue(any(text.get_text().startswith("Select a band before plotting") for text in ax.texts))


if __name__ == "__main__":
    unittest.main()
