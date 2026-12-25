"""End-to-end workflow test against a fake Windows desktop.

Everything here is the real code — ``ensure_app_ready``, ``run_steps``, the
declarative click steps, template matching against the shipped assets and the
cursor/click plumbing — with pywin32 replaced by an in-memory desktop and the
screen replaced by a sequence of synthetic Telegram frames.
"""

from __future__ import annotations

import importlib
import sys

import fake_uiautomation
import fake_win32
import numpy as np
import pytest
from PIL import Image

from tg_launcher import telegram_steps as tg
from tg_launcher.config import configure
from tg_launcher.runner import Context, StepResult, run_steps

CLIENT_WIDTH, CLIENT_HEIGHT = 900, 700


@pytest.fixture
def desktop(monkeypatch):
    """Install the fake win32 modules for the duration of one test."""
    fake = fake_win32.install()
    # A recipe imported earlier (on Windows, by another test) would keep using the
    # real pywin32 objects, so drop those modules and import them again here.
    for name in fake_win32.DEPENDENT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield fake
    fake_win32.uninstall()


def asset(name: str) -> np.ndarray:
    return np.asarray(Image.open(tg.ASSETS_DIR / name).convert("RGB"))


def blank(color: tuple[int, int, int] = (40, 44, 52)) -> np.ndarray:
    return np.full((CLIENT_HEIGHT, CLIENT_WIDTH, 3), color, dtype=np.uint8)


def paste(frame: np.ndarray, image: np.ndarray, left: int, top: int) -> None:
    frame[top : top + image.shape[0], left : left + image.shape[1]] = image


def chat_list_frame() -> np.ndarray:
    frame = blank()
    paste(frame, asset("menu_button.png"), 15, 20)
    return frame


def drawer_frame() -> np.ndarray:
    """Drawer open: the chevron points down, i.e. the switcher is closed."""
    frame = blank()
    paste(frame, asset("chevron_button.png"), 100, 60)
    return frame


def switcher_frame() -> np.ndarray:
    """Switcher open: chevron flipped up, plus the first account row."""
    frame = blank((250, 250, 250))
    paste(frame, asset("chevron_button.png")[::-1], 100, 60)
    frame[140, :] = 240  # divider under the drawer header
    frame[160:230, 30:100] = (200, 60, 60)  # first account avatar
    frame[175:185, 130:300] = 60
    return frame


def frames_in_click_order() -> list[np.ndarray]:
    """The three UI states the recipe must walk through, in order."""
    return [chat_list_frame(), drawer_frame(), switcher_frame()]


def test_workflow_walks_through_telegram(desktop, monkeypatch) -> None:
    configure(step_timeout=2.0, launch_timeout=1.0, poll_interval=0.01)
    workflow_module = importlib.import_module("tg_launcher.workflow")
    capture = importlib.import_module("tg_launcher.capture")

    # The app is already running and owns one window.
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})

    frames = frames_in_click_order()
    state = {"phase": 0}
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames[state["phase"]])
    desktop.on_click = lambda count: state.__setitem__("phase", min(count, len(frames) - 1))

    def fake_unlock(ctx: Context) -> StepResult:
        return StepResult(True, "assumed unlocked")

    workflow = workflow_module.Workflow(
        app=workflow_module.AppSpec(
            executable="Telegram.exe",
            launcher_name="Telegram",
            title_match=lambda title: title == "Telegram",
        ),
        steps=[
            workflow_module.unlock("unlock", fake_unlock, required=False),
            workflow_module.click(tg.MENU_TARGET),
            workflow_module.click(tg.CHEVRON_TARGET),
            workflow_module.click(tg.ACCOUNT_TARGET),
        ],
    )

    report = workflow.execute()

    assert report.ok, report.summary()
    assert [outcome.status for outcome in report.outcomes] == [
        "ok",
        "ok",
        "ok",
        "ok",
    ]

    # Three real clicks, converted from client space to screen space.
    assert len(desktop.clicks) == 3
    origin_x, origin_y = desktop.origin
    client_clicks = [(x - origin_x, y - origin_y) for x, y in desktop.clicks]

    def inside(point: tuple[int, int], box: tuple[int, int, int, int]) -> bool:
        return box[0] <= point[0] <= box[2] and box[1] <= point[1] <= box[3]

    menu_w, menu_h = asset("menu_button.png").shape[:2]
    chevron_w, chevron_h = asset("chevron_button.png").shape[:2]
    assert inside(client_clicks[0], (15, 20, 15 + menu_w, 20 + menu_h)), client_clicks
    assert inside(client_clicks[1], (100, 60, 100 + chevron_w, 60 + chevron_h)), client_clicks
    assert inside(client_clicks[2], (30, 160, 100, 230)), client_clicks  # the avatar


