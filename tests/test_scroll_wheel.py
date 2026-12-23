import unittest

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QScrollArea, QSlider, QSpinBox, QVBoxLayout, QWidget

from medusa_analyzer.frontend.scroll_wheel import ScrollWheelFilter


def _scroll_down(widget):
    position = widget.rect().center()
    event = QWheelEvent(
        QPointF(position), QPointF(widget.mapToGlobal(position)), QPoint(), QPoint(0, -120),
        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )
    QApplication.sendEvent(widget, event)


class ScrollWheelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.area = QScrollArea()
        self.addCleanup(self.area.close)
        self.area.resize(350, 240)
        self.area.setWidgetResizable(True)
        content = QWidget()
        self.layout = QVBoxLayout(content)
        self.layout.addStretch()
        content.setMinimumHeight(800)
        self.area.setWidget(content)
        self.area.show()
        self.app.processEvents()
        self.wheel_filter = ScrollWheelFilter(self.app)
        self.app.installEventFilter(self.wheel_filter)
        self.addCleanup(self.wheel_filter.deleteLater)
        self.addCleanup(self.app.removeEventFilter, self.wheel_filter)

    def test_scrolling_moves_page_without_changing_focused_controls(self):
        combo = QComboBox()
        combo.addItems(["First", "Second", "Third"])
        combo.setCurrentIndex(1)
        for control in (combo, QSpinBox(), QDoubleSpinBox(), QSlider(Qt.Orientation.Horizontal)):
            with self.subTest(control=type(control).__name__):
                self.layout.insertWidget(0, control)
                self.app.processEvents()
                control.setFocus()
                self.assertTrue(control.hasFocus())
                page_scroll = self.area.verticalScrollBar()
                page_scroll.setValue(0)
                get_value = combo.currentIndex if control is combo else control.value
                if control is not combo:
                    control.setValue(5)
                before = get_value()
                _scroll_down(control.lineEdit() if isinstance(control, (QSpinBox, QDoubleSpinBox)) else control)
                self.assertGreater(page_scroll.value(), 0)
                self.assertEqual(get_value(), before)

    def test_open_combo_scrolls_its_list(self):
        combo = QComboBox()
        combo.addItems([str(index) for index in range(100)])
        self.layout.insertWidget(0, combo)
        self.app.processEvents()
        combo.showPopup()
        self.addCleanup(combo.hidePopup)
        self.app.processEvents()
        view = combo.view()
        self.assertTrue(view.isVisible())
        list_scroll = view.verticalScrollBar()
        self.assertGreater(list_scroll.maximum(), 0)
        list_scroll.setValue(0)
        _scroll_down(view.viewport())
        self.assertGreater(list_scroll.value(), 0)
        self.assertEqual(self.area.verticalScrollBar().value(), 0)
        self.assertEqual(combo.currentIndex(), 0)
