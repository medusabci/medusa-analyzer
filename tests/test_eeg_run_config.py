import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from medusa_analyzer.frontend.experiments.eeg.widgets import eeg_run_experiment_widget as run
from medusa_analyzer.frontend.experiments.eeg.widgets.eeg_report_widget import EEGReportWidget


class EEGRunConfigTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.config = self.root / "derivatives" / "config.json"
        self.state = {"bids_root": folder.name, "selected_features": ["degree", "aec"],
                      "graph_sources": ["aec"], "completion_status": "incompleted"}
        self.report = EEGReportWidget({}, {}, self.state)
        self.widget = run.EEGRunExperimentWidget({"title": "EEG", "subtitle": ""}, {}, self.state)
        self.start = self.enterContext(patch.object(self.widget.runner, "start", side_effect=lambda w: w.run()))
        self.extract = self.enterContext(patch.object(run, "run_eeg_feature_extraction", return_value=None))

    def test_next_and_cancel_leave_previous_config_intact(self):
        self.assertTrue(self.report.before_next())
        self.assertFalse(self.config.parent.exists())
        self.config.parent.mkdir()
        self.config.write_bytes(b'{"selected_features": ["plv", "efficiency"]}')
        original = self.config.read_bytes()
        self.assertTrue(self.report.before_next())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.No) as prompt:
            self.widget.run_pipeline()
        prompt.assert_called_once()
        self.start.assert_not_called()
        self.assertEqual(self.config.read_bytes(), original)
        self.assertNotIn("pipeline_config_path", self.state)

    def test_run_saves_snapshot_then_marks_it_completed(self):
        initial = []

        def extract(state, progress_callback, log_callback):
            initial.append(json.loads(self.config.read_text(encoding="utf-8")))
            self.state["selected_features"].clear()
            self.state["output_derivatives_path"] = str(self.root / "elsewhere")

        self.extract.side_effect = extract
        self.widget.run_pipeline()
        self.assertEqual(len(initial), 1)
        self.assertEqual(initial[0]["completion_status"], "incompleted")
        self.assertEqual(initial[0]["pipeline_config_path"], str(self.config))
        self.assertEqual(initial[0]["selected_features"], ["degree", "aec"])
        self.assertEqual(initial[0]["graph_sources"], ["aec"])
        saved = json.loads(self.config.read_text(encoding="utf-8"))
        self.assertEqual(saved, dict(initial[0], completion_status="completed"))
        self.assertEqual(self.state["completion_status"], "completed")
        self.assertFalse(self.widget.pipeline_running)

    def test_results_without_config_can_be_kept_by_selecting_new_root(self):
        existing = self.config.parent / "parameters" / "old.json"
        existing.parent.mkdir(parents=True)
        existing.write_bytes(b"{}")
        new_root = self.root / "new"
        new_root.mkdir()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes), \
                patch.object(QFileDialog, "getExistingDirectory", return_value=str(new_root)):
            self.widget.run_pipeline()
        self.assertEqual(existing.read_bytes(), b"{}")
        self.assertFalse(self.config.exists())
        saved = json.loads((new_root / "derivatives" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["output_derivatives_path"], str(new_root / "derivatives"))
        self.assertEqual(saved["completion_status"], "completed")

    def test_failure_result_and_exception_keep_incomplete_config(self):
        for i, outcome in enumerate(({"valid": False, "errors": ["Bad data"]}, OSError("Bad input"))):
            with self.subTest(outcome=outcome):
                output = self.root / str(i) / "derivatives"
                self.state["output_derivatives_path"] = str(output)
                self.extract.side_effect = [outcome]
                self.widget.run_pipeline()
                saved = json.loads((output / "config.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["completion_status"], "incompleted")
                self.assertEqual(self.state["completion_status"], "incompleted")
                self.assertFalse(self.widget.pipeline_running)

    def test_concurrent_creation_blocks_extraction(self):
        def start(worker):
            self.config.parent.mkdir()
            self.config.write_bytes(b"another run")
            worker.run()

        self.start.side_effect = start
        self.widget.run_pipeline()
        self.extract.assert_not_called()
        self.assertEqual(self.config.read_bytes(), b"another run")
        self.assertEqual(self.state["completion_status"], "incompleted")
        self.assertFalse(self.widget.pipeline_running)

    def test_changed_config_is_not_overwritten_on_completion(self):
        def extract(*args):
            self.config.write_bytes(b"edited")

        self.extract.side_effect = extract
        self.widget.run_pipeline()
        self.assertEqual(self.config.read_bytes(), b"edited")
        self.assertIn("Configuration changed", self.widget.log_area.toPlainText())
        self.assertEqual(self.state["completion_status"], "incompleted")
