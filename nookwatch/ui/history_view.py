"""History of a device being online: a per-day timeline and a list of sessions."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from nookwatch.core import history
from nookwatch.core.storage import Store, utcnow
from nookwatch.ui import theme

RANGES = [("Last 7 days", 7), ("Last 30 days", 30)]
LABEL_WIDTH = 64
HEADER_HEIGHT = 16


class TimelineWidget(QWidget):
    """One thin bar per day (today last); filled stretches are when the device was online."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.slices: list[history.DaySlice] = []
        self.setMinimumWidth(320)

    def set_slices(self, slices: list[history.DaySlice]) -> None:
        self.slices = slices
        self.setMinimumHeight(self.sizeHint().height())
        self.updateGeometry()
        self.update()

    def row_height(self) -> int:
        return 18 if len(self.slices) <= 7 else 9

    def sizeHint(self) -> QSize:
        return QSize(480, HEADER_HEIGHT + max(1, len(self.slices)) * (self.row_height() + 3) + 6)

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
            y = HEADER_HEIGHT + i * (rh + 3)
            p.setPen(muted)
            p.drawText(QRectF(0, y - 2, LABEL_WIDTH - 8, rh + 4),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, f"{day.day:%a %d}")
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.SURFACE_ALT))
            p.drawRoundedRect(QRectF(left, y, track, rh), 3, 3)
            p.setBrush(QColor(theme.ONLINE))
            for start, end in day.segments:
                w = max(2.0, (end - start) * track)  # a short blip is still visible
                p.drawRoundedRect(QRectF(left + start * track, y, w, rh), 2, 2)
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
                 clock: Callable[[], datetime] = utcnow, parent=None):
        super().__init__(parent)
        self.store, self.mac, self.first_seen, self.clock = store, mac, first_seen, clock
        self.range = QComboBox()
        for text, days in RANGES:
            self.range.addItem(text, days)
        self.range.currentIndexChanged.connect(self.refresh)
        self.summary = QLabel()
        self.timeline = TimelineWidget()
        scroll = QScrollArea()
        scroll.setWidget(self.timeline)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setMinimumHeight(150)
        self.sessions = QListWidget()
        top = QHBoxLayout()
        top.addWidget(QLabel("Online history"))
        top.addStretch(1)
        top.addWidget(self.range)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(top)
        layout.addWidget(self.summary)
        layout.addWidget(scroll, 2)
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
        self.sessions.clear()
        for item in reversed(items):  # newest first
            self.sessions.addItem(describe_session(item))
        if not items:
            self.sessions.addItem("No online time recorded in this period")
        # Only count the time Nookwatch could have known about.
        start = max(since, self.first_seen) if self.first_seen else since
        share = history.online_share(items, start, now)
        total = sum(i.seconds for i in items)
        self.summary.setText(
            f"Online {history.format_duration(total)} in the last {self.days} days"
            f" ({round(share * 100)}% of the time since {start.astimezone():%d %b})" if items
            else f"Not seen online in the last {self.days} days")
