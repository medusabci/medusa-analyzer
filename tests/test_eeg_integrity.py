import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
import pandas as pd

from medusa_analyzer.backend.converter.prune_output import prune_output
from medusa_analyzer.backend.experiments import eeg_run_pipeline as pipeline


class IntegrityTests(unittest.TestCase):
    def test_repeated_blocks_and_incomplete_baseline(self):
        times = np.arange(600) / 100
        events = pd.DataFrame(dict(onset=[0., .15, 1., 2.5, 3., 4.],
                                   duration=[2., 0., 0., 0., 2., 0.],
                                   trial_type=["block", "stim", "stim", "stim", "block", "stim"]))
        state = dict(segmentation_strategy="event-based",
                     normalization=dict(enabled=True, mode="mean"),
                     epoch_parameters=dict(instant_events=dict(
                         start=-100, end=200, baseline_start=-200, baseline_end=0)),
                     event_groups=[dict(base_event="block", instant_events=["stim"], duration_events=[])])
        signal = np.column_stack([times, times ** 2])
        logs = []
        epochs, axis = pipeline.segment_signal(signal, times, 100, events, state,
                                               lambda *args: logs.append(args))
        self.assertEqual(len(logs), 1)
        np.testing.assert_array_equal(axis, np.arange(-100, 200, 10))
        actual = epochs["block"]["stim"]
        self.assertEqual(actual.shape, (2, 30, 2))
        for epoch, onset in zip(actual, [100, 400]):
            expected = signal[onset-10:onset+20] - signal[onset-20:onset].mean(axis=0)
            np.testing.assert_allclose(epoch, expected, atol=1e-12)

    def test_unique_conditions_and_existing_output(self):
        with TemporaryDirectory() as folder:
            state = {"output_derivatives_path": folder}
            def save(event, value):
                pipeline.save_outputs({"mean": [value]}, {"relative_path": "test.mpl"},
                                      "alpha", event, "parameters", state)
            for i, event in enumerate(["A-B", "A_B", ("AB", "C"), ("A", "BC")]):
                save(event, i)
            with self.assertRaises(FileExistsError):
                save("A-B", 100)
            values = [json.loads(p.read_text())["param"][0] for p in Path(folder).rglob("*.json")]
            self.assertCountEqual(values, range(4))

    def test_invalid_json_leaves_originals_untouched(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            good = root / "valid.json"
            good.write_text('{"TaskInformation":null}')
            bad = root / "invalid.json"
            bad.write_text("{")
            with self.assertRaisesRegex(ValueError, "invalid.json"):
                prune_output(root)
            self.assertEqual(good.read_text(), '{"TaskInformation":null}')
            self.assertEqual(set(root.iterdir()), {good, bad})

    def test_pruning_rolls_back_and_preserves_empty_json(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            empty = root / "empty.json"
            empty.write_text("{}")
            paths = [root / f"sub-{i}" / f"sub-{i}_task-a_eeg.json" for i in range(2)]
            for path in paths:
                path.parent.mkdir()
                path.write_text('{"fs":100}')
            unlink = Path.unlink
            def fail(path, *args, **kwargs):
                if path == paths[1]:
                    raise OSError("simulated failure")
                return unlink(path, *args, **kwargs)
            with patch.object(Path, "unlink", fail), self.assertRaises(OSError):
                prune_output(root)
            self.assertEqual(set(root.rglob("*.json")), {empty, *paths})
            self.assertTrue(all(p.read_text() == '{"fs":100}' for p in paths))
            prune_output(root)
            self.assertEqual(empty.read_text(), "{}")
            self.assertEqual(json.loads((root / "task-a_eeg.json").read_text()), {"fs": 100})
