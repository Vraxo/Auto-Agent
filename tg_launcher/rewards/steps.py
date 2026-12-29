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

import itertools
import logging
import time
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np

from tg_launcher.core.config import get_settings
from tg_launcher.core.runner import Context, Step, StepResult
from tg_launcher.desktop.interaction import click_at_client, scroll_at_client
from tg_launcher.desktop.stream import FrameStream, moved
from tg_launcher.rewards import tree
from tg_launcher.rewards.page import CardRow, find_cards

if TYPE_CHECKING:  # pragma: no cover - typing only
    # Windows-only at runtime, so it is imported where it is used.
    from tg_launcher.desktop.windows import WindowInfo

log = logging.getLogger(__name__)

#: Wheel notches per look while hunting for the card list — a quarter of one, and
#: the reason the hunt cannot skip a card. A browser scales its scrolling by the
#: wheel delta it is handed, so a quarter notch moves the page about a quarter of
#: a notch's worth of pixels: far less than a card. A card can then enter the
#: frame between two looks but cannot cross it unseen, which is what makes "the
#: first card I can see" the page's first card. Whole notches, two at a time, are
#: enough to carry one card out of frame and land the next card in its place.
SCROLL_NOTCHES = 0.25
#: What the step falls back to when the page ignores a fraction of a notch: doing
#: nothing at all is worse than a bigger step.
MAX_SCROLL_NOTCHES = 2.0
#: Notches per nudge while returning to the top of the page.
REWIND_NOTCHES = 8
#: How many nudges to spend finding the top before giving up on it.
REWIND_CHUNKS = 8
#: Seconds between looks while waiting for a scroll to stop.
SETTLE_STEP = 0.06
#: How long a scroll gets to stop moving before it is read as finished.
SETTLE_LIMIT = 0.9
#: Pixels a card may wander and still be read as the same card in the same place.
CARD_TOLERANCE = 6
#: Seconds to wait after a click before looking again.
VERIFY_DELAY = 0.6
#: How many times a click that looks ignored is read again before it is called dead.
VERIFY_TRIES = 3
#: How long a page that shows cards but nothing to press gets to finish rendering
#: before the step believes it. A web view draws its skeleton first and fills it
#: in after, so "no button" on a fresh page means "not yet", not "already claimed".
CLAIM_WAIT = 3.0
#: ... and the most a page that is *still drawing* gets: quiet for ``CLAIM_WAIT``
#: stops the watching, but a page whose frames keep changing is still loading and
#: keeps its place until the step's own budget runs out (or this cap does).
CLAIM_WAIT_CAP = 8.0
#: Seconds between looks while the page is given that time.
WATCH_STEP = 0.2
#: The biggest wheel turn the list is walked with once it is in view. Bigger than
#: a hunt's step on purpose: the walk reads every look, and aims each one at half
#: a row, so it can cross a long list without a row passing between two looks.
MAX_WALK_NOTCHES = 4.0
#: Looks that change nothing, at the biggest step, before the list is called ended.
BOTTOM_LOOKS = 3
#: Seconds to let a page window that is still opening appear before giving up on it.
PAGE_WINDOW_WAIT = 2.0
#: Where on the page the wheel is turned, as a share of the client area: over the
#: content and clear of the tab bar pinned to the bottom.
WHEEL_AT = (0.5, 0.4)


@dataclass(frozen=True)
class Sight:
    """One look at the page: what it shows, and a copy of what it saw."""

    cards: list[CardRow]
    frame: np.ndarray

    @property
    def width(self) -> int:
        return int(self.frame.shape[1])

    @property
    def height(self) -> int:
        return int(self.frame.shape[0])

    @property
    def settled(self) -> bool:
        """True when the first card's lower half is fully on screen.

        Only the bottom edge is interesting: the hunt approaches from above in
        steps smaller than a card, so a card can enter the frame but never leave
        it between two looks — the first card in a frame is the page's first card.
        What is left to wait for is room below it, because a card cut off at the
        bottom hides the button this step is about to press.
        """
        if not self.cards:
            return False
        return self.cards[0].bottom < self.height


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
    return Sight(cards=find_cards(frame), frame=frame)


