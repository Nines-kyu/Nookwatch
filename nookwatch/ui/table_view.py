"""Custom painting for the device table: status dot + "New" pill, maker pill, known star, flat header."""

from __future__ import annotations

from PySide6.QtCore import QEvent, Signal, QPointF, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QHeaderView, QStyle, QStyledItemDelegate, QStyleOptionViewItem, QToolTip

from nookwatch.core.storage import Device
from nookwatch.ui import theme
from nookwatch.ui.models import COL_KNOWN, COL_MAKER, COL_NAME, COL_OWNER, COL_STATUS, COL_TYPE, DEVICE_ROLE


def draw_pill(p: QPainter, x: float, cy: float, text: str, fg: str, bg: str, font: QFont) -> float:
    """Draw a small rounded pill whose left edge is x, vertically centred on cy. Returns its width."""
    small = QFont(font)
    if font.pointSizeF() > 0:
        small.setPointSizeF(max(font.pointSizeF() - 1.5, 7.0))
    else:
        small.setPixelSize(11)
    small.setBold(True)
    fm = QFontMetrics(small)
    w = fm.horizontalAdvance(text) + 14
    h = fm.height() + 4
    rect = QRectF(x, cy - h / 2, w, h)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(bg))
    p.drawRoundedRect(rect, h / 2, h / 2)
    p.setFont(small)
    p.setPen(QColor(fg))
    p.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
    p.restore()
    return w


def star_path(cx: float, cy: float, outer: float) -> QPainterPath:
    import math

    inner = outer * 0.45
    path = QPainterPath()
    for i in range(10):
        r = outer if i % 2 == 0 else inner
        a = -math.pi / 2 + i * math.pi / 5
        pt = QPointF(cx + r * math.cos(a), cy + r * math.sin(a))
        path.moveTo(pt) if i == 0 else path.lineTo(pt)
    path.closeSubpath()
    return path


