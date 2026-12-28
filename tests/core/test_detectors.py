from __future__ import annotations

import numpy as np
import pytest

from tg_launcher.core.detectors import (
    DEFAULT_LOCK_SCREEN_STYLE,
    DEFAULT_PILL_STYLE,
    LockScreenStyle,
    PillStyle,
    accent_mask,
    find_account_in_roi,
    find_account_rows,
    find_first_account_in_roi,
    find_row_pill,
    lock_screen_in_array,
    row_background,
)

ACCENT = (80, 160, 245)  # Telegram blue: b>170, b-r>20, b-g>15, r/g>30


def lock_screen(
    width: int = 800,
    height: int = 900,
    button: tuple[int, int, int, int] = (200, 500, 520, 560),
    underline: bool = True,
    link: bool = True,
    bright_side: bool = False,
) -> np.ndarray:
    """Synthesize the passcode screen: dark background, accent button + links."""
    frame = np.full((height, width, 3), 30, dtype=np.uint8)
    x0, y0, x1, y1 = button
    frame[y0:y1, x0:x1] = ACCENT
    if underline:
        frame[y0 - 40 : y0 - 38, x0:x1] = ACCENT
    if link:
        frame[y1 + 30 : y1 + 40, x0 + 40 : x0 + 140] = ACCENT
    if bright_side:
        frame[y0:y1, max(0, x0 - 40) : x0 - 5] = 200
    return frame


def test_accent_mask_isolates_blue() -> None:
    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    frame[0:5] = ACCENT
    mask = accent_mask(frame)
    assert mask[:5].all()
    assert not mask[5:].any()


def test_lock_screen_detected() -> None:
    assert lock_screen_in_array(lock_screen()) is True


def test_lock_screen_requires_underline() -> None:
    assert lock_screen_in_array(lock_screen(underline=False)) is False


def test_lock_screen_requires_logout_link() -> None:
    assert lock_screen_in_array(lock_screen(link=False)) is False


def test_lock_screen_rejects_bright_neighbourhood() -> None:
    assert lock_screen_in_array(lock_screen(bright_side=True)) is False


def test_lock_screen_rejects_dark_or_small_frames() -> None:
    assert lock_screen_in_array(np.full((900, 800, 3), 30, dtype=np.uint8)) is False
    assert lock_screen_in_array(np.full((100, 100, 3), 30, dtype=np.uint8)) is False
    assert lock_screen_in_array(np.zeros((900, 800), dtype=np.uint8)) is False


def test_lock_screen_rejects_button_with_wrong_aspect() -> None:
    # A tall accent block is not the submit button.
    assert lock_screen_in_array(lock_screen(button=(200, 400, 260, 560))) is False


def account_panel(width: int = 450, height: int = 350) -> np.ndarray:
    """Synthesize the account switcher: header divider, avatar, name text."""
    panel = np.full((height, width, 3), 255, dtype=np.uint8)
    panel[40, :] = 240  # subtle full-width divider
    panel[80:150, 30:100] = (200, 60, 60)  # avatar: 70x70, left aligned
    panel[95:105, 130:300] = 60  # name text (thin, removed by the opening)
    panel[120:130, 130:260] = 60
    return panel


def test_find_first_account() -> None:
    result = find_first_account_in_roi(account_panel())
    assert result is not None
    cx, cy = result
    assert cx == pytest.approx(65, abs=2)
    assert cy == pytest.approx(115, abs=2)


def test_find_first_account_prefers_topmost() -> None:
    panel = account_panel()
    panel[200:270, 30:100] = (60, 60, 200)  # a second account below the first
    result = find_first_account_in_roi(panel)
    assert result is not None
    assert result[1] == pytest.approx(115, abs=2)


def test_find_first_account_ignores_right_side_blobs() -> None:
    panel = np.full((350, 450, 3), 255, dtype=np.uint8)
    panel[100:170, 320:390] = (200, 60, 60)  # avatar-like blob far right
    assert find_first_account_in_roi(panel) is None


