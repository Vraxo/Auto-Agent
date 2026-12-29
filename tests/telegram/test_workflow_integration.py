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

from tg_launcher.core.config import configure, configure_chat
from tg_launcher.core.runner import Context, StepResult, run_steps
from tg_launcher.telegram import steps as tg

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


def add_account(frame: np.ndarray, top: int, avatar, *, selected: bool = False) -> None:
    """Draw one account row: 70 px avatar, name and phone to its right."""
    if selected:
        frame[top : top + 70, :] = 226  # Telegram's subtle "current account" fill
    frame[top : top + 70, 30:100] = avatar
    frame[top + 15 : top + 25, 130:300] = 60  # name
    frame[top + 45 : top + 55, 130:260] = 90  # phone


def switcher_frame(
    avatars=((200, 60, 60), (60, 140, 60), (60, 60, 200)), top: int = 160
) -> np.ndarray:
    """Switcher open: chevron flipped up, then one row per account."""
    frame = blank((250, 250, 250))
    paste(frame, asset("chevron_button.png")[::-1], 100, 60)
    frame[140, :] = 240  # divider under the drawer header
    for offset, avatar in enumerate(avatars):
        add_account(frame, top + 100 * offset, avatar, selected=offset == 0)
    return frame


def frames_in_click_order() -> list[np.ndarray]:
    """The three UI states the recipe must walk through, in order."""
    return [chat_list_frame(), drawer_frame(), switcher_frame()]


def test_workflow_walks_through_telegram(desktop, monkeypatch) -> None:
    configure(step_timeout=2.0, launch_timeout=1.0, poll_interval=0.01)
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    capture = importlib.import_module("tg_launcher.desktop.capture")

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
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")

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


def test_a_tray_hidden_window_is_revealed_and_the_run_goes_on(desktop, monkeypatch) -> None:
    """Minimized to the tray is a state, not a failure: show it and carry on."""
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    windows = importlib.import_module("tg_launcher.desktop.windows")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    monkeypatch.setattr(windows, "REVEAL_POLL", 0.0)
    desktop.visible = False  # hidden in the tray, reopenable

    ctx = workflow_module.ensure_app_ready(
        workflow_module.AppSpec(executable="Telegram.exe", launcher_name="Telegram"),
        timeout=1.0,
    )

    assert ctx is not None
    assert desktop.visible  # it was brought back, not left in the tray


def test_a_cloaked_window_says_why_and_what_to_do(desktop, monkeypatch, caplog) -> None:
    """A window on another virtual desktop cannot be reached; say so plainly.

    This is the run that used to die with "could not reveal Telegram window
    (cloaked, not foreground)" — a string that states a symptom, blames the
    foreground check the bootstrap had not attempted yet, and tells nobody that
    the app is simply on another desktop.
    """
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    windows = importlib.import_module("tg_launcher.desktop.windows")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    monkeypatch.setattr(windows, "cloak_state", lambda hwnd: windows.CLOAK_SHELL)
    monkeypatch.setattr(windows, "REVEAL_POLL", 0.0)
    monkeypatch.setattr(workflow_module, "_start_launcher", lambda spec: True)
    caplog.set_level("DEBUG", logger="tg_launcher.launch.workflow")

    ctx = workflow_module.ensure_app_ready(
        workflow_module.AppSpec(executable="Telegram.exe", launcher_name="Telegram"),
        timeout=0.2,
    )

    assert ctx is None
    assert "another virtual desktop" in caplog.text
    assert "switch to the desktop it is on" in caplog.text
    # The app was asked to bring its window back before giving up.
    assert "asking Telegram to bring its window back" in caplog.text


def test_dry_run_performs_no_clicks(desktop, monkeypatch) -> None:
    configure(step_timeout=1.0, poll_interval=0.01)
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    capture = importlib.import_module("tg_launcher.desktop.capture")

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
    """The shipped recipe: unlock with the PIN, walk to the account, open the chat."""
    from tg_launcher.core.config import DEFAULT_PASSCODE

    configure(step_timeout=2.5, launch_timeout=1.0, poll_interval=0.01, reward_timeout=0.3)
    automation.root = chat_tree()

    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    capture = importlib.import_module("tg_launcher.desktop.capture")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})

    frames = [lock_screen_frame(), chat_list_frame(), drawer_frame(), switcher_frame()]
    phase = {"value": 0}
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames[phase["value"]])

    def on_send_keys(text: str) -> None:
        phase["value"] = 1  # unlocking reveals the chat list

    automation.on_send_keys = on_send_keys
    desktop.on_click = lambda count: phase.__setitem__("value", min(1 + count, len(frames) - 1))

    telegram = importlib.import_module("tg_launcher.telegram.recipe")
    report = telegram.build_workflow().execute()

    assert report.ok, report.summary()
    assert automation.sent_keys == [f"{DEFAULT_PASSCODE}{{Enter}}"]
    # Three visual clicks plus the chat's Open button.
    assert len(desktop.clicks) == 4
    assert [outcome.name for outcome in report.outcomes] == [
        "unlock",
        "menu",
        "chevron",
        "first_account",
        'open_chat "Baraye Azadi App"',
        "claim_rewards",
    ]
    # The chat list is not a reward page, so collecting reports itself as skipped
    # and the run it belongs to still stands: the walk to the chat is not undone by
    # a page that never rendered cards.
    assert report.outcomes[-1].status == "skipped"
    assert report.ok, report.summary()

    # Clicks jump instead of gliding: every click's position was placed in a single
    # move, with no interpolated steps in between. The wheel places the cursor too
    # once the page is scrolled, so moves can outnumber clicks.
    assert len(desktop.clicks) == 4
    for point in desktop.clicks:
        assert point in desktop.moves

    # The last click is the pill inside the chat row, not the row.
    origin_x, origin_y = desktop.origin
    last_x, last_y = desktop.clicks[-1]
    assert 380 <= last_x - origin_x <= 450
    assert 944 <= last_y - origin_y <= 966


