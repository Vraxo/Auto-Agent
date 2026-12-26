"""Tests for the pure chat lookup: titles, rows and the button inside a row.

The trees here mirror the real chat list from the screenshot: an avatar, a name,
a subtitle, a date, and — on the rows that matter — an ``Open`` pill inside the
row on the subtitle line.
"""

from __future__ import annotations

import pytest

from tg_launcher.chats import chats
from tg_launcher.desktop.uia import Control

ROW_TOP = 960
ROW_HEIGHT = 64


def row(
    title: str,
    *,
    top: int = ROW_TOP,
    action: str | None = "Open",
    combined_label: bool = False,
    kind: str = "ListItemControl",
    children: tuple[Control, ...] = (),
) -> Control:
    """One chat row: label on the left, ``Open`` pill flush right, mid-height."""
    left, right = 116, 560
    label = f"{title}, 😠 Sticker, 2026-10-26" if combined_label else title
    parts: list[Control] = [Control(label, "TextControl", (140, top + 8, 420, top + 30))]
    if action is not None:
        parts.append(Control(action, "ButtonControl", (right - 80, top + 34, right - 10, top + 56)))
    parts.extend(children)
    return Control(
        name=label,
        kind=kind,
        rect=(left, top, right, top + ROW_HEIGHT),
        children=tuple(parts),
    )


def chat_list(*rows: Control) -> Control:
    """The window → list → rows shape a real accessible chat list has."""
    return Control(
        name="Telegram",
        kind="WindowControl",
        rect=(100, 50, 1000, 750),
        children=(
            Control(
                name="Chats",
                kind="ListControl",
                rect=(116, 900, 560, 1300),
                children=rows,
            ),
        ),
    )


def three_chats() -> Control:
    return chat_list(
        row("Baraye Azadi App", top=960),
        row("PishikVPN Bot", top=1024),
        row("پارسا", top=1088, action=None),
    )


# --- titles ---------------------------------------------------------------


def test_normalize_ignores_case_and_extra_whitespace() -> None:
    assert chats.normalize_title("  Baraye   Azadi\tApp ") == "baraye azadi app"


def test_normalize_drops_invisible_characters() -> None:
    assert chats.normalize_title("Baraye\u200cAzadi\u200f App") == "baraye azadi app"


def test_normalize_unifies_arabic_and_persian_letters() -> None:
    # Arabic yeh/kaf and a tatweel versus the Persian spelling.
    assert chats.normalize_title("علي\u0640") == chats.normalize_title("علی")


def test_titles_match_exactly_and_by_containment() -> None:
    assert chats.titles_match("Baraye Azadi App", "baraye azadi app")
    assert chats.titles_match("Baraye Azadi App, Sticker, 2026-10-26", "Baraye Azadi App")
    assert not chats.titles_match("PishikVPN Bot", "Baraye Azadi App")


def test_titles_match_rejects_empty_wanted() -> None:
    assert not chats.titles_match("Baraye Azadi App", "")
    assert not chats.titles_match("Baraye Azadi App", "   ")


def test_short_wanted_is_not_matched_by_containment() -> None:
    assert not chats.titles_match("Baraye Azadi App", "a")


def test_best_title_prefers_exact_then_prefix_then_fuzzy() -> None:
    titles = ["PishikVPN Bot", "PishikVPN Bot Support", "پارسا"]
    assert chats.best_title(titles, "pishikvpn bot") == 0
    assert chats.best_title(titles, "پارسا") == 2
    assert chats.best_title(titles, "Baraye Azadi App") is None
    assert chats.best_title(titles, "BishikVPN Bot") == 0  # typo


# --- rows -----------------------------------------------------------------