def _settle(
    page: Context,
    previous: Sight | None,
    stream: FrameStream | None = None,
    since: float | None = None,
) -> Sight | None:
    """Keep looking until the page stops moving, so its travel is not a jump.

    With a stream the page is already being watched: "it stopped" is the newest
    frame that agrees with the one before it, which costs one analysis instead of
    a sleep and a guess at how long an animation takes. Without one it falls back
    to grabbing until two looks match.
    """
    if stream is not None:
        if previous is None:
            newest = stream.latest()
            seen = newest.image if newest is not None else None
        else:
            still = stream.wait_until_still(previous.frame, since=since, limit=SETTLE_LIMIT)
            seen = still.image if still is not None else None
        if seen is not None:
            return Sight(cards=find_cards(seen), frame=seen)

    sight = _look(page)
    deadline = time.monotonic() + SETTLE_LIMIT
    while (
        sight is not None
        and previous is not None
        and moved(previous.frame, sight.frame)
        and time.monotonic() < deadline
    ):
        time.sleep(SETTLE_STEP)
        previous, sight = sight, _look(page)
    return sight or previous


def _same_card(before: CardRow, after: CardRow) -> bool:
    """Whether two rows describe the one card in the one place.

    Compared by where the card sits rather than by a pixel-perfect picture: a
    card that has not moved keeps its band, while the card that slides up into a
    claimed card's slot arrives at a different place and is a different card.
    """
    return (
        abs(before.top - after.top) <= CARD_TOLERANCE
        and abs(before.bottom - after.bottom) <= CARD_TOLERANCE
    )


def _pressed_card_after(cards: list[CardRow], pressed: CardRow, after: Sight) -> str:
    """Read what became of the card that was just pressed.

    The list reflows under a click: a claimed card stops drawing its button, the
    cards below it slide up, and a card can land exactly where the pressed one
    stood. So asking "is there a button where I clicked?" answers the wrong
    question — it finds whichever card moved there. This looks for the pressed
    card itself, and only reports ``same`` when that card is still in its place
    with its own button untouched, which is the one case that means the press did
    nothing. ``gone`` is proof; ``changed`` and ``moved`` are honest ways of
    saying the page came back different but the click could not be pinned down.
    """
    match = next((row for row in after.cards if _same_card(pressed, row)), None)
    if match is not None:
        if match.action is None:
            return "gone"
        same_button = (
            pressed.action is not None
            and abs(match.action.width - pressed.action.width) <= CARD_TOLERANCE
            and abs(match.action.height - pressed.action.height) <= CARD_TOLERANCE
        )
        return "same" if same_button else "changed"
    offers_before = sum(1 for row in cards if row.action is not None)
    offers_after = sum(1 for row in after.cards if row.action is not None)
    if offers_after < offers_before:
        return "gone"
    return "moved"


def _window_title(hwnd: int) -> str:
    """The window's title, for a log line; empty when it cannot be asked."""
    try:
        import win32gui

        return str(win32gui.GetWindowText(hwnd) or "")
    except Exception as exc:  # a title is a nicety, never a reason to fail
        log.debug("could not read the window's title: %s", exc)
        return ""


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


def _scroll_to_rewards(
    ctx: Context, timeout: float, stream: FrameStream | None = None
) -> tuple[Sight | None, int, int]:
    """Scroll the page until its first card is on screen.

    Returns the sight, the number of scrolls it took and the most cards seen at
    once, so a failure can say what the page actually looked like.
    """
    sight = _settle(ctx, None, stream)
    if sight is None:
        return None, 0, 0

    point = _wheel_point(sight)
    # Back to the top: the list's first card is only "the first" from up there.
    # Wheel until the page stops moving — a page still rendering and a page at its
    # top look the same, and both mean "nothing more to gain here".
    for _ in range(REWIND_CHUNKS):
        scroll_at_client(ctx, point[0], point[1], REWIND_NOTCHES)
        after = _settle(ctx, sight, stream, since=time.monotonic())
        if after is None or not moved(sight.frame, after.frame):
            sight = after or sight
            break
        sight = after
        point = _wheel_point(after)

    # Then down a fraction of a notch at a time, waiting for the page to stop
    # between looks: a quarter notch moves a fraction of a card, so the first look
    # that shows any card still shows the *first* card. Whole notches, two at a
    # time, can carry a card right past the frame between two looks — and then the
    # top of the list looks exactly like a list whose first card is simply gone.
    deadline = time.monotonic() + timeout
    scrolls = 0
    most_seen = 0
    step = SCROLL_NOTCHES
    while True:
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
        scroll_at_client(ctx, point[0], point[1], -step)
        scrolls += 1
        after = _settle(ctx, sight, stream, since=time.monotonic())
        if sight is not None and after is not None and not moved(sight.frame, after.frame):
            # The wheel turned and the page did not: some web views round a
            # fraction of a notch away instead of scrolling by it. Ask for more —
            # a bigger step is a risk, a page that never moves is a certainty.
            step = min(step * 2, MAX_SCROLL_NOTCHES)
            log.debug("the page did not move; turning the wheel %g notches at a time", step)
        sight = after or sight


