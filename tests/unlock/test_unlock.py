"""The generic passcode-screen action, driven entirely through fake I/O."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pytest

from tg_launcher.core.config import configure
from tg_launcher.core.runner import Context
from tg_launcher.unlock import unlock
from tg_launcher.unlock.unlock import (
    ALREADY_UNLOCKED,
    FOREGROUND_FAILED,
    PIN_FAILED,
    UNKNOWN,
    UNLOCKED,
    PasscodeScreen,
    UnlockIO,
    enter_passcode,
    is_locked,
    unlock_step,
    wait_and_unlock,
)

LOCK_FRAME = np.full((40, 40, 3), 10, dtype=np.uint8)
READY_FRAME = np.full((40, 40, 3), 200, dtype=np.uint8)


def looks_locked(frame: np.ndarray) -> bool:
    return bool(frame is LOCK_FRAME)


def looks_ready(frame: np.ndarray) -> bool:
    return bool(frame is READY_FRAME)


SCREEN = PasscodeScreen(
    detector=looks_locked,
    uia_checks=(("EditControl", "Your passcode"),),
    main_ui_detector=looks_ready,
    verify_timeout=0.05,
)


@dataclass
class FakeIO:
    """In-memory UnlockIO for the passcode flow."""

    locked: bool = True
    foreground: bool = True
    focus_works: bool = True
    uia_locked: bool = False
    unlock_on_type: bool = True
    typed: list[str] = field(default_factory=list)
    sleeps: list[float] = field(default_factory=list)

    def grab(self, hwnd: int) -> np.ndarray | None:
        return LOCK_FRAME if self.locked else READY_FRAME

    def focus(self, hwnd: int) -> bool:
        self.foreground = self.focus_works
        return self.focus_works

    def is_foreground(self, hwnd: int) -> bool:
        return self.foreground

    def send_keys(self, hwnd: int, keys: str) -> None:
        self.typed.append(keys)
        self.uia_locked = False
        if self.unlock_on_type:
            self.locked = False

    def uia_present(self, hwnd: int, checks: unlock.UiaChecks) -> bool:
        return self.uia_locked and bool(checks)

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)

    def as_io(self) -> UnlockIO:
        return UnlockIO(
            grab=self.grab,
            focus=self.focus,
            is_foreground=self.is_foreground,
            send_keys=self.send_keys,
            uia_present=self.uia_present,
            sleep=self.sleep,
        )


@pytest.fixture(autouse=True)
def fast_polling():
    configure(poll_interval=0.001)


def test_is_locked_uses_the_frame_then_uia() -> None:
    fake = FakeIO()
    io = fake.as_io()
    assert is_locked(SCREEN, io, 1, LOCK_FRAME) is True
    assert is_locked(SCREEN, io, 1, READY_FRAME) is False

    fake.uia_locked = True
    assert is_locked(SCREEN, io, 1, READY_FRAME) is True

    # A screen with no UIA checks never asks UIAutomation anything.
    no_uia = PasscodeScreen(detector=looks_locked)
    assert is_locked(no_uia, io, 1, READY_FRAME) is False


def test_unlocks_when_locked() -> None:
    fake = FakeIO(locked=True)
    outcome = wait_and_unlock(1, 1.0, screen=SCREEN, io=fake.as_io(), passcode="1234")
    assert outcome == UNLOCKED
    assert fake.typed == ["1234{Enter}"]


def test_already_unlocked_needs_no_passcode() -> None:
    fake = FakeIO(locked=False)
    outcome = wait_and_unlock(1, 1.0, screen=SCREEN, io=fake.as_io(), passcode="1234")
    assert outcome == ALREADY_UNLOCKED
    assert fake.typed == []


def test_uia_only_lock_screen_is_unlocked() -> None:
    fake = FakeIO(locked=False, uia_locked=True)
    outcome = wait_and_unlock(1, 1.0, screen=SCREEN, io=fake.as_io(), passcode="1234")
    assert outcome == UNLOCKED
    assert fake.typed == ["1234{Enter}"]


def test_wrong_passcode_reports_failure() -> None:
    fake = FakeIO(locked=True, unlock_on_type=False)
    outcome = wait_and_unlock(1, 1.0, screen=SCREEN, io=fake.as_io(), passcode="0000")
    assert outcome == PIN_FAILED
    assert fake.typed == ["0000{Enter}"]


def test_unknown_when_no_screen_matches() -> None:
    fake = FakeIO(locked=False)
    screen = PasscodeScreen(detector=looks_locked)  # no main-UI detector
    outcome = wait_and_unlock(1, 0.02, screen=screen, io=fake.as_io(), passcode="1234")
    assert outcome == UNKNOWN
    assert fake.typed == []


def test_foreground_is_required_to_type() -> None:
    fake = FakeIO(locked=True, foreground=False, focus_works=False)
    outcome = enter_passcode(1, SCREEN, fake.as_io(), "1234")
    assert outcome == FOREGROUND_FAILED
    assert fake.typed == []


def test_focus_is_attempted_before_unlocking() -> None:
    fake = FakeIO(locked=True, foreground=False, focus_works=True)
    assert wait_and_unlock(1, 1.0, screen=SCREEN, io=fake.as_io(), passcode="1234") == UNLOCKED
    assert fake.typed == ["1234{Enter}"]


def test_unlock_step_reports_success() -> None:
    fake = FakeIO(locked=True)
    step = unlock_step("unlock", SCREEN, io=fake.as_io(), passcode="1234")
    result = step.fn(Context(hwnd=1))
    assert result.ok is True
    assert "entered passcode" in result.detail
    assert step.required is False


def test_unlock_step_reports_failure() -> None:
    fake = FakeIO(locked=True, unlock_on_type=False)
    step = unlock_step("unlock", SCREEN, io=fake.as_io(), passcode="1234")
    result = step.fn(Context(hwnd=1))
    assert result.ok is False
    assert "still visible" in result.detail
    assert result.fatal is True  # a locked app cannot be clicked through


def test_successful_outcomes_are_not_fatal() -> None:
    for locked in (True, False):
        step = unlock_step("unlock", SCREEN, io=FakeIO(locked=locked).as_io(), passcode="1234")
        result = step.fn(Context(hwnd=1))
        assert (result.ok, result.fatal) == (True, False)


def test_unlock_step_dry_run_detects_only() -> None:
    fake = FakeIO(locked=True)
    step = unlock_step("unlock", SCREEN, io=fake.as_io(), passcode="1234")
    result = step.fn(Context(hwnd=1, dry_run=True))
    assert result.ok is True
    assert "detected" in result.detail
    assert fake.typed == []


def test_unlock_step_uses_launch_timeout_when_launched(monkeypatch) -> None:
    configure(unlock_timeout_warm=1.5, unlock_timeout_after_launch=9.0)
    seen: list[float] = []

    def fake_wait(hwnd, timeout, **kwargs):
        seen.append(timeout)
        return UNLOCKED

    monkeypatch.setattr(unlock, "wait_and_unlock", fake_wait)
    step = unlock_step("unlock", SCREEN, io=FakeIO().as_io())

    step.fn(Context(hwnd=1, launched=False))
    step.fn(Context(hwnd=1, launched=True))
    unlock_step("unlock", SCREEN, io=FakeIO().as_io(), timeout=0.5).fn(
        Context(hwnd=1, launched=True)
    )
    assert seen == [1.5, 9.0, 0.5]


def test_unrecognized_screen_is_fatal(monkeypatch) -> None:
    """The bug this guards: reporting "ok" and then clicking blind."""
    calls: list[int] = []
    screen = PasscodeScreen(detector=lambda frame: False, on_unknown=calls.append)
    monkeypatch.setattr(unlock, "wait_and_unlock", lambda hwnd, timeout, **kwargs: UNKNOWN)
    step = unlock_step("unlock", screen, io=FakeIO().as_io())
    result = step.fn(Context(hwnd=7))

    assert result.ok is False
    assert result.fatal is True
    assert "neither the passcode screen nor the main UI" in result.detail
    assert "stopping" in result.detail
    assert calls == [7]  # the debug hook still saw the window


def test_successful_outcomes_come_with_a_sentence() -> None:
    """The unlock step logs prose on success, evidence at ``-v``."""
    from tg_launcher.unlock import unlock as unlock_module

    spoken = {
        code: outcome.sentence for code, outcome in unlock_module.OUTCOMES.items() if outcome.ok
    }
    assert spoken[unlock_module.UNLOCKED] == "Entered the passcode"
    assert spoken[unlock_module.ALREADY_UNLOCKED] == "Already unlocked"