def test_ensure_app_ready_reports_launch_state(desktop, monkeypatch) -> None:
    workflow_module = importlib.import_module("tg_launcher.workflow")

    monkeypatch.setattr(workflow_module, "is_running", lambda executable: False)

    started: list[str] = []

    def fake_start(spec) -> bool:
        started.append(spec.launcher_name)
        return True

    monkeypatch.setattr(workflow_module, "_start_launcher", fake_start)
    monkeypatch.setattr(
        workflow_module,
        "wait_for_window",
        lambda finder, timeout=12.0, poll=0.1: desktop.hwnd,
    )

    ctx = workflow_module.ensure_app_ready(
        workflow_module.AppSpec(executable="Telegram.exe", launcher_name="Telegram"),
        timeout=1.0,
    )

    assert ctx is not None
    assert ctx.hwnd == desktop.hwnd
    assert ctx.launched is True
    assert started == ["Telegram"]


def test_ensure_app_ready_fails_for_unusable_window(desktop, monkeypatch) -> None:
    workflow_module = importlib.import_module("tg_launcher.workflow")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    desktop.visible = False  # a tray-hidden window that cannot be revealed

    ctx = workflow_module.ensure_app_ready(
        workflow_module.AppSpec(executable="Telegram.exe", launcher_name="Telegram"),
        timeout=0.2,
    )
    assert ctx is None


def test_dry_run_performs_no_clicks(desktop, monkeypatch) -> None:
    configure(step_timeout=1.0, poll_interval=0.01)
    workflow_module = importlib.import_module("tg_launcher.workflow")
    capture = importlib.import_module("tg_launcher.capture")

    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: chat_list_frame())

    ctx = workflow_module.ensure_app_ready(
        workflow_module.AppSpec(executable="Telegram.exe", launcher_name="Telegram"),
        timeout=1.0,
        dry_run=True,
    )
    assert ctx is not None

    report = run_steps(ctx, [workflow_module.click(tg.MENU_TARGET)])
    assert report.ok is True
    assert desktop.clicks == []  # nothing was actually clicked, but the flow continued
    assert ctx.last_click is not None


@pytest.fixture
def automation(monkeypatch):
    """Install the fake uiautomation module for the duration of one test."""
    state = fake_uiautomation.install()
    for name in fake_uiautomation.DEPENDENT_MODULES:
        monkeypatch.delitem(sys.modules, name, raising=False)
    yield state
    fake_uiautomation.uninstall()


def lock_screen_frame() -> np.ndarray:
    """A synthesized Telegram passcode screen."""
    accent = (80, 160, 245)
    frame = np.full((CLIENT_HEIGHT, CLIENT_WIDTH, 3), 30, dtype=np.uint8)
    frame[500:560, 200:520] = accent  # "Submit"
    frame[460:462, 200:520] = accent  # passcode underline
    frame[590:600, 240:340] = accent  # "Log out"
    return frame


def test_full_telegram_recipe_includes_unlock(desktop, automation, monkeypatch) -> None:
    """The shipped recipe: unlock with the PIN, then walk to the account row."""
    from tg_launcher.config import DEFAULT_PASSCODE

    configure(step_timeout=2.5, launch_timeout=1.0, poll_interval=0.01)

    workflow_module = importlib.import_module("tg_launcher.workflow")
    capture = importlib.import_module("tg_launcher.capture")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})

    frames = [lock_screen_frame(), chat_list_frame(), drawer_frame(), switcher_frame()]
    phase = {"value": 0}
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames[phase["value"]])

    def on_send_keys(text: str) -> None:
        phase["value"] = 1  # unlocking reveals the chat list

    automation.on_send_keys = on_send_keys
    desktop.on_click = lambda count: phase.__setitem__("value", min(1 + count, len(frames) - 1))

    telegram = importlib.import_module("tg_launcher.telegram")
    report = telegram.build_workflow().execute()

    assert report.ok, report.summary()
    assert automation.sent_keys == [f"{DEFAULT_PASSCODE}{{Enter}}"]
    assert len(desktop.clicks) == 3
    assert [outcome.name for outcome in report.outcomes] == [
        "unlock",
        "menu",
        "chevron",
        "first_account",
    ]


def test_unrecognized_window_stops_the_recipe(desktop, automation, monkeypatch) -> None:
    """Neither screen recognized: stop instead of clicking blind.

    This is the "an update dialog / a login screen we do not know" case. The
    unlock step used to report success here and the recipe went on to click the
    menu button on whatever happened to be on screen.
    """
    configure(step_timeout=1.0, launch_timeout=1.0, poll_interval=0.01, unlock_timeout_warm=0.05)

    workflow_module = importlib.import_module("tg_launcher.workflow")
    capture = importlib.import_module("tg_launcher.capture")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    # A dark window that is neither the passcode screen nor the chat list.
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: blank((12, 12, 12)))

    telegram = importlib.import_module("tg_launcher.telegram")
    report = telegram.build_workflow().execute()

    assert report.ok is False
    assert [outcome.name for outcome in report.outcomes] == ["unlock"]
    assert report.outcomes[0].status == "failed"
    assert "stopping" in report.outcomes[0].detail
    assert automation.sent_keys == []  # nothing typed into an unknown window
    assert desktop.clicks == []  # and nothing clicked
