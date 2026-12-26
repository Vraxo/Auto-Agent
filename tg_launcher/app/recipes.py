"""Registry of app recipes.

Each recipe is a module that exposes ``build_workflow() -> Workflow``. The
registry keeps only names and import paths, so listing recipes works on any OS
and adding an app means adding one entry plus one module — no changes to the
CLI.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

from tg_launcher.core.runner import RunReport

if TYPE_CHECKING:  # pragma: no cover - typing only
    from tg_launcher.launch.workflow import Workflow


@dataclass(frozen=True)
class RecipeInfo:
    """Where to find a recipe and what it does."""

    name: str
    description: str
    module: str


RECIPES: tuple[RecipeInfo, ...] = (
    RecipeInfo(
        name="telegram",
        description="Open Telegram, unlock it if needed, and use the first account",
        module="tg_launcher.telegram.recipe",
    ),
    RecipeInfo(
        name="rewards",
        description="Open a bot's page in Telegram and collect the reward it offers",
        module="tg_launcher.rewards.recipe",
    ),
)


def names() -> tuple[str, ...]:
    """All registered recipe names, in display order."""
    return tuple(recipe.name for recipe in RECIPES)


def get(name: str) -> RecipeInfo:
    """The recipe registered under ``name``."""
    for recipe in RECIPES:
        if recipe.name == name:
            return recipe
    raise KeyError(f"unknown recipe {name!r} (available: {', '.join(names())})")


def build(name: str) -> Workflow:
    """Import the recipe module and build a fresh workflow.

    Raises ``ImportError`` off Windows, where the recipe's platform modules do
    not exist.
    """
    module = importlib.import_module(get(name).module)
    return module.build_workflow()


def run(name: str, dry_run: bool = False) -> RunReport:
    """Build the recipe and run it."""
    return build(name).execute(dry_run=dry_run)


__all__ = ["RECIPES", "RecipeInfo", "build", "get", "names", "run"]
