"""Entry point for `python -m tracker`.

The fallback that works everywhere. If the launcher scripts are not usable on a
machine - PowerShell execution policy, a venv in an unexpected place, a shell
that is neither bash nor cmd - this still runs, given any Python 3.9+ with the
dependencies importable.
"""
import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
