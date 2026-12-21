"""Apply a channel selection in one Qt transaction and emit at most one change."""

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtWidgets import QTableWidget


def select_channels(table: QTableWidget, channel_indices: list[int]) -> None:
    wanted = set(channel_indices)
    selection = QItemSelection()
    model = table.model()
    for row in range(table.rowCount()):
        start = None
        for column in range(table.columnCount() + 1):
            item = table.item(row, column) if column < table.columnCount() else None
            if item is not None and item.data(Qt.ItemDataRole.UserRole) in wanted:
                if start is None:
                    start = column
            elif start is not None:
                selection.select(model.index(row, start), model.index(row, column - 1))
                start = None
    table.selectionModel().select(selection, QItemSelectionModel.SelectionFlag.ClearAndSelect)
