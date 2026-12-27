from __future__ import annotations

import logging
import sys

import pytest

from tg_launcher import __version__
from tg_launcher.app.cli import (
    EXIT_OK,
    EXIT_UNSUPPORTED,
    EXIT_WORKFLOW_FAILED,
    build_parser,
    main,
)
from tg_launcher.core import config

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="requires Windows")


def test_defaults() -> None:
    args = build_parser().parse_args([])
    assert args.app == "telegram"
    assert args.dry_run is False
    assert args.doctor is False
    assert args.passcode is None


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["--version"])
    assert excinfo.value.code == 0
    assert __version__ in capsys.readouterr().out


def test_unknown_app_is_rejected() -> None:
    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["--app", "slack"])
    assert excinfo.value.code == 2


def test_invalid_timeout_is_rejected() -> None:
    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["--step-timeout", "soon"])
    assert excinfo.value.code == 2


def test_overrides_reach_settings() -> None:
    code = main(
        [
            "--step-timeout",
            "2.5",
            "--launch-timeout",
            "7",
            "--unlock-timeout",
            "3",
            "--passcode",
            "9999",
        ]
    )
    settings = config.get_settings()
    assert settings.step_timeout == pytest.approx(2.5)
    assert settings.launch_timeout == pytest.approx(7.0)
    assert settings.unlock_timeout == pytest.approx(3.0)
    assert settings.unlock_timeout_after_launch == pytest.approx(3.0)
    assert settings.passcode == "9999"
    if sys.platform != "win32":
        assert code == EXIT_UNSUPPORTED


def test_negative_timeouts_are_clamped() -> None:
    main(["--step-timeout", "-5"])
    assert config.get_settings().step_timeout >= 0.1


def test_debug_dir_override(tmp_path) -> None:
    main(["--debug-dir", str(tmp_path)])
    assert config.get_settings().debug_dir == tmp_path


def test_doctor_exit_code(monkeypatch) -> None:
    """0 when every check is fine, 1 when any of them is an error."""
    from tg_launcher.app import doctor

    monkeypatch.setattr(doctor, "run_checks", lambda: [doctor.Check("x", "ok", "fine")])
    assert main(["--doctor"]) == EXIT_OK

    monkeypatch.setattr(doctor, "run_checks", lambda: [doctor.Check("x", "error", "bad")])
    assert main(["--doctor"]) == EXIT_WORKFLOW_FAILED


def _record(level: int, message: str) -> logging.LogRecord:
    record = logging.LogRecord("tg_launcher.core.runner", level, __file__, 1, message, None, None)
    record.created = 14 * 3600 + 52 * 60 + 31.118
    record.msecs = 118
    return record


def _formatted(level: int, message: str, *, dated: bool = False) -> str:
    """Format one record the way the CLI prints it: console shape unless dated."""
    from tg_launcher.app.cli import _RunFormatter

    return _RunFormatter(dated=dated).format(_record(level, message))


def test_a_terminal_gets_time_level_and_message() -> None:
    line = _formatted(logging.INFO, "Step 3/5 chevron: ok in 0.48s - switcher open")

    assert line == "14:52:31.118 INFO Step 3/5 chevron: ok in 0.48s - switcher open"


def test_a_redirected_run_also_gets_the_date() -> None:
    """A file read tomorrow cannot rely on "today"."""
    line = _formatted(logging.INFO, "Step 3/5 chevron: ok in 0.48s - switcher open", dated=True)

    assert line == "1970-01-01 14:52:31.118 INFO Step 3/5 chevron: ok in 0.48s - switcher open"


def test_the_date_follows_the_stream_not_the_level() -> None:
    """A terminal and a file differ in the prefix, and nowhere else."""
    from tg_launcher.app.cli import _formatter_for

    console = _formatter_for(_Stream(tty=True)).format(_record(logging.ERROR, "Failed: 0/1 ok"))
    a_file = _formatter_for(_Stream(tty=False)).format(_record(logging.ERROR, "Failed: 0/1 ok"))

    assert console == "14:52:31.118 ERROR Failed: 0/1 ok"
    assert a_file == "1970-01-01 14:52:31.118 ERROR Failed: 0/1 ok"


