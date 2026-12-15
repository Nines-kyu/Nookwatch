"""The one place for colours, metrics and the application stylesheet.

Dark neutral base, a single soft-blue accent (the app icon's colour). Every text/background
pair that is actually used is checked against WCAG AA (4.5:1) in tests/test_theme.py.
"""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette

# Surfaces
BG = "#1a1d21"  # window
SURFACE = "#20242a"  # table rows
SURFACE_ALT = "#252a31"  # alternating rows
HOVER = "#2d343c"
SELECTION = "#27304a"  # blue tinted
HEADER_BG = "#1a1d21"
BORDER = "#31373f"
PILL_BG = "#323944"

# Text
TEXT = "#e8ebef"
TEXT_MUTED = "#a3acb8"  # secondary text, offline rows
TEXT_ON_ACCENT = "#0e1524"

# Accent and status
ACCENT = "#7AA2F7"  # soft blue
ACCENT_HOVER = "#93b4fa"
ONLINE = "#4cc38a"
OFFLINE = "#8b94a0"

# Metrics (px)
ROW_HEIGHT = 40
HEADER_HEIGHT = 36
RADIUS = 8
PAD = 12
BAR_WIDTH = 3

# Fixed contrast pairs: (foreground, background, label)
CONTRAST_PAIRS = [
    (TEXT, BG, "text on window"),
    (TEXT, SURFACE, "text on row"),
    (TEXT, SURFACE_ALT, "text on alternate row"),
    (TEXT, HOVER, "text on hovered row"),
    (TEXT, SELECTION, "text on selected row"),
    (TEXT_MUTED, BG, "muted on window"),
    (TEXT_MUTED, SURFACE, "muted on row"),
    (TEXT_MUTED, SURFACE_ALT, "muted on alternate row"),
    (TEXT_MUTED, HOVER, "muted on hovered row"),
    (TEXT_MUTED, SELECTION, "muted on selected row"),
    (TEXT_MUTED, PILL_BG, "muted on pill"),
    (TEXT_ON_ACCENT, ACCENT, "text on accent"),
    (TEXT_ON_ACCENT, ACCENT_HOVER, "text on hovered accent"),
    (ACCENT, BG, "accent text on window"),
    (ONLINE, SURFACE_ALT, "online dot on row"),
    (OFFLINE, SURFACE_ALT, "offline dot on row"),
]


def _linear(channel: int) -> float:
    c = channel / 255
    return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4


def luminance(color: str) -> float:
    c = QColor(color)
    return 0.2126 * _linear(c.red()) + 0.7152 * _linear(c.green()) + 0.0722 * _linear(c.blue())


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = sorted((luminance(fg), luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def palette() -> QPalette:
    p = QPalette()
    p.setColor(QPalette.ColorRole.Window, QColor(BG))
    p.setColor(QPalette.ColorRole.WindowText, QColor(TEXT))
    p.setColor(QPalette.ColorRole.Base, QColor(SURFACE))
    p.setColor(QPalette.ColorRole.AlternateBase, QColor(SURFACE_ALT))
    p.setColor(QPalette.ColorRole.Text, QColor(TEXT))
    p.setColor(QPalette.ColorRole.PlaceholderText, QColor(TEXT_MUTED))
    p.setColor(QPalette.ColorRole.Button, QColor(SURFACE_ALT))
    p.setColor(QPalette.ColorRole.ButtonText, QColor(TEXT))
    p.setColor(QPalette.ColorRole.ToolTipBase, QColor(PILL_BG))
    p.setColor(QPalette.ColorRole.ToolTipText, QColor(TEXT))
    p.setColor(QPalette.ColorRole.Highlight, QColor(SELECTION))
    p.setColor(QPalette.ColorRole.HighlightedText, QColor(TEXT))
    p.setColor(QPalette.ColorRole.Link, QColor(ACCENT))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor(OFFLINE))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor(OFFLINE))
    p.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor(OFFLINE))
    return p


def stylesheet() -> str:
    return f"""
QMainWindow, QDialog {{ background: {BG}; }}
QWidget {{ color: {TEXT}; font-size: 13px; }}
QToolTip {{ background: {PILL_BG}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}

QLineEdit {{
    background: {SURFACE}; border: 1px solid {BORDER}; border-radius: {RADIUS}px;
    padding: 7px 10px; selection-background-color: {SELECTION};
}}
QLineEdit:focus {{ border-color: {ACCENT}; }}

QPushButton {{
    background: {SURFACE_ALT}; border: 1px solid {BORDER}; border-radius: {RADIUS}px;
    padding: 7px 16px;
}}
QPushButton:hover {{ background: {HOVER}; }}
QPushButton:disabled {{ color: {OFFLINE}; }}
QPushButton:focus {{ border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: {TEXT_ON_ACCENT}; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; border-color: {ACCENT_HOVER}; }}
QPushButton#primary:disabled {{ background: {PILL_BG}; border-color: {PILL_BG}; color: {TEXT_MUTED}; }}

QPushButton#chip {{
    background: transparent; border: 1px solid {BORDER}; border-radius: 14px;
    padding: 5px 14px; color: {TEXT_MUTED};
}}
QPushButton#chip:hover {{ background: {HOVER}; color: {TEXT}; }}
QPushButton#chip:checked {{ background: {ACCENT}; border-color: {ACCENT}; color: {TEXT_ON_ACCENT}; font-weight: 600; }}

QTableView {{
    background: {SURFACE}; alternate-background-color: {SURFACE_ALT}; border: none;
    border-radius: {RADIUS}px; outline: 0; gridline-color: transparent;
    selection-background-color: {SELECTION}; selection-color: {TEXT};
}}
QTableView::item {{ border: none; padding: 0 {PAD}px; }}
QTableView::item:hover {{ background: {HOVER}; }}
QTableView::item:selected {{ background: {SELECTION}; }}
QTableView::item:selected:hover {{ background: {SELECTION}; }}
QTableView QLineEdit, QTableView QComboBox {{ border-radius: 4px; padding: 2px 6px; }}

QStatusBar {{ background: {BG}; color: {TEXT_MUTED}; }}
QStatusBar::item {{ border: none; }}
QMenu {{ background: {SURFACE_ALT}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: {SELECTION}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}

QScrollBar:vertical {{ background: transparent; width: 12px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 28px; margin: 2px; }}
QScrollBar::handle:vertical:hover {{ background: {OFFLINE}; }}
QScrollBar:horizontal {{ background: transparent; height: 12px; margin: 0; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 4px; min-width: 28px; margin: 2px; }}
QScrollBar::handle:horizontal:hover {{ background: {OFFLINE}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""


def apply(app) -> None:
    """Fusion style + dark palette + stylesheet for the whole application."""
    app.setStyle("Fusion")
    app.setPalette(palette())
    app.setStyleSheet(stylesheet())
