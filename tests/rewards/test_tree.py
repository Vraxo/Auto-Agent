"""Tests for reading the reward list out of the page's own accessibility tree.

The fake tree is the interesting part: a page that describes itself is a page we
do not have to interpret, and a page that describes itself *badly* — a chat with a
few buttons, an ambiguous box — must be turned down rather than pressed.
"""

from __future__ import annotations

import fake_uiautomation as fake
import pytest
from fake_uiautomation import control, rect, window

from tg_launcher.desktop import uia
from tg_launcher.rewards import tree as page_tree


@pytest.fixture
def fake_uiautomation(monkeypatch):
    automation = fake.install()
    yield automation
    fake.uninstall()


def _to_client(x: int, y: int) -> tuple[int, int]:
    """Screen → client for the fake window at (100, 50)."""
    return x - 100, y - 50


def _page(*rows, name: str = "Bot, Baraye Azadi App") -> fake.FakeControl:
    """A page window whose list holds ``rows``, each a (title, has_button) pair."""
    cards = []
    for index, (title, pressable) in enumerate(rows):
        top = 60 + index * 130
        children = [
            control(title, kind="TextControl", bounds=rect(120, top + 6, 200, 30)),
            control("Daily", kind="TextControl", bounds=rect(120, top + 40, 120, 24)),
        ]
        if pressable:
            children.append(
                control("Claim", kind="ButtonControl", bounds=rect(126, top + 76, 96, 40))
            )
        cards.append(
            control(
                title,
                kind="ListItemControl",
                bounds=rect(116, top, 560 - 116, 124),
                children=children,
            )
        )
    return window(
        children=[
            control("Rewards", kind="ListControl", bounds=rect(116, 56, 444, 520), children=cards)
        ],
        name=name,
    )


def test_a_page_that_describes_its_list_is_read_without_looking_at_pixels(
    fake_uiautomation,
) -> None:
    fake_uiautomation.root = _page(
        ("Daily reward", True), ("Watch an ad", False), ("Invite a friend", False)
    )

    cards = page_tree.read_cards(4242, to_client=_to_client)

    assert [card.name for card in cards] == ["Daily reward", "Watch an ad", "Invite a friend"]
    daily = cards[0]
    assert daily.action is not None
    # The button's own rectangle, in client pixels.
    assert (daily.action.width, daily.action.height) == (96, 40)
    assert (daily.action.cx, daily.action.cy) == (74, 106)
    assert cards[1].action is None and cards[1].claimed


def test_rows_that_are_not_one_list_are_turned_down(fake_uiautomation) -> None:
    """Equal heights are not enough: a list has one pitch, one shape."""
    fake_uiautomation.root = window(
        children=[
            control("A", kind="ListItemControl", bounds=rect(116, 60, 300, 120)),
            control("B", kind="ListItemControl", bounds=rect(116, 260, 300, 120)),
            control("C", kind="ListItemControl", bounds=rect(116, 340, 300, 120)),
        ]
    )

    assert page_tree.read_cards(4242, to_client=_to_client) == []


def test_a_lone_button_is_not_a_card_list(fake_uiautomation) -> None:
    fake_uiautomation.root = window(
        children=[control("Claim", kind="ButtonControl", bounds=rect(126, 76, 96, 40))]
    )

    assert page_tree.read_cards(4242, to_client=_to_client) == []


def test_a_window_with_no_tree_says_nothing(fake_uiautomation) -> None:
    assert page_tree.read_cards(4242, to_client=_to_client) == []


def test_without_windows_it_declines_instead_of_guessing(monkeypatch) -> None:
    tree = uia.Control(
        name="page",
        kind="WindowControl",
        rect=(0, 0, 400, 600),
        children=tuple(
            uia.Control(
                name=f"row {index}",
                kind="ListItemControl",
                rect=(0, 60 + index * 130, 400, 60 + index * 130 + 124),
            )
            for index in range(3)
        ),
    )
    monkeypatch.setattr(page_tree, "_client_converter", lambda hwnd: None)

    assert page_tree.read_cards(4242, tree=tree) == []


def test_a_row_that_is_itself_the_button_is_not_pressed_by_a_pill_inside_it() -> None:
    tree = uia.Control(
        name="page",
        kind="WindowControl",
        rect=(0, 0, 400, 600),
        children=tuple(
            uia.Control(
                name=f"row {index}",
                kind="ButtonControl",
                rect=(0, 60 + index * 130, 400, 60 + index * 130 + 124),
            )
            for index in range(3)
        ),
    )

    cards = page_tree.read_cards(4242, tree=tree, to_client=_to_client)

    # Three pressable rows are a list of buttons, not cards with a pill inside.
    assert cards == []
