"""Pure frame detectors: functions that answer questions about a screenshot.

Nothing here touches the operating system: each detector takes an RGB numpy
array and returns plain data, which keeps the heuristics easy to test and to
reuse outside Windows. OS interaction lives in :mod:`tg_launcher.desktop.capture` and
:mod:`tg_launcher.unlock.lockscreen`.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

try:  # optional: it is a declared dependency, but the fallback keeps vision working
    import cv2
except Exception:  # pragma: no cover - import guard for a greenfield checkout
    cv2 = None  # type: ignore[assignment]

from tg_launcher.core.geometry import aspect_ratio, col_extent, fill_ratio, row_bands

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
#: Avatars are left-aligned: only this left strip is used to find rows.
_MAX_AVATAR_CX_RATIO = 0.38
_MIN_AVATAR_CX_LIMIT = 120
_MIN_ROW_HEIGHT = 18
_MAX_ROW_HEIGHT = 170
#: Rows are separated by background, so bands must not be merged across it; the
#: gap between a name and a phone line never splits a row because the avatar
#: spans both.
_MIN_ROW_GAP = 4
_FOREGROUND_DELTA = 20
#: A block must be at least this wide to be an avatar rather than a glyph.
_MIN_AVATAR_WIDTH = 24
#: Share of a band's height a block has to fill. A band is as tall as its tallest
#: element, so an avatar column is filled top to bottom (≈1.0) while a text line
#: is not — this is what separates an account row from the header's labels.
_AVATAR_COLUMN_FRACTION = 0.7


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


def _wide_blocks(
    strip_mask: np.ndarray, *, column_fraction: float = _AVATAR_COLUMN_FRACTION
) -> list[tuple[int, int]]:
    """Column ranges of ``strip_mask`` filled for most of their height."""
    fraction = strip_mask.mean(axis=0)
    return [
        (start, end)
        for start, end in _runs(fraction >= column_fraction, min_gap=2)
        if end - start + 1 >= _MIN_AVATAR_WIDTH
    ]


def find_account_rows(
    roi: np.ndarray,
    *,
    max_avatar_cx_ratio: float = _MAX_AVATAR_CX_RATIO,
    min_row_height: int = _MIN_ROW_HEIGHT,
    max_row_height: int = _MAX_ROW_HEIGHT,
    min_gap: int = _MIN_ROW_GAP,
    min_avatar_width: int = _MIN_AVATAR_WIDTH,
) -> list[tuple[int, int]]:
    """Click point of every account row in the switcher, top to bottom.

    A row is a band of the avatar strip that contains a *wide, mostly filled*
    block — the avatar, or the highlighted background of the currently selected
    account. That definition survives everything the earlier attempts tripped on:

    * a photo avatar (fragments into patches) still fills its columns;
    * the selected account's low-contrast full-width highlight is a row, not a
      "header divider" (mistaking it for one skipped row 1 and made the second
      account the first);
    * the header's glyph and "Edit" label are too narrow to qualify (and the search
      region starts below the chevron, so normally the header is not in it at all).

    Bands are separated by background only, so two accounts are never merged into
    one row.
    """
    if roi.ndim != 3 or roi.shape[2] < 3:
        return []
    roi_h, roi_w = roi.shape[:2]
    if roi_h < _MIN_ACCOUNT_ROI_H or roi_w < _MIN_ACCOUNT_ROI_W:
        return []

    bg = np.median(roi.reshape(-1, 3), axis=0).astype(np.int16)
    diff = np.abs(roi.astype(np.int16) - bg).max(axis=2)

    strip_w = min(roi_w, max(_MIN_AVATAR_CX_LIMIT, round(roi_w * max_avatar_cx_ratio)))
    strip = diff[:, :strip_w] > _FOREGROUND_DELTA
    content = strip.sum(axis=1) >= max(3, round(0.05 * strip_w))
    bands = [
        (y0, y1)
        for y0, y1 in _runs(content, min_gap=min_gap)
        if min_row_height <= y1 - y0 + 1 <= max_row_height
    ]

    def block_of(band: tuple[int, int], fraction: float) -> tuple[int, int] | None:
        blocks = _wide_blocks(strip[band[0] : band[1] + 1], column_fraction=fraction)
        return blocks[0] if blocks else None

    row_bands = [band for band in bands if block_of(band, _AVATAR_COLUMN_FRACTION)]
    if not row_bands:
        # No avatar-filled block anywhere: fall back to wide-but-thin content, so
        # rows whose photos blend into the panel are still clickable.
        row_bands = [
            band
            for band in bands
            if (block := block_of(band, 0.0)) is not None
            and block[1] - block[0] + 1 >= min_avatar_width
        ]
    rows: list[tuple[int, int]] = []
    for y0, y1 in row_bands:
        block = block_of((y0, y1), _AVATAR_COLUMN_FRACTION) or block_of((y0, y1), 0.0)
        left, right = block if block is not None else (0, strip_w - 1)
        rows.append(((left + right) // 2, (y0 + y1) // 2))

    return rows


# -- chat rows -------------------------------------------------------------


@dataclass(frozen=True)
class PillStyle:
    """What a row's action pill looks like, seen in pixels.

    A pill is a solid rounded box of the accent colour, flush right and vertically
    centred, drawn over the row. None of that depends on the word inside it, which
    is why this is a shape rule and not a template: the label is whatever the app
    translated it to.
    """

    #: Only the right-hand slice of the row is searched, as a fraction of its width.
    search_from_right: float = 0.5
    #: Pill height, as a fraction of the row height.
    min_height: float = 0.15
    max_height: float = 0.45
    #: Pill width / height. A translated label makes the pill wider, not taller.
    min_aspect: float = 1.2
    max_aspect: float = 4.0
    #: A pill fills its own box; text and pictures do not.
    min_fill: float = 0.6
    #: How far a pixel must be from the row background to count as "not the row".
    min_contrast: int = 40
    #: Below these the crop cannot hold a pill at all.
    min_row_width: int = 40
    min_row_height: int = 12


DEFAULT_PILL_STYLE = PillStyle()


@dataclass(frozen=True)
class RowPill:
    """Where a row's action pill is, in row-local pixels."""

    cx: int
    cy: int
    width: int
    height: int
    #: Share of the pill's own rectangle it fills; text scores far lower.
    fill: float