def test_failures_keep_the_same_shape_as_everything_else() -> None:
    """Moving to stderr must not change the line, only the stream."""
    line = _formatted(logging.ERROR, "Failed: 4/5 ok in 7.90s")

    assert line.startswith("14:52:31.118 ERROR ")
    assert line.endswith("Failed: 4/5 ok in 7.90s")


def test_run_refuses_non_windows(caplog) -> None:
    if sys.platform == "win32":
        pytest.skip("non-Windows behaviour")
    assert main([]) == EXIT_UNSUPPORTED
    assert any("only runs on Windows" in record.getMessage() for record in caplog.records)


@windows_only
def test_dry_run_on_windows() -> None:  # pragma: no cover - runs in Windows CI
    assert main(["--dry-run", "--step-timeout", "0.2", "--launch-timeout", "0.2"]) in {
        EXIT_OK,
        EXIT_WORKFLOW_FAILED,
    }


def test_list_steps() -> None:
    if sys.platform != "win32":
        pytest.skip("the recipe imports Windows-only modules")
    assert main(["--list-steps"]) == EXIT_OK


def test_account_option_overrides_the_setting() -> None:
    """``--account`` maps onto the setting; anything below 1 is clamped."""
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import get_settings, reset_settings

    reset_settings()
    try:
        assert build_parser().parse_args([]).account is None

        _apply_overrides(build_parser().parse_args(["--account", "3"]))
        assert get_settings().account_index == 3

        _apply_overrides(build_parser().parse_args(["--account", "0"]))
        assert get_settings().account_index == 1
    finally:
        reset_settings()


def test_click_timing_options_override_the_setting() -> None:
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import get_settings, reset_settings

    reset_settings()
    try:
        _apply_overrides(build_parser().parse_args(["--click-duration", "0.3"]))
        assert get_settings().click_duration == pytest.approx(0.3)

        _apply_overrides(build_parser().parse_args(["--click-settle", "-5"]))
        assert get_settings().click_settle == 0.0  # clamped, never negative

        # Passing the flag literally is what a shell does with `--click-duration 0`.
        _apply_overrides(build_parser().parse_args(["--click-duration", "0"]))
        assert get_settings().click_duration == 0.0
    finally:
        reset_settings()


def test_chat_options_override_the_setting() -> None:
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import get_settings, reset_settings

    reset_settings()
    try:
        _apply_overrides(build_parser().parse_args(["--chat", "Baraye Azadi App"]))
        assert get_settings().chat == "Baraye Azadi App"
        assert get_settings().chat_click == "open"

        _apply_overrides(
            build_parser().parse_args(
                ["--chat-click", "row", "--chat-button", "باز کردن", "--chat-timeout", "1.5"]
            )
        )
        assert get_settings().chat_click == "row"
        assert get_settings().chat_button == "باز کردن"
        assert get_settings().chat_timeout == pytest.approx(1.5)

        # An explicitly empty name turns the step off again.
        _apply_overrides(build_parser().parse_args(["--chat", "  "]))
        assert get_settings().chat is None
    finally:
        reset_settings()


def test_the_default_run_opens_the_workflow_chat() -> None:
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import DEFAULT_CHAT, get_settings, reset_settings

    reset_settings()
    try:
        args = build_parser().parse_args([])
        assert args.chat is None
        assert args.no_chat is False

        _apply_overrides(args)
        assert get_settings().chat == DEFAULT_CHAT
        assert get_settings().chat == "Baraye Azadi App"
    finally:
        reset_settings()


def test_no_chat_flag_turns_the_chat_step_off() -> None:
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import get_settings, reset_settings

    reset_settings()
    try:
        _apply_overrides(build_parser().parse_args(["--no-chat"]))
        assert get_settings().chat is None

        # Naming a chat wins over the opt-out, so the flags can be layered.
        _apply_overrides(build_parser().parse_args(["--no-chat", "--chat", "PishikVPN Bot"]))
        assert get_settings().chat is None  # --no-chat is applied last on purpose
    finally:
        reset_settings()


def test_unknown_chat_click_mode_is_rejected() -> None:
    with pytest.raises(SystemExit) as excinfo:
        build_parser().parse_args(["--chat-click", "double"])
    assert excinfo.value.code == 2