def _list_pitch(cards: list[CardRow]) -> int:
    """How far apart the list's rows sit, from the rows on screen."""
    gaps = itertools.pairwise(cards)
    steps = [later.top - earlier.top for earlier, later in gaps if later.top > earlier.top]
    if steps:
        return min(steps)
    return cards[0].bottom - cards[0].top if cards else 0


def _read_list_to_the_end(page: Context, sight: Sight, budget: float) -> tuple[Sight, int, bool]:
    """Walk the list to its end, looking for a card that still offers a button.

    "The cards on screen offer nothing" is only an answer once there is nothing
    below them. On a normal day the daily reward is the first card and the question
    does not arise, but a list that opens part-way down — or a page whose first rows
    were claimed hours ago — keeps the claimable card below the fold.

    Each look is aimed at half a row: the wheel's own scale is measured from the
    rows' travel, so a long list is crossed in a handful of looks while no row can
    pass between two of them. Returns the last look, the scrolls it spent, and
    whether the end of the list was reached (the page stopped moving even when the
    wheel was turned by a screenful).
    """
    deadline = time.monotonic() + budget
    scrolls = 0
    step = SCROLL_NOTCHES
    quiet = 0
    current = sight
    pitch = _list_pitch(current.cards)
    while time.monotonic() < deadline:
        if any(card.action is not None for card in current.cards):
            return current, scrolls, True
        if not current.cards:
            return current, scrolls, False
        point = _wheel_point(current)
        anchor = current.cards[0]
        scroll_at_client(page, point[0], point[1], -step)
        scrolls += 1
        after = _settle(page, current, since=time.monotonic())
        if after is None or not after.cards:
            return current, scrolls, False
        if not moved(current.frame, after.frame):
            # The wheel turned and the page did not: ask for more before believing
            # that this is the end of the list.
            quiet += 1
            if step < MAX_WALK_NOTCHES:
                step = min(step * 2, MAX_WALK_NOTCHES)
            elif quiet >= BOTTOM_LOOKS:
                log.debug("the page stopped moving: that is the end of the list")
                return current, scrolls, True
            continue
        quiet = 0
        # Aim the next look at half a row, measured from how far the list travelled:
        # card tops repeat every pitch, so the difference taken modulo the pitch is
        # the travel even when a card slid off the top between two looks. The
        # wheel's scale is the page's to decide, not ours to assume.
        shift = (anchor.top - after.cards[0].top) % pitch if pitch else 0
        if pitch and shift > 0:
            step = min(MAX_WALK_NOTCHES, max(SCROLL_NOTCHES, step * (pitch / 2) / shift))
        current = after
    return current, scrolls, False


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
        # Watch the page while it is scrolled: "it stopped moving" is then a fact
        # about two frames instead of a sleep that hopes the animation is over.
        with FrameStream(hwnd) as stream:
            sight, attempts, seen = _scroll_to_rewards(page, budget, stream)
        scrolls += attempts
        most_seen = max(most_seen, seen)
        if sight is not None:
            return Hunt(page, sight, scrolls, most_seen, len(tried))
    return Hunt(None, None, scrolls, most_seen, len(tried))


def _sentences(daily: bool) -> tuple[str, str]:
    """What to call a claim that was proven, and a press that was only seen."""
    if daily:
        return "Claimed the daily reward", "Clicked the daily reward's button"
    return "Claimed another reward", "Clicked another reward's button"


@dataclass(frozen=True)
class Described:
    """A page that said what it holds: the window, and the rows it published."""

    page: Context
    cards: list[tree.TreeCard]


def _described(ctx: Context, timeout: float) -> Described | None:
    """Ask each window's accessibility tree for the reward list before scrolling.

    A page that describes itself needs no scrolling and no shape reading: the rows
    and the thing to press in each are already named. Windows apps hand this over
    for free, which is why it is tried before the pixels — and why a page that
    stays silent costs one cheap walk and nothing else.
    """
    if not _page_windows(ctx)[:-1]:  # nothing but the chat window yet
        _await_page_window(ctx, min(PAGE_WINDOW_WAIT, timeout / 4))
    for info in _page_windows(ctx):
        hwnd = info.hwnd
        page = ctx if hwnd == ctx.hwnd else replace(ctx, hwnd=hwnd)
        try:
            if hwnd != ctx.hwnd:
                from tg_launcher.desktop.windows import focus_window

                focus_window(hwnd)
            cards = tree.read_cards(hwnd)
        except Exception as exc:  # a tree that cannot be read is not a failure
            log.debug("could not read the accessibility tree of window %s: %s", hwnd, exc)
            continue
        if cards:
            log.debug(
                'the page described %d reward rows in "%s"', len(cards), info.title or "its window"
            )
            return Described(page, cards)
    return None


