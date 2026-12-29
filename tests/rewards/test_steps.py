"""Tests for the rewards step: scroll to the list, press the button, check it took.

The fakes give a real window and a real wheel, and the "page" answers the scroll:
a frame source that stays blank until the page has been scrolled down, the way
the real page renders nothing until its content is reached.
"""

from __future__ import annotations

import importlib
import sys
import time

import fake_page
import fake_uiautomation
import fake_win32
import numpy as np
import pytest

from tg_launcher.core.config import configure
from tg_launcher.core.runner import Context
from tg_launcher.rewards import steps as reward_steps

#: Client origin of the fake window, so clicks prove the client→screen hop.
ORIGIN = (100, 50)

#: The arrows, and what one press of one moves the fake page by.
ARROW_UP = 0x26
ARROW_DOWN = 0x28
ARROW_PIXELS = 40


@pytest.fixture
def desktop(monkeypatch):
    fake_win32.uninstall()
    state = fake_win32.install()
    for name in fake_win32.DEPENDENT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield state
    fake_win32.uninstall()


def _show(monkeypatch, frames) -> None:
    """Point the step at a frame source: a list of frames, or a callable."""
    from tg_launcher.desktop import capture

    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames())


def _show_per_window(monkeypatch, frames) -> None:
    """One frame source per window handle, so a second window can be told apart."""
    from tg_launcher.desktop import capture

    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames(hwnd))


def _page_that_answers_scrolling(state, *, claimable=(3,), cards=4):
    """A page that shows its cards once scrolled to, and drops them once pressed.

    Both are what the real page does: nothing renders until its content is
    reached, and a card that has been claimed stops drawing its button.
    """

    def look():
        if any(steps < 0 for steps in state.wheels):
            left = () if state.clicks else claimable
            return fake_page.page_frame(cards=cards, claimable=left)
        return fake_page.loading_frame()

    return look


#: Pixels the travelling page moves per whole wheel notch: more than half a card,
#: so a look taken two notches on has carried the page's first card out of frame.
#: It is the shape of the real bug — the run scrolled a little too far, card 2
#: landed where card 1 had been, and the step pressed the card that had moved
#: into the spot instead of the one that had been pushed out of it.
PIXELS_PER_NOTCH = 60


def _page_that_travels(
    state, *, claimable=(0,), cards=4, pixels=PIXELS_PER_NOTCH, whole_notches_only=False
):
    """A page that scrolls like a web view: nothing rendered until the wheel moves.

    The travel is kept in pixels and clamped at the top of the page, so wheeling
    up past the start leaves the page where it is — the way a real list behaves.
    Each look adds whatever the wheel has turned since the last one, which is what
    makes a look taken two notches on land two notches down.

    ``whole_notches_only`` models the web views that round a fraction of a notch
    away instead of scrolling by it. They still answer the arrow keys, which is
    what the step falls back to — one arrow is a smaller step than a notch, so the
    page stays scrollable without the step having to grow.
    """
    travel = {"pixels": 0.0, "seen": 0, "keys": 0}

    def look():
        fresh = state.wheels[travel["seen"] :]
        travel["seen"] = len(state.wheels)
        if whole_notches_only:
            fresh = [notch for notch in fresh if abs(notch) >= 1]
        pressed = state.keys[travel["keys"] :]
        travel["keys"] = len(state.keys)
        downs = sum(1 for vk, flags in pressed if vk == ARROW_DOWN and not flags)
        ups = sum(1 for vk, flags in pressed if vk == ARROW_UP and not flags)
        keys = (downs - ups) * ARROW_PIXELS
        travel["pixels"] = max(0.0, travel["pixels"] - sum(fresh) * pixels + keys)
        offset = round(travel["pixels"])
        if not offset:
            return fake_page.loading_frame()
        left = () if state.clicks else claimable
        return fake_page.page_frame(cards=cards, claimable=left, offset=offset)

    return look


@pytest.fixture
def fake_tree():
    """Install the fake ``uiautomation`` module, so a window can describe itself."""
    automation = fake_uiautomation.install()
    yield automation
    fake_uiautomation.uninstall()


