"""Collecting a bot page's rewards: scroll to the list, press what it offers, check.

The page is a web view and the rewards sit below the fold, so the step scrolls the
way a person would: back to the top first (so "the first card" really is the first
one), then one nudge at a time, looking after each until the top card is on screen
whole. It never counts pixels or assumes a page height — what the frame shows is
the only input.

Once there, the first card that still draws a button gets pressed, and the step
looks again to see whether the card stopped offering it. A card that offers
nothing has been dealt with, which is also how a re-run on the same day knows to
leave the page alone instead of clicking into a reward somebody already took.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

from tg_launcher.core.config import get_settings
from tg_launcher.core.runner import Context, Step, StepResult
from tg_launcher.desktop.interaction import click_at_client, scroll_at_client
from tg_launcher.rewards.page import CardRow, find_cards

if TYPE_CHECKING:  # pragma: no cover - typing only
    # Windows-only at runtime, so it is imported where it is used.
    from tg_launcher.desktop.windows import WindowInfo

log = logging.getLogger(__name__)

#: Wheel notches per look while hunting for the card list.
SCROLL_NOTCHES = 2
#: Notches per nudge while returning to the top of the page.
REWIND_NOTCHES = 8
#: How many nudges to spend finding the top before giving up on it.
REWIND_CHUNKS = 8
#: Seconds to let a scroll settle before looking again.
SCROLL_SETTLE = 0.25
#: Seconds to wait after a click before looking again.
VERIFY_DELAY = 0.6
#: Seconds to let a page window that is still opening appear before giving up on it.
PAGE_WINDOW_WAIT = 2.0
#: Where on the page the wheel is turned, as a share of the client area: over the
#: content and clear of the tab bar pinned to the bottom.
WHEEL_AT = (0.5, 0.4)


@dataclass(frozen=True)
class Sight:
    """One look at the page: what it shows, and how big the window was."""

    cards: list[CardRow]
    width: int
    height: int

    @property
    def settled(self) -> bool:
        """True when the first card is on screen whole.

        A band that reaches past either edge belongs to a card the frame only
        half shows — the one above it has scrolled away, which is exactly the
        case where "the first card I can see" is not the page's first card.
        """
        if not self.cards:
            return False
        first = self.cards[0]
        return first.top >= 0 and first.bottom < self.height


def is_rewards_chat(chat: str | None, rewards_chat: str | None) -> bool:
    """Whether the chat a run opened is the bot whose page hands out the rewards."""
    if not chat or not rewards_chat:
        return False
    return chat.strip().casefold() == rewards_chat.strip().casefold()


def _look(ctx: Context) -> Sight | None:
    """Read the page's pixels and find its cards; ``None`` when it cannot be read."""
    try:
        from tg_launcher.desktop import capture

        frame = capture.grab_client_rgb(ctx.hwnd)
    except Exception as exc:  # a window that closed mid-run, a capture that failed
        log.debug("could not read the page's pixels: %s", exc)
        return None
    if frame is None:
        return None
    return Sight(cards=find_cards(frame), width=frame.shape[1], height=frame.shape[0])


def _changed(before: Sight, after: Sight) -> bool:
    """Whether two looks show a different shape of page (a scroll that moved)."""
    if (before.width, before.height) != (after.width, after.height):
        return True
    return [(card.cy, card.top, card.bottom) for card in before.cards] != [
        (card.cy, card.top, card.bottom) for card in after.cards
    ]


def _wheel_point(sight: Sight) -> tuple[int, int]:
    """A point over the page's content, from what the frame measured."""
    return round(sight.width * WHEEL_AT[0]), round(sight.height * WHEEL_AT[1])