def _wait_for_offer(page: Context, sight: Sight, budget: float) -> Sight:
    """Keep watching a page whose cards offer nothing, until one of them does.

    The first version of this step answered "every reward was already claimed"
    from a single look at a page that had drawn its list and not its buttons — the
    answer came 3.5 s into a run, before the content had arrived. So a page gets
    time to produce something to press, and the clock is the page's own: it runs
    while the page is quiet, and is pushed back every time a frame shows it still
    drawing. The answer is only given once the page has been still for
    ``CLAIM_WAIT``, and the sight returned is the one that is acted on.
    """
    cap = min(CLAIM_WAIT_CAP, max(0.0, budget))
    overall = time.monotonic() + cap
    quiet_until = min(overall, time.monotonic() + min(CLAIM_WAIT, cap))
    latest = previous = sight
    while time.monotonic() < min(overall, quiet_until):
        if any(card.action is not None for card in latest.cards):
            return latest
        time.sleep(WATCH_STEP)
        again = _look(page)
        if again is None or not again.cards:
            continue
        if moved(previous.frame, again.frame):
            quiet_until = min(overall, time.monotonic() + CLAIM_WAIT)
            log.debug("the page is still drawing; giving it longer")
        previous = latest = again
        if any(card.action is not None for card in again.cards):
            log.debug("the page offered something after waiting for it")
            break
    return latest


def _same_described_row(pressed: tree.TreeCard, again: list[tree.TreeCard]) -> tree.TreeCard | None:
    """Find the pressed row in a re-read list, by the name the page gave it.

    A row that slides up is still the same card — the page's own label says so,
    where a pixel band would only say "something is at that height". When the page
    names nothing, the band is all there is, and it is used.
    """
    if pressed.name:
        named = [row for row in again if row.name and row.name == pressed.name]
        if named:
            return named[0]
    return next(
        (
            row
            for row in again
            if abs(row.top - pressed.top) <= CARD_TOLERANCE
            and abs(row.bottom - pressed.bottom) <= CARD_TOLERANCE
        ),
        None,
    )


