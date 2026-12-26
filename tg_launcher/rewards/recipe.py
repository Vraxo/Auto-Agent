"""The rewards recipe: reach the bot's page, then collect what it hands out.

It is the Telegram recipe plus one step, because collecting a reward means
getting to the page first. Keeping it a recipe of its own rather than a flag on
the Telegram one is what makes the run say what it is for: ``--app rewards``
exists to collect, so the collecting step is part of it and not an afterthought.
"""

from __future__ import annotations

import logging

from tg_launcher.core.config import get_settings
from tg_launcher.core.runner import RunReport
from tg_launcher.launch.workflow import Workflow
from tg_launcher.rewards.steps import claim_rewards_step
from tg_launcher.telegram.recipe import TELEGRAM, chat_steps, sign_in_steps

log = logging.getLogger(__name__)


def build_workflow() -> Workflow:
    """A fresh rewards workflow for one run."""
    settings = get_settings()
    steps = [*sign_in_steps(settings), *chat_steps(settings), claim_rewards_step()]
    return Workflow(app=TELEGRAM, steps=steps)


def collect_report(dry_run: bool = False) -> RunReport:
    """Run the rewards recipe and return the step-by-step report."""
    return build_workflow().execute(dry_run=dry_run)


def collect(dry_run: bool = False) -> bool:
    """Run the rewards recipe and report whether it completed."""
    return collect_report(dry_run=dry_run).ok


__all__ = ["build_workflow", "collect", "collect_report"]
