"""The same star as the table's Known column, as a toggle button."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QAbstractButton

from nookwatch.ui.table_view import DeviceDelegate


class StarToggle(QAbstractButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName("Known device")
        self.toggled.connect(self._retitle)
        self._retitle(False)

    def _retitle(self, known: bool) -> None:
        self.setToolTip("Known device (click to unmark)" if known else "Click to mark as known")
        self.update()

    def sizeHint(self) -> QSize:
        return QSize(30, 30)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        DeviceDelegate._paint_star(p, self.rect(), self.isChecked(), self.underMouse() or self.hasFocus())
        p.end()
