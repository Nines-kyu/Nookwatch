"""Small line icons for device types, drawn in code (nothing to ship), plus the legacy type names."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

from nookwatch.ui import theme

# Types stored by older versions, mapped to the closest preset.
LEGACY = {
    "desktop": "PC", "computer": "PC", "server": "PC", "workstation": "PC", "smart home": "Smart device",
    "speaker": "Smart device", "wearable": "Smart device", "iot": "Smart device", "access point": "Router",
    "ap": "Router", "mobile": "Phone", "smartphone": "Phone", "notebook": "Laptop", "television": "TV",
    "game console": "Console", "playstation": "Console", "xbox": "Console", "switch": "Console",
}


def canonical(type_name: str) -> str:
    """The preset this type is (or maps to), or '' for free text."""
    text = type_name.strip()
    for preset in ("Phone", "Laptop", "PC", "Tablet", "TV", "Camera", "Console", "Router", "Smart device",
                   "Printer", "Other"):
        if text.casefold() == preset.casefold():
            return preset
    return LEGACY.get(text.casefold(), "")


def _draw(p: QPainter, kind: str) -> None:
    """Draw on a 16x16 grid."""
    R = QRectF
    if kind == "Phone":
        p.drawRoundedRect(R(4.5, 1.5, 7, 13), 1.6, 1.6)
        p.drawLine(QPointF(7, 12.3), QPointF(9, 12.3))
    elif kind == "Laptop":
        p.drawRoundedRect(R(3, 3.5, 10, 7), 1, 1)
        p.drawLine(QPointF(1.5, 12.5), QPointF(14.5, 12.5))
    elif kind == "PC":
        p.drawRoundedRect(R(2, 2, 12, 8.5), 1, 1)
        p.drawLine(QPointF(8, 10.5), QPointF(8, 13))
        p.drawLine(QPointF(5, 13.5), QPointF(11, 13.5))
    elif kind == "Tablet":
        p.drawRoundedRect(R(2.5, 2, 11, 12), 1.6, 1.6)
        p.drawPoint(QPointF(8, 12))
    elif kind == "TV":
        p.drawRoundedRect(R(1.5, 3, 13, 8.5), 1.2, 1.2)
        p.drawLine(QPointF(5, 14), QPointF(11, 14))
    elif kind == "Camera":
        p.drawRoundedRect(R(1.5, 4.5, 13, 9), 2, 2)
        p.drawEllipse(QPointF(8, 9), 2.6, 2.6)
        p.drawLine(QPointF(5.5, 4.5), QPointF(6.5, 2.8))
        p.drawLine(QPointF(6.5, 2.8), QPointF(9.5, 2.8))
    elif kind == "Console":
        p.drawRoundedRect(R(1.5, 4.5, 13, 7.5), 3.5, 3.5)
        p.drawLine(QPointF(4.5, 8.2), QPointF(7, 8.2))
        p.drawLine(QPointF(5.75, 6.95), QPointF(5.75, 9.45))
        p.drawPoint(QPointF(10.5, 7.5))
        p.drawPoint(QPointF(12, 9))
    elif kind == "Router":
        p.drawRoundedRect(R(1.5, 9, 13, 4.5), 1.5, 1.5)
        p.drawLine(QPointF(4.5, 9), QPointF(3.3, 3))
        p.drawLine(QPointF(11.5, 9), QPointF(12.7, 3))
        p.drawPoint(QPointF(4.5, 11.25))
        p.drawPoint(QPointF(7, 11.25))
    elif kind == "Smart device":
        p.drawEllipse(QPointF(8, 8), 5.8, 5.8)
        p.drawEllipse(QPointF(8, 8), 1.6, 1.6)
    elif kind == "Printer":
        p.drawRect(R(4.5, 1.8, 7, 4))
        p.drawRoundedRect(R(1.5, 5.8, 13, 6), 1.5, 1.5)
        p.drawRect(R(4.5, 9.8, 7, 4.4))
    else:  # Other
        for x in (4, 8, 12):
            p.drawPoint(QPointF(x, 8))


def icon_for(type_name: str) -> QIcon | None:
    kind = canonical(type_name)
    if not kind:
        return None
    icon = QIcon()
    for size in (16, 24, 32):
        scale = 2  # draw at 2x so it stays crisp on high-DPI screens
        pm = QPixmap(size * scale, size * scale)
        pm.setDevicePixelRatio(scale)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 16, size / 16)
        pen = QPen(QColor(theme.TEXT_MUTED), 1.3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        _draw(p, kind)
        p.end()
        icon.addPixmap(pm)
    return icon


def make_type_combo(parent=None):
    """Editable combo of the type presets (with icons) that shows a muted "Choose type..." while empty."""
    from PySide6.QtWidgets import QComboBox

    from nookwatch.core.storage import DEVICE_TYPES

    combo = QComboBox(parent)
    combo.setEditable(True)
    for text in DEVICE_TYPES:
        icon = icon_for(text)
        combo.addItem(icon, text) if icon else combo.addItem(text)
    combo.lineEdit().setPlaceholderText("Choose type...")
    combo.setCurrentText("")
    return combo
