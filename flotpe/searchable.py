"""Rule (Javier): every search/selector lets you TYPE the name to look for."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox, QCompleter


def make_searchable(cb: QComboBox) -> QComboBox:
    """Editable combo with a 'contains' completer: type part of a name to filter/jump to it."""
    cb.setEditable(True)
    cb.setInsertPolicy(QComboBox.NoInsert)
    comp = QCompleter(cb.model(), cb)
    comp.setCaseSensitivity(Qt.CaseInsensitive)
    comp.setFilterMode(Qt.MatchContains)
    comp.setCompletionMode(QCompleter.PopupCompletion)
    cb.setCompleter(comp)
    cb.lineEdit().setPlaceholderText("Type to search...")
    return cb
