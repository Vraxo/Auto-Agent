"""tg_launcher — drive Telegram's Windows UI with vision, not APIs.

The package is import-safe on any platform: Windows-only modules are imported
lazily, so the pure logic (geometry, template matching, step orchestration) can
be used and tested outside Windows.

Public entry points::

    python -m tg_launcher           # CLI
    python automate.py              # legacy entry point
    from tg_launcher import launch_telegram
"""

from __future__ import annotations

from typing import Any

__version__ = "1.6.0"

__all__ = ["__version__", "launch_telegram", "launch_telegram_report"]


def __getattr__(name: str) -> Any:
    """Lazily expose the Telegram recipe (it needs Windows to import)."""
    if name == "launch_telegram":
        from tg_launcher.telegram.recipe import launch_telegram

        return launch_telegram
    if name == "launch_telegram_report":
        from tg_launcher.telegram.recipe import launch_telegram_report

        return launch_telegram_report
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
