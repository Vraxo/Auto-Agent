"""Telegram's unlock step, assembled from the generic passcode-screen action.

Everything app-specific is in this one screen description: what the passcode
screen looks like, the UI Automation controls it exposes, and how to tell that
Telegram is ready for use.
"""

from __future__ import annotations

from .lockscreen import TELEGRAM_UIA_CHECKS, dump_uia_tree, lock_screen_in_array
from .runner import Context, StepResult
from .telegram_steps import is_main_ui_visible
from .unlock import PasscodeScreen, unlock_step

TELEGRAM_SCREEN = PasscodeScreen(
    detector=lock_screen_in_array,
    uia_checks=TELEGRAM_UIA_CHECKS,
    main_ui_detector=is_main_ui_visible,
    on_unknown=dump_uia_tree,
)

#: The ready-made "unlock Telegram if it asks for the passcode" step.
UNLOCK_STEP = unlock_step("unlock", TELEGRAM_SCREEN, required=False)


def step_unlock_if_locked(ctx: Context) -> StepResult:
    """Back-compatible function form of :data:`UNLOCK_STEP`."""
    return UNLOCK_STEP.fn(ctx)


__all__ = ["TELEGRAM_SCREEN", "UNLOCK_STEP", "step_unlock_if_locked"]