def test_no_rewards_flag_turns_collecting_off() -> None:
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import DEFAULT_CHAT, get_settings, reset_settings

    reset_settings()
    try:
        _apply_overrides(build_parser().parse_args([]))
        assert get_settings().rewards_chat == DEFAULT_CHAT

        _apply_overrides(build_parser().parse_args(["--no-rewards"]))
        assert get_settings().rewards_chat is None
        assert get_settings().chat == DEFAULT_CHAT  # the chat itself still opens
    finally:
        reset_settings()


def test_the_rewards_chat_comes_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    from tg_launcher.core.config import DEFAULT_CHAT, Settings, reset_settings

    reset_settings()
    try:
        assert Settings.from_env().rewards_chat == DEFAULT_CHAT
        monkeypatch.setenv("TG_REWARDS_CHAT", "Another Bot")
        assert Settings.from_env().rewards_chat == "Another Bot"
        # An empty value is the way to keep a run to opening its chat.
        monkeypatch.setenv("TG_REWARDS_CHAT", "")
        assert Settings.from_env().rewards_chat is None
    finally:
        reset_settings()


def test_the_reward_timeout_option_reaches_settings() -> None:
    from tg_launcher.app.cli import _apply_overrides
    from tg_launcher.core.config import get_settings, reset_settings

    reset_settings()
    try:
        _apply_overrides(build_parser().parse_args(["--reward-timeout", "45"]))
        assert get_settings().reward_timeout == 45.0

        _apply_overrides(build_parser().parse_args(["--reward-timeout", "-3"]))
        assert get_settings().reward_timeout == 0.1
    finally:
        reset_settings()


@pytest.mark.skipif(sys.platform == "win32", reason="on Windows it really looks at the app")
def test_list_chats_needs_windows() -> None:
    assert main(["--list-chats"]) == EXIT_UNSUPPORTED


class _Stream:
    """A stand-in for stdout: ``isatty`` is the only thing the colour check needs."""

    def __init__(self, tty: bool) -> None:
        self._tty = tty

    def isatty(self) -> bool:
        return self._tty


def test_colour_needs_a_terminal(monkeypatch) -> None:
    from tg_launcher.app.cli import use_color

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TG_COLOR", raising=False)

    assert use_color(_Stream(tty=True), windows=False) is True
    assert use_color(_Stream(tty=False), windows=False) is False
    assert use_color(_Stream(tty=True), no_color=True, windows=False) is False


def test_an_old_windows_console_gets_no_colour(monkeypatch) -> None:
    """Without ANSI support the escapes would show up as literal garbage."""
    from tg_launcher.app.cli import use_color

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.delenv("TG_COLOR", raising=False)
    for name in ("WT_SESSION", "TERM", "ANSICON"):
        monkeypatch.delenv(name, raising=False)

    assert use_color(_Stream(tty=True), windows=True) is False
    monkeypatch.setenv("WT_SESSION", "1")
    assert use_color(_Stream(tty=True), windows=True) is True


def test_no_color_environment_variable_wins(monkeypatch) -> None:
    from tg_launcher.app.cli import use_color

    monkeypatch.setenv("NO_COLOR", "1")
    monkeypatch.setenv("TG_COLOR", "1")

    assert use_color(_Stream(tty=True), windows=False) is False


def test_tg_color_forces_colour_on_or_off(monkeypatch) -> None:
    from tg_launcher.app.cli import use_color

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TG_COLOR", "1")
    assert use_color(_Stream(tty=False), windows=False) is True  # to a file, on purpose

    monkeypatch.setenv("TG_COLOR", "0")
    assert use_color(_Stream(tty=True), windows=False) is False

    # Nonsense means "you decide", which is the terminal question again.
    monkeypatch.setenv("TG_COLOR", "maybe")
    assert use_color(_Stream(tty=True), windows=False) is True


def test_no_color_flag_reaches_the_settings(monkeypatch) -> None:
    from tg_launcher.core.config import get_settings, reset_settings

    reset_settings()
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TG_COLOR", "1")
    try:
        assert main(["--no-color", "--list-apps"]) == EXIT_OK
        assert get_settings().color is False

        assert main(["--list-apps"]) == EXIT_OK
        assert get_settings().color is True
    finally:
        reset_settings()
