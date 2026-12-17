"""Pick the device another one should be merged into (a phone that switched to a new private MAC, say)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core import merge
from nookwatch.core.storage import Device, Store

HINT_ROLE = Qt.ItemDataRole.UserRole + 1


def label(d: Device) -> str:
    name = d.display_name or d.maker or "Unnamed device"
    return f"{name}  -  {d.last_ip or 'no IP'}  -  {d.mac}  -  {'online' if d.online else 'offline'}"


class MergeDialog(QDialog):
    """Lists the other devices; ones that look like the same device (same name) come first as hints."""

    def __init__(self, source: Device, others: list[Device], hints: list[Device] | None = None, parent=None):
        super().__init__(parent)
        self.source = source
        self.chosen_mac = ""
        self.setWindowTitle("Merge into...")
        self.resize(640, 460)
        name = source.display_name or source.mac
        intro = QLabel(
            f"Merge {name} ({source.mac}) into the device you pick. The picked device keeps its name, owner, "
            f"known flag, notes and history; {source.mac} becomes an alias, so either MAC counts as the same "
            "device from now on. You can unmerge later."
        )
        intro.setWordWrap(True)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter by name, IP or MAC...")
        self.search.textChanged.connect(self._filter)
        self.list = QListWidget()
        hinted = {d.mac for d in hints or []}
        ordered = [d for d in others if d.mac in hinted] + [d for d in others if d.mac not in hinted]
        for d in ordered:
            item = QListWidgetItem(("Suggested (same name):  " if d.mac in hinted else "") + label(d))
            item.setData(Qt.ItemDataRole.UserRole, d.mac)
            item.setData(HINT_ROLE, " ".join([d.display_name, d.last_ip, d.mac, d.mac.replace(":", "")]).casefold())
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept())
        self.list.currentItemChanged.connect(lambda *_: self._sync())
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.merge_button = self.buttons.addButton("Merge", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(intro)
        layout.addWidget(self.search)
        layout.addWidget(self.list, 1)
        layout.addWidget(self.buttons)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._sync()

    def _filter(self, text: str) -> None:
        words = text.casefold().split()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(not all(w in item.data(HINT_ROLE) for w in words))

    def _sync(self) -> None:
        self.merge_button.setEnabled(self.list.currentItem() is not None)

    def accept(self) -> None:
        item = self.list.currentItem()
        if item is None:
            return
        self.chosen_mac = item.data(Qt.ItemDataRole.UserRole)
        super().accept()


def run_merge(parent: QWidget | None, store: Store, source_mac: str) -> str:
    """Let the user pick a target and merge. Returns the target's MAC, or '' if nothing was merged."""
    devices = store.devices()
    source = next((d for d in devices if d.mac == source_mac), None)
    others = [d for d in devices if d.mac != source_mac]
    if source is None or not others:
        return ""
    dialog = MergeDialog(source, others, merge.suggest(source, others), parent)
    chosen = dialog.chosen_mac if dialog.exec() == QDialog.DialogCode.Accepted else ""
    dialog.deleteLater()
    if chosen:
        store.merge_devices(source_mac, chosen)
    return chosen


def run_unmerge(parent: QWidget | None, store: Store, alias_mac: str, ask: bool = True) -> bool:
    if ask:
        answer = QMessageBox.question(
            parent, "Unmerge",
            f"Split {alias_mac} back out as its own device? It returns with the name and notes it had "
            "when it was merged.")
        if answer != QMessageBox.StandardButton.Yes:
            return False
    store.unmerge(alias_mac)
    return True
