"""The Telegram recipe: launch/focus, then unlock → menu → chevron → account."""

import os

from .telegram_steps import (
    ACCOUNT_TARGET,
    CHEVRON_TARGET,
    MENU_TARGET,
    step_unlock_if_locked,
)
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
    title_match=lambda t: t == "Telegram" or (t.startswith("Telegram (") and t.endswith(")")),
)

WORKFLOW = Workflow(
    app=TELEGRAM,
    steps=[
        unlock("unlock", step_unlock_if_locked, required=False),
        click(MENU_TARGET),
        click(CHEVRON_TARGET),
        click(ACCOUNT_TARGET),
    ],
)


def launch_telegram() -> bool:
    """Run the Telegram recipe and report whether it completed."""
    return WORKFLOW.run()


if __name__ == "__main__":
    launch_telegram()