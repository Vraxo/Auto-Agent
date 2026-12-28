"""Tests for the page model: which rows are cards, and which card offers a button."""

from __future__ import annotations

import numpy as np
from fake_page import (
    BUTTON_STEP,
    BUTTON_WIDTH,
    CARD_INSET,
    CARD_PITCH,
    CARD_TOP,
    loading_frame,
    page_frame,
)

from tg_launcher.rewards.page import CardStyle, find_cards, local_background


def test_the_cards_are_found_top_to_bottom() -> None:
    cards = find_cards(page_frame())

    assert len(cards) == 4
    assert [card.cy for card in cards] == sorted(card.cy for card in cards)
    # One card per pitch, starting at the top of the list.
    for index, card in enumerate(cards):
        assert abs(card.cy - (CARD_TOP + index * CARD_PITCH + 58)) <= 2


def test_only_the_card_with_a_button_offers_one() -> None:
    cards = find_cards(page_frame(claimable=(3,)))

    assert [card.claimed for card in cards] == [True, True, True, False]
    button = cards[3].action
    assert button is not None
    # Each card draws its button a little wider than the one above it, so the
    # width is also which card this is.
    assert (button.width, button.height) == (BUTTON_WIDTH + 3 * BUTTON_STEP, 40)
    assert button.fill > 0.9


def test_the_daily_card_is_the_first_one() -> None:
    cards = find_cards(page_frame(claimable=(0,)))

    assert cards[0].action is not None
    assert cards[1].claimed and cards[2].claimed


def test_a_light_theme_reads_the_same_way() -> None:
    """No colour table: the model compares each shape with what surrounds it."""
    cards = find_cards(page_frame(light=True, claimable=(2,)))

    assert len(cards) == 4
    assert [card.claimed for card in cards] == [True, True, False, True]


def test_a_loading_page_has_no_cards() -> None:
    assert find_cards(loading_frame()) == []


def test_scattered_marks_are_not_a_column() -> None:
    """Icon-sized, yes, but not the same mark repeated: a word, a spinner, a label."""
    frame = loading_frame()
    for y, width, tall in ((40, 18, 14), (120, 27, 20), (240, 12, 19), (330, 31, 16)):
        frame[y : y + tall, 340 : 340 + width] = 240

    assert find_cards(frame) == []


def test_uneven_spacing_is_not_a_card_list() -> None:
    """Cards stack evenly; three marks with raggedy gaps are something else."""
    frame = loading_frame()
    for y in (40, 120, 330):
        frame[y : y + 23, 348:371] = 200

    assert find_cards(frame) == []


def test_fewer_than_three_cards_is_not_a_list_yet() -> None:
    style = CardStyle(min_cards=3)

    assert find_cards(page_frame(cards=2), style) == []
    assert len(find_cards(page_frame(cards=2), CardStyle(min_cards=2))) == 2


def test_a_tiny_or_blank_frame_is_ignored() -> None:
    assert find_cards(np.zeros((40, 40, 3), dtype=np.uint8)) == []
    assert find_cards(np.zeros((0, 0, 3), dtype=np.uint8)) == []
    assert find_cards(np.zeros((200, 200), dtype=np.uint8)) == []


def test_a_wide_button_is_not_a_card_button() -> None:
    """The page-wide button (a link, a banner) is wider than a card's button."""
    frame = page_frame(claimable=())
    top = CARD_TOP
    frame[top + 70 : top + 130, CARD_INSET + 8 : 420 - CARD_INSET - 8] = (54, 135, 253)

    assert find_cards(frame)[0].claimed


def test_the_status_glyph_is_never_taken_for_a_button() -> None:
    frame = page_frame(claimable=())
    cards = find_cards(frame)

    assert all(card.claimed for card in cards)


def test_the_local_background_of_a_flat_area_is_that_colour() -> None:
    frame = np.full((60, 80, 3), 90, dtype=np.uint8)

    background = local_background(frame, 6)

    assert np.all(background == 90)


def test_the_local_background_smooths_a_drawn_on_area_away() -> None:
    frame = np.full((60, 80, 3), 40, dtype=np.uint8)
    frame[20:40, 20:60] = 240

    background = local_background(frame, 12)

    # Over the block's middle the blur is mostly the block itself.
    assert int(background[30, 40, 0]) > 120


def test_the_page_reads_the_same_without_opencv(monkeypatch) -> None:
    """The labelling fast path is optional: the fallback must read the same cards."""
    from tg_launcher.core import detectors

    frame = page_frame(claimable=(0, 2))
    fast = find_cards(frame)

    monkeypatch.setattr(detectors, "cv2", None)
    slow = find_cards(frame)

    assert [(card.top, card.bottom) for card in slow] == [(card.top, card.bottom) for card in fast]
    assert [(card.action.width if card.action else None) for card in slow] == [
        (card.action.width if card.action else None) for card in fast
    ]
