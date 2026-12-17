"""Qt table model and filter proxy for the device list."""

from __future__ import annotations

import ipaddress
from datetime import datetime

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QBrush, QColor

from nookwatch.core import names
from nookwatch.core.storage import Device, Store
from nookwatch.core.vendor import PRIVATE_MAC
from nookwatch.ui import theme, type_icons
from nookwatch.ui.timefmt import relative_time

COLUMNS = ["Status", "Name", "IP", "MAC", "Maker", "Owner", "Type", "Known", "First seen", "Last seen"]
(COL_STATUS, COL_NAME, COL_IP, COL_MAC, COL_MAKER, COL_OWNER, COL_TYPE, COL_KNOWN, COL_FIRST, COL_LAST) = range(
    len(COLUMNS)
)
EDITABLE_TEXT = {COL_NAME: "name", COL_OWNER: "owner", COL_TYPE: "type"}

SORT_ROLE = Qt.ItemDataRole.UserRole + 1
DEVICE_ROLE = Qt.ItemDataRole.UserRole + 2

UNKNOWN_MAKER = "Unknown"
MUTED = QBrush(QColor(theme.TEXT_MUTED))


def local_time(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M") if dt else ""


def full_time(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%Y-%m-%d %H:%M:%S") if dt else ""


class DeviceTableModel(QAbstractTableModel):
    edited = Signal(str)  # MAC

    def __init__(self, store: Store, parent=None):
        super().__init__(parent)
        self.store = store
        self._devices: list[Device] = []

    # -------------------------------------------------------------- data

    def reload(self) -> None:
        self.beginResetModel()
        self._devices = self.store.devices()
        self.endResetModel()

    def devices(self) -> list[Device]:
        return list(self._devices)

    def device_at(self, row: int) -> Device:
        return self._devices[row]

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._devices)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation == Qt.Orientation.Horizontal and role == Qt.ItemDataRole.DisplayRole:
            return COLUMNS[section]
        return None

    def flags(self, index):
        base = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() in EDITABLE_TEXT:
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        d = self._devices[index.row()]
        col = index.column()

        if role == DEVICE_ROLE:
            return d
        if role == Qt.ItemDataRole.EditRole and col == COL_NAME:
            return d.name  # the editor holds only the user's own name, never the automatic one
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return self._display(d, col)
        if role == Qt.ItemDataRole.DecorationRole and col == COL_TYPE:
            return type_icons.icon_for(d.type)
        if role == SORT_ROLE:
            return self._sort_key(d, col)
        if role == Qt.ItemDataRole.CheckStateRole and col == COL_KNOWN:
            return Qt.CheckState.Checked if d.known else Qt.CheckState.Unchecked
        if role == Qt.ItemDataRole.ForegroundRole:
            # offline rows dimmed, "Unknown" maker and automatic names muted
            if not d.online or (col == COL_MAKER and not d.maker) or (col == COL_NAME and d.name_is_auto):
                return MUTED
            return None
        if role == Qt.ItemDataRole.ToolTipRole:
            return self._tooltip(d, col)
        return None

    @staticmethod
    def _tooltip(d: Device, col: int) -> str | None:
        if col == COL_NAME and d.auto_name:
            if d.name:
                return f"Your name. Automatic name: {d.auto_name} (from {names.label(d.auto_source)})"
            return f"Automatic name from {names.label(d.auto_source)}. Type a name to override it."
        if col == COL_MAKER and d.private_mac:
            return "Locally administered (randomised) MAC: the maker can't be looked up."
        if col == COL_MAKER and not d.maker:
            return "This MAC prefix is not in the bundled IEEE vendor list."
        if col == COL_STATUS:
            parts = ["Online" if d.online else "Offline"]
            if d.is_new:
                parts.append("new: not marked known or acknowledged yet")
            if d.online and d.missed_scans:
                parts.append(f"missed the last {d.missed_scans} scan(s)")
            return ", ".join(parts)
        if col == COL_KNOWN:
            return "Known device (click to unmark)" if d.known else "Click to mark as known"
        if col == COL_FIRST:
            return f"First seen {full_time(d.first_seen)}"
        if col == COL_LAST:
            return f"Last seen {full_time(d.last_seen)}"
        return d.notes or None

    @staticmethod
    def _display(d: Device, col: int):
        if col == COL_STATUS:
            return "Online" if d.online else "Offline"
        if col == COL_NAME:
            return d.display_name
        if col == COL_IP:
            return d.last_ip
        if col == COL_MAC:
            return d.mac
        if col == COL_MAKER:
            return PRIVATE_MAC if d.private_mac else (d.vendor or UNKNOWN_MAKER)
        if col == COL_OWNER:
            return d.owner
        if col == COL_TYPE:
            return d.type
        if col == COL_KNOWN:
            return ""
        if col == COL_FIRST:
            return relative_time(d.first_seen)
        if col == COL_LAST:
            return relative_time(d.last_seen)
        return None

    @staticmethod
    def _sort_key(d: Device, col: int):
        if col == COL_STATUS:
            return (0 if d.online else 2) + (0 if d.is_new else 1)  # int: tuples don't compare reliably as QVariant
        if col == COL_IP:
            try:
                return int(ipaddress.IPv4Address(d.last_ip))
            except ValueError:
                return 0
        if col == COL_KNOWN:
            return int(d.known)
        if col == COL_FIRST:
            return d.first_seen.timestamp()
        if col == COL_LAST:
            return d.last_seen.timestamp()
        return (DeviceTableModel._display(d, col) or "").casefold()

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole):
        if not index.isValid():
            return False
        d = self._devices[index.row()]
        col = index.column()
        if col in EDITABLE_TEXT and role == Qt.ItemDataRole.EditRole:
            field = EDITABLE_TEXT[col]
            value = str(value).strip()
            if getattr(d, field) == value:
                return False
            self.store.update_device(d.mac, **{field: value})
        elif col == COL_KNOWN and role == Qt.ItemDataRole.CheckStateRole:
            known = Qt.CheckState(value) == Qt.CheckState.Checked
            self.store.update_device(d.mac, known=known)
        else:
            return False
        self._refresh_row(index.row())
        self.edited.emit(d.mac)
        return True

    def _refresh_row(self, row: int) -> None:
        updated = self.store.device(self._devices[row].mac)
        if updated is not None:
            self._devices[row] = updated
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(COLUMNS) - 1))

    def refresh_times(self) -> None:
        """Re-render the relative time columns ("3 min ago") without touching anything else."""
        if self._devices:
            last = len(self._devices) - 1
            self.dataChanged.emit(self.index(0, COL_FIRST), self.index(last, COL_LAST), [Qt.ItemDataRole.DisplayRole])

    def refresh_macs(self, macs) -> None:
        wanted = set(macs)
        for row, d in enumerate(self._devices):
            if d.mac in wanted:
                self._refresh_row(row)


