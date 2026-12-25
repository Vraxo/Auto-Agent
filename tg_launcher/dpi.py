import ctypes

_applied = False


def set_dpi_awareness() -> None:
    """Make this process DPI-aware (idempotent)."""
    global _applied
    if _applied:
        return
    _applied = True
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass