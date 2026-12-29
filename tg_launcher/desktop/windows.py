"""Window discovery, state inspection and foreground handling.

The recurring problem this module solves: a window handle may exist while the
window is hidden (tray), minimized, cloaked (another virtual desktop) or hung.
All of those look "found" to naive code but cannot be screenshotted, so
:func:`is_usable` is the single predicate everything else checks.
"""

from __future__ import annotations

import ctypes
import logging
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from typing import Any

import pywintypes
import win32api
import win32con
import win32gui
import win32process

log = logging.getLogger(__name__)

_DWMWA_CLOAKED = 14

#: What ``DwmGetWindowAttribute`` reports about a cloak. A cloaked window exists
#: and can be enumerated, but is not composited — so it cannot be shown or
#: screenshotted, and every "found the window" test that ignores this lies.
CLOAK_APP = 0x1
CLOAK_SHELL = 0x2
CLOAK_INHERITED = 0x4

#: How long a reveal gets, how long one gets when something else is waiting on it,
#: and how often it is retried inside that budget.
REVEAL_TIMEOUT = 1.5
REVEAL_QUICK = 0.5
REVEAL_POLL = 0.15

#: ``ctypes.windll`` only exists on Windows; typing stubs disagree across platforms.
_windll: Any = getattr(ctypes, "windll", None)


def is_hung(hwnd: int) -> bool:
    """True if Windows considers the window's thread not responding."""
    try:
        return bool(_windll.user32.IsHungAppWindow(wintypes.HWND(hwnd)))
    except Exception:
        return False


def cloak_state(hwnd: int) -> int:
    """The DWM cloak flags for a window, ``0`` when it is on screen and composited."""
    try:
        cloaked = ctypes.c_int(0)
        hr = _windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            ctypes.c_uint(_DWMWA_CLOAKED),
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return int(cloaked.value) if hr == 0 else 0
    except Exception:
        return 0


def cloak_reason(hwnd: int) -> str | None:
    """Why a window is cloaked, in words that name the cause, or ``None``.

    The distinction matters to whoever has to fix it: a window the *shell* cloaked
    is on another virtual desktop (or held back by Windows), and nothing this
    process does will show it — while a window the *app* cloaked is the app's own
    doing and usually clears by itself.
    """
    state = cloak_state(hwnd)
    if not state:
        return None
    if state & CLOAK_SHELL:
        return "cloaked by the shell: another virtual desktop, or hidden by Windows"
    if state & CLOAK_APP:
        return "cloaked by the app itself"
    if state & CLOAK_INHERITED:
        return "cloaked along with the window that owns it"
    return f"cloaked (0x{state:x})"


def is_cloaked(hwnd: int) -> bool:
    """True if DWM has cloaked the window (present but not composited)."""
    return bool(cloak_state(hwnd))


def is_foreground(hwnd: int) -> bool:
    """True if ``hwnd`` is the foreground window."""
    try:
        return win32gui.GetForegroundWindow() == hwnd
    except Exception:
        return False


def is_usable(hwnd: int) -> bool:
    """True if the window exists, is visible, restored, not cloaked, and responsive."""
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


def get_client_size(hwnd: int) -> tuple[int, int]:
    """``(width, height)`` of the window's client area, or ``(0, 0)``."""
    try:
        _, _, width, height = win32gui.GetClientRect(hwnd)
    except Exception:
        return 0, 0
    return int(width), int(height)


def window_status(hwnd: int, *, foreground: bool = True) -> str:
    """Human-readable summary of why a window is or is not usable.

    ``foreground=False`` leaves the foreground check out, for the places where a
    window is being judged *before* anything has tried to focus it: reporting
    "not foreground" there states a fact that is not a defect and reads like one.
    """
    flags: list[str] = []
    try:
        if not win32gui.IsWindow(hwnd):
            return "window does not exist"
        if not win32gui.IsWindowVisible(hwnd):
            flags.append("hidden")
        if win32gui.IsIconic(hwnd):
            flags.append("minimized")
        cloaked = cloak_reason(hwnd)
        if cloaked is not None:
            flags.append(cloaked)
        if is_hung(hwnd):
            flags.append("not responding")
        if foreground and not is_foreground(hwnd):
            flags.append("not foreground")
    except Exception as exc:
        return f"error: {exc}"
    return ", ".join(flags) if flags else "usable"


