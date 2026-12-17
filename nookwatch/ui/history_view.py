"""History of a device being online: a per-day timeline and a list of sessions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QScrollArea,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core import history
from nookwatch.core.storage import Store, utcnow
from nookwatch.ui import theme

RANGES = [("Last 7 days", 7), ("Last 30 days", 30)]
LABEL_WIDTH = 64
HEADER_HEIGHT = 16
MIN_BAR = 4.0  # a short session still gets a visible bar
ROW_GAP = 3
TALL_ROWS = 18
SHORT_ROWS = 9
MONTH_VIEW_HEIGHT = 230


class TimelineWidget(QWidget):
    """One thin bar per day, today on top; filled stretches are when the device was online.
    Hover a bar for when that session started and ended."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.slices: list[history.DaySlice] = []  # in display order: today first
        self.setMinimumWidth(320)
        self.setMouseTracking(True)

    def set_slices(self, slices: list[history.DaySlice]) -> None:
        """Takes slices oldest-first (as `daily_slices` returns them) and shows them newest-first."""
        self.slices = list(reversed(slices))
        self.setMinimumHeight(self.sizeHint().height())
        self.updateGeometry()
        self.update()

    def row_height(self) -> int:
        return TALL_ROWS if len(self.slices) <= 7 else SHORT_ROWS

    def sizeHint(self) -> QSize:
        return QSize(480, HEADER_HEIGHT + max(1, len(self.slices)) * (self.row_height() + ROW_GAP) + 6)

    def _bar_rect(self, row: int, start: float, end: float) -> QRectF:
        left, track = LABEL_WIDTH, self.width() - 10 - LABEL_WIDTH
        y = HEADER_HEIGHT + row * (self.row_height() + ROW_GAP)
        return QRectF(left + start * track, y, max(MIN_BAR, (end - start) * track), self.row_height())

    def tooltip_at(self, pos: QPoint) -> str:
        """Start/end of the session under the pointer, or ''."""
        for row, day in enumerate(self.slices):
            for (start, end), span in zip(day.segments, day.spans):
                rect = self._bar_rect(row, start, end).adjusted(-1, -2, 1, 2)  # a little slack for thin bars
                if rect.contains(pos.x(), pos.y()):
                    return describe_session(span)
        return ""

    def event(self, e) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            text = self.tooltip_at(e.pos())
            if text:
                QToolTip.showText(e.globalPos(), text, self)
            else:
                QToolTip.hideText()
            return True
        return super().event(e)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, right = LABEL_WIDTH, self.width() - 10
        track = right - left
        muted = QColor(theme.TEXT_MUTED)
        p.setPen(muted)
        fm = QFontMetrics(self.font())
        for hour in (0, 6, 12, 18, 24):  # hour scale across the top
            x = left + track * hour / 24
            text = f"{hour:02d}"
            p.drawText(int(x - fm.horizontalAdvance(text) / 2), fm.ascent(), text)
        rh = self.row_height()
        label_font = self.font()
        if rh < 12:
            label_font.setPointSizeF(max(label_font.pointSizeF() - 2, 6.5))
        p.setFont(label_font)
        for i, day in enumerate(self.slices):
            y = HEADER_HEIGHT + i * (rh + ROW_GAP)
            p.setPen(muted)
            p.drawText(QRectF(0, y - 2, LABEL_WIDTH - 8, rh + 4),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{day.day:%a %d}")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.SURFACE_ALT))
            p.drawRoundedRect(QRectF(left, y, track, rh), 3, 3)
            p.setBrush(QColor(theme.ONLINE))
            for start, end in day.segments:
                p.drawRoundedRect(self._bar_rect(i, start, end), 2, 2)
        p.end()


def describe_session(item: history.Interval) -> str:
    start = item.start.astimezone()
    end = item.end.astimezone()
    first = f"{start:%a %d %b  %H:%M}"
    if item.ongoing:
        return f"{first}  to now  (online, {history.format_duration(item.seconds)} so far)"
    last = f"{end:%H:%M}" if end.date() == start.date() else f"{end:%a %d %b  %H:%M}"
    return f"{first}  to  {last}  ({history.format_duration(item.seconds)})"


class HistoryView(QWidget):
    def __init__(self, store: Store, mac: str, first_seen: datetime | None = None,
                 clock: Callable[[], datetime] = utcnow, parent=None, gap: timedelta = timedelta(minutes=30)):
        super().__init__(parent)
        self.store, self.mac, self.first_seen, self.clock, self.gap = store, mac, first_seen, clock, gap
        self.range = QComboBox()
        for text, days in RANGES:
            self.range.addItem(text, days)
        self.range.currentIndexChanged.connect(self.refresh)
        self.summary = QLabel()
        self.timeline = TimelineWidget()
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.timeline)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rule = QFrame()
        rule.setFrameShape(QFrame.Shape.HLine)
        rule.setStyleSheet(f"color: {theme.BORDER};")
        heading = QLabel("Sessions")
        heading.setStyleSheet(f"color: {theme.TEXT_MUTED}; font-weight: 600;")
        self.sessions = QListWidget()
        self.sessions.setMinimumHeight(160)
        top = QHBoxLayout()
        top.addWidget(QLabel("Online history"))
        top.addStretch(1)
        top.addWidget(self.range)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.summary)
        layout.addWidget(self.scroll)
        layout.addSpacing(6)
        layout.addWidget(rule)
        layout.addWidget(heading)
        layout.addWidget(self.sessions, 1)
        self.refresh()

    @property
    def days(self) -> int:
        return self.range.currentData()

    def refresh(self) -> None:
        now = self.clock()
        since = now - timedelta(days=self.days)
        items = history.intervals(self.store.sessions(self.mac, since=since), now, since)
        self.timeline.set_slices(history.daily_slices(items, self.days, now))
        # The week fits without scrolling; the month view scrolls inside a fixed-height box.
        if self.days <= 7:
            self.scroll.setFixedHeight(self.timeline.sizeHint().height() + 2)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        else:
            self.scroll.setFixedHeight(MONTH_VIEW_HEIGHT)
            self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.sessions.clear()
        for item in reversed(items):  # newest first
            self.sessions.addItem(describe_session(item))
        if not items:
            self.sessions.addItem("No online time recorded in this period")
        # Only time Nookwatch was actually scanning counts: not before it knew the device, not while it was closed.
        watched = history.monitored(self.store.scan_times(since - self.gap), now, since, self.gap)
        watched_seconds = sum(i.seconds for i in watched)
        online_seconds = sum(i.seconds for i in history.intersect(items, watched))
        window = f"in the last {self.days} days"
        if watched_seconds <= 0:
            self.summary.setText(f"Not monitored {window}")
        elif online_seconds <= 0:
            self.summary.setText(f"Not seen online during the {history.format_duration(watched_seconds)} "
                                 f"monitored {window}")
        else:
            self.summary.setText(f"Online {history.format_duration(online_seconds)} of "
                                 f"{history.format_duration(watched_seconds)} monitored {window}")