def multi_account_panel(avatar_colors) -> np.ndarray:
    """A switcher with one row per avatar colour, 70 px avatars, 30 px gaps."""
    panel = np.full((350, 450, 3), 255, dtype=np.uint8)
    panel[40, :] = 240  # header divider
    top = 80
    for color in avatar_colors:
        panel[top : top + 70, 30:100] = color  # avatar
        panel[top + 15 : top + 25, 130:300] = 60  # name
        panel[top + 40 : top + 50, 130:260] = 90  # phone
        top += 100
    return panel


def test_find_account_rows_lists_every_row() -> None:
    panel = multi_account_panel([(200, 60, 60), (60, 160, 60), (60, 60, 200)])
    rows = find_account_rows(panel)

    assert len(rows) == 3
    # Top to bottom, each click point inside its own row.
    for row, expected_top in zip(rows, (80, 180, 280), strict=True):
        cx, cy = row
        assert 30 <= cx <= 100
        assert expected_top + 20 <= cy <= expected_top + 70
    assert rows == sorted(rows, key=lambda point: point[1])


def photo_avatar(size: int = 70) -> np.ndarray:
    """A photo-like avatar: many light and dark patches, not one solid blob."""
    avatar = np.full((size, size, 3), 210, dtype=np.uint8)
    avatar[::7] = 60  # horizontal strokes
    avatar[:, ::7] = 60  # vertical strokes
    avatar[0:20, 0:20] = 250  # a bright corner, close to the panel background
    return avatar


def test_find_account_rows_keeps_a_row_with_a_photo_avatar() -> None:
    """Regression: a photo avatar splits into fragments, and the old blob
    detector dropped its row — so the recipe clicked the *next* account."""
    panel = multi_account_panel([(60, 160, 60), (60, 60, 200)])
    panel[80:150, 30:100] = photo_avatar()

    rows = find_account_rows(panel)

    assert len(rows) == 2
    assert rows[0][1] == pytest.approx(115, abs=5)  # the photo row, not the next one
    assert 30 <= rows[0][0] <= 100


def selected_row_panel() -> np.ndarray:
    """A switcher whose *first* row is the active account.

    Telegram fills the active row with a full-width, low-contrast highlight — and
    the old divider heuristic took exactly that for the header divider, threw the
    row away and made the second account "the first row".
    """
    panel = multi_account_panel([(200, 60, 60), (60, 160, 60), (60, 60, 200)])
    panel[80:150, :] = 230  # subtle full-width highlight, avatar and text on top
    panel[80:150, 30:100] = (200, 60, 60)
    panel[95:105, 130:300] = 60
    panel[120:130, 130:260] = 90
    return panel


def test_find_account_rows_keeps_the_selected_first_row() -> None:
    """Regression: the active row was mistaken for the header divider."""
    rows = find_account_rows(selected_row_panel())

    assert len(rows) == 3
    assert rows[0][1] == pytest.approx(115, abs=8)  # the first row, not the second
    assert rows[1][1] == pytest.approx(215, abs=8)
    assert rows[2][1] == pytest.approx(315, abs=8)


def test_find_account_rows_keeps_a_selected_row_with_a_photo_avatar() -> None:
    panel = selected_row_panel()
    panel[80:150, 30:100] = photo_avatar()

    rows = find_account_rows(panel)

    assert len(rows) == 3
    assert rows[0][1] == pytest.approx(115, abs=8)


def test_find_account_rows_ignores_the_header() -> None:
    panel = multi_account_panel([(200, 60, 60), (60, 160, 60)])
    panel[20:34, 20:34] = 60  # chevron glyph
    panel[22:32, 380:430] = 60  # "Edit" label, right of the strip
    panel[40, :] = 240  # the real divider

    rows = find_account_rows(panel)
    assert len(rows) == 2
    assert rows[0][1] == pytest.approx(115, abs=2)
    assert rows[1][1] == pytest.approx(215, abs=2)


def test_find_account_rows_ignores_a_narrow_add_account_icon() -> None:
    panel = multi_account_panel([(200, 60, 60), (60, 160, 60)])
    panel[296:316, 30:50] = 60  # a 20 px "add account" glyph, thinner than an avatar
    panel[300:310, 70:200] = 60  # ...and its label

    rows = find_account_rows(panel)
    assert len(rows) == 2
    assert [round(y) for _x, y in rows] == [pytest.approx(115, abs=2), pytest.approx(215, abs=2)]


