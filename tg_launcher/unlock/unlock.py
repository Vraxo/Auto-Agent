"""A generic "clear a local passcode screen" action.

The flow is app-agnostic: poll for either the passcode screen or the main UI,
type the passcode, then verify the screen cleared. What differs per app is
*recognized* by a :class:`PasscodeScreen` (how the screen looks, which UI
Automation controls it exposes, what "unlocked" looks like), and *performed*
through an :class:`UnlockIO` (grab, focus, type) — Windows by default, anything
in tests.

This module stays free of Windows imports so the logic is testable anywhere.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from tg_launcher.core.config import get_settings
from tg_launcher.core.detectors import lock_screen_in_array
from tg_launcher.core.runner import Context, Step, StepResult

log = logging.getLogger(__name__)

FramePredicate = Callable[[np.ndarray], bool]
#: ``(control type, control name)`` pairs that identify the passcode screen.
UiaChecks = tuple[tuple[str, str], ...]

# Outcome codes returned by :func:`wait_and_unlock`.
UNLOCKED = "unlocked"
ALREADY_UNLOCKED = "already_unlocked"
PIN_FAILED = "pin_failed"
FOREGROUND_FAILED = "foreground_failed"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class PasscodeScreen:
    """How to recognize and dismiss one app's local passcode screen."""

    #: Visual test for the passcode screen.
    detector: FramePredicate = lock_screen_in_array
    #: UI Automation controls that only exist on the passcode screen.
    uia_checks: UiaChecks = ()
    #: Visual test for "the app is usable" so no passcode is needed.
    main_ui_detector: FramePredicate | None = None
    #: How long to wait for the screen to clear after typing the passcode.
    verify_timeout: float = 2.0
    #: Callback for debugging when neither screen is recognized (e.g. UIA dump).
    on_unknown: Callable[[int], None] | None = None

    def looks_ready(self, frame: np.ndarray | None) -> bool:
        """True if the frame shows the app's normal UI."""
        return (
            frame is not None
            and self.main_ui_detector is not None
            and bool(self.main_ui_detector(frame))
        )


@dataclass(frozen=True)
class UnlockIO:
    """The handful of operations unlocking needs, so it can run anywhere."""

    grab: Callable[[int], np.ndarray | None]
    focus: Callable[[int], bool]
    is_foreground: Callable[[int], bool]
    send_keys: Callable[[int, str], None]
    uia_present: Callable[[int, UiaChecks], bool]
    sleep: Callable[[float], None] = field(default=time.sleep)


def default_io() -> UnlockIO:
    """The Windows implementation (imported lazily to keep this module portable)."""
    from tg_launcher.unlock.lockscreen import windows_io

    return windows_io()


def _ensure_foreground(hwnd: int, io: UnlockIO) -> bool:
    return io.is_foreground(hwnd) or io.focus(hwnd)


def is_locked(screen: PasscodeScreen, io: UnlockIO, hwnd: int, frame: np.ndarray | None) -> bool:
    """True if the frame or the UI Automation tree shows the passcode screen."""
    if frame is not None and screen.detector(frame):
        return True
    return bool(screen.uia_checks) and io.uia_present(hwnd, screen.uia_checks)


def enter_passcode(
    hwnd: int,
    screen: PasscodeScreen,
    io: UnlockIO,
    passcode: str,
    verify_timeout: float | None = None,
) -> str:
    """Type the passcode, press Enter, and verify the screen disappeared."""
    if not _ensure_foreground(hwnd, io):
        return FOREGROUND_FAILED

    io.send_keys(hwnd, f"{passcode}{{Enter}}")

    timeout = screen.verify_timeout if verify_timeout is None else verify_timeout
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        frame = io.grab(hwnd)
        if frame is not None and not is_locked(screen, io, hwnd, frame):
            return UNLOCKED
        io.sleep(get_settings().poll_interval)
    return PIN_FAILED


