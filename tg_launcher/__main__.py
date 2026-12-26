"""Allow ``python -m tg_launcher``."""

from __future__ import annotations

from tg_launcher.app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
