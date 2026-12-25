import time
from dataclasses import dataclass, field
from typing import Callable

import win32gui

from .capture import grab_client_rgb
from .windows import focus_window


@dataclass
class Context:
    hwnd: int
    last_click: tuple[int, int] | None = None
    results: dict = field(default_factory=dict)
    launched: bool = False


@dataclass
class StepResult:
    ok: bool
    detail: str = ""


@dataclass
class Step:
    name: str
    fn: Callable[[Context], StepResult]
    required: bool = True


def run_steps(ctx: Context, steps: list[Step]) -> bool:
    """Run steps in order. Stops on a failed required step."""
    t0 = time.perf_counter()
    for step in steps:
        start = time.perf_counter()
        try:
            res = step.fn(ctx)
        except Exception as exc:
            res = StepResult(False, f"error: {exc}")
        ms = (time.perf_counter() - start) * 1000

        if res.ok:
            status = "ok"
        elif step.required:
            status = "FAILED"
        else:
            status = "skipped"
        detail = f" — {res.detail}" if res.detail else ""
        print(f"[{step.name}] {status} ({ms:.0f} ms){detail}")

        if not res.ok and step.required:
            return False

    total = (time.perf_counter() - t0) * 1000
    print(f"All steps done in {total:.0f} ms.")
    return True


def _coords_of(result):
    if isinstance(result, (tuple, list)) and len(result) >= 2:
        a, b = result[0], result[1]
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a), float(b)
    # Any object exposing client-space center coordinates (e.g. vision.Detection).
    if hasattr(result, "cx") and hasattr(result, "cy"):
        a, b = result.cx, result.cy
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return float(a), float(b)
    return None


def wait_for_visual(
    hwnd: int,
    detector: Callable[[object], object],
    timeout: float = 5.0,
    poll: float = 0.05,
    ensure_foreground: bool = True,
    stable: bool = True,
    stable_tol: float = 4.0,
):
    """
    Poll the Telegram client area until `detector(client_rgb_array)` returns a
    truthy value.

    With stable=True (default), a detection must repeat on two consecutive
    polls at nearly the same position (within stable_tol px). This avoids
    clicking UI elements that are still mid-animation.
    """
    deadline = time.time() + timeout
    prev = None

    while time.time() < deadline:
        if ensure_foreground and win32gui.GetForegroundWindow() != hwnd:
            focus_window(hwnd)
            time.sleep(0.05)

        arr = grab_client_rgb(hwnd)
        result = detector(arr) if arr is not None else None

        if result:
            if not stable:
                return result
            if prev is not None:
                p1 = _coords_of(prev)
                p2 = _coords_of(result)
                if p1 is None or p2 is None:
                    return result
                if abs(p1[0] - p2[0]) <= stable_tol and abs(p1[1] - p2[1]) <= stable_tol:
                    return result
            prev = result
        else:
            prev = None

        time.sleep(poll)
    return None


def click_at_client(
    ctx: Context,
    cx: int,
    cy: int,
    duration: float = 0.25,
    settle: float = 0.12,
) -> None:
    """Smoothly move to client coords (cx, cy) and click; record in ctx."""
    from .mouse import smooth_click_at

    sx, sy = win32gui.ClientToScreen(ctx.hwnd, (cx, cy))
    if win32gui.GetForegroundWindow() != ctx.hwnd:
        focus_window(ctx.hwnd)
        time.sleep(0.05)
    smooth_click_at(sx, sy, duration=duration)
    ctx.last_click = (cx, cy)
    if settle:
        time.sleep(settle)


def clamp_rect(
    rect: tuple[int, int, int, int], width: int, height: int
) -> tuple[int, int, int, int]:
    l, t, r, b = rect
    return (
        max(0, min(width, l)),
        max(0, min(height, t)),
        max(0, min(width, r)),
        max(0, min(height, b)),
    )