def test_glide_can_be_restored(desktop, automation, monkeypatch) -> None:
    """TG_CLICK_DURATION brings the eased cursor movement back."""
    from tg_launcher.core.config import DEFAULT_PASSCODE
    from tg_launcher.core.config import configure as set_settings_overrides

    # The chat step has its own coverage; this test is about cursor movement.
    configure(step_timeout=2.5, launch_timeout=1.0, poll_interval=0.01)
    configure_chat(None)
    set_settings_overrides(click_duration=0.03, click_settle=0.0)

    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    capture = importlib.import_module("tg_launcher.desktop.capture")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})

    frames = [lock_screen_frame(), chat_list_frame(), drawer_frame(), switcher_frame()]
    phase = {"value": 0}
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames[phase["value"]])
    automation.on_send_keys = lambda text: phase.__setitem__("value", 1)
    desktop.on_click = lambda count: phase.__setitem__("value", min(1 + count, len(frames) - 1))

    telegram = importlib.import_module("tg_launcher.telegram.recipe")
    report = telegram.build_workflow().execute()

    assert report.ok, report.summary()
    assert DEFAULT_PASSCODE in automation.sent_keys[0]
    assert len(desktop.moves) > len(desktop.clicks)  # glide restored: interpolation


def test_unrecognized_window_stops_the_recipe(desktop, automation, monkeypatch) -> None:
    """Neither screen recognized: stop instead of clicking blind.

    This is the "an update dialog / a login screen we do not know" case. The
    unlock step used to report success here and the recipe went on to click the
    menu button on whatever happened to be on screen.
    """
    configure(step_timeout=1.0, launch_timeout=1.0, poll_interval=0.01, unlock_timeout_warm=0.05)

    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    capture = importlib.import_module("tg_launcher.desktop.capture")
    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    # A dark window that is neither the passcode screen nor the chat list.
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: blank((12, 12, 12)))

    telegram = importlib.import_module("tg_launcher.telegram.recipe")
    report = telegram.build_workflow().execute()

    assert report.ok is False
    assert [outcome.name for outcome in report.outcomes] == ["unlock"]
    assert report.outcomes[0].status == "failed"
    assert "stopping" in report.outcomes[0].detail
    assert automation.sent_keys == []  # nothing typed into an unknown window
    assert desktop.clicks == []  # and nothing clicked


