from __future__ import annotations

import sys
import types

import numpy as np
import pytest

from tg_launcher.core.runner import Context
from tg_launcher.core.vision import Detection
from tg_launcher.desktop.interaction import (
    click_at_client,
    coords_of,
    key_scroll_at_page,
    scroll_at_client,
    wait_for_visual,
)

FRAME = np.zeros((60, 60, 3), dtype=np.uint8)


def install_capture(monkeypatch: pytest.MonkeyPatch, frame: np.ndarray | None = FRAME) -> None:
    """Replace the Windows capture module with a stub returning ``frame``."""

    module = types.ModuleType("tg_launcher.desktop.capture")
    setattr(module, "grab_client_rgb", lambda hwnd, **kwargs: frame)  # noqa: B010
    monkeypatch.setitem(sys.modules, "tg_launcher.desktop.capture", module)


def test_coords_of_accepts_tuples_and_detections() -> None:
    assert coords_of((3, 4)) == (3.0, 4.0)
    assert coords_of([3, 4, 0.9]) == (3.0, 4.0)
    assert coords_of(Detection(5, 6)) == (5.0, 6.0)
    assert coords_of(("a", "b")) is None
    assert coords_of(object()) is None
    assert coords_of((1,)) is None


def test_click_at_client_dry_run_does_not_touch_windows() -> None:
    ctx = Context(hwnd=1, dry_run=True)
    click_at_client(ctx, 10, 20)
    assert ctx.last_click == (10, 20)
    assert ctx.results.get("clicks") is None  # dry-run records no real clicks


def test_scroll_at_client_turns_the_wheel_without_clicking() -> None:
    import fake_win32

    fake_win32.uninstall()
    state = fake_win32.install()
    try:
        ctx = Context(hwnd=4242)
        scroll_at_client(ctx, 200, 300, -2)

        assert state.wheels == [-2]
        assert state.clicks == []
        # The wheel goes to whatever is under the pointer, so the pointer is moved
        # to the page first, in screen coordinates.
        assert state.cursor == (200 + state.origin[0], 300 + state.origin[1])
    finally:
        fake_win32.uninstall()


def test_key_scroll_at_page_presses_the_arrow_that_matches_the_direction() -> None:
    """Negative scrolls down, positive up — a press per notch, capped, never a click.

    The cap is the point: a keyboard scroll that pressed a dozen arrows could send the
    page past the card the step is looking for.
    """
    import fake_win32

    fake_win32.uninstall()
    state = fake_win32.install()
    try:
        ctx = Context(hwnd=4242)
        key_scroll_at_page(ctx, -0.25)
        down = [vk for vk, flags in state.keys if not flags and vk in (0x26, 0x28)]
        key_scroll_at_page(ctx, 1.0)
        both = [vk for vk, flags in state.keys if not flags and vk in (0x26, 0x28)]

        assert down == [0x28]
        assert both == [0x28] + [0x26] * 4  # a notch is worth four arrows
        assert state.clicks == []
        assert state.foreground == 4242, "the keys have to go to the page, not the chat"
    finally:
        fake_win32.uninstall()


def test_wait_for_visual_gives_up_without_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    install_capture(monkeypatch, frame=None)
    calls: list[np.ndarray] = []
    result = wait_for_visual(
        1,
        lambda frame: calls.append(frame),
        timeout=0.1,
        poll=0.01,
        ensure_foreground=False,
    )
    assert result is None
    assert calls == []


def test_wait_for_visual_waits_for_a_stable_detection(monkeypatch: pytest.MonkeyPatch) -> None:
    install_capture(monkeypatch)
    seen: list[tuple[int, int]] = []

    def detector(frame: np.ndarray) -> Detection:
        # Element still animating on the first poll, then settles.
        position = (10, 10) if not seen else (60, 60)
        seen.append(position)
        return Detection(*position)

    result = wait_for_visual(1, detector, timeout=1.0, poll=0.0, ensure_foreground=False)
    assert result is not None
    assert (result.cx, result.cy) == (60, 60)
    assert len(seen) == 3  # first sighting, moved sighting, stable sighting


def test_wait_for_visual_can_skip_stability(monkeypatch: pytest.MonkeyPatch) -> None:
    install_capture(monkeypatch)
    result = wait_for_visual(
        1,
        lambda frame: Detection(10, 10, 0.9),
        timeout=1.0,
        poll=0.0,
        ensure_foreground=False,
        stable=False,
    )
    assert result is not None
    assert (result.cx, result.cy) == (10, 10)


def test_wait_for_visual_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    install_capture(monkeypatch)
    assert (
        wait_for_visual(
            1,
            lambda frame: None,
            timeout=0.05,
            poll=0.01,
            ensure_foreground=False,
        )
        is None
    )
