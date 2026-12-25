import time

import win32api
import win32con


def smooth_move(x: int, y: int, duration: float = 0.35, steps: int | None = None) -> None:
    """
    Move the cursor from its current position to (x, y) with an ease-out curve.
    """
    sx, sy = win32api.GetCursorPos()
    if steps is None:
        dist = ((x - sx) ** 2 + (y - sy) ** 2) ** 0.5
        steps = max(8, min(60, int(dist / 15) + 8))

    for i in range(1, steps + 1):
        t = i / steps
        eased = 1 - (1 - t) ** 3
        cx = round(sx + (x - sx) * eased)
        cy = round(sy + (y - sy) * eased)
        win32api.SetCursorPos((cx, cy))
        time.sleep(duration / steps)

    win32api.SetCursorPos((x, y))


def click_here() -> None:
    """Left-click at the current cursor position."""
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
    time.sleep(0.02)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)


def smooth_click_at(x: int, y: int, duration: float = 0.3) -> None:
    """Glide to screen coordinates (x, y), then click."""
    smooth_move(x, y, duration=duration)
    click_here()


def smooth_click(ctrl, duration: float = 0.35) -> bool:
    """Glide to the center of a uiautomation control and click."""
    try:
        rect = ctrl.BoundingRectangle
    except Exception:
        return False
    if not rect or rect.right <= rect.left or rect.bottom <= rect.top:
        return False

    cx = (rect.left + rect.right) // 2
    cy = (rect.top + rect.bottom) // 2
    smooth_move(cx, cy, duration=duration)
    click_here()
    return True