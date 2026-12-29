"""Tests for finding an app's *other* windows.

An app may put part of itself in a window of its own: Telegram gives a bot's
mini-app one, with the chat left behind in the window it was opened from. The
reward step needs to know that window exists, and needs it to be a window it can
actually read.
"""

from __future__ import annotations

import importlib
import sys
import time

import fake_win32
import pytest


@pytest.fixture
def desktop(monkeypatch):
    fake_win32.uninstall()
    state = fake_win32.install()
    for name in fake_win32.DEPENDENT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    windows = importlib.import_module("tg_launcher.desktop.windows")
    yield state, windows
    fake_win32.uninstall()


def test_one_window_has_no_siblings(desktop) -> None:
    _state, windows = desktop

    assert windows.sibling_windows(4242) == []


def test_a_second_window_is_found_with_its_size(desktop) -> None:
    state, windows = desktop
    page = state.add_window("Bot, Baraye Azadi App", origin=(300, 120), client_size=(420, 700))

    found = windows.sibling_windows(state.hwnd)

    assert [(info.hwnd, info.title, info.width, info.height) for info in found] == [
        (page, "Bot, Baraye Azadi App", 420, 700)
    ]


def test_the_window_asked_about_is_never_its_own_sibling(desktop) -> None:
    state, windows = desktop
    state.add_window("Bot, Baraye Azadi App")

    assert all(info.hwnd != state.hwnd for info in windows.sibling_windows(state.hwnd))


def test_a_hidden_or_tiny_window_is_not_offered(desktop) -> None:
    state, windows = desktop
    state.add_window("Tray popup", visible=False)
    state.add_window("Tooltip", client_size=(60, 40))

    assert windows.sibling_windows(state.hwnd) == []


def test_the_roomiest_window_comes_first(desktop) -> None:
    state, windows = desktop
    small = state.add_window("Settings", client_size=(300, 300))
    big = state.add_window("Bot, Baraye Azadi App", client_size=(500, 900))

    found = [info.hwnd for info in windows.sibling_windows(state.hwnd)]

    assert found == [big, small]


def test_someone_elses_window_is_not_offered(desktop, monkeypatch) -> None:
    state, windows = desktop
    state.add_window("Bot, Baraye Azadi App")

    win32process = sys.modules["win32process"]
    real = win32process.GetWindowThreadProcessId
    monkeypatch.setattr(
        win32process,
        "GetWindowThreadProcessId",
        lambda hwnd: (1, 9999) if hwnd != state.hwnd else real(hwnd),
    )

    assert windows.sibling_windows(state.hwnd) == []


def test_reveal_keeps_trying_until_the_window_is_usable(desktop, monkeypatch) -> None:
    """A restored window is visible-but-unusable for a moment; one look is too few.

    This is the reported failure: the run found Telegram, revealed it once, looked
    while the shell was still composing it, and declared the window unreachable.
    """
    state, windows = desktop
    state.visible = False
    looks = {"count": 0}
    monkeypatch.setattr(windows, "REVEAL_POLL", 0.0)

    def settles(hwnd: int) -> bool:
        looks["count"] += 1
        return looks["count"] >= 3

    monkeypatch.setattr(windows, "is_usable", settles)

    assert windows.reveal_window(state.hwnd, timeout=1.0)
    assert looks["count"] >= 3
    assert state.visible  # the show really happened


def test_reveal_gives_up_instead_of_looping_forever(desktop, monkeypatch) -> None:
    state, windows = desktop
    state.visible = False
    monkeypatch.setattr(windows, "REVEAL_POLL", 0.0)
    monkeypatch.setattr(windows, "is_usable", lambda hwnd: False)

    started = time.monotonic()
    assert not windows.reveal_window(state.hwnd, timeout=0.2)
    assert time.monotonic() - started < 1.0


def test_a_cloaked_window_says_who_cloaked_it(desktop, monkeypatch) -> None:
    """The shell and the app cloak for different reasons, and only one is fixable."""
    state, windows = desktop

    monkeypatch.setattr(windows, "cloak_state", lambda hwnd: windows.CLOAK_SHELL)
    assert "another virtual desktop" in (windows.cloak_reason(state.hwnd) or "")
    assert "another virtual desktop" in windows.window_status(state.hwnd)
    assert windows.is_cloaked(state.hwnd)

    monkeypatch.setattr(windows, "cloak_state", lambda hwnd: windows.CLOAK_APP)
    assert windows.cloak_reason(state.hwnd) == "cloaked by the app itself"

    monkeypatch.setattr(windows, "cloak_state", lambda hwnd: 0)
    assert windows.cloak_reason(state.hwnd) is None
    assert not windows.is_cloaked(state.hwnd)


def test_a_window_not_focused_yet_is_not_called_unfocused(desktop, monkeypatch) -> None:
    """Before anything tries to focus it, "not foreground" is a fact, not a fault."""
    state, windows = desktop
    state.foreground = 9999

    assert "not foreground" in windows.window_status(state.hwnd)
    status = windows.window_status(state.hwnd, foreground=False)
    assert "not foreground" not in status
    assert status == "usable"
