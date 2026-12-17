"""Import device names from text copied out of the router's DHCP client list."""

from __future__ import annotations

import logging

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QBrush, QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from nookwatch.core import importer
from nookwatch.core.storage import Store
from nookwatch.ui import theme

log = logging.getLogger(__name__)

HEADERS = ["Result", "Device", "Name from the list", "Note"]
STATUS_TEXT = {importer.NEW: "New", importer.CHANGED: "Changed", importer.SKIP: "Skip"}
PREVIEW_DELAY_MS = 250

INTRO = (
    "Open your router's list of connected devices (DHCP clients), select the table, copy it and paste it here. "
    "Any rough format works: each device needs a name plus its IP and/or MAC address. "
    "Nothing is sent anywhere and no router login is needed."
)


class ImportNamesDialog(QDialog):
    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        self.applied = 0
        self.rows: list[importer.PreviewRow] = []
        self.setWindowTitle("Import device names")
        self.resize(820, 600)

        intro = QLabel(INTRO)
        intro.setWordWrap(True)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Paste the router's device list here...")
        self.text.setMaximumHeight(170)
        self.file_button = QPushButton("Open CSV or text file...")
        self.file_button.clicked.connect(self.choose_file)
        self.summary = QLabel()

        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setColumnWidth(0, 80)
        self.table.setColumnWidth(1, 270)
        self.table.setColumnWidth(2, 200)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.apply_button = self.buttons.addButton("Apply names", QDialogButtonBox.ButtonRole.AcceptRole)
        self.apply_button.setEnabled(False)
        self.buttons.accepted.connect(self.apply)
        self.buttons.rejected.connect(self.reject)

        top = QHBoxLayout()
        top.addWidget(self.file_button)
        top.addStretch(1)
        top.addWidget(self.summary)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.text)
        layout.addLayout(top)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.buttons)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PREVIEW_DELAY_MS)
        self._timer.timeout.connect(self.refresh_preview)
        self.text.textChanged.connect(self._timer.start)

    # -------------------------------------------------------------- input

    def choose_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Open device list", "", "CSV or text (*.csv *.txt *.tsv);;All files (*)")
        if path:
            self.load_file(path)

    def load_file(self, path: str) -> bool:
        try:
            self.text.setPlainText(importer.read_file(path))
        except OSError as exc:
            log.warning("Could not read %s: %s", path, exc)
            self.summary.setText(f"Could not read the file: {exc}")
            return False
        self.refresh_preview()
        return True

    def entries(self) -> list[importer.ImportEntry]:
        return importer.parse_csv(self.text.toPlainText())

    # -------------------------------------------------------------- preview

    def refresh_preview(self) -> None:
        self._timer.stop()
        entries = self.entries()
        self.rows = importer.preview(entries, self.store.devices(), self.store.aliases())
        self.table.setRowCount(len(self.rows))
        muted = QBrush(QColor(theme.TEXT_MUTED))
        accent = QBrush(QColor(theme.ACCENT))
        for r, row in enumerate(self.rows):
            d = row.device
            who = f"{d.last_ip}  {d.mac}" if d else " ".join(x for x in (row.entry.ip, row.entry.mac) if x)
            if d and d.display_name:
                who += f"  ({d.display_name})"
            cells = [STATUS_TEXT[row.status], who, row.entry.hostname, row.note]
            for c, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(text)
                if row.status == importer.SKIP:
                    item.setForeground(muted)
                elif c == 0:
                    item.setForeground(accent)
                self.table.setItem(r, c, item)
        counts = {s: sum(1 for r in self.rows if r.status == s) for s in STATUS_TEXT}
        if not self.text.toPlainText().strip():
            self.summary.setText("")
        elif not entries:
            self.summary.setText("No hostname with an IP or MAC address found in that text")
        else:
            self.summary.setText(f"{counts[importer.NEW]} new, {counts[importer.CHANGED]} changed, "
                                 f"{counts[importer.SKIP]} skipped")
        self.apply_button.setEnabled(counts[importer.NEW] + counts[importer.CHANGED] > 0)

    def apply(self) -> None:
        self.refresh_preview()  # apply exactly what is shown now
        self.applied = importer.apply(self.store, self.rows)
        self.accept()
