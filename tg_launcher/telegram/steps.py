"""Telegram-specific visual detectors, regions and click targets.

No sequencing happens here — :mod:`tg_launcher.telegram.recipe` owns the recipe. This
module only knows how to *recognize* Telegram's UI elements, and nothing in it
touches the operating system, so it is importable and testable anywhere.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path

from tg_launcher.core.detectors import find_account_rows
from tg_launcher.core.geometry import clamp_rect
from tg_launcher.core.vision import TemplateMatcher, TemplateSpec
from tg_launcher.desktop.steps import (
    ClickTarget,
    anchored_rect,
    detect,
    fixed_rect,
    look,
    match_specs,
    max_size_rect,
)

log = logging.getLogger(__name__)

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
#: Below the chevron glyph, so the panel header cannot pose as a row.
ACCOUNT_ANCHOR_REGION = anchored_rect(-450, 22, 260, 380)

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
    from tg_launcher.core.config import get_settings

    if not get_settings().debug or rect is None:
        return
    from tg_launcher.desktop.debug import save_region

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
    skip_states=frozenset({"open"}),
    skip_label="menu already open",
    sentence="Opened the main menu",
    skip_sentence="The main menu was already open",
    fail_message="could not find the menu button",
)

CHEVRON_TARGET = ClickTarget(
    name="chevron",
    probes=(look(CHEVRON_ANCHOR_REGION, CHEVRON, CHEVRON_UP, matcher=MATCHER),),
    timeout=None,
    needs_anchor=True,
    anchor_error="no anchor from previous click",
    skip_states=frozenset({"open"}),
    skip_label="account switcher already open",
    sentence="Opened the account switcher",
    skip_sentence="The account switcher was already open",
    fail_message="could not find the account switcher chevron",
)


def _dump_account_rows(roi, rows: list[tuple[int, int]]) -> None:
    """With ``--debug``, keep the ROI with the detected rows numbered on it."""
    from tg_launcher.core.config import get_settings

    if not get_settings().debug:
        return
    try:
        from PIL import Image, ImageDraw

        from tg_launcher.desktop.debug import debug_dir
    except Exception:  # diagnostics must never break a run
        return
    try:
        image = Image.fromarray(roi)
        draw = ImageDraw.Draw(image)
        for number, (x, y) in enumerate(rows, start=1):
            draw.ellipse((x - 7, y - 7, x + 7, y + 7), outline=(255, 0, 0), width=2)
            draw.text((x + 10, y - 6), str(number), fill=(255, 0, 0))
        path = debug_dir() / f"{time.strftime('%Y%m%d-%H%M%S')}_account_rows.png"
        image.save(path)
        log.info("saved account rows: %s (%d row(s))", path, len(rows))
    except Exception as exc:  # pragma: no cover - diagnostics only
        log.warning("could not save account rows: %s", exc)


class AccountPicker:
    """Detector that clicks one account row and remembers how many it saw.

    ``index`` is 1-based and counts from the top of the switcher, so the default
    picks the first account no matter how many are in the list. If the index is
    not there (fewer accounts than asked for) the probe simply does not match
    instead of silently clicking a neighbour.
    """

    __slots__ = ("index", "rows")

    def __init__(self, index: int = 1) -> None:
        self.index = max(1, index)
        self.rows = 0

    def __call__(self, roi) -> tuple[int, int] | None:
        rows = find_account_rows(roi)
        self.rows = len(rows)
        log.debug("account rows (x,y): %s", rows)
        _dump_account_rows(roi, rows)
        if self.index > len(rows):
            return None
        return rows[self.index - 1]


def account_target(index: int = 1) -> ClickTarget:
    """Target that clicks the ``index``-th account row (1 = topmost)."""
    picker = AccountPicker(index)

    def success(detection) -> str:
        if picker.rows:
            return f"clicked account {index} of {picker.rows} at ({detection.cx},{detection.cy})"
        return f"clicked ({detection.cx},{detection.cy})"

    def sentence(detection) -> str:
        if picker.rows:
            return f"Selected account {index} of {picker.rows}"
        return f"Selected account {index}"

    return ClickTarget(
        name="first_account" if index == 1 else f"account_{index}",
        probes=(detect(ACCOUNT_ANCHOR_REGION, picker, min_w=120, min_h=60),),
        timeout=None,
        needs_anchor=True,
        anchor_error="no anchor from chevron click",
        fail_message=(
            "could not see any account in the switcher"
            if index == 1
            else f"could not find account #{index} in the switcher (fewer accounts than that)"
        ),
        success_message=success,
        sentence=sentence,
        on_fail=_save_account_roi,
    )


#: The default target: the first (topmost) account row.
ACCOUNT_TARGET = account_target()


__all__ = [
    "ACCOUNT_TARGET",
    "CHEVRON_TARGET",
    "MATCHER",
    "MENU_TARGET",
    "AccountPicker",
    "account_target",
    "is_main_ui_visible",
    "missing_templates",
]
