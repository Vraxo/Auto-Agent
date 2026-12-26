from __future__ import annotations

import os
from pathlib import Path

import pytest

from tg_launcher.core import config
from tg_launcher.core.config import DEFAULT_CHAT, Settings


def test_defaults_without_environment() -> None:
    settings = Settings.from_env({})
    assert settings.passcode == config.DEFAULT_PASSCODE
    assert settings.debug is False
    assert settings.launch_timeout == 12.0
    assert settings.step_timeout == 4.0
    assert settings.match_threshold == pytest.approx(0.55)
    assert settings.using_default_passcode is True


def test_env_overrides() -> None:
    settings = Settings.from_env(
        {
            "TG_PASSCODE": "4321",
            "TG_DEBUG": "1",
            "TG_LAUNCH_TIMEOUT": "3.5",
            "TG_STEP_TIMEOUT": "I am not a number",
            "TG_MATCH_THRESHOLD": "0.8",
            "TG_POLL_INTERVAL": "0.2",
            "TG_DEBUG_DIR": "~/somewhere",
        }
    )
    assert settings.passcode == "4321"
    assert settings.debug is True
    assert settings.launch_timeout == pytest.approx(3.5)
    # Invalid numbers fall back to the default instead of raising.
    assert settings.step_timeout == 4.0
    assert settings.match_threshold == pytest.approx(0.8)
    assert settings.debug_dir == Path("~/somewhere").expanduser()
    assert settings.using_default_passcode is False


@pytest.mark.parametrize("raw", ["nope", "-1", "1.5"])
def test_out_of_range_threshold_falls_back(raw: str) -> None:
    assert Settings.from_env({"TG_MATCH_THRESHOLD": raw}).match_threshold == pytest.approx(0.55)


def test_passcode_never_in_repr() -> None:
    settings = Settings.from_env({"TG_PASSCODE": "super-secret"})
    assert "super-secret" not in repr(settings)
    assert "super-secret" not in str(settings)


def test_start_menu_paths_are_derived_from_environment() -> None:
    settings = Settings.from_env(
        {"APPDATA": r"C:\Users\me\AppData\Roaming", "ProgramData": r"C:\ProgramData"}
    )
    assert str(settings.start_menu_programs).endswith(os.path.join("Programs"))
    assert (
        "AppData" in str(settings.start_menu_programs) or settings.start_menu_programs.is_absolute()
    )
    assert "ProgramData" in str(settings.all_users_start_menu_programs)


def test_configure_and_reset() -> None:
    original = config.get_settings()
    config.configure(step_timeout=1.25, debug=True, passcode=None)  # None is ignored
    assert config.get_settings().step_timeout == pytest.approx(1.25)
    assert config.get_settings().debug is True
    assert config.get_settings().passcode == original.passcode

    config.reset_settings()
    assert config.get_settings().step_timeout == pytest.approx(4.0)


def test_with_overrides_returns_a_copy() -> None:
    settings = Settings.from_env({})
    changed = settings.with_overrides(step_timeout=2.0)
    assert changed is not settings
    assert changed.step_timeout == pytest.approx(2.0)
    assert settings.step_timeout == pytest.approx(4.0)


def test_account_index_defaults_to_the_first_account() -> None:
    assert Settings.from_env({}).account_index == 1


def test_account_index_from_the_environment() -> None:
    assert Settings.from_env({"TG_ACCOUNT": "3"}).account_index == 3
    # Nonsense or out-of-range values fall back to the first account.
    for raw in ("0", "-2", "two", "", "1000"):
        assert Settings.from_env({"TG_ACCOUNT": raw}).account_index == 1


def test_clicks_are_instant_by_default() -> None:
    settings = Settings.from_env({})
    assert settings.click_duration == 0.0
    assert settings.click_settle == 0.0


def test_click_timing_from_the_environment() -> None:
    settings = Settings.from_env({"TG_CLICK_DURATION": "0.25", "TG_CLICK_SETTLE": "0.1"})
    assert settings.click_duration == pytest.approx(0.25)
    assert settings.click_settle == pytest.approx(0.1)

    # Nonsense and negative values fall back to instant.
    for raw in ("-1", "fast", "", "99"):
        assert Settings.from_env({"TG_CLICK_DURATION": raw}).click_duration == 0.0


def test_the_workflow_chat_is_the_default() -> None:
    settings = Settings.from_env({})
    assert settings.chat == DEFAULT_CHAT
    assert settings.chat == "Baraye Azadi App"
    assert settings.chat_click == "open"
    assert settings.chat_button == "open"
    assert settings.chat_timeout == pytest.approx(6.0)


def test_chat_from_the_environment() -> None:
    settings = Settings.from_env({"TG_CHAT": "  Baraye Azadi App  "})
    assert settings.chat == "Baraye Azadi App"


def test_blank_chat_turns_the_step_off() -> None:
    """An empty TG_CHAT is an explicit "stop at the accounts", not "use the default"."""
    for raw in ("", "   "):
        assert Settings.from_env({"TG_CHAT": raw}).chat is None


def test_chat_click_falls_back_to_the_button() -> None:
    assert Settings.from_env({"TG_CHAT_CLICK": "row"}).chat_click == "row"
    assert Settings.from_env({"TG_CHAT_CLICK": "ROW "}).chat_click == "row"
    # Anything else must not silently click the row.
    for raw in ("", "chat", "frist"):
        assert Settings.from_env({"TG_CHAT_CLICK": raw}).chat_click == "open"


def test_chat_button_label_from_the_environment() -> None:
    assert Settings.from_env({"TG_CHAT_BUTTON": "باز کردن"}).chat_button == "باز کردن"
    assert Settings.from_env({"TG_CHAT_BUTTON": "  "}).chat_button == "open"


def test_chat_timeout_from_the_environment() -> None:
    assert Settings.from_env({"TG_CHAT_TIMEOUT": "2.5"}).chat_timeout == pytest.approx(2.5)
    for raw in ("0", "-3", "soon", "600"):
        assert Settings.from_env({"TG_CHAT_TIMEOUT": raw}).chat_timeout == pytest.approx(6.0)
