"""Tests for the chat step: find the row, click the button inside it.

The fakes give a real window (with a client→screen origin) and a real-looking
accessibility tree, so these tests prove the click lands on the ``Open`` pill in
*screen* coordinates rather than on the row.
"""

from __future__ import annotations

import sys

import fake_uiautomation as fake_uia
import fake_win32
import pytest

from tg_launcher.chats import chats
from tg_launcher.chats import steps as chat_steps
from tg_launcher.core.config import configure, configure_chat
from tg_launcher.core.runner import Context
from tg_launcher.desktop import uia

WINDOW = fake_uia.window(
    children=[
        fake_uia.control(
            "Chats",
            kind="ListControl",
            bounds=fake_uia.rect(116, 900, 444, 400),
            children=[
                fake_uia.control(
                    "Baraye Azadi App",
                    kind="ListItemControl",
                    bounds=fake_uia.rect(116, 960, 444, 64),
                    children=[
                        fake_uia.control(
                            "Baraye Azadi App",
                            kind="TextControl",
                            bounds=fake_uia.rect(140, 968, 280, 22),
                        ),
                        fake_uia.control(
                            "Open", kind="ButtonControl", bounds=fake_uia.rect(480, 994, 70, 22)
                        ),
                    ],
                ),
                fake_uia.control(
                    "PishikVPN Bot",
                    kind="ListItemControl",
                    bounds=fake_uia.rect(116, 1024, 444, 64),
                    children=[
                        fake_uia.control(
                            "PishikVPN Bot",
                            kind="TextControl",
                            bounds=fake_uia.rect(140, 1032, 280, 22),
                        ),
                        fake_uia.control(
                            "Open", kind="ButtonControl", bounds=fake_uia.rect(480, 1058, 70, 22)
                        ),
                    ],
                ),
                fake_uia.control(
                    "پارسا",
                    kind="ListItemControl",
                    bounds=fake_uia.rect(116, 1088, 444, 64),
                ),
            ],
        )
    ]
)

#: Centre of the first row's Open pill: (480+550)//2, (994+1016)//2.
OPEN_CENTRE = (515, 1005)


@pytest.fixture
def desktop(monkeypatch):
    """Fake desktop plus a fake accessibility tree; the tree can be removed."""
    fake_win32.uninstall()
    fake_uia.uninstall()
    state = fake_win32.install()
    automation = fake_uia.install(root=WINDOW)
    for name in (*fake_win32.DEPENDENT_MODULES, *fake_uia.DEPENDENT_MODULES):
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield state, automation
    fake_win32.uninstall()
    fake_uia.uninstall()


def run(step, dry_run: bool = False):
    return step.fn(Context(hwnd=4242, dry_run=dry_run))


def test_clicks_the_open_button_not_the_row(desktop) -> None:
    state, _ = desktop

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert result.ok, result.detail
    assert '"open" button in chat "Baraye Azadi App"' in result.detail
    assert state.clicks == [OPEN_CENTRE]


def test_click_lands_inside_the_button_rectangle(desktop) -> None:
    state, _ = desktop

    run(chat_steps.open_chat_step("Baraye Azadi App"))

    x, y = state.clicks[0]
    left, top, right, bottom = (480, 994, 550, 1016)
    assert left <= x <= right
    assert top <= y <= bottom
    # The row is 444 px wide; a row click would have landed near its centre.
    assert x > (116 + 560) // 2


def test_screen_coordinates_are_converted_to_the_client(desktop) -> None:
    state, _ = desktop

    run(chat_steps.open_chat_step("Baraye Azadi App"))

    x, y = state.clicks[0]
    assert (x - state.origin[0], y - state.origin[1]) == (OPEN_CENTRE[0] - 100, OPEN_CENTRE[1] - 50)


