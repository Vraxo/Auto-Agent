"""Telegram-specific visual detectors, regions and click targets.

No sequencing happens here — :mod:`tg_launcher.telegram` owns the recipe. This
module only knows how to *recognize* Telegram's UI elements, and nothing in it
touches the operating system, so it is importable and testable anywhere.
"""

from __future__ import annotations

from pathlib import Path

from .detectors import find_first_account_in_roi
from .geometry import clamp_rect
from .steps import (
    ClickTarget,
    anchored_rect,
    detect,
    fixed_rect,
    look,
    match_specs,
    max_size_rect,
)
from .vision import TemplateMatcher, TemplateSpec

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
MATCHER = TemplateMatcher(ASSETS_DIR)

_MENU_MAX_W = 320
_MENU_MAX_H = 240
_DRAWER_SEARCH_W = 450
_DRAWER_SEARCH_H = 450

# Template variants ---------------------------------------------------------

MENU_BUTTON = TemplateSpec("menu_button.png")
CHEVRON = TemplateSpec("chevron_button.png", flip_y=False, state="closed")
CHEVRON_UP = TemplateSpec("chevron_button.png", flip_y=True, state="open")

# Reusable search regions ---------------------------------------------------

MENU_REGION = max_size_rect(_MENU_MAX_W, _MENU_MAX_H)
DRAWER_REGION = fixed_rect(0, 0, _DRAWER_SEARCH_W, _DRAWER_SEARCH_H)
CHEVRON_ANCHOR_REGION = anchored_rect(-140, -140, 500, 500)
ACCOUNT_ANCHOR_REGION = anchored_rect(-450, 10, 0, 350)

REQUIRED_TEMPLATES = (MENU_BUTTON.name, CHEVRON.name)


def missing_templates() -> list[str]:
    """Template files that the recipe needs but cannot find."""
    return MATCHER.missing(REQUIRED_TEMPLATES)


def _match_in_region(arr, region, specs) -> bool:
    h, w = arr.shape[:2]
    left, top, right, bottom = clamp_rect(region.rect(w, h), w, h)
    if right - left < 8 or bottom - top < 8:
        return False
    roi = arr[top:bottom, left:right]
    return match_specs(MATCHER, roi, specs, left=left, top=top) is not None


def is_main_ui_visible(arr) -> bool:
    """Main UI is up if the menu button is visible or the drawer is open."""
    if _match_in_region(arr, MENU_REGION, (MENU_BUTTON,)):
        return True
    return _match_in_region(arr, DRAWER_REGION, (CHEVRON, CHEVRON_UP))


def _save_account_roi(ctx, rect) -> None:
    """Debug hook: keep the region the account-row detector looked at."""
    from .config import get_settings

    if not get_settings().debug or rect is None:
        return
    from .debug import save_region

    save_region(ctx, "account_roi", rect)


# Click targets -------------------------------------------------------------

MENU_TARGET = ClickTarget(
    name="menu",
    probes=(
        look(MENU_REGION, MENU_BUTTON, matcher=MATCHER),
        look(DRAWER_REGION, CHEVRON, CHEVRON_UP, matcher=MATCHER),
    ),
    timeout=None,
    timeout_multiplier=1.25,  # the menu glyph can take a moment after launch
    click_duration=0.25,
    settle=0.22,
    skip_states=frozenset({"open"}),
    skip_label="menu already open",
    fail_message="neither menu button nor open drawer detected",
)

CHEVRON_TARGET = ClickTarget(
    name="chevron",
    probes=(look(CHEVRON_ANCHOR_REGION, CHEVRON, CHEVRON_UP, matcher=MATCHER),),
    timeout=None,
    click_duration=0.2,
    settle=0.18,
    needs_anchor=True,
    anchor_error="no anchor from previous click",
    skip_states=frozenset({"open"}),
    skip_label="account switcher already open",
    fail_message="chevron_button.png not found",
)

ACCOUNT_TARGET = ClickTarget(
    name="first_account",
    probes=(detect(ACCOUNT_ANCHOR_REGION, find_first_account_in_roi, min_w=120, min_h=60),),
    timeout=None,
    click_duration=0.25,
    settle=0.12,
    needs_anchor=True,
    anchor_error="no anchor from chevron click",
    fail_message="first account row not detected",
    success_message=lambda d: f"clicked ({d.cx},{d.cy})",
    on_fail=_save_account_roi,
)


__all__ = [
    "ACCOUNT_TARGET",
    "CHEVRON_TARGET",
    "MATCHER",
    "MENU_TARGET",
    "is_main_ui_visible",
    "missing_templates",
]
