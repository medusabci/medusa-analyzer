import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import medusa_style as ms
from PySide6.QtCore import QSettings
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from medusa_analyzer.frontend import MAX_CONTENT_WIDTH
from medusa_analyzer.frontend.app import MainWindow, _analyzer_qss, _configure_theme, _load_stylesheet
from medusa_analyzer.frontend.widgets.progress_log import ProgressLog
from medusa_analyzer.frontend.widgets.selection_status import SelectionStatus


class StylesheetAssetTests(unittest.TestCase):
    def test_application_rules_extend_the_base_and_use_its_icons(self):
        for theme in ("light", "dark"):
            for style in ("modern", "presentation"):
                with self.subTest(theme=theme, style=style):
                    base = ms.qt.stylesheet(theme, style)
                    sheet = ms.qt.stylesheet(theme, style, extra_qss=_analyzer_qss())
                    self.assertTrue(sheet.startswith(base))
                    self.assertNotIn("$", sheet)
                    self.assertNotIn("moduleHint", base)
                    self.assertIn("moduleHint", sheet)
                    urls = re.findall(r'url\("([^"]+)"\)', sheet)
                    self.assertTrue(any("expand_less" in url for url in urls))
                    self.assertTrue(any("expand_more" in url for url in urls))
                    for url in set(urls):
                        self.assertTrue(Path(url).is_file(), url)


class ThemeSwitchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.settings = QSettings(str(Path(temp.name) / "settings.ini"), QSettings.Format.IniFormat)
        settings_patch = patch("medusa_analyzer.frontend.app.QSettings", return_value=self.settings)
        settings_patch.start()
        self.addCleanup(settings_patch.stop)
        self.addCleanup(self.app.setStyleSheet, self.app.styleSheet())
        self.addCleanup(self.app.setPalette, self.app.palette())
        self.addCleanup(ms.use_theme, ms.current_theme())
        self.addCleanup(self.app.setProperty, "medusaExtraQss", self.app.property("medusaExtraQss"))
        _configure_theme(self.app)

    def test_dashboard_updates_existing_pages_and_persists_choice(self):
        window = MainWindow()
        self.addCleanup(window.close)
        window.show()
        window.router.navigate("experiment:eeg")
        page = window.pages["experiment:eeg"]
        notice = page.steps[0]["widget"].status_label
        self.assertIn("load their metadata", notice.text())
        window.router.navigate("dashboard")
        hint = window.dashboard.findChild(QLabel, "moduleHint")
        title = window.dashboard.findChild(QLabel, "moduleTitle")
        self.assertEqual(ms.current_theme(), ms.DARK)
        for theme in (ms.LIGHT, ms.DARK, ms.LIGHT):
            with self.subTest(theme=theme.name):
                button = window.dashboard.findChild(QPushButton, theme.name + "ThemeButton")
                button.click()
                self.app.processEvents()
                self.assertTrue(button.isChecked())
                self.assertEqual(ms.current_theme(), theme)
                self.assertEqual(self.app.styleSheet(), _load_stylesheet())
                self.assertEqual(hint.palette().windowText().color(), QColor(theme.link))
                self.assertEqual(title.palette().windowText().color(), QColor(theme.text_primary))
                self.assertEqual(title.font().pixelSize(), 27)
                self.assertEqual(page.stepper.activeStepColor, QColor(theme.accent_primary))
                self.assertEqual(notice.palette().windowText().color(), QColor(theme.info))
                window.router.navigate("experiment:eeg")
                self.assertIs(window.pages["experiment:eeg"], page)
                window.router.navigate("dashboard")
        ms.use_theme("dark")
        _configure_theme(self.app)
        self.assertEqual(ms.current_theme(), ms.LIGHT)
        self.settings.setValue("appearance/theme", "obsolete")
        _configure_theme(self.app)
        self.assertEqual(ms.current_theme(), ms.DARK)

    def test_wide_window_centers_the_dashboard_and_workflow(self):
        window = MainWindow()
        self.addCleanup(window.close)
        window.show()
        for width in (1920, 1020, 2560):
            with self.subTest(width=width):
                window.resize(width, 800)
                window.router.navigate("dashboard")
                self.app.processEvents()
                dashboard = window.dashboard
                column = dashboard.container
                self.assertLessEqual(column.width(), MAX_CONTENT_WIDTH)
                self.assertLessEqual(abs(column.geometry().center().x() - dashboard.viewport().rect().center().x()), 1)

                window.router.navigate("experiment:eeg")
                self.app.processEvents()
                page = window.pages["experiment:eeg"]
                self.assertEqual(page.width(), width)
                self.assertEqual(page.content.width(), min(MAX_CONTENT_WIDTH, width - 68))
                self.assertLessEqual(abs(page.content.geometry().center().x() - page.rect().center().x()), 1)
                self.assertEqual(page.stepper.width(), page.content.width())
                self.assertEqual(page.stack.width(), page.content.width())
                self.assertEqual(page.next_button.geometry().right(), page.content.rect().right())

    def test_notice_and_previous_log_messages_follow_theme(self):
        notice = SelectionStatus("Select recordings")
        log = ProgressLog()
        for widget in (notice, log):
            self.addCleanup(widget.close)
            widget.show()
        log.add_message("Invalid selection", "error")
        log.add_message("Check channels", "warning")
        log.add_message("Done")
        for palette in (ms.LIGHT, ms.DARK):
            ms.use_theme(palette)
            self.app.processEvents()
            for status, color in (("ready", palette.success), ("error", palette.error), ("idle", palette.info)):
                notice.set_status(status, "Message")
                self.assertEqual(notice.palette().windowText().color(), QColor(color))
            for text, color in (("Invalid selection", palette.error), ("Check channels", palette.warning)):
                fmt = log.document().find(text).charFormat()
                self.assertEqual(fmt.foreground().color(), QColor(color))


if __name__ == "__main__":
    unittest.main()