class DeviceFilterProxy(QSortFilterProxyModel):
    FILTERS = ["Online", "Offline", "All", "New", "Unknown"]  # "Unknown" = not marked known

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSortRole(SORT_ROLE)
        self.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._text = ""
        self.status = "All"

    def _change_filter(self, apply) -> None:
        apply()
        # beginFilterChange/endFilterChange crashed intermittently with a live sorted view attached
        # (PySide6 6.12), and invalidateFilter/invalidateRowsFilter are flagged deprecated, so use invalidate().
        self.invalidate()

    def set_text(self, text: str) -> None:
        self._change_filter(lambda: setattr(self, "_text", text.strip().casefold()))

    def set_status(self, status: str) -> None:
        self._change_filter(lambda: setattr(self, "status", status))

    def filterAcceptsRow(self, source_row, source_parent):
        model = self.sourceModel()
        d: Device = model.device_at(source_row)
        if self.status == "Online" and not d.online:
            return False
        if self.status == "Offline" and d.online:
            return False
        if self.status == "New" and not d.is_new:
            return False
        if self.status == "Unknown" and d.known:
            return False
        if self._text:
            haystack = " ".join(
                [d.name, d.auto_name, d.last_ip, d.mac, d.mac.replace(":", ""), d.maker, d.owner, d.type, d.notes]
            ).casefold()
            return all(part in haystack for part in self._text.split())
        return True