def _packed(pixels: np.ndarray) -> np.ndarray:
    """Three channel values packed into one integer, so a row can be counted."""
    channels = pixels[:, :3].astype(np.uint32)
    return (channels[:, 0] << 16) | (channels[:, 1] << 8) | channels[:, 2]


def row_background(row: np.ndarray, *, fraction: float = 0.5) -> np.ndarray:
    """The row's own colour: the most common pixel on its left-hand side.

    The left half holds the title and the preview, so it is mostly background;
    taking the mode there is what lets the pill test work in any theme.

    Counted by packing each pixel into one integer first: ``np.unique(axis=0)``
    sorts 2-D rows and costs 18 ms a call on a real page, while sorting one flat
    array of packed values is a fraction of that.
    """
    left = row[:, : max(1, int(row.shape[1] * fraction))].reshape(-1, row.shape[2])
    packed = _packed(left)
    colours, counts = np.unique(packed, return_counts=True)
    mode = int(colours[int(np.argmax(counts))])
    return np.array([(mode >> 16) & 0xFF, (mode >> 8) & 0xFF, mode & 0xFF], dtype=row.dtype)


def components(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """4-connected components of ``mask`` as ``(x0, y0, x1, y1, area)``, in scan order.

    Two implementations of the same answer: OpenCV's labelling when it is
    installed (a millisecond on a page-sized frame), and a plain numpy flood fill
    when it is not. Vision is the slow half of a live loop — the labelling used to
    cost 36 ms of every analyse — so the fast path is worth the branch, but the
    slow one stays because the detectors have to work on a bare numpy install.
    """
    if cv2 is not None:
        return _components_cv2(mask)
    return _components_flood(mask)


def _components_cv2(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Components by OpenCV labelling, in the same order the flood fill reports."""
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        mask.astype(np.uint8), connectivity=4
    )
    found = [
        (int(x), int(y), int(x + w - 1), int(y + h - 1), int(area))
        for x, y, w, h, area in stats[1:count]
    ]
    found.sort(key=lambda box: (box[1], box[0]))
    return found


def _components_flood(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Components by a hand-rolled flood fill: the fallback, and the reference."""
    h, w = mask.shape
    seen = np.zeros((h, w), dtype=bool)
    found: list[tuple[int, int, int, int, int]] = []
    for start_y in range(h):
        for start_x in range(w):
            if seen[start_y, start_x] or not mask[start_y, start_x]:
                continue
            stack = [(start_y, start_x)]
            seen[start_y, start_x] = True
            x0 = x1 = start_x
            y0 = y1 = start_y
            area = 0
            while stack:
                y, x = stack.pop()
                area += 1
                x0, x1 = min(x0, x), max(x1, x)
                y0, y1 = min(y0, y), max(y1, y)
                for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not seen[ny, nx]:
                        seen[ny, nx] = True
                        stack.append((ny, nx))
            found.append((x0, y0, x1, y1, area))
    return found


def find_row_pill(
    row: np.ndarray,
    style: PillStyle = DEFAULT_PILL_STYLE,
) -> RowPill | None:
    """The action pill drawn inside one chat row, or ``None``.

    ``row`` is the row's pixels (RGB). The answer is row-local: ``cx``/``cy`` is
    the pill's centre and ``fill`` is how solidly it filled its own rectangle,
    which is also what separates a pill from the timestamp and the preview text
    beside it — those are strokes, not boxes.
    """
    if row.ndim != 3 or row.shape[2] < 3:
        return None
    h, w = row.shape[:2]
    if w < style.min_row_width or h < style.min_row_height:
        return None

    background = row_background(row)
    band_x = max(0, w - round(w * style.search_from_right))
    band = row[:, band_x:, :]
    contrast = np.abs(band.astype(np.int16) - background.astype(np.int16)).max(axis=2)
    mask = contrast > style.min_contrast
    if int(mask.sum()) < 12:
        return None

    best: tuple[tuple[float, int], RowPill] | None = None
    for x0, y0, x1, y1, area in components(mask):
        pill_h = y1 - y0 + 1
        pill_w = x1 - x0 + 1
        if not (style.min_height * h <= pill_h <= style.max_height * h):
            continue
        if not (style.min_aspect <= aspect_ratio(pill_w, pill_h) <= style.max_aspect):
            continue
        fill = area / (pill_w * pill_h)
        if fill < style.min_fill:
            continue
        # A right-aligned pill: prefer the solid one, then the one nearest the edge.
        key = (round(fill, 2), band_x + x1)
        candidate = RowPill(
            cx=band_x + (x0 + x1) // 2,
            cy=(y0 + y1) // 2,
            width=pill_w,
            height=pill_h,
            fill=round(float(fill), 2),
        )
        if best is None or key > best[0]:
            best = (key, candidate)
    return best[1] if best is not None else None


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
    "DEFAULT_PILL_STYLE",
    "LockScreenStyle",
    "PillStyle",
    "RowPill",
    "accent_mask",
    "components",
    "find_account_in_roi",
    "find_account_rows",
    "find_first_account_in_roi",
    "find_row_pill",
    "lock_screen_in_array",
    "row_background",
]
