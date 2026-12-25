"""Pure frame detectors: functions that answer questions about a screenshot.

Nothing here touches the operating system: each detector takes an RGB numpy
array and returns plain data, which keeps the heuristics easy to test and to
reuse outside Windows. OS interaction lives in ``capture``/``lockscreen``.
"""

from __future__ import annotations

from dataclasses import dataclass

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
#: Avatars are left-aligned: only this left strip is used to find rows.
_MAX_AVATAR_CX_RATIO = 0.38
_MIN_AVATAR_CX_LIMIT = 120
_MIN_ROW_HEIGHT = 18
_MAX_ROW_HEIGHT = 170
#: Gap (in rows) that still belongs to one account row: the gap between a name
#: and a phone line, but smaller than the padding *between* two accounts.
_MIN_ROW_GAP = 16
_FOREGROUND_DELTA = 20


def _runs(flags: np.ndarray, *, min_gap: int = 0) -> list[tuple[int, int]]:
    """Inclusive ``(start, end)`` of each run of true values, merging gaps."""
    runs: list[tuple[int, int]] = []
    for index in np.flatnonzero(flags):
        position = int(index)
        if runs and position - runs[-1][1] <= min_gap + 1:
            runs[-1] = (runs[-1][0], position)
        else:
            runs.append((position, position))
    return runs


def _find_divider(diff: np.ndarray) -> int | None:
    """Y of the subtle full-width divider under the panel header, if present."""
    for y in range(4, min(diff.shape[0] - 4, _DIVIDER_SCAN_ROWS)):
        row = diff[y]
        if float(np.mean(row >= 5)) >= 0.70 and float(np.mean(row >= 30)) < 0.30:
            return y
    return None


def find_account_rows(
    roi: np.ndarray,
    *,
    max_avatar_cx_ratio: float = _MAX_AVATAR_CX_RATIO,
    min_row_height: int = _MIN_ROW_HEIGHT,
    max_row_height: int = _MAX_ROW_HEIGHT,
    min_gap: int = _MIN_ROW_GAP,
) -> list[tuple[int, int]]:
    """Click point of every account row in the switcher, top to bottom.

    Rows are found as bands of foreground separated by background, which is more
    forgiving than looking for an avatar-shaped blob: an avatar that is a photo,
    a logo or simply a light colour still leaves a row behind (the name and phone
    are in the same band). The old blob detector skipped such a row and clicked
    the account *below* it — i.e. the second one.
    """
    if roi.ndim != 3 or roi.shape[2] < 3:
        return []
    roi_h, roi_w = roi.shape[:2]
    if roi_h < _MIN_ACCOUNT_ROI_H or roi_w < _MIN_ACCOUNT_ROI_W:
        return []

    bg = np.median(roi.reshape(-1, 3), axis=0).astype(np.int16)
    diff = np.abs(roi.astype(np.int16) - bg).max(axis=2)

    divider_y = _find_divider(diff)
    search_top = (divider_y + 3) if divider_y is not None else 0

    strip_w = min(roi_w, max(_MIN_AVATAR_CX_LIMIT, round(roi_w * max_avatar_cx_ratio)))
    strip = diff[:, :strip_w] > _FOREGROUND_DELTA
    content = strip.sum(axis=1) >= max(3, round(0.05 * strip_w))

    rows: list[tuple[int, int]] = []
    for y0, y1 in _runs(content, min_gap=min_gap):
        if y1 < search_top:
            continue
        y0 = max(y0, search_top)
        if not (min_row_height <= y1 - y0 + 1 <= max_row_height):
            continue

        columns = np.flatnonzero(strip[y0 : y1 + 1].any(axis=0))
        if columns.size == 0:
            continue

        # The avatar is the leftmost block of columns; faint columns inside a
        # photo avatar are tolerated, the gap before the name is not.
        left = int(columns[0])
        right = left
        for column in columns[1:]:
            if int(column) - right > 3:
                break
            right = int(column)
        rows.append(((left + right) // 2, (y0 + y1) // 2))

    return rows


def find_account_in_roi(
    roi: np.ndarray,
    index: int = 1,
    **kwargs: float | int,
) -> tuple[int, int] | None:
    """Click point of the ``index``-th account row (``1`` = topmost)."""
    rows = find_account_rows(roi, **kwargs)  # type: ignore[arg-type]
    if not 1 <= index <= len(rows):
        return None
    return rows[index - 1]


def find_first_account_in_roi(roi: np.ndarray, **kwargs: float | int) -> tuple[int, int] | None:
    """Click point of the topmost account row (compatibility wrapper)."""
    return find_account_in_roi(roi, 1, **kwargs)


__all__ = [
    "DEFAULT_LOCK_SCREEN_STYLE",
    "LockScreenStyle",
    "accent_mask",
    "find_account_in_roi",
    "find_account_rows",
    "find_first_account_in_roi",
    "lock_screen_in_array",
]
