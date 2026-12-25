import ctypes
import time
from ctypes import wintypes
from typing import Callable

import pywintypes
import win32api
import win32con
import win32gui
import win32process

_DWMWA_CLOAKED = 14


def is_hung(hwnd: int) -> bool:
    """True if Windows considers the window's thread not responding."""
    try:
        return bool(ctypes.windll.user32.IsHungAppWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False


def is_cloaked(hwnd: int) -> bool:
    """True if DWM has cloaked the window (present but not composited)."""
    try:
        cloaked = ctypes.c_int(0)
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(_DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0
    except Exception:
        return False


def is_foreground(hwnd: int) -> bool:
    try:
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


def is_usable(hwnd: int) -> bool:
    """True if the window exists, is visible, restored, and responsive."""
    try:
        if not win32gui.IsWindow(hwnd):
            return False
        if not win32gui.IsWindowVisible(hwnd):
            return False
        if win32gui.IsIconic(hwnd):
            return False
        if is_cloaked(hwnd):
            return False
        if is_hung(hwnd):
            return False
    except Exception:
        return False
    return True


def window_status(hwnd: int) -> str:
    """Human-readable summary of why a window is or is not usable."""
    flags: list[str] = []
    try:
        if not win32gui.IsWindow(hwnd):
            return "window does not exist"
        if not win32gui.IsWindowVisible(hwnd):
            flags.append("hidden")
        if win32gui.IsIconic(hwnd):
            flags.append("minimized")
        if is_cloaked(hwnd):
            flags.append("cloaked")
        if is_hung(hwnd):
            flags.append("not responding")
        if not is_foreground(hwnd):
            flags.append("not foreground")
    except Exception as e:
        return f"error: {e}"
    return ", ".join(flags) if flags else "usable"


def find_window_for_pids(
    pids: set[int],
    title_match: Callable[[str], bool] | None = None,
    include_hidden: bool = False,
) -> int | None:
    """Find a top-level window owned by any of `pids`.

    By default only visible windows are considered. With include_hidden=True,
    hidden windows are included too - useful for apps minimized to the tray,
    whose main window still exists but has been hidden. Visible windows are
    preferred over hidden ones.
    """
    if not pids:
        return None

    candidates: list[tuple[int, str, bool]] = []

    def enum_callback(hwnd, _):
        visible = bool(win32gui.IsWindowVisible(hwnd))
        if not include_hidden and not visible:
            return True
        try:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
        except pywintypes.error:
            return True
        if pid not in pids:
            return True
        title = win32gui.GetWindowText(hwnd)
        if title:
            candidates.append((hwnd, title, visible))
        return True

    try:
        win32gui.EnumWindows(enum_callback, None)
    except pywintypes.error as e:
        if e.args[0] not in (0, 109):
            raise

    if not candidates:
        return None

    matches = candidates
    if title_match is not None:
        titled = [c for c in candidates if title_match(c[1].strip())]
        if titled:
            matches = titled

    for hwnd, _title, visible in matches:
        if visible:
            return hwnd
    return matches[0][0]


def wait_for_window(
    finder: Callable[[], int | None], timeout: float = 12.0
) -> int | None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        hwnd = finder()
        if hwnd:
            return hwnd
        time.sleep(0.1)
    return None


def reveal_window(hwnd: int) -> bool:
    """Make a hidden or minimized window visible again (e.g. minimized to tray).

    Returns True only if the window is actually *usable* afterwards (visible,
    restored, not cloaked, not hung) — a window that flips IsWindowVisible but
    is hung or cloaked still counts as failure.
    """
    if not win32gui.IsWindow(hwnd):
        return False
    if not win32gui.IsWindowVisible(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
        time.sleep(0.15)
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        time.sleep(0.15)
    return is_usable(hwnd)


def focus_window(hwnd: int) -> bool:
    """
    Bring a window to the foreground, restoring it if hidden or minimized.
    Does NOT maximize - the window keeps its current size and position.

    Returns True only if the window is genuinely usable and foreground
    afterwards; refuses to report success for a hung/cloaked window.
    """
    if not reveal_window(hwnd):
        return False

    for _ in range(3):
        win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
        time.sleep(0.05)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except pywintypes.error:
            pass
        finally:
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)

        time.sleep(0.1)
        if win32gui.GetForegroundWindow() == hwnd and is_usable(hwnd):
            return True
        time.sleep(0.15)

    win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
    time.sleep(0.08)
    win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    time.sleep(0.1)
    return win32gui.GetForegroundWindow() == hwnd and is_usable(hwnd)