def _described_page(*, rows=3, daily_button=True, name="Bot, Baraye Azadi App"):
    """A page window that publishes its reward list, the way a real app can.

    Each row is a list item with a title, a subdued line and — while it still has
    something to claim — a "Claim" button. Screen coordinates, as UI Automation
    reports them; the fake window sits at (100, 50).
    """

    def build(with_button: bool) -> fake_uiautomation.FakeControl:
        cards = []
        for index in range(rows):
            top = 60 + index * 130
            children = [
                fake_uiautomation.control(
                    f"Reward {index + 1}",
                    kind="TextControl",
                    bounds=fake_uiautomation.rect(120, top + 6, 200, 30),
                ),
                fake_uiautomation.control(
                    "Claim" if index else "Daily",
                    kind="TextControl",
                    bounds=fake_uiautomation.rect(120, top + 40, 120, 24),
                ),
            ]
            if index == 0 and with_button and daily_button:
                children.append(
                    fake_uiautomation.control(
                        "Claim",
                        kind="ButtonControl",
                        bounds=fake_uiautomation.rect(126, top + 76, 96, 40),
                    )
                )
            cards.append(
                fake_uiautomation.control(
                    f"Reward {index + 1}",
                    kind="ListItemControl",
                    bounds=fake_uiautomation.rect(116, top, 444, 124),
                    children=children,
                )
            )
        return fake_uiautomation.window(
            children=[
                fake_uiautomation.control(
                    "Rewards",
                    kind="ListControl",
                    bounds=fake_uiautomation.rect(116, 56, 444, 520),
                    children=cards,
                )
            ],
            name=name,
        )

    return build


def _settle(monkeypatch) -> None:
    """Drop the waits: the fakes answer instantly, so sleeping proves nothing."""
    monkeypatch.setattr(reward_steps, "SETTLE_STEP", 0.0)
    monkeypatch.setattr(reward_steps, "VERIFY_DELAY", 0.0)
    # The page still gets a real (if short) moment to finish rendering: that wait
    # is the subject of its own tests.
    monkeypatch.setattr(reward_steps, "CLAIM_WAIT", 0.2)
    monkeypatch.setattr(reward_steps, "WATCH_STEP", 0.02)
    configure(reward_timeout=1.0)


def run(dry_run: bool = False):
    return reward_steps.claim_rewards_step().fn(Context(hwnd=4242, dry_run=dry_run))


def test_it_scrolls_then_claims_the_daily_reward(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert "the 75x40 button on card 1" in result.detail
    assert state.wheels[0] > 0  # it starts by going back to the top
    assert any(notches < 0 for notches in state.wheels)


def test_a_page_that_travels_a_card_is_not_scrolled_past_its_first(desktop, monkeypatch) -> None:
    """The wheel moves the page; the page's first card must never be left behind.

    The fake moves the list ``PIXELS_PER_NOTCH`` per notch, so two notches for one
    look puts card 2 exactly where card 1 stood and the frame then looks like a
    list that simply starts at card 2. The step must still press card 1 — the one
    whose button is the page's first, drawn 75 wide.
    """
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_travels(state))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert "the 75x40 button on card 1" in result.detail
    # And the reason it cannot happen: every downward step asks the wheel for less
    # than a whole notch, so the page moves less than a card between two looks.
    steps = [notch for notch in state.wheels if notch < 0]
    assert steps and all(-1 < notch < 0 for notch in steps)


def test_a_page_that_ignores_a_fraction_of_a_notch_is_still_scrolled(desktop, monkeypatch) -> None:
    """Some web views round a small wheel delta away; the arrow keys still move them.

    This page only answers whole notches, and a whole notch is about a card's height —
    asking for one is what a live run did, and it pressed the *second* card. So the
    ladder stays small and changes channel instead: the keys are a smaller step, and
    the card it presses proves the first one was never left behind.
    """
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_travels(state, pixels=20, whole_notches_only=True))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    # The page's first card draws a 75-wide button; the one below it draws 86.
    assert "the 75x40 button on card 1 of 4" in result.detail
    assert any(vk == ARROW_DOWN for vk, _flags in state.keys), "it never tried the keyboard"


