from __future__ import annotations

import numpy as np
import pytest

from tg_launcher.detectors import (
    DEFAULT_LOCK_SCREEN_STYLE,
    LockScreenStyle,
    accent_mask,
    find_first_account_in_roi,
    lock_screen_in_array,
)

ACCENT = (80, 160, 245)  # Telegram blue: b>170, b-r>20, b-g>15, r/g>30


def lock_screen(
    width: int = 800,
    height: int = 900,
    button: tuple[int, int, int, int] = (200, 500, 520, 560),
    underline: bool = True,
    link: bool = True,
    bright_side: bool = False,
) -> np.ndarray:
    """Synthesize the passcode screen: dark background, accent button + links."""
    frame = np.full((height, width, 3), 30, dtype=np.uint8)
    x0, y0, x1, y1 = button
    frame[y0:y1, x0:x1] = ACCENT
    if underline:
        frame[y0 - 40 : y0 - 38, x0:x1] = ACCENT
    if link:
        frame[y1 + 30 : y1 + 40, x0 + 40 : x0 + 140] = ACCENT
    if bright_side:
        frame[y0:y1, max(0, x0 - 40) : x0 - 5] = 200
    return frame


def test_accent_mask_isolates_blue() -> None:
    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    frame[0:5] = ACCENT
    mask = accent_mask(frame)
    assert mask[:5].all()
    assert not mask[5:].any()


def test_lock_screen_detected() -> None:
    assert lock_screen_in_array(lock_screen()) is True


def test_lock_screen_requires_underline() -> None:
    assert lock_screen_in_array(lock_screen(underline=False)) is False


def test_lock_screen_requires_logout_link() -> None:
    assert lock_screen_in_array(lock_screen(link=False)) is False


def test_lock_screen_rejects_bright_neighbourhood() -> None:
    assert lock_screen_in_array(lock_screen(bright_side=True)) is False


def test_lock_screen_rejects_dark_or_small_frames() -> None:
    assert lock_screen_in_array(np.full((900, 800, 3), 30, dtype=np.uint8)) is False
    assert lock_screen_in_array(np.full((100, 100, 3), 30, dtype=np.uint8)) is False
    assert lock_screen_in_array(np.zeros((900, 800), dtype=np.uint8)) is False


def test_lock_screen_rejects_button_with_wrong_aspect() -> None:
    # A tall accent block is not the submit button.
    assert lock_screen_in_array(lock_screen(button=(200, 400, 260, 560))) is False


def account_panel(width: int = 450, height: int = 350) -> np.ndarray:
    """Synthesize the account switcher: header divider, avatar, name text."""
    panel = np.full((height, width, 3), 255, dtype=np.uint8)
    panel[40, :] = 240  # subtle full-width divider
    panel[80:150, 30:100] = (200, 60, 60)  # avatar: 70x70, left aligned
    panel[95:105, 130:300] = 60  # name text (thin, removed by the opening)
    panel[120:130, 130:260] = 60
    return panel


def test_find_first_account() -> None:
    result = find_first_account_in_roi(account_panel())
    assert result is not None
    cx, cy = result
    assert cx == pytest.approx(65, abs=2)
    assert cy == pytest.approx(115, abs=2)


def test_find_first_account_prefers_topmost() -> None:
    panel = account_panel()
    panel[200:270, 30:100] = (60, 60, 200)  # a second account below the first
    result = find_first_account_in_roi(panel)
    assert result is not None
    assert result[1] == pytest.approx(115, abs=2)


def test_find_first_account_ignores_right_side_blobs() -> None:
    panel = np.full((350, 450, 3), 255, dtype=np.uint8)
    panel[100:170, 320:390] = (200, 60, 60)  # avatar-like blob far right
    assert find_first_account_in_roi(panel) is None


def test_find_first_account_rejects_small_or_empty_roi() -> None:
    assert find_first_account_in_roi(np.full((30, 60, 3), 255, dtype=np.uint8)) is None
    assert find_first_account_in_roi(np.full((350, 450, 3), 255, dtype=np.uint8)) is None


def test_lock_screen_style_defaults() -> None:
    assert LockScreenStyle() == DEFAULT_LOCK_SCREEN_STYLE
    assert DEFAULT_LOCK_SCREEN_STYLE.min_accent_pixels == 1200


def test_lock_screen_style_is_overridable() -> None:
    frame = lock_screen()
    assert lock_screen_in_array(frame) is True

    # Impossible requirements reject an otherwise valid screen.
    assert lock_screen_in_array(frame, LockScreenStyle(min_accent_pixels=10**6)) is False
    assert lock_screen_in_array(frame, LockScreenStyle(min_button_width=10**4)) is False

    # A relaxed style accepts a screen without the "Log out" link.
    no_link = lock_screen(link=False)
    assert lock_screen_in_array(no_link) is False
    assert lock_screen_in_array(no_link, LockScreenStyle(min_link_pixels=0)) is True


def test_accent_mask_uses_the_style() -> None:
    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    frame[0:5] = ACCENT
    assert accent_mask(frame).any()
    # Demand an impossible blue channel and nothing matches.
    assert not accent_mask(frame, LockScreenStyle(accent_b_min=255)).any()
