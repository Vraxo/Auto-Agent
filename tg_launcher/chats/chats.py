"""Find a chat by its title, and the action button inside that row.

Pure logic over the :class:`~tg_launcher.desktop.uia.Control` snapshots — no Windows, no
screenshots — so the interesting part (which row is "Baraye Azadi App", and is
there an "Open" button in it) is tested on any OS.

Titles arrive from the app exactly as it rendered them: with a zero-width
non-joiner in Persian text, with Arabic yeh/kaf instead of Persian ones, with the
preview and timestamp appended, in whatever case. :func:`normalize_title` and
:func:`titles_match` deal with that instead of asking the caller for a perfect
string.
"""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from difflib import SequenceMatcher

from tg_launcher.desktop.uia import Control, ScreenRect

#: Invisible formatting characters that show up in titles and break equality.
_INVISIBLE = dict.fromkeys(map(ord, "\u200b\u200d\u200e\u200f\u2060\ufeff"), None)
#: A zero-width non-joiner separates words inside Persian titles, so it is a space.
_INVISIBLE[ord("\u200c")] = " "
#: Letters that differ between Arabic and Persian spellings of the same name.
# Escapes, not literals: a reader can see exactly which code points are involved.
_SPELLINGS = str.maketrans(
    {
        "\u064a": "\u06cc",  # Arabic yeh → Persian yeh
        "\u0643": "\u06a9",  # Arabic kaf → Persian kaf
        "\u0629": "\u0647",  # teh marbuta → heh
        "\u06c0": "\u0647",  # heh with yeh above → heh
        "\u0623": "\u0627",  # alef with hamza above → alef
        "\u0625": "\u0627",  # alef with hamza below → alef
        "\u0622": "\u0627",  # alef with madda → alef
        "\u0640": "",  # tatweel, purely decorative
    }
)
#: Control kinds that carry one row of a list.
_ROW_KINDS = frozenset({"listitem", "listitemdata", "treeitem", "datagriditem", "dataitem", "row"})
#: How similar two titles must be to count as the same chat.
_FUZZY_RATIO = 0.85


def normalize_title(title: str) -> str:
    """Case-fold a title, unify Arabic/Persian letters, drop invisible characters."""
    cleaned = title.translate(_INVISIBLE).translate(_SPELLINGS)
    return " ".join(unicodedata.normalize("NFC", cleaned).casefold().split())


def titles_match(candidate: str, wanted: str) -> bool:
    """True when ``candidate`` is, or contains, the wanted chat title.

    Containment matters because a row's accessible name often carries the last
    message and the date ("Baraye Azadi App, Sticker, 2026-10-26"), while the
    title is what the caller knows.
    """
    have, want = normalize_title(candidate), normalize_title(wanted)
    if not want or not have:
        return False
    if have == want:
        return True
    if len(want) < 3:
        return False
    return want in have or have in want


def best_title(candidates: Sequence[str], wanted: str) -> int | None:
    """Index of the best match in ``candidates``: exact, contained, then fuzzy."""
    normalized = [normalize_title(candidate) for candidate in candidates]
    want = normalize_title(wanted)
    if not want:
        return None

    for index, candidate in enumerate(normalized):
        if candidate == want:
            return index
    for index, candidate in enumerate(normalized):
        if want in candidate or candidate in want:
            return index

    best_index: int | None = None
    best_ratio = _FUZZY_RATIO
    for index, candidate in enumerate(normalized):
        ratio = SequenceMatcher(None, candidate, want).ratio()
        if ratio >= best_ratio:
            best_index, best_ratio = index, ratio
    return best_index


#: How many of a row's own buttons a failure message names.
_MAX_NAMED_BUTTONS = 6


@dataclass(frozen=True)
class ChatRow:
    """A chat row that matched, plus the action button inside it (if any)."""

    title: str
    rect: ScreenRect | None
    action: Control | None = None
    action_name: str = ""
    #: Buttons the row does publish, for the failure message that says "not that
    #: one" — usually the labels to pass via ``--chat-button``.
    buttons: tuple[str, ...] = ()

    @property
    def click_target(self) -> ScreenRect | None:
        """The action button's rectangle, falling back to the row itself."""
        if self.action is not None and self.action.rect is not None:
            return self.action.rect
        return self.rect


def _is_row_like(control: Control) -> bool:
    return control.rect is not None and control.entry in _ROW_KINDS


def _actions(control: Control, action: str) -> list[Control]:
    """Controls labelled ``action`` inside ``control`` (buttons win over labels)."""
    want = normalize_title(action)
    buttons: list[Control] = []
    labels: list[Control] = []
    for node, _ancestors in control.walk():
        if node.rect is None or not node.name:
            continue
        if normalize_title(node.name) != want:
            continue
        if node.entry == "button":
            buttons.append(node)
        else:
            labels.append(node)
    if buttons:
        return sorted(buttons, key=lambda node: node.area)
    return sorted(labels, key=lambda node: node.area)[:1]


def _find_action(control: Control, action: str) -> Control | None:
    """The button labelled ``action`` inside ``control`` (smallest, if several)."""
    found = _actions(control, action)
    return found[0] if found else None


def _height(control: Control) -> int:
    if control.rect is None:
        return 0
    return control.rect[3] - control.rect[1]


