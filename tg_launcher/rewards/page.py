"""Vision model of a bot's page inside Telegram.

A bot's page is a web view: there is no accessibility tree to read, so the page is
recognised the way a person recognises it — by the shapes it draws. Two of those
shapes carry the whole model:

* the **status icons**, a column of small marks down the right-hand side with one
  mark per card. They give the cards' rows and, from the spacing between them,
  each card's height — so a card can be named by position without reading a word
  of its text;
* the **button**, the solid pill a card draws when it still has something to
  press. A card that has been dealt with draws text and a status glyph there
  instead, so "is there a filled block?" is the whole claimed-or-not question.

Both tests are relative to what surrounds them (a local background, the card's
own background), so the model does not carry a colour table: a dark theme, a
light theme or a different accent colour all read the same way.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, replace

import numpy as np

from tg_launcher.core.detectors import RowPill, aspect_ratio, components, row_background


@dataclass(frozen=True)
class CardStyle:
    """What a card's status icon and button look like, in proportions."""

    #: A status icon is a small, roughly square mark near the right edge.
    min_icon: int = 10
    max_icon: int = 34
    #: A solid tile is a picture, not a status glyph.
    max_icon_fill: float = 0.9
    #: Two boxes are "the same tile" when their sides agree within this many pixels.
    column_tolerance: int = 3
    #: Where the icon column lives: past this share of the frame's width.
    icon_side: float = 0.6
    #: Fewer marks than this is a stray feature, not a list of cards. A page that
    #: shows fewer (a window too short to show three) reads as "not there yet",
    #: which only costs the step another scroll.
    min_cards: int = 3
    #: Cards are evenly stacked, so their spacing may not wander by more than this
    #: share of the pitch before the "column" is really a few stray marks.
    max_pitch_wander: float = 0.2
    #: The button inside a card: wider than tall, solid, clear of the icon column.
    min_button_width: int = 45
    max_button_width: int = 220
    min_button_height: int = 22
    max_button_height: int = 64
    min_button_fill: float = 0.7
    max_button_aspect: float = 4.5
    #: How far a pixel must stand out from its surroundings to count as "drawn".
    min_contrast: int = 45
    #: Radius of the local background that contrast is measured against.
    background_radius: int = 12
    #: Below this the crop cannot hold a card at all.
    min_frame_width: int = 120
    min_frame_height: int = 120


DEFAULT_CARD_STYLE = CardStyle()


@dataclass(frozen=True)
class CardRow:
    """One card in the page's list, and the button it still offers."""

    #: Centre of the card's band, in frame pixels.
    cy: int
    #: The card's vertical extent, in frame pixels.
    top: int
    bottom: int
    #: The button to press, or ``None`` when the card has nothing left to press.
    action: RowPill | None

    @property
    def claimed(self) -> bool:
        """True when the card draws nothing to press — it has been dealt with."""
        return self.action is None


def local_background(frame: np.ndarray, radius: int) -> np.ndarray:
    """The frame blurred over ``radius`` — what the page looks like undrawn on.

    A box blur by integral image: cheap, dependency-free, and it turns
    "stands out from its surroundings" into one subtraction, which is what keeps
    the model independent of the theme's actual colours.
    """
    side = max(1, int(radius))
    height, width = frame.shape[:2]
    padded = np.pad(frame.astype(np.int32), ((side, side), (side, side), (0, 0)), mode="edge")
    integral = np.zeros(
        (height + 2 * side + 1, width + 2 * side + 1, frame.shape[2]), dtype=np.int64
    )
    integral[1:, 1:] = padded.cumsum(axis=0).cumsum(axis=1)
    total = (
        integral[2 * side + 1 :, 2 * side + 1 :]
        - integral[:height, 2 * side + 1 :]
        - integral[2 * side + 1 :, :width]
        + integral[:height, :width]
    )
    area = (2 * side + 1) ** 2
    return np.rint(total / area).astype(np.int16)