def test_the_frame_it_decided_on_is_kept_when_debug_is_on(desktop, tmp_path) -> None:
    """``--debug`` leaves the picture the press was made from, not a description of it.

    That file is the only way to answer "the step pressed the second card" after the
    fact: it is the frame the rows were read from, with those rows outlined.
    """
    from tg_launcher.rewards.page import CardRow, RowPill

    configure(debug=True, debug_dir=tmp_path)
    sight = reward_steps.Sight(
        cards=[
            CardRow(
                cy=60,
                top=10,
                bottom=110,
                action=RowPill(cx=50, cy=60, width=75, height=40, fill=0.95),
            ),
            CardRow(cy=185, top=135, bottom=235, action=None),
        ],
        frame=np.zeros((300, 200, 3), dtype=np.uint8),
    )

    reward_steps._keep_the_frame(Context(hwnd=4242), sight)

    saved = list(tmp_path.glob("*claim_rewards*.png"))
    assert saved, "the frame the step read was not saved"


def test_no_frame_is_kept_without_debug(desktop, tmp_path) -> None:
    from tg_launcher.rewards.page import CardRow

    configure(debug=False, debug_dir=tmp_path)
    sight = reward_steps.Sight(
        cards=[CardRow(cy=60, top=10, bottom=110, action=None)],
        frame=np.zeros((300, 200, 3), dtype=np.uint8),
    )

    reward_steps._keep_the_frame(Context(hwnd=4242), sight)

    assert not list(tmp_path.glob("*.png"))


def test_a_page_that_describes_itself_is_claimed_without_scrolling(
    desktop, monkeypatch, fake_tree
) -> None:
    """An app that names its rows and their buttons needs no pixels and no scroll.

    The frame source here shows nothing at all: if the step were reading pixels it
    could not possibly claim anything.
    """
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, lambda: fake_page.loading_frame())
    page = _described_page()
    fake_tree.root = page(with_button=True)
    state.on_click = lambda _count: setattr(fake_tree, "root", page(with_button=False))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    # The button's own rectangle, as the page published it (screen → client).
    assert "the 96x40 button on card 1 at client (74, 106)" in result.detail
    assert "the page no longer offers a button on that card" in result.detail
    assert state.wheels == []  # nothing had to be scrolled
    assert len(state.clicks) == 1


def test_a_page_that_describes_a_button_that_does_not_take_is_a_failure(
    desktop, monkeypatch, fake_tree
) -> None:
    """The tree says the row kept its button, so the press did nothing."""
    _settle(monkeypatch)
    _show(monkeypatch, lambda: fake_page.loading_frame())
    fake_tree.root = _described_page()(with_button=True)

    result = run()

    assert not result.ok
    assert "still offers a 96x40 button" in result.detail


def test_a_tree_that_is_not_a_list_of_rewards_is_ignored(desktop, monkeypatch, fake_tree) -> None:
    """Two rows are not a reward list: the page is read from its pixels instead."""
    state = desktop
    _settle(monkeypatch)
    fake_tree.root = _described_page(rows=2)(with_button=True)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert state.wheels  # the pixels had to be scrolled to


def test_the_page_is_watched_while_it_is_scrolled(desktop, monkeypatch) -> None:
    """The hunt settles on frames, not on sleeps: a stream is what it looks through."""
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))
    made = []

    class Recorded(reward_steps.FrameStream):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            made.append(self)

    monkeypatch.setattr(reward_steps, "FrameStream", Recorded)

    result = run()

    assert result.ok, result.detail
    assert made, "the page was never watched"
    # Every frame it saw was a frame it asked for, and it kept more than one.
    assert made[0].grabs > 1


def test_the_click_lands_on_the_button(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    run()

    # The drawn button is 75x40 at the card's left, a few pixels inside it.
    x, y = state.clicks[0]
    card_top = fake_page.CARD_TOP
    assert fake_page.CARD_INSET + 8 <= x - ORIGIN[0] <= fake_page.CARD_INSET + 83
    assert card_top + 75 <= y - ORIGIN[1] <= card_top + 115


def test_a_claim_already_taken_is_said_rather_than_pressing_another_card(
    desktop, monkeypatch
) -> None:
    """Only the daily reward is pressed. A later card's button is not a claim.

    The real page's fourth card draws an invite button that opens a sheet and stays
    where it is, so pressing "the next card that offers something" ends the run with a
    click that could not be confirmed - which is what a live run did at 11:14.
    """
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(3,)))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "The daily reward was already claimed"
    assert "1 other card offers a button" in result.detail
    assert state.clicks == []


