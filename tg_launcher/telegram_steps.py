"""Telegram-specific visual detectors, regions and click targets.

No sequencing happens here — `telegram.py` owns the recipe. This module only
knows how to *recognize* Telegram's UI elements.
"""

import os

from PIL import Image

from .capture import grab_client_rgb
from .config import DEBUG_UIA
from .lockscreen import dump_telegram_uia, wait_and_unlock
from .runner import Context, StepResult, clamp_rect
from .steps import (
    ClickTarget,
    anchored_rect,
    detect,
    fixed_rect,
    look,
    max_size_rect,
)
from .vision import Detection, TemplateMatcher, TemplateSpec, find_first_account_in_roi

_ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
MATCHER = TemplateMatcher(_ASSETS_DIR)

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


def _find_template_in_client(arr, name: str, search_rect=None) -> Detection | None:
    h, w = arr.shape[:2]
    if search_rect is None:
        left, top, right, bottom = 0, 0, w, h
    else:
        left, top, right, bottom = clamp_rect(search_rect, w, h)
    if right - left < 8 or bottom - top < 8:
        return None
    roi = arr[top:bottom, left:right]
    found = MATCHER.match(roi, name)
    if found is None:
        return None
    rx, ry, score = found
    if DEBUG_UIA:
        print(f"  [debug] {name}: score={score:.2f} at ({left + rx},{top + ry})")
    return Detection(left + rx, top + ry, score)


def is_main_ui_visible(arr) -> bool:
    """Main UI is up if the menu button is visible or the drawer is open."""
    h, w = arr.shape[:2]
    menu_rect = MENU_REGION.rect(w, h)
    if _find_template_in_client(arr, MENU_BUTTON.name, menu_rect) is not None:
        return True
    left, top, right, bottom = clamp_rect(DRAWER_REGION.rect(w, h), w, h)
    if right - left < 8 or bottom - top < 8:
        return False
    roi = arr[top:bottom, left:right]
    return (
        MATCHER.match(roi, CHEVRON.name, flip_y=False) is not None
        or MATCHER.match(roi, CHEVRON.name, flip_y=True) is not None
    )


def step_unlock_if_locked(ctx: Context) -> StepResult:
    timeout = 6.0 if ctx.launched else 2.5
    outcome = wait_and_unlock(
        ctx.hwnd,
        timeout=timeout,
        main_ui_detector=is_main_ui_visible,
    )

    if outcome == "unlocked":
        return StepResult(True, "entered PIN, lock screen cleared")
    if outcome == "already_unlocked":
        return StepResult(True, "already logged in (main UI visible)")
    if outcome == "pin_failed":
        return StepResult(False, "PIN entered but lock screen still visible")
    if outcome == "foreground_failed":
        return StepResult(False, "could not focus Telegram for PIN entry")

    if DEBUG_UIA:
        dump_telegram_uia(ctx.hwnd)
    return StepResult(True, "neither lock screen nor main UI recognized")


def _save_account_roi(ctx: Context, rect) -> None:
    if not DEBUG_UIA or rect is None:
        return
    arr = grab_client_rgb(ctx.hwnd)
    if arr is None:
        return
    h, w = arr.shape[:2]
    left, top, right, bottom = clamp_rect(rect, w, h)
    try:
        out = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "debug_account_roi.png",
        )
        Image.fromarray(arr[top:bottom, left:right]).save(out)
        print(f"  [debug] saved ROI to {out}")
    except Exception as e:
        print(f"  [debug] could not save ROI: {e}")


# Click targets -------------------------------------------------------------

MENU_TARGET = ClickTarget(
    name="menu",
    probes=(
        look(MENU_REGION, MENU_BUTTON, matcher=MATCHER),
        look(DRAWER_REGION, CHEVRON, CHEVRON_UP, matcher=MATCHER),
    ),
    timeout=5.0,
    click_duration=0.25,
    settle=0.22,
    skip_states=frozenset({"open"}),
    skip_label="menu already open",
    fail_message="neither menu button nor open drawer detected",
)

CHEVRON_TARGET = ClickTarget(
    name="chevron",
    probes=(look(CHEVRON_ANCHOR_REGION, CHEVRON, CHEVRON_UP, matcher=MATCHER),),
    timeout=4.0,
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
    probes=(
        detect(ACCOUNT_ANCHOR_REGION, find_first_account_in_roi, min_w=120, min_h=60),
    ),
    timeout=4.0,
    click_duration=0.25,
    settle=0.12,
    needs_anchor=True,
    anchor_error="no anchor from chevron click",
    fail_message="first account row not detected",
    success_message=lambda d: f"clicked ({d.cx},{d.cy})",
    on_fail=_save_account_roi,
)