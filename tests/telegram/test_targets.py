"""The real template assets against synthesized Telegram frames."""

from __future__ import annotations

from collections.abc import Callable
from typing import cast

import numpy as np
import pytest
from PIL import Image

from tg_launcher.core.detectors import find_first_account_in_roi
from tg_launcher.desktop.steps import anchored_rect, fixed_rect
from tg_launcher.telegram import steps as tg


def asset(name: str) -> np.ndarray:
    return np.asarray(Image.open(tg.ASSETS_DIR / name).convert("RGB"))


def frame_with(image: np.ndarray, left: int = 15, top: int = 20, size=(700, 900)) -> np.ndarray:
    frame = np.full((size[0], size[1], 3), 40, dtype=np.uint8)
    frame[top : top + image.shape[0], left : left + image.shape[1]] = image
    return frame


def test_assets_are_present() -> None:
    assert tg.missing_templates() == []


def test_main_ui_detected_by_menu_button() -> None:
    assert tg.is_main_ui_visible(frame_with(asset("menu_button.png"))) is True


def test_main_ui_detected_by_open_drawer() -> None:
    chevron = asset("chevron_button.png")[::-1]  # flipped = switcher open
    assert tg.is_main_ui_visible(frame_with(chevron)) is True


def test_main_ui_not_detected_on_empty_frame() -> None:
    assert tg.is_main_ui_visible(np.full((700, 900, 3), 40, dtype=np.uint8)) is False
    assert tg.is_main_ui_visible(np.zeros((10, 10, 3), dtype=np.uint8)) is False


def test_regions_are_client_relative() -> None:
    assert tg.MENU_REGION.rect(900, 700) == (0, 0, 320, 240)
    assert tg.DRAWER_REGION.rect(900, 700) == (0, 0, 450, 450)
    assert tg.CHEVRON_ANCHOR_REGION.rect(900, 700, (500, 300)) == (360, 160, 1000, 800)
    assert tg.ACCOUNT_ANCHOR_REGION.rect(900, 700, (500, 300)) == (50, 322, 760, 680)


def test_targets_are_wired_up() -> None:
    assert tg.MENU_TARGET.needs_anchor is False
    assert tg.CHEVRON_TARGET.needs_anchor is True
    assert tg.ACCOUNT_TARGET.needs_anchor is True
    assert "open" in tg.CHEVRON_TARGET.skip_states
    assert tg.ACCOUNT_TARGET.probes[0].min_w == 120


def test_account_target_region_matches_detector_minimum() -> None:
    """The account ROI must be big enough for find_first_account_in_roi."""
    anchor = (600, 400)
    left, top, right, bottom = tg.ACCOUNT_ANCHOR_REGION.rect(900, 700, anchor)
    assert right - left >= 120
    assert bottom - top >= 60


def test_account_row_inside_the_real_search_region() -> None:
    """End-to-end: synthesize the drawer, crop the configured region, detect the row."""
    frame = np.full((700, 900, 3), 255, dtype=np.uint8)
    anchor = (600, 300)
    left, top, right, bottom = tg.ACCOUNT_ANCHOR_REGION.rect(900, 700, anchor)
    left, top = max(0, left), max(0, top)
    right, bottom = min(900, right), min(700, bottom)

    panel_top = top + 20
    frame[panel_top, left:right] = 240  # divider under the header
    frame[panel_top + 30 : panel_top + 110, left + 30 : left + 110] = (200, 60, 60)  # avatar

    roi = frame[top:bottom, left:right]
    result = find_first_account_in_roi(roi)
    assert result is not None
    cx, cy = result
    assert left + cx == pytest.approx(left + 70, abs=3)
    assert top + cy == pytest.approx(panel_top + 70, abs=5)


def test_fixed_and_anchored_regions_are_clamped_by_probe_runner() -> None:
    # Regions may be negative; the probe clamps them before slicing.
    region = fixed_rect(-100, -100, 50, 50)
    assert region.rect(900, 700) == (-100, -100, 50, 50)
    assert anchored_rect(-500, -500, 10, 10).rect(900, 700, (100, 100)) == (-400, -400, 110, 110)


def test_account_target_names_and_index() -> None:
    assert tg.account_target().name == "first_account"
    assert tg.account_target(2).name == "account_2"
    assert tg.ACCOUNT_TARGET.name == "first_account"


def test_account_picker_reports_how_many_rows_it_saw() -> None:
    import numpy as np

    panel = np.full((350, 450, 3), 255, dtype=np.uint8)
    panel[40, :] = 240
    for top in (80, 180):
        panel[top : top + 70, 30:100] = (200, 60, 60)
        panel[top + 15 : top + 25, 130:300] = 60

    picker = tg.AccountPicker(2)
    assert picker.rows == 0
    point = picker(panel)
    assert point is not None
    assert picker.rows == 2
    assert point[1] == pytest.approx(215, abs=20)

    # Asking for a row that is not there does not fall back to a neighbour.
    missing = tg.AccountPicker(5)
    assert missing(panel) is None
    assert missing.rows == 2


def test_every_target_says_what_it_did() -> None:
    """A step that cannot say what it did in words is not finished (silent log)."""
    targets = [tg.MENU_TARGET, tg.CHEVRON_TARGET, tg.ACCOUNT_TARGET, tg.account_target(3)]
    for target in targets:
        assert target.sentence, f"{target.name} has no log sentence"


def test_the_account_sentence_counts_the_rows() -> None:
    """``Selected account 2 of 3`` is what a person wants to see, not a pixel."""
    import numpy as np

    from tg_launcher.core.vision import Detection

    panel = np.full((350, 450, 3), 255, dtype=np.uint8)
    panel[40, :] = 240
    for top in (80, 180, 280):
        panel[top : top + 70, 30:100] = (200, 60, 60)
        panel[top + 15 : top + 25, 130:300] = 60

    target = tg.account_target(2)
    detector = target.probes[0].custom
    assert detector is not None
    assert detector(panel) is not None

    sentence = cast(Callable[[Detection], str], target.sentence)
    assert sentence(Detection(cx=10, cy=215, score=1.0, state="")) == "Selected account 2 of 3"


def test_already_open_targets_say_so_in_words() -> None:
    assert tg.MENU_TARGET.skip_sentence == "The main menu was already open"
    assert tg.CHEVRON_TARGET.skip_sentence == "The account switcher was already open"