def drawn_mask(frame: np.ndarray, style: CardStyle = DEFAULT_CARD_STYLE) -> np.ndarray:
    """Pixels that stand out from the page behind them: text, icons, buttons."""
    background = local_background(frame, style.background_radius)
    contrast = np.abs(frame.astype(np.int16) - background).max(axis=2)
    return contrast > style.min_contrast


def _fragments(mask: np.ndarray) -> list[tuple[int, int, int, int, int]]:
    """Components with nearby boxes merged, so one glyph is not two blobs."""
    boxes = [list(box) for box in components(mask)]
    merged = True
    while merged:
        merged = False
        for index, box in enumerate(boxes):
            for other in boxes[index + 1 :]:
                if (
                    box[0] <= other[2] + 4
                    and other[0] <= box[2] + 4
                    and box[1] <= other[3] + 4
                    and other[1] <= box[3] + 4
                ):
                    box[0] = min(box[0], other[0])
                    box[1] = min(box[1], other[1])
                    box[2] = max(box[2], other[2])
                    box[3] = max(box[3], other[3])
                    box[4] += other[4]
                    boxes.remove(other)
                    merged = True
                    break
            if merged:
                break
    return [tuple(box) for box in boxes]  # type: ignore[misc]


def _icon_boxes(
    boxes: list[tuple[int, int, int, int, int]],
    width: int,
    style: CardStyle,
    offset: int = 0,
) -> list[tuple[int, int, int, int]]:
    """Boxes the size of a status icon, on the icon's side of the frame.

    ``offset`` is where the searched strip starts in the frame, so boxes measured
    in a cropped strip are reported in frame pixels. The strip is worth cropping
    to: the icons are a tenth of the frame, and a mask of the whole page is a mask
    full of glyphs to label and merge for nothing.
    """
    found = []
    for x0, y0, x1, y1, area in boxes:
        box_w = x1 - x0 + 1
        box_h = y1 - y0 + 1
        if not (
            style.min_icon <= box_w <= style.max_icon and style.min_icon <= box_h <= style.max_icon
        ):
            continue
        if area / (box_w * box_h) > style.max_icon_fill:
            continue
        if (x0 + x1) / 2 + offset < width * style.icon_side:
            continue
        found.append((x0 + offset, y0, x1 + offset, y1))
    return found


def _column(
    icons: list[tuple[int, int, int, int]], style: CardStyle
) -> list[tuple[int, int, int, int]]:
    """The icons that are the same mark repeated down the page.

    A status icon is the same tile on every card — only the glyph inside it
    changes — so a real column repeats its box within a pixel or two. Anything
    else that happens to be the right size (a word, a spinner) does not survive
    this, which is what keeps a loading page from looking like a card list.
    """
    best: list[tuple[int, int, int, int]] = []
    for anchor in icons:
        near = [
            icon
            for icon in icons
            if abs(icon[0] - anchor[0]) <= style.column_tolerance
            and abs(icon[2] - anchor[2]) <= style.column_tolerance
            and abs((icon[3] - icon[1]) - (anchor[3] - anchor[1])) <= style.column_tolerance
        ]
        if len(near) > len(best):
            best = near
    return best if len(best) >= style.min_cards else []


def _rows(icons: list[tuple[int, int, int, int]], style: CardStyle) -> list[int]:
    """The centre line of each card, from the icons of its column."""
    rows: list[int] = []
    for _x0, y0, _x1, y1 in sorted(icons, key=lambda icon: icon[1]):
        centre = (y0 + y1) // 2
        if not rows or centre - rows[-1] > 8:
            rows.append(centre)

    gaps = [later - earlier for earlier, later in itertools.pairwise(rows)]
    if gaps:
        pitch = float(np.median(gaps))
        if pitch > 0 and max(abs(gap - pitch) for gap in gaps) > pitch * style.max_pitch_wander:
            return []
    return rows