def run_account_step(
    desktop, monkeypatch, frame: np.ndarray, index: int = 1
) -> tuple[list, np.ndarray]:
    """Click the account row of ``frame`` through the real target and return clicks."""
    configure(step_timeout=1.0, poll_interval=0.01)
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    capture = importlib.import_module("tg_launcher.desktop.capture")

    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frame)

    ctx = workflow_module.ensure_app_ready(
        workflow_module.AppSpec(
            executable="Telegram.exe",
            launcher_name="Telegram",
            title_match=lambda title: title == "Telegram",
        ),
        timeout=1.0,
    )
    assert ctx is not None
    # The account target is anchored on the chevron click, as in the real recipe.
    chevron_h, chevron_w = asset("chevron_button.png").shape[:2]
    ctx.last_click = (100 + chevron_w // 2, 60 + chevron_h // 2)

    step = importlib.import_module("tg_launcher.launch.workflow").click(tg.account_target(index))
    report = run_steps(ctx, [step])
    assert report.ok, report.summary()
    origin_x, origin_y = desktop.origin
    return [(x - origin_x, y - origin_y) for x, y in desktop.clicks], frame


def test_account_step_opens_the_first_of_several_accounts(desktop, monkeypatch) -> None:
    """The reported bug: the second account was opened instead of the first."""
    clicks, _frame = run_account_step(desktop, monkeypatch, switcher_frame())
    ((cx, cy),) = clicks
    assert 30 <= cx <= 100, clicks  # on the first avatar
    assert 160 <= cy <= 230, clicks  # ...of the first row, not the second


def photo_avatar(size: int = 70) -> np.ndarray:
    """A photo-like avatar: patches of light and dark, not one solid blob."""
    avatar = np.full((size, size, 3), 210, dtype=np.uint8)
    avatar[::7] = 60
    avatar[:, ::7] = 60
    avatar[0:20, 0:20] = 250
    return avatar


def test_account_step_keeps_a_row_whose_avatar_is_a_photo(desktop, monkeypatch) -> None:
    """A photo avatar used to hide its row, shifting the click to account 2."""
    frame = switcher_frame(avatars=(photo_avatar(), (60, 140, 60), (60, 60, 200)))
    clicks, _frame = run_account_step(desktop, monkeypatch, frame)
    ((cx, cy),) = clicks
    assert 30 <= cx <= 100, clicks  # on the first avatar
    assert 160 <= cy <= 230, clicks  # the first row, not the second


def test_account_step_can_pick_another_row(desktop, monkeypatch) -> None:
    clicks, _frame = run_account_step(desktop, monkeypatch, switcher_frame(), index=2)
    ((_cx, cy),) = clicks
    assert 260 <= cy <= 330, clicks  # the second row


def test_account_step_skips_the_selected_row_highlight(desktop, monkeypatch) -> None:
    """The active account row is a subtle full-width band: it is still row 1."""
    clicks, _frame = run_account_step(desktop, monkeypatch, switcher_frame())
    ((_cx, cy),) = clicks
    assert 160 <= cy <= 230, clicks


def chat_tree() -> fake_uiautomation.FakeControl:
    """The chat list from the screenshot, as the accessibility tree exposes it."""
    return fake_uiautomation.window(
        children=[
            fake_uiautomation.control(
                "Chats",
                kind="ListControl",
                bounds=fake_uiautomation.rect(116, 900, 444, 400),
                children=[
                    fake_uiautomation.control(
                        "Baraye Azadi App",
                        kind="ListItemControl",
                        bounds=fake_uiautomation.rect(116, 960, 444, 64),
                        children=[
                            fake_uiautomation.control(
                                "Open",
                                kind="ButtonControl",
                                bounds=fake_uiautomation.rect(480, 994, 70, 22),
                            )
                        ],
                    ),
                    fake_uiautomation.control(
                        "PishikVPN Bot",
                        kind="ListItemControl",
                        bounds=fake_uiautomation.rect(116, 1024, 444, 64),
                    ),
                ],
            )
        ]
    )


def test_chat_step_runs_after_the_account_picker(desktop, monkeypatch, automation) -> None:
    """The whole recipe, ending with the row's Open button instead of the row."""
    configure(step_timeout=2.0, launch_timeout=1.0, poll_interval=0.01)
    automation.root = chat_tree()
    workflow_module = importlib.import_module("tg_launcher.launch.workflow")
    chat_steps = importlib.import_module("tg_launcher.chats.steps")
    capture = importlib.import_module("tg_launcher.desktop.capture")

    monkeypatch.setattr(workflow_module, "is_running", lambda executable: True)
    monkeypatch.setattr(workflow_module, "get_pids", lambda executable, **kwargs: {desktop.pid})

    frames = frames_in_click_order()
    state = {"phase": 0}
    monkeypatch.setattr(capture, "grab_client_rgb", lambda hwnd, **kwargs: frames[state["phase"]])
    desktop.on_click = lambda count: state.__setitem__("phase", min(count, len(frames) - 1))

    workflow = workflow_module.Workflow(
        app=workflow_module.AppSpec(
            executable="Telegram.exe",
            launcher_name="Telegram",
            title_match=lambda title: title == "Telegram",
        ),
        steps=[
            workflow_module.unlock(
                "unlock", lambda ctx: StepResult(True, "assumed unlocked"), required=False
            ),
            workflow_module.click(tg.MENU_TARGET),
            workflow_module.click(tg.CHEVRON_TARGET),
            workflow_module.click(tg.ACCOUNT_TARGET),
            chat_steps.open_chat_step("Baraye Azadi App"),
        ],
    )

    report = workflow.execute()

    assert report.ok, report.summary()
    assert [outcome.status for outcome in report.outcomes] == ["ok"] * 5
    assert len(desktop.clicks) == 4

    origin_x, origin_y = desktop.origin
    last = desktop.clicks[-1]
    client = (last[0] - origin_x, last[1] - origin_y)
    # The pill, in client coordinates: not the row, not the avatar, not the title.
    assert 380 <= client[0] <= 450, client
    assert 944 <= client[1] <= 966, client
