"""The Telegram recipe: launch/focus, then unlock → menu → chevron → account."""

from __future__ import annotations

import os

from .runner import RunReport
from .telegram_steps import ACCOUNT_TARGET, CHEVRON_TARGET, MENU_TARGET
from .telegram_unlock import step_unlock_if_locked
from .workflow import AppSpec, Workflow, click, unlock

TELEGRAM = AppSpec(
    executable="Telegram.exe",
    launcher_name="Telegram",
    install_candidates=(
        os.path.join(os.environ.get("APPDATA", ""), "Telegram Desktop", "Telegram.exe"),
        r"C:\Program Files\Telegram Desktop\Telegram.exe",
        r"C:\Program Files (x86)\Telegram Desktop\Telegram.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Telegram Desktop", "Telegram.exe"),
    ),
    title_match=lambda title: (
        title == "Telegram" or (title.startswith("Telegram (") and title.endswith(")"))
    ),
)


def build_workflow() -> Workflow:
    """A fresh workflow for one run (so steps cannot leak state between runs)."""
    return Workflow(
        app=TELEGRAM,
        steps=[
            unlock("unlock", step_unlock_if_locked, required=False),
            click(MENU_TARGET, retries=1),
            click(CHEVRON_TARGET, retries=1),
            click(ACCOUNT_TARGET),
        ],
    )


def launch_telegram_report(dry_run: bool = False) -> RunReport:
    """Run the Telegram recipe and return the step-by-step report."""
    return build_workflow().execute(dry_run=dry_run)


def launch_telegram(dry_run: bool = False) -> bool:
    """Run the Telegram recipe and report whether it completed."""
    return launch_telegram_report(dry_run=dry_run).ok


if __name__ == "__main__":  # pragma: no cover - manual invocation
    from .cli import main

    raise SystemExit(main())
