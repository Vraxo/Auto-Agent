"""Cursor movement and clicking.

Clicks are delivered as a **single jump** by default: ``duration=0`` puts the
cursor on the target and clicks, which is what makes a run feel instant. A glide
is still available — ``TG_CLICK_DURATION=0.25`` (or ``--click-duration``) — and it
is the safer choice if a target turns out to misbehave when clicked without the
hover/approach the glide provides.
"""

from __future__ import annotations

import time

import win32api
import win32con

#: Upper bound on interpolated cursor positions for one move.
MAX_STEPS = 60
MIN_STEPS = 8


def smooth_move(x: int, y: int, duration: float = 0.0, steps: int | None = None) -> None:
    """Move the cursor to ``(x, y)``; ``duration=0`` jumps there in one step."""
    if duration <= 0:
        win32api.SetCursorPos((x, y))
        return

    start_x, start_y = win32api.GetCursorPos()
    if steps is None:
        distance = ((x - start_x) ** 2 + (y - start_y) ** 2) ** 0.5
        steps = max(MIN_STEPS, min(MAX_STEPS, int(distance / 15) + MIN_STEPS))
    steps = max(1, int(steps))

    pause = max(0.0, duration) / steps
    for index in range(1, steps + 1):
        t = index / steps
        eased = 1 - (1 - t) ** 3
        win32api.SetCursorPos(
            (
                round(start_x + (x - start_x) * eased),
                round(start_y + (y - start_y) * eased),
            )
        )
        if pause:
            time.sleep(pause)

    win32api.SetCursorPos((x, y))


def click_here() -> None:
    """Left-click at the current cursor position."""
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.02)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


#: One notch of the wheel, as Windows reports it.
WHEEL_DELTA = 120


def scroll(notches: float) -> None:
    """Turn the wheel at the cursor; positive scrolls up, negative down.

    ``notches`` may be a fraction: a browser scales the distance it scrolls by the
    wheel delta it receives, so a third of a notch moves the content a third as
    far. Everything here reads that delta back as ``data / WHEEL_DELTA``, so a
    fraction survives tests and the round trip alike.
    """
    delta = round(notches * WHEEL_DELTA)
    if not delta:
        return
    win32api.mouse_event(win32con.MOUSEEVENTF_WHEEL, 0, 0, delta, 0)


def smooth_click_at(x: int, y: int, duration: float = 0.0) -> None:
    """Move to screen coordinates ``(x, y)``, then click (instant by default)."""
    smooth_move(x, y, duration=duration)
    click_here()


def smooth_click(ctrl: object, duration: float = 0.0) -> bool:
    """Move to the center of a uiautomation control and click it.

    Returns False if the control has no usable bounding rectangle.
    """
    try:
        rect = ctrl.BoundingRectangle  # type: ignore[attr-defined]
    except Exception:
        return False
    if not rect or rect.right <= rect.left or rect.bottom <= rect.top:
        return False

    center_x = (rect.left + rect.right) // 2
    center_y = (rect.top + rect.bottom) // 2
    smooth_move(center_x, center_y, duration=duration)
    click_here()
    return True
