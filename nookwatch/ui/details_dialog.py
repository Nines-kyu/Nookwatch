"""Device details: names and where they came from, aliases, notes, first/last seen (and history)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from nookwatch.core import merge, names
from nookwatch.core.storage import DEVICE_TYPES, Device, Store, utcnow
from nookwatch.ui.history_view import HistoryView
from nookwatch.ui.merge_dialog import run_merge, run_unmerge
from nookwatch.ui.models import full_time
from nookwatch.ui.timefmt import relative_time


class DeviceDetailsDialog(QDialog):
    def __init__(self, store: Store, mac: str, parent=None, clock=utcnow):
        super().__init__(parent)
        self.store = store
        self.clock = clock
        self.history: HistoryView | None = None
        self.mac = mac
        self.changed = False  # anything saved, merged or unmerged
        self.setMinimumSize(560, 520)
        self.resize(640, 720)

        self.title = QLabel()
        self.title.setStyleSheet("font-size: 16pt; font-weight: 600;")
        self.subtitle = QLabel()
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)

        self.name = QLineEdit()
        self.auto_name = QLabel()
        self.owner = QLineEdit()
        self.type = QComboBox()
        self.type.setEditable(True)
        self.type.addItems(DEVICE_TYPES)
        self.known = QCheckBox("Known device")
        self.notes = QPlainTextEdit()
        self.notes.setMaximumHeight(90)
        form = QFormLayout()
        form.addRow("Name", self.name)
        form.addRow("Automatic name", self.auto_name)
        form.addRow("Owner", self.owner)
        form.addRow("Type", self.type)
        form.addRow("", self.known)
        form.addRow("Notes", self.notes)
        self.first_seen = QLabel()
        self.last_seen = QLabel()
        form.addRow("First seen", self.first_seen)
        form.addRow("Last seen", self.last_seen)

        # Aliases (merged MACs) and merge hints
        self.alias_list = QListWidget()
        self.alias_list.setMaximumHeight(80)
        self.unmerge_button = QPushButton("Unmerge selected")
        self.unmerge_button.clicked.connect(self.unmerge_selected)
        self.merge_button = QPushButton("Merge into...")
        self.merge_button.clicked.connect(self.merge_into)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        alias_buttons = QHBoxLayout()
        alias_buttons.addWidget(self.merge_button)
        alias_buttons.addWidget(self.unmerge_button)
        alias_buttons.addStretch(1)
        alias_layout = QVBoxLayout()
        alias_layout.addWidget(self.alias_list)
        alias_layout.addWidget(self.hint)
        alias_layout.addLayout(alias_buttons)
        self.alias_box = QGroupBox("Other MAC addresses (merged)")
        self.alias_box.setLayout(alias_layout)

        self.body = QVBoxLayout()  # history sections are added here
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.save_button = self.buttons.addButton("Save", QDialogButtonBox.ButtonRole.AcceptRole)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.title)
        layout.addWidget(self.subtitle)
        layout.addLayout(form)
        layout.addWidget(self.alias_box)
        layout.addLayout(self.body, 1)
        layout.addWidget(self.buttons)
        self.load()

    # -------------------------------------------------------------- data

    @property
    def device(self) -> Device | None:
        return self.store.device(self.mac)

    def load(self) -> None:
        d = self.device
        if d is None:
            self.reject()
            return
        self.setWindowTitle(f"Device details - {d.display_name or d.mac}")
        self.title.setText(d.display_name or d.maker or "Unnamed device")
        status = "Online" if d.online else "Offline"
        self.subtitle.setText(f"{status}  -  {d.last_ip or 'no IP'}  -  {d.mac}  -  {d.maker or 'Unknown maker'}")
        self.name.setText(d.name)
        self.name.setPlaceholderText(d.auto_name or "No name yet")
        self.auto_name.setText(f"{d.auto_name}  (from {names.label(d.auto_source)})" if d.auto_name else "none yet")
        self.owner.setText(d.owner)
        self.type.setCurrentText(d.type)
        self.known.setChecked(d.known)
        self.notes.setPlainText(d.notes)
        self.first_seen.setText(f"{relative_time(d.first_seen)}  ({full_time(d.first_seen)})")
        self.last_seen.setText(f"{relative_time(d.last_seen)}  ({full_time(d.last_seen)})")

        self.alias_list.clear()
        for a in self.store.aliases_of(self.mac):
            seen = f", last seen {relative_time(a.last_seen)} at {a.last_ip}" if a.last_seen and a.last_ip else ""
            was = a.snapshot.get("name") or a.snapshot.get("auto_name") or ""
            self.alias_list.addItem(f"{a.alias_mac}{'  (' + was + ')' if was else ''}{seen}")
            self.alias_list.item(self.alias_list.count() - 1).setData(Qt.ItemDataRole.UserRole, a.alias_mac)
        has_aliases = self.alias_list.count() > 0
        self.alias_list.setVisible(has_aliases)
        self.unmerge_button.setVisible(has_aliases)
        if has_aliases:
            self.alias_list.setCurrentRow(0)
        others = [o for o in self.store.devices() if o.mac != self.mac]
        self.merge_button.setEnabled(bool(others))
        hints = merge.suggest(d, others)
        self.hint.setText(
            "Possibly the same device as: " + ", ".join(f"{h.display_name or h.mac} ({h.mac})" for h in hints[:3])
            if hints else "")
        self.hint.setVisible(bool(hints))
        self.alias_box.setVisible(has_aliases or bool(others))
        self.show_history(d)

    def show_history(self, d: Device) -> None:
        """(Re)build the history for the device as it is now (a merge changes whose history this is)."""
        if self.history is not None:
            self.body.removeWidget(self.history)
            self.history.deleteLater()
        self.history = HistoryView(self.store, d.mac, d.first_seen, self.clock, self)
        self.body.addWidget(self.history)

    def save(self) -> None:
        self.store.update_device(
            self.mac, name=self.name.text().strip(), owner=self.owner.text().strip(),
            type=self.type.currentText().strip(), notes=self.notes.toPlainText().strip(),
            known=self.known.isChecked(),
        )
        self.changed = True
        self.accept()

    # -------------------------------------------------------------- merging

    def merge_into(self) -> None:
        target = run_merge(self, self.store, self.mac)
        if target:
            self.changed = True
            self.mac = target  # this device now lives under the target's MAC
            self.load()

    def unmerge_selected(self) -> None:
        item = self.alias_list.currentItem()
        if item is not None and run_unmerge(self, self.store, item.data(Qt.ItemDataRole.UserRole)):
            self.changed = True
            self.load()
