"""Diagnostics that explain a failed run (``--doctor``).

``check_window_state`` is what tells a user *why* the unlock step gave up, so it
is exercised against real detectors and synthetic frames. ``capture`` is a
Windows-only module, so these tests stub it (the same trick the debug module
needs).
"""

from __future__ import annotations

import sys
import types

import numpy as np
import pytest
from PIL import Image

import tg_launcher.desktop
from tg_launcher.app import doctor
from tg_launcher.core.config import configure
from tg_launcher.core.runner import Context
from tg_launcher.telegram.steps import ASSETS_DIR

CLIENT_WIDTH, CLIENT_HEIGHT = 900, 700


@pytest.fixture(autouse=True)
def fast_settings():
    configure(debug=False, poll_interval=0.001)


def stub_capture(monkeypatch, frames: list[np.ndarray | None]) -> None:
    """Serve ``frames`` from a fake ``tg_launcher.desktop.capture`` module."""
    module = types.ModuleType("tg_launcher.desktop.capture")
    served: list[int] = []

    def grab_client_rgb(hwnd, **_kwargs):
        frame = frames[min(len(served), len(frames) - 1)]
        served.append(hwnd)
        return frame

    module.grab_client_rgb = grab_client_rgb  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tg_launcher.desktop.capture", module)
    monkeypatch.setattr(tg_launcher.desktop, "capture", module, raising=False)


def stub_debug(monkeypatch) -> list[tuple[str, int]]:
    """Record the frames the debug module would save."""
    saved: list[tuple[str, int]] = []
    module = types.ModuleType("tg_launcher.desktop.debug")
    module.save_frame = lambda ctx, tag: saved.append((tag, ctx.hwnd))  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tg_launcher.desktop.debug", module)
    monkeypatch.setattr(tg_launcher.desktop, "debug", module, raising=False)
    return saved


def lock_frame() -> np.ndarray:
    accent = (80, 160, 245)
    frame = np.full((CLIENT_HEIGHT, CLIENT_WIDTH, 3), 30, dtype=np.uint8)
    frame[500:560, 200:520] = accent  # "Submit"
    frame[460:462, 200:520] = accent  # passcode underline
    frame[590:600, 240:340] = accent  # "Log out"
    return frame


def chat_list_frame() -> np.ndarray:
    frame = np.full((CLIENT_HEIGHT, CLIENT_WIDTH, 3), (40, 44, 52), dtype=np.uint8)
    menu = np.asarray(Image.open(ASSETS_DIR / "menu_button.png").convert("RGB"))
    frame[20 : 20 + menu.shape[0], 15 : 15 + menu.shape[1]] = menu
    return frame


def unknown_frame() -> np.ndarray:
    return np.full((CLIENT_HEIGHT, CLIENT_WIDTH, 3), 12, dtype=np.uint8)


def test_window_state_recognizes_the_passcode_screen(monkeypatch) -> None:
    stub_capture(monkeypatch, [lock_frame()])
    check = doctor.check_window_state(1)
    assert check.status == "ok"
    assert "passcode screen" in check.detail
    assert "900x700" in check.detail


def test_window_state_recognizes_the_main_ui(monkeypatch) -> None:
    stub_capture(monkeypatch, [chat_list_frame()])
    check = doctor.check_window_state(1)
    assert check.status == "ok"
    assert "main UI" in check.detail


def test_window_state_flags_an_unrecognized_window(monkeypatch) -> None:
    stub_capture(monkeypatch, [unknown_frame()])
    check = doctor.check_window_state(1)
    assert check.status == "warn"
    assert "unrecognized window" in check.detail
    assert "mean brightness 12" in check.detail
    assert "--debug" in check.detail


def test_window_state_explains_a_blank_frame(monkeypatch) -> None:
    stub_capture(monkeypatch, [np.zeros((CLIENT_HEIGHT, CLIENT_WIDTH, 3), dtype=np.uint8)])
    check = doctor.check_window_state(1)
    assert check.status == "warn"
    assert "blank frame" in check.detail
    assert "occluded" in check.detail


def test_window_state_survives_a_missing_frame(monkeypatch) -> None:
    stub_capture(monkeypatch, [None])
    check = doctor.check_window_state(1)
    assert check.status == "warn"
    assert "could not capture" in check.detail


def test_unrecognized_window_is_saved_in_debug_mode(monkeypatch) -> None:
    configure(debug=True)
    stub_capture(monkeypatch, [unknown_frame()])
    saved = stub_debug(monkeypatch)

    check = doctor.check_window_state(7)
    assert check.status == "warn"
    assert saved == [("doctor-unrecognized", 7)]


def test_nothing_is_saved_without_debug(monkeypatch) -> None:
    stub_capture(monkeypatch, [unknown_frame()])
    saved = stub_debug(monkeypatch)

    doctor.check_window_state(7)
    assert saved == []


def test_health_checks_render_and_map_to_exit_codes() -> None:
    assert doctor.Check("x", "ok", "fine").render() == "[ ok ] x: fine"
    assert doctor.Check("x", "warn", "hmm").render() == "[warn] x: hmm"
    assert doctor.Check("x", "error", "bad").render() == "[FAIL] x: bad"
    assert doctor.exit_code([doctor.Check("x", "ok", "")]) == 0
    assert doctor.exit_code([doctor.Check("x", "error", "")]) == 1


def test_run_checks_covers_settings_recipes_and_templates(monkeypatch) -> None:
    # The aggregator is what is under test; probing the real machine is not.
    monkeypatch.setattr(doctor, "check_telegram", list)
    monkeypatch.setattr(doctor, "check_dpi", lambda: doctor.Check("dpi awareness", "ok", "stubbed"))

    names = {check.name for check in doctor.run_checks()}
    assert {"settings", "recipes", "templates", "passcode"} <= names


def test_context_carries_the_window_handle() -> None:
    assert Context(hwnd=1).hwnd == 1
