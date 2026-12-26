"""Cursor movement: instant by default, a glide only when asked for."""

from __future__ import annotations

import importlib
import sys

import fake_win32
import pytest


@pytest.fixture
def desktop(monkeypatch):
    """Install the fake win32 modules for one test."""
    fake = fake_win32.install()
    for name in fake_win32.DEPENDENT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield fake
    fake_win32.uninstall()


def mouse_module():
    """Re-import ``tg_launcher.desktop.mouse`` so it binds *this* test's fakes."""
    return importlib.import_module("tg_launcher.desktop.mouse")


def test_a_zero_duration_jumps_straight_there(desktop) -> None:
    mouse = mouse_module()

    mouse.smooth_move(300, 200, duration=0.0)

    assert desktop.moves == [(300, 200)]  # one SetCursorPos, no interpolation
    assert desktop.cursor == (300, 200)


def test_a_positive_duration_still_glides(desktop) -> None:
    mouse = mouse_module()

    mouse.smooth_move(300, 200, duration=0.05)

    assert len(desktop.moves) > 1  # interpolated
    assert desktop.moves[-1] == (300, 200)


def test_click_at_is_instant_by_default(desktop) -> None:
    mouse = mouse_module()

    mouse.smooth_click_at(120, 80)

    assert desktop.moves == [(120, 80)]
    assert desktop.clicks == [(120, 80)]


def test_click_at_can_be_asked_to_glide(desktop) -> None:
    mouse = mouse_module()

    mouse.smooth_click_at(120, 80, duration=0.04)

    assert len(desktop.moves) > 1
    assert desktop.clicks == [(120, 80)]