class DeviceDelegate(QStyledItemDelegate):
    """Draws cells with the style (stylesheet backgrounds), plus the accent bar on new rows' left edge."""

    def paint(self, painter, option, index):
        d: Device | None = index.data(DEVICE_ROLE)
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        cell_hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        # The view publishes the row under the mouse as a property; every cell of it is drawn as hovered.
        if opt.widget is not None and index.row() == opt.widget.property("hoverRow"):
            opt.state |= QStyle.StateFlag.State_MouseOver
        else:
            opt.state &= ~QStyle.StateFlag.State_MouseOver
        custom = self.custom(index)
        if custom:
            opt.text = ""
            opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator  # the star replaces the box
        style = opt.widget.style() if opt.widget else QApplication.style()
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        if d is None:
            return
        if custom:
            self.paint_content(painter, opt, d, cell_hovered)
        if d.is_new and self._is_leftmost(opt, index):
            painter.fillRect(QRect(opt.rect.left(), opt.rect.top(), theme.BAR_WIDTH, opt.rect.height()),
                             QColor(theme.ACCENT))

    @staticmethod
    def _is_leftmost(opt, index) -> bool:
        header = getattr(opt.widget, "horizontalHeader", None)
        return header is None or header().visualIndex(index.column()) == 0

    def custom(self, index) -> bool:
        return index.column() in (COL_STATUS, COL_MAKER, COL_KNOWN) and self._wants_custom(index)

    def _wants_custom(self, index) -> bool:
        if index.column() == COL_MAKER:
            d = index.data(DEVICE_ROLE)
            return bool(d and d.private_mac)
        return True

    def paint_content(self, p: QPainter, opt, d: Device, cell_hovered: bool = False) -> None:
        col = opt.index.column()
        rect = opt.rect.adjusted(theme.PAD, 0, -theme.PAD, 0)
        cy = rect.center().y() + 0.5
        muted = QColor(theme.TEXT_MUTED)
        if col == COL_STATUS:
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ONLINE if d.online else theme.OFFLINE))
            p.drawEllipse(QPointF(rect.left() + 4, cy), 4, 4)
            p.restore()
            text = "Online" if d.online else "Offline"
            p.setFont(opt.font)
            p.setPen(QColor(theme.TEXT if d.online else theme.TEXT_MUTED))
            tx = rect.left() + 16
            p.drawText(QRect(tx, rect.top(), rect.width(), rect.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
            if d.is_new:
                x = tx + QFontMetrics(opt.font).horizontalAdvance(text) + 8
                draw_pill(p, x, cy, "New", theme.TEXT_ON_ACCENT, theme.ACCENT, opt.font)
        elif col == COL_MAKER:  # only reached for private MACs
            draw_pill(p, rect.left(), cy, "Private MAC", theme.TEXT_MUTED, theme.PILL_BG, opt.font)
        elif col == COL_KNOWN:
            self._paint_star(p, opt.rect, d.known, cell_hovered)  # the star lights up only under the pointer

    @staticmethod
    def _paint_star(p: QPainter, rect: QRect, known: bool, hover: bool) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = star_path(rect.center().x() + 0.5, rect.center().y() + 1.0, 8.5)
        if known:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT))
        else:
            p.setPen(QPen(QColor(theme.TEXT if hover else theme.OFFLINE), 1.6, Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(path)
        p.restore()

    def helpEvent(self, event, view, option, index):
        """Tooltip with the full text when a Name/Maker/Owner/Type cell is cut off."""
        if event.type() == QEvent.Type.ToolTip and index.column() in (COL_NAME, COL_MAKER, COL_OWNER, COL_TYPE):
            text = index.data(Qt.ItemDataRole.DisplayRole) or ""
            available = option.rect.width() - 2 * theme.PAD
            d: Device | None = index.data(DEVICE_ROLE)
            note = index.data(Qt.ItemDataRole.ToolTipRole)
            # An automatic name always explains where it came from, even when it isn't cut off.
            always = index.column() == COL_NAME and d is not None and bool(d.auto_name)
            if text and (always or QFontMetrics(option.font).horizontalAdvance(text) > available):
                QToolTip.showText(event.globalPos(), text + (f"\n{note}" if note and note != text else ""), view)
                return True
        return super().helpEvent(event, view, option, index)

    def editorEvent(self, event, model, option, index):
        if index.column() != COL_KNOWN:
            return super().editorEvent(event, model, option, index)
        toggle = False
        if event.type() == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
            toggle = option.rect.contains(event.position().toPoint())
        elif event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return):
            toggle = True
        elif event.type() in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            return False  # let the view select the row
        if not toggle:
            return False
        d: Device = index.data(DEVICE_ROLE)
        state = Qt.CheckState.Unchecked if d.known else Qt.CheckState.Checked
        model.setData(index, state, Qt.ItemDataRole.CheckStateRole)
        return True


class FlatHeader(QHeaderView):
    """Flat header: muted caption text, hairline underneath, a small triangle on the sorted column."""

    released = Signal()  # mouse button released on the header (end of a column drag/resize)

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setHighlightSections(False)
        self.setSectionsClickable(True)
        self.setFixedHeight(theme.HEADER_HEIGHT)
        self.setMinimumSectionSize(40)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self.released.emit()

    def paintSection(self, painter, rect, logical_index):
        if not rect.isValid():
            return
        painter.save()
        painter.fillRect(rect, QColor(theme.HEADER_BG))
        painter.setPen(QColor(theme.BORDER))
        painter.drawLine(rect.bottomLeft(), rect.bottomRight())
        sorted_here = self.isSortIndicatorShown() and self.sortIndicatorSection() == logical_index
        font = QFont(self.font())
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT if sorted_here else theme.TEXT_MUTED))
        text = str(self.model().headerData(logical_index, Qt.Orientation.Horizontal) or "")
        text_rect = rect.adjusted(theme.PAD + 3, 0, -theme.PAD - (14 if sorted_here else 0), 0)
        elided = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideRight, text_rect.width())
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, elided)
        if sorted_here:
            w = QFontMetrics(font).horizontalAdvance(elided)
            x = min(text_rect.left() + w + 8, rect.right() - theme.PAD - 6)
            cy = rect.center().y()
            up = self.sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
            tri = QPainterPath()
            if up:
                tri.moveTo(x, cy + 2.5)
                tri.lineTo(x + 8, cy + 2.5)
                tri.lineTo(x + 4, cy - 3.5)
            else:
                tri.moveTo(x, cy - 2.5)
                tri.lineTo(x + 8, cy - 2.5)
                tri.lineTo(x + 4, cy + 3.5)
            tri.closeSubpath()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawPath(tri)
        painter.restore()