def wait_and_unlock(
    hwnd: int,
    timeout: float,
    *,
    screen: PasscodeScreen,
    io: UnlockIO | None = None,
    passcode: str | None = None,
    poll: float | None = None,
) -> str:
    """Poll until the passcode screen or the main UI is found, then unlock.

    Returns one of :data:`UNLOCKED`, :data:`ALREADY_UNLOCKED`,
    :data:`PIN_FAILED`, :data:`FOREGROUND_FAILED` or :data:`UNKNOWN`.
    """
    io = default_io() if io is None else io
    passcode = get_settings().passcode if passcode is None else passcode
    poll = get_settings().poll_interval if poll is None else poll
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        # Focus only when needed: focusing taps Alt, which would close menus.
        if not _ensure_foreground(hwnd, io):
            io.sleep(0.1)
            continue

        frame = io.grab(hwnd)
        if is_locked(screen, io, hwnd, frame):
            log.debug("passcode screen detected")
            return enter_passcode(hwnd, screen, io, passcode)
        if screen.looks_ready(frame):
            return ALREADY_UNLOCKED

        io.sleep(poll)

    return UNKNOWN


@dataclass(frozen=True)
class UnlockOutcome:
    """How to report one :func:`wait_and_unlock` result."""

    ok: bool
    message: str = ""
    #: Whether the rest of the recipe is pointless after this result.
    fatal: bool = False
    #: The log sentence for a success, e.g. ``Entered the passcode``.
    sentence: str = ""


#: Outcome code -> report. ``UNKNOWN`` is reported by the step itself.
OUTCOMES: dict[str, UnlockOutcome] = {
    UNLOCKED: UnlockOutcome(
        True, "entered passcode, lock screen cleared", sentence="Entered the passcode"
    ),
    ALREADY_UNLOCKED: UnlockOutcome(
        True, "already unlocked (main UI visible)", sentence="Already unlocked"
    ),
    # The app is visibly locked: clicking the menu next could only go wrong.
    PIN_FAILED: UnlockOutcome(
        False, "passcode typed but the lock screen is still visible — check TG_PASSCODE", True
    ),
    # Clicking can still bring the window forward, so let the recipe continue.
    FOREGROUND_FAILED: UnlockOutcome(False, "could not bring the window forward to unlock it"),
}

#: Reported when the window matched neither screen: never a success.
UNKNOWN_DETAIL = (
    "neither the passcode screen nor the main UI was recognized in {seconds:.0f}s — "
    "stopping instead of clicking blind (run with --debug for a screenshot of the window)"
)


def unlock_step(
    name: str,
    screen: PasscodeScreen,
    *,
    required: bool = False,
    timeout: float | None = None,
    timeout_after_launch: float | None = None,
    passcode: str | None = None,
    io: UnlockIO | None = None,
    retries: int = 0,
) -> Step:
    """Build a "unlock this app if it is locked" workflow step."""

    def fn(ctx: Context) -> StepResult:
        settings = get_settings()

        if ctx.dry_run:
            io_ = default_io() if io is None else io
            frame = io_.grab(ctx.hwnd)
            if frame is None:
                return StepResult(False, "dry-run: no frame available")
            locked = bool(screen.detector(frame))
            return StepResult(
                True,
                f"dry-run: passcode screen {'detected' if locked else 'not detected'}",
                sentence=(
                    "Dry run: the passcode screen is up"
                    if locked
                    else "Dry run: no passcode screen"
                ),
            )

        if timeout is not None:
            effective = timeout
        elif ctx.launched:
            effective = (
                settings.unlock_timeout_after_launch
                if timeout_after_launch is None
                else timeout_after_launch
            )
        else:
            effective = settings.unlock_timeout_warm

        outcome = wait_and_unlock(ctx.hwnd, effective, screen=screen, io=io, passcode=passcode)
        known = OUTCOMES.get(outcome)
        if known is not None:
            return StepResult(known.ok, known.message, fatal=known.fatal, sentence=known.sentence)

        # Nothing matched: we do not know what is on screen, so do not guess.
        if screen.on_unknown is not None:
            screen.on_unknown(ctx.hwnd)
        return StepResult(False, UNKNOWN_DETAIL.format(seconds=effective), fatal=True)

    return Step(name, fn, required=required, retries=retries)


__all__ = [
    "ALREADY_UNLOCKED",
    "FOREGROUND_FAILED",
    "OUTCOMES",
    "PIN_FAILED",
    "UNKNOWN",
    "UNKNOWN_DETAIL",
    "UNLOCKED",
    "PasscodeScreen",
    "UnlockIO",
    "UnlockOutcome",
    "default_io",
    "enter_passcode",
    "is_locked",
    "unlock_step",
    "wait_and_unlock",
]
