import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from medusa_analyzer.frontend.experiments import create_experiment_page, discover_experiments
from medusa_analyzer.frontend.experiments.converter.widgets.other_database_dialog import OtherDatabaseMappingDialog


class DataLoaderErrorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.definitions = {item.id: item for item in discover_experiments()}

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.alert = self.enterContext(patch.object(QMessageBox, "critical"))

    def loader(self, name):
        page = create_experiment_page(self.definitions[name])
        page.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.addCleanup(page.close)
        page.resize(1200, 800)
        page.show()
        self.app.processEvents()
        return page.stack.currentWidget()

    def wait_until(self, ready):
        loop = QEventLoop()
        timeout = QTimer(loop)
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        timeout.start(5000)
        timer = QTimer(loop)
        timer.timeout.connect(lambda: loop.quit() if ready() else None)
        timer.start(10)
        loop.exec()
        timer.stop()
        timeout.stop()
        loop.deleteLater()
        self.assertTrue(ready(), "Loader did not finish")

    def load_plot(self, widget, path, error=None):
        widget._load_derivatives_folder(path)
        self.wait_until(lambda: not widget.loading_derivatives)
        self.assertTrue(widget.overlay.isHidden())
        self.assertTrue(widget.browse_button.isEnabled())
        self.assertTrue(widget.status_label.isVisible())
        self.assertEqual(widget.can_continue(), error is None, widget.status_label.text())
        if error:
            self.assertEqual(widget.status_label.property("status"), "error")
            self.assertIn(error, widget.status_label.text())
            self.assertNotIn(widget.data_files_state_key(), widget.state)
            self.assertEqual(widget.state["input_data"], [])
            self.assertTrue(widget.metadata_panel.isHidden())
        else:
            self.assertEqual(widget.status_label.property("status"), "ready")
            self.assertTrue(widget.metadata_panel.isVisible())

    def test_plot_loaders_reject_bad_inputs_and_recover(self):
        for name in ("plot_features", "plot_erp"):
            with self.subTest(name=name):
                widget = self.loader(name)
                root = self.root / name
                root.mkdir()
                self.load_plot(widget, root, "derivatives")
                folder = root / "derivatives"
                folder.mkdir()
                self.load_plot(widget, folder, "config.json")
                config = folder / "config.json"
                for bad in ("{", "[]", '{"metadata":{"channel_set":"Cz"}}'):
                    config.write_text(bad)
                    self.load_plot(widget, folder, "config.json")
                metadata = {"metadata": {"channel_set": ["Cz", "Fz"]},
                            "selected_recordings": [{"subject": "01", "relative_path": "sub-01_task-rest_eeg.mpl"}]}
                if name == "plot_features":
                    metadata["selected_features"] = ["mean"]
                config.write_text(json.dumps(metadata))
                params = folder / "parameters"
                epochs = folder / "segmented"
                params.mkdir()
                epochs.mkdir()
                parameter = params / "sub-01_task-rest_eeg_param-mean_band-alpha_segment-rest.json"
                epoch = epochs / "sub-01_task-rest_eeg_band-alpha_segment-rest.json"
                if name == "plot_features":
                    self.load_plot(widget, root, "parameters")
                    parameter.write_text("{}")
                    self.load_plot(widget, root, parameter.name)
                    parameter.write_text('{"param":[1,2]}')
                else:
                    parameter.write_text('{"param":[1,2]}')
                    self.load_plot(widget, root, "segmented")
                    epoch.write_text("{}")
                    self.load_plot(widget, root, epoch.name)
                    epoch.write_text('{"signal":[[1,2],[3,4]],"times":[0,1]}')
                self.load_plot(widget, root)
                sample = parameter if name == "plot_features" else epoch
                contents = sample.read_bytes()
                with sample.open("wb") as stream:
                    stream.write(contents[:-1])
                    stream.write(b" " * (8 * 1024**2))
                    stream.write(b', "info": "truncated')
                self.load_plot(widget, folder, "incomplete JSON")
                with sample.open("ab") as stream:
                    stream.write(b'"}')
                self.load_plot(widget, folder)
                sample.write_bytes(contents)
                self.load_plot(widget, self.root, "derivatives")
                self.load_plot(widget, folder)
                with patch.object(widget, "_show_metadata", side_effect=ValueError("Invalid metadata")):
                    self.load_plot(widget, root, "Invalid metadata")
                self.load_plot(widget, root)

    def test_bids_and_converter_invalid_directory_and_result_error(self):
        for name, action in (("eeg", "bids_dataset"), ("converter", "medusa_studio")):
            with self.subTest(name=name):
                widget = self.loader(name)
                button = widget.action_buttons[action]
                with patch.object(widget, "select_directory", return_value=str(self.root)):
                    button.click()
                    self.wait_until(button.isEnabled)
                self.assertTrue(widget.overlay.isHidden())
                self.assertFalse(widget.can_continue())
                self.assertEqual(widget.status_label.property("status"), "error")
                self.assertTrue(self.alert.called)
                self.alert.reset_mock()
                widget.overlay.start_process("Loading...")
                widget._handle_load_result({"groups": []} if name == "eeg" else {"unknown field": True})
                self.assertTrue(widget.overlay.isHidden())
                self.assertNotIn("metadata", widget.state)
                self.assertFalse(widget.can_continue())
                self.alert.assert_called_once()

    def test_converter_rejects_non_recording_json_and_accepts_a_retry(self):
        import numpy as np
        from medusa.core.data import BidsInfo, ChannelSet, Recording, Signal

        widget = self.loader("converter")
        button = widget.action_buttons["medusa_files"]
        path = self.root / "sub-01_task-rest_rec.json"
        path.write_text("{}")
        with patch.object(widget, "select_files", return_value=[str(path)]):
            button.click()
            self.wait_until(button.isEnabled)
            self.assertTrue(widget.overlay.isHidden())
            self.assertIn(path.name, widget.status_label.text())
            self.assertFalse(widget.can_continue())
            self.alert.assert_called_once()
            channels = ChannelSet().add_unipolar_eeg_channels(["Cz", "Fz"])
            rec = Recording(BidsInfo("01", task="rest"))
            rec.add_signal("eeg", Signal(np.zeros((10, 2)), fs=100, channel_set=channels))
            rec.save(str(path))
            button.click()
            self.wait_until(button.isEnabled)
            self.assertEqual(widget.status_label.property("status"), "ready", widget.status_label.text())
            self.assertEqual(widget.state["metadata"]["Total files"], 1)
            self.assertTrue(widget.overlay.close_button.isVisible())
            self.assertEqual(widget.overlay.progress.value(), 100)

    def test_other_database_scan_recovers_from_invalid_sample(self):
        dialog = OtherDatabaseMappingDialog()
        self.addCleanup(dialog.close)
        dialog.root_path = str(self.root)
        dialog.show()
        dialog._start_sample_record_scan(str(self.root / "missing.edf"))
        self.wait_until(lambda: not dialog.scan_running)
        self.assertTrue(dialog.overlay.isHidden())
        self.assertTrue(dialog.browse_record_button.isEnabled())
        self.assertFalse(dialog.apply_button.isEnabled())
        self.assertEqual(dialog.validation_status.property("status"), "error")
        self.alert.assert_called_once()

    def test_explorer_restores_button_after_invalid_file(self):
        widget = self.loader("explorer")
        path = self.root / "invalid.json"
        path.write_text("{}")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            widget.load_button.click()
            self.wait_until(widget.load_button.isEnabled)
        self.assertEqual(widget.load_button.text(), "Load Recording...")
        self.assertIsNone(widget.inspector_window)
        self.alert.assert_called_once()

    def test_worker_submission_failure_restores_plot_controls(self):
        widget = self.loader("plot_features")
        with patch.object(widget.runner.pool, "start", side_effect=RuntimeError("Could not start worker")):
            self.load_plot(widget, self.root, "Could not start worker")
