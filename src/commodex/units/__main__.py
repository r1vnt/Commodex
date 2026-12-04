"""Allow ``python -m commodex.units`` to invoke the Commodex conversion CLI."""
from __future__ import annotations

from commodex.core.units.cli import main

if __name__ == "__main__":  # pragma: no cover
    main()
