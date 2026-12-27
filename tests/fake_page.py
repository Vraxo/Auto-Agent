"""Frames that look like a bot's reward page, for the rewards tests.

The real page is a web view drawn in Telegram's dark palette: a column of status
icons down the right, one per card, and a solid pill on the cards that still have
something to press. These helpers draw the same shapes (and a light-theme twin),
so the detector is tested on what it actually keys on rather than on a fixture
nobody can reproduce.
"""

from __future__ import annotations

import numpy as np

DARK = {
    "page": (18, 35, 83),
    "card": (20, 70, 118),
    "title": (238, 240, 250),
    "muted": (150, 168, 205),
    "accent": (54, 135, 253),
    "done": (16, 184, 129),
}
LIGHT = {
    "page": (238, 240, 246),
    "card": (252, 252, 255),
    "title": (28, 30, 40),
    "muted": (108, 112, 126),
    "accent": (52, 120, 246),
    "done": (18, 150, 112),
}

#: Card pitch and height of the drawn cards, in pixels.
CARD_PITCH = 125
CARD_TOP = 6
ICON_SIZE = 23
#: Button width of the page's first card, and how much wider each card below it
#: draws its own. Every card's button is a different width on purpose: it is what
#: lets a test — or a run's log — say *which* card was pressed without reading a
#: word of text.
BUTTON_WIDTH = 75
BUTTON_STEP = 11
#: Card inset from the frame's sides.
CARD_INSET = 12


def loading_frame(*, width: int = 420, height: int = 500, light: bool = False) -> np.ndarray:
    """The page before it renders: one flat wash, nothing card-shaped on it."""
    palette = LIGHT if light else DARK
    frame = np.empty((height, width, 3), dtype=np.uint8)
    for y in range(height):
        shade = np.array(palette["page"], dtype=np.int16)
        frame[y, :] = np.clip(shade + y // 40, 0, 255).astype(np.uint8)
    return frame


def _ring(
    frame: np.ndarray, cx: int, cy: int, colour: tuple[int, int, int], radius: int = 10
) -> None:
    """A status glyph: a ring with a tick, not a solid tile."""
    ys, xs = np.ogrid[: frame.shape[0], : frame.shape[1]]
    distance = np.hypot(ys - cy, xs - cx)
    ring = (distance <= radius) & (distance >= radius - 3)
    frame[ring] = colour
    tick = (np.abs(xs - cx) <= radius) & (np.abs(ys - cy) <= 1) & (xs > cx - 2)
    frame[tick & (distance <= radius - 4)] = colour


def page_frame(
    *,
    cards: int = 4,
    claimable: tuple[int, ...] = (3,),
    width: int = 420,
    height: int = 500,
    light: bool = False,
    icons: bool = True,
    offset: int = 0,
    first: int = 0,
) -> np.ndarray:
    """A card list: ``cards`` rows, with a solid button on each ``claimable`` row.

    Card indices are 0-based and the page's first card is index 0 — the daily
    reward. Claimable cards draw their button at the card's left, the way the
    real page does.

    ``offset`` is how far the page has been scrolled down: the list is drawn on a
    taller canvas and the top ``offset`` rows are cut away, so a page scrolled
    past its first card looks exactly like a page whose first card is at the top
    — the whole point of the tests that use it.

    ``first`` is the page number of the topmost card drawn, so a list whose first
    card has gone can be drawn with the cards below it slid up into its place,
    buttons and all, exactly as a claimed card's list redraws.
    """
    palette = LIGHT if light else DARK
    canvas = loading_frame(width=width, height=height + offset, light=light)
    accent = np.array(palette["accent"], dtype=np.uint8)
    done = np.array(palette["done"], dtype=np.uint8)
    left, right = CARD_INSET, width - CARD_INSET
    frame = canvas  # drawn in full, cropped at the end

    for index in range(cards):
        page_index = first + index
        top = CARD_TOP + index * CARD_PITCH
        if top + CARD_PITCH - 8 > height + offset:
            break
        # The card itself.
        frame[top + 2 : top + CARD_PITCH - 10, left:right] = palette["card"]
        icon_cy = top + 58
        # Its title and its subdued line, both too thin to be a button.
        frame[top + 26 : top + 34, right - 180 : right - 60] = palette["title"]
        frame[top + 40 : top + 45, right - 150 : right - 60] = palette["muted"]
        # The countdown a card shows once it has been dealt with.
        frame[top + 92 : top + 98, left + 12 : left + 82] = palette["accent"]
        if icons:
            _ring(frame, right - 22, icon_cy, tuple(int(channel) for channel in done))
        if page_index in claimable:
            width = BUTTON_WIDTH + BUTTON_STEP * page_index
            frame[top + 75 : top + 115, left + 8 : left + 8 + width] = accent
    return canvas[offset : offset + height]


__all__ = [
    "BUTTON_STEP",
    "BUTTON_WIDTH",
    "CARD_INSET",
    "CARD_PITCH",
    "CARD_TOP",
    "DARK",
    "ICON_SIZE",
    "LIGHT",
    "loading_frame",
    "page_frame",
]