def _band(row_cy: int, pitch: float) -> tuple[int, int]:
    """The card around an icon: half a pitch up and down.

    Left unclamped on purpose — a band that reaches past the frame's edge is how
    the caller learns that the card is only half on screen.
    """
    half = max(8, round(pitch / 2))
    return row_cy - half, row_cy + half


def _button(band: np.ndarray, icon_left: int, style: CardStyle) -> RowPill | None:
    """The solid pill a card offers, if it offers one.

    Measured against the card's own background (the most common colour on its
    left) rather than against edges: a button is a *block*, so unlike a glyph its
    middle does not stand out from its border, and only a solid area scores high.
    """
    if band.ndim != 3 or band.shape[2] < 3:
        return None
    background = row_background(band)
    contrast = np.abs(band.astype(np.int16) - background.astype(np.int16)).max(axis=2)
    mask = contrast > style.min_contrast
    if int(mask.sum()) < 40:
        return None

    best: tuple[int, int, RowPill] | None = None
    for x0, y0, x1, y1, area in components(mask):
        box_w = x1 - x0 + 1
        box_h = y1 - y0 + 1
        if not (style.min_button_width <= box_w <= style.max_button_width):
            continue
        if not (style.min_button_height <= box_h <= style.max_button_height):
            continue
        if aspect_ratio(box_w, box_h) > style.max_button_aspect:
            continue
        # The status icon lives here; a glyph is not a button.
        if x0 >= icon_left - 4:
            continue
        fill = area / (box_w * box_h)
        if fill < style.min_button_fill:
            continue
        found = RowPill(
            cx=(x0 + x1) // 2,
            cy=(y0 + y1) // 2,
            width=box_w,
            height=box_h,
            fill=round(float(fill), 2),
        )
        # Prefer the topmost button, then the roomiest one.
        key = (y0, -area)
        if best is None or key < best[:2]:
            best = (y0, -area, found)
    return best[2] if best is not None else None


def find_cards(
    frame: np.ndarray,
    style: CardStyle = DEFAULT_CARD_STYLE,
) -> list[CardRow]:
    """The page's cards, top to bottom, each with the button it still offers.

    ``frame`` is the page's pixels (RGB, client area). An empty list means either
    "the page is not a card list" or "the list is not on screen yet" — the caller
    cannot tell those apart, and does not need to: both mean "scroll and look
    again".
    """
    if frame.ndim != 3 or frame.shape[2] < 3:
        return []
    height, width = frame.shape[:2]
    if width < style.min_frame_width or height < style.min_frame_height:
        return []

    # Only the icon's side of the frame can hold an icon: crop before the mask, so
    # the components to label and merge are the marks that matter and not every
    # glyph of every card.
    strip_left = max(0, int(width * style.icon_side) - style.max_icon)
    strip = frame[:, strip_left:]
    icons = _column(
        _icon_boxes(_fragments(drawn_mask(strip, style)), width, style, offset=strip_left),
        style,
    )
    centres = _rows(icons, style)
    if not centres:
        return []

    gaps = [later - earlier for earlier, later in itertools.pairwise(centres)]
    pitch = float(np.median(gaps)) if gaps else max(style.max_icon * 3, 40)
    icon_left = min(x0 for x0, _y0, _x1, _y1 in icons)

    cards = []
    for centre in centres:
        top, bottom = _band(centre, pitch)
        visible = frame[max(0, top) : min(height, bottom + 1)]
        action = _button(visible, icon_left, style)
        if action is not None:
            action = replace(action, cy=action.cy + max(0, top))
        cards.append(CardRow(cy=centre, top=top, bottom=bottom, action=action))
    return cards


__all__ = [
    "DEFAULT_CARD_STYLE",
    "CardRow",
    "CardStyle",
    "drawn_mask",
    "find_cards",
    "local_background",
]
