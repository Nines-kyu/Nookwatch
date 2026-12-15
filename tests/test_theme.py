import os
from datetime import datetime, timedelta, timezone

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from nookwatch.ui import theme  # noqa: E402
from nookwatch.ui.timefmt import relative_time  # noqa: E402

NOW = datetime(2026, 12, 15, 12, 0, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("fg,bg,label", theme.CONTRAST_PAIRS)
def test_palette_meets_wcag_aa(fg, bg, label):
    assert theme.contrast_ratio(fg, bg) >= 4.5, label


def test_contrast_ratio_known_values():
    assert theme.contrast_ratio("#000000", "#ffffff") == pytest.approx(21.0)
    assert theme.contrast_ratio("#777777", "#777777") == pytest.approx(1.0)


@pytest.mark.parametrize("delta,expected", [
    (timedelta(seconds=0), "just now"),
    (timedelta(seconds=44), "just now"),
    (timedelta(seconds=-30), "just now"),  # clock skew: never "in the future"
    (timedelta(seconds=45), "1 min ago"),
    (timedelta(seconds=75), "1 min ago"),
    (timedelta(minutes=3), "3 min ago"),
    (timedelta(minutes=59, seconds=59), "59 min ago"),
    (timedelta(hours=1), "1 h ago"),
    (timedelta(hours=23, minutes=59), "23 h ago"),
    (timedelta(days=1), "1 day ago"),
    (timedelta(days=2), "2 days ago"),
    (timedelta(days=29), "29 days ago"),
    (timedelta(days=30), "1 mo ago"),
    (timedelta(days=200), "6 mo ago"),
    (timedelta(days=364), "12 mo ago"),
    (timedelta(days=365), "1 y ago"),
    (timedelta(days=800), "2 y ago"),
])
def test_relative_time(delta, expected):
    assert relative_time(NOW - delta, NOW) == expected


def test_relative_time_none_and_naive():
    assert relative_time(None, NOW) == ""
    naive_local = (NOW - timedelta(minutes=5)).astimezone().replace(tzinfo=None)
    assert relative_time(naive_local, NOW) == "5 min ago"
