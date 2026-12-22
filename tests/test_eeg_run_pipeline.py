import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

from medusa_analyzer.backend.experiments import eeg_run_pipeline


class EEGRunPipelineParameterTests(unittest.TestCase):
    def test_segment_names_with_different_separators_merge_and_warn(self):
        epochs = {"full_recording": {
            "eyes-open": np.ones((1, 3, 2)),
            "eyes_open": np.full((2, 3, 2), 2),
            "eyesopen": np.full((1, 3, 2), 3),
            "eyes-closed": np.zeros((1, 3, 2)),
        }}
        logs = []
        warnings = []
        merged = eeg_run_pipeline._merge_segment_epochs(
            epochs, lambda message, role: warnings.append((message, role)), logs, "sub-01")

        self.assertEqual(list(merged["full_recording"]), ["eyes-open", "eyes-closed"])
        np.testing.assert_array_equal(merged["full_recording"]["eyes-open"][:, 0, 0],
                                      [1, 2, 2, 3])
        self.assertEqual(eeg_run_pipeline._segment_label(("full_recording", "eyes-open")), "eyesopen")
        self.assertEqual(len(warnings), 1)
        message, role = warnings[0]
        self.assertEqual(role, "warning")
        self.assertIn("eyes_open", message)
        self.assertEqual(logs, ["[WARNING] " + message])

    def test_recording_checkpoint_resumes_partial_outputs_and_checks_events(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "sub-01_eeg.mpl"
            source.write_text("{}", encoding="utf-8")
            state = {"output_derivatives_path": str(root),
                     "metadata": {"sampling_frequency": 250}}
            recording = {"path": str(source), "relative_path": source.name, "datatype": "eeg"}
            preprocessed = root / "preprocessed.json"
            metric = root / "metric.json"

            checkpoint = eeg_run_pipeline._RecordingCheckpoint(state, recording)
            checkpoint.write_output(preprocessed, {"signal": []})

            resumed = eeg_run_pipeline._RecordingCheckpoint(state, recording)
            self.assertFalse(resumed.is_complete())
            resumed.write_output(preprocessed, {"signal": [1]})
            resumed.write_output(metric, {"param": [1]})
            resumed.complete([])

            completed = eeg_run_pipeline._RecordingCheckpoint(state, recording)
            self.assertTrue(completed.is_complete())
            metric.unlink()
            self.assertFalse(completed.is_complete())

            events_path = root / "sub-01_events.tsv"
            events_path.write_text("onset\tduration\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "input or pipeline configuration changed"):
                eeg_run_pipeline._RecordingCheckpoint(state, recording)

    def test_graph_complexity_handles_zero_diagonal_and_missing_edges(self):
        for weight in (0., 0.5):
            matrix = np.array([[0., 1., weight], [1., 0., 0.2], [weight, 0.2, 0.]])
            self.assertGreater(eeg_run_pipeline._graph_complexity(matrix), 0)

    def test_graph_outputs_round_trip_by_source_epoch_and_channel(self):
        from medusa_analyzer.graph_metrics import GRAPH_METRICS, GLOBAL_METRICS
        from medusa_analyzer.frontend.widgets.plots import PlotDataIndex

        epochs = np.random.default_rng(42).normal(size=(3, 200, 5))
        state = {"selected_features": ["plv", "iac", *sorted(GRAPH_METRICS)]}
        progress = []
        params = eeg_run_pipeline.compute_parameters(
            epochs, 250, {"id": "alpha"}, state, metric_callback=lambda *item: progress.append(item)
        )
        self.assertEqual([(i, n) for i, n, _ in progress],
                         [(i + 1, len(params)) for i in range(len(params))])
        labels = {label for _, _, label in progress}
        self.assertEqual(len(labels), len(params))
        self.assertTrue({"Efficiency (PLV)", "Efficiency (IAC)"} <= labels)
        self.assertEqual(len(params), 2 + 2 * len(GRAPH_METRICS))
        for source in ("plv", "iac"):
            for metric in GRAPH_METRICS:
                values = params[f"{metric}_{source}"]
                self.assertEqual(values.shape, (3,) if metric in GLOBAL_METRICS else (3, 5))
                self.assertTrue(np.isfinite(values).all(), (source, metric))
        np.testing.assert_allclose(np.diagonal(params["plv"], axis1=1, axis2=2), 1)
        with TemporaryDirectory() as folder:
            file = {"relative_path": "sub-01/eeg/sub-01_task-rest_eeg.mpl"}
            eeg_run_pipeline.save_outputs(params, file, "alpha", "rest", "parameters",
                                           {"output_derivatives_path": folder})
            index = PlotDataIndex.from_state({"derivatives_path": folder})
            for feature in ("degree_plv", "degree_iac", "density_plv"):
                count = 3 if feature == "density_plv" else 5
                result = index.values_for(feature, "alpha", "sub-01", "task-rest_eeg", [1], count)
                expected = params[feature] if feature == "density_plv" else params[feature][:, 1]
                self.assertEqual(len(result), 1)
                np.testing.assert_allclose(result[0].values, expected.mean())

    def test_load_events_for_recording_returns_empty_dataframe_when_missing(self):
        with TemporaryDirectory() as tmp_dir:
            recording = Path(tmp_dir) / "sub-01" / "eeg" / "sub-01_task-rest_eeg.mpl"
            recording.parent.mkdir(parents=True)
            recording.write_text("{}", encoding="utf-8")

            events = eeg_run_pipeline._load_events_for_recording(recording)

        self.assertEqual(list(events.columns), ["onset", "duration", "trial_type"])
        self.assertTrue(events.empty)

    def test_load_events_for_recording_reads_events_next_to_datatype_file(self):
        with TemporaryDirectory() as tmp_dir:
            recording = Path(tmp_dir) / "sub-01" / "eeg" / "sub-01_task-rest_eeg.mpl"
            recording.parent.mkdir(parents=True)
            recording.write_text("{}", encoding="utf-8")
            events_path = recording.parent / "sub-01_task-rest_events.tsv"
            events_path.write_text("onset\tduration\ttrial_type\n0.0\t1.0\trest\n", encoding="utf-8")

            events = eeg_run_pipeline._load_events_for_recording(recording)

        self.assertEqual(events["trial_type"].tolist(), ["rest"])

    def test_event_response_status_distinguishes_missing_empty_and_present(self):
        status, level = eeg_run_pipeline._event_response_status(
            pd.DataFrame([{"trial_type": "rest"}])
        )
        self.assertIn("response column is missing", status)
        self.assertEqual(level, "warning")

        status, level = eeg_run_pipeline._event_response_status(
            pd.DataFrame([{"trial_type": "rest", "response": ""},
                          {"trial_type": "rest", "response": np.nan}])
        )
        self.assertIn("response column is empty", status)
        self.assertEqual(level, "warning")

        status, level = eeg_run_pipeline._event_response_status(
            pd.DataFrame([{"trial_type": "rest", "response": 1}])
        )
        self.assertIn("1 non-empty value(s)", status)
        self.assertEqual(level, "")

    def test_duration_segmentation_uses_duration_normalization_key_and_returns_ms(self):
        signal = np.ones((250, 2), dtype=float)
        times = np.arange(250) / 250
        events = pd.DataFrame([{"onset": 0.0, "duration": 1.0, "trial_type": "trial"}])
        state = {
            "segmentation_strategy": "window-based",
            "event_groups": [{"base_event": None, "duration_events": ["trial"], "instant_events": []}],
            "epoch_parameters": {
                "duration_events": {"duration_epoch_length_ms": 400, "stride_percent": 0},
                "instant_events": {},
            },
            "normalization": {
                "duration": {"enabled": True, "mode": "mean_std"},
                "instant": {},
            },
        }

        def fake_segment_signal(signal_evt, segment_samples, stride, norm=None):
            self.assertEqual(segment_samples, 100)
            self.assertIsNone(stride)
            self.assertEqual(norm, "z")
            return np.ones((1, 100, 2), dtype=float)

        with patch.object(eeg_run_pipeline.segmentation, "segment_signal", side_effect=fake_segment_signal):
            epochs, times_epochs = eeg_run_pipeline.segment_signal(signal, times, 250, events, state)

        self.assertIn("full_recording", epochs)
        self.assertIn("trial", epochs["full_recording"])
        np.testing.assert_allclose(times_epochs[:3], [0.0, 4.0, 8.0])

    def test_full_recording_can_be_used_as_base_and_event(self):
        signal = np.ones((250, 2), dtype=float)
        times = np.arange(250) / 250
        events = pd.DataFrame(columns=["onset", "duration", "trial_type"])
        state = {
            "segmentation_strategy": "window-based",
            "event_groups": [{"base_event": None, "duration_events": ["full_recording"],
                              "instant_events": []}],
            "epoch_parameters": {
                "duration_events": {"duration_epoch_length_ms": 400, "stride_percent": 0},
                "instant_events": {},
            },
            "normalization": {"enabled": False, "mode": "mean_std"},
        }

        with patch.object(eeg_run_pipeline.segmentation, "segment_signal",
                          return_value=np.ones((1, 100, 2), dtype=float)):
            epochs, _ = eeg_run_pipeline.segment_signal(signal, times, 250, events, state)

        self.assertIn("full_recording", epochs)
        self.assertIn("full_recording", epochs["full_recording"])

    def test_compute_parameters_uses_current_band_power_feature_ids(self):
        epochs = np.ones((2, 8, 2), dtype=float)
        state = {
            "selected_features": ["absolute_band_power", "relative_band_power"],
            "feature_params": {
                "psd": {
                    "segment_percent": 80,
                    "overlap_percent": 50,
                    "window": "hamming",
                },
                "relative_band_power": {
                    "selected_frequency_bands": [
                        {"id": "alpha", "title": "Alpha", "low_cut": 8.0, "high_cut": 13.0},
                        {"id": "broadband", "title": "Broadband", "low_cut": 0.5, "high_cut": 45.0},
                    ],
                },
            },
        }
        broadband = {"id": "broadband", "low_cut": 0.5, "high_cut": 45.0}
        psd = np.ones((2, 4, 2), dtype=float)
        calls = []

        def fake_power_spectral_density(signal, fs, segment, overlap, window):
            self.assertEqual(signal.shape, epochs.shape)
            self.assertEqual((segment, overlap, window), (0.8, 0.5, "hamming"))
            return np.asarray([0.0, 10.0, 20.0, 30.0]), psd

        def fake_band_power(psd_value, fs, band, power_type="absolute", norm_range=None):
            calls.append((tuple(band), power_type, tuple(norm_range) if norm_range else None))
            value = 2.0 if power_type == "absolute" else 0.25
            return np.full((psd_value.shape[0], psd_value.shape[2]), value)

        with patch.object(eeg_run_pipeline.transforms, "power_spectral_density",
            side_effect=fake_power_spectral_density), patch.object(eeg_run_pipeline.spectral, "band_power",
            side_effect=fake_band_power):
            progress = []
            params = eeg_run_pipeline.compute_parameters(
                epochs, 100.0, broadband, state, metric_callback=lambda *item: progress.append(item)
            )
            self.assertEqual(progress, [(1, 2, "Relative band power"), (2, 2, "Absolute band power")])

        self.assertIn("absolute_band_power", params)
        self.assertIn("relative_band_power", params)
        self.assertEqual(set(params), {"absolute_band_power", "relative_band_power"})
        np.testing.assert_allclose(params["absolute_band_power"], np.full((2, 2), 2.0))
        self.assertEqual(len(params["relative_band_power"]), 1)
        self.assertEqual(params["relative_band_power"][0]["band"], "alpha")
        np.testing.assert_allclose(params["relative_band_power"][0]["value"], np.full((2, 2), 0.25))
        self.assertEqual(calls, [((8.0, 13.0), "relative", (0.5, 45.0)),
            ((0.5, 45.0), "absolute", None)])

    def test_save_outputs_does_not_require_saved_psd_for_band_power_only(self):
        with TemporaryDirectory() as tmp_dir:
            derivatives = Path(tmp_dir) / "derivatives"
            file = {"relative_path": "sub-01/ses-01/eeg/sub-01_ses-01_task-test_run-1_eeg.mpl"}
            state = {"output_derivatives_path": str(derivatives)}

            eeg_run_pipeline.save_outputs({"absolute_band_power": np.asarray([[1.0, 2.0]])}, file,
                "broadband", "rest", "parameters", state)

            absolute_band_power_path = (derivatives / "parameters" / file["relative_path"]).with_suffix(".json")
            absolute_band_power_path = absolute_band_power_path.with_stem(
                "sub-01_ses-01_task-test_run-1_eeg_param-absolutebandpower_band-broadband_segment-rest")
            psd_path = (derivatives / "parameters" / file["relative_path"]).with_suffix(".json")
            psd_path = psd_path.with_stem("sub-01_ses-01_task-test_run-1_eeg_param-psd_band-broadband_segment-rest")

            self.assertTrue(absolute_band_power_path.is_file())
            self.assertFalse(psd_path.is_file())


if __name__ == "__main__":
    unittest.main()
