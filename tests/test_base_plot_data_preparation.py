import json
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from matplotlib.colors import to_hex
from matplotlib.figure import Figure

from medusa_analyzer.backend.experiments.group_comparison import (
    PairwiseComparison, StatisticsReport, analyze_plot_statistics, prepare_plot_statistics,
)
from medusa_analyzer.backend.experiments.group_comparison_methods import TestResult as ContrastResult
from medusa_analyzer.frontend.widgets.plots import (
    BasePlot, PlotDataIndex, PreparedGroupData, PreparedObservation, PreparedPlotData, PSDPlot, ScatterPlot, ViolinPlot,
)
from medusa_analyzer.frontend.widgets.plots import base_plot
from medusa_analyzer.frontend.widgets.plots.array_cache import ArrayCache


def _recording_id(session: str) -> str:
    return f"{session}_task-test_run-1_eeg"


def _write_param(derivatives: Path, subject: str, session: str, feature_token: str, band: str,
    value, freqs: list[float] | None = None) -> None:
    folder = derivatives / "parameters" / subject / session / "eeg"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{subject}_{session}_task-test_run-1_eeg_param-{feature_token}_band-{band}_segment-rest"
    path = folder / f"{stem}.mpl"
    payload = {"param": {"values": value, "freqs": freqs}} if freqs is not None else {
        "param": value,
        "info": feature_token,
    }
    path.write_text(json.dumps(payload), encoding="utf-8")


def _base_state(derivatives: Path, analysis_mode: str) -> dict:
    return {
        "derivatives_path": str(derivatives),
        "analysis_mode": analysis_mode,
        "channel_names": ["C1", "C2"],
    }


