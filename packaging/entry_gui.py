"""Entry point compiled into Nookwatch.exe (the windowed app)."""

import sys

from nookwatch.ui.app import main

if __name__ == "__main__":
    sys.exit(main())