def test_a_page_that_draws_its_buttons_late_is_not_called_already_claimed(
    desktop, monkeypatch
) -> None:
    """The reported bug: the list renders before its buttons do, 3.5 s into a run.

    Cards on screen and nothing to press is a page that is *loading*, so the step
    waits for it instead of answering "every reward was already claimed".
    """
    state = desktop
    _settle(monkeypatch)
    monkeypatch.setattr(reward_steps, "CLAIM_WAIT", 1.5)
    started: dict[str, float] = {}

    def frames():
        if "at" not in started:
            started["at"] = time.monotonic()
        rendered = time.monotonic() - started["at"] > 0.25
        claimable = (0,) if rendered and not state.clicks else ()
        return fake_page.page_frame(claimable=claimable)

    _show(monkeypatch, frames)

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert len(state.clicks) == 1


def test_a_page_that_never_offers_anything_is_believed_only_after_watching(
    desktop, monkeypatch
) -> None:
    _settle(monkeypatch)
    _show(monkeypatch, lambda: fake_page.page_frame(claimable=()))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "The daily reward was already claimed"
    # The answer says how long the page was given, so a false one is visible.
    assert "watched" in result.detail
    assert desktop.wheels  # it did look at the page, and had to reach it first


def test_a_page_that_is_still_drawing_keeps_its_time(desktop, monkeypatch) -> None:
    """The clock belongs to the page: while frames still change, it is still loading.

    A page that only renders after a slow round trip must not be written off
    because a fixed three seconds went by while it was busy.
    """
    state = desktop
    _settle(monkeypatch)
    monkeypatch.setattr(reward_steps, "CLAIM_WAIT", 0.15)  # a very small patience
    monkeypatch.setattr(reward_steps, "WATCH_STEP", 0.02)
    started: dict[str, float] = {}
    steps = {"n": 0}

    def frames():
        if "at" not in started:
            started["at"] = time.monotonic()
        elapsed = time.monotonic() - started["at"]
        if elapsed < 0.6:
            # Still painting: each look is a little different.
            steps["n"] += 1
            return fake_page.page_frame(cards=4, claimable=(), width=420 + steps["n"] % 3)
        return fake_page.page_frame(claimable=() if state.clicks else (0,))

    _show(monkeypatch, frames)

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"


def test_a_page_that_describes_no_button_is_read_from_its_pixels(
    desktop, monkeypatch, fake_tree
) -> None:
    """The reported bug: the tree names the rows, none with a button, and the run stopped.

    A tree publishes the rows the page has *drawn*, so a row below the fold has no
    button in it yet, and not every button is a control the tree can see. "No button
    in the tree" is therefore a question, not an answer: the page is scrolled and
    read from its pixels, which is what finds the reward here.
    """
    state = desktop
    _settle(monkeypatch)
    fake_tree.root = _described_page()(with_button=False)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert "the 75x40 button on card 1" in result.detail  # a pixel press, not a tree one
    assert any(notches < 0 for notches in state.wheels)  # the page was scrolled down to
    assert len(state.clicks) == 1


def test_nothing_to_claim_is_only_said_after_scrolling_the_page(
    desktop, monkeypatch, fake_tree
) -> None:
    """A tree that offers nothing cannot end the run; the page itself has to be read."""
    state = desktop
    _settle(monkeypatch)
    fake_tree.root = _described_page()(with_button=False)
    _show(monkeypatch, lambda: fake_page.page_frame(claimable=()))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "The daily reward was already claimed"
    # Both readers had their say, and both were asked before the answer was given.
    assert "watched" in result.detail
    assert "the page described 3 rows" in result.detail
    assert state.wheels  # it looked, rather than deciding from the tree
    assert state.clicks == []