def _page_windows(ctx: Context) -> list[WindowInfo]:
    """Where the page could be, best guess first.

    A bot's mini-app opens in a window of its own, and the page is *there* while
    the window it was opened from keeps showing the chat. That matters more than
    it sounds: the capture is of a screen region, so a window hidden behind
    another cannot be read at all, and every pointer action raises its own window
    — which is exactly how the page ends up hidden and unreadable. So the app's
    other windows are tried first, and the chat window last.
    """
    try:
        from tg_launcher.desktop.windows import WindowInfo, sibling_windows

        others = sibling_windows(ctx.hwnd)
    except Exception as exc:  # diagnostics must never break a run
        log.debug("could not list the app's other windows: %s", exc)
        others = []
    # The chat window is the last resort: it is the one the page is *not* in when
    # the app gave the page a window of its own.
    return [*others, WindowInfo(ctx.hwnd, "", 0, 0)]


def _scroll_to_rewards(ctx: Context, timeout: float) -> tuple[Sight | None, int, int]:
    """Scroll the page until its first card is on screen.

    Returns the sight, the number of scrolls it took and the most cards seen at
    once, so a failure can say what the page actually looked like.
    """
    sight = _look(ctx)
    if sight is None:
        return None, 0, 0

    point = _wheel_point(sight)
    # Back to the top: the list's first card is only "the first" from up there.
    # Wheel until the page stops moving — a page still rendering and a page at
    # its top look the same, and both mean "nothing more to gain here".
    for _ in range(REWIND_CHUNKS):
        scroll_at_client(ctx, point[0], point[1], REWIND_NOTCHES)
        time.sleep(SCROLL_SETTLE)
        moved = _look(ctx)
        if moved is None or not _changed(sight, moved):
            break
        sight = moved
        point = _wheel_point(moved)

    deadline = time.monotonic() + timeout
    scrolls = 0
    most_seen = 0
    while True:
        sight = _look(ctx)
        if sight is not None:
            most_seen = max(most_seen, len(sight.cards))
            if sight.settled:
                log.debug(
                    "the reward list is in view after %d scrolls (%d cards)",
                    scrolls,
                    len(sight.cards),
                )
                return sight, scrolls, most_seen
        if time.monotonic() >= deadline:
            return None, scrolls, most_seen
        scroll_at_client(ctx, point[0], point[1], -SCROLL_NOTCHES)
        scrolls += 1
        time.sleep(SCROLL_SETTLE)


@dataclass(frozen=True)
class Hunt:
    """The page, once found: which window it is in, and what the search cost."""

    page: Context | None
    sight: Sight | None
    scrolls: int = 0
    most_seen: int = 0
    windows: int = 0

    @property
    def found(self) -> bool:
        return self.page is not None and self.sight is not None


def _await_page_window(ctx: Context, seconds: float) -> None:
    """Give a page window that is still opening a moment to appear.

    The chat is opened first and the page follows it, so for a moment the app has
    only the chat window — and hunting a chat for reward cards is 20 seconds of
    nothing. A short wait is cheaper than that.
    """
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            from tg_launcher.desktop.windows import sibling_windows

            if sibling_windows(ctx.hwnd):
                return
        except Exception as exc:  # diagnostics must never break a run
            log.debug("could not list the app's other windows: %s", exc)
            return
        time.sleep(0.1)


def _find_page(ctx: Context, timeout: float) -> Hunt:
    """Look for the page in the app's windows, spending the budget across them."""
    if not _page_windows(ctx)[:-1]:  # nothing but the chat window yet
        _await_page_window(ctx, min(PAGE_WINDOW_WAIT, timeout / 4))

    deadline = time.monotonic() + timeout
    tried: list[int] = []
    scrolls = 0
    most_seen = 0
    while time.monotonic() < deadline:
        candidates = [info for info in _page_windows(ctx) if info.hwnd not in tried]
        if not candidates:
            break
        info = candidates[0]
        hwnd = info.hwnd
        tried.append(hwnd)
        page = ctx if hwnd == ctx.hwnd else replace(ctx, hwnd=hwnd)
        if hwnd != ctx.hwnd:
            # Raise it first: a window behind another cannot be grabbed.
            from tg_launcher.desktop.windows import focus_window

            focus_window(hwnd)
            log.debug('looking for the page in "%s" (%dx%d)', info.title, info.width, info.height)
        remaining = deadline - time.monotonic()
        # Half of what is left, so a window that appears later still gets a look.
        budget = remaining if len(candidates) == 1 else remaining / 2
        sight, attempts, seen = _scroll_to_rewards(page, budget)
        scrolls += attempts
        most_seen = max(most_seen, seen)
        if sight is not None:
            return Hunt(page, sight, scrolls, most_seen, len(tried))
    return Hunt(None, None, scrolls, most_seen, len(tried))


