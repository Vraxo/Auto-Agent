"""Client-area screenshots.

``grab_client_rgb`` returns the window's client area as an RGB numpy array. It
refuses to capture windows that are hidden, minimized, cloaked, hung or (by
default) not in the foreground: a capture of a non-painting window silently
grabs whatever happens to be on screen at those coordinates, and template
matching would then "match" unrelated content.
"""

from __future__ import annotations

import contextlib
import logging
import threading
from types import ModuleType

import numpy as np
import win32gui
from PIL import ImageGrab

from tg_launcher.desktop.windows import is_foreground, is_usable

log = logging.getLogger(__name__)

#: Smallest client area worth capturing (pixels, per side).
MIN_CLIENT_SIZE = 120

_guard = threading.Lock()
_grab_lock = threading.Lock()
_mss_module: ModuleType | None = None
_mss_instance: object | None = None
_mss_unavailable = False
_mss_checked = False


def _mss_instance_or_none():
    """Lazily create the shared ``mss`` grabber (``None`` when unavailable)."""
    global _mss_module, _mss_instance, _mss_unavailable, _mss_checked
    with _guard:
        if not _mss_checked:
            _mss_checked = True
            try:
                import mss as mss_module  # optional dependency

                _mss_module = mss_module
                _mss_instance = mss_module.mss()
            except Exception as exc:  # missing package or no display
                log.debug("mss unavailable, falling back to PIL: %s", exc)
                _mss_unavailable = True
                _mss_instance = None
        return _mss_instance


def close_capture() -> None:
    """Release the shared ``mss`` handle (e.g. before interpreter shutdown)."""
    global _mss_instance, _mss_checked, _mss_unavailable
    with _guard:
        instance = _mss_instance
        _mss_instance = None
        _mss_checked = False
        _mss_unavailable = False
    close = getattr(instance, "close", None)
    if callable(close):
        with contextlib.suppress(Exception):  # pragma: no cover - best effort
            close()


def client_rect_on_screen(hwnd: int) -> tuple[int, int, int, int] | None:
    """Screen-space ``(left, top, width, height)`` of the client area, or ``None``."""
    try:
        left, top = win32gui.ClientToScreen(hwnd, (0, 0))
        _, _, width, height = win32gui.GetClientRect(hwnd)
    except Exception as exc:
        log.debug("could not measure client area of %r: %s", hwnd, exc)
        return None
    if width < MIN_CLIENT_SIZE or height < MIN_CLIENT_SIZE:
        return None
    return int(left), int(top), int(width), int(height)


def grab_client_rgb(
    hwnd: int,
    require_usable: bool = True,
    require_foreground: bool = True,
) -> np.ndarray | None:
    """Capture the window's client area as an RGB ``uint8`` array.

    Returns ``None`` when the window cannot be captured for any reason; callers
    treat that as "no frame yet" and keep polling.
    """
    if not hwnd:
        return None
    if require_usable and not is_usable(hwnd):
        return None
    if require_foreground and not is_foreground(hwnd):
        return None

    rect = client_rect_on_screen(hwnd)
    if rect is None:
        return None
    left, top, width, height = rect

    instance = _mss_instance_or_none()
    if instance is not None:
        try:
            with _grab_lock:
                shot = instance.grab({"left": left, "top": top, "width": width, "height": height})
            arr = np.frombuffer(bytes(shot.rgb), dtype=np.uint8).reshape(shot.height, shot.width, 3)
            if arr.shape[0] == height and arr.shape[1] == width:
                return arr
            log.debug(
                "mss returned %dx%d, expected %dx%d", arr.shape[1], arr.shape[0], width, height
            )
        except Exception as exc:  # fall through to PIL
            log.debug("mss grab failed: %s", exc)

    try:
        image = ImageGrab.grab(
            bbox=(left, top, left + width, top + height),
            all_screens=True,
        ).convert("RGB")
        return np.asarray(image, dtype=np.uint8)
    except Exception as exc:
        log.debug("PIL grab failed: %s", exc)
        return None
