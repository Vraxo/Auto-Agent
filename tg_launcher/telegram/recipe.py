"""The Telegram recipe: launch/focus, then unlock → menu → chevron → account.

With ``--chat``/``TG_CHAT`` one more step follows: find that chat by name and press
its ``Open`` button. When that chat is the reward bot (``TG_REWARDS_CHAT``, the
default), the run ends by collecting the reward its page is still offering.
"""

from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, cast

from tg_launcher.chats.steps import open_chat_step
from tg_launcher.core.config import Settings, get_settings
from tg_launcher.core.runner import RunReport, Step
from tg_launcher.launch.workflow import AppSpec, Workflow, click
from tg_launcher.rewards.steps import claim_rewards_step, is_rewards_chat
from tg_launcher.telegram.steps import CHEVRON_TARGET, MENU_TARGET, account_target
from tg_launcher.telegram.unlock import UNLOCK_STEP

if TYPE_CHECKING:  # pragma: no cover - typing only
    from tg_launcher.chats.steps import ChatClick

log = logging.getLogger(__name__)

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


def sign_in_steps(settings: Settings) -> list[Step]:
    """The steps that bring Telegram to an account and no further."""
    return [
        UNLOCK_STEP,
        click(MENU_TARGET, retries=1),
        click(CHEVRON_TARGET, retries=1),
        click(account_target(settings.account_index)),
    ]


def chat_steps(settings: Settings) -> list[Step]:
    """The step that opens the requested chat, or none when none was requested."""
    if not settings.chat:
        log.debug(
            "no chat requested: stopping after the account picker "
            "(drop --no-chat / set TG_CHAT to open one)"
        )
        return []
    return [
        open_chat_step(
            settings.chat,
            click=cast("ChatClick", settings.chat_click),
            button=settings.chat_button,
        )
    ]


def reward_steps(settings: Settings) -> list[Step]:
    """The step that collects the page's reward, when the run opened the bot.

    Collecting is what the run is for, so it is part of this workflow and not a
    separate one: open Telegram, reach the bot, take what it hands out. A run
    pointed at some other chat stops at the chat, because the page it would then
    be looking at is a conversation and not a list of rewards.
    """
    if not settings.chat:
        return []
    if not is_rewards_chat(settings.chat, settings.rewards_chat):
        log.debug(
            'chat "%s" is not the reward bot ("%s"): stopping after the chat',
            settings.chat,
            settings.rewards_chat,
        )
        return []
    return [claim_rewards_step()]


def build_workflow() -> Workflow:
    """A fresh workflow for one run (so steps cannot leak state between runs)."""
    settings = get_settings()
    steps = [*sign_in_steps(settings), *chat_steps(settings), *reward_steps(settings)]
    return Workflow(app=TELEGRAM, steps=steps)


def launch_telegram_report(dry_run: bool = False) -> RunReport:
    """Run the Telegram recipe and return the step-by-step report."""
    return build_workflow().execute(dry_run=dry_run)


def launch_telegram(dry_run: bool = False) -> bool:
    """Run the Telegram recipe and report whether it completed."""
    return launch_telegram_report(dry_run=dry_run).ok


if __name__ == "__main__":  # pragma: no cover - manual invocation
    from tg_launcher.app.cli import main

    raise SystemExit(main())
