import threading
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QStackedWidget, QTableWidget, QTableWidgetItem, QWidget

from medusa_analyzer.backend.converter.inspect_source import discover_source_files, inspect_converter_source
from medusa_analyzer.frontend.router import Router
from medusa_analyzer.frontend.validation.bids_validator import validate_bids_dataset
from medusa_analyzer.frontend.widgets.plot_workflow.channel_selection import select_channels
from medusa_analyzer.frontend.widgets.plots.array_cache import ArrayCache
from medusa_analyzer.frontend.widgets.plots.base_plot import PreparedValue
from medusa_analyzer.frontend.worker import Worker


class AnalyzerPerformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_create_page_only_on_first_visit(self):
        router = Router(QStackedWidget())
        router.register("home", QWidget())
        factory = Mock(side_effect=QWidget)
        router.register_factory("experiment", factory)
        factory.assert_not_called()
        router.navigate("experiment")
        first = router.stack.currentWidget()
        router.navigate("home")
        router.navigate("experiment")
        factory.assert_called_once_with()
        self.assertIs(router.stack.currentWidget(), first)

    def test_dashboard_spinner_animates_and_blocks_duplicate_requests(self):
        from medusa_analyzer.frontend.app import MainWindow

        window = MainWindow()
        window.show()
        release = threading.Event()
        definition = window.experiments[0]

        def delayed_import(item, **kwargs):
            release.wait(timeout=3)
            return item.route

        with patch("medusa_analyzer.frontend.app.preload_experiment", side_effect=delayed_import) as preload, \
                patch.object(window.router, "navigate") as navigate:
            try:
                window.dashboard.route_requested.emit(definition.route)
                window.dashboard.route_requested.emit(definition.route)
                QTest.qWait(170)
                self.assertTrue(window.loading_overlay.isVisible())
                angle = window.loading_overlay.spinner.angle
                QTest.qWait(80)
                self.assertNotEqual(window.loading_overlay.spinner.angle, angle)
            finally:
                release.set()
            for _ in range(100):
                QTest.qWait(10)
                if window._opening is None:
                    break
            preload.assert_called_once()
            navigate.assert_called_once_with(definition.route)
            self.assertTrue(window.dashboard.isEnabled())
            self.assertFalse(window.loading_overlay.spinner.timer.isActive())
        window.close()

    def test_progress_only_emits_changed_percentages(self):
        def compute(progress_callback, log_callback):
            for value in (0, 0, 1, 1, 50, 50, 100):
                progress_callback(value)

        worker = Worker(compute)
        progress = []
        worker.signals.progress.connect(progress.append)
        worker.run()
        self.assertEqual(progress, [0, 1, 50, 100])

    def test_select_channels_emits_one_change_even_with_a_partial_last_row(self):
        table = QTableWidget(5, 7)
        for i in range(32):
            item = QTableWidgetItem(str(i))
            item.setData(Qt.ItemDataRole.UserRole, i)
            table.setItem(i // 7, i % 7, item)
        changes = QSignalSpy(table.itemSelectionChanged)
        select_channels(table, list(range(32)))
        self.assertEqual(len(table.selectedItems()), 32)
        self.assertEqual(changes.count(), 1)
        select_channels(table, [0, 3, 31])
        self.assertEqual({item.text() for item in table.selectedItems()}, {"0", "3", "31"})
        self.assertEqual(changes.count(), 2)

    def test_cache_evicts_least_recently_used_and_skips_oversized_values(self):
        cache = ArrayCache(16)
        read = Mock(side_effect=lambda: PreparedValue(np.ones(1)))
        for key in ("a", "b", "a", "c", "a", "b"):
            cache.get_or_load(key, read)
        self.assertEqual(read.call_count, 4)
        large = Mock(side_effect=lambda: PreparedValue(np.ones(3)))
        for _ in range(2):
            self.assertEqual(cache.get_or_load("large", large).values.size, 3)
        self.assertEqual(large.call_count, 2)
        self.assertEqual(len(cache), 2)

    def test_bids_skips_derivatives_and_inherits_metadata(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "dataset_description.json").write_text("{}")
            (root / "task-rest_eeg.json").write_text('{"A":1,"B":2}')
            (root / "derivatives").mkdir()
            eeg = root / "sub-01" / "eeg"
            eeg.mkdir(parents=True)
            (eeg / "sub-01_task-rest_eeg.json").write_text('{"B":3}')
            (eeg / "sub-01_task-rest_eeg.mpl").touch()
            original = Path.rglob
            with patch.object(Path, "rglob", autospec=True, side_effect=original) as scan:
                data = validate_bids_dataset(root, raw_extensions=[".mpl"])
            scan.assert_called_once_with(eeg.parent, "*")
            self.assertEqual(data["recordings"][0]["metadata"], {"A": 1, "B": 3})

    def test_studio_discovers_all_extensions_once_and_filters_invalid_files(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            subject = root / "sub-01"
            subject.mkdir()
            recording = subject / "sub-01_task-rest_rec.json"
            recording.touch()
            second = subject / "sub-01_task-motor.rec.json"
            second.touch()
            (subject / "invalid.h5").touch()
            original = Path.rglob
            with patch.object(Path, "rglob", autospec=True, side_effect=original) as scan:
                files = discover_source_files(root, [".json", ".h5"])
            scan.assert_called_once_with(root, "*")
            self.assertEqual(len(files), 3)
            self.assertCountEqual(inspect_converter_source(files, "studio", root, Mock(), Mock()), [recording, second])

    def test_explorer_reads_in_worker_and_displays_on_gui_thread(self):
        from medusa_analyzer.frontend.experiments.explorer.widgets import explorer_explore_file_widget as explorer

        widget = explorer.ExplorerExploreFileWidget({}, {"load_data": {"allowed_extensions": [".mpl"]}}, {})
        threads = {}

        def read(path):
            threads["read"] = threading.get_ident()
            return object()

        def display(recording):
            threads["display"] = threading.get_ident()

        with patch.object(explorer.QFileDialog, "getOpenFileName", return_value=("example.mpl", "")), \
                patch.object(explorer.Recording, "load", side_effect=read), \
                patch.object(widget, "load_recording", side_effect=display):
            widget._on_load_button_clicked()
            self.assertFalse(widget.load_button.isEnabled())
            for _ in range(100):
                QTest.qWait(10)
                if widget.load_button.isEnabled():
                    break
        self.assertTrue(widget.load_button.isEnabled())
        self.assertEqual(threads["display"], threading.get_ident())
        self.assertNotEqual(threads["read"], threads["display"])
        widget.close()
