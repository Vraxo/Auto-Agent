"""The lock-screen step of the Telegram recipe.

Kept apart from :mod:`tg_launcher.telegram_steps` so that the pure detectors
stay importable without pywin32/UIAutomation.
"""

from __future__ import annotations

import logging

from .config import get_settings
from .lockscreen import dump_telegram_uia, lock_screen_in_array, wait_and_unlock
from .runner import Context, StepResult
from .telegram_steps import is_main_ui_visible

log = logging.getLogger(__name__)

_OUTCOME_MESSAGES = {
    "unlocked": (True, "entered PIN, lock screen cleared"),
    "already_unlocked": (True, "already logged in (main UI visible)"),
    "pin_failed": (False, "PIN entered but lock screen still visible"),
    "foreground_failed": (False, "could not focus Telegram for PIN entry"),
}


def step_unlock_if_locked(ctx: Context) -> StepResult:
    """Unlock Telegram if it shows its local passcode screen."""
    if ctx.dry_run:
        from .capture import grab_client_rgb

        frame = grab_client_rgb(ctx.hwnd)
        if frame is None:
            return StepResult(False, "dry-run: no frame available")
        locked = lock_screen_in_array(frame)
        return StepResult(True, f"dry-run: lock screen {'detected' if locked else 'not detected'}")

    settings = get_settings()
    timeout = settings.unlock_timeout_after_launch if ctx.launched else settings.unlock_timeout_warm
    outcome = wait_and_unlock(ctx.hwnd, timeout=timeout, main_ui_detector=is_main_ui_visible)

    if outcome in _OUTCOME_MESSAGES:
        ok, message = _OUTCOME_MESSAGES[outcome]
        return StepResult(ok, message)

    if settings.debug:
        dump_telegram_uia(ctx.hwnd)
    return StepResult(True, "neither lock screen nor main UI recognized")
