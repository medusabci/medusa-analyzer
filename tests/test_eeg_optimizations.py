import json
from itertools import combinations
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from medusa import graph
from medusa_analyzer.backend.experiments import eeg_run_pipeline as pipeline
from medusa_analyzer.graph_metrics import CONNECTIVITY_IDS, GLOBAL_METRICS, GRAPH_METRICS


class EEGOptimizationTests(unittest.TestCase):
    def test_graph_subsets_and_progress(self):
        x = np.random.default_rng(42).normal(size=(2, 128, 5))

        def check(sources, metrics, ort=True):
            events = []
            state = {"selected_features": [*sources, *metrics],
                     "feature_params": {k: {"orthogonalize": ort} for k in ("aec", "iac")}}
            result = pipeline.compute_parameters(x, 128, {"id": "alpha"}, state,
                lambda i, total, label: events.append((i, total)))
            expected = set(sources) | {f"{m}_{s}" for m in metrics for s in sources}
            self.assertEqual(set(result), expected)
            self.assertEqual(events, [(i + 1, len(expected)) for i in range(len(expected))])
            for source in sources:
                for metric in metrics:
                    shape = (2,) if metric in GLOBAL_METRICS else (2, 5)
                    self.assertEqual(result[f"{metric}_{source}"].shape, shape)
            return result

        for source in CONNECTIVITY_IDS:
            for metric in GRAPH_METRICS:
                with self.subTest(source=source, metric=metric):
                    check([source], [metric])
        for count in range(1, len(CONNECTIVITY_IDS) + 1):
            for sources in combinations(CONNECTIVITY_IDS, count):
                for ort in (False, True):
                    with self.subTest(sources=sources, ort=ort):
                        check(sources, [], ort)
                        check(sources, ["density", "path_length", "participation_coefficient"], ort)
        self.assertEqual(check([], []), {})
        with self.assertRaisesRegex(ValueError, "connectivity"):
            check([], ["degree"])

    def test_independent_graph_metrics_match_combined(self):
        x = np.random.default_rng(4).normal(size=(2, 128, 5))
        def compute(*names):
            return pipeline.compute_parameters(x, 128, {"id": "alpha"},
                                               {"selected_features": ["plv", *names]})
        combined = compute("efficiency", "path_length", "degree", "density")
        for metric in ("efficiency", "path_length", "degree", "density"):
            key = metric + "_plv"
            np.testing.assert_allclose(compute(metric)[key], combined[key])

    def test_multiscale_lz_accepts_widget_and_legacy_settings(self):
        key = "multiscale_lempel_ziv_complexity"
        x = np.random.default_rng(5).normal(size=(1, 128, 3))
        for field, scales in ((key, "[1, 3, 5]"), ("multiscale_lzc", [1, 3, 5])):
            state = {"selected_features": [key], "feature_params": {field: {"scales": scales}}}
            result = pipeline.compute_parameters(x, 128, {"id": "alpha"}, state)
            self.assertEqual(result[key].shape, (1, 3, 3))

    def test_shared_hilbert_matches_kernel(self):
        names = ["aec", "plv", "pli", "wpli"]
        state = {"selected_features": names, "feature_params": {"aec": {"orthogonalize": False}}}
        x = np.random.default_rng(42).normal(size=(3, 101, 5))
        for signal in (x, x[0], x.astype(np.float32)):
            with patch.object(pipeline.transforms, "hilbert", wraps=pipeline.transforms.hilbert) as hilbert:
                result = pipeline.compute_parameters(signal, 100, {"id": "alpha"}, state)
                self.assertEqual(hilbert.call_count, 1)
            for name in names:
                func = getattr(pipeline.connectivity, name)
                expected = func(signal, False) if name == "aec" else func(signal)
                np.testing.assert_allclose(result[name], expected, atol=2e-6)

    def test_graph_distances_and_shared_partition(self):
        w = np.random.default_rng(0).random((6, 6))
        w = w + w.T
        np.fill_diagonal(w, 0)
        with np.errstate(divide="ignore", invalid="ignore"):
            expected = graph.path_length(w.copy())[0], graph.efficiency(w.copy())[0]
        np.testing.assert_allclose(pipeline._global_distances(w), expected)
        params = {"plv": w}
        labels = np.array([1, 1, 1, 2, 2, 2])
        with patch.object(graph, "modularity", return_value=(0.3, labels)) as modularity:
            pipeline._graph_parameters(params, {"modularity", "participation_coefficient"}, ["plv"])
            modularity.assert_called_once()
        fraction = w[:, :3].sum(axis=1) / w.sum(axis=1)
        np.testing.assert_allclose(params["participation_coefficient_plv"][0], 2 * fraction * (1 - fraction))
        w[:3, 3:] = w[3:, :3] = 0
        length, efficiency = pipeline._global_distances(w)
        self.assertTrue(np.isinf(length))
        self.assertTrue(np.isfinite(efficiency))

    def test_parallel_matches_serial(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            records = []
            for i in range(2):
                path = root / f"sub-{i}_eeg.mpl"
                signal = np.random.default_rng(i).normal(size=(401, 3))
                path.write_text(json.dumps(dict(signal=signal.tolist(), fs=100, channels=["C3", "C4", "Cz"])))
                records.append(dict(path=str(path), relative_path=path.name, datatype="eeg"))
            state = dict(
                selected_recordings=records, metadata=dict(sampling_frequency=100),
                selected_features=["mean", "psd", "plv", "pli", "efficiency", "path_length"],
                preprocessing=dict(car=False, filters={}, selected_frequency_bands=[
                    dict(id="broadband", low_cut=1, high_cut=45)]),
                segmentation=dict(segmentation_strategy="window-based",
                    event_groups=[dict(base_event=None, duration_events=["full_recording"], instant_events=[])],
                    epoch_parameters=dict(duration_events=dict(duration_epoch_length_ms=1000, stride_percent=0)),
                    normalization=dict(enabled=False, mode="mean_std"),
                    thresholding=dict(enabled=False), resampling=dict(enabled=False)))
            outputs = []
            for workers in (1, 2):
                dest = root / str(workers)
                state.update(output_derivatives_path=str(dest), max_workers=workers)
                progress, errors = [], []
                with patch.object(pipeline, "_available_memory", return_value=16 << 30), patch.object(
                        pipeline.os, "cpu_count", return_value=2):
                    self.assertEqual(pipeline._worker_count(state, records), workers)
                    pipeline.run_eeg_feature_extraction(state, progress.append,
                        lambda msg, role: errors.append(msg) if role == "error" else None)
                self.assertFalse(errors, errors)
                self.assertEqual(progress, sorted(set(progress)))
                # The second recording must still report intermediate progress.
                self.assertTrue(any(60 < value < 99 for value in progress), progress)
                self.assertEqual(progress[-1], 100)
                files = {f.relative_to(dest): f.read_bytes() for f in dest.rglob("*.json")}
                # Per recording: two signals, four direct metrics and two graph metrics per source.
                self.assertEqual(len(files), 20)
                outputs.append(files)
            self.assertEqual(*outputs)
