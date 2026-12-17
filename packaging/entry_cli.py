"""Entry point compiled into nookwatch-cli.exe (the console tool)."""

import sys

from nookwatch.cli import main

if __name__ == "__main__":
    sys.exit(main())
