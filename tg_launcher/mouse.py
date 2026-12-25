"""Cursor movement and clicking.

Clicks are delivered as a short eased glide rather than a teleport, because a
sudden jump with an instant click is a strong bot signal for the Telegram
client and produced more misfires during development.
"""

from __future__ import annotations

import time

import win32api
import win32con

#: Upper bound on interpolated cursor positions for one move.
MAX_STEPS = 60
MIN_STEPS = 8


def smooth_move(x: int, y: int, duration: float = 0.35, steps: int | None = None) -> None:
    """Move the cursor from its current position to ``(x, y)`` with an ease-out curve."""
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


def smooth_click_at(x: int, y: int, duration: float = 0.3) -> None:
    """Glide to screen coordinates ``(x, y)``, then click."""
    smooth_move(x, y, duration=duration)
    click_here()


def smooth_click(ctrl: object, duration: float = 0.35) -> bool:
    """Glide to the center of a uiautomation control and click it.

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
