"""Tests for finding an app's *other* windows.

An app may put part of itself in a window of its own: Telegram gives a bot's
mini-app one, with the chat left behind in the window it was opened from. The
reward step needs to know that window exists, and needs it to be a window it can
actually read.
"""

from __future__ import annotations

import importlib
import sys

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