def test_find_account_rows_needs_content_in_the_left_strip() -> None:
    panel = np.full((350, 450, 3), 255, dtype=np.uint8)
    panel[100:170, 320:390] = (200, 60, 60)  # nothing where avatars live
    assert find_account_rows(panel) == []


def test_find_account_in_roi_selects_by_index() -> None:
    panel = multi_account_panel([(200, 60, 60), (60, 160, 60), (60, 60, 200)])

    first = find_account_in_roi(panel, 1)
    third = find_account_in_roi(panel, 3)
    assert first is not None and third is not None
    assert first[1] == pytest.approx(115, abs=20)
    assert third[1] == pytest.approx(315, abs=20)
    assert find_account_in_roi(panel, 4) is None
    assert find_account_in_roi(panel, 0) is None


def test_find_first_account_is_the_first_row() -> None:
    panel = multi_account_panel([(200, 60, 60), (60, 160, 60)])
    assert find_first_account_in_roi(panel) == find_account_in_roi(panel, 1)


def test_find_first_account_rejects_small_or_empty_roi() -> None:
    assert find_first_account_in_roi(np.full((30, 60, 3), 255, dtype=np.uint8)) is None
    assert find_first_account_in_roi(np.full((350, 450, 3), 255, dtype=np.uint8)) is None


def test_lock_screen_style_defaults() -> None:
    assert LockScreenStyle() == DEFAULT_LOCK_SCREEN_STYLE
    assert DEFAULT_LOCK_SCREEN_STYLE.min_accent_pixels == 1200


def test_lock_screen_style_is_overridable() -> None:
    frame = lock_screen()
    assert lock_screen_in_array(frame) is True

    # Impossible requirements reject an otherwise valid screen.
    assert lock_screen_in_array(frame, LockScreenStyle(min_accent_pixels=10**6)) is False
    assert lock_screen_in_array(frame, LockScreenStyle(min_button_width=10**4)) is False

    # A relaxed style accepts a screen without the "Log out" link.
    no_link = lock_screen(link=False)
    assert lock_screen_in_array(no_link) is False
    assert lock_screen_in_array(no_link, LockScreenStyle(min_link_pixels=0)) is True


def test_accent_mask_uses_the_style() -> None:
    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    frame[0:5] = ACCENT
    assert accent_mask(frame).any()
    # Demand an impossible blue channel and nothing matches.
    assert not accent_mask(frame, LockScreenStyle(accent_b_min=255)).any()


def test_find_account_rows_ignores_a_header_glyph_that_is_not_avatar_wide() -> None:
    """A small header glyph is not a row; the region starts below the chevron."""
    panel = np.full((400, 450, 3), 255, dtype=np.uint8)
    panel[30:60, 20:40] = 60  # a 20 px header glyph, narrower than an avatar
    panel[58, :] = 240  # divider under the header
    for top in (120, 210, 300):
        panel[top : top + 70, 30:100] = (200, 60, 60)
        panel[top + 15 : top + 25, 130:300] = 60
        panel[top + 40 : top + 50, 130:260] = 90

    rows = find_account_rows(panel)

    assert len(rows) == 3
    assert [round(y) for _x, y in rows] == [
        pytest.approx(154, abs=2),
        pytest.approx(244, abs=2),
        pytest.approx(334, abs=2),
    ]


# --- a row's action pill --------------------------------------------------

#: The pill from the screenshot this rule was designed against: violet on dark.
DARK_BG = (45, 42, 46)
PILL = (161, 148, 228)


