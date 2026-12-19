import importlib
import json
import unittest
from unittest.mock import patch
from PySide6.QtGui import QImage
from pathlib import Path
from tempfile import TemporaryDirectory

from PySide6.QtWidgets import QApplication, QLabel, QScrollArea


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
        from PySide6.QtTest import QTest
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
            QTest.qWait(150)
            index = widget._data_index
            self.assertFalse(index._iac_matrices)
            self.assertIsNone(widget._iac_job)
            tab = widget.feature_tabs["iac"]
            widget.tabs.setCurrentWidget(tab["page"])
            for _ in range(50):
                QTest.qWait(20)
                if "alpha" in widget._iac_ready:
                    break
            self.assertIn("alpha", widget._iac_ready)
            self.assertFalse(index._loaded_by_path)
            matrix = next(iter(index._iac_matrices.values())).values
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
                widget._sync_feature_config("density")
                self.assertFalse(tab["channel_table"].isEnabled())
                ax = tab["figure"].axes[0]
                self.assertTrue(ax.collections, [t.get_text() for t in ax.texts])
            self.assertAlmostEqual(ax.collections[0].get_offsets()[0, 1], 0.45)
            source.setCurrentIndex(source.findData("aec"))
            self.assertAlmostEqual(tab["figure"].axes[0].collections[0].get_offsets()[0, 1], 0.2)
            combo.setCurrentIndex(combo.findData("graph_comparison"))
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
            widget._select_channels(tab["channel_table"], [0, 1, 2])
            for view in ("heatmap", "scalp", "circle"):
                combo = tab["plot_combo"]
                combo.setCurrentIndex(combo.findData("connectivity_" + view))
                tab["dynamic_controls"]["keep_percent"]["control"].setValue(10)
                tab["dynamic_controls"]["colormap"]["control"].setCurrentText("plasma")
                tab["canvas"].draw()
                ax = tab["figure"].axes[0]
                self.assertEqual(ax.get_title(), "Rest", [t.get_text() for t in ax.texts])
                if view == "heatmap":
                    self.assertEqual(ax.get_xticklabels()[-1].get_color(), "#aaaaaa")
                else:
                    self.assertEqual(ax.texts[-1].get_color(), "#aaaaaa")

            path = Path(folder) / "network.png"
            tab["last_export"].update(width=6, height=4, dpi=120, path=str(path))
            size = tab["figure"].get_size_inches().copy()
            pixels = bytes(tab["canvas"].buffer_rgba())
            dialog = visualization_module.QDialog
            with patch.object(dialog, "exec", return_value=dialog.DialogCode.Accepted):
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
                self.app.processEvents()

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
            widget.show()
            self.app.processEvents()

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
                self.app.processEvents()

                ax = widget.feature_tabs[feature_id]["figure"].axes[0]
                self.assertEqual(widget.feature_tabs[feature_id]["band_combo"].currentText(), "No compatible band")
                self.assertTrue(any(text.get_text().startswith("Select a band before plotting") for text in ax.texts))


if __name__ == "__main__":
    unittest.main()
