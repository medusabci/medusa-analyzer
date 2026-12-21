import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import numpy as np
import pandas as pd

from medusa.core.legacy.convert import _marks_to_events
from medusa_analyzer.backend.converter.run_conversion import _convert_medusa_to_mpl


class RecorderConversionTests(unittest.TestCase):
    def test_shared_marks_exported_relative_to_each_stream(self):
        origin = 1_740_000_000.0
        start = origin + 130000
        marks = SimpleNamespace(conditions_labels=[0, 0, 1],
                                conditions_times=[start + 1, start + 181, start + 190],
                                events_labels=[2], events_times=[start + 5])
        with self.assertWarns(UserWarning):
            events = _marks_to_events(marks, origin, True, start + 370)
        original = events.df.copy()

        def stream(offset, size):
            return SimpleNamespace(times=offset + np.arange(size), fs=1,
                                   signal=np.zeros((size, 1)),
                                   channel_set=SimpleNamespace(channels=[], sensors={}))

        streams = {"eeg": stream(130000, 371), "ecg": stream(130000.5, 370),
                   "gaze": stream(0, 48)}
        rec = SimpleNamespace(
            bids=SimpleNamespace(subject="01", task="rest", session=None,
                                 acquisition=None, run=None, participant=None),
            experiment={"kind": "recorder-marks", "time_origin": origin},
            events=events, data=streams, sidecars={name: {} for name in streams},
        )
        with TemporaryDirectory() as folder:
            _convert_medusa_to_mpl(rec, Path(folder))
            with self.assertRaises(FileExistsError):
                _convert_medusa_to_mpl(rec, Path(folder))
            root = Path(folder) / "sub-01"
            for name in streams:
                mpl = next((root / name).glob("*.mpl"))
                self.assertEqual(json.loads(mpl.read_text())["times"][0], 0)

            def rows(name):
                return pd.read_table(next((root / name).glob("*_events.tsv")))

            self.assertEqual(rows("eeg").onset.tolist(), [1, 5, 190])
            self.assertEqual(rows("eeg").duration.tolist(), [180, 0, 180])
            self.assertEqual(rows("ecg").onset.tolist(), [0.5, 4.5, 189.5])
            self.assertEqual(rows("gaze").duration.tolist(), [47, 0])
            self.assertEqual(rows("gaze").alignment_status.tolist(),
                             ["estimated_partial", "estimated"])
        pd.testing.assert_frame_equal(events.df, original)