def tree_row(index: int, *, button: bool):
    """One reward row as the page would describe it, in client pixels."""
    from tg_launcher.core.detectors import RowPill
    from tg_launcher.rewards.tree import TreeCard

    top = 60 + index * 130
    action = RowPill(cx=74, cy=top + 96, width=96, height=40, fill=1.0) if button else None
    return TreeCard(
        name=f"Reward {index + 1}", top=top, bottom=top + 124, left=16, right=460, action=action
    )


def test_a_page_with_nothing_left_to_claim_says_so(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=()))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "The daily reward was already claimed"
    assert state.clicks == []


def test_a_dry_run_scrolls_but_never_clicks(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    result = run(dry_run=True)

    assert result.ok, result.detail
    assert result.sentence == "Dry run: would claim the daily reward"
    assert "dry-run: would click the 75x40 button on card 1" in result.detail
    assert state.clicks == []
    assert state.wheels  # it still had to look at the page to know that


def test_a_page_that_ignores_the_wheel_is_scrolled_with_the_keyboard(desktop, monkeypatch) -> None:
    """A web view can take the wheel for itself and still answer the arrow keys.

    This page does not move for the wheel at all, whatever point or step it is turned
    at — a handler calling ``preventDefault``, a chart, a canvas. The keyboard goes to
    the focused document instead, and one arrow press is small enough to keep the
    "first card I can see is the first card" promise.
    """
    state = desktop
    _settle(monkeypatch)
    travel = {"pixels": 0, "seen": 0}

    def look():
        fresh = state.keys[travel["seen"] :]
        travel["seen"] = len(state.keys)
        downs = sum(1 for vk, flags in fresh if vk == ARROW_DOWN and not flags)
        travel["pixels"] = max(0, travel["pixels"] + downs * ARROW_PIXELS)
        if not travel["pixels"]:
            return fake_page.loading_frame()
        left = () if state.clicks else (0,)
        return fake_page.page_frame(cards=4, claimable=left, offset=travel["pixels"])

    _show(monkeypatch, look)

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert state.wheels  # the wheel was not skipped — it was tried and left behind
    assert any(vk == ARROW_DOWN for vk, _flags in state.keys)


def test_a_wheel_point_that_swallows_the_wheel_is_left_behind(desktop, monkeypatch) -> None:
    """A chart or a canvas can take the wheel for itself, and the page is still there.

    The fake page only scrolls when the pointer is over its lower part, which is what
    a donut chart drawing itself over the top of a mini app does. Staying on the first
    point and turning the wheel harder would never reach the list.
    """
    state = desktop
    _settle(monkeypatch)
    travel = {"pixels": 0.0, "seen": 0, "spots": 0}

    def look():
        fresh = state.wheels[travel["seen"] :]
        spots = state.wheel_spots[travel["spots"] :]
        travel["seen"], travel["spots"] = len(state.wheels), len(state.wheel_spots)
        # Above the 70% line the page is a chart that eats the wheel.
        pairs = zip(fresh, spots, strict=False)  # a wheel with no spot cannot be one
        took = [notch for notch, (_x, y) in pairs if y - ORIGIN[1] > 500 * 0.7]
        travel["pixels"] = max(0.0, travel["pixels"] - sum(took) * PIXELS_PER_NOTCH)
        offset = round(travel["pixels"])
        if not offset:
            return fake_page.loading_frame()
        left = () if state.clicks else (0,)
        return fake_page.page_frame(cards=4, claimable=left, offset=offset)

    _show(monkeypatch, look)

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    # It moved the wheel rather than insisting on the point that did nothing.
    assert len(set(state.wheel_spots)) > 1


def test_a_page_that_never_shows_a_list_fails_with_what_it_saw(desktop, monkeypatch) -> None:
    _settle(monkeypatch)
    _show(monkeypatch, lambda: fake_page.loading_frame())

    result = run()

    assert not result.ok
    # A page that never moves is a different failure from a page with no cards on it,
    # and the message says which one this was — including both ways it was asked.
    assert "would not scroll down" in result.detail
    assert "arrow keys" in result.detail
    assert "scrolled" in result.detail


def test_a_click_that_does_not_take_is_a_failure(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    # The page keeps offering the same button, so the claim never registers.
    _show(monkeypatch, lambda: fake_page.page_frame(claimable=(0,)))

    result = run()

    assert not result.ok
    # It was pressed again before the click was called dead, and the failure says so.
    assert "3 times" in result.detail
    assert "the daily reward still offers a 75x40 button" in result.detail
    assert len(state.clicks) == 3


def test_a_press_the_page_ignored_is_pressed_again(desktop, monkeypatch) -> None:
    """A button drawn before its handler is wired looks exactly like a missed click.

    The first press is lost; the second one claims. One press and a report of "the
    card still offers its button" would have called a claimable reward unclaimed.
    """
    state = desktop
    _settle(monkeypatch)
    lost = {"clicks": 0}

    def frames():
        # The first press is lost: the page looks exactly as it did before it.
        return fake_page.page_frame(claimable=() if lost["clicks"] >= 2 else (0,))

    def on_click(_count: int) -> None:
        lost["clicks"] += 1

    state.on_click = on_click
    _show(monkeypatch, frames)

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert len(state.clicks) == 2


def test_a_claim_that_redraws_the_card_is_not_a_failed_click(desktop, monkeypatch) -> None:
    """A card that comes back different is a click that did something.

    This is the shape of the real report: card 1's button was pressed, the page
    redrew that card with a differently sized button, and the old check — "a
    button is still there, so the press did nothing" — called a working click a
    skipped one.
    """
    state = desktop
    _settle(monkeypatch)
    _show(
        monkeypatch,
        lambda: (
            fake_page.page_frame(
                cards=3,
                # The cards below slid up into the claimed card's slot, each with its
                # own button: none of them is the card that was pressed.
                first=1,
                claimable=(1, 2),
            )
            if state.clicks
            else fake_page.page_frame(claimable=(0,))
        ),
    )

    result = run()

    assert result.ok, result.detail
    assert "the card redrew afterwards" in result.detail
    assert result.sentence == "Clicked the daily reward's button"


def test_a_claim_that_shifts_the_list_is_not_a_failed_click(desktop, monkeypatch) -> None:
    """The list moving under the click is not evidence that the click missed."""
    state = desktop
    _settle(monkeypatch)
    _show(
        monkeypatch,
        lambda: (
            fake_page.page_frame(
                # The claimed card is gone, a card the run has never seen took its
                # place, and the list scrolled as it settled: as many buttons as
                # before, and none of them sitting where the pressed one was.
                cards=4,
                first=1,
                claimable=(1,),
                offset=40,
            )
            if state.clicks
            else fake_page.page_frame(claimable=(0,))
        ),
    )

    result = run()

    assert result.ok, result.detail
    assert "the list moved afterwards" in result.detail
    assert len(state.clicks) == 1


def test_the_page_has_to_be_readable_before_anything_is_pressed(desktop, monkeypatch) -> None:
    _settle(monkeypatch)
    from tg_launcher.desktop import capture

    def unreadable(hwnd, **kwargs):
        raise RuntimeError("the window went away")

    monkeypatch.setattr(capture, "grab_client_rgb", unreadable)

    result = run()

    assert not result.ok
    assert "could not be read" in result.detail


def test_a_light_theme_is_claimed_the_same_way(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(
        monkeypatch,
        lambda: fake_page.page_frame(light=True, claimable=() if state.clicks else (0,)),
    )

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"


def test_the_wheel_goes_over_the_page_not_the_tab_bar(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    run()

    # 420x500 page: the wheel is turned over the content, clear of the bottom bar.
    cursor = state.moves[0]
    assert cursor[1] - ORIGIN[1] < 500 * 0.85


def test_a_frame_with_no_size_does_not_crash(desktop, monkeypatch) -> None:
    _settle(monkeypatch)
    _show(monkeypatch, lambda: np.zeros((0, 0, 3), dtype=np.uint8))

    result = run()

    assert not result.ok
    assert "could not be read" in result.detail


def test_the_reward_bot_is_recognised_by_its_chat() -> None:
    assert reward_steps.is_rewards_chat("Baraye Azadi App", "Baraye Azadi App")
    assert reward_steps.is_rewards_chat("  baraye azadi app ", "Baraye Azadi App")


def test_another_chat_is_not_the_reward_bot() -> None:
    assert not reward_steps.is_rewards_chat("PishikVPN Bot", "Baraye Azadi App")
    assert not reward_steps.is_rewards_chat(None, "Baraye Azadi App")
    # An empty rewards chat switches collecting off for every run.
    assert not reward_steps.is_rewards_chat("Baraye Azadi App", None)


def test_the_page_in_its_own_window_is_found_and_used(desktop, monkeypatch) -> None:
    """A bot's mini-app opens in a window of its own; that window is the page.

    The chat window behind it shows a conversation, and — because a capture is of
    a screen region — a window hidden behind another could not be read at all, so
    the page's window is raised and everything happens there.
    """
    state = desktop
    _settle(monkeypatch)
    page = state.add_window("Bot, Baraye Azadi App", origin=(300, 120), client_size=(420, 700))
    _show_per_window(
        monkeypatch,
        lambda hwnd: (
            fake_page.page_frame(claimable=() if state.clicks else (0,))
            if hwnd == page
            else fake_page.page_frame(cards=4, claimable=(), height=780)  # the chat
        ),
    )

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    # The page's window is what got raised, read and clicked in.
    assert state.foreground == page
    x, y = state.clicks[0]
    origin_x, origin_y = state.windows[page].origin
    assert fake_page.CARD_INSET + 8 <= x - origin_x <= fake_page.CARD_INSET + 83
    assert fake_page.CARD_TOP + 75 <= y - origin_y <= fake_page.CARD_TOP + 115


def test_without_a_window_of_its_own_the_chat_window_is_used(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(0,)))

    result = run()

    assert result.ok, result.detail
    assert state.foreground == state.hwnd


def test_another_window_that_shows_nothing_falls_through(desktop, monkeypatch) -> None:
    """A second window is a guess, not an answer: if it shows no cards, look on."""
    state = desktop
    _settle(monkeypatch)
    configure(reward_timeout=4.0)  # the first window is a dead end and has to be proven
    state.add_window("Telegram Settings", origin=(600, 200), client_size=(500, 400))
    _show_per_window(
        monkeypatch,
        lambda hwnd: (
            fake_page.loading_frame(height=400, width=500)
            if hwnd != state.hwnd
            else (
                fake_page.page_frame(claimable=() if state.clicks else (0,))
                if any(steps < 0 for steps in state.wheels)
                else fake_page.loading_frame()
            )
        ),
    )

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed the daily reward"
    assert state.foreground == state.hwnd


def test_a_page_hidden_in_another_window_is_not_reported_as_missing(desktop, monkeypatch) -> None:
    """Both windows empty: the failure says how many windows it looked in."""
    state = desktop
    _settle(monkeypatch)
    # Proving a page will not move costs a whole ladder of tries, so a second window
    # needs more than the default second of test budget to get its turn.
    configure(reward_timeout=4.0)
    state.add_window("Bot, Baraye Azadi App")
    _show_per_window(monkeypatch, lambda hwnd: fake_page.loading_frame())

    result = run()

    assert not result.ok
    assert "in 2 windows" in result.detail


def test_a_page_window_that_opens_late_is_still_used(desktop, monkeypatch) -> None:
    """The chat is opened first and the page follows: a moment of patience covers it."""
    state = desktop
    _settle(monkeypatch)
    # ``import`` rather than ``from … import``: the fake fixture drops this module
    # between tests, and only a fresh import is the object the step will look in.
    windows = importlib.import_module("tg_launcher.desktop.windows")

    real = windows.sibling_windows
    calls = {"count": 0}
    opened: list[int] = []

    def late_siblings(hwnd, **kwargs):
        calls["count"] += 1
        if not opened and calls["count"] > 1:
            opened.append(state.add_window("Bot, Baraye Azadi App", origin=(300, 120)))
        return real(hwnd, **kwargs)

    monkeypatch.setattr(windows, "sibling_windows", late_siblings)

    def frame(hwnd):
        if opened and hwnd == opened[0]:
            return fake_page.page_frame(claimable=() if state.clicks else (0,))
        return fake_page.loading_frame()

    _show_per_window(monkeypatch, frame)

    result = run()

    assert result.ok, result.detail
    assert opened and state.foreground == opened[0]
