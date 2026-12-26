"""Telegram's unlock step, assembled from the generic passcode-screen action.

Everything app-specific is in this one screen description: what the passcode
screen looks like, the UI Automation controls it exposes, and how to tell that
Telegram is ready for use.
"""

from __future__ import annotations

from tg_launcher.core.runner import Context, StepResult
from tg_launcher.telegram.steps import is_main_ui_visible
from tg_launcher.unlock.lockscreen import TELEGRAM_UIA_CHECKS, dump_uia_tree, lock_screen_in_array
from tg_launcher.unlock.unlock import PasscodeScreen, unlock_step


def diagnose_unknown_window(hwnd: int) -> None:
    """``--debug`` only: keep a screenshot and the UIA tree of an unknown window."""
    from types import SimpleNamespace

    from tg_launcher.core.config import get_settings

    if not get_settings().debug:
        return

    from tg_launcher.desktop.debug import save_frame

    save_frame(SimpleNamespace(hwnd=hwnd), "unlock-unknown")
    dump_uia_tree(hwnd)


TELEGRAM_SCREEN = PasscodeScreen(
    detector=lock_screen_in_array,
    uia_checks=TELEGRAM_UIA_CHECKS,
    main_ui_detector=is_main_ui_visible,
    on_unknown=diagnose_unknown_window,
)

#: The ready-made "unlock Telegram if it asks for the passcode" step.
UNLOCK_STEP = unlock_step("unlock", TELEGRAM_SCREEN, required=False)


def step_unlock_if_locked(ctx: Context) -> StepResult:
    """Back-compatible function form of :data:`UNLOCK_STEP`."""
    return UNLOCK_STEP.fn(ctx)


__all__ = ["TELEGRAM_SCREEN", "UNLOCK_STEP", "step_unlock_if_locked"]
