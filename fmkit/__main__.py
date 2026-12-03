"""Allow ``python -m fmkit`` as an alternative to the ``fmk`` script."""

from __future__ import annotations

from fmkit.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