def _row_action(node: Control, ancestors: tuple[Control, ...], action: str) -> Control | None:
    """The action button of the row around ``node``, when that row is unambiguous.

    Guards against clicking a neighbour: the ancestor must be row-sized (not the
    whole list) and must hold exactly one such button.
    """
    height = _height(node)
    if height <= 0:
        return None
    for ancestor in reversed(ancestors):  # nearest ancestor first
        if _height(ancestor) > 4 * height:
            return None  # far taller than one row: that is the list, not the row
        found = _actions(ancestor, action)
        if len(found) == 1:
            return found[0]
        if len(found) > 1:
            return None  # several rows under it: which button is ours is unclear
    return None


def _inside(inner: ScreenRect, outer: ScreenRect, tolerance: int = 4) -> bool:
    """True when ``inner`` sits inside ``outer`` (a few pixels of slack)."""
    return (
        inner[0] >= outer[0] - tolerance
        and inner[1] >= outer[1] - tolerance
        and inner[2] <= outer[2] + tolerance
        and inner[3] <= outer[3] + tolerance
    )


def overlay_action(tree: Control, row_rect: ScreenRect, action: str) -> Control | None:
    """A control labelled ``action`` drawn *over* ``row_rect``, wherever it hangs.

    Hover pills are sometimes parented to the list or to the window rather than to
    the row they belong to, so a row can look button-less even though the pill is
    published as a sibling. The geometry is what makes it safe: only a control that
    lies inside this row's rectangle counts, so a neighbour's pill cannot be picked
    up, and a button wins over a label when both match.
    """
    want = normalize_title(action)
    best: tuple[tuple[int, int], Control] | None = None
    for node, _ancestors in tree.walk():
        if node is tree or node.rect is None or not node.name:
            continue
        if normalize_title(node.name) != want or not _inside(node.rect, row_rect):
            continue
        if node.rect == row_rect:
            continue  # the row itself is named like its own button: not a pill
        key = (0 if node.entry == "button" else 1, node.area)
        if best is None or key < best[0]:
            best = (key, node)
    return best[1] if best is not None else None


def row_buttons(control: Control, *, limit: int = _MAX_NAMED_BUTTONS) -> tuple[str, ...]:
    """Names of the buttons published inside ``control``, in tree order.

    Answers "what *is* in that row?" when the wanted label is missing, which is
    the difference between a dead end and "pass ``--chat-button "Mute"``".
    """
    names: list[str] = []
    for node, _ancestors in control.walk():
        if node is control or node.entry != "button" or not node.name:
            continue
        if node.name not in names:
            names.append(node.name)
        if len(names) >= limit:
            break
    return tuple(names)


def find_chat_row(tree: Control, wanted: str, *, action: str = "open") -> ChatRow | None:
    """Locate the row for ``wanted`` and the ``action`` button inside it.

    The row is the *best* control whose label matches: a list item beats a loose
    label, an exact title beats a longer one, and the larger rectangle wins.

    Candidates are tried best-first until one *contains* the action button: when
    a row exposes only its title as text, the row itself is the next candidate
    and the button is found there. A candidate without a button of its own never
    borrows one from an ancestor — that would click a neighbouring chat.
    """
    want = normalize_title(wanted)
    scored: list[tuple[tuple[int, int, int], Control, tuple[Control, ...]]] = []
    for node, ancestors in tree.walk():
        if node.rect is None or not titles_match(node.name, wanted):
            continue
        # A row beats a label inside a row; an exact title beats a longer label
        # ("پارسا" must not resolve to "پارسا ۲"); the biggest rectangle wins.
        score = (
            1 if _is_row_like(node) else 0,
            1 if normalize_title(node.name) == want else 0,
            node.area,
        )
        scored.append((score, node, ancestors))
    if not scored:
        return None

    scored.sort(key=lambda item: item[0], reverse=True)
    for _score, node, ancestors in scored:
        # The candidate's own subtree first; then the row around it, which is
        # where the pill lives when the row only exposes its title as text.
        button = _find_action(node, action) or _row_action(node, ancestors, action)
        if button is not None:
            return ChatRow(node.name, node.rect, button, action)

    _score, node, _ancestors = scored[0]
    if node.rect is not None:
        # Last chance: the pill may be published over the row instead of inside it.
        overlay = overlay_action(tree, node.rect, action)
        if overlay is not None:
            return ChatRow(node.name, node.rect, overlay, action, buttons=row_buttons(node))
    return ChatRow(node.name, node.rect, buttons=row_buttons(node))


def list_chat_titles(tree: Control, *, limit: int = 200) -> list[str]:
    """Titles of the rows the tree exposes, in tree order (for diagnostics)."""
    titles: list[str] = []
    for node, _ancestors in tree.walk():
        if len(titles) >= limit:
            break
        if _is_row_like(node) and node.name and node.name not in titles:
            titles.append(node.name)
    if titles:
        return titles

    # The app may not publish list semantics; any labelled box below the window
    # is better than nothing when a human is reading the output.
    fallback: list[str] = []
    for node, _ancestors in tree.walk():
        if len(fallback) >= limit:
            break
        if node is tree:
            continue
        if node.rect is not None and node.name and node.name not in fallback:
            fallback.append(node.name)
    return fallback


def chat_candidates(nodes: Iterable[Control]) -> list[str]:
    """Convenience: titles of the row-like controls among ``nodes``."""
    return [node.name for node in nodes if _is_row_like(node) and node.name]


__all__ = [
    "ChatRow",
    "best_title",
    "chat_candidates",
    "find_chat_row",
    "list_chat_titles",
    "normalize_title",
    "overlay_action",
    "row_buttons",
    "titles_match",
]
