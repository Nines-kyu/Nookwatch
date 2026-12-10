"""Desktop app entry point."""

from __future__ import annotations

import logging
import sys

from PySide6.QtWidgets import QApplication

from nookwatch.core import settings as settings_mod
from nookwatch.core.storage import Store
from nookwatch.ui.controller import Controller
from nookwatch.ui.main_window import MainWindow


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv if argv is None else argv
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    app = QApplication(argv)
    app.setApplicationName("Nookwatch")

    store = Store()
    controller = Controller(store, settings_mod.load())
    window = MainWindow(controller)
    window.show()
    try:
        return app.exec()
    finally:
        controller.shutdown()
        store.close()


if __name__ == "__main__":
    sys.exit(main())
