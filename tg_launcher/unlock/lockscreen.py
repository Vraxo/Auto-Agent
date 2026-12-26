"""Windows glue for the generic unlock action.

The unlock *logic* lives in :mod:`tg_launcher.unlock.unlock`; this module provides the
Windows side of it — UI Automation queries, typed keys, screen grabs and focus —
plus Telegram's control names. Nothing here decides *when* to unlock.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import uiautomation as auto

from tg_launcher.core.detectors import lock_screen_in_array
from tg_launcher.desktop import capture, windows
from tg_launcher.unlock.unlock import PasscodeScreen, UiaChecks, UnlockIO
from tg_launcher.unlock.unlock import wait_and_unlock as _wait_and_unlock

log = logging.getLogger(__name__)

#: UI Automation controls that only exist on Telegram's passcode screen.
TELEGRAM_UIA_CHECKS: UiaChecks = (
    ("EditControl", "Your passcode"),
    ("TextControl", "Enter your local passcode"),
    ("TextControl", "Your passcode"),
    ("ButtonControl", "Submit"),
)

__all__ = [
    "TELEGRAM_UIA_CHECKS",
    "dump_telegram_uia",
    "dump_uia_tree",
    "lock_screen_in_array",
    "passcode_screen",
    "send_keys_to",
    "uia_has_controls",
    "uia_has_lock_screen",
    "wait_and_unlock",
    "windows_io",
]


def _root_control(hwnd: int) -> Any | None:
    try:
        return auto.ControlFromHandle(hwnd)
    except Exception as exc:
        log.debug("UIA root for hwnd %r failed: %s", hwnd, exc)
        return None


def uia_has_lock_screen(root: Any, checks: UiaChecks = TELEGRAM_UIA_CHECKS) -> bool:
    """Fast UIA check for passcode-screen controls (no waiting)."""
    if root is None or not checks:
        return False
    for method_name, name in checks:
        try:
            control = getattr(root, method_name)(Name=name, searchDepth=15)
            if control.Exists(0):
                return True
        except Exception:
            continue
    return False


def uia_has_controls(hwnd: int, checks: UiaChecks) -> bool:
    """``UnlockIO.uia_present``: ask the window's UIA tree for ``checks``."""
    if not checks:
        return False
    return uia_has_lock_screen(_root_control(hwnd), checks)


def send_keys_to(hwnd: int, keys: str) -> None:
    """Type ``keys`` into ``hwnd``, focusing it first if necessary."""
    if not windows.is_foreground(hwnd) and not windows.focus_window(hwnd):
        log.warning("cannot type into hwnd %r: it is not in the foreground", hwnd)
        return
    auto.SendKeys(keys, interval=0.01)


def windows_io() -> UnlockIO:
    """The Windows implementation of the unlock I/O.

    Attributes are looked up on the modules at call time, so tests can patch
    ``capture.grab_client_rgb`` and friends.
    """
    return UnlockIO(
        grab=lambda hwnd: capture.grab_client_rgb(hwnd),
        focus=windows.focus_window,
        is_foreground=windows.is_foreground,
        send_keys=send_keys_to,
        uia_present=uia_has_controls,
        sleep=time.sleep,
    )


def passcode_screen(main_ui_detector=None) -> PasscodeScreen:
    """Telegram's passcode screen description."""
    return PasscodeScreen(
        detector=lock_screen_in_array,
        uia_checks=TELEGRAM_UIA_CHECKS,
        main_ui_detector=main_ui_detector,
    )


def wait_and_unlock(hwnd: int, timeout: float, main_ui_detector=None) -> str:
    """Unlock Telegram's passcode screen on this machine (back-compatible)."""
    return _wait_and_unlock(
        hwnd,
        timeout,
        screen=passcode_screen(main_ui_detector),
        io=windows_io(),
    )


def dump_uia_tree(hwnd: int, max_depth: int = 8, max_nodes: int = 500) -> None:
    """Debug: log the UIA tree under ``hwnd`` (``TG_DEBUG=1``)."""
    root = _root_control(hwnd)
    if not root:
        log.info("no UIA root for hwnd %r", hwnd)
        return

    stack = [(root, 0)]
    visited = 0
    started = time.monotonic()
    while stack and visited < max_nodes and time.monotonic() - started < 4.0:
        control, depth = stack.pop()
        visited += 1
        try:
            name = control.Name
            kind = control.ControlTypeName
        except Exception:
            name, kind = "", ""
        log.info("%s%s | %r", "  " * depth, kind, name)
        if depth < max_depth:
            try:
                for child in control.GetChildren():
                    stack.append((child, depth + 1))
            except Exception:
                continue


#: Previous name of :func:`dump_uia_tree`.
dump_telegram_uia = dump_uia_tree
