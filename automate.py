"""Legacy entry point: ``python automate.py [options]``.

Kept so existing shortcuts keep working. It forwards to the CLI, so
``python automate.py --dry-run`` and ``python -m tg_launcher --dry-run`` are
equivalent.
"""

from __future__ import annotations

from tg_launcher.app.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
