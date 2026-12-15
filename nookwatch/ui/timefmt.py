"""Relative time text ("3 min ago") for the device table. Pure Python, no Qt."""

from __future__ import annotations

from datetime import datetime, timezone


def relative_time(dt: datetime | None, now: datetime | None = None) -> str:
    """Short relative description of dt; "" when dt is None."""
    if dt is None:
        return ""
    now = now or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.astimezone()
    seconds = int((now - dt).total_seconds())
    if seconds < 45:  # also covers small clock skew into the future
        return "just now"
    minutes = seconds // 60
    if minutes < 60:
        return f"{max(minutes, 1)} min ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} h ago"
    days = hours // 24
    if days < 30:
        return f"{days} day{'s' if days != 1 else ''} ago"
    if days < 365:
        return f"{days // 30} mo ago"
    return f"{days // 365} y ago"