def _unreachable(hunt: Hunt, timeout: float) -> str:
    waited = f"scrolled {hunt.scrolls} times in {timeout:g}s"
    where = f" in {hunt.windows} windows" if hunt.windows > 1 else ""
    if hunt.most_seen:
        return (
            f"the page never brought its first reward into view{where} "
            f"({waited}; saw {hunt.most_seen} cards, never the first one whole)"
        )
    return (
        f"the page never showed a list of rewards{where} ({waited}; nothing card-shaped on screen)"
    )


def claim_rewards_step(*, timeout: float | None = None) -> Step:
    """One reward per run: the first card that still offers a button.

    The daily reward is the page's first card, so it is the one pressed on a
    normal day. When it has already been taken the step says so and takes the next
    card that still offers something, because a run that ends at "already done"
    would stop one card short of what the page clearly still has.
    """

    def run(ctx: Context) -> StepResult:
        settings = get_settings()
        budget = settings.reward_timeout if timeout is None else timeout
        hunt = _find_page(ctx, budget)
        page = hunt.page or ctx
        sight = hunt.sight
        if sight is None:
            return StepResult(False, _unreachable(hunt, budget))

        cards = sight.cards
        index = next((number for number, card in enumerate(cards) if card.action is not None), None)
        if index is None:
            ctx.record("rewards", "none claimable")
            return StepResult(
                True,
                f"{len(cards)} cards on screen and none of them offers a button",
                sentence="Every reward was already claimed",
            )

        action = cards[index].action
        if action is None:  # the search above only lands on a card that has one
            return StepResult(False, f"card {index + 1} stopped offering a button while being read")
        where = (
            f"the {action.width}x{action.height} button on card {index + 1} "
            f"at client ({action.cx}, {action.cy})"
        )
        daily = index == 0
        if not daily:
            log.info("the daily reward was already claimed")

        if ctx.dry_run:
            would = (
                "Dry run: would claim the daily reward"
                if daily
                else "Dry run: would claim another reward"
            )
            return StepResult(True, f"dry-run: would click {where}", sentence=would)

        click_at_client(page, action.cx, action.cy)
        ctx.record("rewards", where)
        log.debug("clicked %s", where)
        time.sleep(VERIFY_DELAY)

        claimed = "Claimed the daily reward" if daily else "Claimed another reward"
        pressed = (
            "Clicked the daily reward's button" if daily else "Clicked another reward's button"
        )
        after = _look(page)
        if after is None:
            return StepResult(
                True,
                f"clicked {where}; could not look again to confirm it took",
                sentence=pressed,
            )
        if not after.cards:
            return StepResult(
                True,
                f"clicked {where}; the card list left the screen, so it could not be confirmed",
                sentence=pressed,
            )
        still = next((row for row in after.cards if row.top <= action.cy <= row.bottom), None)
        if still is not None and still.action is not None:
            return StepResult(
                False,
                f"clicked {where}, but that card still offers a "
                f"{still.action.width}x{still.action.height} button",
            )
        return StepResult(
            True,
            f"clicked {where}; the card no longer offers a button",
            sentence=claimed,
        )

    # Optional on purpose: reaching the chat is the rest of the run's work, and a
    # page that is slow or laid out differently should report itself as skipped
    # rather than undo a run that opened the bot.
    return Step("claim_rewards", run, required=False)


__all__ = ["Hunt", "Sight", "claim_rewards_step", "is_rewards_chat"]