class BasePlotDataPreparationTests(unittest.TestCase):
    def test_channel_cache_fits_reduced_spectra_and_preserves_channel_values(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            samples = np.arange(60.).reshape(10, 3, 2)
            for sub in ("sub-01", "sub-02"):
                _write_param(path, sub, "ses-01", "psd", "alpha", samples.tolist(), [1, 2, 3])
            index = PlotDataIndex.from_state(_base_state(path, "within"))
            # Fits two reduced spectra with their frequency axes, but no raw recording.
            index._loaded_by_path = ArrayCache(144)
            with patch.object(base_plot, "_load_parameter_file", wraps=base_plot._load_parameter_file) as read:
                for channels in ([0, 1], [1], [0]):
                    for sub in ("sub-01", "sub-02"):
                        value = index.values_for("psd", "alpha", sub, _recording_id("ses-01"), channels, 2)[0]
                        np.testing.assert_allclose(value.values, samples[:, :, channels].mean(axis=(0, 2)))
                self.assertEqual(read.call_count, 2)

    def test_missing_values_still_average_channels_before_epochs(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            _write_param(path, "sub-01", "ses-01", "mean", "alpha", [[1, np.nan], [3, 9]])
            index = PlotDataIndex.from_state(_base_state(path, "within"))
            for channels, expected in (([0, 1], 3.5), ([0], 2), ([1], 9)):
                data = index.values_for("mean", "alpha", "sub-01", _recording_id("ses-01"), channels, 2)
                self.assertEqual(float(data[0].values), expected)

    def test_middle_group_keeps_its_slot_with_and_without_observations(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)
            state = _base_state(path, "within")
            state["plot_selected_subjects"] = ["sub-01", "sub-02"]
            state["groups"] = {name: {"group_name": name, "files": [_recording_id("ses-" + name)]}
                               for name in "ABC"}
            for name in "ACB":
                for i in [1, 2]:
                    _write_param(path, f"sub-0{i}", "ses-" + name, "degreeaec", "alpha", [[i, i]])
                if name == "A":
                    continue
                data = BasePlot.prepare_grouped_plot_data(state, "degree_aec", "alpha", [0])
                violin = ViolinPlot(Figure().subplots())
                violin.load_prepared_data(data)
                violin.draw()
                self.assertEqual([t.get_text() for t in violin.ax.get_xticklabels()], list("ABC"))
                self.assertEqual([t.get_text() for t in violin.ax.texts], ["No data"] if name == "C" else [])
                self.assertEqual(len(violin.ax.patches), 2 if name == "C" else 3)
                scatter = ScatterPlot(Figure().subplots())
                scatter.load_prepared_data(data, data)
                scatter.draw()
                labels = [t.get_text() for t in scatter.ax.get_legend().get_texts()]
                self.assertEqual(labels, ["A", "B (no paired data)" if name == "C" else "B", "C"])

    def test_connectivity_panel_positions(self):
        from medusa_analyzer.frontend.widgets.plots import ConnectivityPlot
        for count, cols in [(3, 3), (4, 2)]:
            fig = Figure()
            plot = ConnectivityPlot(fig.subplots(), {}, "connectivity_heatmap")
            plot.labels = ["Fz", "Cz"]
            plot.active = np.ones(2, dtype=bool)
            plot.load_data([(str(i), np.ones((2, 2))) for i in range(count)])
            plot.draw()
            for i, ax in enumerate(fig.axes[:count]):
                spec = ax.get_subplotspec()
                self.assertEqual((spec.rowspan.start, spec.colspan.start), divmod(i, cols))
                self.assertEqual(spec.get_gridspec().ncols, cols)

    def test_within_subject_observations_are_subjects_after_channel_and_recording_average(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            rec_1 = _recording_id("ses-01")
            rec_2 = _recording_id("ses-02")
            _write_param(derivatives, "sub-01", "ses-01", "absolutebandpower", "alpha", [[1.0, 3.0]])
            _write_param(derivatives, "sub-02", "ses-01", "absolutebandpower", "alpha", [[5.0, 7.0]])
            _write_param(derivatives, "sub-01", "ses-02", "absolutebandpower", "alpha", [[9.0, 11.0]])
            _write_param(derivatives, "sub-02", "ses-02", "absolutebandpower", "alpha", [[13.0, 15.0]])
            _write_param(derivatives, "sub-01", "ses-01", "absolutebandpower", "beta", [[1000.0, 1000.0]])

            state = _base_state(derivatives, "within")
            state["plot_selected_subjects"] = ["sub-01", "sub-02"]
            state["groups"] = {
                "group_1": {
                    "group_name": "Group A",
                    "group_color": "#123456",
                    "subjects": [],
                    "files": [rec_1, rec_2],
                },
            }

            prepared = BasePlot.prepare_grouped_plot_data(state, "absolute_band_power", "alpha", [0, 1])
            observations = prepared.groups[0].observations

            self.assertEqual(prepared.observation_unit, "subject")
            self.assertEqual([observation.id for observation in observations], ["sub-01", "sub-02"])
            np.testing.assert_allclose([float(observation.values) for observation in observations], [6.0, 10.0])
            self.assertEqual(prepared.colors_by_name(), {"Group A": "#123456"})

    def test_relative_band_power_averages_epochs_channels_and_subjects(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            rec_1 = _recording_id("ses-01")
            _write_param(derivatives, "sub-01", "ses-01", "relativebandpower", "alpha",
                [[0.1, 0.3], [0.5, 0.7]])
            _write_param(derivatives, "sub-02", "ses-01", "relativebandpower", "alpha",
                [[0.9, 1.1], [1.3, 1.5]])
            _write_param(derivatives, "sub-01", "ses-01", "relativebandpower", "broadband",
                [[1000.0, 1000.0]])

            state = _base_state(derivatives, "within")
            state["plot_selected_subjects"] = ["sub-01", "sub-02"]
            state["groups"] = {
                "group_1": {
                    "group_name": "Group A",
                    "group_color": "#123456",
                    "subjects": [],
                    "files": [rec_1],
                },
            }

            prepared = BasePlot.prepare_grouped_plot_data(state, "relative_band_power", "alpha", [0, 1])
            observations = prepared.groups[0].observations

            self.assertEqual([observation.id for observation in observations], ["sub-01", "sub-02"])
            np.testing.assert_allclose([float(observation.values) for observation in observations], [0.4, 1.2])

    def test_band_power_features_stay_empty_when_parameter_files_are_missing(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            rec_1 = _recording_id("ses-01")
            freqs = [0.0, 5.0, 10.0, 15.0, 20.0]
            for subject in ["sub-01", "sub-02"]:
                alpha_psd = [
                    [[1.0, 1.0], [1.0, 1.0], [2.0, 2.0], [1.0, 1.0], [1.0, 1.0]],
                    [[1.0, 1.0], [1.0, 1.0], [3.0, 3.0], [1.0, 1.0], [1.0, 1.0]],
                ]
                _write_param(derivatives, subject, "ses-01", "psd", "alpha", alpha_psd, freqs)
                _write_param(derivatives, subject, "ses-01", "psd", "broadband", alpha_psd, freqs)

            state = _base_state(derivatives, "within")
            state["plot_selected_subjects"] = ["sub-01", "sub-02"]
            state["plot_features_config"] = {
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
            }
            state["groups"] = {
                "group_1": {
                    "group_name": "Group A",
                    "group_color": "#123456",
                    "subjects": [],
                    "files": [rec_1],
                },
            }

            data_index = PlotDataIndex.from_state(state)
            absolute_data = BasePlot.prepare_grouped_plot_data(state, "absolute_band_power", "alpha", [0, 1],
                data_index)
            relative_data = BasePlot.prepare_grouped_plot_data(state, "relative_band_power", "alpha", [0, 1],
                data_index)

            self.assertFalse(absolute_data.has_observations())
            self.assertFalse(relative_data.has_observations())
            self.assertEqual(absolute_data.groups[0].observations, [])
            self.assertEqual(relative_data.groups[0].observations, [])

    def test_between_subject_observations_average_recordings_for_each_subject(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            rec_1 = _recording_id("ses-01")
            rec_2 = _recording_id("ses-02")
            _write_param(derivatives, "sub-01", "ses-01", "mean", "alpha", [[1.0, 3.0]])
            _write_param(derivatives, "sub-01", "ses-02", "mean", "alpha", [[5.0, 7.0]])
            _write_param(derivatives, "sub-02", "ses-01", "mean", "alpha", [[9.0, 11.0]])
            _write_param(derivatives, "sub-02", "ses-02", "mean", "alpha", [[13.0, 15.0]])
            _write_param(derivatives, "sub-03", "ses-01", "mean", "alpha", [[17.0, 19.0]])
            _write_param(derivatives, "sub-03", "ses-02", "mean", "alpha", [[21.0, 23.0]])
            _write_param(derivatives, "sub-04", "ses-01", "mean", "alpha", [[25.0, 27.0]])

            state = _base_state(derivatives, "between")
            state["plot_selected_recordings"] = [rec_1, rec_2]
            state["groups"] = {
                "group_1": {
                    "group_name": "Group A",
                    "group_color": "#123456",
                    "subjects": ["sub-01", "sub-02"],
                    "files": [],
                },
                "group_2": {"group_name": "Group B", "subjects": ["sub-03", "sub-04"], "files": []},
            }

            prepared = BasePlot.prepare_grouped_plot_data(state, "mean", "alpha", [0, 1])
            observations = prepared.groups[0].observations

            self.assertEqual(prepared.observation_unit, "subject")
            self.assertEqual([observation.id for observation in observations], ["sub-01", "sub-02"])
            np.testing.assert_allclose([float(observation.values) for observation in observations], [4.0, 12.0])
            preview = prepare_plot_statistics(prepared)
            self.assertEqual([group.values for group in preview.groups], [(4.0, 12.0), (20.0, 26.0)])
            self.assertAlmostEqual(analyze_plot_statistics(preview, "means").primary.effect, 15.0)

    def test_prepared_data_is_consumed_by_violin_scatter_and_psd_with_group_colors(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            rec_1 = _recording_id("ses-01")
            rec_2 = _recording_id("ses-02")
            state = _base_state(derivatives, "within")
            state["plot_selected_subjects"] = ["sub-01", "sub-02"]
            state["groups"] = {
                "group_1": {
                    "group_name": "Group A",
                    "group_color": "#123456",
                    "subjects": [],
                    "files": [rec_1, rec_2],
                },
            }

            for subject, session, mean_value, median_value in [
                ("sub-01", "ses-01", [[1.0, 3.0]], [[10.0, 12.0]]),
                ("sub-02", "ses-01", [[5.0, 7.0]], [[14.0, 16.0]]),
                ("sub-01", "ses-02", [[9.0, 11.0]], [[18.0, 20.0]]),
                ("sub-02", "ses-02", [[13.0, 15.0]], [[22.0, 24.0]]),
            ]:
                _write_param(derivatives, subject, session, "mean", "alpha", mean_value)
                _write_param(derivatives, subject, session, "median", "alpha", median_value)

            freqs = [10.0, 20.0, 30.0]
            _write_param(derivatives, "sub-01", "ses-01", "psd", "alpha",
                [[[1.0, 3.0], [2.0, 4.0], [3.0, 5.0]]], freqs)
            _write_param(derivatives, "sub-02", "ses-01", "psd", "alpha",
                [[[5.0, 7.0], [6.0, 8.0], [7.0, 9.0]]], freqs)

            data_index = PlotDataIndex.from_state(state)
            y_data = BasePlot.prepare_grouped_plot_data(state, "mean", "alpha", [0, 1], data_index)
            x_data = BasePlot.prepare_grouped_plot_data(state, "median", "alpha", [0, 1], data_index)
            psd_data = BasePlot.prepare_grouped_plot_data(state, "psd", "alpha", [0, 1], data_index)

            violin_ax = Figure().add_subplot(111)
            violin = ViolinPlot(violin_ax, {"plot_boxplot": True, "plot_strip": False})
            violin.load_prepared_data(y_data)
            violin.draw(y_data.colors_by_name())
            self.assertEqual(to_hex(violin_ax.collections[0].get_facecolor()[0]).upper(), "#123456")
            self.assertIn("#123456", {to_hex(line.get_color()).upper() for line in violin_ax.lines})

            scatter_ax = Figure().add_subplot(111)
            scatter = ScatterPlot(scatter_ax, {"marker_size": 40})
            scatter.load_prepared_data(y_data, x_data)
            scatter.draw(y_data.colors_by_name())
            np.testing.assert_allclose(scatter._points["Group A"][0], [15.0, 19.0])
            np.testing.assert_allclose(scatter._points["Group A"][1], [6.0, 10.0])
            self.assertEqual(to_hex(scatter_ax.collections[0].get_facecolor()[0]).upper(), "#123456")

            psd_ax = Figure().add_subplot(111)
            psd = PSDPlot(psd_ax, {"plot_error": True})
            psd.load_prepared_data(psd_data)
            psd.draw(psd_data.colors_by_name())
            np.testing.assert_allclose(psd._psd_data["Group A"]["mean"], [4.0, 5.0, 6.0])
            self.assertEqual(to_hex(psd_ax.lines[0].get_color()).upper(), "#123456")


class PublicationPlotTests(unittest.TestCase):
    def test_scatter_distinguishes_groups_with_identical_colors_and_constant_x(self):
        ax = Figure().subplots()
        plot = ScatterPlot(ax, {"show_line": True})
        plot._points = {str(i): (np.ones(2), np.array([i, i + 1])) for i in range(20)}
        plot.draw(dict.fromkeys(plot._points, "#0072B2"))
        self.assertEqual(len(ax.lines), 0)
        symbols = {(c.get_paths()[0].vertices.tobytes(), len(c.get_facecolors())) for c in ax.collections}
        self.assertEqual(len(symbols), 20)

    def test_violin_preserves_values_and_jitter_on_redraw(self):
        ax = Figure().subplots()
        plot = ViolinPlot(ax)
        plot._group_values = {"A": np.array([1., 2., 2., 3.]), "B": np.array([4.])}
        plot.draw()
        points = ax.collections[1].get_offsets().copy()
        np.testing.assert_array_equal(points[:, 1], plot._group_values["A"])
        plot.draw()
        np.testing.assert_array_equal(points, ax.collections[1].get_offsets())

    def test_violin_uses_only_adjusted_post_hoc_p_values(self):
        """Place lines by group ID and apply strict thresholds to the adjusted p-value."""
        groups = [
            PreparedGroupData(f"g{index}", f"Group {index}", None, [
                PreparedObservation(f"sub-{index}{subject}", np.asarray(float(index + subject)))
                for subject in range(3)
            ])
            for index in range(4)
        ]
        data = PreparedPlotData("mean", "alpha", "between", "subject", groups)
        preview = prepare_plot_statistics(data)
        pairs = (
            PairwiseComparison("g0", "g1", ContrastResult("Welch", "t", p_value=.02), .06),
            PairwiseComparison("g0", "g2", ContrastResult("Welch", "t", p_value=.008), .03),
            PairwiseComparison("g0", "g3", ContrastResult("Welch", "t", p_value=.004), .01),
            PairwiseComparison("g1", "g2", ContrastResult("Welch", "t", p_value=.001)),
            PairwiseComparison("g1", "g3", ContrastResult("Welch", "t", p_value=.002), .005),
            PairwiseComparison("g2", "g3", ContrastResult("Welch", "t", p_value=.03), .05),
        )
        report = StatisticsReport(preview, "means", .05, ContrastResult("Welch ANOVA", "F", p_value=.001), pairs)
        ax = Figure().subplots()
        plot = ViolinPlot(ax, {"plot_stats": True, "plot_boxplot": False, "plot_median_line": False})
        plot.load_prepared_data(data)
        plot.draw(report=report)
        self.assertEqual([(text.get_position()[0], text.get_text()) for text in ax.texts],
                         [(1, "*"), (2, "**"), (1.5, "*")])
        heights = []
        for line, endpoints in zip(ax.lines, ([0, 2], [1, 3], [0, 3]), strict=True):
            np.testing.assert_array_equal(line.get_xdata(), endpoints)
            start, end = line.get_ydata()
            self.assertEqual(start, end)
            self.assertGreater(start, 5)
            heights.append(start)
        self.assertTrue(heights[0] < heights[1] < heights[2] < ax.get_ylim()[1])

        plot.draw(report=replace(report, pairwise=()))
        self.assertEqual(len(ax.lines), 0)
        self.assertEqual(len(ax.texts), 0)


if __name__ == "__main__":
    unittest.main()