def chat_row(
    *,
    width: int = 360,
    height: int = 72,
    background: tuple[int, int, int] = DARK_BG,
    pill: tuple[int, int, int] | None = PILL,
    pill_size: tuple[int, int] = (62, 22),
    text: bool = True,
) -> np.ndarray:
    """One chat row: background, title + preview strokes, optional pill flush right."""
    row = np.full((height, width, 3), background, dtype=np.uint8)
    if text:
        row[height // 6 : height // 6 + 9, 60:190] = (230, 230, 230)
        row[height // 2 + 4 : height // 2 + 12, 60:150] = (150, 150, 160)
    if pill is not None:
        pill_w, pill_h = pill_size
        x0 = width - 8 - pill_w
        y0 = (height - pill_h) // 2
        row[y0 : y0 + pill_h, x0 : x0 + pill_w] = pill
    return row


def test_the_pill_is_found_by_its_shape() -> None:
    row = chat_row()

    found = find_row_pill(row)

    assert found is not None
    assert (found.width, found.height) == (62, 22)
    assert found.fill > 0.9
    # The pill is drawn at x 290..351, y 25..46 in this row.
    assert (found.cx, found.cy) == ((290 + 351) // 2, (25 + 46) // 2)


def test_a_row_without_a_pill_finds_nothing() -> None:
    assert find_row_pill(chat_row(pill=None)) is None


def test_text_alone_is_not_a_pill() -> None:
    """Strokes fill ~20% of their box; a pill fills its own."""
    row = chat_row(pill=None)
    assert row.sum() > 0  # there *is* content, just not a pill
    assert find_row_pill(row) is None


def test_a_light_theme_works_too() -> None:
    row = chat_row(background=(252, 252, 250), pill=(64, 120, 220))

    found = find_row_pill(row)

    assert found is not None
    assert found.fill > 0.9


def test_a_selected_row_works_too() -> None:
    """The row is painted in the accent colour, so the pill is the lighter shade."""
    row = chat_row(background=(64, 120, 220), pill=(120, 165, 240))

    assert find_row_pill(row) is not None


def test_a_sticker_is_not_a_pill() -> None:
    """A square picture in the row is the wrong shape and the wrong size."""
    row = chat_row(pill=None)
    row[10:42, 300:332] = (200, 80, 80)
    assert find_row_pill(row) is None


def test_a_wide_bar_is_not_a_pill() -> None:
    row = chat_row(pill=None)
    row[30:38, 190:350] = PILL  # a thin full-width line, not a pill
    assert find_row_pill(row) is None


def test_the_pill_must_be_on_the_right() -> None:
    """A block on the left of the row is an avatar, not the action pill."""
    row = chat_row(pill=None)
    row[26:48, 12:74] = PILL
    assert find_row_pill(row) is None


def test_a_pill_beside_a_sticker_is_still_found() -> None:
    row = chat_row()
    row[10:42, 240:272] = (200, 80, 80)  # a sticker, wrong shape for a pill
    found = find_row_pill(row)
    assert found is not None
    assert found.width == 62


def test_tiny_and_empty_crops_are_rejected() -> None:
    assert find_row_pill(np.zeros((4, 20, 3), dtype=np.uint8)) is None
    assert find_row_pill(np.zeros((48, 200, 2), dtype=np.uint8)) is None
    blank = np.full((72, 360, 3), DARK_BG, dtype=np.uint8)
    assert find_row_pill(blank) is None


def test_the_background_is_the_rows_own_colour() -> None:
    row = chat_row()
    assert tuple(int(v) for v in row_background(row)) == DARK_BG


def test_the_style_is_overridable() -> None:
    row = chat_row()
    # Refusing every aspect ratio must find nothing.
    strict = PillStyle(min_aspect=9.0, max_aspect=10.0)
    assert find_row_pill(row, strict) is None
    assert find_row_pill(row, DEFAULT_PILL_STYLE) is not None


def test_both_component_labellings_answer_the_same() -> None:
    """OpenCV's labelling is the fast path; the flood fill is the reference.

    They are the same answer, so a frame must read identically through either — a
    numpy-only install gets the slow one and no surprises.
    """
    from tg_launcher.core import detectors

    if detectors.cv2 is None:
        pytest.skip("OpenCV is not installed, so there is only one path")

    mask = np.zeros((60, 80), dtype=bool)
    mask[4:12, 6:20] = True  # a box
    mask[12:16, 18:22] = True  # joined to the box's corner: one component
    mask[30:33, 60:64] = True  # a lone tile
    mask[40, 10] = True  # a single pixel
    mask[:, 40:42] = True  # a full-height column

    assert detectors._components_cv2(mask) == detectors._components_flood(mask)
    assert detectors.components(mask) == detectors._components_flood(mask)


def test_the_mode_colour_is_exact() -> None:
    row = np.zeros((10, 20, 3), dtype=np.uint8)
    row[:, :] = (7, 9, 11)
    row[2:4, 2:5] = (200, 30, 40)  # a small glyph, not the background

    assert tuple(int(v) for v in row_background(row)) == (7, 9, 11)
