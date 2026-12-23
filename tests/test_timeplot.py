"""Exercise continuous EEG loading, event selection and per-recording controls.

Relevant Classes and Functions:
- TimeplotTests runs the two-step workflow on a mixed synthetic dataset.

Component Hierarchy:
test_timeplot
    TimeplotTests
        setUpClass, setUp, _discover, _wait_for, _open_page,
        test_folder_choices_and_source_events, test_missing_and_invalid_data,
        test_mixed_selection_and_independent_tabs, test_no_compatible_recording,
        test_band_filter_matches_kernel, test_page_size_and_filter_failure,
        test_pipeline_band_round_trip, test_control_tabs_and_single_export,
        test_time_arrows_follow_step_and_zoom, test_inline_figure_options,
        test_time_navigation_with_scaled_axes

MEDUSA Analyzer Dependencies:
- medusa_analyzer.backend.experiments.eeg_run_pipeline builds test outputs and filters bands.
- medusa_analyzer.backend.experiments.timeplot reads the continuous signals.
- medusa_analyzer.frontend.experiments discovers and builds the workflow.
- medusa_analyzer.frontend.experiments.timeplot.widgets.load_data scans folders.
- medusa_analyzer.frontend.utils writes the pipeline configuration.
"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
from unittest.mock import patch

import numpy as np
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from medusa.signal.frequency_filtering import FIRFilter
from medusa.widgets.time_viewer import TimeLineViewerWindow
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QGroupBox, QLabel, QPushButton, QToolBar

from medusa_analyzer.backend.experiments.eeg_run_pipeline import (
    build_output_dict, filter_eeg_band, run_eeg_feature_extraction,
)
from medusa_analyzer.backend.experiments.timeplot import load_timeplot, prepare_band
from medusa_analyzer.frontend.experiments import create_experiment_page, discover_experiments
from medusa_analyzer.frontend.experiments.timeplot.widgets.load_data import discover_recordings
from medusa_analyzer.frontend.utils import save_pipeline_config


_CALLBACKS = dict(progress_callback=lambda value: None, log_callback=lambda message, role: None)


class TimeplotTests(unittest.TestCase):
    """Use real Kernel widgets and workers with deterministic signal data."""

    @classmethod
    def setUpClass(cls) -> None:
        """Create a single Qt application and resolve the registered experiment."""
        cls.app = QApplication.instance() or QApplication([])
        cls.module = next(item for item in discover_experiments() if item.id == "timeplot")

    def setUp(self) -> None:
        """Write two EEG runs and an unsupported ECG in Analyzer output format."""
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.derivatives = self.root / "derivatives"
        self.output = self.derivatives / "preprocessed"
        self.times = np.arange(1200) / 100
        self.signal = np.sin(2 * np.pi * np.outer(self.times, [4, 10, 25]))
        self.band = dict(id="alpha", title="Alpha", low_cut=8, high_cut=13)
        self.preprocessing = dict(filters={"bandpass": dict(order=31, window="hamming")},
                                  selected_frequency_bands=[self.band, dict(id="broadband", low_cut=1, high_cut=45)])
        rows = []
        for subject, datatype in (("01", "eeg"), ("02", "ecg"), ("03", "eeg")):
            relative = Path(f"sub-{subject}/{datatype}/sub-{subject}_task-rest_{datatype}.mpl")
            path = self.output / relative.with_suffix(".json")
            path.parent.mkdir(parents=True)
            rows.append(dict(relative_path=relative.as_posix(), datatype=datatype))
            payload = build_output_dict(self.signal, self.times.tolist(), ["Fz", "Cz", "Pz"], 100)
            path.write_text(json.dumps(payload) if datatype == "eeg" else "unsupported", encoding="utf-8")
        self.config = dict(bids_root=str(self.root), selected_recordings=rows, preprocessing=self.preprocessing)
        (self.derivatives / "config.json").write_text(json.dumps(self.config), encoding="utf-8")
        self.events = self.root / "sub-01/eeg/sub-01_task-rest_events.tsv"
        self.events.parent.mkdir(parents=True)
        self.events.write_text("onset\tduration\ttrial_type\n1\t0\tcue\n2\t0.25\tcue\n", encoding="utf-8")

    def _discover(self, path: Path) -> dict:
        """Scan a user-selectable directory using the experiment settings."""
        return discover_recordings(str(path), self.module.defaults["load_data"], **_CALLBACKS)

    def _wait_for(self, condition) -> None:
        """Process queued worker signals until the requested UI state is reached."""
        deadline = monotonic() + 10
        while not condition() and monotonic() < deadline:
            QTest.qWait(20)
        self.assertTrue(condition())

    def _open_page(self):
        """Run the actual selection action with a controlled directory choice."""
        page = create_experiment_page(self.module)
        self.addCleanup(page.close)
        page.resize(1200, 800)
        page.show()
        loader = page.stack.widget(0)
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(self.root)):
            loader.action_buttons["recordings"].click()
        self._wait_for(loader.overlay.close_button.isVisible)
        loader.overlay.close_button.click()
        return page, loader, page.stack.widget(1)

    def test_folder_choices_and_source_events(self) -> None:
        """Resolve identical recording inventories and events from all entry points."""
        expected = self._discover(self.root)
        for path in (self.derivatives, self.output):
            self.assertEqual(self._discover(path), expected)
        first, ecg, last = expected["recordings"]
        self.assertEqual(ecg.datatype, "ecg")
        data = load_timeplot(first, **_CALLBACKS)
        np.testing.assert_array_equal(data.signal, self.signal)
        np.testing.assert_array_equal(data.times, self.times)
        self.assertEqual(data.events["category"].tolist(), ["cue · point", "cue · interval"])
        self.assertIsNone(load_timeplot(last, **_CALLBACKS).events)
        self.config["selected_recordings"] = []
        self.config["bids_root"] = str(self.root / "old")
        (self.derivatives / "config.json").write_text(json.dumps(self.config), encoding="utf-8")
        moved = self._discover(self.root)["recordings"]
        self.assertEqual([r.datatype for r in moved], ["eeg", "ecg", "eeg"])
        self.assertIsNotNone(load_timeplot(moved[0], **_CALLBACKS).events)

    def test_missing_and_invalid_data(self) -> None:
        """Check missing files, inconsistent sample dimensions and event timing."""
        first = self._discover(self.root)["recordings"][0]
        payload = json.loads(first.path.read_text(encoding="utf-8"))
        payload.update(times=(self.times * 1000).tolist(), time_unit="ms")
        first.path.write_text(json.dumps(payload), encoding="utf-8")
        np.testing.assert_allclose(load_timeplot(first, **_CALLBACKS).times, self.times)
        self.events.write_text("onset\tduration\ttrial_type\n2\t-1\tbad\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "duration"):
            load_timeplot(first, **_CALLBACKS)
        payload["channels"].pop()
        first.path.write_text(json.dumps(payload), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "shape"):
            load_timeplot(first, **_CALLBACKS)
        with self.assertRaisesRegex(ValueError, "derivatives"):
            self._discover(self.events.parent)

    def test_mixed_selection_and_independent_tabs(self) -> None:
        """Verify mixed selection, Kernel overlays, channel order, filtering and tab state."""
        self.assertEqual(self.module.info["category"]["id"], "plots_and_stats")
        self.assertFalse(QImage(str(self.module.icon_path)).isNull())
        page, loader, tabs = self._open_page()
        self.assertFalse(page.next_button.isEnabled())
        self.assertFalse(loader.table.item(1, 0).flags() & Qt.ItemFlag.ItemIsEnabled)
        loader.search.setText("sub-03")
        loader._set_checked(True)
        self.assertEqual(len(page.state["selected_recordings"]), 1)
        loader.search.clear()
        loader._set_checked(True)
        self.assertEqual(len(page.state["selected_recordings"]), 2)
        page.next_button.click()
        self.assertEqual(tabs.count(), 2)
        self.assertIsNone(tabs.widget(1).viewer)
        self._wait_for(tabs.widget(0).overlay.isHidden)
        viewer = tabs.widget(0).viewer
        self.assertIsInstance(viewer, TimeLineViewerWindow, tabs.widget(0).status.text())
        self.assertFalse(viewer.isWindow())
        point, interval = viewer._engine.artists["events"]
        self.assertIsInstance(point, Line2D)
        self.assertIsInstance(interval, Patch)
        marker = next(box for box in viewer.findChildren(QCheckBox) if box.text() == "cue · point")
        marker.click()
        self.assertFalse(point.get_visible())
        self.assertTrue(interval.get_visible())
        self.assertEqual(viewer._scrubber_events()[0]["duration"].tolist(), [0.25])
        viewer._shift_window(1)
        window = list(viewer._vis_window)
        viewer._gain_spin.setValue(2)
        table = viewer.channel_table
        QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=table.visualItemRect(table.item(0, 1)).center())
        self._wait_for(lambda: viewer._n_cha == 2)
        self.assertEqual(viewer._cha_labels, ["Fz", "Pz"])
        viewer.band_combo.setCurrentIndex(1)
        self._wait_for(viewer.overlay.isHidden)
        expected = filter_eeg_band(self.signal, 100, self.band, self.preprocessing)
        np.testing.assert_allclose(viewer._signals[0]["data"], expected[:, [0, 2]])
        self.assertEqual(viewer._vis_window, window)
        self.assertEqual(viewer._gain, 2)
        self.assertFalse(viewer._engine.artists["events"][0].get_visible())
        tabs.setCurrentIndex(1)
        self._wait_for(tabs.widget(1).overlay.isHidden)
        other = tabs.widget(1).viewer
        self.assertEqual(other._n_cha, 3)
        self.assertEqual(other.active_band, 0)
        self.assertIsNone(other._events)
        tabs.setCurrentIndex(0)
        self.assertIs(tabs.currentWidget().viewer, viewer)
        viewer.band_combo.setCurrentIndex(0)
        np.testing.assert_allclose(viewer._signals[0]["data"], self.signal[:, [0, 2]])
        page.back_button.click()
        loader.table.item(2, 0).setCheckState(Qt.CheckState.Unchecked)
        page.next_button.click()
        self.assertEqual(tabs.count(), 1)
        self.assertIs(tabs.currentWidget().viewer, viewer)

    def test_control_tabs_and_single_export(self) -> None:
        """Check the Plot Features layout and the actions of the embedded viewer."""
        page, loader, tabs = self._open_page()
        loader.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        page.next_button.click()
        self._wait_for(tabs.currentWidget().overlay.isHidden)
        viewer = tabs.currentWidget().viewer
        panel = viewer._panel
        self.assertEqual([panel.tabText(i) for i in range(panel.count())], ["General options", "Visualization"])
        general, visualization = panel.widget(0), panel.widget(1)
        for control in (viewer.band_combo, viewer.channel_table, viewer._vis_container, viewer._chan_spin):
            self.assertTrue(general.isAncestorOf(control))
        groups = [group for group in general.findChildren(QGroupBox) if "channels" in group.title().lower()]
        self.assertEqual([group.title() for group in groups], ["Channels"])
        channels = groups[0]
        self.assertFalse(channels.isAncestorOf(viewer.band_combo))
        for control in (viewer.channel_table, viewer._chan_spin, viewer._reverse_check):
            self.assertTrue(channels.isAncestorOf(control))
        buttons = channels.findChildren(QPushButton)
        self.assertTrue({"All", "Clear"}.issubset({button.text() for button in buttons}))
        viewer._chan_spin.setValue(2)
        next(button for button in buttons if button.toolTip() == "Next channels").click()
        self.assertEqual(viewer._vis_ch, [1, 3])
        next(button for button in buttons if button.toolTip() == "Previous channels").click()
        self.assertEqual(viewer._vis_ch, [0, 2])
        order = viewer._engine_labels()
        viewer._reverse_check.click()
        self.assertEqual(viewer._engine_labels(), order[::-1])
        # Kernel schedules the previous event controls for deletion after a rebuild.
        self._wait_for(lambda: len(viewer._vis_container.findChildren(QCheckBox)) == 2)
        for control in (viewer._legend_check, viewer._gain_spin, viewer._window_spin):
            self.assertTrue(visualization.isAncestorOf(control))
        self.assertNotIn("Series", [label.text() for label in panel.findChildren(QLabel)])
        self.assertEqual([box.text() for box in viewer._vis_container.findChildren(QCheckBox)],
                         ["cue · point", "cue · interval"])
        panel.setCurrentIndex(1)
        viewer._legend_check.click()
        self.assertIsNone(viewer._ax.get_legend())
        viewer._legend_check.click()
        self.assertIsNotNone(viewer._ax.get_legend())
        toolbars = viewer.findChildren(QToolBar)
        actions = [action.text() for bar in toolbars for action in bar.actions()]
        self.assertEqual(actions.count("Export…"), 1)
        self.assertEqual(actions[actions.index("Export…") + 1], "Reset view")
        self.assertNotIn(viewer._nav._actions["save_figure"], viewer._nav.actions())
        for key in ("pan", "zoom"):
            self.assertIn(viewer._nav._actions[key], viewer._nav.actions())
        for key in ("home", "configure_subplots", "edit_parameters"):
            self.assertNotIn(viewer._nav._actions[key], viewer._nav.actions())

    def test_time_arrows_follow_step_and_zoom(self) -> None:
        """Step through time with the visible toolbar actions independently of zoom history."""
        page, loader, tabs = self._open_page()
        loader.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        page.next_button.click()
        self._wait_for(tabs.currentWidget().overlay.isHidden)
        viewer = tabs.currentWidget().viewer
        viewer._window_spin.setValue(4)
        viewer._step_spin.setValue(1.5)
        back, forward = [next(a for a in viewer._nav.actions() if a.text() == name)
                         for name in ("Back", "Forward")]
        self.assertTrue(forward.isEnabled())
        self.assertFalse(back.isEnabled())
        viewer._nav.widgetForAction(forward).click()
        np.testing.assert_allclose(viewer._ax.get_xlim(), [1.5, 5.5])
        np.testing.assert_allclose(viewer._scrubber._window, [1.5, 5.5])
        viewer._nav.widgetForAction(back).click()
        np.testing.assert_allclose(viewer._ax.get_xlim(), [0, 4])
        viewer._ax.set_xlim(9, 11)
        viewer._nav.push_current()
        forward.trigger()
        np.testing.assert_allclose(viewer._vis_window, [9.99, 11.99])
        self.assertFalse(forward.isEnabled())
        back.trigger()
        np.testing.assert_allclose(viewer._ax.get_xlim(), [8.49, 10.49])
        viewer.reset_view()
        self.assertFalse(back.isEnabled())
        self.assertTrue(forward.isEnabled())

    def test_inline_figure_options(self) -> None:
        """Edit layout, axes and curves inline and verify redraws preserve the edits."""
        page, loader, tabs = self._open_page()
        loader.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        page.next_button.click()
        self._wait_for(tabs.currentWidget().overlay.isHidden)
        viewer = tabs.currentWidget().viewer
        viewer._panel.setCurrentIndex(1)
        subplot = viewer.subplot_options
        axes = viewer.axis_options
        curves = viewer.curve_options
        for title, control in (("Subplots", subplot), ("Axes", axes), ("Curves", curves)):
            viewer.options_combo.setCurrentText(title)
            self.assertTrue(viewer._panel.widget(1).isAncestorOf(control))
            self._wait_for(control.isVisible)
            self.assertFalse(control.isWindow())
        self.assertEqual(set(subplot._spinboxes), {"top", "bottom", "left", "right", "hspace", "wspace"})
        subplot._spinboxes["left"].setValue(.2)
        page.resize(1250, 850)
        self.app.processEvents()
        self.assertAlmostEqual(viewer._canvas.fig.subplotpars.left, .2)

        axes.title_edit.setText("Resting EEG")
        axes.labels["x"].setText("Elapsed (s)")
        axes.minimum["x"].setText("1")
        axes.maximum["x"].setText("4")
        axes.minimum["y"].setText("-2")
        axes.maximum["y"].setText("8")
        axes.scales["x"].setCurrentText("symlog")
        axes.auto_legend.setChecked(True)
        axes.apply()
        self.assertEqual(viewer._ax.get_title(), "Resting EEG")
        self.assertEqual(viewer._ax.get_xlabel(), "Elapsed (s)")
        self.assertEqual(viewer._ax.get_xscale(), "symlog")
        np.testing.assert_allclose(viewer._scrubber._window, [1, 4])
        self.assertEqual(viewer._window_spin.value(), 3)
        viewer.time_actions[1].trigger()
        np.testing.assert_allclose(viewer._ax.get_ylim(), [-2, 8])
        self.assertEqual(float(axes.minimum["x"].text()), 3)
        self.assertEqual(float(axes.maximum["x"].text()), 6)
        axes.maximum["x"].setText("15")
        axes.apply()
        self.assertIn("Time must", axes.status.text())
        np.testing.assert_allclose(viewer._ax.get_xlim(), [3, 6])

        curves.selector.setCurrentText("Cz")
        self.assertEqual(curves.label.text(), "Cz")
        curves.label.setText("Central")
        curves.choices["linestyle"].setCurrentText("Dashed")
        curves.choices["marker"].setCurrentText("circle")
        curves.sizes["linewidth"].setValue(2.5)
        curves.colors["color"].set_color(QColor(255, 0, 0))
        curves.apply()
        line = viewer._engine.artists["lines"][1]
        self.assertEqual(line.get_label(), "Central")
        self.assertEqual(line.get_linestyle(), "--")
        self.assertEqual(line.get_marker(), "o")
        self.assertEqual(line.get_linewidth(), 2.5)
        np.testing.assert_allclose(line.get_color(), [1, 0, 0, 1])
        self.assertIn("Central", [text.get_text() for text in viewer._ax.get_legend().get_texts()])
        viewer.channel_table.item(0, 0).setSelected(False)
        self._wait_for(lambda: viewer._n_cha == 2)
        self.assertEqual(viewer._engine.artists["lines"][0].get_label(), "Central")
        self.assertEqual(viewer._ax.get_title(), "Resting EEG")
        self.assertEqual(viewer._ax.get_xscale(), "symlog")
        self.assertAlmostEqual(viewer._canvas.fig.subplotpars.left, .2)
        viewer.band_combo.setCurrentIndex(1)
        self._wait_for(viewer.overlay.isHidden)
        self.assertEqual(viewer.active_band, 1)
        np.testing.assert_allclose(viewer._ax.get_xlim(), [3, 6])
        np.testing.assert_allclose(viewer._ax.get_ylim(), [-2, 8])
        self.assertEqual(viewer._engine.artists["lines"][0].get_label(), "Central")
        viewer.reset_view()
        reset_limits = viewer._ax.get_ylim()
        viewer._draw_selection()
        np.testing.assert_allclose(viewer._ax.get_ylim(), reset_limits)
        subplot._reset()
        self.assertFalse(subplot.manual)
        self.assertNotAlmostEqual(viewer._canvas.fig.subplotpars.left, .2)

    def test_time_navigation_with_scaled_axes(self) -> None:
        """Bound logarithmic time by the recording samples even when events start later."""
        page, loader, tabs = self._open_page()
        loader.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        page.next_button.click()
        self._wait_for(tabs.currentWidget().overlay.isHidden)
        viewer = tabs.currentWidget().viewer
        axes = viewer.axis_options
        for scale, first, last in (("log", .01, 11.99), ("logit", .01, .99), ("linear", 0, 11.99)):
            axes.scales["x"].setCurrentText(scale)
            axes.minimum["x"].setText("0.1")
            axes.maximum["x"].setText("0.6")
            axes.apply()
            np.testing.assert_allclose(viewer._ax.get_xlim(), [.1, .6])
            viewer._step_spin.setValue(20)
            viewer.time_actions[1].trigger()
            np.testing.assert_allclose(viewer._ax.get_xlim(), [last - .5, last])
            self.assertFalse(viewer.time_actions[1].isEnabled())
            viewer.reset_view()
            np.testing.assert_allclose(viewer._ax.get_xlim(), [first, first + .5])
            np.testing.assert_allclose(viewer._scrubber._window, viewer._ax.get_xlim())
            self.assertFalse(viewer.time_actions[-1].isEnabled())
            viewer._canvas.draw()
        for scale in ("logit", "log", "symlog", "linear"):
            axes.scales["y"].setCurrentText(scale)
            axes.minimum["y"].setText("0.1")
            axes.maximum["y"].setText("0.9")
            axes.apply()
            viewer.time_actions[1].trigger()
            np.testing.assert_allclose(viewer._ax.get_ylim(), [.1, .9])
            self.assertEqual(viewer._engine.artists["scale_bar"].get_visible(), scale == "linear")
            viewer._canvas.draw()

    def test_no_compatible_recording(self) -> None:
        """Keep navigation disabled when the only recording has no viewer."""
        page = create_experiment_page(self.module)
        self.addCleanup(page.close)
        loader = page.stack.widget(0)
        result = self._discover(self.root)
        result["recordings"] = [result["recordings"][1]]
        loader._loaded(result)
        loader._set_checked(True)
        self.assertFalse(loader.can_continue())
        self.assertIn("No compatible", loader.status_label.text())

    def test_band_filter_matches_kernel(self) -> None:
        """Compare normal and Nyquist cutoffs against the original FIR operation."""
        original = self.signal.copy()
        for high in (13, 50):
            expected = FIRFilter(31, [8, min(high, 50 - 1e-6)], "bandpass",
                                 window="hamming").fit_transform(self.signal.copy(), 100)
            actual = filter_eeg_band(self.signal, 100, dict(self.band, high_cut=high), self.preprocessing)
            np.testing.assert_allclose(actual, expected)
        broadband = filter_eeg_band(self.signal, 100, self.preprocessing["selected_frequency_bands"][1], {})
        self.assertFalse(np.shares_memory(self.signal, broadband))
        np.testing.assert_array_equal(broadband, original)
        np.testing.assert_array_equal(self.signal, original)

    def test_page_size_and_filter_failure(self) -> None:
        """Recover the chosen page size and keep the last valid band on filter error."""
        page, loader, tabs = self._open_page()
        loader.table.item(0, 0).setCheckState(Qt.CheckState.Checked)
        page.state["preprocessing"]["filters"]["bandpass"]["order"] = 1000
        page.next_button.click()
        self._wait_for(tabs.currentWidget().overlay.isHidden)
        viewer = tabs.currentWidget().viewer
        viewer._chan_spin.setValue(2)
        buttons = {button.text(): button for button in viewer._panel.widget(0).findChildren(QPushButton)}
        buttons["Clear"].click()
        self._wait_for(lambda: viewer._engine is None)
        viewer.channel_table.item(0, 2).setSelected(True)
        self._wait_for(lambda: viewer._n_cha == 1)
        buttons["All"].click()
        self._wait_for(lambda: viewer._n_cha == 3)
        self.assertEqual(viewer._vis_ch, [0, 2])
        viewer.band_combo.setCurrentIndex(1)
        self._wait_for(viewer.overlay.isHidden)
        self.assertEqual(viewer.band_combo.currentIndex(), 0)
        self.assertIn("Could not filter", viewer.notice.text())
        np.testing.assert_array_equal(viewer.samples, self.signal)

    def test_pipeline_band_round_trip(self) -> None:
        """Match a real pipeline's alpha epochs and find events from a custom output root."""
        row = self.config["selected_recordings"][0]
        source = self.root / row["relative_path"]
        row["path"] = str(source)
        source.write_text(json.dumps(dict(signal=self.signal.tolist(), fs=100, channels=["Fz", "Cz", "Pz"])),
                          encoding="utf-8")
        dest = self.root / "custom" / "derivatives"
        self.preprocessing["car"] = False
        self.preprocessing["filters"]["bandpass"]["enabled"] = False
        state = dict(self.config, output_derivatives_path=str(dest), selected_recordings=[row],
                     metadata=dict(sampling_frequency=100), selected_features=["mean"],
                     segmentation=dict(
                         segmentation_strategy="window-based",
                         event_groups=[dict(base_event=None, duration_events=["full_recording"], instant_events=[])],
                         epoch_parameters=dict(duration_events=dict(duration_epoch_length_ms=1000, stride_percent=0)),
                         normalization=dict(enabled=False, mode="mean_std"), thresholding=dict(enabled=False),
                         resampling=dict(enabled=False)))
        save_pipeline_config(state, dest)
        run_eeg_feature_extraction(state)
        result = self._discover(dest / "preprocessed")
        data = load_timeplot(result["recordings"][0], **_CALLBACKS)
        self.assertEqual(data.events["onset"].tolist(), [1, 2])
        filtered = prepare_band(data, self.band, result["preprocessing"], **_CALLBACKS)
        segmented = next((dest / "segmented").rglob("*band-alpha*.json"))
        epochs = json.loads(segmented.read_text(encoding="utf-8"))["signal"]
        np.testing.assert_allclose(filtered.reshape(12, 100, 3), epochs)
