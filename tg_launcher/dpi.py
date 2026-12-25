"""DPI awareness.

Without this, Windows lies about sizes on scaled displays: ``GetClientRect``
returns logical pixels while screen grabs return physical pixels, so every
template match lands in the wrong place. The process is made per-monitor DPI
aware exactly once, before any window or screenshot call.
"""

from __future__ import annotations

import ctypes
import logging
import sys

log = logging.getLogger(__name__)

_applied = False


def set_dpi_awareness() -> bool:
    """Make this process DPI-aware (idempotent). Returns True on success."""
    global _applied
    if _applied:
        return True
    _applied = True

    if sys.platform != "win32":
        log.debug("not running on Windows; DPI awareness skipped")
        return False

    # PROCESS_PER_MONITOR_DPI_AWARE = 2 (Windows 8.1+).
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return True
    except Exception as exc:
        log.debug("SetProcessDpiAwareness failed: %s", exc)

    try:
        ctypes.windll.user32.SetProcessDPIAware()
        return True
    except Exception as exc:
        log.warning("could not enable DPI awareness: %s", exc)
        return False


def is_dpi_aware() -> bool | None:
    """Current DPI awareness, or ``None`` when it cannot be determined."""
    if sys.platform != "win32":
        return None
    try:
        # 0 = unaware, 1 = system aware, 2 = per-monitor aware.
        return bool(ctypes.windll.shcore.GetProcessDpiAwareness(None))
    except Exception:
        try:
            return bool(ctypes.windll.user32.IsProcessDPIAware())
        except Exception:
            return None
