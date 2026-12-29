"""Screen I/O used by the declarative click steps.

``wait_for_visual`` polls the app until a detector fires and
``click_at_client`` moves and clicks inside the window's client area. The
Windows imports are done inside the functions so that this module — and the
step definitions that build on it — stay importable (and testable) on any OS.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from tg_launcher.core.config import get_settings

log = logging.getLogger(__name__)

#: Seconds to let a cursor move land before turning the wheel. The move is a message
#: like any other: a wheel sent in the same breath can arrive before the window under
#: the pointer has been told about it, and a web view that is not yet hovered drops it.
WHEEL_SETTLE = 0.03

#: Seconds to let one key press land before the next.
KEY_SETTLE = 0.02

#: Arrow presses one wheel notch is worth, for a page that will not take the wheel.
#: An arrow key moves a Chromium page about a line, a wheel notch about three.
ARROWS_PER_NOTCH = 4

#: Most arrow presses for a single look, so a big step cannot fling the page away.
MAX_KEY_PRESSES = 8


def coords_of(result: Any) -> tuple[float, float] | None:
    """Extract ``(x, y)`` from a detection, a tuple, or anything with ``cx/cy``."""
    if isinstance(result, (tuple, list)) and len(result) >= 2:
        x, y = result[0], result[1]
        if isinstance(x, (int, float)) and isinstance(y, (int, float)):
            return float(x), float(y)
        return None
    x, y = getattr(result, "cx", None), getattr(result, "cy", None)
    if isinstance(x, (int, float)) and isinstance(y, (int, float)):
        return float(x), float(y)
    return None


def wait_for_visual(
    hwnd: int,
    detector: Callable[[Any], Any],
    timeout: float | None = None,
    poll: float | None = None,
    ensure_foreground: bool = True,
    stable: bool = True,
    stable_tol: float | None = None,
) -> Any | None:
    """Poll the window's client area until ``detector(frame_rgb)`` is truthy.

    With ``stable=True`` (the default) a detection must repeat on two
    consecutive polls at nearly the same position (within ``stable_tol`` px).
    That avoids clicking UI elements that are still mid-animation.
    """
    from tg_launcher.desktop.capture import grab_client_rgb

    settings = get_settings()
    timeout = settings.step_timeout if timeout is None else timeout
    poll = settings.poll_interval if poll is None else poll
    stable_tol = settings.stable_tolerance if stable_tol is None else stable_tol

    deadline = time.monotonic() + timeout
    previous: Any | None = None

    while time.monotonic() < deadline:
        if ensure_foreground:
            import win32gui

            if win32gui.GetForegroundWindow() != hwnd:
                from tg_launcher.desktop.windows import focus_window

                focus_window(hwnd)
                time.sleep(poll)
                continue

        frame = grab_client_rgb(hwnd)
        result = detector(frame) if frame is not None else None

        if not result:
            previous = None
        elif not stable:
            return result
        elif previous is None:
            # First sighting: confirm it on the next poll before acting on it.
            previous = result
        else:
            first = coords_of(previous)
            second = coords_of(result)
            if first is None or second is None:
                return result
            if abs(first[0] - second[0]) <= stable_tol and abs(first[1] - second[1]) <= stable_tol:
                return result
            previous = result

        time.sleep(poll)

    log.debug("timed out after %.1fs waiting for a visual match", timeout)
    return None


def type_text(ctx: Any, text: str, interval: float = 0.01) -> None:
    """Focus the window and type ``text`` into it.

    ``text`` uses uiautomation's syntax, so ``"{Enter}"`` presses Enter and
    ``"^a"`` is Ctrl+A. In dry-run mode nothing is typed.
    """
    if getattr(ctx, "dry_run", False):
        log.info("dry-run: would type %r", text)
        return

    import uiautomation as auto

    from tg_launcher.desktop.windows import focus_window, is_foreground

    if not is_foreground(ctx.hwnd) and not focus_window(ctx.hwnd):
        raise RuntimeError("could not focus the window to type into")
    auto.SendKeys(text, interval=interval)


def click_at_screen(
    ctx: Any,
    sx: int,
    sy: int,
    duration: float | None = None,
    settle: float | None = None,
) -> tuple[int, int]:
    """Click at screen coordinates, returning the client point that was clicked.

    UI Automation reports rectangles in screen space while the steps think in
    client space, so this is the one conversion point.
    """
    import win32gui

    cx, cy = win32gui.ScreenToClient(ctx.hwnd, (int(sx), int(sy)))
    click_at_client(ctx, int(cx), int(cy), duration=duration, settle=settle)
    return int(cx), int(cy)


def move_to_screen(ctx: Any, sx: int, sy: int) -> bool:
    """Put the cursor on a screen point without clicking it.

    Some controls only exist while the pointer is over them (a chat row's action
    pill), so the way to see one is to hover the row and look again. Returns
    False in dry-run mode, where the pointer is left alone.
    """
    if getattr(ctx, "dry_run", False):
        log.info("dry-run: would move the pointer to screen (%d,%d)", sx, sy)
        return False

    import win32gui

    from tg_launcher.desktop.mouse import smooth_move
    from tg_launcher.desktop.windows import focus_window

    if win32gui.GetForegroundWindow() != ctx.hwnd:
        focus_window(ctx.hwnd)
        time.sleep(0.05)
    smooth_move(int(sx), int(sy))
    return True


def scroll_at_client(ctx: Any, cx: int, cy: int, notches: float) -> None:
    """Wheel the content under a client point: positive scrolls up, negative down.

    ``notches`` may be a fraction, which a browser honours — the way to move a
    page by less than a whole notch is to ask for less than one.

    The wheel goes to whatever is under the pointer, and a web view scrolls only
    while the pointer is over its content, so the pointer is placed first. Unlike
    a click this also happens in dry-run mode: what a step wants to press is
    below the fold, and a dry run that never scrolled could not report it.
    """
    import win32gui

    from tg_launcher.desktop.mouse import scroll, smooth_move
    from tg_launcher.desktop.windows import focus_window

    if win32gui.GetForegroundWindow() != ctx.hwnd:
        focus_window(ctx.hwnd)
        time.sleep(0.05)
    sx, sy = win32gui.ClientToScreen(ctx.hwnd, (int(cx), int(cy)))
    smooth_move(sx, sy)
    time.sleep(WHEEL_SETTLE)
    scroll(notches)


def key_scroll_at_page(ctx: Any, notches: float) -> None:
    """Scroll the page with the arrow keys: negative ``notches`` scrolls down.

    The wheel is the polite way to move a web view, and the only one that always
    works — but a page that takes the wheel for itself (a chart, a canvas, a handler
    that calls ``preventDefault``) still moves on the keyboard, which goes to the
    focused document rather than to whatever happens to be under the pointer. Keys
    are also what this project already uses to open Telegram's own menu, so injected
    key presses are known to land on these windows.

    Like the wheel this happens in dry-run mode too: what a step wants to press is
    below the fold, and a dry run that never scrolled could not report it.
    """
    import win32api
    import win32con

    from tg_launcher.desktop.windows import focus_window

    presses = max(1, min(MAX_KEY_PRESSES, round(abs(notches) * ARROWS_PER_NOTCH)))
    key = win32con.VK_DOWN if notches < 0 else win32con.VK_UP
    focus_window(ctx.hwnd)
    for _ in range(presses):
        win32api.keybd_event(key, 0, 0, 0)
        win32api.keybd_event(key, 0, win32con.KEYEVENTF_KEYUP, 0)
        time.sleep(KEY_SETTLE)


def click_at_client(
    ctx: Any,
    cx: int,
    cy: int,
    duration: float | None = None,
    settle: float | None = None,
) -> None:
    """Move to client coordinates ``(cx, cy)`` and click.

    ``duration``/``settle`` default to the settings (instant: ``0``), so a step can
    pass its own timing when it wants the cursor to glide. In dry-run mode the
    click is recorded but not performed.
    """
    settings = get_settings()
    duration = settings.click_duration if duration is None else duration
    settle = settings.click_settle if settle is None else settle
    if getattr(ctx, "dry_run", False):
        ctx.last_click = (cx, cy)
        log.info("dry-run: would click client (%d,%d)", cx, cy)
        return

    import win32gui

    from tg_launcher.desktop.mouse import smooth_click_at
    from tg_launcher.desktop.windows import focus_window

    if win32gui.GetForegroundWindow() != ctx.hwnd:
        focus_window(ctx.hwnd)
        time.sleep(0.05)

    sx, sy = win32gui.ClientToScreen(ctx.hwnd, (cx, cy))
    smooth_click_at(sx, sy, duration=duration)
    ctx.last_click = (cx, cy)
    clicks: list[tuple[int, int]] = ctx.results.setdefault("clicks", [])
    clicks.append((cx, cy))
    if settle:
        time.sleep(settle)
