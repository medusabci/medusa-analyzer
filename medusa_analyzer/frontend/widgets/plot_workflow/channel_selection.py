"""Build channel grids and apply selections in a single Qt transaction.

Relevant Classes and Functions:
- build_channel_table creates a grid in signal column order.
- select_channels updates the selected indices with one selection change.

MEDUSA Analyzer Dependencies:
- None
"""

from PySide6.QtCore import QItemSelection, QItemSelectionModel, Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QSizePolicy, QTableWidget, QTableWidgetItem


def build_channel_table(channels: list[str]) -> QTableWidget:
    """Create a read-only channel grid with each signal index stored in UserRole.

    Parameters
    ----------
    channels : list of str
        Channel labels in recording order.

    Returns
    -------
    QTableWidget
        Unselected grid with stretchable columns and hidden headers.
    """
    columns = 4 if len(channels) > 12 else max(1, min(3, len(channels)))
    rows = max(1, (len(channels) + columns - 1) // columns)
    table = QTableWidget(rows, columns)
    table.setProperty("role", "assignment-table")
    table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.verticalHeader().hide()
    table.horizontalHeader().hide()
    table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    for index, name in enumerate(channels):
        item = QTableWidgetItem(str(name))
        item.setData(Qt.ItemDataRole.UserRole, index)
        table.setItem(index // columns, index % columns, item)
    table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    return table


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
