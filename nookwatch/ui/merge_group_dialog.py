"""Merge devices that share one name into a single device, after one explicit confirmation."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from nookwatch.core import merge
from nookwatch.core.storage import Device
from nookwatch.ui import theme
from nookwatch.ui.timefmt import relative_time

HEADERS = ["Merge", "Device", "MAC", "IP", "Status", "Last seen"]
MAC_ROLE = Qt.ItemDataRole.UserRole


class MergeGroupDialog(QDialog):
    """Pick a group of same-named devices, untick any that are really different, choose the main one, Merge."""

    def __init__(self, groups: list[list[Device]], current: list[Device] | None = None, parent=None):
        super().__init__(parent)
        self.groups = groups
        self.target_mac = ""
        self.source_macs: list[str] = []
        self.setWindowTitle("Merge devices with the same name")
        self.resize(760, 460)

        intro = QLabel(
            "These devices share a name, which usually means one device that connected with different private "
            "MACs (for example one per Wi-Fi network). The main device keeps its name, owner, known flag, notes "
            "and history; the others become aliases of it. You can unmerge later. Untick any that are really "
            "different devices.")
        intro.setWordWrap(True)
        self.group_box = QComboBox()
        for g in groups:
            self.group_box.addItem(f"{g[0].display_name}  ({len(g)} devices)")
        self.table = QTableWidget(0, len(HEADERS))
        self.table.setHorizontalHeaderLabels(HEADERS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setShowGrid(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        for col, width in enumerate((60, 170, 140, 130, 70)):
            self.table.setColumnWidth(col, width)
        self.main_box = QComboBox()
        self.warning = QLabel()
        self.warning.setWordWrap(True)
        self.warning.setStyleSheet(f"color: {theme.ACCENT};")
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.merge_button = self.buttons.addButton("Merge", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.group_box)
        layout.addWidget(self.table, 1)
        layout.addWidget(QLabel("Keep as the main device:"))
        layout.addWidget(self.main_box)
        layout.addWidget(self.warning)
        layout.addWidget(self.buttons)

        self.group_box.currentIndexChanged.connect(self._show_group)
        self.table.itemChanged.connect(self._sync)
        start = 0
        if current:
            start = next((i for i, g in enumerate(groups) if any(d.mac == current[0].mac for d in g)), 0)
        self.group_box.setCurrentIndex(start)
        self._show_group()

    # -------------------------------------------------------------- state

    def _members(self) -> list[Device]:
        return self.groups[self.group_box.currentIndex()] if self.groups else []

    def _checked(self) -> list[Device]:
        members = {d.mac: d for d in self._members()}
        return [members[self.table.item(r, 0).data(MAC_ROLE)] for r in range(self.table.rowCount())
                if self.table.item(r, 0).checkState() == Qt.CheckState.Checked]

    def _show_group(self) -> None:
        members = self._members()
        self.table.blockSignals(True)
        self.table.setRowCount(len(members))
        for r, d in enumerate(members):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked)
            check.setData(MAC_ROLE, d.mac)
            self.table.setItem(r, 0, check)
            for c, text in enumerate((d.display_name, d.mac, d.last_ip, "Online" if d.online else "Offline",
                                      relative_time(d.last_seen)), start=1):
                self.table.setItem(r, c, QTableWidgetItem(text))
        self.table.blockSignals(False)
        self._sync()

    def _sync(self) -> None:
        checked = self._checked()
        keep = self.main_box.currentData()
        self.main_box.blockSignals(True)
        self.main_box.clear()
        for d in checked:
            self.main_box.addItem(f"{d.display_name}  -  {d.mac}", d.mac)
        if checked:
            wanted = keep if any(d.mac == keep for d in checked) else merge.choose_main(checked).mac
            self.main_box.setCurrentIndex(next(i for i, d in enumerate(checked) if d.mac == wanted))
        self.main_box.blockSignals(False)
        online = sum(d.online for d in checked)
        self.warning.setText(f"{online} of these are online right now. A device doesn't normally use two MACs at "
                             "once, so they may be different devices; only merge ones that are really the same."
                             if online > 1 else "")
        self.warning.setVisible(online > 1)
        self.merge_button.setEnabled(len(checked) >= 2)
        self.merge_button.setText(f"Merge {len(checked)} devices" if len(checked) >= 2 else "Merge")

    def accept(self) -> None:
        checked = self._checked()
        if len(checked) < 2:
            return
        self.target_mac = self.main_box.currentData()
        self.source_macs = [d.mac for d in checked if d.mac != self.target_mac]
        super().accept()
