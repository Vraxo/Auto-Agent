"""Detect and clear Telegram's local passcode screen.

Two independent signals are used: a visual detector (works regardless of
accessibility settings) and a UI Automation query (fast and exact when
available). Either one firing is enough to act.
"""

from __future__ import annotations

import logging
import time

import uiautomation as auto

from .capture import grab_client_rgb
from .config import get_settings
from .detectors import lock_screen_in_array
from .windows import focus_window, is_foreground

log = logging.getLogger(__name__)

_UIA_LOCK_CHECKS = (
    ("EditControl", "Your passcode"),
    ("TextControl", "Enter your local passcode"),
    ("TextControl", "Your passcode"),
    ("ButtonControl", "Submit"),
)

__all__ = [
    "dump_telegram_uia",
    "lock_screen_in_array",
    "uia_has_lock_screen",
    "wait_and_unlock",
]


def uia_has_lock_screen(tg) -> bool:
    """Fast UIA check for the lock screen controls (no waiting)."""
    if tg is None:
        return False
    for method_name, name in _UIA_LOCK_CHECKS:
        try:
            control = getattr(tg, method_name)(Name=name, searchDepth=15)
            if control.Exists(0):
                return True
        except Exception:
            continue
    return False


def _root_control(hwnd: int):
    try:
        return auto.ControlFromHandle(hwnd)
    except Exception as exc:
        log.debug("UIA root for hwnd %r failed: %s", hwnd, exc)
        return None


def _unlock_with_pin(hwnd: int, verify_timeout: float = 2.0) -> str:
    """Type the PIN, press Enter, and verify the lock screen disappeared."""
    if not is_foreground(hwnd) and not focus_window(hwnd):
        return "foreground_failed"

    auto.SendKeys(f"{get_settings().passcode}{{Enter}}", interval=0.01)

    root = _root_control(hwnd)
    deadline = time.monotonic() + verify_timeout
    while time.monotonic() < deadline:
        frame = grab_client_rgb(hwnd)
        if frame is not None and not lock_screen_in_array(frame) and not uia_has_lock_screen(root):
            return "unlocked"
        time.sleep(0.05)
    return "pin_failed"


def wait_and_unlock(hwnd: int, timeout: float, main_ui_detector=None) -> str:
    """Poll until either the lock screen or the main UI is detected.

    Returns:
      ``"unlocked"``          — lock screen detected, PIN entered, screen cleared
      ``"already_unlocked"``  — main UI visible; no PIN needed
      ``"pin_failed"``        — PIN sent but lock screen still visible afterwards
      ``"foreground_failed"`` — could not focus Telegram to type the PIN
      ``"unknown"``           — neither screen detected within timeout
    """
    deadline = time.monotonic() + timeout
    root = _root_control(hwnd)
    poll = get_settings().poll_interval

    while time.monotonic() < deadline:
        # Focus only when needed: focus_window taps Alt, which would close menus.
        if not is_foreground(hwnd) and not focus_window(hwnd):
            time.sleep(0.1)
            continue

        frame = grab_client_rgb(hwnd)
        if frame is not None and lock_screen_in_array(frame):
            log.debug("lock screen detected visually")
            return _unlock_with_pin(hwnd)
        if uia_has_lock_screen(root):
            log.debug("lock screen detected through UIA")
            return _unlock_with_pin(hwnd)

        if frame is not None and main_ui_detector is not None and main_ui_detector(frame):
            return "already_unlocked"

        time.sleep(poll)

    return "unknown"


def dump_telegram_uia(hwnd: int) -> None:
    """Debug: print the UIA tree under Telegram's window (``TG_DEBUG=1``)."""
    root = _root_control(hwnd)
    if not root:
        log.info("no UIA root for the Telegram window")
        return

    stack = [(root, 0)]
    count = 0
    started = time.monotonic()
    while stack and count < 500 and time.monotonic() - started < 4.0:
        control, depth = stack.pop()
        count += 1
        try:
            name = control.Name
            kind = control.ControlTypeName
        except Exception:
            name, kind = "", ""
        log.info("%s%s | %r", "  " * depth, kind, name)
        if depth < 8:
            try:
                for child in control.GetChildren():
                    stack.append((child, depth + 1))
            except Exception:
                continue