def test_a_pill_published_over_the_row_is_found_by_geometry() -> None:
    """Some apps hang the hover pill off the list, not the row: rects settle it."""
    pill = Control("Open", "ButtonControl", (480, 994, 550, 1016))
    tree = Control(
        name="Telegram",
        kind="WindowControl",
        rect=(100, 50, 1000, 750),
        children=(
            Control(
                name="Chats",
                kind="ListControl",
                rect=(116, 900, 560, 1300),
                children=(
                    row("Baraye Azadi App", top=960, action=None),
                    row("PishikVPN Bot", top=1024, action=None),
                ),
            ),
            pill,
        ),
    )

    found = chats.find_chat_row(tree, "Baraye Azadi App")

    assert found is not None
    assert found.action is pill


def test_a_pill_over_a_neighbour_is_not_borrowed() -> None:
    """The pill for the *next* row lies outside this row: leave it alone."""
    pill = Control("Open", "ButtonControl", (480, 1058, 550, 1080))
    tree = Control(
        name="Telegram",
        kind="WindowControl",
        rect=(100, 50, 1000, 750),
        children=(
            Control(
                name="Chats",
                kind="ListControl",
                rect=(116, 900, 560, 1300),
                children=(
                    row("Baraye Azadi App", top=960, action=None),
                    row("PishikVPN Bot", top=1024, action=None),
                ),
            ),
            pill,
        ),
    )

    found = chats.find_chat_row(tree, "Baraye Azadi App")

    assert found is not None
    assert found.action is None


def test_a_row_without_the_button_reports_the_buttons_it_has() -> None:
    """The failure message can only help if it names what the row *does* offer."""
    tree = chat_list(
        row("Baraye Azadi App", top=960),
        row("PishikVPN Bot", top=1024, action="Mute"),
    )
    found = chats.find_chat_row(tree, "PishikVPN Bot")

    assert found is not None
    assert found.action is None
    assert found.buttons == ("Mute",)


def test_row_buttons_are_bounded_and_unique() -> None:
    inner = tuple(
        Control(f"B{index}", "ButtonControl", (0, index, 10, index + 1)) for index in range(10)
    )
    node = Control("row", "ListItemControl", (0, 0, 100, 100), children=(inner[0], *inner))

    buttons = chats.row_buttons(node)

    assert buttons[0] == "B0"
    assert len(buttons) <= 6
    assert len(set(buttons)) == len(buttons)


def test_finds_the_row_and_its_open_button() -> None:
    found = chats.find_chat_row(three_chats(), "Baraye Azadi App")

    assert found is not None
    assert found.rect == (116, 960, 560, 1024)
    assert found.action is not None
    assert found.action.name == "Open"
    assert found.action.rect == (480, 994, 550, 1016)
    assert found.click_target == found.action.rect


def test_button_is_below_the_name_line() -> None:
    """The pill sits on the subtitle line, not on the title baseline."""
    found = chats.find_chat_row(three_chats(), "Baraye Azadi App")

    assert found is not None
    assert found.action is not None
    assert found.rect is not None
    assert found.action.rect is not None
    assert found.action.rect[1] > found.rect[1] + 20
    assert found.action.rect[2] == found.rect[2] - 10  # flush with the row's right edge


def test_title_match_ignores_case_and_padding() -> None:
    assert chats.find_chat_row(three_chats(), "  baraye   AZADI app ") is not None


def test_neighbour_chats_are_not_matched() -> None:
    found = chats.find_chat_row(three_chats(), "PishikVPN")

    assert found is not None
    assert found.title == "PishikVPN Bot"
    assert found.rect == (116, 1024, 560, 1088)


def test_persian_title_matches() -> None:
    found = chats.find_chat_row(three_chats(), "پارسا")

    assert found is not None
    assert found.title == "پارسا"
    assert found.action is None  # that row has no Open button


def test_row_whose_label_holds_the_preview_still_matches() -> None:
    tree = chat_list(row("Baraye Azadi App", combined_label=True))

    found = chats.find_chat_row(tree, "Baraye Azadi App")

    assert found is not None
    assert found.action is not None
    assert found.click_target == (480, 994, 550, 1016)


