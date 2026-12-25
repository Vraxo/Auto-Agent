"""Pure frame detectors: functions that answer questions about a screenshot.

Nothing here touches the operating system: each detector takes an RGB numpy
array and returns plain data, which keeps the heuristics easy to test and to
reuse outside Windows. OS interaction lives in ``capture``/``lockscreen``.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .geometry import aspect_ratio, col_extent, fill_ratio, row_bands

# -- lock screen -----------------------------------------------------------


@dataclass(frozen=True)
class LockScreenStyle:
    """What a passcode screen looks like.

    The defaults describe a dark screen with a saturated accent "Submit" button,
    a thin accent underline above it and an accent link below it — Telegram's
    layout. Override the fields (or the accent colour test) to reuse the
    detector for another app or theme.
    """

    # Accent colour test: b > accent_b_min, b-r > accent_b_minus_r,
    # b-g > accent_b_minus_g, r > accent_r_min, g > accent_g_min.
    accent_b_min: int = 170
    accent_b_minus_r: int = 20
    accent_b_minus_g: int = 15
    accent_r_min: int = 30
    accent_g_min: int = 30

    min_accent_pixels: int = 1200
    min_band_pixels: int = 80
    min_button_height: int = 18
    min_button_width: int = 100
    min_button_aspect: float = 2.5
    max_button_aspect: float = 12.0
    min_button_fill: float = 0.55
    max_neighbour_brightness: float = 110.0
    underline_search_up: int = 320
    link_search_down: int = 220
    min_link_pixels: int = 30


DEFAULT_LOCK_SCREEN_STYLE = LockScreenStyle()


def accent_mask(arr: np.ndarray, style: LockScreenStyle = DEFAULT_LOCK_SCREEN_STYLE) -> np.ndarray:
    """Boolean mask of accent-coloured pixels."""
    a = arr.astype(np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return (
        (b > style.accent_b_min)
        & ((b - r) > style.accent_b_minus_r)
        & ((b - g) > style.accent_b_minus_g)
        & (r > style.accent_r_min)
        & (g > style.accent_g_min)
    )


def lock_screen_in_array(
    arr: np.ndarray, style: LockScreenStyle = DEFAULT_LOCK_SCREEN_STYLE
) -> bool:
    """Detect an accent-button passcode screen.

    The screen shows a large solid accent-colored rounded button ("Submit"),
    with the thin accent underline of the passcode field above it and a link
    ("Log out") below it, on a dark background. Requiring all three keeps the
    detector from firing on ordinary app content, which also contains accent
    rectangles.
    """
    if arr.ndim != 3 or arr.shape[2] < 3:
        return False
    h, w = arr.shape[:2]
    if w < 150 or h < 150:
        return False

    accent = accent_mask(arr, style)
    if int(accent.sum()) < style.min_accent_pixels:
        return False

    for y0, y1 in row_bands(accent, min_pixels=style.min_band_pixels):
        band_h = y1 - y0 + 1
        if band_h < style.min_button_height:
            continue

        extent = col_extent(accent, y0, y1)
        if extent is None:
            continue
        x0, x1 = extent
        band_w = x1 - x0 + 1
        if band_w < style.min_button_width:
            continue
        if not (style.min_button_aspect <= aspect_ratio(band_w, band_h) <= style.max_button_aspect):
            continue
        if fill_ratio(accent, y0, y1, x0, x1) < style.min_button_fill:
            continue

        # The button sits on the dark background: bright pixels beside it mean
        # we are looking at a bright theme, not the passcode screen.
        if x0 >= 45:
            side = arr[y0 : y1 + 1, x0 - 40 : x0 - 5]
        elif x1 <= w - 45:
            side = arr[y0 : y1 + 1, x1 + 5 : x1 + 40]
        else:
            side = None
        if side is not None and side.size and float(side.mean()) > style.max_neighbour_brightness:
            continue

        # Thin accent underline of the passcode field, above the button.
        up0 = max(0, y0 - style.underline_search_up)
        up1 = max(0, y0 - 5)
        if up1 <= up0:
            continue
        upper_rows = accent[up0:up1, :].sum(axis=1)
        if not np.any((upper_rows >= 0.4 * band_w) & (upper_rows <= 1.4 * band_w)):
            continue

        # Accent link below the button.
        down0 = min(h, y1 + 5)
        down1 = min(h, y1 + style.link_search_down)
        if down1 <= down0 or int(accent[down0:down1, :].sum()) < style.min_link_pixels:
            continue

        return True

    return False


# -- account switcher ------------------------------------------------------

_MIN_ACCOUNT_ROI_H = 60
_MIN_ACCOUNT_ROI_W = 120
_DIVIDER_SCAN_ROWS = 140
_MIN_AVATAR_SIZE = 20
_MAX_AVATAR_SIZE = 130
_MIN_AVATAR_AREA = 200
_MIN_AVATAR_ASPECT = 0.55
_MAX_AVATAR_ASPECT = 1.8
#: Avatars are left-aligned: ignore blobs further right than this share of width.
_MAX_AVATAR_CX_RATIO = 0.38
_MIN_AVATAR_CX_LIMIT = 120


def find_first_account_in_roi(
    roi: np.ndarray,
    *,
    max_avatar_cx_ratio: float = _MAX_AVATAR_CX_RATIO,
    min_avatar_size: int = _MIN_AVATAR_SIZE,
    max_avatar_size: int = _MAX_AVATAR_SIZE,
    min_avatar_area: int = _MIN_AVATAR_AREA,
) -> tuple[int, int] | None:
    """Locate the first account row in the account-switcher ROI below the chevron.

    Returns click coordinates ``(x, y)`` in ROI space, or ``None``.

    Strategy:
      1. Estimate panel background (median colour).
      2. Find the subtle horizontal divider line under the header.
      3. Mask foreground, remove thin lines/strokes with morphological opening
         (so the divider and text cannot attach to the avatar).
      4. Connected components -> pick the topmost avatar-like blob (roughly
         square, on the left side of the panel, below the divider).
    """
    if roi.ndim != 3 or roi.shape[2] < 3:
        return None
    roi_h, roi_w = roi.shape[:2]
    if roi_h < _MIN_ACCOUNT_ROI_H or roi_w < _MIN_ACCOUNT_ROI_W:
        return None

    bg = np.median(roi.reshape(-1, 3), axis=0).astype(np.int16)
    diff = np.abs(roi.astype(np.int16) - bg).max(axis=2)

    # 1. Divider: a nearly full-width, subtle horizontal line near the top.
    divider_y = None
    for y in range(4, min(roi_h - 4, _DIVIDER_SCAN_ROWS)):
        row = diff[y]
        if float(np.mean(row >= 5)) >= 0.70 and float(np.mean(row >= 30)) < 0.30:
            divider_y = y
            break

    search_top = (divider_y + 3) if divider_y is not None else 0

    # 2. Foreground mask + opening to strip thin strokes.
    mask = (diff > 20).astype(np.uint8) * 255
    opened = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))

    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(opened, connectivity=8)

    max_cx = max(_MIN_AVATAR_CX_LIMIT, round(roi_w * max_avatar_cx_ratio))
    candidates: list[tuple[float, float]] = []
    for i in range(1, count):
        _x, y, w, h, area = stats[i]
        cx, cy = centroids[i]
        if cy < search_top:
            continue
        if cx > max_cx:  # avatars live on the left side of the drawer
            continue
        if not (min_avatar_size <= w <= max_avatar_size):
            continue
        if not (min_avatar_size <= h <= max_avatar_size):
            continue
        if not (_MIN_AVATAR_ASPECT <= w / h <= _MAX_AVATAR_ASPECT):
            continue
        if area < min_avatar_area:
            continue
        candidates.append((float(cy), float(cx)))

    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[0], item[1]))
    cy, cx = candidates[0]
    return round(cx), round(cy)


__all__ = [
    "DEFAULT_LOCK_SCREEN_STYLE",
    "LockScreenStyle",
    "accent_mask",
    "find_first_account_in_roi",
    "lock_screen_in_array",
]