def _claim_described(ctx: Context, found: Described) -> StepResult | None:
    """Press the first row that offers something, and check it against the page.

    The check is the same idea as the pixel one, with better evidence: the page
    says which row lost its button, so a reflowed list cannot be mistaken for a
    failed press, and a press that changed nothing is reported as one.

    ``None`` means the page's rows offer no button — and that is a question, not an
    answer. A tree publishes the rows the page has *drawn*, so a row below the fold
    has no button in it yet, and not every button is a control the tree can see. The
    caller reads the pixels instead, which means scrolling the page and looking at
    it, and only then is "nothing left to claim" said.
    """
    cards = found.cards
    index = next((number for number, card in enumerate(cards) if card.action is not None), None)
    if index is None:
        log.debug("the page described %d rewards and none of them offered a button", len(cards))
        return None
    action = cards[index].action
    if action is None:  # the search above only lands on a row that has one
        return StepResult(False, f"card {index + 1} stopped offering a button while being read")

    where = (
        f"the {action.width}x{action.height} button on card {index + 1} "
        f"at client ({action.cx}, {action.cy})"
    )
    daily = index == 0
    if not daily:
        log.info("the daily reward was already claimed")
    claimed, pressed = _sentences(daily)

    if ctx.dry_run:
        would = (
            "Dry run: would claim the daily reward"
            if daily
            else "Dry run: would claim another reward"
        )
        return StepResult(True, f"dry-run: would click {where}", sentence=would)

    click_at_client(found.page, action.cx, action.cy)
    ctx.record("rewards", where)
    log.debug("clicked %s", where)

    verdict = "same"
    for _attempt in range(VERIFY_TRIES):
        time.sleep(VERIFY_DELAY)
        try:
            again = tree.read_cards(found.page.hwnd)
        except Exception as exc:  # a tree that stops answering cannot confirm anything
            log.debug("could not re-read the accessibility tree: %s", exc)
            again = []
        if not again:
            verdict = "moved"
            break
        row = _same_described_row(cards[index], again)
        if row is None:
            verdict = "moved"
            break
        if row.action is None:
            verdict = "gone"
            break
        log.debug("card %d still offers its button; reading it again", index + 1)

    if verdict == "gone":
        return StepResult(
            True,
            f"clicked {where}; the page no longer offers a button on that card",
            sentence=claimed,
        )
    if verdict == "same":
        row = _same_described_row(cards[index], tree.read_cards(found.page.hwnd))
        offered = f"{row.action.width}x{row.action.height} " if row and row.action else ""
        return StepResult(False, f"clicked {where}, but that card still offers a {offered}button")
    return StepResult(
        True,
        f"clicked {where}; the page's list changed afterwards, so the click could not be confirmed",
        sentence=pressed,
    )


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
        began = time.monotonic()

        # An app that says what it holds is read, not interpreted: no scrolling, no
        # shapes, no guessing which row is the daily reward. Silence here is not a
        # failure — it only means the page has to be read from its pixels.
        described_rows = 0
        described = _described(ctx, budget)
        if described is not None:
            handled = _claim_described(ctx, described)
            if handled is not None:
                return handled
            # The tree is a way to find a button, never a way to prove there is
            # none: it publishes the rows the page has drawn (a row below the fold
            # has no button in it yet) and only the kinds of control it knows. So
            # the page is read from its pixels, which means scrolling it into view
            # and looking at it — the whole list, not the first frame of it.
            described_rows = len(described.cards)
            log.debug(
                "the page described %d rewards and none of them offered a button; "
                "reading its pixels instead",
                described_rows,
            )

        hunt = _find_page(ctx, budget)
        page = hunt.page or ctx
        sight = hunt.sight
        if sight is None:
            return StepResult(False, _unreachable(hunt, budget))

        # A page that has drawn its cards but not their buttons is loading, not
        # finished: give it the moment it needs before believing the answer.
        started = time.monotonic()
        if not any(card.action is not None for card in sight.cards):
            sight = _wait_for_offer(page, sight, budget)

        cards = sight.cards
        index = next((number for number, card in enumerate(cards) if card.action is not None), None)
        scrolls, ended = 0, False
        if index is None and cards:
            # Nothing on screen offers a button — which is only an answer once the
            # list has been read to its end: the claimable card can sit below the
            # ones on screen, and a run that never scrolled cannot say otherwise.
            sight, scrolls, ended = _read_list_to_the_end(
                page, sight, max(0.0, budget - (time.monotonic() - began))
            )
            cards = sight.cards
            index = next(
                (number for number, card in enumerate(cards) if card.action is not None), None
            )
        if index is None:
            ctx.record("rewards", "none claimable")
            watched = time.monotonic() - started
            if not cards:
                evidence = "nothing card-shaped was on screen"
            elif ended and scrolls:
                evidence = f"the list was read to its end after {scrolls} scrolls"
            elif scrolls:
                evidence = f"the list was still going after {scrolls} scrolls"
            else:
                evidence = "the list was already in view"
            detail = (
                f"{len(cards)} cards on screen and none of them offered a button "
                f"in the {watched:.1f}s it was watched; {evidence}"
            )
            if described_rows:
                detail += f"; the {described_rows} rows the page described offered none either"
            # In the normal log too: an answer this one is worth nothing without
            # the evidence it was reached from.
            title = _window_title(page.hwnd)
            log.info(
                "%d cards%s, none of them offering a button%s; %s",
                len(cards),
                f' in "{title}"' if title else "",
                f" ({described_rows} rows the page described offered none either)"
                if described_rows
                else "",
                evidence,
            )
            return StepResult(True, detail, sentence="Every reward was already claimed")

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
        claimed, pressed = _sentences(daily)

        # Read the page a few times, and only call the press dead when the same
        # card keeps offering the same button every time: a card that is still
        # redrawing looks exactly like one that ignored the click, and this step
        # has already called a working click a failure once.
        verdict = "same"
        seen: Sight | None = sight
        after: Sight | None = sight
        for attempt in range(VERIFY_TRIES):
            time.sleep(VERIFY_DELAY)
            after = _settle(page, seen)
            if after is None or not after.cards:
                break
            verdict = _pressed_card_after(cards, cards[index], after)
            if verdict != "same":
                break
            seen = after
            if attempt + 1 < VERIFY_TRIES:
                log.debug("card %d still offers its button; looking again", index + 1)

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
        if verdict == "same":
            still = next((row for row in after.cards if _same_card(cards[index], row)), None)
            offered = (
                f"{still.action.width}x{still.action.height} " if still and still.action else ""
            )
            return StepResult(
                False,
                f"clicked {where}, but that card still offers a {offered}button",
            )
        if verdict == "changed":
            return StepResult(
                True,
                f"clicked {where}; the card redrew afterwards, so the click could not be confirmed",
                sentence=pressed,
            )
        if verdict == "moved":
            return StepResult(
                True,
                f"clicked {where}; the list moved afterwards, so the click could not be confirmed",
                sentence=pressed,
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