def test_clicking_the_row_is_opt_in(desktop) -> None:
    state, _ = desktop

    result = run(chat_steps.open_chat_step("پارسا", click="row"))

    assert result.ok, result.detail
    assert state.clicks == [((116 + 560) // 2, (1088 + 1152) // 2)]


#: The chat row: screen x, y, width, height of a row inside the client area.
ROW_X, ROW_Y, ROW_W, ROW_H = 116, 100, 444, 64


def _framed_desktop(fake_uia, *, pill: bool = True):
    """A window whose chat row is inside the client area, plus the frame for it."""
    import numpy as np

    window = fake_uia.window(
        children=[
            fake_uia.control(
                "Chats",
                kind="ListControl",
                bounds=fake_uia.rect(116, 90, 444, 400),
                children=[
                    fake_uia.control(
                        "Baraye Azadi App",
                        kind="ListItemControl",
                        bounds=fake_uia.rect(ROW_X, ROW_Y, ROW_W, ROW_H),
                    )
                ],
            )
        ]
    )
    origin = (100, 50)  # where the fake window's client area starts
    left, top = ROW_X - origin[0], ROW_Y - origin[1]
    right, bottom = left + ROW_W, top + ROW_H
    frame = np.full((700, 900, 3), (45, 42, 46), dtype=np.uint8)
    frame[top + 6 : top + 16, left + 10 : left + 150] = (230, 230, 230)
    centre = None
    if pill:
        pill_w, pill_h = 62, 22
        x0 = right - 6 - pill_w
        y0 = top + (bottom - top - pill_h) // 2
        frame[y0 : y0 + pill_h, x0 : x0 + pill_w] = (161, 148, 228)
        # the detector reports the middle of the inclusive pixel bounds
        centre = ((2 * x0 + pill_w - 1) // 2, (2 * y0 + pill_h - 1) // 2)
    return window, frame, centre, origin


def test_the_pill_is_found_in_the_pixels(desktop, monkeypatch) -> None:
    """Vision decides where to click: the drawn pill, not a computed point."""
    state, automation = desktop
    from tg_launcher.desktop import capture

    configure(chat_timeout=0.05)
    window, frame, centre, origin = _framed_desktop(fake_uia)
    automation.root = window
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frame)

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert result.ok, result.detail
    assert centre is not None
    assert state.clicks == [(origin[0] + centre[0], origin[1] + centre[1])]
    assert "pill found on screen" in result.detail
    assert result.sentence == 'Opened the chat "Baraye Azadi App"'


def test_without_a_pill_in_the_pixels_the_guess_is_used(desktop, monkeypatch) -> None:
    """No published button and no pill on screen: fall back to where it usually is."""
    state, automation = desktop
    from tg_launcher.desktop import capture

    configure(chat_timeout=0.05)
    window, frame, _centre, _origin = _framed_desktop(fake_uia, pill=False)
    automation.root = window
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frame)

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert result.ok
    assert len(state.clicks) == 1
    assert "nothing published, nothing seen on screen" in result.detail


def test_a_failed_capture_falls_back_instead_of_crashing(desktop, monkeypatch) -> None:
    _state, automation = desktop
    from tg_launcher.desktop import capture

    configure(chat_timeout=0.05)
    window, _frame, _centre, _origin = _framed_desktop(fake_uia)
    automation.root = window

    def boom(hwnd, **kwargs):
        raise RuntimeError("no frame today")

    monkeypatch.setattr(capture, "grab_client_rgb", boom)

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert result.ok  # the computed point still opens it
    assert result.sentence == 'Opened the chat "Baraye Azadi App"'


def test_a_pill_that_is_drawn_but_not_published_is_clicked(desktop) -> None:
    """The app draws the pill without exposing a control: click where it is drawn."""
    state, _ = desktop

    result = run(chat_steps.open_chat_step("پارسا"))

    assert result.ok, result.detail
    # Row 116..560 wide, 1088..1152 tall: the pill sits flush right, mid-height.
    assert state.clicks == [(541, 1120)]
    assert "nothing published, nothing seen on screen" in result.detail
    assert result.sentence == 'Opened the chat "پارسا"'


def test_a_row_with_other_buttons_names_them(desktop) -> None:
    """ "No Open button" is a dead end; "it offers Mute, Pin" is a next step."""
    _state, automation = desktop
    configure(chat_timeout=0.05)
    automation.root = fake_uia.window(
        children=[
            fake_uia.control(
                "Chats",
                kind="ListControl",
                bounds=fake_uia.rect(116, 900, 444, 400),
                children=[
                    fake_uia.control(
                        "Baraye Azadi App",
                        kind="ListItemControl",
                        bounds=fake_uia.rect(116, 960, 444, 64),
                        children=[
                            fake_uia.control(
                                "Mute", kind="ButtonControl", bounds=fake_uia.rect(480, 994, 70, 22)
                            ),
                            fake_uia.control(
                                "Pin", kind="ButtonControl", bounds=fake_uia.rect(556, 994, 70, 22)
                            ),
                        ],
                    )
                ],
            )
        ]
    )

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert not result.ok
    assert 'the row offers "Mute", "Pin"' in result.detail
    assert "--chat-button" in result.detail


def _row_tree(buttons: bool):
    """A one-row chat list, with or without the Open pill inside the row."""
    children = []
    if buttons:
        children.append(
            fake_uia.control("Open", kind="ButtonControl", bounds=fake_uia.rect(480, 994, 70, 22))
        )
    window = fake_uia.window(
        children=[
            fake_uia.control(
                "Chats",
                kind="ListControl",
                bounds=fake_uia.rect(116, 900, 444, 400),
                children=[
                    fake_uia.control(
                        "Baraye Azadi App",
                        kind="ListItemControl",
                        bounds=fake_uia.rect(116, 960, 444, 64),
                        children=children,
                    )
                ],
            )
        ]
    )
    return uia.snapshot(window)


def test_a_button_that_only_appears_on_hover_is_found(desktop, monkeypatch) -> None:
    """The pill is drawn for the row under the pointer, so hover before giving up."""
    state, _automation = desktop
    configure(chat_timeout=0.05)
    hidden, shown = _row_tree(buttons=False), _row_tree(buttons=True)
    trees = [hidden, hidden]
    monkeypatch.setattr(
        chat_steps.uia, "window_tree", lambda hwnd, **kwargs: trees.pop(0) if trees else shown
    )

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert result.ok, result.detail
    assert state.clicks == [OPEN_CENTRE]


def test_a_dry_run_does_not_hover_or_click(desktop) -> None:
    """Dry run means look, never touch — including the pointer."""
    state, _automation = desktop
    configure(chat_timeout=0.05)
    before = state.cursor

    result = run(chat_steps.open_chat_step("پارسا"), dry_run=True)

    assert result.ok
    assert result.sentence == 'Dry run: would open the chat "پارسا"'
    assert state.cursor == before
    assert state.clicks == []


def test_the_button_label_is_what_was_looked_for(desktop) -> None:
    """A localised label is not missing: it is simply not ``open``."""
    _state, automation = desktop
    configure(chat_timeout=0.05, chat_button="باز کردن")
    automation.root = fake_uia.window(
        children=[
            fake_uia.control(
                "Chats",
                kind="ListControl",
                bounds=fake_uia.rect(116, 900, 444, 400),
                children=[
                    fake_uia.control(
                        "Baraye Azadi App",
                        kind="ListItemControl",
                        bounds=fake_uia.rect(116, 960, 444, 64),
                        children=[
                            fake_uia.control(
                                "Mute", kind="ButtonControl", bounds=fake_uia.rect(480, 994, 70, 22)
                            )
                        ],
                    )
                ],
            )
        ]
    )

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert not result.ok
    assert '"باز کردن"' in result.detail
    assert 'the row offers "Mute"' in result.detail


def test_missing_chat_fails_and_lists_what_it_saw(desktop) -> None:
    state, _ = desktop
    configure(chat_timeout=0.05)

    result = run(chat_steps.open_chat_step("Azkaban Support"))

    assert not result.ok
    assert "Azkaban Support" in result.detail
    assert "Baraye Azadi App" in result.detail
    assert state.clicks == []


def test_unreadable_tree_is_reported_as_such(desktop) -> None:
    _state, automation = desktop
    automation.root = None  # ControlFromHandle → empty fake control, no children
    configure(chat_timeout=0.05)

    result = run(chat_steps.open_chat_step("Baraye Azadi App"))

    assert not result.ok
    assert "not found" in result.detail


def test_dry_run_locates_without_clicking(desktop) -> None:
    state, _ = desktop

    result = run(chat_steps.open_chat_step("Baraye Azadi App"), dry_run=True)

    assert result.ok
    assert "dry-run" in result.detail
    assert str(OPEN_CENTRE) in result.detail  # screen coordinates in the message
    assert state.clicks == []


def test_the_clicked_chat_is_recorded_on_the_context(desktop) -> None:
    ctx = Context(hwnd=4242)

    result = chat_steps.open_chat_step("Baraye Azadi App").fn(ctx)

    assert result.ok
    assert ctx.results["chat"] == "Baraye Azadi App"
    assert '"open"' in ctx.results["chat_clicked"]
    assert ctx.last_click is not None


def test_a_custom_button_label_is_honoured(desktop) -> None:
    state, automation = desktop
    automation.root = fake_uia.window(
        children=[
            fake_uia.control(
                "Baraye Azadi App",
                kind="ListItemControl",
                bounds=fake_uia.rect(116, 960, 444, 64),
                children=[
                    fake_uia.control(
                        "باز کردن", kind="ButtonControl", bounds=fake_uia.rect(480, 994, 70, 22)
                    )
                ],
            )
        ]
    )

    result = run(chat_steps.open_chat_step("Baraye Azadi App", button="باز کردن"))

    assert result.ok, result.detail
    assert state.clicks == [OPEN_CENTRE]


def test_find_chat_and_list_chats_helpers(desktop) -> None:
    row = chat_steps.find_chat(4242, "Baraye Azadi App")

    assert row is not None
    assert isinstance(row, chats.ChatRow)
    assert row.action is not None
    assert chat_steps.list_chats(4242) == ["Baraye Azadi App", "PishikVPN Bot", "پارسا"]


def test_helpers_do_not_crash_without_a_tree(desktop) -> None:
    _state, automation = desktop
    automation.root = None

    assert chat_steps.find_chat(4242, "Baraye Azadi App") is None
    assert chat_steps.list_chats(4242) == []
    assert isinstance(uia.window_tree(4242), uia.Control)


# --- recipe wiring --------------------------------------------------------


def test_recipe_ends_with_the_collection_by_default(desktop) -> None:
    """Opening this chat and collecting its reward *is* the workflow, flag-free."""
    from tg_launcher.telegram.recipe import build_workflow

    names = [step.name for step in build_workflow().steps]

    assert names[:4] == ["unlock", "menu", "chevron", "first_account"]
    assert names[-2:] == ['open_chat "Baraye Azadi App"', "claim_rewards"]


def test_rewards_can_be_switched_off(desktop) -> None:
    """The escape hatch for a page that misbehaves: open the chat, collect nothing."""
    from tg_launcher.core.config import configure_rewards_chat
    from tg_launcher.telegram.recipe import build_workflow

    configure_rewards_chat(None)

    names = [step.name for step in build_workflow().steps]

    assert names[-1] == 'open_chat "Baraye Azadi App"'
    assert "claim_rewards" not in names


def test_another_chat_stops_before_collecting(desktop) -> None:
    """A conversation is not a reward page, so the run does not pretend to read one."""
    from tg_launcher.telegram.recipe import build_workflow

    configure_chat("PishikVPN Bot")

    names = [step.name for step in build_workflow().steps]

    assert names[-1] == 'open_chat "PishikVPN Bot"'
    assert "claim_rewards" not in names


def test_no_chat_stops_at_the_accounts(desktop) -> None:
    from tg_launcher.telegram.recipe import build_workflow

    configure_chat(None)

    names = [step.name for step in build_workflow().steps]

    assert len(names) == 4
    assert not any(name.startswith("open_chat") for name in names)


def test_another_chat_can_be_named(desktop) -> None:
    from tg_launcher.telegram.recipe import build_workflow

    configure(chat="PishikVPN Bot")

    names = [step.name for step in build_workflow().steps]

    assert names[-1] == 'open_chat "PishikVPN Bot"'


def test_recipe_explains_a_missing_chat_step_only_when_verbose(desktop, caplog) -> None:
    """Nothing is wrong when the chat was turned off, so the note waits for ``-v``."""
    from tg_launcher.telegram.recipe import build_workflow

    configure_chat(None)
    caplog.clear()
    with caplog.at_level("INFO", logger="tg_launcher.telegram.recipe"):
        build_workflow()
    assert "no chat requested" not in caplog.text

    with caplog.at_level("DEBUG", logger="tg_launcher.telegram.recipe"):
        build_workflow()
    assert "no chat requested" in caplog.text
    assert "--no-chat" in caplog.text


def test_recipe_is_quiet_when_a_chat_is_configured(desktop, caplog) -> None:
    from tg_launcher.telegram.recipe import build_workflow

    with caplog.at_level("INFO", logger="tg_launcher.telegram.recipe"):
        build_workflow()

    assert "no chat requested" not in caplog.text


def test_step_is_required_by_default() -> None:
    assert chat_steps.open_chat_step("Baraye Azadi App").required is True
    assert chat_steps.open_chat_step("x", required=False).required is False


def test_long_titles_are_shortened_in_the_step_name() -> None:
    step = chat_steps.open_chat_step("Baraye Azadi App " * 5)

    assert len(step.name) < 60
    assert "…" not in step.name  # no ellipsis, just a cut