def find_window_for_pids(
    pids: set[int],
    title_match: Callable[[str], bool] | None = None,
    include_hidden: bool = False,
) -> int | None:
    """Find a top-level window owned by any of ``pids``.

    By default only visible windows are considered. With ``include_hidden``,
    hidden windows are included too — useful for apps minimized to the tray,
    whose main window still exists but has been hidden. Visible windows are
    preferred over hidden ones, and windows whose title matches ``title_match``
    are preferred over the rest.
    """
    if not pids:
        return None

    candidates: list[tuple[int, str, bool]] = []

    def enum_callback(hwnd: int, _param: object) -> bool:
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
    except pywintypes.error as exc:
        if exc.args and exc.args[0] not in (0, 109):  # 109: ERROR_BROKEN_PIPE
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


@dataclass(frozen=True)
class WindowInfo:
    """A top-level window, its title and the size of its client area."""

    hwnd: int
    title: str
    width: int
    height: int


def sibling_windows(
    hwnd: int,
    *,
    min_width: int = 160,
    min_height: int = 160,
    limit: int = 6,
) -> list[WindowInfo]:
    """The same app's *other* usable windows, roomiest first.

    An app may put part of itself in a window of its own — Telegram gives a bot's
    mini-app one, with the chat left behind in the window it was opened from.
    Both belong to one process, so they are found by walking that process's
    top-level windows and dropping the one that was passed in.
    """
    if not hwnd:
        return []
    try:
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
    except Exception as exc:
        log.debug("could not read the window's process: %s", exc)
        return []

    found: list[WindowInfo] = []

    def enum_callback(candidate: int, _param: object) -> bool:
        if candidate == hwnd:
            return True
        try:
            _, candidate_pid = win32process.GetWindowThreadProcessId(candidate)
        except pywintypes.error:
            return True
        if candidate_pid != pid or not is_usable(candidate):
            return True
        width, height = get_client_size(candidate)
        if width < min_width or height < min_height:
            return True
        found.append(WindowInfo(candidate, win32gui.GetWindowText(candidate), width, height))
        return True

    try:
        win32gui.EnumWindows(enum_callback, None)
    except pywintypes.error as exc:
        if exc.args and exc.args[0] not in (0, 109):  # 109: ERROR_BROKEN_PIPE
            raise

    found.sort(key=lambda info: info.width * info.height, reverse=True)
    return found[:limit]


def wait_for_window(
    finder: Callable[[], int | None], timeout: float = 12.0, poll: float = 0.1
) -> int | None:
    """Poll ``finder`` until it returns a window handle or ``timeout`` elapses."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        hwnd = finder()
        if hwnd:
            return hwnd
        time.sleep(poll)
    return None


def reveal_window(hwnd: int, *, timeout: float | None = None) -> bool:
    """Make a hidden or minimized window usable again (e.g. minimized to tray).

    One pass is not enough. A window that has just been restored, or one the shell
    is still waking up, is visible-but-unusable for a moment, and a reveal that
    looked once turned that moment into a failed run ("cloaked, not foreground"
    before the run had even started). So the show/restore pair is retried until
    the window is *usable* or the budget runs out.

    Returns True only if the window is usable afterwards: visible, restored, not
    cloaked, not hung. A window the shell cloaked because it belongs to another
    virtual desktop stays unusable whatever is tried here — that is reported, not
    papered over.
    """
    if not win32gui.IsWindow(hwnd):
        return False
    budget = REVEAL_TIMEOUT if timeout is None else timeout
    deadline = time.monotonic() + max(0.0, budget)
    while True:
        if not win32gui.IsWindowVisible(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_SHOWNORMAL)
        elif win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        if is_usable(hwnd):
            return True
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        time.sleep(min(REVEAL_POLL, remaining))


def focus_window(hwnd: int) -> bool:
    """Bring a window to the foreground, restoring it if hidden or minimized.

    Windows only grants ``SetForegroundWindow`` to the process that owns the
    foreground window; briefly tapping Alt is the long-standing workaround that
    makes the call succeed. The window keeps its current size and position (it
    is never maximized).

    Returns True only if the window is genuinely usable and in the foreground
    afterwards; refuses to report success for a hung or cloaked window.
    """
    if not reveal_window(hwnd, timeout=REVEAL_QUICK):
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
        if is_foreground(hwnd) and is_usable(hwnd):
            return True
        time.sleep(0.15)

    # Last resort: the minimize/restore pair gives the window a fresh
    # activation opportunity on some shells.
    log.debug("SetForegroundWindow did not stick; trying minimize/restore")
    try:
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        time.sleep(0.08)
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    except pywintypes.error as exc:
        log.debug("minimize/restore fallback failed: %s", exc)
        return False
    time.sleep(0.1)
    return is_foreground(hwnd) and is_usable(hwnd)


def foreground_title() -> str:
    """Title of the current foreground window (for diagnostics)."""
    try:
        return win32gui.GetWindowText(win32gui.GetForegroundWindow())
    except Exception:
        return ""
