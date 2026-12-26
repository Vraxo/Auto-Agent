"""The recipe registry and the CLI surface it enables."""

from __future__ import annotations

import sys

import pytest

from tg_launcher.app import recipes
from tg_launcher.app.cli import EXIT_OK, EXIT_UNSUPPORTED, build_parser, main


def test_telegram_is_registered() -> None:
    assert "telegram" in recipes.names()
    info = recipes.get("telegram")
    assert info.module == "tg_launcher.telegram.recipe"
    assert info.description


def test_unknown_recipe_raises_with_a_helpful_message() -> None:
    with pytest.raises(KeyError) as excinfo:
        recipes.get("slack")
    message = str(excinfo.value)
    assert "slack" in message
    assert "telegram" in message


def test_rewards_is_registered() -> None:
    assert "rewards" in recipes.names()
    info = recipes.get("rewards")
    assert info.module == "tg_launcher.rewards.recipe"
    assert "reward" in info.description.lower()


def test_build_produces_the_rewards_workflow() -> None:
    try:
        workflow = recipes.build("rewards")
    except ImportError:  # off Windows, without the platform modules available
        assert sys.platform != "win32"
        pytest.skip("recipe needs the Windows-only modules")
    assert [step.name for step in workflow.steps] == [
        "unlock",
        "menu",
        "chevron",
        "first_account",
        'open_chat "Baraye Azadi App"',
        "claim_rewards",
    ]


def test_build_produces_the_telegram_workflow() -> None:
    try:
        workflow = recipes.build("telegram")
    except ImportError:  # off Windows, without the platform modules available
        assert sys.platform != "win32"
        pytest.skip("recipe needs the Windows-only modules")
    assert [step.name for step in workflow.steps] == [
        "unlock",
        "menu",
        "chevron",
        "first_account",
        'open_chat "Baraye Azadi App"',
    ]


def test_cli_offers_every_registered_recipe() -> None:
    args = build_parser().parse_args([])
    assert args.app == recipes.names()[0]
    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["--app", "slack"])
    assert excinfo.value.code == 2


def test_list_apps(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--list-apps"]) == EXIT_OK
    out = capsys.readouterr().out
    for name in recipes.names():
        assert name in out


def test_list_steps_works_or_degrades_cleanly(capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--list-steps"])
    assert code in {EXIT_OK, EXIT_UNSUPPORTED}
    if code == EXIT_OK:
        assert "unlock" in capsys.readouterr().out
