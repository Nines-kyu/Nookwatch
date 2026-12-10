"""The core package must stay free of UI and Qt imports so it can run headless."""

import ast
from pathlib import Path

CORE = Path(__file__).resolve().parent.parent / "nookwatch" / "core"


def _imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_core_does_not_import_ui_or_qt():
    offenders = []
    for path in CORE.rglob("*.py"):
        for name in _imported_modules(path):
            if name.startswith(("PySide6", "nookwatch.ui")):
                offenders.append(f"{path.name}: {name}")
    assert offenders == []
