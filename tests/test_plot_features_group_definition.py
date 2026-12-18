import importlib
import unittest

from PySide6.QtWidgets import QApplication


group_definition_module = importlib.import_module(
    "medusa_analyzer.frontend.experiments.plot_features.widgets.plot_features_group_definition_widget"
)
GroupDefinitionWidget = group_definition_module.GroupDefinitionWidget


def _group_colors(state: dict) -> list[str]:
    def group_index(item: tuple[str, dict]) -> int:
        return int(item[0].rsplit("_", 1)[-1])

    return [group["group_color"] for _, group in sorted(state["groups"].items(), key=group_index)]


class PlotFeaturesGroupDefinitionWidgetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_palette_is_stable_through_twenty_groups(self):
        state = {}
        widget = GroupDefinitionWidget({}, {}, state)
        self.assertEqual(_group_colors(state), ["#0072B2", "#D55E00"])
        widget.group_count.setValue(20)
        colors = _group_colors(state)
        self.assertEqual(len(set(colors)), 20)
        self.assertEqual(colors[:8], ["#0072B2", "#D55E00", "#009E73", "#CC79A7",
                                      "#E69F00", "#56B4E9", "#000000", "#F0E442"])
        widget.group_count.setValue(3)
        self.assertEqual(_group_colors(state), colors[:3])

    def test_initial_restore_keeps_saved_group_colors(self):
        state = {
            "groups": {
                "group_1": {"group_name": "A", "group_color": "#111111", "subjects": [], "files": []},
                "group_2": {"group_name": "B", "group_color": "#222222", "subjects": [], "files": []},
            },
        }

        widget = GroupDefinitionWidget({}, {"group_definition": {"default_group_count": 2}}, state)

        widget.group_count.setValue(3)
        self.assertEqual(_group_colors(state), ["#111111", "#222222", "#009E73"])


if __name__ == "__main__":
    unittest.main()
