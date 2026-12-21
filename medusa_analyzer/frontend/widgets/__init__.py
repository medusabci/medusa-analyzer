"""Reusable Qt widgets loaded when first accessed."""

from importlib import import_module

_MODULES = {
    **dict.fromkeys(("FeatureItem", "FeaturesWidget"), "features"),
    **dict.fromkeys(("FilterControls", "FilterPreviewPlot", "FilterResponse"), "filtering"),
    **dict.fromkeys(("LoadDataAction", "LoadDataWidget", "WorkerCall", "load_files"), "load_data"),
    **dict.fromkeys(("BasePlot", "ERPPlot", "LinePlot", "PlotSeries", "PSDPlot", "ScatterPlot", "ViolinPlot"), "plots"),
    "ReportWidget": "report",
    **dict.fromkeys(("EditableTable", "TableColumn"), "table"),
    **dict.fromkeys(("TutorialExample", "TutorialOverlay", "TutorialStep"), "tutorial_overlay"),
    "WorkflowShell": "workflow_shell",
}

__all__ = sorted(_MODULES)


def __getattr__(name):
    if name not in _MODULES:
        raise AttributeError(name)
    value = getattr(import_module(f".{_MODULES[name]}", __name__), name)
    globals()[name] = value
    return value
