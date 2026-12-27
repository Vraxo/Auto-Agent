"""Tests for the rewards step: scroll to the list, press the button, check it took.

The fakes give a real window and a real wheel, and the "page" answers the scroll:
a frame source that stays blank until the page has been scrolled down, the way
the real page renders nothing until its content is reached.
"""

from __future__ import annotations

import importlib
import sys

import fake_page
import fake_win32
import numpy as np
import pytest

from tg_launcher.core.config import configure
from tg_launcher.core.runner import Context
from tg_launcher.rewards import steps as reward_steps

#: Client origin of the fake window, so clicks prove the client→screen hop.
ORIGIN = (100, 50)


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


def _settle(monkeypatch) -> None:
    """Drop the waits: the fakes answer instantly, so sleeping proves nothing."""
    monkeypatch.setattr(reward_steps, "SCROLL_SETTLE", 0.0)
    monkeypatch.setattr(reward_steps, "VERIFY_DELAY", 0.0)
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


def test_a_claim_already_taken_moves_on_to_the_next_card(desktop, monkeypatch, caplog) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=(3,)))
    caplog.set_level("INFO", logger="tg_launcher.rewards.steps")

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Claimed another reward"
    assert "on card 4" in result.detail
    assert "the daily reward was already claimed" in caplog.text.lower()
    assert len(state.clicks) == 1


def test_a_page_with_nothing_left_to_claim_says_so(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    _show(monkeypatch, _page_that_answers_scrolling(state, claimable=()))

    result = run()

    assert result.ok, result.detail
    assert result.sentence == "Every reward was already claimed"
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


def test_a_page_that_never_shows_a_list_fails_with_what_it_saw(desktop, monkeypatch) -> None:
    _settle(monkeypatch)
    _show(monkeypatch, lambda: fake_page.loading_frame())

    result = run()

    assert not result.ok
    assert "never showed a list of rewards" in result.detail
    assert "scrolled" in result.detail


def test_a_click_that_does_not_take_is_a_failure(desktop, monkeypatch) -> None:
    state = desktop
    _settle(monkeypatch)
    # The page keeps offering the same button, so the claim never registers.
    _show(monkeypatch, lambda: fake_page.page_frame(claimable=(0,)))

    result = run()

    assert not result.ok
    assert "still offers a 75x40 button" in result.detail
    assert len(state.clicks) == 1


def test_the_page_has_to_be_readable_before_anything_is_pressed(desktop, monkeypatch) -> None:
    _settle(monkeypatch)
    from tg_launcher.desktop import capture

    def unreadable(hwnd, **kwargs):
        raise RuntimeError("the window went away")

    monkeypatch.setattr(capture, "grab_client_rgb", unreadable)

    result = run()

    assert not result.ok
    assert "never showed a list of rewards" in result.detail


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

    # 420x500 page: the wheel is turned over the content, well above the bottom.
    cursor = state.moves[0]
    assert cursor[1] - ORIGIN[1] < 500 * 0.6


def test_a_frame_with_no_size_does_not_crash(desktop, monkeypatch) -> None:
    _settle(monkeypatch)
    _show(monkeypatch, lambda: np.zeros((0, 0, 3), dtype=np.uint8))

    result = run()

    assert not result.ok
    assert "never showed a list of rewards" in result.detail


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
