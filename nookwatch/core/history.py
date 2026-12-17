"""Turn stored sessions into things worth showing: merged intervals, per-day slices, totals."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone, tzinfo

from nookwatch.core.storage import Session


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime
    ongoing: bool = False  # the device is online right now (end is "now")

    @property
    def seconds(self) -> float:
        return max(0.0, (self.end - self.start).total_seconds())


def intervals(sessions: Iterable[Session], now: datetime, since: datetime | None = None) -> list[Interval]:
    """Sessions clipped to [since, now] and merged where they overlap or touch (a device that was
    merged from two MACs can have overlapping sessions). Oldest first."""
    raw: list[tuple[datetime, datetime, bool]] = []
    for s in sessions:
        start, end, ongoing = s.started_at, s.ended_at or now, s.ended_at is None
        if since is not None:
            if end < since:
                continue
            start = max(start, since)
        end = min(end, now)
        if end >= start:
            raw.append((start, end, ongoing))
    merged: list[Interval] = []
    for start, end, ongoing in sorted(raw):
        if merged and start <= merged[-1].end:
            last = merged[-1]
            merged[-1] = Interval(last.start, max(last.end, end), last.ongoing or ongoing)
        else:
            merged.append(Interval(start, end, ongoing))
    return merged


def watch_gap(settings) -> timedelta:
    """Longer than this between two scans means Nookwatch wasn't watching (asleep, closed), not that nothing
    changed. (Missed scans before a device is called offline, plus a margin.)"""
    return timedelta(minutes=max(15, (settings.offline_after_missed + 1) * settings.scan_interval_minutes + 5))


def _merge(spans: list[tuple[datetime, datetime]]) -> list[Interval]:
    out: list[Interval] = []
    for start, end in sorted(spans):
        if out and start <= out[-1].end:
            out[-1] = Interval(out[-1].start, max(out[-1].end, end))
        else:
            out.append(Interval(start, end))
    return out


def monitored(scan_times: Iterable[datetime], now: datetime, since: datetime, gap: timedelta) -> list[Interval]:
    """The stretches of [since, now] Nookwatch was actually scanning: from one scan to the next when they
    are less than `gap` apart, and from the last scan to now if that is recent."""
    times = sorted(scan_times)
    spans = [(a, b) for a, b in zip(times, times[1:]) if b - a <= gap]
    if times and now - times[-1] <= gap:
        spans.append((times[-1], now))
    clipped = [(max(a, since), min(b, now)) for a, b in spans if b > since and a < now]
    return _merge([(a, b) for a, b in clipped if b > a])


def intersect(a: Iterable[Interval], b: Iterable[Interval]) -> list[Interval]:
    """The parts of `a` that lie inside `b`."""
    b = list(b)
    out = []
    for x in a:
        for y in b:
            start, end = max(x.start, y.start), min(x.end, y.end)
            if end > start:
                out.append(Interval(start, end, x.ongoing and end == x.end))
    return sorted(out, key=lambda i: i.start)


@dataclass(frozen=True)
class DaySlice:
    day: date
    segments: tuple[tuple[float, float], ...]  # (start, end) as fractions of the day, 0..1
    online_seconds: float
    spans: tuple[Interval, ...] = ()  # the whole interval behind each segment (for "from .. to .." hints)


def daily_slices(items: Iterable[Interval], days: int, now: datetime, tz: tzinfo | None = None) -> list[DaySlice]:
    """One slice per calendar day, today last, for the last `days` days (in `tz`, default local time)."""
    tz = tz or now.astimezone().tzinfo or timezone.utc
    today = now.astimezone(tz).date()
    items = list(items)
    out: list[DaySlice] = []
    for back in range(days - 1, -1, -1):
        day = today - timedelta(days=back)
        day_start = datetime.combine(day, time.min, tzinfo=tz)
        day_end = datetime.combine(day + timedelta(days=1), time.min, tzinfo=tz)
        length = (day_end - day_start).total_seconds()  # 23/25 h on daylight-saving days
        segments, spans, total = [], [], 0.0
        for item in items:
            start, end = max(item.start, day_start), min(item.end, day_end)
            if end > start:
                total += (end - start).total_seconds()
                segments.append(((start - day_start).total_seconds() / length, (end - day_start).total_seconds() / length))
                spans.append(item)
        out.append(DaySlice(day, tuple(segments), total, tuple(spans)))
    return out


def format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return "under a minute"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    days, hours = divmod(hours, 24)
    return f"{days} d {hours} h" if hours else f"{days} d"
