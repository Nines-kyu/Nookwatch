"""Device details: names and where they came from, merged MACs, notes, first/last seen and online history.

Edits are saved with the Save button (nothing is written before); Cancel, Esc or closing the window
asks first if there are unsaved changes.
"""

from __future__ import annotations

from datetime import timedelta

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics, QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core import merge, names
from nookwatch.core.storage import DEVICE_TYPES, Device, Store, utcnow
from nookwatch.ui import theme, type_icons
from nookwatch.ui.history_view import HistoryView
from nookwatch.ui.merge_dialog import run_merge, run_unmerge
from nookwatch.ui.models import full_time
from nookwatch.ui.star_toggle import StarToggle
from nookwatch.ui.timefmt import relative_time

NOTES_LINES = 4


class DeviceDetailsDialog(QDialog):
    def __init__(self, store: Store, mac: str, parent=None, clock=utcnow, gap=None):
        super().__init__(parent)
        self.store = store
        self.mac = mac
        self.clock = clock
        self.gap = gap or timedelta(minutes=30)
        self.history: HistoryView | None = None
        self.changed = False  # anything saved, merged or unmerged
        self._loading = False

        # Header: who this is, and the merge action
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 17px; font-weight: 600;")
        self.subtitle = QLabel()
        self.subtitle.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.subtitle.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        self.merge_button = QPushButton("Merge into...")
        self.merge_button.setToolTip("Fold this device into another one (e.g. a phone that changed its private MAC)")
        self.merge_button.clicked.connect(self.merge_into)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        self.hint.setStyleSheet(f"color: {theme.ACCENT};")
        heading = QVBoxLayout()
        heading.setSpacing(2)
        heading.addWidget(self.title)
        heading.addWidget(self.subtitle)
        top = QHBoxLayout()
        top.addLayout(heading, 1)
        top.addWidget(self.merge_button, 0, Qt.AlignmentFlag.AlignTop)

        # Editable fields
        self.name = QLineEdit()
        self.auto_name = QLabel()
        self.auto_name.setStyleSheet(f"color: {theme.TEXT_MUTED};")
        self.owner = QLineEdit()
        self.type = QComboBox()
        self.type.setEditable(True)
        for text in DEVICE_TYPES:
            icon = type_icons.icon_for(text)
            self.type.addItem(icon, text) if icon else self.type.addItem(text)
        self.star = StarToggle()
        self.star_label = QLabel()
        self.star.toggled.connect(self._star_changed)
        known_row = QHBoxLayout()
        known_row.addWidget(self.star)
        known_row.addWidget(self.star_label)
        known_row.addStretch(1)
        self.notes = QPlainTextEdit()
        self.notes.setFixedHeight(QFontMetrics(self.notes.font()).lineSpacing() * NOTES_LINES + 22)
        self.first_seen = QLabel()
        self.last_seen = QLabel()
        form = QFormLayout()
        form.setVerticalSpacing(8)
        form.addRow("Name", self.name)
        form.addRow("Automatic name", self.auto_name)
        form.addRow("Owner", self.owner)
        form.addRow("Type", self.type)
        form.addRow("Known", known_row)
        form.addRow("Notes", self.notes)
        form.addRow("First seen", self.first_seen)
        form.addRow("Last seen", self.last_seen)

        # Merged MACs (only when there are some)
        self.alias_list = QListWidget()
        self.alias_list.setFixedHeight(64)
        self.alias_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.alias_list.itemSelectionChanged.connect(self._sync_unmerge)
        self.unmerge_button = QPushButton("Unmerge selected")
        self.unmerge_button.setToolTip("Select a merged MAC above to split it back out")
        self.unmerge_button.clicked.connect(self.unmerge_selected)
        alias_layout = QVBoxLayout()
        alias_layout.addWidget(self.alias_list)
        alias_layout.addWidget(self.unmerge_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.alias_box = QGroupBox("Merged MAC addresses")
        self.alias_box.setLayout(alias_layout)

        self.body = QVBoxLayout()  # the history goes here
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.VLine)
        rule.setStyleSheet(f"color: {theme.BORDER};")

        # Save / Cancel
        self.unsaved = QLabel("Unsaved changes")
        self.unsaved.setStyleSheet(f"color: {theme.ACCENT};")
        self.unsaved.hide()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.save_button = self.buttons.addButton("Save", QDialogButtonBox.ButtonRole.AcceptRole)
        self.save_button.setObjectName("primary")
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        bottom = QHBoxLayout()
        bottom.addWidget(self.unsaved)
        bottom.addStretch(1)
        bottom.addWidget(self.buttons)

        # Everything but the Save/Cancel row scrolls, so nothing is squeezed on a short screen.
        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(10)
        layout.addLayout(top)
        layout.addWidget(self.hint)
        left = QVBoxLayout()  # details on the left, history on the right
        left.setSpacing(10)
        left.addLayout(form)
        left.addWidget(self.alias_box)
        left.addStretch(1)
        columns = QHBoxLayout()
        columns.setSpacing(16)
        columns.addLayout(left, 0)
        columns.addWidget(rule)
        columns.addLayout(self.body, 1)
        layout.addLayout(columns, 1)
        self.scroll = QScrollArea()
        self.scroll.setWidget(content)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer = QVBoxLayout(self)
        outer.addWidget(self.scroll, 1)
        outer.addLayout(bottom)
        self._content = content
        self.setMinimumWidth(900)

        for edit in (self.name, self.owner):
            edit.textChanged.connect(self._sync_dirty)
        self.type.currentTextChanged.connect(self._sync_dirty)
        self.notes.textChanged.connect(self._sync_dirty)
        self.star.toggled.connect(self._sync_dirty)
        self.load()
        self.fit_to_screen()

    def fit_to_screen(self) -> None:
        """As tall as the content wants, but never taller than the screen."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        area = screen.availableGeometry() if screen else None
        wanted = self._content.sizeHint().height() + self.buttons.sizeHint().height() + 40
        self.resize(min(1120, area.width() - 40) if area else 1120,
                    max(420, min(wanted, area.height() - 80 if area else 900)))

    # -------------------------------------------------------------- data

    @property
    def device(self) -> Device | None:
        return self.store.device(self.mac)

    def load(self) -> None:
        d = self.device
        if d is None:
            self.reject()
            return
        self._loading = True
        aliases = self.store.aliases_of(self.mac)
        infos = merge.mac_infos(d, aliases)
        active = merge.active(d, aliases)
        self.setWindowTitle(f"Device details - {d.display_name or d.mac}")
        self.title.setText(d.display_name or d.maker or "Unnamed device")
        status = "Online" if d.online else "Offline"
        if aliases:  # pair the MAC that answered last with that MAC's own address
            where = f"{active.ip} via {active.mac}" if active.ip else active.mac
            where += "" if active.primary else " (merged)"
        else:
            where = f"{d.last_ip} via {d.mac}" if d.last_ip else d.mac
        self.subtitle.setText(f"{status}  -  {where}  -  {d.maker or 'Unknown maker'}")
        self.name.setText(d.name)
        self.name.setPlaceholderText(d.auto_name or "No name yet")
        self.auto_name.setText(f"{d.auto_name}  (from {names.label(d.auto_source)})" if d.auto_name else "none yet")
        self.owner.setText(d.owner)
        self.type.setCurrentText(d.type)
        self.star.setChecked(d.known)
        self._star_changed(d.known)
        self.notes.setPlainText(d.notes)
        self.first_seen.setText(f"{relative_time(d.first_seen)}  ({full_time(d.first_seen)})")
        self.last_seen.setText(f"{relative_time(d.last_seen)}  ({full_time(d.last_seen)})")

        self.alias_list.clear()
        for info in infos if aliases else []:  # every MAC with its own address and time, the main one first
            when = relative_time(info.seen) if info.seen else "unknown"
            text = f"{info.mac}  -  {info.ip or 'address unknown'}  -  {when}"
            self.alias_list.addItem(text + ("  (main)" if info.primary else ""))
            item = self.alias_list.item(self.alias_list.count() - 1)
            was = "" if info.primary else next(
                (a.snapshot.get("name") or a.snapshot.get("auto_name") for a in aliases if a.alias_mac == info.mac), "")
            item.setToolTip("  ".join(x for x in (text, f"(was {was})" if was else "") if x)
                            + (f"\nlast seen {full_time(info.seen)}" if info.seen else ""))
            if info.primary:
                item.setFlags(Qt.ItemFlag.ItemIsEnabled)  # only merged MACs can be unmerged
            else:
                item.setData(Qt.ItemDataRole.UserRole, info.mac)
        self.alias_list.setFixedHeight(max(1, min(len(aliases) + 1, 4)) * 26 + 10)
        self.alias_box.setVisible(bool(aliases))
        self._sync_unmerge()
        others = [o for o in self.store.devices() if o.mac != self.mac]
        self.merge_button.setEnabled(bool(others))
        hints = merge.suggest(d, others)
        self.hint.setText("Possibly the same device as: "
                          + ", ".join(f"{h.display_name or h.mac} ({h.mac})" for h in hints[:3]) if hints else "")
        self.hint.setVisible(bool(hints))
        self.show_history(d)
        self._loading = False
        self._sync_dirty()

    def show_history(self, d: Device) -> None:
        """(Re)build the history for the device as it is now (a merge changes whose history this is)."""
        if self.history is not None:
            self.body.removeWidget(self.history)
            self.history.deleteLater()
        self.history = HistoryView(self.store, d.mac, d.first_seen, self.clock, self, self.gap)
        self.body.addWidget(self.history)

    # -------------------------------------------------------------- editing

    def _star_changed(self, known: bool) -> None:
        self.star_label.setText("Marked as known" if known else "Not marked as known")

    def values(self) -> dict:
        return {"name": self.name.text().strip(), "owner": self.owner.text().strip(),
                "type": self.type.currentText().strip(), "notes": self.notes.toPlainText().strip(),
                "known": self.star.isChecked()}

    def is_dirty(self) -> bool:
        d = self.device
        if d is None or self._loading:
            return False
        return self.values() != {"name": d.name, "owner": d.owner, "type": d.type, "notes": d.notes, "known": d.known}

    def _sync_dirty(self) -> None:
        dirty = self.is_dirty()
        self.save_button.setEnabled(dirty)
        self.unsaved.setVisible(dirty)

    def _store_edits(self) -> None:
        self.store.update_device(self.mac, **self.values())
        self.changed = True

    def save(self) -> None:
        if self.is_dirty():
            self._store_edits()
        self.accept()

    def reject(self) -> None:
        """Cancel, Esc and the window's close button all end up here."""
        if self.is_dirty():
            answer = QMessageBox.question(
                self, "Discard changes?", "You have unsaved changes to this device. Discard them?",
                QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel)
            if answer != QMessageBox.StandardButton.Discard:
                return
        super().reject()

    def _settle_edits(self) -> bool:
        """Before merging/unmerging (which reloads the form): keep or drop pending edits. False = cancelled."""
        if not self.is_dirty():
            return True
        answer = QMessageBox.question(
            self, "Unsaved changes", "Save your changes before continuing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Save)
        if answer != QMessageBox.StandardButton.Save:
            return False
        self._store_edits()
        return True

    # -------------------------------------------------------------- merging

    def _sync_unmerge(self) -> None:
        self.unmerge_button.setEnabled(self.alias_list.currentItem() is not None
                                       and bool(self.alias_list.selectedItems()))

    def merge_into(self) -> None:
        if not self._settle_edits():
            return
        target = run_merge(self, self.store, self.mac)
        if target:
            self.changed = True
            self.mac = target  # this device now lives under the target's MAC
            self.load()

    def unmerge_selected(self) -> None:
        items = self.alias_list.selectedItems()
        if not items or not self._settle_edits():
            return
        if run_unmerge(self, self.store, items[0].data(Qt.ItemDataRole.UserRole)):
            self.changed = True
            self.load()
