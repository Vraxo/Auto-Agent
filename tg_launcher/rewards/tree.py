"""The reward list as the page itself describes it.

The vision model exists because a bot's page is a web view and nobody promised it
publishes anything. But a Chromium-based web view *can* publish its accessibility
tree — role, name and rectangle for every element it draws — and Windows hands
that over for free. When it does, "what do we have?" does not have to be inferred
from shapes at all: the page says "four rows, this one is a button called Claim,
here is its rectangle".

So this is tried first, and the pixels remain the fallback. The rule is the same
one the shape reader uses to trust a column of icons: a list is *rows of one kind
at an even pitch*, each with something to press. Anything that does not look like
that is not a reward list, and saying so — rather than pressing the first button
a chat happens to publish — is the whole point of the gate.
"""

from __future__ import annotations

import itertools
import logging
from dataclasses import dataclass

from tg_launcher.core.detectors import RowPill
from tg_launcher.desktop import uia

log = logging.getLogger(__name__)

#: How much of the tree to copy: a page's list is shallow, and a hung app must not
#: cost more than a moment.
TREE_LIMITS = {"max_depth": 14, "max_nodes": 2500, "budget": 2.0}

#: Kinds that are something to press. The tree names them; nothing is guessed.
PRESSABLE = ("button", "hyperlink", "link", "splitbutton", "menuitem", "checkbox")

#: Kinds that can hold a row's names without being one.
CONTAINER = ("group", "pane", "list", "listitem", "custom", "document", "text", "")

#: Rows must agree with each other this closely to count as a list: heights within
#: this many pixels, and the pitch between rows within this share of it.
ROW_TOLERANCE = 6
MAX_PITCH_WANDER = 0.25

#: A card needs a name and a rectangle worth pressing; a list needs three of them.
MIN_ROWS = 3
MIN_ROW_HEIGHT = 18
MAX_ROW_HEIGHT = 260
MIN_ROW_WIDTH = 120


@dataclass(frozen=True)
class TreeCard:
    """One row of the page's list, in client pixels, as the page described it."""

    #: The label the page published for the row (the reward's title, usually).
    name: str
    top: int
    bottom: int
    left: int
    right: int
    #: The thing to press inside the row, or ``None`` when the row offers nothing.
    action: RowPill | None

    @property
    def claimed(self) -> bool:
        return self.action is None


def _centre(rect: uia.ScreenRect) -> tuple[int, int]:
    left, top, right, bottom = rect
    return (left + right) // 2, (top + bottom) // 2


def _pressable(control: uia.Control) -> uia.Control | None:
    """The pressable control inside a row: itself, or the roomiest child."""
    found = [
        node
        for node, _ancestors in control.walk()
        if node.entry in PRESSABLE and node.rect is not None and node.area > 0
    ]
    if not found:
        return None
    return max(found, key=lambda node: node.area)


def _box(node: uia.Control) -> uia.ScreenRect | None:
    """A control's rectangle, if it has one worth calling a row."""
    rect = node.rect
    if rect is None:
        return None
    if not (MIN_ROW_HEIGHT <= rect[3] - rect[1] <= MAX_ROW_HEIGHT):
        return None
    if rect[2] - rect[0] < MIN_ROW_WIDTH:
        return None
    return rect


def _rows(tree: uia.Control) -> list[uia.Control]:
    """The controls that look like rows of one list: same kind, same shape, even pitch.

    The same gate the icon column has to pass, applied to what the app published:
    rows of one kind, the same width, an even pitch down the page. A handful of
    buttons that happen to be the same height is not a list, and is turned down.
    """
    candidates = [
        (node, box)
        for node, _ancestors in tree.walk()
        if node.entry in CONTAINER and not _pressable_only(node) and (box := _box(node)) is not None
    ]
    best: list[uia.Control] = []
    for anchor, anchor_box in candidates:
        height = anchor_box[3] - anchor_box[1]
        near = [
            node
            for node, box in candidates
            if node.entry == anchor.entry
            and abs((box[3] - box[1]) - height) <= ROW_TOLERANCE
            and abs(box[0] - anchor_box[0]) <= ROW_TOLERANCE
            and abs(box[2] - anchor_box[2]) <= ROW_TOLERANCE
        ]
        if len(near) > len(best):
            best = near
    if len(best) < MIN_ROWS:
        return []

    rows = sorted(best, key=lambda node: node.rect[1] if node.rect else 0)
    centres = [(box[1] + box[3]) // 2 for box in (_box(node) or (0, 0, 0, 0) for node in rows)]
    gaps = [later - earlier for earlier, later in itertools.pairwise(centres) if later > earlier]
    if not gaps:
        return []
    pitch = sum(gaps) / len(gaps)
    if pitch <= 0 or max(abs(gap - pitch) for gap in gaps) > pitch * MAX_PITCH_WANDER:
        return []  # not a list, just some boxes of a similar height
    return rows


def _pressable_only(node: uia.Control) -> bool:
    """A row that is itself a button is a button, not a card."""
    return node.entry in PRESSABLE


def _card(node: uia.Control, to_client) -> TreeCard | None:
    rect = node.rect
    if rect is None:
        return None
    left, top, right, bottom = rect
    x0, y0 = to_client(left, top)
    x1, y1 = to_client(right, bottom)
    target = _pressable(node)
    action = None
    if target is not None and target.rect is not None:
        press = target.rect
        if press != rect:  # the row *is* the button: it is the card, not its pill
            centre_x, centre_y = to_client(*_centre(press))
            width = press[2] - press[0]
            height = press[3] - press[1]
            action = RowPill(
                cx=centre_x, cy=centre_y, width=int(width), height=int(height), fill=1.0
            )
    name = node.name.strip()
    return TreeCard(
        name=name,
        top=min(y0, y1),
        bottom=max(y0, y1),
        left=min(x0, x1),
        right=max(x0, x1),
        action=action,
    )


def read_cards(hwnd: int, *, tree: uia.Control | None = None, to_client=None) -> list[TreeCard]:
    """The reward list from the window's own accessibility tree; ``[]`` if silent.

    ``hwnd`` is the window to read, ``tree`` an already-copied tree to save a
    second walk, and ``to_client`` the screen→client conversion (Windows' own, by
    default). An empty list means "the page does not describe itself like a list",
    which is not an error: the pixels are then the only witness, and the caller
    falls back to them.
    """
    if tree is None:
        tree = uia.window_tree(hwnd, **TREE_LIMITS)
    if tree is None:
        return []
    if to_client is None:
        to_client = _client_converter(hwnd)
    if to_client is None:
        return []

    rows = _rows(tree)
    if not rows:
        log.debug("the page's tree is not shaped like a list of rewards")
        return []
    cards = [card for card in (_card(row, to_client) for row in rows) if card is not None]
    if len(cards) < MIN_ROWS:
        return []
    if not any(card.action is not None for card in cards):
        log.debug("the page's tree describes %d rows and none of them is pressable", len(cards))
    return cards


def _client_converter(hwnd: int):
    """Screen→client for one window, or ``None`` where there is no Windows."""
    try:
        import win32gui
    except Exception:  # pragma: no cover - only reached off Windows
        return None

    def to_client(x: int, y: int) -> tuple[int, int]:
        return win32gui.ScreenToClient(hwnd, (int(x), int(y)))

    return to_client


__all__ = ["MAX_PITCH_WANDER", "MIN_ROWS", "PRESSABLE", "ROW_TOLERANCE", "TreeCard", "read_cards"]