def test_label_only_matches_do_not_steal_a_neighbours_button() -> None:
    """A row without its own button must not borrow the next row's pill."""
    bare = Control(
        name="PishikVPN Bot",
        kind="PaneControl",
        rect=(116, 1024, 560, 1088),
        children=(Control("PishikVPN Bot", "TextControl", (140, 1032, 420, 1054)),),
    )
    tree = chat_list(row("Baraye Azadi App", top=960), bare)

    found = chats.find_chat_row(tree, "PishikVPN Bot")

    assert found is not None
    assert found.action is None
    assert found.click_target == (116, 1024, 560, 1088)


def test_row_exposed_as_a_plain_pane_still_finds_its_button() -> None:
    """No list semantics: the row is a pane, its title a text, the pill a sibling."""
    pane = Control(
        name="",
        kind="PaneControl",
        rect=(116, 1024, 560, 1088),
        children=(
            Control("PishikVPN Bot", "TextControl", (140, 1032, 420, 1054)),
            Control("Open", "ButtonControl", (480, 1058, 550, 1080)),
        ),
    )
    tree = chat_list(row("Baraye Azadi App", top=960), pane)

    found = chats.find_chat_row(tree, "PishikVPN Bot")

    assert found is not None
    assert found.action is not None
    assert found.action.rect == (480, 1058, 550, 1080)


def test_exact_title_wins_over_a_longer_one() -> None:
    tree = chat_list(
        row("پارسا ۲", top=960),
        row("پارسا", top=1024),
    )

    found = chats.find_chat_row(tree, "پارسا")

    assert found is not None
    assert found.title == "پارسا"
    assert found.rect == (116, 1024, 560, 1088)


def test_action_label_is_configurable() -> None:
    tree = chat_list(row("Baraye Azadi App", action="باز کردن"))

    default = chats.find_chat_row(tree, "Baraye Azadi App")
    assert default is not None
    assert default.action is None

    found = chats.find_chat_row(tree, "Baraye Azadi App", action="باز کردن")
    assert found is not None
    assert found.action is not None


def test_unknown_chat_is_not_found() -> None:
    assert chats.find_chat_row(three_chats(), "Azkaban Support") is None
    assert chats.find_chat_row(Control(), "Baraye Azadi App") is None


def test_unnamed_or_unbounded_controls_are_ignored() -> None:
    tree = Control(
        name="",
        kind="WindowControl",
        rect=(100, 50, 1000, 750),
        children=(
            Control("Baraye Azadi App", "ListItemControl", None),  # no rectangle
            Control("", "ButtonControl", (480, 994, 550, 1016)),  # no name
        ),
    )

    assert chats.find_chat_row(tree, "Baraye Azadi App") is None


# --- diagnostics ----------------------------------------------------------


def test_list_chat_titles_reports_rows_in_order() -> None:
    assert chats.list_chat_titles(three_chats()) == [
        "Baraye Azadi App",
        "PishikVPN Bot",
        "پارسا",
    ]


def test_list_chat_titles_falls_back_to_labelled_boxes() -> None:
    tree = Control(
        name="Telegram",
        kind="WindowControl",
        rect=(100, 50, 1000, 750),
        children=(
            Control("Baraye Azadi App", "TextControl", (140, 968, 420, 990)),
            Control("PishikVPN Bot", "TextControl", (140, 1032, 420, 1054)),
        ),
    )

    assert chats.list_chat_titles(tree) == ["Baraye Azadi App", "PishikVPN Bot"]


def test_list_chat_titles_respects_the_limit() -> None:
    assert len(chats.list_chat_titles(three_chats(), limit=2)) == 2


@pytest.mark.parametrize("wanted", ["baraye azadi app", "BARAYE AZADI APP"])
def test_matching_is_case_insensitive(wanted: str) -> None:
    assert chats.find_chat_row(three_chats(), wanted) is not None
