import unittest

import medusa_style as ms
from PySide6.QtCore import Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

from medusa_analyzer.frontend.dashboard import DashboardPage, build_dashboard_catalog
from medusa_analyzer.frontend.experiments import discover_experiments
from medusa_analyzer.frontend.widgets.experiment_card import ExperimentCard
from medusa_analyzer.frontend.widgets.experiment_preview import ExperimentPreview


class ExperimentPreviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dashboard = DashboardPage(*build_dashboard_catalog(discover_experiments()))
        self.addCleanup(self.dashboard.close)
        self.dashboard.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        self.dashboard.resize(1200, 800)
        self.dashboard.show()
        self.app.processEvents()
        self.views = {view.experiment_id: view for view in self.dashboard.findChildren(ExperimentPreview)}

    def test_illustrations_are_static_and_follow_the_theme(self):
        self.assertEqual(set(self.views), {"eeg", "converter", "explorer", "plot_features", "plot_erp", "timeplot"})
        self.assertIsNone(self.dashboard.hero.findChild(QPushButton, "previewAnimationButton"))
        self.addCleanup(ms.use_theme, ms.current_theme())
        previous = {}
        for theme in (ms.LIGHT, ms.DARK):
            ms.use_theme(theme)
            for name, view in self.views.items():
                with self.subTest(scene=name, theme=theme.name):
                    self.dashboard.ensureWidgetVisible(view)
                    self.app.processEvents()
                    image = view.grab().toImage()
                    QTest.qWait(100)
                    self.assertEqual(view.grab().toImage(), image)
                    if name in previous:
                        self.assertNotEqual(previous[name], image)
                    previous[name] = image

    def test_previews_preserve_click_and_keyboard_activation(self):
        routes = QSignalSpy(self.dashboard.route_requested)
        for view in self.views.values():
            card = view.parentWidget().parentWidget()
            self.assertIsInstance(card, ExperimentCard)
            point = view.mapTo(card, view.rect().center())
            self.assertIsNone(card.childAt(point))
            QTest.mouseClick(card, Qt.MouseButton.LeftButton, pos=point)
            QTest.keyClick(card, Qt.Key.Key_Return)
            self.assertEqual(routes.at(routes.count() - 2), routes.at(routes.count() - 1))
        self.assertEqual(routes.count(), 2 * len(self.views))

    def test_unregistered_experiments_keep_their_icon(self):
        icon = discover_experiments()[0].icon_path
        card = ExperimentCard("Other", "Description", icon, experiment_id="other")
        self.addCleanup(card.close)
        self.assertIsNone(card.findChild(ExperimentPreview))
        self.assertFalse(card.findChild(QLabel, "moduleIcon").pixmap().isNull())


if __name__ == "__main__":
    unittest.main()
