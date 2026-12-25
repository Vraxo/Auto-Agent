import time

import numpy as np
import uiautomation as auto
import win32gui

from .capture import grab_client_rgb
from .config import DEBUG_UIA, PASSCODE
from .geometry import aspect_ratio, col_extent, fill_ratio, row_bands
from .windows import focus_window

_UIA_LOCK_CHECKS = (
    ("EditControl", "Your passcode"),
    ("TextControl", "Enter your local passcode"),
    ("TextControl", "Your passcode"),
    ("ButtonControl", "Submit"),
)


def lock_screen_in_array(arr: np.ndarray) -> bool:
    """
    Visually detect the passcode screen: a large solid accent-colored rounded
    button ("Submit"), with the thin accent input underline above it and the
    "Log out" link below it, on the dark lock-screen background.
    """
    h, w, _ = arr.shape
    if w < 150 or h < 150:
        return False

    a = arr.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]

    accent = (
        (b > 170)
        & ((b - r) > 20)
        & ((b - g) > 15)
        & (r > 30)
        & (g > 30)
    )

    if int(accent.sum()) < 1200:
        return False

    for y0, y1 in row_bands(accent, min_pixels=80):
        bh = y1 - y0 + 1
        if bh < 18:
            continue

        extent = col_extent(accent, y0, y1)
        if extent is None:
            continue
        x0, x1 = extent
        bw = x1 - x0 + 1
        if bw < 100:
            continue

        if not (2.5 <= aspect_ratio(bw, bh) <= 12.0):
            continue
        if fill_ratio(accent, y0, y1, x0, x1) < 0.55:
            continue

        if x0 >= 45:
            side = arr[y0:y1 + 1, x0 - 40:x0 - 5]
        elif x1 <= w - 45:
            side = arr[y0:y1 + 1, x1 + 5:x1 + 40]
        else:
            side = None
        if side is not None and side.size > 0 and float(side.mean()) > 110:
            continue

        up0 = max(0, y0 - 320)
        up1 = max(0, y0 - 5)
        if up1 <= up0:
            continue
        upper_rows = accent[up0:up1, :].sum(axis=1)
        if not np.any((upper_rows >= 0.4 * bw) & (upper_rows <= 1.4 * bw)):
            continue

        down0 = min(h, y1 + 5)
        down1 = min(h, y1 + 220)
        if down1 <= down0 or int(accent[down0:down1, :].sum()) < 30:
            continue

        return True

    return False


def uia_has_lock_screen(tg) -> bool:
    """Fast UIA check for the lock screen controls (no waiting)."""
    if tg is None:
        return False
    for method_name, name in _UIA_LOCK_CHECKS:
        try:
            ctrl = getattr(tg, method_name)(Name=name, searchDepth=15)
            if ctrl.Exists(0):
                return True
        except Exception:
            pass
    return False


def _unlock_with_pin(hwnd: int, verify_timeout: float = 2.0) -> str:
    """Type the PIN, press Enter, and verify the lock screen disappeared."""
    if win32gui.GetForegroundWindow() != hwnd:
        focus_window(hwnd)
        if win32gui.GetForegroundWindow() != hwnd:
            return "foreground_failed"

    auto.SendKeys(f"{PASSCODE}{{Enter}}", interval=0.01)

    deadline = time.time() + verify_timeout
    while time.time() < deadline:
        arr = grab_client_rgb(hwnd)
        if arr is not None and not lock_screen_in_array(arr):
            try:
                tg = auto.ControlFromHandle(hwnd)
            except Exception:
                tg = None
            if not uia_has_lock_screen(tg):
                return "unlocked"
        time.sleep(0.05)
    return "pin_failed"


def wait_and_unlock(hwnd: int, timeout: float, main_ui_detector=None) -> str:
    """
    Poll until either the lock screen or the main UI is detected.

    Returns:
      "unlocked"          — lock screen detected, PIN entered, screen cleared
      "already_unlocked"  — main UI visible; no PIN needed
      "pin_failed"        — PIN sent but lock screen still visible afterwards
      "foreground_failed" — could not focus Telegram to type the PIN
      "unknown"           — neither screen detected within timeout
    """
    deadline = time.time() + timeout
    try:
        tg = auto.ControlFromHandle(hwnd)
    except Exception:
        tg = None

    while time.time() < deadline:
        if win32gui.GetForegroundWindow() != hwnd:
            focus_window(hwnd)
            time.sleep(0.05)
            if win32gui.GetForegroundWindow() != hwnd:
                time.sleep(0.1)
                continue

        arr = grab_client_rgb(hwnd)
        if arr is not None and lock_screen_in_array(arr):
            return _unlock_with_pin(hwnd)
        if uia_has_lock_screen(tg):
            return _unlock_with_pin(hwnd)

        if arr is not None and main_ui_detector is not None and main_ui_detector(arr):
            return "already_unlocked"

        time.sleep(0.05)

    return "unknown"


def dump_telegram_uia(hwnd: int) -> None:
    """Debug: print the UIA tree under Telegram's window (TG_DEBUG=1)."""
    try:
        tg = auto.ControlFromHandle(hwnd)
    except Exception as e:
        print("UIA root failed:", e)
        return
    if not tg:
        print("No UIA root for Telegram window.")
        return
    stack = [(tg, 0)]
    count = 0
    start = time.time()
    while stack and count < 500 and time.time() - start < 4.0:
        ctrl, depth = stack.pop()
        count += 1
        try:
            nm = ctrl.Name
            ct = ctrl.ControlTypeName
        except Exception:
            nm, ct = "", ""
        print("  " * depth + f"{ct} | {nm!r}")
        if depth < 8:
            try:
                for ch in ctrl.GetChildren():
                    stack.append((ch, depth + 1))
            except Exception:
                pass